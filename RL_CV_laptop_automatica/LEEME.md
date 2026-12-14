# RL_CV_laptop_automatica — todo se maneja desde la laptop

Es la misma versión que `RL_CV_laptop` (conteo con YOLO + semáforo con RL en la Pi, interfaz en la
laptop) con **control de la Raspberry desde la interfaz**: ya no hace falta abrir terminales en la
Pi para iniciar, detener o cambiar de modo los dos programas.

## Qué agrega

| Dónde | Qué |
|---|---|
| `raspberry/agente.py` (nuevo) | Programa chico (~20 MB, casi 0 % de CPU, no carga YOLO) que corre siempre como servicio `agente-rl`. Encuentra solo la laptop (el mismo anuncio que usa el conteo), se conecta a la interfaz con el mismo token y recibe sus órdenes |
| `raspberry/opciones_pi.py` + `opciones_pi.json` (nuevos) | Las opciones (modos) con las que arranca cada programa. Las cambia la interfaz; se conservan al reiniciar la Pi |
| `raspberry/lanzar.py` (nuevo) | Lo usan los servicios: lee las opciones y arranca `conteo4_laptop.py` o `principal_pi.py` con ellas |
| `raspberry/instalar_rl.sh` | Ahora crea 3 servicios (`conteo4-rl`, `semaforo-rl`, `agente-rl`) y un permiso de `sudo` sin clave **solo** para prender/apagar esos dos servicios y reiniciar/apagar la Pi |
| Interfaz → **Modo avanzado → pestaña Raspberry** (nueva) | Estado de la Pi (temperatura, RAM, alimentación), botones **Iniciar / Detener / Reiniciar** para el conteo y el semáforo (o los dos), **modo y opciones** de cada uno, **Probar** el semáforo, **Reiniciar / Apagar la Pi** y los **mensajes en vivo** de los dos programas |
| Cabecera de la interfaz | Si el semáforo o el conteo están detenidos, lo dice arriba (también en modo normal) |

**El semáforo no depende del agente**: el agente solo prende y apaga los servicios. Si el agente se
cae, el conteo y el semáforo siguen funcionando igual (y systemd revive al agente a los 5 s).

## Instalar (una sola vez, en la Pi)

```bash
# desde la laptop (PowerShell, dentro de RL_CV_laptop_automatica), cambiando usuario e IP:
scp -r raspberry pi@192.168.1.50:~/RL_CV_laptop_automatica/

# en la Pi:
source ~/yolo_env/bin/activate        # tu entorno de YOLO (el nombre puede ser otro)
cd ~/RL_CV_laptop_automatica/raspberry
pip install -r requirements.txt
bash instalar_rl.sh
```
Debe terminar con `conteo4-rl: CORRIENDO`, `semaforo-rl: CORRIENDO` y `agente-rl: CORRIENDO`.
El entorno de YOLO tiene que estar **activado** al correr `instalar_rl.sh`: el script anota ese
Python en los servicios del conteo y del agente (el semáforo usa siempre el `python3` del sistema).
Si antes tenías instalada la versión `RL_CV_laptop`, este script apaga sus servicios viejos y deja
los nuevos con los mismos nombres: **no corras las dos versiones a la vez**.

## Usar (cada vez)

1. Enciende la Pi y abre `laptop\interfaz\iniciar_interfaz.bat`. Nada más: todo arranca solo.
2. Para manejar la Pi: activa **Modo avanzado** (arriba a la derecha) → pestaña **Raspberry**.

### Modos y opciones que se pueden elegir

**Conteo (`conteo4_laptop.py`)**

| En la interfaz | Opción de consola | Para qué |
|---|---|---|
| Enviar datos a: *Automático* | `--laptop auto` | Lo normal: la Pi encuentra sola la laptop |
| Enviar datos a: *Dirección fija* | `--laptop IP[:puerto]` | Redes que bloquean el anuncio (algunas de universidad/empresa) |
| Enviar datos a: *No enviar* | `--laptop no` | Solo contar (hay que escribir las cámaras) |
| Video a la laptop | `--fps-video N` | Tope de cuadros/s por cámara (10; baja a 5-6 si el Wi-Fi va justo) |
| Ventana en la Pi | `--pantalla` / `--sin-pantalla` | Video en la pantalla de la Pi. Solo con el escritorio abierto; si no hay, sigue sin ventana (no se cae) |
| Cámaras: *Automáticas* / *Escribirlas* | lista de cámaras al final | Las 4 simuladas de la laptop, o cámaras reales (`IP:puerto`, `http://…`, `rtsp://…`, archivo), con nombre opcional `Norte=…` |

