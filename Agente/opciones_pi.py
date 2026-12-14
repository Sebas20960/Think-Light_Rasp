# opciones_pi.py
# Opciones de arranque de los dos programas de la Pi, guardadas en opciones_pi.json.
# El agente las modifica desde la laptop y lanzar.py las lee antes de iniciar cada programa.
# Si el archivo falta o es inválido se usan los valores de DEFECTO.
import copy
import json
import os
import re

AQUI = os.path.dirname(os.path.abspath(__file__))
RUTA = os.path.join(AQUI, "opciones_pi.json")
PROGRAMAS = ("conteo", "semaforo")
MODOS_SEMAFORO = ("tiempo_real", "lockstep")
MAX_CAMARAS = 4

DEFECTO = {
    "conteo": {
        "laptop": "auto",        # "auto" | "IP" | "IP:puerto" | "no"
        "fps_video": 4,          # máximo de cuadros de video por segundo y por cámara (1-30)
        "pantalla": False,       # ventana de video en la Pi (requiere escritorio)
        "camaras": [],           # [] = cámaras definidas en conteo4.py
    },
    "semaforo": {
        "modo": "tiempo_real",   # "tiempo_real" | "lockstep" (validación con SUMO)
        "velocidad": 1.0,        # segundos simulados por segundo real
        "sin_hardware": False,   # True = pines simulados
        "mostrar": False,        # imprime el estado de las luces cada segundo
        "duracion": 0,           # 0 = sin límite
        "host": "",              # "" = valor de semaforo/pi.json
        "puerto": 0,             # 0 = valor de semaforo/pi.json
    },
}

# Los programas se lanzan con os.execve, sin shell; basta con impedir espacios, comillas y
# valores que empiecen con "-".
_SIN_ESPACIOS = re.compile(r"^[^\s\"']+$")
_HOST = re.compile(r"^[A-Za-z0-9.\-]{1,253}$")


def _texto_seguro(valor, que, largo=300):
    v = str(valor).strip()
    if not v:
        raise ValueError(f"{que}: está vacío")
    if len(v) > largo:
        raise ValueError(f"{que}: es demasiado largo")
    if v.startswith("-"):
        raise ValueError(f"{que}: no puede empezar con '-'")
    if not _SIN_ESPACIOS.match(v):
        raise ValueError(f"{que}: no puede tener espacios ni comillas")
    return v


def _bool(valor):
    if isinstance(valor, str):
        return valor.strip().lower() in ("1", "true", "si", "sí", "yes", "on")
    return bool(valor)


def _numero(valor, que, minimo, maximo, entero=False):
    try:
        v = float(valor)
    except (TypeError, ValueError):
        raise ValueError(f"{que}: debe ser un número") from None
    if v != v or not minimo <= v <= maximo:
        raise ValueError(f"{que}: debe estar entre {minimo:g} y {maximo:g}")
    return int(round(v)) if entero else round(v, 3)


