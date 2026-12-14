# Monitor de tráfico — programa de escritorio (laptop) · RL_CV_laptop_automatica

Ventana que muestra lo que manda la Raspberry Pi. La Pi hace todo el trabajo (YOLO cuenta los
vehículos y el agente RL maneja el semáforo); este programa solo lo muestra, pensado para que
**cualquier persona** lo entienda. Lo técnico queda en el **Modo avanzado**.

## Abrirlo

- **Doble clic en `iniciar_interfaz.bat`** (la primera vez instala lo que falte).
- O por consola: `python app.py [--puerto 8000] [--token cambia-esto]`
- Sin Raspberry, con datos de prueba: `python app.py --falso`
- Forzar al abrir: `--tema claro` / `--tema oscuro` y `--avanzado`.

## Pestañas

- **Semáforo** (la principal): dibujo del cruce visto desde arriba (norte arriba) con el
  semáforo de cada calle, los vehículos que hay en cada una y **PARE / SIGA**. Al lado: qué
  calles tienen luz verde, desde hace cuánto y en cuántos segundos el semáforo decide si cambia;
  quién espera en rojo y desde cuándo; y si el semáforo **se ajusta solo** (agente RL) o usa
  **tiempos fijos** (respaldo cuando no llegan conteos). Abajo: pasaron hoy, en la última hora,
  vehículos en las calles ahora, duración media del verde y los totales de hoy por tipo.
- **Cámaras**: las 4 cámaras en vivo con el nombre de su calle y **PARE / SIGA**. Las cajas solo
  dicen el tipo (*Auto, Moto, Bus, Camión, Especial*). Doble clic en una cámara = verla en grande.
  Al lado: el semáforo ahora, lo que pasó hoy por cada calle y los colores de las cajas.
- **Historial**: *Hoy, Ayer, Esta semana, Este mes*. Total, hora (o día) más cargada y más
  tranquila, calle con más tráfico, gráfico por hora (o por día; pasa el cursor para ver el
  número exacto), por calle y por tipo. **Descargar para Excel** guarda una tabla por hora y por
  calle (CSV con `;`, se abre directo en Excel en español).

## Modo avanzado (interruptor arriba a la derecha)

Agrega los datos técnicos sin quitar nada de lo anterior:

- **Cabecera**: hace cuánto llegó el último dato, temperatura de la CPU de la Pi y análisis de
  YOLO por segundo.
- **Cámaras**: cada caja muestra el **ID del seguimiento** (`#12`) y la **confianza de YOLO
  (0 a 1)**, p. ej. `#12 Auto 0,87`; cada cámara, sus análisis/s. Tarjeta *Video y YOLO* (cuadros/s,
  kbps, retraso) y el botón *Pausar video* (la Pi deja de mandarlo; los conteos siguen).
- **Semáforo**: *Detalles técnicos del agente RL*: quién controla, fase actual (id, verde mínimo
  y máximo), próxima decisión, conteos que ve el agente y su edad, reloj del controlador, la
  **última decisión con el valor Q de cada fase** (elegida, no permitida, pedida y anulada por
  seguridad), la máscara de fases permitidas, las decisiones recientes y la línea de tiempo de
  los últimos 15 minutos (fase en verde y modo de control).
- **Historial**: *Ver tabla por hora* y *CSV por minuto…* (datos crudos por cámara).
- Pestaña **Raspberry**: maneja la Pi sin terminal, a través de su agente (`raspberry/agente.py`,
  servicio `agente-rl`):
  - estado de la Pi: agente conectado, temperatura, RAM libre, carga, tiempo encendida y
    alimentación/calor (bajo voltaje o frenado);
  - **Conteo** (`conteo4_laptop.py`) y **Semáforo** (`principal_pi.py`): si funcionan, si arrancan
    solos al encender la Pi, reinicios, y los botones **Iniciar / Detener / Reiniciar** (también
    para los dos a la vez);
  - **Modo y opciones** de cada uno (las mismas opciones de la consola: `--laptop`, `--fps-video`,
    `--pantalla`, cámaras; `--modo tiempo_real|lockstep`, `--velocidad`, `--sin-hardware`,
    `--mostrar`, `--duracion`, `--host`/`--puerto`), con *Guardar y reiniciar*, *Deshacer* y
    *Opciones normales*; el comando exacto que corre ahora en la Pi;
  - **Probar** el semáforo (`--probar`), **Reiniciar / Apagar la Pi**;
  - **Mensajes de la Raspberry** en vivo (los mismos de `bash modo.sh logs`), con filtro por
    programa y «solo errores y avisos».
  Detener o reiniciar el semáforo pide confirmación: mientras no corre, las luces quedan en ROJO.