**Semáforo (`semaforo/principal_pi.py`)**

| En la interfaz | Opción de consola | Para qué |
|---|---|---|
| Modo: *Tiempo real* | `--modo tiempo_real` | **El uso real** con YOLO (reloj de 1 s, respaldo a tiempos fijos si faltan conteos) |
| Modo: *Lockstep* | `--modo lockstep` | Solo para validar contra SUMO en la PC. Con YOLO se detiene con error |
| Velocidad | `--velocidad V` | 1 = reloj real (lo normal); 0 = sin pausas, solo en lockstep |
| Sin hardware | `--sin-hardware` | No mueve los LEDs (pines simulados) |
| Escribir la luz de cada calle | `--mostrar` | Una línea por segundo en los mensajes |
| Detener a los N s | `--duracion N` | Prueba con fin: al terminar queda detenido (no se reinicia solo) |
| Fuente de conteos | `--host` / `--puerto` | Lo normal es el conteo de la misma Pi (127.0.0.1:5050); cámbialo solo para SUMO |
| Botón *Probar* | `--probar` | Pruebas internas (sin pines ni conteos); no interrumpe al semáforo que funciona |

Lo que **no** es opción de consola (trabajadores YOLO, límite de análisis/s, motor…) sigue en las
constantes de arriba de `conteo4.py` y `conteo4_laptop.py`.

### Qué hace cada botón

- **Iniciar** = `systemctl enable --now`: arranca **y** queda arrancando solo al encender la Pi.
- **Detener** = `systemctl disable --now`: se detiene **y** no arranca al encender la Pi (hasta que
  pulses Iniciar). Detener el semáforo deja **todas las luces en ROJO**; la interfaz pide confirmar.
- **Reiniciar**: lo vuelve a arrancar (unos segundos en rojo en el caso del semáforo).
- **Guardar y reiniciar**: guarda las opciones en `opciones_pi.json` y reinicia ese programa con ellas.
- **Opciones normales**: pone en el formulario las de uso normal (no guarda hasta que pulses Guardar).
- **Reiniciar / Apagar la Pi**: apagado limpio (no se daña la tarjeta SD). Para volver a encenderla
  después de *Apagar*, desenchúfala y enchúfala.

### Sin la interfaz (en la Pi)

```bash
cd ~/RL_CV_laptop_automatica/raspberry
bash modo.sh estado        # si corren, si arrancan solos y con qué opciones
bash modo.sh logs          # mensajes en vivo de los tres servicios
bash modo.sh reiniciar     # tras copiar código nuevo
bash modo.sh pruebas       # detiene los tres para correr los programas a mano
bash modo.sh auto          # vuelve al modo automático
python3 opciones_pi.py     # muestra el comando con el que arranca cada programa
python3 lanzar.py conteo --mostrar-comando
```

### Probar la pestaña sin la Pi (en la laptop)

```powershell
cd laptop\interfaz; python app.py --falso --avanzado          # todo de mentira
# o, con el receptor real y el agente real con servicios simulados:
cd laptop\interfaz; python app.py                               # terminal 1
cd raspberry; python agente.py --simular --laptop localhost       # terminal 2
```
`--simular` escribe `raspberry\opciones_pi.json` en la laptop al guardar opciones: bórralo antes de
copiar la carpeta a la Pi si no quieres llevar esas opciones.

### Problemas

