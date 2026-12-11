"""
Paquete de transporte del peluche Felpudo (Patrón Strategy).
Permite alternar entre Raspberry Pi (WebSocket, por defecto), puente TCP heredado (server.py),
Arduino directo (USB Serial) o Mock
mediante la variable de entorno FELPUDO_ARDUINO_MODE.
"""
from integracion.robot.base import RobotTransport
from integracion.robot.factory import crear_transporte_robot
from integracion.robot.mock_transport import MockTransport
from integracion.robot.pi_ws_transport import PiWsTransport
from integracion.robot.serial_transport import DirectSerialTransport
from integracion.robot.tcp_pi_transport import TcpPiTransport

__all__ = [
    "RobotTransport",
    "TcpPiTransport",
    "DirectSerialTransport",
    "MockTransport",
    "PiWsTransport",
    "crear_transporte_robot",
]
