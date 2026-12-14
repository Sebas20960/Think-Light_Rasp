# =============================================================================
# opciones_pi.py  -  Opciones (modos) con las que arrancan los dos programas de la Pi.
#
# Se guardan en opciones_pi.json (junto a este archivo). Las cambia el AGENTE cuando eliges
# otra opción en la laptop (Modo avanzado -> pestaña Raspberry); también puedes editar el
# JSON a mano. Las lee lanzar.py justo antes de arrancar cada programa:
#
#   conteo   -> conteo4_laptop.py  --laptop ... --fps-video ... --sin-pantalla|--pantalla [cámaras]
#   semaforo -> semaforo/principal_pi.py --modo ... --velocidad ... [--sin-hardware] [--mostrar]
#                                         [--duracion S] [--host H] [--puerto P]
#
# Si el archivo no existe o tiene un error, se usan las opciones normales (DEFECTO) y se avisa.
# Solo Python estándar (lo usa también el python del sistema, el del semáforo).
# =============================================================================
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
        "laptop": "auto",        # "auto" = la encuentra sola | "IP" o "IP:puerto" | "no" = no enviar
        "fps_video": 4,          # tope de cuadros de video por segundo y por cámara (1..30). Con 10
                                 # el WiFi de la Pi se saturaba (RED AL TOPE, video con 2 s de atraso)
        "pantalla": False,       # ventana con el video en la Pi (solo con el escritorio abierto)
        "camaras": [],           # [] = las de CAMARAS en conteo4.py (las 4 simuladas de la laptop)
    },
    "semaforo": {
        "modo": "tiempo_real",   # "tiempo_real" (uso real) | "lockstep" (validar contra SUMO)
        "velocidad": 1.0,        # s del semáforo por s real (1 = reloj real; 0 solo en lockstep)
        "sin_hardware": False,   # True = pines simulados (no mueve los LEDs)
        "mostrar": False,        # una línea por segundo con la luz de cada calle
        "duracion": 0,           # 0 = sin fin; N = se detiene a los N s (y no se reinicia solo)
        "host": "",              # "" = el de semaforo/pi.json (127.0.0.1)
        "puerto": 0,             # 0 = el de semaforo/pi.json (5050)
    },
}

# Los programas se lanzan con os.execve (lista de argumentos, sin shell): basta con que no haya
# espacios ni comillas y que nada empiece con "-" (no se puede colar otra opción).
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
    """Devuelve las opciones de `programa` completas y limpias (con las de DEFECTO para lo que
    falte). Lanza ValueError con un mensaje claro si algo no vale."""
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
            # las cámaras "auto:8080"... usan la IP de la laptop: sin laptop no hay de dónde leer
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
    """(opciones completas de los dos programas, aviso o None). Nunca falla: ante cualquier
    problema usa DEFECTO para el programa afectado y lo dice en el aviso."""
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
    """Valida y guarda las opciones de UN programa (conserva las del otro). Devuelve las
    opciones limpias. Escritura atómica: un corte de luz no deja el archivo a medias."""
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
    """Lista de argumentos de la consola para `programa` con estas opciones (ya validadas)."""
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
    """Texto del comando equivalente (para mostrarlo en la laptop)."""
    script = "conteo4_laptop.py" if programa == "conteo" else "semaforo/principal_pi.py"
    py = "python" if programa == "conteo" else "python3"
    return " ".join([py, script, *argumentos(programa, opc)])


if __name__ == "__main__":                       # python3 opciones_pi.py -> muestra lo actual
    o, aviso = cargar()
    if aviso:
        print("AVISO:", aviso)
    for p in PROGRAMAS:
        print(f"{p:9s}", comando(p, o[p]))
