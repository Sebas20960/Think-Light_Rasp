#!/usr/bin/env bash
# =============================================================================
# modo.sh  -  Cambia la Pi entre modo PRUEBAS y modo AUTOMÁTICO (servicios de instalar_rl.sh).
# instalar_rl.sh crea el atajo "semaforo": funciona desde cualquier carpeta y sin "bash".
#
#   semaforo ayuda       lista de comandos (también: help, -h)
#   semaforo estado      muestra si corren y si arrancan solos (también sin nada)
#   semaforo logs        mensajes en vivo de los dos (Ctrl+C para salir)
#   semaforo reiniciar   reinicia los dos (después de copiar código nuevo)
#   semaforo pruebas     detiene conteo + semáforo y NO arrancan al encender la Pi
#                        (así corres tú los programas a mano sin choques)
#   semaforo auto        vuelve a dejarlos corriendo y arrancando solos al encender
# (Sin el atajo, dentro de la carpeta raspberry:  bash modo.sh <comando>)
# =============================================================================
SERVICIOS="conteo4-rl semaforo-rl"

ayuda() {
    cat <<'EOF'
Comandos del semáforo inteligente (versión RL_CV_laptop)

  semaforo ayuda       esta lista
  semaforo estado      si el conteo (YOLO) y el semáforo (RL) corren y si arrancan al encender la Pi
  semaforo logs        mensajes en vivo de los dos (Ctrl+C para salir)
  semaforo reiniciar   reinicia los dos (por ejemplo después de un git pull)
  semaforo pruebas     los detiene (el semáforo queda en ROJO) y no arrancan al encender la Pi,
                       para correrlos a mano
  semaforo auto        los vuelve a encender y quedan arrancando solos al encender la Pi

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

if ! systemctl list-unit-files 2>/dev/null | grep -q "^conteo4-rl\.service"; then
    echo "Los servicios no están instalados: primero  bash instalar_rl.sh"
    exit 1
fi

case "${1:-estado}" in
    pruebas)
        sudo systemctl disable --now $SERVICIOS
        echo "MODO PRUEBAS: conteo y semáforo detenidos (el semáforo dejó todo en ROJO)."
        echo "Ya no arrancan al encender la Pi. Córrelos a mano, p. ej.:"
        echo "   python conteo4_laptop.py"
        echo "   cd semaforo && python3 principal_pi.py --modo tiempo_real   (en otra terminal)"
        echo "Para volver:  semaforo auto"
        ;;
    auto)
        sudo systemctl enable --now $SERVICIOS
        echo "MODO AUTOMÁTICO: corriendo, y arrancan solos al encender la Pi."
        ;;
    reiniciar)
        sudo systemctl restart $SERVICIOS
        echo "Reiniciados."
        ;;
    logs)
        sudo journalctl -u conteo4-rl -u semaforo-rl -f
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
echo "  (semaforo ayuda = lista de comandos)"
