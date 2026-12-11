"""
Configuración centralizada del backend Felpudo.
Lee variables de entorno del sistema y, opcionalmente, de `backend/.env`
sin requerir dependencias externas adicionales.
"""
from dataclasses import dataclass
import os
from pathlib import Path
from typing import Union

BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"


def _cargar_dotenv(ruta: Path) -> None:
    """Carga pares KEY=VALUE desde .env si existe, respetando variables ya definidas en el entorno."""
    if not ruta.exists():
        return
    try:
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            clave, valor = linea.split("=", 1)
            clave = clave.strip()
            valor = valor.strip().strip('"').strip("'")
            if clave and clave not in os.environ:
                os.environ[clave] = valor
    except Exception as exc:
        print(f"[Config] No se pudo leer {ruta}: {exc}")


_cargar_dotenv(ENV_FILE)


def _env_int(clave: str, defecto: int) -> int:
    try:
        return int(os.environ.get(clave, str(defecto)))
    except ValueError:
        return defecto


def _env_float(clave: str, defecto: float) -> float:
    try:
        return float(os.environ.get(clave, str(defecto)))
    except ValueError:
        return defecto


def parsear_fuente_camara(valor: str) -> Union[int, str]:
    """
    Convierte '2' -> 2 (índice V4L2) o mantiene rutas persistentes como
    '/dev/video2' o '/dev/v4l/by-id/usb-HD_USB_Camera-...'.
    """
    limpio = (valor or "0").strip()
    if limpio.isdigit():
        return int(limpio)
    return limpio


DEFAULT_DEV_JWT_SECRET = "felpudo_secret_key_tesis_educacion_inicial_2026_hs256_secure"


def _env_bool(clave: str, defecto: bool) -> bool:
    val = os.environ.get(clave)
    if val is None:
        return defecto
    return val.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    # Entorno (dev | prod)
    env: str = os.environ.get("FELPUDO_ENV", "dev").strip().lower()

    # Servidor HTTP/WebSocket
    server_host: str = os.environ.get("FELPUDO_SERVER_HOST", "0.0.0.0")
    server_port: int = _env_int("FELPUDO_SERVER_PORT", 8000)

    # Base de datos (PostgreSQL 16 recomendado; fallback automático a SQLite WAL en dev)
    database_url: str = os.environ.get(
        "FELPUDO_DB_URL",
        "postgresql+psycopg://felpudo:felpudo_pg_2026@127.0.0.1:5432/base_tesis",
    )
    sqlite_fallback_path: str = os.environ.get(
        "FELPUDO_SQLITE_FALLBACK",
        str(BACKEND_DIR / "integracion" / "felpudo.db"),
    )

    # Cámara (HD USB Camera validada: MJPG 640x480 @ 30fps)
    camera_source: str = os.environ.get("FELPUDO_CAMERA_SOURCE", "0")
    camera_fourcc: str = os.environ.get("FELPUDO_CAMERA_FOURCC", "MJPG").upper()
    camera_width: int = _env_int("FELPUDO_CAMERA_WIDTH", 640)
    camera_height: int = _env_int("FELPUDO_CAMERA_HEIGHT", 480)
    camera_fps: int = _env_int("FELPUDO_CAMERA_FPS", 30)
    camera_warmup_frames: int = _env_int("FELPUDO_CAMERA_WARMUP_FRAMES", 5)

    # Origen del video para las actividades:
    #   pi    -> frames enviados por la Raspberry Pi por WebSocket (/ws/pi)
    #   local -> cámara USB conectada al servidor (modo de desarrollo / heredado)
    camera_mode: str = os.environ.get("FELPUDO_CAMERA_MODE", "pi").strip().lower()

    # Raspberry Pi (pantalla HDMI del niño + cámara + serial ESP32/Arduino)
    pi_token: str = os.environ.get("FELPUDO_PI_TOKEN", "felpudo_pi_dev_token")
    pi_frame_max_age: float = _env_float("FELPUDO_PI_FRAME_MAX_AGE", 1.0)
    pi_camera_fps: int = _env_int("FELPUDO_PI_CAMERA_FPS", 12)

    # Transporte del peluche Felpudo (Patrón Strategy: pi | tcp | serial | mock)
    arduino_mode: str = os.environ.get("FELPUDO_ARDUINO_MODE", "pi").strip().lower()
    arduino_host: str = os.environ.get("FELPUDO_ARDUINO_HOST", "192.168.1.200")
    arduino_port: int = _env_int("FELPUDO_ARDUINO_PORT", 41798)
    arduino_timeout: float = _env_float("FELPUDO_ARDUINO_TIMEOUT", 0.15)
    arduino_serial_port: str = os.environ.get("FELPUDO_ARDUINO_SERIAL_PORT", "/dev/ttyUSB0")
    arduino_serial_baud: int = _env_int("FELPUDO_ARDUINO_SERIAL_BAUD", 9600)

    # Seguridad JWT y respaldo Django
    jwt_secret: str = os.environ.get("FELPUDO_JWT_SECRET", DEFAULT_DEV_JWT_SECRET)
    jwt_exp_seconds: int = _env_int("FELPUDO_JWT_EXP_SECONDS", 60 * 60 * 12)
    report_token_exp_seconds: int = _env_int("FELPUDO_REPORT_TOKEN_EXP_SECONDS", 60)
    strict_ws_auth: bool = _env_bool("FELPUDO_STRICT_WS_AUTH", False)
    django_url: str = os.environ.get("FELPUDO_DJANGO_URL", "http://192.168.1.200:8000")
    django_timeout: float = _env_float("FELPUDO_DJANGO_TIMEOUT", 0.6)

    def validar_seguridad(self) -> None:
        if self.env == "prod" and (
            not self.jwt_secret
            or self.jwt_secret == DEFAULT_DEV_JWT_SECRET
            or len(self.jwt_secret) < 32
        ):
            raise RuntimeError(
                "En FELPUDO_ENV=prod debes definir FELPUDO_JWT_SECRET (>= 32 caracteres) en .env."
            )
        if self.env == "prod" and self.pi_token == "felpudo_pi_dev_token":
            raise RuntimeError(
                "En FELPUDO_ENV=prod debes definir FELPUDO_PI_TOKEN (el mismo valor en la Raspberry Pi)."
            )
        if self.jwt_secret == DEFAULT_DEV_JWT_SECRET:
            print(
                "[Seguridad] AVISO: usando clave JWT de desarrollo. "
                "Define FELPUDO_JWT_SECRET en backend/.env para producción."
            )

    @property
    def camera_source_parsed(self) -> Union[int, str]:
        return parsear_fuente_camara(self.camera_source)


settings = Settings()
