# Think-Light: semáforo inteligente con conteo de vehículos

Una Raspberry Pi 4 cuenta los vehículos de las cuatro cámaras del cruce (YOLO + ByteTrack) y un agente de aprendizaje por refuerzo decide cuánto dura cada luz verde. La laptop muestra todo en el programa Monitor de tráfico.

Este repositorio tiene **solo lo que corre en la Raspberry Pi**, en dos versiones. **Instala solo una**, porque usan los mismos nombres de servicio.

| Carpeta | Cómo se controla la Pi |
|---|---|
| `Sin_Agente` | Con comandos en la Pi (`semaforo estado`, `semaforo reiniciar`…). Al encender la Pi, el conteo y el semáforo arrancan solos. |
| `Agente` | Desde la laptop, con el botón **Iniciar sistema** y la pestaña Raspberry (servicio `agente-rl`). Al encender la Pi solo arranca el agente; el conteo y el semáforo esperan el botón. |

El programa de la laptop no está aquí: se abre desde la carpeta `Think_Light` de la laptop (`Agente` o `Sin_Agente`, la misma versión que en la Pi), con `laptop/interfaz/iniciar_interfaz.bat`.

## Instalar en la Raspberry Pi

```bash
git clone https://github.com/Sebas20960/Think-Light_V_1.git
cd Think-Light_V_1/Agente                  # o Think-Light_V_1/Sin_Agente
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

```bash
cd ~/Think-Light_V_1
git pull
semaforo reiniciar
```

Si cambió `instalar_rl.sh`, vuelve a correrlo en la carpeta de tu versión (con el entorno de YOLO activado).

## Medir el rendimiento de la Pi (benchmark)

Copia y pega estos comandos en la Pi. Los resultados quedan en la carpeta `benchmarks/` del repositorio.

```bash
cd ~/Think-Light_V_1
git pull                                             # trae el script medir_pi.sh

# 1) Velocidad de YOLO. Pon la IP de la laptop con el simulador de cámaras abierto
#    (o quita la IP para medir con una imagen sintética). Tarda unos minutos.
bash benchmarks/medir_pi.sh bench 192.168.1.33:8080

# 2) Uso real: inicia el sistema con las 4 cámaras, espera unos 3 minutos y luego:
bash benchmarks/medir_pi.sh real

# 3) Subir los resultados a GitHub
bash benchmarks/medir_pi.sh subir
```

Para el paso 3, la primera vez `git push` pide usuario y contraseña: el usuario es el de GitHub y la contraseña es un **token** (GitHub ya no acepta la contraseña de la cuenta). El token se crea en GitHub: Settings → Developer settings → Personal access tokens → Fine-grained tokens, con acceso solo a este repositorio y el permiso **Contents: Read and write**.

## Si ya lo tenías instalado con las carpetas viejas

Antes el código de la Pi estaba en `RL_CV_laptop/raspberry` y `RL_CV_laptop_automatica/raspberry`. Al hacer `git pull` esas carpetas desaparecen y los servicios instalados dejan de funcionar, porque apuntan a ellas. Hay que correr el instalador una vez desde la carpeta nueva:

```bash
cd ~/Think-Light_V_1                       # la carpeta donde clonaste el repositorio
git pull
ls /etc/systemd/system/conteo4-rl.service.d 2>/dev/null && sudo rm -r /etc/systemd/system/conteo4-rl.service.d && sudo systemctl daemon-reload
source ~/yolo_env/bin/activate             # tu entorno de Python con YOLO
cd Agente                                  # o Sin_Agente
bash instalar_rl.sh
semaforo ayuda
```

La tercera línea borra el ajuste manual del conteo (por ejemplo el de la máquina virtual) si existe; si no existe, no hace nada. No hace falta volver a instalar las librerías con pip.

## Cambiar de una versión a la otra

Las dos versiones usan los mismos servicios (`conteo4-rl`, `semaforo-rl`), así que no hay que desinstalar nada: el instalador de la otra versión los reescribe para que apunten a su carpeta.

1. Borra el ajuste manual del conteo, si existe (por ejemplo el de la máquina virtual, ver abajo). Si queda, tiene prioridad sobre el servicio nuevo y seguiría corriendo el conteo de la carpeta anterior:

   ```bash
   ls /etc/systemd/system/conteo4-rl.service.d 2>/dev/null && sudo rm -r /etc/systemd/system/conteo4-rl.service.d && sudo systemctl daemon-reload
   ```

2. Corre `bash instalar_rl.sh` en la carpeta de la versión nueva (con el entorno de YOLO activado). El comando `semaforo` pasa a ser el de esa versión.
3. En la laptop abre el programa de esa misma versión.

Para volver de `Agente` a `Sin_Agente`, corre el `instalar_rl.sh` de `Sin_Agente` y apaga el agente con `sudo systemctl disable --now agente-rl`.

## Probar en una máquina virtual

El instalador detecta que no es una Raspberry Pi y deja el semáforo con luces simuladas (`--sin-hardware`).

Lo más simple es poner la red de la máquina virtual en **Adaptador puente**: así funciona igual que la Pi real y encuentra la laptop sola. Con la red en **NAT**, la máquina virtual no recibe el anuncio de la laptop; en ese caso se le indica la laptop a mano (en VirtualBox, la laptop es `10.0.2.2`) con un ajuste del servicio:

```bash
cd ~/Think-Light_V_1/Sin_Agente                     # la carpeta que instalaste
sudo mkdir -p /etc/systemd/system/conteo4-rl.service.d
printf '[Service]\nExecStart=\nExecStart=%s %s/conteo4_laptop.py --sin-pantalla --laptop 10.0.2.2:8000\n' "$VIRTUAL_ENV/bin/python" "$PWD" | sudo tee /etc/systemd/system/conteo4-rl.service.d/vm.conf
sudo systemctl daemon-reload
semaforo reiniciar
```

(con el entorno de YOLO activado; esto es para `Sin_Agente`). Ese ajuste deja fijo el puerto 8000: si cambias el receptor en la laptop, la Pi no lo sigue. Para quitarlo, usa el comando del paso 1 de la sección anterior.
