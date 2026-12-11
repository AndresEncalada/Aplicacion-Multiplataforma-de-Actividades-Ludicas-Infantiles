"""
Estrategia TCP heredada: comunica FastAPI con el puente `/home/pi/server.py` (:41798)
de la SD original de la Raspberry Pi. La nueva arquitectura usa la estrategia `pi` (WebSocket).
"""
import socket
from typing import Any, Dict

from integracion.robot.base import RobotTransport


class TcpPiTransport(RobotTransport):
    nombre_estrategia = "tcp"

    def __init__(self, host: str = "192.168.1.200", port: int = 41798, timeout: float = 0.15):
        super().__init__()
        self.host = host
        self.port = port
        self.timeout = timeout

    def _enviar_sync(self, codigo: str, descripcion: str = "") -> bool:
        exito = False
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
                sock.settimeout(self.timeout)
                # El puente en la Raspberry Pi envía 'BIENVENIDO\n' al conectar
                try:
                    sock.recv(64)
                except Exception:
                    pass
                sock.sendall(codigo.encode("utf-8"))
                exito = True
        except Exception:
            exito = False

        self._registrar_envio(codigo, descripcion, exito)
        estado_txt = "ENTREGADO" if exito else "SIMULADO (Pi/Arduino desconectado)"
        desc_txt = f" ({descripcion})" if descripcion else ""
        print(f"[ROBOT TCP {self.host}:{self.port}] '{codigo}'{desc_txt} -> {estado_txt}")
        return exito

    def estado(self) -> Dict[str, Any]:
        return {
            "estrategia": self.nombre_estrategia,
            "host": self.host,
            "port": self.port,
            "conectado": self.disponible,
            "bateria_pct": self.bateria_pct,
            "ultimo_comando": self.ultimo_comando,
            "ultimo_envio": self.ultimo_envio_ts,
            "modo": "Raspberry Pi TCP Activo" if self.disponible else "Raspberry Pi TCP (No bloqueante / En espera)",
        }
