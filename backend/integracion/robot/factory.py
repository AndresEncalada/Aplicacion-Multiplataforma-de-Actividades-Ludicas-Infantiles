"""
Factory del patrón Strategy para instanciar el transporte del peluche según configuración (.env).
"""
from typing import Optional

from core.config import settings
from integracion.robot.base import RobotTransport
from integracion.robot.mock_transport import MockTransport
from integracion.robot.pi_ws_transport import PiWsTransport
from integracion.robot.serial_transport import DirectSerialTransport
from integracion.robot.tcp_pi_transport import TcpPiTransport


def crear_transporte_robot(modo: Optional[str] = None) -> RobotTransport:
    estrategia = (modo or settings.arduino_mode or "pi").strip().lower()

    if estrategia == "serial":
        return DirectSerialTransport(
            port=settings.arduino_serial_port,
            baudrate=settings.arduino_serial_baud,
            timeout=settings.arduino_timeout,
        )
    if estrategia == "mock":
        return MockTransport()
    if estrategia == "pi":
        return PiWsTransport()

    if estrategia != "tcp":
        print(
            f"[RobotFactory] Modo desconocido '{estrategia}'. "
            "Usando estrategia por defecto 'pi'."
        )
        return PiWsTransport()

    return TcpPiTransport(
        host=settings.arduino_host,
        port=settings.arduino_port,
        timeout=settings.arduino_timeout,
    )