| Síntoma | Qué revisar |
|---|---|
| Pestaña Raspberry: «El agente no está conectado» | ¿Corriste `bash instalar_rl.sh` de **esta** versión? En la Pi: `systemctl status agente-rl`. ¿Mismo token en la interfaz (Conexión) y en `conteo4_laptop.py`? |
| «Sin permiso para manejar los servicios» | Vuelve a correr `bash instalar_rl.sh` (crea `/etc/sudoers.d/rl-agente`) |
| No llegan los mensajes de los programas | Vuelve a correr `bash instalar_rl.sh` (el agente lee el journal con el grupo `systemd-journal`) |
| El semáforo se reinicia una y otra vez | ¿Elegiste *Lockstep* con YOLO? Vuelve a *Tiempo real* (o pulsa *Opciones normales* y *Guardar*) |
| Pedí la ventana en la Pi y no aparece | Hace falta el escritorio de la Pi abierto con sesión iniciada; en los mensajes sale el motivo (`[LANZAR] AVISO …`) |

---

> **Lo de abajo es la guía de `RL_CV_laptop`** (válida también aquí). Para lo del semáforo (zonas, `rl_zonas.json`) mira [`../LEEME.md`](../LEEME.md) y [`docs/CONTRATO_RL.md`](docs/CONTRATO_RL.md). Donde diga `V_final_laptop` o `RL_CV_laptop`, en la Pi usa `RL_CV_laptop_automatica`; para instalar usa `instalar_rl.sh` (no hace falta el paso 7 de abajo).

## Arranque automático: sin escribir ninguna IP

**Una sola vez:**
1. **Pi:** copia la carpeta `raspberry`, y dentro de ella (con el entorno de YOLO activado):
   `pip install -r requirements.txt` y `bash instalar_rl.sh`. Eso deja el **conteo** y el
   **semáforo** como servicios que arrancan solos al encender la Pi.
2. **Laptop:** doble clic en `laptop\interfaz\iniciar_interfaz.bat`. Cuando Windows pregunte por el
   firewall, marca **«Redes privadas»** → **Permitir**. Activa **Modo avanzado** (arriba a la derecha) y en
   **Conexión → Cámaras simuladas** elige
   los 4 videos una vez (se recuerdan).

**Cada vez:** enciende la Pi y haz doble clic en `iniciar_interfaz.bat`. Nada más, y **el orden no
importa**. Las cámaras simuladas arrancan solas al abrir el programa (casilla *Iniciar las cámaras
al abrir el programa*) y la Pi se conecta sola en unos segundos.

Cómo funciona:
- La laptop **se anuncia en la red cada segundo** (UDP, puerto 37020). La Pi escucha ese anuncio y
  usa la IP de quien lo mandó, tanto para enviar los datos (`LAPTOP_URL = "auto"`) como para leer
  las cámaras (`CAMARAS` = `auto:8080` … `auto:8083`). Si el router le cambia la IP a la laptop,
  la Pi se reconecta sola. El anuncio lleva una huella del token, no el token: la Pi solo acepta una
  laptop con el **mismo token** (por defecto `cambia-esto` en los dos lados).
- **El semáforo no usa ninguna IP:** corre en la misma Pi y toma los conteos por `127.0.0.1:5050`.
  Su modo de uso real es `--modo tiempo_real`, que es el que deja el servicio `semaforo-rl`. Los
  otros modos de `principal_pi.py` son solo para pruebas: `lockstep` (validar contra SUMO en la
  PC), `--sin-hardware` y `--probar`.
- Mientras la laptop está cerrada, la Pi espera (sin cámaras no hay conteo y el semáforo va en su
  ciclo fijo de respaldo); al abrirla, todo vuelve solo.

Para comprobarlo en la Pi: `sudo journalctl -u conteo4-rl -f` debe mostrar
`[RED] Laptop encontrada: 192.168.x.x ...` y luego `[CAMARA] Conectada ...`.

**Si tu red bloquea el anuncio** (algunas redes de universidad o empresa no dejan pasar broadcast):
copia el **comando manual** de *Modo avanzado → Conexión*, o pon la IP fija en `LAPTOP_URL` de
`conteo4_laptop.py` (las cámaras `auto:` usarán esa misma IP). Con **cámaras reales**, pon sus IP
en `CAMARAS` de `conteo4.py`.

## Optimizado para la Pi 4 de 4 GB (dic 2026)

Lo que cambió en `raspberry/` (la versión anterior quedó en `_respaldo_antes_de_optimizar/`):

