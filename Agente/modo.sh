#!/usr/bin/env bash
# =============================================================================
# modo.sh  -  Maneja los servicios de instalar_rl.sh desde la terminal de la Pi.
# (Lo mismo se hace desde la laptop: botón "Iniciar sistema" arriba, o Modo avanzado -> Raspberry.)
# instalar_rl.sh crea el atajo "semaforo": funciona desde cualquier carpeta y sin "bash".
#
# Al encender la Pi solo arranca el agente (agente-rl). El conteo (conteo4-rl) y el semáforo
# (semaforo-rl) esperan a que alguien los inicie: botón "Iniciar sistema" o "semaforo iniciar".
#
#   semaforo ayuda       lista de comandos (también: help, -h)
#   semaforo estado      muestra si corren y con qué opciones (también sin nada)
#   semaforo iniciar     inicia conteo + semáforo
#   semaforo detener     los detiene (el semáforo queda en ROJO); el agente sigue
#   semaforo reiniciar   reinicia el agente y los programas que estén corriendo
#   semaforo logs        mensajes en vivo de los tres (Ctrl+C para salir)
#   semaforo pruebas     detiene TODO, agente incluido, y el agente no arranca al encender la Pi
#   semaforo auto        vuelve a lo normal: el agente corre y arranca al encender la Pi
# (Sin el atajo, dentro de la carpeta raspberry:  bash modo.sh <comando>)
# =============================================================================
PROGRAMAS="conteo4-rl semaforo-rl"
SERVICIOS="conteo4-rl semaforo-rl agente-rl"
DIR="$(cd "$(dirname "$0")" && pwd)"

ayuda() {
    cat <<'EOF'
Comandos del semáforo inteligente (versión con agente)

  semaforo ayuda       esta lista
  semaforo estado      si corren el conteo (YOLO), el semáforo (RL) y el agente, y con qué opciones
  semaforo iniciar     inicia el conteo y el semáforo (igual que "Iniciar sistema" en la laptop)
  semaforo detener     los detiene: el semáforo queda en ROJO; el agente sigue conectado
  semaforo reiniciar   reinicia el agente y los programas que estén corriendo (después de un git pull)
  semaforo logs        mensajes en vivo de los tres (Ctrl+C para salir)
  semaforo pruebas     detiene TODO, agente incluido, para correr los programas a mano
                       (los botones de la laptop no responden hasta "semaforo auto")
  semaforo auto        vuelve a lo normal: el agente corre y arranca al encender la Pi

  Al encender la Pi solo arranca el agente: el conteo y el semáforo esperan a que pulses
  "Iniciar sistema" en la laptop (o "semaforo iniciar").

  Apagar la Pi:        sudo poweroff        Reiniciar la Pi:  sudo reboot

Sin el atajo "semaforo", dentro de la carpeta raspberry:  bash modo.sh <comando>
EOF
}

case "${1:-estado}" in
    ayuda|help|-h|--help|/help)
        ayuda
        exit 0
        ;;
esac

if ! systemctl list-unit-files 2>/dev/null | grep -q "^agente-rl\.service"; then
    echo "Los servicios no están instalados: primero  bash instalar_rl.sh"
    exit 1
fi

case "${1:-estado}" in
    iniciar)
        sudo systemctl reset-failed $PROGRAMAS 2>/dev/null
        sudo systemctl start $PROGRAMAS
        echo "Conteo y semáforo iniciados."
        ;;
    detener)
        sudo systemctl stop $PROGRAMAS
        echo "Conteo y semáforo detenidos (el semáforo dejó todo en ROJO). El agente sigue conectado."
        ;;
    reiniciar)
        sudo systemctl try-restart $PROGRAMAS
        sudo systemctl restart agente-rl
        echo "Reiniciados (el conteo y el semáforo solo si estaban corriendo)."
        ;;
    pruebas)
        sudo systemctl stop $PROGRAMAS
        sudo systemctl disable --now agente-rl
        echo "MODO PRUEBAS: conteo, semáforo y agente detenidos (el semáforo dejó todo en ROJO)."
        echo "El agente ya no arranca al encender la Pi. Corre los programas a mano, p. ej.:"
        echo "   python conteo4_laptop.py"
        echo "   cd semaforo && python3 principal_pi.py --modo tiempo_real   (en otra terminal)"
        echo "Para volver:  semaforo auto"
        ;;
    auto)
        sudo systemctl disable $PROGRAMAS 2>/dev/null
        sudo systemctl enable --now agente-rl
        echo "MODO NORMAL: el agente corre y arranca al encender la Pi."
        echo "El conteo y el semáforo se inician con \"Iniciar sistema\" en la laptop (o: semaforo iniciar)."
        ;;
    logs)
        sudo journalctl -u conteo4-rl -u semaforo-rl -u agente-rl -f
        exit 0
        ;;
    estado) ;;
    *)
        echo "No conozco el comando '$1'."
        echo
        ayuda
        exit 1
        ;;
esac

echo
for s in $SERVICIOS; do
    printf "  %-12s %-9s  al encender: %s\n" "$s" "$(systemctl is-active $s)" "$(systemctl is-enabled $s 2>/dev/null)"
done
echo
echo "  Opciones (opciones_pi.json):"
/usr/bin/python3 "$DIR/opciones_pi.py" | sed 's/^/    /'
echo
echo "  (semaforo ayuda = lista de comandos)"
