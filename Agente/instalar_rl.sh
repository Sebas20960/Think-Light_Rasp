#!/usr/bin/env bash
# instalar_rl.sh
# Instala el sistema en la Raspberry Pi como servicios de systemd:
#   conteo4-rl   conteo con YOLO      (lanzar.py conteo   -> conteo4_laptop.py)
#   semaforo-rl  semáforo con RL      (lanzar.py semaforo -> semaforo/principal_pi.py)
#   agente-rl    control remoto desde la aplicación de la laptop
# Al encender la Pi solo arranca el agente; el conteo y el semáforo se inician desde la laptop
# o con "semaforo iniciar". Las opciones de cada programa están en opciones_pi.json.
#
# Además:
#   - verifica las dependencias de Python (ncnn, OpenCV, websockets; numpy y gpiozero para el
#     semáforo, instalados con apt si faltan);
#   - habilita sudo sin contraseña solo para manejar estos servicios, reboot y poweroff
#     (/etc/sudoers.d/rl-agente);
#   - crea el comando "semaforo" (/usr/local/bin/semaforo) con las órdenes de modo.sh;
#   - detiene servicios de versiones anteriores que usarían el mismo puerto.
# Se puede ejecutar varias veces; conserva las opciones.
#
# Uso (con el entorno virtual de YOLO activado):
#   bash instalar_rl.sh
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
USUARIO="$(id -un)"

if [ -n "${VIRTUAL_ENV:-}" ]; then PY="$VIRTUAL_ENV/bin/python"; else PY="${PYTHON:-$(command -v python3)}"; fi
PY_SEM="/usr/bin/python3"

# Fuera de una Raspberry Pi (p. ej. una máquina virtual) no hay GPIO: el semáforo usa luces
# simuladas (--sin-hardware).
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

# ---- servicios anteriores
for s in conteo4 conteo4-aws conteo4-laptop conteo4-nube conteo4-agente; do
    if systemctl list-unit-files 2>/dev/null | grep -q "^$s\.service"; then
        echo "==> Apagando el servicio viejo $s..."
        sudo systemctl disable --now "$s" || true
    fi
done

# ---- opciones (valores por defecto si no existen)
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
# sin GPIO: semáforo con luces simuladas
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
Description=Conteo YOLO y enlace con el semaforo RL
After=network-online.target
Wants=network-online.target

[Service]
User=$USUARIO
WorkingDirectory=$DIR
Environment=PYTHONUNBUFFERED=1
ExecStart=$PY $DIR/lanzar.py conteo
SyslogIdentifier=conteo
# prioridad algo menor para YOLO: el semáforo no debe esperar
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
# prioridad alta: el reloj de 1 s del semáforo no debe atrasarse aunque YOLO use la CPU
Nice=-10
# SIGINT: principal_pi.py pone todo en rojo y libera los pines antes de salir
KillSignal=SIGINT
TimeoutStopSec=10
Restart=always
RestartSec=5
# código 0 = terminó normalmente (p. ej. duración fija): no se reinicia
RestartPreventExitStatus=0

[Install]
WantedBy=multi-user.target
EOF

# ---- 3) agente (control remoto)
echo "==> Creando el servicio agente-rl..."
sudo tee /etc/systemd/system/agente-rl.service > /dev/null <<EOF
[Unit]
Description=Agente: control de la Pi desde la laptop
After=network-online.target
Wants=network-online.target

[Service]
User=$USUARIO
# lectura del journal de los servicios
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

# ---- sudo sin contraseña solo para estas órdenes
echo "==> Permiso para que el agente maneje los servicios (/etc/sudoers.d/rl-agente)..."
CMDS=""
for u in conteo4-rl semaforo-rl; do
    for a in "start" "stop" "restart" "reset-failed"; do
        CMDS="$CMDS, $SC $a $u"
    done
done
CMDS="$CMDS, $SC reboot, $SC poweroff"
TMP="$(mktemp)"
printf '# Creado por instalar_rl.sh: el agente maneja los servicios sin clave\n%s ALL=(root) NOPASSWD: %s\n' \
    "$USUARIO" "${CMDS#, }" > "$TMP"
if sudo visudo -cf "$TMP" > /dev/null; then
    sudo install -m 0440 -o root -g root "$TMP" /etc/sudoers.d/rl-agente
else
    echo "[ERROR] El permiso de sudo salió mal: no lo instalo (los botones de la laptop no funcionarán)."
fi
rm -f "$TMP"

sudo systemctl daemon-reload
# ---- comando "semaforo" (órdenes de modo.sh)
printf '#!/usr/bin/env bash\n# Creado por instalar_rl.sh: atajo para %s/modo.sh\nexec bash "%s/modo.sh" "$@"\n' \
    "$DIR" "$DIR" | sudo tee /usr/local/bin/semaforo > /dev/null
sudo chmod 755 /usr/local/bin/semaforo
echo "==> Atajo creado: semaforo ayuda  (lista de comandos)"
# el agente arranca con la Pi; el conteo y el semáforo no. Si ya estaban activos se reinician
# para tomar la nueva configuración.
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
