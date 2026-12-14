# cliente_nube.py
# Envío de los datos de conteo4 a uno o varios destinos por WebSocket (protocolo v2):
# la aplicación de la laptop y/o un servidor remoto.
#
# Cada destino tiene su propio hilo, conexión, reconexión y buffer, de modo que la red no
# frena a YOLO ni a otros destinos.
#   - Datos: un JSON (~1 KB) por segundo. Sin conexión se guardan hasta BUFFER_HORAS.
#   - Video: solo si el destino tiene visores. Por cada análisis se envía un mensaje 'det'
#     con las cajas y, por cada cuadro, el JPEG original de la cámara con una cabecera de
#     14 bytes, hasta min(fps pedido, tope local) cuadros/s por cámara.
#   - Fuentes sin JPEG (rtsp, archivos): se comprime el cuadro analizado una sola vez.
#   - Control de flujo: si el receptor confirma lo recibido ("ack"), se limita el video sin
#     confirmar a una ventana que se ajusta según la demora medida. Si la subida no alcanza
#     se descartan cuadros en lugar de acumular retraso.
# Cada 10 s se imprimen estadísticas por destino.
import json
import struct
import threading
import time
from collections import deque

import cv2

INTERVALO_DATOS = 1.0      # s entre envíos de datos
FPS_VIDEO = 10             # tope por defecto de cuadros/s por cámara
CALIDAD_JPEG = 70          # solo para fuentes sin JPEG original
BUFFER_HORAS = 6           # datos guardados sin conexión
LOTE = 300                 # muestras por mensaje al vaciar el buffer
MAX_DET_PENDIENTES = 64    # 'det' en cola por destino
INTERVALO_ESTAD = 10.0     # s entre líneas de estadísticas
PAUSA_VIDEO = 0.02         # espera mínima del bucle de video
RAFAGA_VIDEO = 2.0         # cuadros seguidos permitidos tras un hueco
VENTANA_BYTES = 160_000    # ventana inicial de bytes de video sin confirmar
VENTANA_MIN = 80_000       # límites de la ventana
VENTANA_MAX = 1_500_000
COLA_OBJETIVO = 0.25       # s de cola tolerados en la red
SIN_ACK = 8.0              # s sin confirmaciones antes de reiniciar la cuenta
ESPERA_MAX = 10.0          # s máximos entre reintentos de conexión
PING_INTERVALO = 20        # s entre pings WebSocket (detectan una conexión muerta)
PING_ESPERA = 30           # s de espera del pong
CABECERA = struct.Struct(">BBId")   # tipo, cámara, seq uint32, t_cap float64 (14 bytes)
CATS = ["carro", "moto", "bus", "pesado", "especial"]


class VideoCompartido:
    """
    Compartido por todos los destinos: recibe las cajas de cada análisis y entrega a cada
    destino el último cuadro de cada cámara. Activa pub.det_activo solo si algún destino pide video.
    """

    def __init__(self, camaras, pub):
        self.camaras = camaras
        self.pub = pub
        self.destinos = []
        n = len(camaras)
        self._analizado = [None] * n       # (seq, t, frame) para fuentes sin JPEG
        self._cache = [None] * n           # (jpeg, seq, t) ya comprimido (se comparte)
        self._lock = threading.Lock()
        pub.suscribir_det(self._llega_det)

    def registrar(self, destino):
        self.destinos.append(destino)

    def actualizar_bandera(self):
        activo = any(d.video_activo for d in self.destinos)
        if not activo:
            self._analizado = [None] * len(self.camaras)
        self.pub.det_activo = activo

    def _llega_det(self, c, seq, t, ancho, alto, cajas, frame):
        # hilo de detección: solo se guardan referencias
        self._analizado[c] = (seq, t, frame)
        item = (c, seq, t, ancho, alto, cajas)
        for d in self.destinos:
            if d.video_activo:
                d.dets.append(item)           # deque con maxlen: append seguro entre hilos

    def cuadro(self, c, desde=0):
        """(jpeg, seq, t) de la cámara c posterior a `desde`, o el más reciente; None si no hay."""
        f = self.camaras[c].fuente
        r = f.ultimo_jpeg()
        if r is not None:                      # JPEG original sin recomprimir
            if desde and r[1] != desde:
                sig = getattr(f, "jpeg_despues", None)
                if sig is not None:
                    r = sig(desde) or r
            return r
        a = self._analizado[c]
        if a is None:
            return None
        seq, t, frame = a
        with self._lock:                       # se comprime una sola vez para todos los destinos
            ca = self._cache[c]
            if ca is None or ca[1] != seq:
                ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, CALIDAD_JPEG])
                if not ok:
                    return None
                ca = self._cache[c] = (jpg.tobytes(), seq, t)
        return ca