| Cambio | Qué ganas |
|---|---|
| **ByteTrack propio en numpy** (`bytetrack_np.py`). Antes se cargaba torch + Ultralytics solo para eso | **Menos RAM y arranque mucho más rápido** (medido en la PC: 454 → 274 MB y 5,5 → 0,6 s; en la Pi el ahorro de tiempo es mayor porque torch carga lento ahí). Da **los mismos IDs** que el de Ultralytics (probado cuadro por cuadro con los 4 videos) |
| **4º trabajador YOLO de baja prioridad** (`TRABAJADOR_EXTRA = True` en `conteo4.py`) en el núcleo que quedaba casi ocioso | **Más inferencias/s: estimo +20-30 % en la Pi 4** (mídelo con `bench_pi.py`). Más análisis por cámara = cajas más suaves y IDs más estables). Cámaras, red y semáforo siempre le ganan. **Se pausa solo si la CPU pasa de 77 °C** y vuelve bajo 72 °C |
| Cada trabajador fijo en su núcleo (`FIJAR_NUCLEOS = True`): 3 normales en los núcleos 1-3, el extra en el 0 | El extra nunca le quita tiempo a los normales |
| OpenBLAS a 1 hilo | numpy ya no crea 4 hilos que compiten con YOLO |
| `bench_pi.py` (nuevo) | Mide **tu** Pi y te dice qué conviene |

En el log verás, por ejemplo:
```
[MODELO] ByteTrack propio en numpy (asignación: lap)
[MODELO] Trabajador extra: núcleo 0, nice 19
[ESTADO] YOLO 10.4 inf/s (extra 2.3) | Cam1:5(2.6fps) | ...
```
`(extra en pausa por temperatura)` significa que la Pi está caliente: con un **ventilador** el extra trabaja siempre.

**Después de copiar la carpeta a la Pi**, instala lo nuevo (una vez) y mide:
```bash
pip install lap                       # (en el entorno de YOLO; ya suele estar)
sudo systemctl stop conteo4-rl        # que no compita con la medición
python bench_pi.py --camara IP_LAPTOP:8080
sudo systemctl start conteo4-rl
```
Si dice que 4 vs 3 trabajadores suma menos de 5 %, pon `TRABAJADOR_EXTRA = False`. Si dice que bf16 vale la pena, pon `BF16 = True` en `motor_ncnn.py`.

**Lo que más rinde fuera del código:** Raspberry Pi OS de **64 bits** (ncnn va mucho más rápido que en 32), **disipador + ventilador** (sin él la Pi se frena a 80 °C), la **fuente oficial** de 5,1 V / 3 A y, si puedes, **cable de red** en vez de WiFi (la Pi recibe y reenvía ~12 Mbps de video cada uno).

### Segunda pasada: video más fluido (12 dic 2026)

La versión anterior a esta pasada quedó en `_respaldo_antes_de_optimizar_2/`. **Las detecciones y los IDs son exactamente los mismos**: se probó con 908 análisis de los 4 videos y salió la misma huella, cuadro por cuadro.

| Cambio | Qué ganas (medido en la PC) |
|---|---|
| **El video ya no pierde cuadros con el WiFi** (`conteo4.py` + `cliente_nube.py`). Antes la Pi guardaba solo el último cuadro de cada cámara: si el WiFi entregaba 2 o 3 juntos, se reenviaba uno y los demás se perdían. Ahora guarda los 3 últimos, los reenvía en orden y reparte el ritmo por "créditos" | Con ~50 ms de jitter de red: **34,3 → 39,2 cuadros/s** en total con 4 cámaras (el máximo es 40). Antes en la laptop se veía "30-34 cuadros/s" |
| **Hora de cada cuadro corregida** (`_RelojCaptura` en `conteo4.py`). La laptop muestra el video según la hora en que llegó cada cuadro a la Pi, así que los tirones del WiFi se veían como saltos. Ahora se estima la hora real de captura; se corrige como mucho 0,25 s | Irregularidad entre cuadros: **±61-83 ms → ±9-58 ms**. El video se ve más parejo |
| `camfalsa4.py` (laptop) entrega **exactamente** los FPS pedidos | Antes un video de 25 FPS salía a 12,5 FPS cuando se pedían 10, y la Pi lo recortaba a saltos |
| Post-proceso de YOLO más liviano (`motor_ncnn.py`): NMS en C++ (OpenCV) y no se calculan las cajas de una escala sin candidatos (pasa en el 80 % de los cuadros) | Post-proceso **1,22 → 1,0 ms** por cuadro y ~12 % menos de trabajo en esa parte de la red |
| ByteTrack más rápido (`bytetrack_np.py`), con la misma aritmética | **~1,36 → 0,84 ms** por cuadro |
| **Diagnóstico al arrancar** (`[PI] ...` en el log) | Te dice si el Python es de 32 bits, si hubo **bajo voltaje** o **throttling**, si el escritorio gráfico está abierto sin necesidad, la RAM libre y el gobernador de la CPU. Si después aparece un problema de energía o de temperatura, lo avisa |

