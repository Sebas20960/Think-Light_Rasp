#!/usr/bin/env bash
# =============================================================================
# modo.sh  -  Cambia la Pi entre modo PRUEBAS y modo AUTOMÁTICO (servicios de instalar_rl.sh).
#
#   bash modo.sh pruebas     detiene conteo + semáforo y NO arrancan al encender la Pi
#                            (así corres tú los programas a mano sin choques)
#   bash modo.sh auto        vuelve a dejarlos corriendo y arrancando solos al encender
#   bash modo.sh reiniciar   reinicia los dos (después de copiar código nuevo)
#   bash modo.sh estado      muestra si corren y si arrancan solos (también sin nada)
#   bash modo.sh logs        mensajes en vivo de los dos (Ctrl+C para salir)
# =============================================================================
SERVICIOS="conteo4-rl semaforo-rl"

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
        echo "Para volver:  bash modo.sh auto"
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
        echo "Uso: bash modo.sh [pruebas | auto | reiniciar | estado | logs]"
        exit 1
        ;;
esac

echo
for s in $SERVICIOS; do
    printf "  %-12s %-9s  al encender: %s\n" "$s" "$(systemctl is-active $s)" "$(systemctl is-enabled $s 2>/dev/null)"
done
