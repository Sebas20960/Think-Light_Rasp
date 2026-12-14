# conteo4_laptop.py
# Conteo de conteo4.py más el envío de datos y video a la aplicación de la laptop.
#   - Conteos cada segundo (se guardan si la laptop no está y se envían al reconectar).
#   - Video (JPEG de cada cámara + cajas) solo mientras la laptop lo está mostrando.
# Por defecto la laptop se encuentra sola en la red (ver descubrir.py).
#
# Uso:
#   python conteo4_laptop.py
#   python conteo4_laptop.py --laptop 192.168.1.33:8000 --token-laptop TOKEN
#   python conteo4_laptop.py --fps-video 4 --sin-pantalla
import os
import sys

# Destino: "auto" (descubrimiento por UDP), una IP ("1.2.3.4", "1.2.3.4:8000",
# "ws://.../ws/pi") o "no" para no enviar nada.
LAPTOP_URL = "auto"
LAPTOP_TOKEN = "cambia-esto"         # debe coincidir con el de la aplicación

# Máximo de cuadros de video por segundo y por cámara. Con WiFi, 4 cámaras a 10 fps
# (~1,5 MB/s) saturaban el enlace; por cable se puede subir a 10.
FPS_VIDEO_LAPTOP = 4

AQUI = os.path.dirname(os.path.abspath(__file__))
if not os.path.isfile(os.path.join(AQUI, "conteo4.py")):
    sys.exit("[ERROR] No encuentro conteo4.py: debe estar en la misma carpeta que conteo4_laptop.py.")
sys.path.insert(0, AQUI)


def url_ws(entrada, puerto_defecto=8000):
    """'1.2.3.4' -> ws://1.2.3.4:8000/ws/pi"""
    e = entrada.strip().rstrip("/")
    if not e or e.lower() in ("no", "0", "ninguno"):
        return ""
    if e.lower() == "auto":
        return "auto"
    if e.startswith(("ws://", "wss://")):
        return e if "/ws/" in e else e + "/ws/pi"
    if e.startswith("http://"):
        e = e[len("http://"):]
    host, _, ruta = e.partition("/")
    if puerto_defecto and ":" not in host:
        host = f"{host}:{puerto_defecto}"
    ruta = f"/{ruta}" if ruta else ""
    return f"ws://{host}{ruta}" + ("" if ruta.startswith("/ws/") else "/ws/pi")


def _sacar_opcion(nombre, por_defecto):
    """Extrae '--nombre valor' de sys.argv (conteo4 no reconoce estas opciones)."""
    if nombre in sys.argv:
        i = sys.argv.index(nombre)
        if i + 1 >= len(sys.argv):
            sys.exit(f"[ERROR] Falta el valor después de {nombre}")
        valor = sys.argv[i + 1]
        del sys.argv[i:i + 2]
        return valor
    return por_defecto


def main():
    laptop = url_ws(_sacar_opcion("--laptop", LAPTOP_URL))
    token = _sacar_opcion("--token-laptop", LAPTOP_TOKEN)
    fps_video = _sacar_opcion("--fps-video", None)
    fps = FPS_VIDEO_LAPTOP
    if fps_video:
        try:
            fps = max(0.0, float(fps_video))
        except ValueError:
            sys.exit(f"[ERROR] --fps-video debe ser un número (recibí '{fps_video}')")

    import conteo4
    from cliente_nube import EnvioDestinos

    destino = laptop
    if laptop == "auto":
        # la IP descubierta se usa para el envío y para las cámaras "auto:PUERTO"
        import descubrir
        buscador = descubrir.Buscador(token)
        conteo4.HOST_AUTO = buscador.ip_laptop
        destino = buscador.url_ws
        print(f"[LAPTOP] Destino: automático (busco la laptop en la red, UDP {descubrir.PUERTO}) | "
              f"video máx. {fps:g} cuadros/s por cámara")
        if buscador.esperar(4.0) is None:
            print("[LAPTOP] Aún no veo la laptop: abre el programa en ella (misma red). Sigo buscando "
                  "y mientras tanto guardo los datos.")
    elif laptop:
        host = laptop.split("//", 1)[1].split("/", 1)[0].rsplit(":", 1)[0]
        conteo4.HOST_AUTO = lambda: host
        print(f"[LAPTOP] Destino: {laptop} | video máx. {fps:g} cuadros/s por cámara")
    else:
        print("[AVISO] LAPTOP_URL vacío: corre como conteo4 normal (sin enviar nada).")

    import rl_conteos

    def extension(camaras, pub, detener, estado, lado):
        envio = EnvioDestinos([("LAPTOP", destino, token, fps)], camaras, pub) if laptop else None
        return rl_conteos.Extensiones(envio, rl_conteos.crear(camaras, pub))

    conteo4.main(extension=extension)


if __name__ == "__main__":
    main()