Ejemplo de log:
```
[PI] aarch64, Python 64 bits, 4 núcleos | CPU máx. 1800 MHz (ondemand) | RAM libre 3100 de 3790 MB | sin escritorio | energía/temperatura OK
```
Si aparece `[PI][AVISO]`, haz lo que dice. Lo que más suele frenar a la Pi:
- **Escritorio abierto**: si la Pi solo corre los programas, `sudo raspi-config` → *System Options* → *Boot / Auto Login* → *Console Autologin*, y reinicia. Así liberas RAM y CPU. Los servicios de `instalar_rl.sh` arrancan igual.
- **Python de 32 bits**: instala *Raspberry Pi OS Lite (64-bit)* con Raspberry Pi Imager y vuelve a correr `instalar_rl.sh`. Ojo: `uname -m` puede decir `aarch64` aunque el sistema sea de 32 bits. La línea `[PI]` mira el propio Python.
- **Bajo voltaje**: usa la fuente oficial de 5,1 V / 3 A.

El video `prueba_1.mp4` es 4K a 25 FPS. La laptop tiene que decodificar 4K solo para entregar 640 px. Redúcelo una vez con `python preparar_videos.py videos\prueba_1.mp4 --salida videos_640` y usa el resultado.

---

# V_final_laptop — Conteo de vehículos con YOLO (Raspberry Pi 4 + laptop, SIN AWS)

Versión que funciona **solo en tu red local**: la laptop simula las 4 cámaras y muestra todo
en el programa de escritorio; la Raspberry cuenta los vehículos con YOLO. No usa internet ni
el servidor de AWS.

## Qué hay en cada carpeta

```
V_final_laptop/
├── raspberry/        ← VA EN LA RASPBERRY
│   ├── conteo4_laptop.py       ✅ EL PROGRAMA QUE SE EJECUTA en la Pi
│   ├── conteo4.py              motor: 4 cámaras + YOLO + conteo (aquí van CAMARAS y ajustes)
│   ├── motor_ncnn.py           YOLO directo con ncnn (más rápido que Ultralytics). Va junto a conteo4.py
│   ├── cliente_nube.py         envía datos y video a la laptop
│   ├── modelo_5clases_ncnn_model/   el modelo YOLO (NCNN)
│   ├── agente.py               control remoto desde la laptop (servicio agente-rl)
│   ├── opciones_pi.py          modos/opciones de cada programa (opciones_pi.json)
│   ├── lanzar.py               arranca cada programa con sus opciones (lo usan los servicios)
│   ├── instalar_rl.sh, modo.sh  instalar los servicios / manejarlos desde la consola
│   └── requirements.txt
└── laptop/           ← SE QUEDA EN TU LAPTOP
    ├── interfaz/
    │   ├── iniciar_interfaz.bat    ✅ DOBLE CLIC: abre el programa "Monitor de tráfico"
    │   ├── app.py                  la ventana (Semáforo / Cámaras / Historial; Modo avanzado: Raspberry / Sistema / Conexión)
    │   ├── semaforo_ui.py          el cruce dibujado y los datos del agente RL
    │   ├── tema.py                 colores del tema claro y oscuro
    │   ├── nucleo.py               recibe a la Pi, interpola las cajas, guarda el historial
    │   ├── pi_falsa.py             (pruebas) imita a la Pi sin tenerla
    │   ├── _nucleo_falso.py        (pruebas) datos falsos: python app.py --falso
    │   ├── requirements.txt, LEEME.md
    ├── camfalsa4.py            las 4 cámaras IP simuladas (el programa lo lanza solo)
    ├── preparar_videos.py      reduce videos de YouTube a 640 px / 10 FPS
    └── videos/                 pon aquí tus videos (o usa los de V_final_final\laptop\videos)
```

