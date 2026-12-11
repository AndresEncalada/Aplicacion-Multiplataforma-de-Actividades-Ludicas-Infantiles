"""
Punto de entrada: `python3 -m felpudo_pi`

Hilos:
  - principal : pygame (pantalla HDMI). SDL exige que la ventana viva en el hilo principal.
  - red       : asyncio + WebSocket con el backend
  - camara    : captura USB
  - audio     : voz (espeak-ng) y efectos
  - serial    : peluche (Arduino) y luces (ESP32)
  - bateria   : UPS Hat por I2C
"""
import queue
import signal
import sys

from felpudo_pi.audio import Audio
from felpudo_pi.camara import Camara
from felpudo_pi.cliente import ClienteBackend
from felpudo_pi.config import ConfigPi
from felpudo_pi.pantalla import Pantalla
from felpudo_pi.perifericos import MonitorBateria, Perifericos
from felpudo_pi.recursos import Recursos


def main() -> int:
    cfg = ConfigPi()
    cfg.cache_dir.mkdir(parents=True, exist_ok=True)
    print(f"=== Felpudo Pi === backend={cfg.backend} cámara={cfg.camara_fuente} serial={cfg.serial_peluche}")

    cola_ui: "queue.Queue[dict]" = queue.Queue()
    camara = Camara(cfg.camara_fuente_parseada, cfg.camara_ancho, cfg.camara_alto, cfg.camara_fps, cfg.jpeg_calidad)
    audio = Audio(cfg, cfg.cache_dir)
    recursos = Recursos(cfg.url_media, cfg.cache_dir)

    cliente: ClienteBackend  # se asigna abajo; los callbacks lo usan cuando ya existe
    perifericos = Perifericos(cfg, al_sensor=lambda dato: cliente.enviar_evento({"tipo": "sensor", "dato": dato}))
    cliente = ClienteBackend(cfg, camara, perifericos, audio, recursos, cola_ui)
    bateria = MonitorBateria(cfg.i2c_bus, cfg.ups_direccion,
                             al_leer=lambda lectura: cliente.enviar_evento({"tipo": "bateria", **lectura}))

    audio.iniciar()  # antes de abrir la pantalla para fijar la configuración del mezclador
    pantalla = Pantalla(cfg, camara, cola_ui)
    ancho, alto = pantalla.iniciar()
    cliente.resolucion_pantalla = f"{ancho}x{alto}"

    perifericos.iniciar()
    if cfg.bateria:
        bateria.iniciar()
    cliente.iniciar()

    def _salir(*_):
        pantalla.activo = False

    signal.signal(signal.SIGTERM, _salir)
    signal.signal(signal.SIGINT, _salir)

    try:
        pantalla.ejecutar()
    finally:
        cliente.detener()
        camara.activar(False)
        perifericos.enviar_luces("apagar")
        perifericos.detener()
        bateria.detener()
    return 0


if __name__ == "__main__":
    sys.exit(main())
