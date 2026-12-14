# =============================================================================
# agente.py  -  "Control remoto" de la Raspberry desde la laptop (corre SIEMPRE, como servicio).
#
# Es un programa chico (~20 MB de RAM, casi 0 % de CPU, NO carga YOLO) que:
#   - Encuentra solo la laptop (el mismo anuncio UDP que usa el conteo: descubrir.py) y se
#     conecta a su programa por ws://LAPTOP:8000/ws/agente con el MISMO token. No hace falta
#     escribir ninguna IP ni usar SSH.
#   - Recibe órdenes de la interfaz (Modo avanzado -> pestaña Raspberry):
#         iniciar / detener / reiniciar el CONTEO (servicio conteo4-rl) y el SEMÁFORO
#         (servicio semaforo-rl), cambiar sus opciones (modos), probar el semáforo
#         (principal_pi.py --probar), reiniciar o apagar la Pi.
#   - Manda a la laptop el estado de los dos programas, la temperatura, la RAM, etc., y los
#     mensajes de los dos programas en vivo (los lee del journal de systemd).
#
# El agente NO corre los programas: los prende y apaga como servicios. Así, si el agente se
# cae, el semáforo sigue funcionando igual (y systemd revive al agente a los 5 s).
# Iniciar = "systemctl enable --now" (queda prendido también al encender la Pi);
# Detener = "systemctl disable --now" (queda apagado también al encender la Pi).
#
# Uso: lo instala instalar_rl.sh como servicio "agente-rl". A mano:
#     python agente.py                      (normal, en la Pi)
#     python agente.py --laptop 192.168.1.33[:8000]   (IP fija, si la red bloquea el anuncio)
#     python agente.py --token-laptop CLAVE  (por defecto el de conteo4_laptop.py)
#     python agente.py --simular [--laptop localhost]  (en la PC: servicios de mentira, para
#                                            probar la interfaz sin la Pi)
# Requisito: pip install websockets (ya está en requirements.txt)
# =============================================================================
import collections
import json
import os
import queue
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import opciones_pi as O          # noqa: E402

VERSION = 1
SERVICIOS = {"conteo": "conteo4-rl", "semaforo": "semaforo-rl"}
RUTA_CONFIG = os.path.join(AQUI, "agente_config.json")   # lo escribe instalar_rl.sh
INTERVALO_ESTADO = 2.0           # s entre mensajes de estado a la laptop
LINEAS_LOG = 1500                # mensajes que se guardan para mostrar al conectarse
LINEAS_AL_CONECTAR = 600
TIEMPO_SYSTEMCTL = 45            # s máximos de una orden (detener el conteo tarda hasta 20 s)
TIEMPO_PRUEBAS = 600             # s máximos de principal_pi.py --probar
PERMITIR_APAGAR = True           # aceptar "reiniciar_pi" / "apagar_pi"
ES_WINDOWS = os.name == "nt"


def _ahora():
    return time.time()


# =============================================================================
# SISTEMA (sin dependencias: /proc y /sys de Linux)
# =============================================================================
_throttled = {"t": 0.0, "v": None}


def _leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def info_sistema():
    d = {"host": socket.gethostname(), "temp": None, "ram_libre_mb": None, "ram_total_mb": None,
         "carga": None, "disco_libre_gb": None, "encendida_s": None, "throttled": None}
    t = _leer("/sys/class/thermal/thermal_zone0/temp")
    if t:
        try:
            d["temp"] = round(int(t.strip()) / 1000.0, 1)
        except ValueError:
            pass
    mem = _leer("/proc/meminfo")
    if mem:
        kv = {}
        for linea in mem.splitlines():
            partes = linea.split()
            if len(partes) >= 2 and partes[1].isdigit():
                kv[partes[0].rstrip(":")] = int(partes[1])
        if "MemTotal" in kv:
            d["ram_total_mb"] = kv["MemTotal"] // 1024
            d["ram_libre_mb"] = kv.get("MemAvailable", kv.get("MemFree", 0)) // 1024
    carga = _leer("/proc/loadavg")
    if carga:
        try:
            d["carga"] = [float(x) for x in carga.split()[:3]]
        except ValueError:
            pass
    up = _leer("/proc/uptime")
    if up:
        try:
            d["encendida_s"] = int(float(up.split()[0]))
        except ValueError:
            pass
    try:
        d["disco_libre_gb"] = round(shutil.disk_usage(AQUI).free / 1e9, 1)
    except OSError:
        pass
    # vcgencmd cada 30 s: 0x0 = todo bien; bit 0 = bajo voltaje ahora, bit 2 = frenada ahora,
    # bit 3 = límite de temperatura ahora; bits 16-19 = "pasó desde que encendió"
    ahora = time.time()
    if ahora - _throttled["t"] > 30 and shutil.which("vcgencmd"):
        _throttled["t"] = ahora
        try:
            r = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=3)
            _throttled["v"] = r.stdout.strip().split("=", 1)[-1] or None
        except (OSError, subprocess.SubprocessError):
            _throttled["v"] = None
    d["throttled"] = _throttled["v"]
    return d


