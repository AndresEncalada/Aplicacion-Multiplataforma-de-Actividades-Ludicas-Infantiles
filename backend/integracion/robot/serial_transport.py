"""
Estrategia USB Serial Directo: comunica FastAPI directamente con el Arduino
conectado por cable USB a la PC/servidor (sin pasar por la Raspberry Pi).
"""
import threading
from typing import Any, Dict, Optional

from integracion.robot.base import RobotTransport


class DirectSerialTransport(RobotTransport):
    nombre_estrategia = "serial"

    def __init__(self, port: str = "/dev/ttyUSB0", baudrate: int = 9600, timeout: float = 0.2):
        super().__init__()
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self._serial_lock = threading.Lock()
        self._conn = None
        self.ultimo_error: Optional[str] = None

    def _asegurar_conexion(self) -> bool:
        if self._conn is not None and getattr(self._conn, "is_open", False):
            return True
        try:
            import serial  # type: ignore
        except ImportError:
            self.ultimo_error = (
                "Falta la dependencia 'pyserial'. Instálala con: uv add pyserial"
            )
            return False

        try:
            self._conn = serial.Serial(self.port, self.baudrate, timeout=self.timeout)
            self.ultimo_error = None
            return True
        except Exception as exc:
            self._conn = None
            self.ultimo_error = f"No se pudo abrir puerto serial {self.port}: {exc}"
            return False

    def _enviar_sync(self, codigo: str, descripcion: str = "") -> bool:
        exito = False
        with self._serial_lock:
            if self._asegurar_conexion() and self._conn is not None:
                try:
                    self._conn.write(codigo.encode("utf-8"))
                    self._conn.flush()
                    exito = True
                except Exception as exc:
                    self.ultimo_error = f"Error escribiendo en {self.port}: {exc}"
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                    self._conn = None
                    exito = False

        self._registrar_envio(codigo, descripcion, exito)
        estado_txt = "ENTREGADO" if exito else f"ERROR ({self.ultimo_error or 'desconectado'})"
        desc_txt = f" ({descripcion})" if descripcion else ""
        print(f"[ROBOT SERIAL {self.port}@{self.baudrate}] '{codigo}'{desc_txt} -> {estado_txt}")
        return exito

    def cerrar(self) -> None:
        with self._serial_lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None

    def estado(self) -> Dict[str, Any]:
        return {
            "estrategia": self.nombre_estrategia,
            "serial_port": self.port,
            "baudrate": self.baudrate,
            "conectado": self.disponible,
            "error": self.ultimo_error,
            "ultimo_comando": self.ultimo_comando,
            "ultimo_envio": self.ultimo_envio_ts,
            "modo": "Arduino USB Directo Activo" if self.disponible else "Arduino USB Directo (En espera)",
        }
