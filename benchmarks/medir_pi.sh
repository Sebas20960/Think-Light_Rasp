#!/usr/bin/env bash
# =============================================================================
# medir_pi.sh  -  Mide el rendimiento de la Raspberry y sube los resultados a GitHub.
#
#   bash benchmarks/medir_pi.sh bench [IP:puerto]   1) velocidad de YOLO (detiene el conteo y el
#                                                      semáforo mientras mide y los vuelve a dejar
#                                                      como estaban). IP:puerto = una cámara del
#                                                      simulador de la laptop (opcional).
#   bash benchmarks/medir_pi.sh real                2) uso real con el sistema completo corriendo
#                                                      (cámaras + semáforo, unos 3 min encendido)
#   bash benchmarks/medir_pi.sh subir               3) sube los resultados a GitHub
#
# Los resultados quedan en la carpeta benchmarks/ del repositorio, sin importar desde qué
# carpeta se ejecute.
# =============================================================================
set -u
AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(dirname "$AQUI")"
SERVICIOS="conteo4-rl semaforo-rl"
UNIDAD=/etc/systemd/system/conteo4-rl.service

# Carpeta instalada (Agente o Sin_Agente) y su python, leídos del servicio del conteo
DIR=""; PY=""
if [ -f "$UNIDAD" ]; then
    DIR="$(sed -n 's/^WorkingDirectory=//p' "$UNIDAD" | head -1)"
    PY="$(sed -n 's/^ExecStart=//p' "$UNIDAD" | tail -1 | awk '{print $1}')"
fi
if [ -z "$DIR" ] || [ ! -f "$DIR/bench_pi.py" ]; then
    if [ -d "$REPO/Agente" ]; then DIR="$REPO/Agente"; else DIR="$REPO/Sin_Agente"; fi
fi
if [ -z "$PY" ] || [ ! -x "$PY" ]; then
    if [ -x "$HOME/yolo_env/bin/python" ]; then PY="$HOME/yolo_env/bin/python"; else PY="$(command -v python3)"; fi
fi

vc() { command -v vcgencmd > /dev/null && vcgencmd "$@" || echo "(vcgencmd no disponible)"; }

info_pi() {
    echo "== fecha ==";       date
    echo "== modelo ==";      tr -d '\0' < /proc/device-tree/model 2>/dev/null; echo
    echo "== sistema ==";     uname -a; head -3 /etc/os-release
    echo "== memoria ==";     free -h
    echo "== temperatura =="; vc measure_temp
    echo "== frenado ==";     vc get_throttled
    echo "== frecuencias =="; vc get_config arm_freq; vc measure_clock arm
    echo "== carpeta y python =="; echo "$DIR"; echo "$PY"
}

modo="${1:-}"
case "$modo" in
bench)
    CAM="${2:-}"
    ACTIVOS=""
    for s in $SERVICIOS; do
        if systemctl is-active --quiet "$s"; then ACTIVOS="$ACTIVOS $s"; fi
    done
    if [ -n "$ACTIVOS" ]; then
        echo "==> Deteniendo mientras mide:$ACTIVOS"
        sudo systemctl stop $ACTIVOS
    fi
    echo "==> Benchmark con $PY en $DIR (tarda unos minutos)..."
    ARGS="--segundos 15"
    [ -n "$CAM" ] && ARGS="$ARGS --camara $CAM"
    ( cd "$DIR" && "$PY" bench_pi.py $ARGS ) 2>&1 | tee "$AQUI/bench.txt"
    info_pi > "$AQUI/info_pi.txt" 2>&1
    if [ -n "$ACTIVOS" ]; then
        echo "==> Volviendo a encender:$ACTIVOS"
        sudo systemctl start $ACTIVOS
    fi
    echo
    echo "Listo: $AQUI/bench.txt y $AQUI/info_pi.txt"
    ;;
real)
    for s in $SERVICIOS; do
        if ! systemctl is-active --quiet "$s"; then
            echo "[AVISO] $s no está corriendo: inicia el sistema (botón Iniciar sistema en la laptop o 'semaforo reiniciar'),"
            echo "        deja las cámaras del simulador encendidas unos 3 minutos y vuelve a correr esto."
        fi
    done
    {
        info_pi
        echo "== procesos que más CPU usan =="; ps aux --sort=-%cpu | head -12
        echo "== carga (top) ==";               top -b -n 1 | head -15
        for s in $SERVICIOS; do
            echo "== $s (últimos 5 min) =="
            sudo journalctl -u "$s" --since "5 min ago" --no-pager | tail -80
        done
    } > "$AQUI/uso_real.txt" 2>&1
    echo "Listo: $AQUI/uso_real.txt"
    ;;
subir)
    cd "$REPO" || exit 1
    git pull --rebase --autostash || { echo "[ERROR] git pull falló: revisa el mensaje de arriba"; exit 1; }
    git add benchmarks
    if git diff --cached --quiet; then
        echo "No hay resultados nuevos para subir."
        exit 0
    fi
    git commit -m "Resultados del benchmark en la Pi ($(date +%Y-%m-%d))"
    git push && echo "Subido a GitHub."
    ;;
*)
    sed -n '3,14p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
