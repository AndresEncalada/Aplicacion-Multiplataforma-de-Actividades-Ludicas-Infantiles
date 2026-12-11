"""
Estrategia Mock: simulación local instantánea para desarrollo y pruebas sin hardware físico.
"""
from typing import Any, Dict

from integracion.robot.base import RobotTransport


class MockTransport(RobotTransport):
    nombre_estrategia = "mock"

    def _enviar_sync(self, codigo: str, descripcion: str = "") -> bool:
        self._registrar_envio(codigo, descripcion, True)
        desc_txt = f" ({descripcion})" if descripcion else ""
        print(f"[ROBOT MOCK] '{codigo}'{desc_txt} -> SIMULADO OK")
        return True

    def estado(self) -> Dict[str, Any]:
        return {
            "estrategia": self.nombre_estrategia,
            "conectado": True,
            "ultimo_comando": self.ultimo_comando,
            "ultimo_envio": self.ultimo_envio_ts,
            "modo": "Simulación Local (Mock)",
        }
