# `edge_pi` — Agente Felpudo para la Raspberry Pi 3B+

Programa en **Python** (reemplaza al antiguo `server.py` + `battery.py` y al binario Rust) que convierte
la Raspberry Pi en la **estación del niño**:

| Función | Cómo |
|---|---|
| Pantalla HDMI del niño | `pygame` a pantalla completa, sin escritorio (KMS/DRM en Pi OS Lite) |
| Cámara | USB, MJPG 640×480; el JPEG de la cámara se reenvía **sin recomprimir** (ahorra CPU) |
| Audio | Efectos descargados del backend + voz offline con `espeak-ng` (en caché) |
| Luces | ESP32 por serial (`LUZ:<PATRON>`) |
| Peluche | Arduino por serial (códigos heredados `CC`, `NA`, `MD4`, …) y lectura de sensores (`TCA`, …) |
| Batería | Raspi UPS Hat por I2C `0x36` |

Toda la inteligencia (YOLO-Pose, ONNX) corre en el **backend**; la Pi solo muestra, suena, ilumina y transmite video.

## Flujo

```
Tablet (Godot)            Backend FastAPI                          Raspberry Pi (este agente)
──────────────            ───────────────                          ──────────────────────────
POST /api/sesion/iniciar ─▶ crea sesión en BD
POST /api/sesion/actividad▶ motor de sesión ── escena "instruccion" ─▶ pantalla + voz + LUZ:INSTRUCCION + MD4
                                           ◀── frames JPEG (WiFi) ──── cámara
                            YOLO / ONNX → acierto | fallo
                            registra en BD ── escena "celebracion" ─▶ confeti + "¡Muy bien!" + LUZ:EXITO + CC
/ws/monitor ◀── eventos + vista previa
POST /api/sesion/finalizar ▶ detiene motor, estadísticas ── escena "espera" ─▶ Felpudo saluda
```

La Pi se conecta **como cliente** a `ws://<backend>/ws/pi?token=...`: no hace falta saber su IP
y se reconecta sola si se cae el WiFi o se reinicia el backend.

## Pantallas (escenas)

| Escena | Cuándo | Qué ve el niño |
|---|---|---|
| `conectando` | sin conexión con el backend | Felpudo + "Conectando…" |
| `espera` | sin actividad | Felpudo saludando |
| `instruccion` | nueva orden | texto grande, pictograma (si hay), puntos de progreso, barra de tiempo, espejo de cámara |
| `pista` | mostró otro pictograma | "Esa es la serpiente. ¡Busca el león!" |
| `cuenta_regresiva` | antes de empezar | 3, 2, 1… |
| `celebracion` | acierto | confeti, estrellas, Felpudo saltando, sonido de éxito |
| `animo` | tiempo agotado | mensaje amable (colores suaves, nunca rojo) |
| `fin` | actividad terminada | estrellas según aciertos |

## Protocolo backend ↔ Pi (`/ws/pi`)

**Pi → backend**
- binario: frame JPEG
- `{"tipo":"hola","version":"1.0.0","equipo":"...","pantalla":"1280x720","perifericos":{...}}`
- `{"tipo":"sensor","dato":"TCA"}`
- `{"tipo":"bateria","disponible":true,"pct":85,"voltaje":4.08}`

**backend → Pi**
- `{"tipo":"escena","escena":"instruccion","texto":"Toca tu cabeza","imagen":"pictogramas/leon.png","audio":{"archivo":"sonidos/exito.ogg","decir":"Toca tu cabeza"},"luces":"instruccion","peluche":"CA3","progreso":"3/10","tiempo_limite":15}`
- `{"tipo":"camara","activa":true,"fps":12}`
- `{"tipo":"peluche","codigo":"CC"}`

Las imágenes y sonidos se descargan de `http://<backend>/media/...` y quedan en caché.

## Protocolo serial para el ESP32 (luces)

Una línea ASCII por orden, terminada en `\n`:

| Línea | Sugerencia de patrón |
|---|---|
| `LUZ:INSTRUCCION` | azul/amarillo suave, respirando |
| `LUZ:EXITO` | verde + arcoíris rápido (~2 s) |
| `LUZ:FALLO` | naranja suave parpadeando (no rojo) |
| `LUZ:ESPERA` | blanco tenue, respirando lento |
| `LUZ:FIN` | arcoíris girando |
| `LUZ:APAGAR` | todo apagado |

- **Un solo microcontrolador** (ESP32 reemplaza al Arduino): todo va por `FELPUDO_SERIAL`; el firmware
  debe ignorar las líneas que no entienda.
- **Arduino + ESP32 aparte**: pon el puerto del ESP32 en `FELPUDO_SERIAL_LUCES` (usa rutas fijas
  `/dev/serial/by-id/...` para que no se intercambien al reconectar).
- **Sin hardware todavía**: `FELPUDO_SERIAL=mock` imprime los comandos en el log.

Los toques del peluche se leen como líneas (`TCA`, `TMD`, `TMI`, `TOI`, `TPI`) y se reenvían al backend.

## Instalación en la Raspberry Pi 3B+

> La SD original (Raspbian 2018, Python 3.5) es demasiado antigua para OpenCV y pygame actuales.
> Usa una **SD nueva** con **Raspberry Pi OS Bookworm Lite (32 o 64 bits)** y guarda la vieja como respaldo.

1. Graba la SD con Raspberry Pi Imager (habilita SSH, usuario `pi`, WiFi y zona horaria `America/Guayaquil`).
2. Recomendado para la Pi 3B+: pantalla a 720p. En `/boot/firmware/cmdline.txt` añade al final de la línea:
   `video=HDMI-A-1:1280x720@60`
3. Copia la carpeta y ejecuta el instalador:
   ```bash
   scp -r edge_pi pi@<ip-de-la-pi>:~/
   ssh pi@<ip-de-la-pi>
   cd edge_pi && sudo ./instalar.sh
   sudo nano /etc/felpudo-pi.env      # FELPUDO_BACKEND y FELPUDO_PI_TOKEN
   sudo systemctl restart felpudo-pi
   journalctl -u felpudo-pi -f
   ```
4. En el backend (`backend/.env`) usa el **mismo** `FELPUDO_PI_TOKEN` y `FELPUDO_CAMERA_MODE=pi`.

Audio por HDMI: si no suena, revisa `aplay -l` y fija la tarjeta con `AUDIODEV=hw:<n>` en `/etc/felpudo-pi.env`.

## Probar en una PC (sin Raspberry Pi)

```bash
cd edge_pi
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # Python >= 3.13: pygame-ce
FELPUDO_BACKEND=127.0.0.1:8000 FELPUDO_PANTALLA_COMPLETA=0 FELPUDO_SERIAL=mock FELPUDO_BATERIA=0 \
  .venv/bin/python -m felpudo_pi
```
Se abre una ventana 1280×720 con la pantalla del niño y usa la webcam de la PC. `Esc` cierra.