## Cómo funciona

```
LAPTOP (192.168.1.33)                                   RASPBERRY PI 4 (misma red WiFi/cable)
camfalsa4.py: 4 cámaras (puertos 8080..8083) ─────────▶ conteo4_laptop.py (YOLO en las 4 cámaras)
Programa "Monitor de tráfico" (puerto 8000) ◀──── datos cada 1 s + video (hasta 10 cuadros/s por cámara)
```

- La Pi reenvía el JPEG de cada cámara **tal cual** (casi sin gastar CPU) más las cajas de
  YOLO; el programa muestra el video con ~1 s de retraso y **mueve las cajas suavemente**
  entre análisis.
- Si nadie mira el video (botón *Pausar video* o programa cerrado), la Pi **no manda video**:
  solo los conteos.
- Si cierras el programa o se cae el WiFi, la Pi **sigue contando y guarda los datos** (hasta
  6 h); al volver a abrir el programa se los manda y el historial queda completo.
- Pensado para la Pi 4 de 4 GB: el mismo modelo YOLO para las 4 cámaras, 3 trabajadores YOLO
  (`TRABAJADORES = 3`) + 1 extra de baja prioridad en el 4º núcleo (`TRABAJADOR_EXTRA`), sin
  torch, sin ventana en la Pi (`MOSTRAR_VIDEO = False`) y sin decodificar ni recomprimir el
  video que se envía.

---

## PREPARACIÓN (una sola vez)

### 1. En la Raspberry: averigua su IP y usuario
```bash
hostname -I      # ej. 192.168.1.50
whoami           # ej. pi
```
Activa SSH si no lo está: `sudo raspi-config` → *Interface Options* → *SSH* → *Enable*.

### 2. Copia la carpeta `raspberry` a la Pi
En la Pi: `mkdir -p ~/RL_CV_laptop_automatica`. Luego, en tu laptop (PowerShell, dentro de
`RL_CV_laptop_automatica`), cambiando `pi@192.168.1.50` por lo del paso 1:
```powershell
scp -r raspberry pi@192.168.1.50:~/RL_CV_laptop_automatica/
```
(o cópiala con una USB a `~/RL_CV_laptop_automatica/raspberry`).

### 3. Instala las librerías en la Pi
Dentro del mismo entorno virtual donde usas YOLO (si usas uno):
```bash
cd ~/RL_CV_laptop_automatica/raspberry
pip install -r requirements.txt
```

### 4. Revisa la configuración (ya viene lista)
- **Ya no hay IPs que escribir:** `CAMARAS` (`conteo4.py`) usa `auto:8080` … `8083` y
  `LAPTOP_URL` (`conteo4_laptop.py`) es `"auto"`: la Pi encuentra sola la laptop, aunque el router
  le cambie la IP (ver *Arranque automático* arriba). `LAPTOP_TOKEN = "cambia-esto"` debe ser
  igual al token del programa.

### 5. En la laptop: primera apertura
Doble clic en `laptop\interfaz\iniciar_interfaz.bat`. La primera vez instala PySide6 y lo
demás (tarda unos minutos). Cuando Windows pregunte por el **firewall**, marca
**"Redes privadas"** → **Permitir** (si lo niegas, la Pi no podrá conectarse ni leer las
cámaras simuladas).

### 6. Videos de prueba
Pon tus videos en `laptop\videos` (ver `laptop\videos\LEEME.txt`) o usa directamente los de
`V_final_final\laptop\videos` (prueba_1..4.mp4): si `laptop\videos` está vacía, el programa
los propone solo. Si son videos grandes, redúcelos antes:
```powershell
cd laptop
python preparar_videos.py MI_VIDEO.mp4 --salida videos
```

### 7. Que la Pi arranque sola al encenderse
Ya lo hace `bash instalar_rl.sh` (servicios `conteo4-rl`, `semaforo-rl` y `agente-rl`). No importa si la
laptop todavía está apagada: la Pi reintenta sola cada pocos segundos.

