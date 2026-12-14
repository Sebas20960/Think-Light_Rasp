#!/usr/bin/env python3
# =============================================================================
# lanzar.py  -  Arranca un programa de la Pi con las opciones guardadas en opciones_pi.json.
#
# Lo usan los servicios que crea instalar_rl.sh:
#     conteo4-rl   ->  <python de YOLO> lanzar.py conteo
#     semaforo-rl  ->  /usr/bin/python3 lanzar.py semaforo
# Lee las opciones, arma el comando y se REEMPLAZA por el programa (os.execv): el servicio
# queda con el mismo proceso, así que Ctrl+C / systemctl stop le llegan directo (el semáforo
# pone todo en ROJO y suelta los pines antes de salir).
#
# A mano (para ver qué se ejecutaría, sin ejecutarlo):
#     python3 lanzar.py conteo --mostrar-comando
# Solo Python estándar.
# =============================================================================
import os
import subprocess
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import opciones_pi as O   # noqa: E402

PRUEBA_VENTANA = ("import cv2\n"
                  "cv2.namedWindow('prueba', cv2.WINDOW_NORMAL)\n"
                  "cv2.waitKey(1)\n"
                  "cv2.destroyAllWindows()\n")


def _log(txt):
    print(f"[LANZAR] {txt}", flush=True)


def preparar_pantalla(entorno):
    """Prepara DISPLAY para abrir la ventana del video en el escritorio de la Pi.
    Un servicio no tiene escritorio: si se abre una ventana sin uno, Qt cierra el programa de
    golpe y el servicio entraría en un ciclo de reinicios. Por eso se PRUEBA antes en un
    proceso aparte; si falla, se sigue sin ventana. Devuelve (ok, motivo)."""
    if not os.path.exists("/tmp/.X11-unix/X0"):
        return False, "no hay un escritorio abierto en la Pi (inicia sesión en el escritorio)"
    entorno["DISPLAY"] = entorno.get("DISPLAY") or ":0"
    xauth = os.path.expanduser("~/.Xauthority")
    if "XAUTHORITY" not in entorno and os.path.isfile(xauth):
        entorno["XAUTHORITY"] = xauth
    entorno.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    try:
        r = subprocess.run([sys.executable, "-c", PRUEBA_VENTANA], env=entorno, timeout=25,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           errors="replace")
    except (OSError, subprocess.SubprocessError) as e:
        r = None
        motivo = str(e)
    else:
        motivo = (r.stdout or "").strip().splitlines()[-1:] or [f"código {r.returncode}"]
        motivo = motivo[0][:200]
    if r is None or r.returncode != 0:
        entorno.pop("DISPLAY", None)
        return False, f"no se pudo abrir una ventana en el escritorio ({motivo})"
    return True, ""


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in O.PROGRAMAS:
        sys.exit(f"Uso: python3 lanzar.py {{{'|'.join(O.PROGRAMAS)}}} [--mostrar-comando]")
    programa = sys.argv[1]
    solo_mostrar = "--mostrar-comando" in sys.argv[2:]
    todo, aviso = O.cargar()
    if aviso:
        _log(f"AVISO: {aviso}")
    opc = todo[programa]
    entorno = dict(os.environ, PYTHONUNBUFFERED="1")

    if programa == "conteo":
        script = os.path.join(AQUI, "conteo4_laptop.py")
        carpeta = AQUI
        pantalla_ok = False
        if opc["pantalla"] and not solo_mostrar:
            pantalla_ok, motivo = preparar_pantalla(entorno)
            if not pantalla_ok:
                _log(f"AVISO: pediste la ventana de video en la Pi, pero {motivo}. Sigo SIN ventana.")
        args = O.argumentos(programa, opc, pantalla_ok=pantalla_ok or solo_mostrar)
    else:
        script = os.path.join(AQUI, "semaforo", "principal_pi.py")
        carpeta = os.path.dirname(script)
        args = O.argumentos(programa, opc)

    cmd = [sys.executable, "-u", script, *args]
    _log(f"{programa}: {O.comando(programa, opc) if solo_mostrar else ' '.join(cmd[2:])}")
    if solo_mostrar:
        return
    if not os.path.isfile(script):
        sys.exit(f"[LANZAR] No encuentro {script}")
    os.chdir(carpeta)
    sys.stdout.flush()
    os.execve(sys.executable, cmd, entorno)


if __name__ == "__main__":
    main()