- Pestaña **Sistema**: Raspberry (estado, IP, temperatura, YOLO, video), enlace YOLO → semáforo
  y una tabla por cámara.
- Pestaña **Conexión**: comando para la Pi, puerto, token, retraso de visualización y el
  simulador de cámaras.

**Tema claro / oscuro**: botón al lado del interruptor. El tema y el modo avanzado se recuerdan
al cerrar el programa.

## Conectar la Raspberry (misma red)

1. La laptop y la Pi deben estar en la **misma red** (mismo Wi-Fi o cable).
2. Abre el programa. La **primera vez Windows pregunta por el firewall**: marca
   **«Redes privadas»** y pulsa **Permitir**. Si lo negaste: *Firewall de Windows Defender →
   Permitir una aplicación* → habilita Python en redes privadas.
3. La Pi encuentra la laptop sola. Si tu red lo bloquea, en **Modo avanzado → Conexión** está el
   comando listo con la IP, el puerto y el token: pulsa **Copiar** y ejecútalo en la Pi.
4. Arriba aparece **«Todo funciona bien»** y, en *Cámaras*, el video.

El semáforo aparece si en la Pi están `rl_zonas.json → "interfaz": true` y
`semaforo/pi.json → enviar_luces: true` (así vienen). Si no, la pestaña Semáforo muestra igual
los vehículos de cada calle y avisa que el semáforo no envía sus luces.

## Cámaras simuladas (sin cámaras reales)

En **Modo avanzado → Conexión → Cámaras simuladas**: elige hasta 4 videos (de `laptop/videos`),
ajusta ancho / cuadros/s / calidad y pulsa **Iniciar cámaras**. Se lanza `camfalsa4.py` y
aparecen las direcciones (`IP_LAPTOP:8080`, `:8081`…). *Detener* (o cerrar el programa) apaga el
simulador. Con la casilla *Iniciar las cámaras al abrir el programa* arrancan solas.

## Fluidez

- Solo se actualiza la pestaña que estás viendo; el video solo se pide mientras miras *Cámaras*.
- El video se pinta a ~30 cuadros/s con las cajas interpoladas entre análisis de YOLO.
- Las consultas al historial van en otro hilo: la ventana no se traba al cambiar de periodo.

## Problemas comunes

- **«Sin conexión con la Raspberry»**: revisa firewall, que la IP sea la de la red correcta
  (`ipconfig`), y que puerto y token coincidan en ambos lados.
- **«Semáforo en tiempos fijos»**: no llegan conteos de YOLO al semáforo (cámara caída o
  conteo detenido). Vuelve a ajustarse solo cuando regresan.
- **«No se pudo abrir el puerto»**: otro programa lo usa; cambia el puerto en *Modo avanzado →
  Conexión*.
- **«Semáforo detenido (luces en rojo)» / «Conteo detenido en la Raspberry»**: alguien lo detuvo.
  Inícialo en *Modo avanzado → Raspberry*.
- **Raspberry: «El agente no está conectado»**: en la Pi falta `bash instalar_rl.sh` de esta versión
  (crea el servicio `agente-rl`), o la Pi está apagada / en otra red, o el token no coincide.

Archivos: `app.py` (ventana), `semaforo_ui.py` (cruce, agente RL), `tema.py` (colores claro y
oscuro), `nucleo.py` (red, buffers, historial, simulador), `_nucleo_falso.py` (datos de prueba
para `--falso`), `pi_falsa.py` (imita a la Raspberry sin YOLO:
`python pi_falsa.py --destino localhost:8000 VIDEO.mp4`). Para probar la pestaña Raspberry con el
agente real sin la Pi: `python ..\..\raspberry\agente.py --simular --laptop localhost`.

Los ajustes del programa (videos, tema, modo avanzado…) se guardan en el registro de Windows
como *MonitorTrafico / InterfazLaptopV*.