def _cargar_config():
    d = {}
    try:
        with open(RUTA_CONFIG, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        pass
    sc = d.get("systemctl") or ("/usr/bin/systemctl" if os.path.exists("/usr/bin/systemctl")
                                else shutil.which("systemctl") or "systemctl")
    return {"systemctl": sc,
            "journalctl": shutil.which("journalctl") or "journalctl",
            "py_semaforo": d.get("py_semaforo") or "/usr/bin/python3"}


# =============================================================================
# SERVICIOS REALES (systemd)
# =============================================================================
class Systemd:
    simulado = False

    def __init__(self, anotar):
        self.cfg = _cargar_config()
        self.anotar = anotar            # fn(prog, texto, t=None)
        self.journal_ok = None          # None = aún no se sabe
        self.sudo_ok = None
        self._t_sudo = 0.0
        threading.Thread(target=self._seguir_journal, name="journal", daemon=True).start()

    # ---- lectura (sin sudo)
    def estado(self, prog):
        unidad = SERVICIOS[prog]
        props = ("LoadState", "ActiveState", "SubState", "UnitFileState", "NRestarts",
                 "ExecMainPID", "ActiveEnterTimestampMonotonic", "ExecMainStatus", "Result")
        try:
            r = subprocess.run([self.cfg["systemctl"], "show", unidad, "--no-pager",
                                *[f"--property={p}" for p in props]],
                               capture_output=True, text=True, timeout=8)
            kv = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
        except (OSError, subprocess.SubprocessError) as e:
            return {"instalado": False, "error": str(e)}
        desde = None
        try:
            mono = int(kv.get("ActiveEnterTimestampMonotonic") or 0)
            if mono and kv.get("ActiveState") == "active":
                desde = time.time() - (time.monotonic() - mono / 1e6)
        except ValueError:
            pass

        def entero(k):
            try:
                return int(kv.get(k) or 0)
            except ValueError:
                return 0
        return {"instalado": kv.get("LoadState") == "loaded",
                "activo": kv.get("ActiveState") or "?",          # active/activating/inactive/failed…
                "sub": kv.get("SubState") or "",                  # running/auto-restart/dead…
                "habilitado": kv.get("UnitFileState") == "enabled",
                "reinicios": entero("NRestarts"), "pid": entero("ExecMainPID") or None,
                "desde": desde, "codigo": entero("ExecMainStatus"), "resultado": kv.get("Result") or ""}

    def revisar_sudo(self, forzar=False):
        """¿Puedo usar sudo sin clave para los servicios? (lo agrega instalar_rl.sh)."""
        if not forzar and time.monotonic() - self._t_sudo < 60 and self.sudo_ok is not None:
            return self.sudo_ok
        self._t_sudo = time.monotonic()
        try:
            r = subprocess.run(["sudo", "-n", "-l", self.cfg["systemctl"], "restart", SERVICIOS["conteo"]],
                               capture_output=True, timeout=8)
            self.sudo_ok = r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            self.sudo_ok = False
        return self.sudo_ok

    # ---- acciones (con sudo sin clave)
    def _sudo(self, *args):
        try:
            r = subprocess.run(["sudo", "-n", self.cfg["systemctl"], *args], capture_output=True,
                               text=True, timeout=TIEMPO_SYSTEMCTL)
        except subprocess.TimeoutExpired:
            return False, f"'systemctl {' '.join(args)}' tardó demasiado"
        except OSError as e:
            return False, str(e)
        if r.returncode != 0:
            err = (r.stderr or r.stdout or "").strip().splitlines()
            txt = err[-1] if err else f"código {r.returncode}"
            if "password" in txt.lower() or "contraseña" in txt.lower():
                txt = "sin permiso (vuelve a ejecutar instalar_rl.sh: agrega el permiso sin clave)"
            return False, txt
        return True, ""

    def accion(self, prog, accion):
        u = SERVICIOS[prog]
        if accion == "iniciar":
            self._sudo("reset-failed", u)
            return self._sudo("enable", "--now", u)
        if accion == "detener":
            return self._sudo("disable", "--now", u)
        if accion == "reiniciar":
            self._sudo("reset-failed", u)
            ok, msg = self._sudo("enable", u)
            return self._sudo("restart", u) if ok else (ok, msg)
        return False, f"acción desconocida: {accion}"

    def apagar(self, verbo):            # "reboot" | "poweroff"
        try:
            prueba = subprocess.run(["sudo", "-n", "-l", self.cfg["systemctl"], verbo],
                                    capture_output=True, timeout=8)
        except (OSError, subprocess.SubprocessError) as e:
            return False, f"no pude usar sudo: {e}"
        if prueba.returncode != 0:
            return False, "sin permiso (vuelve a ejecutar instalar_rl.sh)"
        return True, lambda: subprocess.Popen(["sudo", "-n", self.cfg["systemctl"], verbo])

    def correr_pruebas(self, linea):
        """principal_pi.py --probar con el python del semáforo. Devuelve el código de salida."""
        script = os.path.join(AQUI, "semaforo", "principal_pi.py")
        cmd = [self.cfg["py_semaforo"], "-u", script, "--probar"]
        return _correr_y_leer(cmd, os.path.dirname(script), linea)

    # ---- mensajes de los dos servicios (journal)
    def _seguir_journal(self):
        unidades = {v: k for k, v in SERVICIOS.items()}
        while True:
            cmd = [self.cfg["journalctl"], "-f", "-n", "300", "-o", "json", "--no-pager"]
            for u in SERVICIOS.values():
                cmd += ["-u", u]
            try:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                                     errors="replace", bufsize=1)
            except OSError as e:
                self.journal_ok = False
                self.anotar("agente", f"No puedo leer los mensajes de los servicios: {e}")
                time.sleep(30)
                continue
            threading.Thread(target=self._errores_journal, args=(p,), daemon=True).start()
            for linea in p.stdout:
                try:
                    d = json.loads(linea)
                except ValueError:
                    continue
                msg = d.get("MESSAGE")
                if isinstance(msg, list):                       # bytes no UTF-8
                    msg = bytes(x & 0xFF for x in msg if isinstance(x, int)).decode("utf-8", "replace")
                if not isinstance(msg, str):
                    continue
                prog = unidades.get(str(d.get("_SYSTEMD_UNIT") or "").removesuffix(".service"))
                if prog is None:
                    prog = unidades.get(str(d.get("UNIT") or "").removesuffix(".service"), "sistema")
                try:
                    t = int(d.get("__REALTIME_TIMESTAMP")) / 1e6
                except (TypeError, ValueError):
                    t = None
                if self.journal_ok is None:
                    self.journal_ok = True
                for parte in msg.splitlines() or [""]:
                    self.anotar(prog, parte, t)
            p.wait()
            time.sleep(5)                                       # journalctl se cerró: reintento

    def _errores_journal(self, p):
        for linea in p.stderr:
            l = linea.strip()
            if not l:
                continue
            if "not seeing messages" in l or "insufficient permissions" in l.lower() or "No journal files" in l:
                self.journal_ok = False
                self.anotar("agente", "No tengo permiso para leer los mensajes de los servicios "
                                      "(vuelve a ejecutar instalar_rl.sh)")
                return


