#!/usr/bin/env bash
# =============================================================================
# instalar_rl.sh  -  RL_CV_laptop_automatica: deja TODO funcionando solo en la Raspberry.
#
# Crea 3 servicios (se reviven solos si se caen). Al encender la Pi SOLO arranca el agente: el
# conteo y el semáforo esperan a que los inicies con el botón "Iniciar sistema" de la laptop
# (o "semaforo iniciar" en la Pi).
#   conteo4-rl   el CONTEO con YOLO   (lanzar.py conteo   -> conteo4_laptop.py + opciones)
#   semaforo-rl  el SEMÁFORO con RL   (lanzar.py semaforo -> semaforo/principal_pi.py + opciones)
#   agente-rl    el CONTROL REMOTO: la laptop prende/apaga/reinicia los dos de arriba, cambia
#                sus opciones (modos) y ve sus mensajes (Modo avanzado -> pestaña Raspberry)
# Las opciones de cada programa están en opciones_pi.json (las cambia la laptop).
#
# Uso (en la Pi, con el entorno virtual de YOLO ACTIVADO si usas uno):
#     source ~/yolo_env/bin/activate        # (el nombre de tu entorno)
#     cd ~/RL_CV_laptop_automatica/raspberry
#     bash instalar_rl.sh
#
# Qué más hace:
#   - Comprueba el python de YOLO (ncnn, OpenCV, websockets) y el del semáforo (python3 del
#     sistema con numpy y gpiozero; si faltan, los instala con apt).
#   - Permiso de sudo SIN clave SOLO para estas órdenes (/etc/sudoers.d/rl-agente):
#     systemctl start/stop/restart/reset-failed de conteo4-rl y semaforo-rl, reboot y
#     poweroff. Nada más.
#   - Atajo "semaforo" (/usr/local/bin/semaforo): los comandos de modo.sh desde cualquier
#     carpeta. "semaforo ayuda" muestra la lista.
#   - Apaga los servicios viejos (conteo4, conteo4-laptop, conteo4-agente…): con dos conteos
#     se contaría dos veces y chocarían en el puerto 5050.
# Volver a ejecutarlo es seguro (actualiza los servicios y conserva las opciones).
# =============================================================================
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
USUARIO="$(id -un)"

if [ -n "${VIRTUAL_ENV:-}" ]; then PY="$VIRTUAL_ENV/bin/python"; else PY="${PYTHON:-$(command -v python3)}"; fi
PY_SEM="/usr/bin/python3"

# ¿Es una Raspberry Pi? En otro Linux (p. ej. una máquina virtual) no hay pines GPIO ni grupo
# gpio: el semáforo corre con luces simuladas (--sin-hardware) y no se toca el grupo gpio.
ES_PI=0
if tr -d '\0' < /proc/device-tree/model 2>/dev/null | grep -qi raspberry; then ES_PI=1; fi
if [ "$ES_PI" = 0 ]; then
    echo "[AVISO] Esto no es una Raspberry Pi: no hay pines GPIO. El semáforo usará luces simuladas (--sin-hardware)."
fi
SC="$(command -v systemctl)"
echo "==> Python de YOLO y del agente: $PY"
echo "==> Python del semáforo:         $PY_SEM"

if ! "$PY" -c "import cv2, numpy, yaml, ncnn, websockets" 2>/dev/null; then
    echo "[ERROR] Al python de YOLO le faltan librerías. Activa el entorno de YOLO y:  TMPDIR=/var/tmp pip install --no-cache-dir -r requirements.txt"
    exit 1
fi
if ! "$PY" -c "import lap" 2>/dev/null; then
    echo "[AVISO] Falta 'lap' (ByteTrack). Funciona igual con scipy o sin él, pero para IDs idénticos:  TMPDIR=/var/tmp pip install --no-cache-dir lap"
