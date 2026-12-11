"""
Configuración del agente de la Raspberry Pi.
Lee variables de entorno y, si existe, el archivo indicado por FELPUDO_PI_ENV
(por defecto /etc/felpudo-pi.env o edge_pi/.env).
"""
from dataclasses import dataclass, field
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _cargar_env() -> None:
    candidatos = [os.environ.get("FELPUDO_PI_ENV", ""), "/etc/felpudo-pi.env", str(RAIZ / ".env")]
    for ruta in candidatos:
        if not ruta or not Path(ruta).is_file():
            continue
        for linea in Path(ruta).read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            clave, valor = linea.split("=", 1)
            os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))
        return


_cargar_env()


def _s(clave: str, defecto: str) -> str:
    return os.environ.get(clave, defecto).strip()


def _i(clave: str, defecto: int) -> int:
    try:
        return int(_s(clave, str(defecto)), 0)  # admite "0x36"
    except ValueError:
        return defecto


def _b(clave: str, defecto: bool) -> bool:
    return _s(clave, "1" if defecto else "0").lower() in ("1", "true", "yes", "on", "si")


@dataclass
class ConfigPi:
    # Backend FastAPI (PC/servidor con YOLO/ONNX)
    backend: str = field(default_factory=lambda: _s("FELPUDO_BACKEND", "192.168.1.10:8000"))
    token: str = field(default_factory=lambda: _s("FELPUDO_PI_TOKEN", "felpudo_pi_dev_token"))
    usar_tls: bool = field(default_factory=lambda: _b("FELPUDO_TLS", False))

    # Cámara USB de la Pi
    camara_fuente: str = field(default_factory=lambda: _s("FELPUDO_CAMARA", "0"))
    camara_ancho: int = field(default_factory=lambda: _i("FELPUDO_CAMARA_ANCHO", 640))
    camara_alto: int = field(default_factory=lambda: _i("FELPUDO_CAMARA_ALTO", 480))
    camara_fps: int = field(default_factory=lambda: _i("FELPUDO_CAMARA_FPS", 15))
    jpeg_calidad: int = field(default_factory=lambda: _i("FELPUDO_JPEG_CALIDAD", 70))

    # Pantalla HDMI
    pantalla_completa: bool = field(default_factory=lambda: _b("FELPUDO_PANTALLA_COMPLETA", True))
    ventana_ancho: int = field(default_factory=lambda: _i("FELPUDO_VENTANA_ANCHO", 1280))
    ventana_alto: int = field(default_factory=lambda: _i("FELPUDO_VENTANA_ALTO", 720))
    fps_pantalla: int = field(default_factory=lambda: _i("FELPUDO_FPS_PANTALLA", 24))
    espejo: bool = field(default_factory=lambda: _b("FELPUDO_ESPEJO", True))

    # Audio y voz
    voz: str = field(default_factory=lambda: _s("FELPUDO_VOZ", "es-419"))
    voz_velocidad: int = field(default_factory=lambda: _i("FELPUDO_VOZ_VELOCIDAD", 135))
    voz_tono: int = field(default_factory=lambda: _i("FELPUDO_VOZ_TONO", 60))

    # Serial: peluche (Arduino) y luces (ESP32). Si SERIAL_LUCES está vacío, todo va por el mismo puerto.
    serial_peluche: str = field(default_factory=lambda: _s("FELPUDO_SERIAL", "auto"))
    serial_baud: int = field(default_factory=lambda: _i("FELPUDO_SERIAL_BAUD", 9600))
    serial_luces: str = field(default_factory=lambda: _s("FELPUDO_SERIAL_LUCES", ""))
    serial_luces_baud: int = field(default_factory=lambda: _i("FELPUDO_SERIAL_LUCES_BAUD", 115200))

    # Batería UPS Hat (I2C)
    bateria: bool = field(default_factory=lambda: _b("FELPUDO_BATERIA", True))
    i2c_bus: int = field(default_factory=lambda: _i("FELPUDO_I2C_BUS", 1))
    ups_direccion: int = field(default_factory=lambda: _i("FELPUDO_UPS_DIRECCION", 0x36))

    cache_dir: Path = field(default_factory=lambda: Path(_s("FELPUDO_CACHE", str(RAIZ / ".cache"))))

    @property
    def url_ws(self) -> str:
        esquema = "wss" if self.usar_tls else "ws"
        return f"{esquema}://{self.backend}/ws/pi?token={self.token}"

    @property
    def url_media(self) -> str:
        esquema = "https" if self.usar_tls else "http"
        return f"{esquema}://{self.backend}/media/"

    @property
    def camara_fuente_parseada(self):
        return int(self.camara_fuente) if self.camara_fuente.isdigit() else self.camara_fuente
