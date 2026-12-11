"""
Estrategia Pi WebSocket: los comandos del peluche viajan por la conexión persistente
`/ws/pi` hacia el agente Python de la Raspberry Pi, que es quien tiene el puerto serial
del Arduino/ESP32. Es la estrategia por defecto de la nueva arquitectura.
"""
from typing import Any, Dict

from integracion.robot.base import RobotTransport


class PiWsTransport(RobotTransport):
    nombre_estrategia = "pi"

    def _enviar_sync(self, codigo: str, descripcion: str = "") -> bool:
        # No se usa: el envío es asíncrono sobre el WebSocket de la Pi.
        return False

    async def enviar_comando(self, codigo: str, descripcion: str = "") -> None:
        from services.pi_hub import pi_hub  # import diferido para evitar ciclos

        exito = await pi_hub.peluche(codigo)
        self._registrar_envio(codigo, descripcion, exito)
        estado_txt = "ENTREGADO" if exito else "DESCARTADO (Pi desconectada)"
        desc_txt = f" ({descripcion})" if descripcion else ""
        print(f"[ROBOT PI-WS] '{codigo}'{desc_txt} -> {estado_txt}")

    def estado(self) -> Dict[str, Any]:
        from services.pi_hub import pi_hub

        return {
            "estrategia": self.nombre_estrategia,
            "conectado": pi_hub.conectado,
            "ultimo_comando": self.ultimo_comando,
            "ultimo_envio": self.ultimo_envio_ts,
            "modo": "Raspberry Pi (WebSocket) activa" if pi_hub.conectado else "Raspberry Pi (WebSocket) en espera",
        }