fi
PAQUETES=""
"$PY_SEM" -c "import numpy" 2>/dev/null || PAQUETES="python3-numpy"
if [ "$ES_PI" = 1 ]; then "$PY_SEM" -c "import gpiozero" 2>/dev/null || PAQUETES="$PAQUETES python3-gpiozero"; fi
if [ -n "$PAQUETES" ]; then
    echo "==> Instalando para el semáforo (apt): $PAQUETES..."
    sudo apt-get update -qq
    sudo apt-get install -y -qq $PAQUETES
fi
REINICIAR_PI=0
if [ "$ES_PI" = 1 ] && getent group gpio > /dev/null && ! id -nG "$USUARIO" | grep -qw gpio; then
    echo "==> Agregando $USUARIO al grupo gpio (para manejar los pines)..."
    sudo usermod -aG gpio "$USUARIO"
    REINICIAR_PI=1
fi

# ---- servicios viejos
for s in conteo4 conteo4-aws conteo4-laptop conteo4-nube conteo4-agente; do
    if systemctl list-unit-files 2>/dev/null | grep -q "^$s\.service"; then
        echo "==> Apagando el servicio viejo $s..."
        sudo systemctl disable --now "$s" || true
    fi
done

# ---- opciones (si no existen, las normales)
if [ ! -f "$DIR/opciones_pi.json" ]; then
    "$PY_SEM" - "$DIR" <<'EOF'
import json, sys
sys.path.insert(0, sys.argv[1])
import opciones_pi as O
with open(O.RUTA, "w", encoding="utf-8") as f:
    json.dump(O.DEFECTO, f, ensure_ascii=False, indent=2)
print("==> Creado opciones_pi.json con las opciones normales")
EOF
fi
# Sin pines GPIO (no es una Pi): el semáforo siempre con luces simuladas
if [ "$ES_PI" = 0 ]; then
    "$PY_SEM" - "$DIR" <<'PYEOF'
import sys
sys.path.insert(0, sys.argv[1])
import opciones_pi as O
todo, _ = O.cargar()
sem = todo["semaforo"]
if not sem.get("sin_hardware"):
    sem["sin_hardware"] = True
    O.guardar("semaforo", sem)
    print("==> No es una Raspberry Pi: activé 'Sin hardware' (luces simuladas) en opciones_pi.json")
PYEOF
fi
cat > "$DIR/agente_config.json" <<EOF
{"systemctl": "$SC", "py_semaforo": "$PY_SEM", "py_conteo": "$PY"}
EOF

# ---- 1) conteo
echo "==> Creando el servicio conteo4-rl..."
sudo tee /etc/systemd/system/conteo4-rl.service > /dev/null <<EOF
[Unit]
Description=Conteo YOLO + enlace con el semaforo RL (RL_CV_laptop_automatica)
After=network-online.target
Wants=network-online.target

[Service]
User=$USUARIO
WorkingDirectory=$DIR
Environment=PYTHONUNBUFFERED=1
ExecStart=$PY $DIR/lanzar.py conteo
SyslogIdentifier=conteo
# YOLO con prioridad algo menor: el semáforo nunca debe esperar por él
Nice=5
Restart=always
RestartSec=5
KillSignal=SIGINT
TimeoutStopSec=20

[Install]
WantedBy=multi-user.target
EOF

# ---- 2) semáforo
echo "==> Creando el servicio semaforo-rl..."
sudo tee /etc/systemd/system/semaforo-rl.service > /dev/null <<EOF
[Unit]
Description=Semaforo con RL (principal_pi.py) - conteos de YOLO por 127.0.0.1:5050
After=conteo4-rl.service

[Service]
User=$USUARIO
WorkingDirectory=$DIR/semaforo
Environment=PYTHONUNBUFFERED=1
ExecStart=$PY_SEM $DIR/lanzar.py semaforo
SyslogIdentifier=semaforo
# prioridad de CPU ALTA: el reloj de 1 s (ámbar, verdes) no debe atrasarse aunque YOLO
# use los 4 núcleos
Nice=-10
# SIGINT = Ctrl+C: principal_pi.py pone todo en ROJO y suelta los pines antes de salir
KillSignal=SIGINT
TimeoutStopSec=10
Restart=always
RestartSec=5
# código 0 = terminó bien (p. ej. la opción "Detener a los N s"): no se reinicia solo
RestartPreventExitStatus=0

