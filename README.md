# Think-Light: semáforo inteligente con conteo de vehículos

Una Raspberry Pi 4 cuenta los vehículos de las cuatro cámaras del cruce (YOLO + ByteTrack) y un agente de aprendizaje por refuerzo decide cuánto dura cada luz verde. La laptop muestra todo en el programa Monitor de tráfico.

El repositorio tiene dos versiones. **Instala solo una en la Raspberry Pi**, porque usan los mismos nombres de servicio.

| Carpeta | Cómo se controla la Pi |
|---|---|
| `RL_CV_laptop` | Con comandos en la Pi (`bash modo.sh estado/pruebas/auto/reiniciar/logs`). |
| `RL_CV_laptop_automatica` | Con botones desde la laptop (pestaña Raspberry), gracias al servicio `agente-rl`. |

## Instalar en la Raspberry Pi

```bash
git clone https://github.com/Sebas20960/Think-Light_V_1.git
cd Think-Light_V_1/RL_CV_laptop_automatica/raspberry   # o RL_CV_laptop/raspberry
source ~/yolo_env/bin/activate                          # tu entorno de Python con YOLO
TMPDIR=/var/tmp pip install --no-cache-dir -r requirements.txt
bash instalar_rl.sh
```

Si el instalador agrega tu usuario al grupo `gpio`, reinicia una vez con `sudo reboot`.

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
cd RL_CV_laptop_automatica/raspberry   # o RL_CV_laptop/raspberry
bash modo.sh reiniciar
```

## En la laptop

Abre `laptop/interfaz/iniciar_interfaz.bat` de la misma versión que instalaste en la Pi. Los videos de prueba para las cámaras simuladas no están en el repositorio: ponlos en `laptop/videos` (ver `LEEME.txt` de esa carpeta).

Más detalles en el `LEEME.md` de cada versión.
