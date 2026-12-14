# =============================================================================
# bench_pi.py  -  Mide en TU Raspberry cuántas inferencias por segundo da YOLO (ncnn) con
# 1, 2, 3 y 4 trabajadores y con bf16, y te dice qué poner en conteo4.py / motor_ncnn.py.
#
# Uso (en la Pi, con el conteo DETENIDO para que no compitan):
#     sudo systemctl stop conteo4-rl            (si lo tienes como servicio)
#     python bench_pi.py                        (cuadro sintético: mide solo velocidad)
#     python bench_pi.py --camara 192.168.1.33:8080   (un cuadro real: también compara las
#                                                      detecciones de bf16 con las normales)
#     python bench_pi.py --segundos 15          (más largo = más exacto; por defecto 8 s)
#     sudo systemctl start conteo4-rl           (al terminar)
#
# Mira también la temperatura y si la Pi se está frenando (throttling): si pasa, las cifras
# bajan y el script te lo avisa (ponle disipador/ventilador).
# =============================================================================
import argparse
import os
import platform
import struct
import subprocess
import sys
import threading
import time

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import cv2  # noqa: E402
import numpy as np  # noqa: E402

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
from motor_ncnn import MotorNCNN, nombres_de_metadata  # noqa: E402

RUTA = os.path.join(AQUI, "modelo_5clases_ncnn_model")
cv2.setNumThreads(1)


def temperatura():
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            return int(f.read()) / 1000.0
    except (OSError, ValueError):
        return None


def mhz():
    try:
        with open("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq") as f:
            return int(f.read()) / 1000.0
    except (OSError, ValueError):
        return None


def frenada():
    """Texto si la Pi se frenó (vcgencmd get_throttled), o ''."""
    try:
        r = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=3)
        v = int(r.stdout.strip().split("=")[1], 16)
    except Exception:
        return ""
    avisos = []
    if v & 0x1 or v & 0x10000:
        avisos.append("bajo voltaje (usa la fuente oficial de 5,1 V / 3 A)")
    if v & 0x4 or v & 0x40000:
        avisos.append("se frenó por temperatura (throttling)")
    if v & 0x8 or v & 0x80000:
        avisos.append("llegó al límite de temperatura")
    return "; ".join(avisos)


def cuadro_de_prueba(camara):
    if camara:
        sys.argv = [sys.argv[0]]
        from conteo4 import armar_url
        url = armar_url(camara)
        cap = cv2.VideoCapture(url)
        ok, img = cap.read()
        cap.release()
        if not ok:
            sys.exit(f"[ERROR] No pude leer un cuadro de {url}")
        print(f"Cuadro real de {url}: {img.shape[1]}x{img.shape[0]}")
    else:
        rng = np.random.default_rng(0)
        img = cv2.GaussianBlur(rng.integers(0, 255, (360, 640, 3), dtype=np.uint8), (9, 9), 0)
        print("Cuadro sintético 640x360 (la velocidad de YOLO no depende del contenido)")
    e = 320 / max(img.shape[:2])
    return cv2.resize(img, None, fx=e, fy=e, interpolation=cv2.INTER_AREA) if e < 1 else img


def medir(n_trab, img, segundos, bf16, nc):
    motores = [MotorNCNN(RUTA, 320, 1, nc=nc, rectangular=True, bf16=bf16) for _ in range(n_trab)]
    for m in motores:
        for _ in range(2):
            m.predecir(img, 0.15)
    nucleos = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else []
    cuenta = [0] * n_trab
    fin = threading.Event()

    def correr(k, m):
        if len(nucleos) >= n_trab > 1:       # como en conteo4: normales en 1.., el 4º en el 0
            try:
                nuc = nucleos[k + 1] if k + 1 < len(nucleos) else nucleos[0]
                os.sched_setaffinity(threading.get_native_id(), {nuc})
            except (OSError, AttributeError):
                pass
        while not fin.is_set():
            m.predecir(img, 0.15)
            cuenta[k] += 1

    hilos = [threading.Thread(target=correr, args=(k, m), daemon=True) for k, m in enumerate(motores)]
    t0 = time.perf_counter()
    for h in hilos:
        h.start()
    time.sleep(segundos)
    fin.set()
    for h in hilos:
        h.join()
    dt = time.perf_counter() - t0
    return sum(cuenta) / dt