[Install]
WantedBy=multi-user.target
EOF

# ---- 3) agente (control remoto desde la laptop)
echo "==> Creando el servicio agente-rl..."
sudo tee /etc/systemd/system/agente-rl.service > /dev/null <<EOF
[Unit]
Description=Agente RL_CV: control de la Pi desde el programa de la laptop
After=network-online.target
Wants=network-online.target

[Service]
User=$USUARIO
# para leer los mensajes de los dos servicios (journalctl)
SupplementaryGroups=systemd-journal
WorkingDirectory=$DIR
Environment=PYTHONUNBUFFERED=1
ExecStart=$PY $DIR/agente.py
SyslogIdentifier=agente
Nice=10
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# ---- permiso de sudo sin clave, SOLO para estas órdenes
echo "==> Permiso para que el agente maneje los servicios (/etc/sudoers.d/rl-agente)..."
CMDS=""
for u in conteo4-rl semaforo-rl; do
    for a in "start" "stop" "restart" "reset-failed"; do
        CMDS="$CMDS, $SC $a $u"
    done
done
CMDS="$CMDS, $SC reboot, $SC poweroff"
TMP="$(mktemp)"
printf '# Creado por instalar_rl.sh (RL_CV_laptop_automatica): el agente maneja los servicios sin clave\n%s ALL=(root) NOPASSWD: %s\n' \
    "$USUARIO" "${CMDS#, }" > "$TMP"
if sudo visudo -cf "$TMP" > /dev/null; then
    sudo install -m 0440 -o root -g root "$TMP" /etc/sudoers.d/rl-agente
else
    echo "[ERROR] El permiso de sudo salió mal: no lo instalo (los botones de la laptop no funcionarán)."
fi
rm -f "$TMP"

sudo systemctl daemon-reload
# ---- atajo "semaforo": los comandos de modo.sh desde cualquier carpeta (semaforo ayuda)
printf '#!/usr/bin/env bash\n# Creado por instalar_rl.sh: atajo para %s/modo.sh\nexec bash "%s/modo.sh" "$@"\n' \
    "$DIR" "$DIR" | sudo tee /usr/local/bin/semaforo > /dev/null
sudo chmod 755 /usr/local/bin/semaforo
echo "==> Atajo creado: semaforo ayuda  (lista de comandos)"
# el agente arranca al encender la Pi; el conteo y el semáforo NO (los inicia la laptop). Si ya
# estaban corriendo, se reinician para tomar los servicios nuevos; si no, siguen apagados.
for s in conteo4-rl semaforo-rl; do
    sudo systemctl disable "$s" > /dev/null 2>&1 || true
    sudo systemctl try-restart "$s" || true
done
sudo systemctl enable agente-rl > /dev/null 2>&1
sudo systemctl restart agente-rl
sleep 3
echo
echo "================================================================"
if systemctl is-active --quiet agente-rl; then echo " agente-rl: CORRIENDO"; else echo " agente-rl: [ERROR] no arrancó -> sudo journalctl -u agente-rl -n 50"; fi
for s in conteo4-rl semaforo-rl; do
    if systemctl is-active --quiet $s; then echo " $s: CORRIENDO"; else echo " $s: detenido (espera el botón Iniciar sistema)"; fi
done
echo
echo " Para arrancar YOLO y el semáforo: botón \"Iniciar sistema\" en la laptop (o: semaforo iniciar)."
echo " Desde la laptop: Modo avanzado -> pestaña Raspberry (iniciar, detener, opciones, mensajes)."
echo " En la Pi:        semaforo ayuda  (lista de comandos)"
echo " Opciones ahora:  $PY_SEM $DIR/opciones_pi.py"
if [ "$ES_PI" = 0 ]; then
    echo " No es una Raspberry Pi: el semáforo corre con luces simuladas (Sin hardware)."
fi
if [ "$REINICIAR_PI" = 1 ]; then
    echo " (Se te agregó al grupo gpio: reinicia la Pi una vez con  sudo reboot)"
fi
echo "================================================================"