---

## USO (cada vez)

1. **Laptop** → doble clic en `laptop\interfaz\iniciar_interfaz.bat`.
2. **Modo avanzado → pestaña Conexión → Cámaras simuladas** → revisa los 4 videos (botón *Elegir…*), puerto
   inicial **8080**, y pulsa **Iniciar cámaras**. El indicador pasa a "Activo · 4 cámaras" y aparecen las
   direcciones `192.168.1.33:8080 …`.
3. **Raspberry** (solo si NO instalaste los servicios; con ellos ya está corriendo):
   ```bash
   cd ~/RL_CV_laptop_automatica/raspberry
   python conteo4_laptop.py
   ```
   Si la IP de la laptop no es la de `LAPTOP_URL`, copia el comando que muestra la pestaña
   **Conexión** del Modo avanzado (botón *Copiar*), que ya trae la IP, el puerto, el token y las cámaras:
   ```bash
   python conteo4_laptop.py --laptop 192.168.1.33:8000 --token-laptop cambia-esto 192.168.1.33:8080 192.168.1.33:8081 192.168.1.33:8082 192.168.1.33:8083
   ```
4. **Mira** el programa: arriba dice "Todo funciona bien"; la pestaña **Semáforo** muestra el cruce
   (quién tiene verde, cuántos vehículos esperan), **Cámaras** el video con sus cajas e
   **Historial** los vehículos por hora, calle y tipo. Con **Modo avanzado** se ven además la
   confianza de YOLO en cada caja, los valores Q del agente y la temperatura de la Pi.
5. **Terminar**: cierra el programa (también apaga las cámaras simuladas). La Pi queda esperando;
   para apagarla bien usa *Modo avanzado → Raspberry → Apagar la Pi*.

En la Pi, cada 10 s verás líneas como estas (útiles para saber si va bien):
```
[ESTADO] YOLO 7.8 inf/s | Cam1:5(1.9fps) | ... | total 21 | CPU 64°C
[LAPTOP] video: 40.0 cuadros/s (10.0 por cámara), 1450 KB/s (11.3 Mbps), ... | CPU del hilo 3.0%
```

## Ajustes útiles

| Dónde | Ajuste | Para qué |
|---|---|---|
| `raspberry/conteo4.py` | `FPS_MAX_POR_CAMARA = 2` | Menos CPU y temperatura en la Pi (por defecto 0 = sin límite). Recomendado si la Pi pasa de 75-80 °C |
| `raspberry/conteo4.py` | `TRABAJADORES = 3` | 3 redes NCNN de 1 hilo en paralelo. Aguanta la carga mucho mejor que una red de 3 hilos. 1 = como antes (`HILOS_NCNN`) |
| `raspberry/conteo4.py` | `TRABAJADOR_EXTRA = True` | 4º trabajador de prioridad mínima en el núcleo libre (más inf/s; mídelo con `bench_pi.py`); se pausa sobre 77 °C (`TEMP_PAUSA_EXTRA`). `False` = deja ese núcleo libre |
| `raspberry/motor_ncnn.py` | `BF16 = False` | Pesos en bfloat16. Actívalo solo si `bench_pi.py` dice que es más rápido en tu Pi |
| `raspberry/conteo4.py` | `MOTOR = "ncnn"`, `ENTRADA_RECTANGULAR = True` | YOLO directo con ncnn y entrada 320x192 (~1,7-2x más rápido, mismas detecciones). Si algo falla, `MOTOR = "ultralytics"` vuelve a lo de antes |
| `raspberry/conteo4.py` | `CAMARAS` | `auto:8080`… = las cámaras simuladas de la laptop, encontrada sola. Pon IPs para cámaras reales |
| `raspberry/conteo4_laptop.py` | `FPS_VIDEO_LAPTOP = 10` | Tope de cuadros/s de video por cámara; bájalo a 5-6 si el WiFi va justo (o `--fps-video 5`) |
| `raspberry/conteo4_laptop.py` | `LAPTOP_URL` / `LAPTOP_TOKEN` | `"auto"` = encuentra la laptop sola; o una IP:puerto fija (o `--laptop` / `--token-laptop`). El token debe ser el mismo que en el programa |
| Programa → Modo avanzado → Conexión | Puerto / token | Deben coincidir con los de la Pi. Cambiarlos reinicia el receptor |
| Programa → Modo avanzado → Conexión | Retraso de visualización | Es el MÍNIMO: si YOLO va lento sube solo (hasta 2,5 s) para que las cajas no salten. Más = más suave; menos = más inmediato |
| Programa → Modo avanzado → Conexión | Ancho / Cuadros/s / Calidad del simulador | 640 / 10 / 75 es lo recomendado: más grande = más red y más CPU en la Pi |
| Programa → Modo avanzado → Cámaras | *Pausar video* | La Pi deja de mandar video (los conteos siguen) |
| Programa (arriba a la derecha) | *Tema claro / oscuro* y *Modo avanzado* | Se recuerdan al cerrar el programa |
| Programa → Modo avanzado → Raspberry | Modo y opciones de cada programa | Iniciar/detener/reiniciar y elegir los modos sin terminal (ver arriba) |

