"""
Interfaz base del patrón Strategy para comunicación con el peluche Felpudo.
Toda implementación concreta garantiza ejecución no bloqueante (fire-and-forget)
y tolerancia a fallos para nunca afectar los FPS de visión por computadora.
"""
from abc import ABC, abstractmethod
import asyncio
import threading
import time
from typing import Any, Dict, List, Optional


class RobotTransport(ABC):
    nombre_estrategia: str = "base"

    def __init__(self):
        self._lock = threading.Lock()
        self.disponible: bool = False
        self.ultimo_comando: Optional[str] = None
        self.ultimo_envio_ts: Optional[str] = None
        self.bateria_pct: Optional[int] = None
        self.historial_comandos: List[Dict[str, Any]] = []

    @abstractmethod
    def _enviar_sync(self, codigo: str, descripcion: str = "") -> bool:
        """Envía el comando de forma síncrona en un hilo secundario. Nunca debe lanzar excepciones."""

    def _registrar_envio(self, codigo: str, descripcion: str, exito: bool) -> None:
        ts_str = time.strftime("%H:%M:%S")
        with self._lock:
            self.disponible = exito
            self.ultimo_comando = codigo
            self.ultimo_envio_ts = ts_str
            self.historial_comandos.append(
                {
                    "hora": ts_str,
                    "estrategia": self.nombre_estrategia,
                    "comando": codigo,
                    "descripcion": descripcion,
                    "entregado_fisicamente": exito,
                }
            )
            if len(self.historial_comandos) > 50:
                self.historial_comandos = self.historial_comandos[-50:]

    async def enviar_comando(self, codigo: str, descripcion: str = "") -> None:
        """Dispara el envío del comando en un hilo secundario sin bloquear el event loop."""
        loop = asyncio.get_running_loop()
        loop.run_in_executor(None, self._enviar_sync, codigo, descripcion)

    def cerrar(self) -> None:
        """Libera recursos físicos (ej. puerto serial) al apagar el servidor."""
        return None

    @abstractmethod
    def estado(self) -> Dict[str, Any]:
        """Retorna diagnóstico actual del transporte para /api/estado."""