def main():
    ap = argparse.ArgumentParser(description="Velocidad de YOLO (ncnn) en esta Raspberry")
    ap.add_argument("--camara", help="IP:puerto o URL de una cámara para usar un cuadro real")
    ap.add_argument("--segundos", type=float, default=8.0)
    a = ap.parse_args()

    maq = platform.machine()
    bits = struct.calcsize("P") * 8         # [OPT] el del propio Python: con kernel de 64 bits y
                                            # sistema de 32, 'uname -m' dice aarch64 igual
    print(f"Equipo: {maq}, {os.cpu_count()} núcleos, Python {platform.python_version()} ({bits} bits)")
    try:
        import ncnn
        print(f"ncnn {getattr(ncnn, '__version__', '?')}")
    except ImportError:
        sys.exit("[ERROR] Falta ncnn: pip install ncnn")
    if bits == 32 or maq in ("armv7l", "armv6l"):
        print("[AVISO] Sistema de 32 bits: ncnn rinde MUCHO más en Raspberry Pi OS de 64 bits (aarch64).")
    img = cuadro_de_prueba(a.camara)
    nc = len(nombres_de_metadata(RUTA)) or None

    print(f"\nMidiendo {a.segundos:g} s por prueba (no toques la Pi mientras)...")
    res = {}
    for n in (1, 2, 3, 4)[:max(1, min(4, os.cpu_count() or 1))]:
        res[n] = medir(n, img, a.segundos, False, nc)
        t, f = temperatura(), mhz()
        extra = (f" | CPU {t:.0f}°C" if t else "") + (f" {f:.0f} MHz" if f else "")
        print(f"  {n} trabajador(es): {res[n]:5.1f} inf/s{extra}")
    mejor_n = max(res, key=res.get)
    bf = medir(mejor_n, img, a.segundos, True, nc)
    print(f"  {mejor_n} trabajadores + bf16: {bf:5.1f} inf/s")

    # bf16: ¿cambia lo que se detecta?
    m32 = MotorNCNN(RUTA, 320, 1, nc=nc, bf16=False).predecir(img, 0.4).boxes
    m16 = MotorNCNN(RUTA, 320, 1, nc=nc, bf16=True).predecir(img, 0.4).boxes

    print("\n================ RECOMENDACIÓN ================")
    if 4 in res and 3 in res:
        g = 100 * (res[4] / res[3] - 1)
        print(f"4 vs 3 trabajadores: {g:+.0f} %  ->  en conteo4.py deja TRABAJADOR_EXTRA = "
              f"{'True' if g > 5 else 'False'}")
        if g <= 5:
            print("   (el 4º núcleo casi no suma en esta Pi: mejor dejarlo libre para cámaras y red)")
    gb = 100 * (bf / res[mejor_n] - 1)
    if a.camara:
        print(f"bf16: {gb:+.0f} % de velocidad; detecciones {len(m32)} normal vs {len(m16)} bf16")
    else:
        print(f"bf16: {gb:+.0f} % de velocidad (usa --camara para comparar también las detecciones)")
    if gb > 8 and (not a.camara or abs(len(m32) - len(m16)) <= max(1, len(m32) // 10)):
        print("   -> vale la pena: en motor_ncnn.py pon BF16 = True (y revisa que los conteos se vean igual)")
    else:
        print("   -> no vale la pena: deja BF16 = False en motor_ncnn.py")
    usar = 4 if 4 in res and 3 in res and res[4] > res[3] * 1.05 else min(3, max(res))
    por_cam = res[usar] / 4
    print(f"Con 4 cámaras eso son ~{por_cam:.1f} análisis por segundo por cámara.")
    t = temperatura()
    if t is not None and t >= 75:
        print(f"[AVISO] CPU a {t:.0f}°C tras la prueba: con carga continua llegará a 80 °C y se frenará. "
              f"Ponle disipador + ventilador.")
    fr = frenada()
    if fr:
        print(f"[AVISO] La Pi informa: {fr}. Las cifras de arriba salen más bajas de lo que podrían.")
    print("Copia estas líneas y compártelas si quieres afinar más.")


if __name__ == "__main__":
    main()
