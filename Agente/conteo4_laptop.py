# =============================================================================
# conteo4_laptop.py  -  conteo4 + envío de datos y video al programa de escritorio de la
# LAPTOP (misma red local, protocolo v2). Versión SIN AWS.
#
# Es EXACTAMENTE conteo4.py (mismas cámaras, opciones y teclas) con el envío añadido:
#   - cada 1 s manda los conteos (si la laptop está cerrada, los guarda y los manda al volver);
#   - video (JPEG original de cada cámara + cajas de YOLO) SOLO mientras alguien lo mira en
#     el programa: con el video en pausa o la ventana cerrada, la Pi no gasta nada en video.
# conteo4.py, cliente_nube.py y modelo_5clases_ncnn_model/ deben estar en ESTA misma carpeta.
#
# [AUTO] Por defecto NO hay que escribir ninguna IP: la Pi encuentra sola la laptop en la red
# (el programa de la laptop se anuncia cada segundo; ver descubrir.py), tanto para mandarle los
# datos como para leer sus cámaras simuladas ("auto:8080"... en CAMARAS de conteo4.py).
#
# Uso (en la Raspberry):
#     python conteo4_laptop.py                                 (automático: busca la laptop)
#     python conteo4_laptop.py --laptop 192.168.1.33:8000 --token-laptop cambia-esto
#     python conteo4_laptop.py --laptop 192.168.1.33 IP:8080 IP:8081 IP:8082 IP:8083
#     python conteo4_laptop.py --fps-video 6 ...               (tope de cuadros/s por cámara)
#     python conteo4_laptop.py --laptop localhost ../laptop/videos/prueba_1.mp4   (prueba en la PC)
#     python conteo4_laptop.py --sin-pantalla ...              (sin ventana; ya es lo normal)
# Requisito extra: pip install websockets
# =============================================================================
import os
import sys

# ---- CONFIGURACIÓN DEL DESTINO -----------------------------------------------
# Laptop con el programa de escritorio (laptop/interfaz), en la misma red.
# "auto" (recomendado) = la Pi la encuentra sola en la red, aunque el router le cambie la IP.
# Si tu red bloquea el anuncio (algunas redes de universidad/empresa lo hacen), pon la IP fija:
# "1.2.3.4", "1.2.3.4:8000" o "ws://.../ws/pi" (sin puerto usa 8000). La IP actual de la laptop
# la muestra el programa en la pestaña "Conexión". "no" = no mandar nada.
LAPTOP_URL = "auto"
LAPTOP_TOKEN = "cambia-esto"         # el mismo token que tiene el programa (pestaña Conexión)

# Tope de cuadros de video por segundo POR CÁMARA (el programa puede pedir menos).
# Cada cuadro es el JPEG original de la cámara (~30-47 KB a 640x360): la Pi solo copia
# bytes, casi sin CPU. 4 cám x 10 cuadros/s ≈ 1,5 MB/s: con el WiFi de la Pi eso saturaba la red
# (medido el 14-dic-2026: "RED AL TOPE" y video con hasta 2,6 s de atraso). 4 cuadros/s ≈ 0,6 MB/s.
# Por cable Ethernet se puede subir a 10.
FPS_VIDEO_LAPTOP = 4
# -----------------------------------------------------------------------------

AQUI = os.path.dirname(os.path.abspath(__file__))
if not os.path.isfile(os.path.join(AQUI, "conteo4.py")):
    sys.exit("[ERROR] No encuentro conteo4.py: debe estar en la misma carpeta que conteo4_laptop.py.")
sys.path.insert(0, AQUI)


def url_ws(entrada, puerto_defecto=8000):
    """'1.2.3.4' -> ws://1.2.3.4:8000/ws/pi ; '1.2.3.4:9000' -> ws://1.2.3.4:9000/ws/pi."""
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
    """Lee y QUITA '--nombre valor' de sys.argv (conteo4 no conoce estas opciones)."""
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
        # [AUTO] la laptop se encuentra sola (descubrir.py): su IP sirve para el envío y para
        # las cámaras "auto:PUERTO"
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
        conteo4.HOST_AUTO = lambda: host            # cámaras "auto:PUERTO" = esa misma laptop
        print(f"[LAPTOP] Destino: {laptop} | video máx. {fps:g} cuadros/s por cámara")
    else:
        print("[AVISO] LAPTOP_URL vacío: corre como conteo4 normal (sin enviar nada).")

    import rl_conteos

    def extension(camaras, pub, detener, estado, lado):
        envio = EnvioDestinos([("LAPTOP", destino, token, fps)], camaras, pub) if laptop else None
        return rl_conteos.Extensiones(envio, rl_conteos.crear(camaras, pub))   # + semáforo (RL)

    conteo4.main(extension=extension)


if __name__ == "__main__":
    main()
