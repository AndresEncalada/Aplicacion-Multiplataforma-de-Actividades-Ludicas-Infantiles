"""
Fachada compatible con el cliente de Arduino usando el patrón Strategy (`integracion.robot`).
Cambia el transporte sin modificar código mediante `FELPUDO_ARDUINO_MODE`:
  - `pi`     : Raspberry Pi con el agente Python (WebSocket /ws/pi) — por defecto
  - `tcp`    : puente TCP heredado (/home/pi/server.py)
  - `serial` : Arduino conectado directamente por USB Serial
  - `mock`   : Simulación local para desarrollo sin hardware
"""
from integracion.robot import (
    DirectSerialTransport,
    MockTransport,
    RobotTransport,
    TcpPiTransport,
    crear_transporte_robot,
)

# Alias de compatibilidad hacia atrás
ArduinoClient = TcpPiTransport

# Instancia global compartida creada por el factory según configuración (.env)
arduino_client: RobotTransport = crear_transporte_robot()

__all__ = [
    "ArduinoClient",
    "RobotTransport",
    "TcpPiTransport",
    "DirectSerialTransport",
    "MockTransport",
    "crear_transporte_robot",
    "arduino_client",
]
