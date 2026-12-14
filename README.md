# Think-Light: semáforo inteligente con conteo de vehículos

Una Raspberry Pi 4 cuenta los vehículos de las cuatro cámaras del cruce (YOLO + ByteTrack) y un agente de aprendizaje por refuerzo decide cuánto dura cada luz verde. La laptop muestra todo en el programa Monitor de tráfico.

Este repositorio tiene **solo lo que corre en la Raspberry Pi**, en la carpeta `Agente`. La Pi se controla desde la laptop, con el botón **Iniciar sistema** y la pestaña Raspberry (servicio `agente-rl`). Al encender la Pi solo arranca el agente; el conteo y el semáforo esperan el botón.

El programa de la laptop no está aquí: se abre desde la carpeta `Think_Light/Agente` de la laptop, con `laptop/interfaz/iniciar_interfaz.bat`.

## Instalar en la Raspberry Pi

```bash
git clone https://github.com/Sebas20960/Think-Light_Rasp.git
cd Think-Light_Rasp/Agente
source ~/yolo_env/bin/activate             # tu entorno de Python con YOLO
TMPDIR=/var/tmp pip install --no-cache-dir -r requirements.txt
bash instalar_rl.sh
```

Si el instalador agrega tu usuario al grupo `gpio`, reinicia una vez con `sudo reboot`.

El instalador crea el comando **`semaforo`**, que funciona desde cualquier carpeta. Para ver la lista de comandos:

```bash
semaforo ayuda
```

### Por qué `TMPDIR=/var/tmp`

En Raspberry Pi OS la carpeta `/tmp` está en la RAM. Mientras instala, pip descomprime ahí paquetes grandes como opencv, numpy o ncnn. Ese espacio se llena y sale `No space left on device`, aunque la tarjeta SD tenga espacio de sobra. Con `TMPDIR=/var/tmp`, pip usa `/var/tmp`, una carpeta que ya existe y está en la SD, y con `--no-cache-dir` no guarda una copia extra de lo que descarga.

Para dejarlo fijo y no tener que escribirlo cada vez:

```bash
echo 'export TMPDIR=/var/tmp' >> ~/.bashrc
source ~/.bashrc
```

pip borra sus archivos temporales al terminar. Si la instalación se corta a la mitad, limpia los restos con `sudo rm -rf /var/tmp/pip-*`.

## Actualizar la Raspberry Pi

Desde la carpeta donde clonaste el repositorio:

```bash
git pull
semaforo reiniciar
```

Si cambió `instalar_rl.sh`, vuelve a correrlo en la carpeta `Agente` (con el entorno de YOLO activado).

## Medir el rendimiento de la Pi (benchmark)

Copia y pega estos comandos en la Pi, desde la carpeta del repositorio. Los resultados quedan en la carpeta `benchmarks/`.

```bash
git pull                                             # trae la última versión de medir_pi.sh

# 1) Velocidad de YOLO. Pon la IP de la laptop con el simulador de cámaras abierto
#    (o quita la IP para medir con una imagen sintética). Tarda unos minutos.
bash benchmarks/medir_pi.sh bench 192.168.1.33:8080

# 2) Uso real: inicia el sistema con las 4 cámaras, espera unos 3 minutos y luego:
bash benchmarks/medir_pi.sh real

# 3) Subir los resultados a GitHub
bash benchmarks/medir_pi.sh subir
```

Para el paso 3, la primera vez `git push` pide usuario y contraseña: el usuario es el de GitHub y la contraseña es un **token** (GitHub ya no acepta la contraseña de la cuenta). El token se crea en GitHub: Settings → Developer settings → Personal access tokens → Fine-grained tokens, con acceso solo a este repositorio y el permiso **Contents: Read and write**.

## Probar en una máquina virtual

El instalador detecta que no es una Raspberry Pi y deja el semáforo con luces simuladas (`--sin-hardware`).

Pon la red de la máquina virtual en **Adaptador puente**: así funciona igual que la Pi real y encuentra la laptop sola. Con la red en **NAT**, la máquina virtual no recibe el anuncio de la laptop.