def _correr_y_leer(cmd, carpeta, linea, timeout=TIEMPO_PRUEBAS):
    try:
        p = subprocess.Popen(cmd, cwd=carpeta, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                             bufsize=1, env=dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8"))
    except OSError as e:
        linea(f"No pude ejecutar {' '.join(cmd)}: {e}")
        return -1
    reloj = threading.Timer(timeout, p.kill)
    reloj.start()
    try:
        for l in p.stdout:
            linea(l.rstrip("\r\n"))
        return p.wait()
    finally:
        reloj.cancel()


# =============================================================================
# SERVICIOS SIMULADOS (--simular: para probar la interfaz en la PC, sin la Pi)
# =============================================================================
class Simulado:
    simulado = True

    def __init__(self, anotar):
        self.anotar = anotar
        self.journal_ok = True
        self.sudo_ok = True
        self._s = {p: {"activo": "active", "habilitado": True, "desde": time.time() - 3600,
                       "reinicios": 0, "t_arranque": 0.0} for p in SERVICIOS}
        self._lock = threading.Lock()
        threading.Thread(target=self._mensajes, name="sim-mensajes", daemon=True).start()

    def revisar_sudo(self, forzar=False):
        return True

    def estado(self, prog):
        with self._lock:
            s = self._s[prog]
            if s["activo"] == "activating" and time.time() >= s["t_arranque"]:
                s["activo"], s["desde"] = "active", time.time()
                self.anotar(prog, "[LANZAR] (simulado) arrancado con: " + O.comando(prog, O.cargar()[0][prog]))
            activo = s["activo"]
            return {"instalado": True, "activo": activo,
                    "sub": {"active": "running", "activating": "start", "inactive": "dead"}.get(activo, ""),
                    "habilitado": s["habilitado"], "reinicios": s["reinicios"],
                    "pid": 4242 if activo == "active" else None,
                    "desde": s["desde"] if activo == "active" else None, "codigo": 0, "resultado": "success"}

    def accion(self, prog, accion):
        time.sleep(1.0 if accion != "detener" else 1.5)
        with self._lock:
            s = self._s[prog]
            if accion in ("iniciar", "reiniciar"):
                if accion == "reiniciar" or s["activo"] != "active":
                    s["activo"], s["t_arranque"] = "activating", time.time() + 3
                s["habilitado"] = True
            elif accion == "detener":
                s["activo"], s["habilitado"], s["desde"] = "inactive", False, None
                if prog == "semaforo":
                    self.anotar(prog, "Pines liberados (simulado): todo quedó en ROJO")
            else:
                return False, f"acción desconocida: {accion}"
        return True, ""

    def apagar(self, verbo):
        return True, lambda: self.anotar("agente", f"(simulado) aquí la Pi haría {verbo}")

    def correr_pruebas(self, linea):
        for nombre in ("cargar config.json", "Politica = entrenamiento", "Controlador: ámbar y rojo máximo",
                       "lockstep por TCP", "tiempo real con respuestas tardías", "respaldo sin conteos"):
            time.sleep(0.4)
            linea(f"OK        {nombre}")
        linea("Resultado: 6 OK, 0 fallos (simulado)")
        return 0

    def _mensajes(self):
        k = 0
        while True:
            time.sleep(1.0)
            k += 1
            opc = O.cargar()[0]
            with self._lock:
                vivos = {p: s["activo"] == "active" for p, s in self._s.items()}
            if vivos["conteo"] and k % 10 == 0:
                self.anotar("conteo", f"[ESTADO] YOLO {7.5 + (k % 7) / 10:.1f} inf/s | Cam1:{k % 6}(1.9fps) | "
                                      f"Cam2:{(k + 2) % 5}(1.9fps) | Cam3:{k % 4}(1.8fps) | Cam4:{k % 3}(1.9fps) "
                                      f"| total {k % 13} | CPU {58 + k % 5}°C")
            if vivos["conteo"] and k % 10 == 5:
                self.anotar("conteo", "[LAPTOP] video: 40.0 cuadros/s (10.0 por cámara), 1450 KB/s (11.3 Mbps)")
            if vivos["semaforo"] and (opc["semaforo"]["mostrar"] or k % 15 == 0):
                self.anotar("semaforo", f"t={k:5d}  N:{'V' if k % 60 < 30 else 'R'} S:{'V' if k % 60 < 30 else 'R'} "
                                        f"E:{'R' if k % 60 < 30 else 'V'} O:{'R' if k % 60 < 30 else 'V'}")


# =============================================================================
# CONEXIÓN CON LA LAPTOP
# =============================================================================
class Conexion:
    """Un hilo: WebSocket a ws://LAPTOP/ws/agente, reconexión, cola de salida propia (solo este
    hilo escribe en el socket). Las órdenes que llegan van a la cola del agente."""

    def __init__(self, agente, obtener_url, token):
        self.agente = agente
        self.obtener_url = obtener_url        # fn -> url actual (puede cambiar) o ""
        self.token = token
        self.conectado = False
        self.salida = queue.Queue(maxsize=1000)
        threading.Thread(target=self._correr, daemon=True, name="laptop").start()

    def enviar(self, msg):
        if not self.conectado:
            return
        try:
            self.salida.put_nowait(json.dumps(msg, separators=(",", ":"), ensure_ascii=False))
        except queue.Full:
            pass

    def _correr(self):
        try:
            from websockets.sync.client import connect
        except ImportError:
            self.agente.anotar("agente", "Falta la librería: pip install websockets")
            return
        espera, avisado = 2.0, ""
        while True:
            url = self.obtener_url()
            if not url:
                time.sleep(1)
                continue
            completa = f"{url}?token={self.token}"
            try:
                with connect(completa, open_timeout=8, close_timeout=2, compression=None,
                             max_size=2 ** 20, ping_interval=20, ping_timeout=20) as ws:
                    self.conectado = True
                    espera, avisado = 2.0, ""
                    self.agente.anotar("agente", f"Conectado a la laptop ({url})")
                    while not self.salida.empty():
                        self.salida.get_nowait()
                    self.agente.al_conectar()
                    self._sesion(ws, url)
            except Exception as e:
                motivo = f"{type(e).__name__}: {e}"
                if "403" in motivo:
                    motivo = "la laptop rechazó el token (usa el mismo en los dos lados)"
                elif "404" in motivo:
                    motivo = "el programa de la laptop es una versión sin control de la Pi"
                if motivo != avisado:
                    self.agente.anotar("agente", f"Sin conexión con la laptop {url}: {motivo}. Reintento…")
                    avisado = motivo
            finally:
                self.conectado = False
            time.sleep(espera)
            espera = min(espera * 2, 15.0)

    def _sesion(self, ws, url):
        while True:
            if self.obtener_url() != url:
                self.agente.anotar("agente", "La laptop cambió de dirección: me reconecto")
                return
            try:
                msg = ws.recv(timeout=0.2)
            except TimeoutError:
                msg = None
            if isinstance(msg, str):
                try:
                    d = json.loads(msg)
                except ValueError:
                    d = None
                if isinstance(d, dict):
                    self.agente.ordenes.put(d)
            while True:
                try:
                    ws.send(self.salida.get_nowait())
                except queue.Empty:
                    break


# =============================================================================
# AGENTE
# =============================================================================
class Agente:
    def __init__(self, simular=False, laptop=None, token=None):
        import conteo4_laptop as cfg       # solo constantes (no carga YOLO)
        self.token = cfg.LAPTOP_TOKEN if token is None else token
        self._laptop_cli = laptop
        self.ordenes = queue.Queue()
        self._log = collections.deque(maxlen=LINEAS_LOG)
        self._nuevas = collections.deque(maxlen=LINEAS_LOG)
        self._lock_log = threading.Lock()
        self.ocupado = None                # texto de la acción en curso
        self._t_estado = 0.0
        self.serv = (Simulado if simular else Systemd)(self.anotar)
        import descubrir
        self.buscador = descubrir.Buscador(self.token, log=lambda t: self.anotar("agente", t))
        self.conexion = Conexion(self, self._url_laptop, self.token)
        self._trabajo = queue.Queue()
        threading.Thread(target=self._trabajador, name="ordenes", daemon=True).start()

    # ---------------------------------------------------------------- mensajes
    def anotar(self, prog, texto, t=None):
        entrada = [round(t or _ahora(), 3), prog, str(texto)[:2000]]
        if prog == "agente":
            print(f"[AGENTE] {texto}", flush=True)
        with self._lock_log:
            self._log.append(entrada)
            self._nuevas.append(entrada)

    def _url_laptop(self):
        """ws://IP:PUERTO/ws/agente de la laptop: la de --laptop, la IP fija de las opciones del
        conteo, o la que se anuncia en la red."""
        fija = self._laptop_cli
        if fija is None:
            lap = O.cargar()[0]["conteo"]["laptop"]
            fija = lap if lap not in ("auto", "no") else None
        if fija:
            e = fija.split("://", 1)[-1].split("/", 1)[0]
            if ":" not in e:
                e += ":8000"
            return f"ws://{e}/ws/agente"
        ip = self.buscador.ip_laptop()
        return f"ws://{ip}:{self.buscador.puerto_ws}/ws/agente" if ip else ""

    def mensaje_estado(self):
        opc, aviso = O.cargar()
        programas = {}
        for p in O.PROGRAMAS:
            e = self.serv.estado(p)
            e["opciones"] = opc[p]
            e["comando"] = O.comando(p, opc[p])
            programas[p] = e
        sistema = info_sistema()
        if self.serv.simulado and sistema["temp"] is None:        # la PC no tiene /proc ni /sys
            k = int(time.time() / 7)
            sistema.update(host="pi-simulada", temp=56.0 + k % 6, ram_libre_mb=2900 - (k % 9) * 10,
                           ram_total_mb=3790, carga=[2.1, 2.3, 2.2], encendida_s=int(time.time()) % 86400,
                           throttled="0x0")
        return {"tipo": "agente", "v": VERSION, "t": _ahora(), "programas": programas,
                "sistema": sistema, "sudo": self.serv.revisar_sudo(),
                "journal": self.serv.journal_ok, "pantalla": os.path.exists("/tmp/.X11-unix/X0"),
                "aviso_opciones": aviso, "ocupado": self.ocupado, "simulado": self.serv.simulado,
                "defecto": O.DEFECTO}

    def al_conectar(self):
        self._t_estado = 0.0
        with self._lock_log:
            lineas = list(self._log)[-LINEAS_AL_CONECTAR:]
            self._nuevas.clear()
        self.conexion.enviar({"tipo": "log", "lineas": lineas, "completo": True})

    def responder(self, d, ok, msg):
        accion = d.get("accion")
        self.anotar("agente", f"{accion}: {'OK' if ok else 'ERROR'} - {msg}")
        self.conexion.enviar({"tipo": "respuesta", "id": d.get("id"), "accion": accion,
                              "programa": d.get("programa"), "ok": bool(ok), "msg": msg})

    # ---------------------------------------------------------------- órdenes
    def _trabajador(self):
        """Ejecuta las órdenes de a una (systemctl puede tardar hasta ~20 s en detener el conteo)."""
        while True:
            d = self._trabajo.get()
            try:
                self._atender(d)
            except Exception as e:                 # una orden rara no tumba al agente
                self.responder(d, False, f"{type(e).__name__}: {e}")
            finally:
                self.ocupado = None
                self._t_estado = 0.0

    def _atender(self, d):
        accion = str(d.get("accion") or "")
        prog = d.get("programa")
        nombres = {"conteo": "el conteo", "semaforo": "el semáforo", "todo": "los dos programas"}
        if accion in ("iniciar", "detener", "reiniciar"):
            if prog not in nombres:
                return self.responder(d, False, f"programa desconocido: {prog!r}")
            verbo = {"iniciar": "Iniciando", "detener": "Deteniendo", "reiniciar": "Reiniciando"}[accion]
            self.ocupado = f"{verbo} {nombres[prog]}…"
            self._t_estado = 0.0
            orden = ["conteo", "semaforo"] if prog == "todo" else [prog]
            errores = []
            for p in orden:
                ok, msg = self.serv.accion(p, accion)
                if not ok:
                    errores.append(f"{nombres[p]}: {msg}")
            if errores:
                return self.responder(d, False, "; ".join(errores))
            hecho = {"iniciar": "iniciado", "detener": "detenido", "reiniciar": "reiniciado"}[accion]
            extra = (" Queda así también al encender la Pi." if accion != "reiniciar" else "")
            sujeto = {"conteo": "Conteo", "semaforo": "Semáforo", "todo": "Conteo y semáforo"}[prog]
            plural = "s" if prog == "todo" else ""
            return self.responder(d, True, f"{sujeto} {hecho}{plural}.{extra}")
        if accion == "opciones":
            if prog not in O.PROGRAMAS:
                return self.responder(d, False, f"programa desconocido: {prog!r}")
            try:
                limpias = O.guardar(prog, d.get("opciones") or {})
            except (ValueError, OSError) as e:
                return self.responder(d, False, f"No guardé las opciones: {e}")
            self.anotar("agente", f"Opciones de {prog} guardadas: {O.comando(prog, limpias)}")
            if d.get("reiniciar"):
                self.ocupado = f"Reiniciando {nombres[prog]} con las opciones nuevas…"
                self._t_estado = 0.0
                ok, msg = self.serv.accion(prog, "reiniciar")
                if not ok:
                    return self.responder(d, False, f"Opciones guardadas, pero no pude reiniciar: {msg}")
                return self.responder(d, True, "Opciones guardadas y programa reiniciado con ellas.")
            return self.responder(d, True, "Opciones guardadas: se usan la próxima vez que arranque.")
        if accion == "probar_semaforo":
            self.ocupado = "Probando el semáforo (principal_pi.py --probar)…"
            self._t_estado = 0.0
            self.anotar("prueba", "=== principal_pi.py --probar ===")
            codigo = self.serv.correr_pruebas(lambda l: self.anotar("prueba", l))
            return self.responder(d, codigo == 0, "Todas las pruebas pasaron." if codigo == 0
                                  else f"Alguna prueba falló (código {codigo}): mira los mensajes.")
        if accion in ("reiniciar_pi", "apagar_pi"):
            if not PERMITIR_APAGAR or ES_WINDOWS and not self.serv.simulado:
                return self.responder(d, False, "Apagar/reiniciar la Pi está desactivado")
            verbo = "reboot" if accion == "reiniciar_pi" else "poweroff"
            ok, hacer = self.serv.apagar(verbo)
            if not ok:
                return self.responder(d, False, hacer)
            self.responder(d, True, "Reiniciando la Raspberry… vuelve en ~1 minuto." if verbo == "reboot"
                           else "Apagando la Raspberry… Espera ~20 s antes de desenchufarla.")
            self.conexion.enviar(self.mensaje_estado())
            time.sleep(1.5)                     # que salgan los mensajes
            hacer()
            return None
        return self.responder(d, False, f"Orden desconocida: {accion!r}")

    def recibir(self, d):
        if d.get("tipo") != "orden":
            return
        if d.get("accion") == "log":
            with self._lock_log:
                lineas = list(self._log)
            self.conexion.enviar({"tipo": "log", "lineas": lineas, "completo": True})
            return
        if self.ocupado or not self._trabajo.empty():
            self.responder(d, False, f"Espera: todavía estoy en «{self.ocupado or 'otra orden'}»")
            return
        self.ocupado = "…"
        self._trabajo.put(d)

    # ---------------------------------------------------------------- bucle
    def correr(self):
        self.anotar("agente", f"Listo ({'SIMULADO' if self.serv.simulado else 'systemd'}). "
                              f"Busco la laptop en la red…")
        while True:
            try:
                self.recibir(self.ordenes.get(timeout=0.25))
            except queue.Empty:
                pass
            if self._nuevas and self.conexion.conectado:
                with self._lock_log:
                    lineas = list(self._nuevas)
                    self._nuevas.clear()
                self.conexion.enviar({"tipo": "log", "lineas": lineas})
            elif self._nuevas and not self.conexion.conectado:
                with self._lock_log:
                    self._nuevas.clear()            # quedan en _log: se mandan al conectarse
            if self.conexion.conectado and time.monotonic() - self._t_estado >= INTERVALO_ESTADO:
                self._t_estado = time.monotonic()
                self.conexion.enviar(self.mensaje_estado())


def _sacar(nombre):
    if nombre in sys.argv:
        i = sys.argv.index(nombre)
        if i + 1 >= len(sys.argv):
            sys.exit(f"Falta el valor después de {nombre}")
        v = sys.argv[i + 1]
        del sys.argv[i:i + 2]
        return v
    return None


def main():
    laptop = _sacar("--laptop")
    token = _sacar("--token-laptop")
    simular = "--simular" in sys.argv
    if ES_WINDOWS and not simular:
        sys.exit("En Windows solo funciona con --simular (los servicios son de la Raspberry).")
    agente = Agente(simular=simular, laptop=laptop, token=token)

    def salir(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, salir)
    try:
        agente.correr()
    except KeyboardInterrupt:
        print("[AGENTE] Cerrando (los programas siguen corriendo como servicios).", flush=True)


if __name__ == "__main__":
    main()