## Problemas comunes

| Síntoma | Qué revisar |
|---|---|
| La Pi: `No pude conectar a http://192.168.1.33:8080` | Cámaras no iniciadas (Uso, paso 2), IP de la laptop cambió, o firewall de Windows (paso 5) |
| La Pi: `esperando a encontrar la laptop en la red` | ¿Está abierto el programa? ¿Misma red? ¿Mismo token? Si la red bloquea el anuncio, usa la IP fija (ver *Arranque automático*) |
| La Pi: `[LAPTOP] Sin conexión con ws://...:8000/ws/pi` | ¿Está abierto el programa? ¿IP/puerto correctos en `LAPTOP_URL`? ¿Firewall? La Pi reintenta sola y guarda los datos mientras tanto |
| El programa: "Sin conexión con la Raspberry" | ¿Corre `conteo4_laptop.py` (no `conteo4.py`, que no envía nada)? ¿Token igual en ambos lados? |
| Se ven conteos pero no video | ¿Está en pausa (*Pausar video*)? El video solo se manda mientras la pestaña lo pide |
| «No se pudo abrir el puerto» en el programa | Otro programa usa el 8000 (¿quedó abierto otro Monitor?). Ciérralo o cambia el puerto en *Modo avanzado → Conexión* **y** en la Pi |
| Temperatura ≥ 80 °C | Ventilador / disipador, o `FPS_MAX_POR_CAMARA = 2`. El trabajador extra ya se pausa solo a 77 °C |
| `(extra en pausa por temperatura)` en `[ESTADO]` | La Pi está caliente y renuncia al 4º trabajador para no frenarse. Ponle ventilador |
| `ModuleNotFoundError` en la Pi | `pip install -r requirements.txt` en el mismo entorno de YOLO (ya no hace falta ultralytics ni torch) |
| La IP de la laptop no es 192.168.1.33 | Mírala en *Modo avanzado → Conexión* (o `ipconfig`) y usa el comando que muestra el programa |

## Probar todo SOLO en la laptop (sin la Pi)
```powershell
# Terminal 1: el programa (y luego Modo avanzado → Conexión → Iniciar cámaras)
cd laptop\interfaz;  python app.py
# Terminal 2: hace de Raspberry (con YOLO real; hace falta pip install -r raspberry\requirements.txt)
cd raspberry;  python conteo4_laptop.py --laptop localhost 127.0.0.1:8080 127.0.0.1:8081 127.0.0.1:8082 127.0.0.1:8083
```
Sin YOLO (más liviano): `cd laptop\interfaz; python pi_falsa.py --destino localhost:8000 ..\videos\prueba_1.mp4`.
Solo la ventana con datos inventados: `python app.py --falso`.

## Notas
- Los ajustes del programa (videos elegidos, puerto del simulador…) se guardan en el registro
  de Windows como *MonitorTrafico / InterfazLaptopV*, separados de los de V_final_final.
- El historial se guarda en `laptop\interfaz\historial_laptop.db` (SQLite). Para empezar de
  cero, cierra el programa y borra ese archivo.
- El token solo evita que otro equipo de la red se haga pasar por la Pi; cámbialo en ambos
  lados si quieres.