def _mensaje_det(c, seq, t, ancho, alto, cajas):
    """Cajas en píxeles -> mensaje 'det' (coordenadas 0..10000, conf 0..100)."""
    fx, fy = 10000.0 / ancho, 10000.0 / alto
    b = [[int(x1 * fx), int(y1 * fy), int(x2 * fx), int(y2 * fy), ci, tid, num or 0, int(cf * 100)]
         for x1, y1, x2, y2, ci, num, cf, tid in cajas]
    # t sin redondear: debe coincidir con el t de la cabecera del cuadro
    return json.dumps({"tipo": "det", "c": c, "s": seq, "t": t, "b": b},
                      separators=(",", ":"))


class ClienteNube:
    """Un destino: hilo, conexión, buffer sin conexión y reconexión."""

    def __init__(self, nombre, url, token, camaras, pub, video, fps_max=FPS_VIDEO):
        self.nombre = nombre
        self._token = token
        # url puede ser una función que devuelve la dirección actual (descubrimiento automático);
        # se consulta en cada conexión.
        self._url_fn = url if callable(url) else None
        self._base = None
        self._poner_url(None if self._url_fn else url)
        self.camaras = camaras
        self.pub = pub                          # estado del semáforo (rl_conteos)
        self.video = video
        self.fps_max = float(fps_max)           # tope local de cuadros/s por cámara (0 = sin video)
        self.fps = self.fps_max                 # min(pedido por el receptor, tope)
        self.video_activo = False               # leído por el hilo de detección
        self.ventana = VENTANA_BYTES
        self._rtt_min = None                    # (demora mínima, instante) para estimar la cola
        self._ack = False                       # el receptor confirma lo recibido
        self.dets = deque(maxlen=MAX_DET_PENDIENTES)
        self._datos = None
        self._prev = {}                         # nombre -> vistos por categoría ya enviados
        self._buffer = deque(maxlen=int(BUFFER_HORAS * 3600 / INTERVALO_DATOS))
        self._visores = 0
        self._t_muestra = 0.0
        self._detener = threading.Event()
        pub.suscribir_datos(self._llegan_datos)
        video.registrar(self)
        self._hilo = threading.Thread(target=self._correr, daemon=True, name=f"envio-{nombre}")
        self._hilo.start()

    def _log(self, txt):
        print(f"[{self.nombre}] {txt}", flush=True)

    def _poner_url(self, base):
        self._base = base
        if base is None:
            self.url, self.url_log = None, "la laptop (buscándola en la red)"
        else:
            self.url = f"{base}{'&' if '?' in base else '?'}token={self._token}"
            self.url_log = base

    # datos
    def _llegan_datos(self, d):
        self._datos = d                         # asignación atómica desde el hilo de detección

    def _muestra(self):
        """Arma la muestra y calcula los vehículos nuevos desde la anterior a partir del
        acumulado 'vistos', así no se pierde nada aunque falten muestras."""
        d = self._datos
        if d is None:
            return None
        cams = []
        for c in d["camaras"]:
            act = c.get("vistos_por_categoria") or {}
            prev = self._prev.get(c["nombre"], {})
            # si el acumulado bajó, los IDs se reiniciaron
            nuevos = {cat: (v - prev.get(cat, 0)) if v >= prev.get(cat, 0) else v
                      for cat, v in act.items()}
            self._prev[c["nombre"]] = dict(act)
            cams.append({"nombre": c["nombre"], "conectada": c["conectada"], "total": c["total"],
                         "por_categoria": c["por_categoria"], "nuevos": nuevos,
                         "vistos": c["vistos"], "fps": c["fps"]})
        return {"tipo": "datos", "t": time.time(), "fps": d.get("fps_deteccion"),
                "temp": d.get("temp_cpu"), "total": d["total"], "camaras": cams}

    def _toca_muestra(self):
        ahora = time.time()
        if ahora - self._t_muestra >= INTERVALO_DATOS:
            self._t_muestra = ahora
            return self._muestra()
        return None

    # demanda de video
    def _poner_video(self, visores, fps_pedido):
        fps = self.fps_max
        if isinstance(fps_pedido, (int, float)) and fps_pedido > 0:
            fps = min(fps, float(fps_pedido))
        activo = visores > 0 and fps > 0
        if visores != self._visores or fps != self.fps:
            self._log(f"{'Alguien está viendo' if visores else 'Nadie está viendo'} el video "
                      f"({visores})" + (f" -> {fps:g} cuadros/s por cámara" if activo else ""))
        self._visores, self.fps = visores, fps
        if activo != self.video_activo:
            self.video_activo = activo
            if not activo:
                self.dets.clear()
            self.video.actualizar_bandera()

    # conexión
    def _correr(self):
        try:
            from websockets.sync.client import connect
        except ImportError:
            self._log("Falta la librería: pip install websockets   (sigo sin este destino)")
            return
        espera, avisado = 1.0, False
        while not self._detener.is_set():
            t_conectado = None
            try:
                if self._url_fn:
                    base = self._url_fn()
                    if base != self._base:
                        self._poner_url(base)
                    if base is None:
                        raise ConnectionError("todavía no la encuentro: ¿está abierto el programa "
                                              "y en la misma red?")
                with connect(self.url, open_timeout=10, close_timeout=2, compression=None,
                             max_size=2 ** 20, ping_interval=PING_INTERVALO,
                             ping_timeout=PING_ESPERA) as ws:
                    t_conectado = time.monotonic()
                    self._log(f"Conectado a {self.url_log}")
                    avisado = False
                    ws.send(json.dumps({"tipo": "hola", "version": 2,
                                        "camaras": [c.nombre for c in self.camaras]}))
                    self._vaciar_buffer(ws)
                    self._sesion(ws)
            except Exception as e:
                if t_conectado is not None:
                    self._log(f"Se cortó la conexión con {self.url_log} tras "
                              f"{time.monotonic() - t_conectado:.0f} s ({type(e).__name__}: {e}). "
                              f"Reconecto...")
                    avisado = True
                elif not avisado:
                    self._log(f"Sin conexión con {self.url_log} ({type(e).__name__}: {e}). "
                              f"Guardo los datos y reintento...")
                    avisado = True
            finally:
                self._poner_video(0, None)
            # conexión larga = corte puntual: reintento rápido; si no, espera creciente
            if t_conectado is not None and time.monotonic() - t_conectado > 30:
                espera = 1.0
            # sin conexión se siguen tomando muestras
            fin = time.time() + espera
            while time.time() < fin and not self._detener.is_set():
                m = self._toca_muestra()
                if m is not None:
                    self._buffer.append(m)
                if self._url_fn and self._url_fn() not in (None, self._base):
                    espera = 0.5                 # cambió la dirección de la laptop
                    break
                self._detener.wait(0.2)
            espera = min(espera * 2, ESPERA_MAX)

    def _vaciar_buffer(self, ws):
        if not self._buffer:
            return
        n = len(self._buffer)
        while self._buffer and not self._detener.is_set():
            lote = [self._buffer[i] for i in range(min(LOTE, len(self._buffer)))]
            ws.send(json.dumps({"tipo": "lote", "muestras": lote}, separators=(",", ":")))
            for _ in lote:                       # se borran después de enviarlos
                self._buffer.popleft()
        self._log(f"Envié {n} muestras guardadas mientras no había conexión")

    def _sesion(self, ws):
        n = len(self.camaras)
        enviado = [0] * n                        # último seq enviado por cámara
        # Ritmo por créditos (token bucket): cada cámara gana self.fps créditos por segundo, hasta
        # RAFAGA_VIDEO, y cada cuadro gasta uno.
        credito = [float(RAFAGA_VIDEO)] * n
        t_cred = time.monotonic()
        t_ult = [0.0] * n                        # último envío, para turnarse si falta red
        # Control de flujo: nunca hay más de la ventana en bytes sin confirmar; si la subida no
        # alcanza se saltan cuadros (siempre sale el más reciente).
        tx = rx = 0
        t_rx = time.monotonic()                  # último avance del ack
        envios = deque()                         # (bytes acumulados, t_envío) para medir la demora
        self._ack = False
        est = self._estad_nueva()
        pausa = 0.1
        n_sem, t_sem = None, 0.0                 # último estado del semáforo enviado
        while not self._detener.is_set():
            # leer todo lo pendiente (visores, acks); el primer recv hace de pausa del bucle
            espera = pausa
            while True:
                try:
                    msg = ws.recv(timeout=espera)
                except TimeoutError:
                    break
                espera = 0
                if not isinstance(msg, str):
                    continue
                try:
                    d = json.loads(msg)
                except json.JSONDecodeError:
                    continue
                if not isinstance(d, dict):
                    continue
                tipo = d.get("tipo")
                if tipo == "ack":
                    try:
                        b = int(d.get("b") or 0)
                    except (TypeError, ValueError):
                        continue
                    if b > rx:
                        rx, t_rx = min(b, tx), time.monotonic()
                        while envios and envios[0][0] <= rx:
                            muestra = t_rx - envios.popleft()[1]
                            est["rtt"].append(muestra)
                            self._ajustar_ventana(muestra, t_rx)
                elif tipo == "visores":
                    try:
                        self._poner_video(int(d.get("video") or 0), d.get("fps"))
                    except (TypeError, ValueError):
                        pass
                    if d.get("ack") and not self._ack:
                        self._ack = True
                        tx = rx = 0                  # el receptor cuenta desde esta conexión
                        envios.clear()
                        self.ventana, self._rtt_min = VENTANA_BYTES, None

            m = self._toca_muestra()
            if m is not None:
                ws.send(json.dumps(m, separators=(",", ":")))

            # la laptop cambió de IP: reconectar
            if self._url_fn:
                nueva = self._url_fn()
                if nueva is not None and nueva != self._base:
                    self._log(f"La laptop ahora está en {nueva}: me reconecto")
                    return

            # estado del semáforo: en cada cambio y al menos cada 3 s
            sem = getattr(self.pub, "semaforo", None)
            if sem is not None:
                ahora_s = time.monotonic()
                if sem.get("n") != n_sem or ahora_s - t_sem >= 3.0:
                    n_sem, t_sem = sem.get("n"), ahora_s
                    # 'edad' se calcula en la Pi, independiente de los relojes
                    edad = round(max(0.0, time.time() - float(sem.get("t") or 0)), 1)
                    ws.send(json.dumps(dict(sem, tipo="semaforo", edad=edad), separators=(",", ":")))

            if self.video_activo:
                while self.dets:
                    try:
                        item = self.dets.popleft()
                    except IndexError:
                        break
                    ws.send(_mensaje_det(*item))
                    est["det"] += 1
                ahora = time.monotonic()
                gana = (ahora - t_cred) * self.fps
                t_cred = ahora
                for c in range(n):
                    credito[c] = min(RAFAGA_VIDEO, credito[c] + gana)
                if self._ack and tx > rx and ahora - t_rx > SIN_ACK:
                    rx, t_rx = tx, ahora              # receptor sin ack: no bloquear el video
                    envios.clear()
                # turno: primero la cámara que lleva más tiempo sin enviar
                lleno = False
                for c in sorted(range(n), key=t_ult.__getitem__):
                    while credito[c] >= 1.0:     # envía en orden todos los cuadros pendientes
                        r = self.video.cuadro(c, enviado[c])
                        if r is None or r[1] == enviado[c]:
                            break                # no hay cuadro nuevo de esa cámara
                        jpg, seq, t = r
                        tam = len(jpg) + CABECERA.size
                        if self._ack and tx > rx and tx - rx + tam > self.ventana:
                            est["llenos"] += 1   # ventana llena: esperar el próximo ack
                            lleno = True
                            break
                        ws.send(CABECERA.pack(1, c, seq & 0xFFFFFFFF, t) + jpg)
                        tx += tam
                        envios.append((tx, time.monotonic()))
                        enviado[c] = seq
                        t_ult[c] = ahora
                        credito[c] -= 1.0
                        est["n"] += 1
                        est["bytes"] += tam
                    if lleno:
                        break
                # dormir hasta que una cámara recupere crédito, o poco tiempo si todas tienen;
                # con la ventana llena, el próximo ack despierta el bucle
                falta = [(1.0 - k) / self.fps for k in credito if k < 1.0]
                pausa = min(max(min(falta), PAUSA_VIDEO), 0.1) if falta else PAUSA_VIDEO
            else:
                pausa = 0.1
                t_cred = time.monotonic()            # sin video no se acumula crédito

            ahora = time.monotonic()
            if ahora - est["t"] >= INTERVALO_ESTAD:
                self._log_estad(est, ahora, n)
                est = self._estad_nueva()

    def _ajustar_ventana(self, rtt, ahora):
        """Control por demora (similar a LEDBAT): la demora mínima es la de la red vacía y el
        exceso es cola. Poca cola: la ventana crece 3 %; mucha: baja 10 %."""
        if self._rtt_min is None or rtt < self._rtt_min[0] or ahora - self._rtt_min[1] > 60:
            self._rtt_min = (rtt, ahora)        # se renueva cada minuto
        cola = rtt - self._rtt_min[0]
        if cola < COLA_OBJETIVO:
            self.ventana = min(VENTANA_MAX, self.ventana * 1.03)
        elif cola > 2 * COLA_OBJETIVO:
            self.ventana = max(VENTANA_MIN, self.ventana * 0.9)

    @staticmethod
    def _estad_nueva():
        return {"t": time.monotonic(), "cpu": time.thread_time(), "n": 0, "bytes": 0, "det": 0,
                "llenos": 0, "rtt": []}

    def _log_estad(self, est, ahora, n):
        dt, cpu = ahora - est["t"], time.thread_time() - est["cpu"]
        if not (est["n"] or est["det"]):
            return
        kb = est["bytes"] / 1024
        extra = ""
        if self._ack:
            r = sorted(est["rtt"])
            if r:
                extra += f" | demora {1000 * r[len(r) // 2]:.0f} ms, ventana {self.ventana / 1024:.0f} KB"
            if est["llenos"]:
                extra += " | RED AL TOPE (se saltan cuadros: baja FPS_VIDEO de este destino)"
        self._log(f"video: {est['n'] / dt:.1f} cuadros/s ({est['n'] / dt / n:.1f} por cámara), "
                  f"{kb / dt:.0f} KB/s ({8 * kb / dt / 1024:.1f} Mbps), "
                  f"{kb / max(est['n'], 1):.1f} KB/cuadro | det {est['det'] / dt:.1f}/s | "
                  f"CPU del hilo {100 * cpu / dt:.1f}%{extra}")

    def detener(self):
        self._detener.set()
        self._hilo.join(timeout=4)


class EnvioDestinos:
    """Agrupa los destinos con un único detener()."""

    def __init__(self, destinos, camaras, pub):
        """destinos: lista de (nombre, url_ws, token, fps_max)."""
        self.video = VideoCompartido(camaras, pub)
        self.clientes = [ClienteNube(nombre, url, token, camaras, pub, self.video, fps)
                         for nombre, url, token, fps in destinos]

    def detener(self):
        for c in self.clientes:
            c._detener.set()
        for c in self.clientes:
            c.detener()
