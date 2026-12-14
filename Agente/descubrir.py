# =============================================================================
# descubrir.py  -  La Raspberry encuentra SOLA la laptop en la red local: no hay que escribir
# su IP en ningún lado.
#
# El programa de la laptop (laptop/interfaz) anuncia cada segundo por UDP broadcast, puerto
# 37020: "soy el Monitor de tráfico, recibo en el puerto 8000". Aquí se escucha ese anuncio y
# se toma la IP de quien lo mandó (la que la Pi de verdad puede alcanzar, aunque la laptop
# tenga varias redes). Si el router le cambia la IP a la laptop, la Pi se entera sola.
#
# El anuncio NO lleva el token, solo una huella de él: la Pi solo acepta laptops con el MISMO
# token (así dos grupos en la misma red no se mezclan).
#
# Lo usa conteo4_laptop.py cuando LAPTOP_URL = "auto" y las cámaras "auto:8080"... de conteo4.py.
# Solo Python estándar.
# =============================================================================
import hashlib
import json
import socket
import threading
import time

PUERTO = 37020
TIPO = "monitor_trafico"
OLVIDAR_S = 10.0          # si la laptop actual calla esto, se acepta otra (u otra IP de la misma)


def huella(token):
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()[:16]


class Buscador:
    def __init__(self, token, log=print):
        self._huella = huella(token)
        self._log = log
        self._lock = threading.Lock()
        self.ip = None            # IP de la laptop (None = aún no la encuentro)
        self.puerto_ws = 8000
        self.nombre = None
        self._t = 0.0             # último anuncio aceptado (monotonic)
        self._otro_token = None   # aviso: hay una laptop pero con otro token
        threading.Thread(target=self._escuchar, name="descubrir", daemon=True).start()

    def _escuchar(self):
        while True:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("", PUERTO))
                break
            except OSError as e:
                self._log(f"[RED] No pude escuchar el puerto UDP {PUERTO} ({e}). Reintento en 5 s.")
                time.sleep(5)
        while True:
            try:
                datos, (ip, _) = s.recvfrom(2048)
                msg = json.loads(datos.decode("utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                continue
            if not isinstance(msg, dict) or msg.get("tipo") != TIPO:
                continue
            if msg.get("clave") != self._huella:
                if self._otro_token != ip:
                    self._otro_token = ip
                    self._log(f"[RED] Hay un Monitor de tráfico en {ip} pero con OTRO token: lo ignoro "
                              f"(usa el mismo token en la laptop y en la Pi).")
                continue
            try:
                puerto = int(msg.get("ws") or 8000)
            except (TypeError, ValueError):
                continue
            ahora = time.monotonic()
            with self._lock:
                if self.ip == ip or self.ip is None or ahora - self._t > OLVIDAR_S:
                    nueva = (ip, puerto) != (self.ip, self.puerto_ws)
                    self.ip, self.puerto_ws, self._t = ip, puerto, ahora
                    self.nombre = str(msg.get("nombre") or "")[:40]
                else:
                    nueva = False
            if nueva:
                self._log(f"[RED] Laptop encontrada: {ip} ({self.nombre or 'sin nombre'}), "
                          f"recibe en el puerto {puerto}")

    def ip_laptop(self):
        """IP de la laptop o None si todavía no la encontré (se mantiene la última conocida)."""
        with self._lock:
            return self.ip

    def url_ws(self):
        """ws://IP:PUERTO/ws/pi de la laptop, o None."""
        with self._lock:
            return f"ws://{self.ip}:{self.puerto_ws}/ws/pi" if self.ip else None

    def esperar(self, segundos):
        fin = time.monotonic() + segundos
        while time.monotonic() < fin and self.ip_laptop() is None:
            time.sleep(0.2)
        return self.ip_laptop()