def validar(programa, opc):
    """Opciones completas y validadas de `programa`. Lanza ValueError si algún valor no es válido."""
    if programa not in PROGRAMAS:
        raise ValueError(f"programa desconocido: {programa!r}")
    if not isinstance(opc, dict):
        raise ValueError("las opciones deben ser un diccionario")
    r = copy.deepcopy(DEFECTO[programa])
    for k in opc:
        if k not in r and not str(k).startswith("_"):
            raise ValueError(f"opción desconocida para {programa}: {k!r}")
    r.update({k: v for k, v in opc.items() if k in r})
    if programa == "conteo":
        lap = str(r["laptop"]).strip() or "auto"
        if lap.lower() in ("auto", "no"):
            lap = lap.lower()
        else:
            lap = _texto_seguro(lap, "Dirección de la laptop", 120)
        r["laptop"] = lap
        r["fps_video"] = _numero(r["fps_video"], "Cuadros de video por cámara", 1, 30, entero=True)
        r["pantalla"] = _bool(r["pantalla"])
        cams = r["camaras"] or []
        if not isinstance(cams, list):
            raise ValueError("Cámaras: debe ser una lista")
        cams = [str(c).strip() for c in cams if str(c).strip()]
        if len(cams) > MAX_CAMARAS:
            raise ValueError(f"Cámaras: como máximo {MAX_CAMARAS}")
        r["camaras"] = [_texto_seguro(c, f"Cámara {i + 1}") for i, c in enumerate(cams)]
        if lap == "no" and not r["camaras"]:
            # las cámaras "auto:PUERTO" dependen de la IP de la laptop
            raise ValueError("Con 'No enviar a la laptop' tienes que escribir las cámaras "
                             "(las automáticas son las de la laptop)")
    else:
        modo = str(r["modo"]).strip()
        if modo not in MODOS_SEMAFORO:
            raise ValueError(f"Modo del semáforo: debe ser uno de {', '.join(MODOS_SEMAFORO)}")
        r["modo"] = modo
        r["velocidad"] = _numero(r["velocidad"], "Velocidad", 0, 100)
        if modo == "tiempo_real" and r["velocidad"] <= 0:
            raise ValueError("Velocidad 0 (sin pausas) solo sirve en lockstep: en tiempo real usa 1")
        r["sin_hardware"] = _bool(r["sin_hardware"])
        r["mostrar"] = _bool(r["mostrar"])
        r["duracion"] = _numero(r["duracion"] or 0, "Duración", 0, 30 * 24 * 3600, entero=True)
        host = str(r["host"] or "").strip()
        if host and not _HOST.match(host):
            raise ValueError("Dirección de la fuente de conteos: solo letras, números, '.' y '-'")
        r["host"] = host
        r["puerto"] = _numero(r["puerto"] or 0, "Puerto de la fuente", 0, 65535, entero=True)
    return r


def cargar():
    """Devuelve (opciones de ambos programas, aviso o None). Ante un error usa DEFECTO."""
    avisos = []
    try:
        with open(RUTA, encoding="utf-8") as f:
            crudo = json.load(f)
        if not isinstance(crudo, dict):
            raise ValueError("no es un diccionario")
    except FileNotFoundError:
        crudo = {}
    except (OSError, ValueError) as e:
        avisos.append(f"no pude leer {os.path.basename(RUTA)} ({e}): uso las opciones normales")
        crudo = {}
    r = {}
    for p in PROGRAMAS:
        try:
            r[p] = validar(p, crudo.get(p) or {})
        except ValueError as e:
            avisos.append(f"{p}: {e}. Uso las opciones normales")
            r[p] = copy.deepcopy(DEFECTO[p])
    return r, ("; ".join(avisos) or None)


def guardar(programa, opc):
    """Valida y guarda las opciones de un programa. La escritura es atómica."""
    limpias = validar(programa, opc)
    todo, _ = cargar()
    todo[programa] = limpias
    tmp = RUTA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(todo, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, RUTA)
    return limpias


def argumentos(programa, opc, pantalla_ok=True):
    """Argumentos de línea de comandos para `programa`."""
    if programa == "conteo":
        a = ["--laptop", opc["laptop"], "--fps-video", str(opc["fps_video"]),
             "--pantalla" if (opc["pantalla"] and pantalla_ok) else "--sin-pantalla"]
        return a + list(opc["camaras"])
    a = ["--modo", opc["modo"], "--velocidad", f"{opc['velocidad']:g}"]
    if opc["sin_hardware"]:
        a.append("--sin-hardware")
    if opc["mostrar"]:
        a.append("--mostrar")
    if opc["duracion"]:
        a += ["--duracion", str(opc["duracion"])]
    if opc["host"]:
        a += ["--host", opc["host"]]
    if opc["puerto"]:
        a += ["--puerto", str(opc["puerto"])]
    return a


def comando(programa, opc):
    """Comando equivalente en texto, para mostrarlo en la laptop."""
    script = "conteo4_laptop.py" if programa == "conteo" else "semaforo/principal_pi.py"
    py = "python" if programa == "conteo" else "python3"
    return " ".join([py, script, *argumentos(programa, opc)])


if __name__ == "__main__":
    o, aviso = cargar()
    if aviso:
        print("AVISO:", aviso)
    for p in PROGRAMAS:
        print(f"{p:9s}", comando(p, o[p]))
