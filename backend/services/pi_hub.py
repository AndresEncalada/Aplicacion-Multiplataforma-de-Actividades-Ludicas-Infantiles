"""
Hub de comunicación con la Raspberry Pi (pantalla HDMI del niño, cámara y periféricos).

La Pi se conecta como CLIENTE a `ws://<backend>/ws/pi?token=...` (así el backend no necesita
conocer la IP de la Pi). Por ese único WebSocket:

  Pi -> backend
    - binario: frames JPEG de la cámara de la Pi
    - JSON {"tipo": "hola", ...}            identificación al conectar
    - JSON {"tipo": "sensor", "dato": "TCA"} toque en el peluche (Arduino/ESP32)
    - JSON {"tipo": "bateria", "pct": 85, "voltaje": 4.08}

  backend -> Pi
    - JSON {"tipo": "escena", "escena": ..., "texto": ..., "imagen": ..., "audio": {...},
            "luces": ..., "peluche": ...}   (ver `mostrar`)
    - JSON {"tipo": "camara", "activa": bool, "fps": int}
    - JSON {"tipo": "peluche", "codigo": "CC"}

También reparte eventos a las tablets que monitorean la sesión (`/ws/monitor`).
"""
import asyncio
import time
from typing import Any, Dict, Optional, Set, Tuple

import cv2
import numpy as np
from fastapi import WebSocket

from core.config import settings


class PiHub:
    def __init__(self) -> None:
        self._ws: Optional[WebSocket] = None
        self._send_lock = asyncio.Lock()
        self.info: Dict[str, Any] = {}
        self.conectado_desde: Optional[float] = None
        self.bateria: Dict[str, Any] = {}

        # Último frame recibido (JPEG crudo; se decodifica bajo demanda)
        self._jpeg: Optional[bytes] = None
        self._jpeg_ts: float = 0.0
        self._frame_seq: int = 0
        self._decoded_seq: int = -1
        self._decoded: Optional[np.ndarray] = None
        self.fps_reales: float = 0.0

        # Escena actual mostrada en la Pi (para reenviarla si la Pi se reconecta)
        self.ultima_escena: Optional[Dict[str, Any]] = None
        self._camara_cmd: Dict[str, Any] = {"tipo": "camara", "activa": False, "fps": settings.pi_camera_fps}

        # Tablets monitoreando + cola de toques del peluche
        self._monitores: Set[WebSocket] = set()
        self.sensores: "asyncio.Queue[str]" = asyncio.Queue(maxsize=32)

    # ------------------------------------------------------------------
    # Conexión de la Pi
    # ------------------------------------------------------------------
    @property
    def conectado(self) -> bool:
        return self._ws is not None

    async def registrar(self, ws: WebSocket, info: Dict[str, Any]) -> None:
        anterior = self._ws
        self._ws = ws
        self.info = info
        self.conectado_desde = time.time()
        if anterior is not None and anterior is not ws:
            try:
                await anterior.close(code=4000)
            except Exception:
                pass
        print(f"[PiHub] Raspberry Pi conectada: {info}")
        # Restaurar estado tras una reconexión
        await self._enviar(self._camara_cmd)
        if self.ultima_escena:
            await self._enviar(self.ultima_escena)
        await self.difundir({"evento": "pi_conectada", "info": info})

    async def desregistrar(self, ws: WebSocket) -> None:
        if self._ws is ws:
            self._ws = None
            self.conectado_desde = None
            self._jpeg = None
            print("[PiHub] Raspberry Pi desconectada.")
            await self.difundir({"evento": "pi_desconectada"})

    def recibir_frame(self, jpeg: bytes) -> None:
        ahora = time.time()
        if self._jpeg_ts:
            dt = max(ahora - self._jpeg_ts, 1e-3)
            self.fps_reales = 1.0 / dt if self.fps_reales == 0 else 0.9 * self.fps_reales + 0.1 / dt
        self._jpeg = jpeg
        self._jpeg_ts = ahora
        self._frame_seq += 1

    async def recibir_json(self, msg: Dict[str, Any]) -> None:
        tipo = msg.get("tipo")
        if tipo == "sensor":
            dato = str(msg.get("dato", "")).strip()
            if dato:
                if self.sensores.full():
                    self.sensores.get_nowait()
                self.sensores.put_nowait(dato)
                await self.difundir({"evento": "sensor_peluche", "dato": dato})
        elif tipo == "bateria":
            self.bateria = {k: msg.get(k) for k in ("pct", "voltaje", "disponible")}
            await self.difundir({"evento": "bateria_pi", **self.bateria})

    async def _enviar(self, payload: Dict[str, Any]) -> bool:
        ws = self._ws
        if ws is None:
            return False
        try:
            async with self._send_lock:
                await ws.send_json(payload)
            return True
        except Exception as exc:
            print(f"[PiHub] Error enviando a la Pi: {exc}")
            return False

    # ------------------------------------------------------------------
    # API de alto nivel usada por el motor de sesión
    # ------------------------------------------------------------------
    async def mostrar(
        self,
        escena: str,
        texto: str = "",
        *,
        imagen: Optional[str] = None,
        decir: Optional[str] = None,
        sonido: Optional[str] = None,
        luces: Optional[str] = None,
        peluche: Optional[str] = None,
        **extra: Any,
    ) -> bool:
        """
        Ordena a la Pi mostrar una escena (pantalla HDMI), reproducir audio y
        enviar el patrón de luces / comando del peluche por serial, todo en un mensaje.
        - imagen : ruta relativa servida en /media (ej. "pictogramas/leon.png")
        - sonido : ruta relativa servida en /media (ej. "sonidos/exito.ogg")
        - decir  : texto que la Pi pronuncia con voz sintetizada (espeak-ng)
        - luces  : patrón semántico para el ESP32 (instruccion, exito, fallo, espera, fin, apagar)
        - peluche: código heredado del Arduino (CC, NA, MD4, CA3, ...)
        """
        payload: Dict[str, Any] = {"tipo": "escena", "escena": escena, "texto": texto, **extra}
        if imagen:
            payload["imagen"] = imagen
        audio = {k: v for k, v in (("archivo", sonido), ("decir", decir)) if v}
        if audio:
            payload["audio"] = audio
        if luces:
            payload["luces"] = luces
        if peluche:
            payload["peluche"] = peluche
        # Para reconexiones solo se repite lo visual (sin volver a sonar ni encender luces)
        self.ultima_escena = {k: v for k, v in payload.items() if k not in ("audio", "peluche")}
        return await self._enviar(payload)

    async def camara(self, activa: bool, fps: Optional[int] = None) -> bool:
        self._camara_cmd = {"tipo": "camara", "activa": bool(activa), "fps": int(fps or settings.pi_camera_fps)}
        return await self._enviar(self._camara_cmd)

    async def peluche(self, codigo: str) -> bool:
        return await self._enviar({"tipo": "peluche", "codigo": codigo})

    def vaciar_sensores(self) -> None:
        while not self.sensores.empty():
            self.sensores.get_nowait()

    # ------------------------------------------------------------------
    # Interfaz compatible con CameraManager (fuente de video)
    # ------------------------------------------------------------------
    def conectar_cliente(self) -> "PiHub":
        return self

    def desconectar_cliente(self) -> None:
        return None

    def read(self) -> Tuple[bool, Optional[np.ndarray]]:
        """Devuelve el último frame de la Pi si es reciente (no bloquea)."""
        ok, frame, _ = self.read_con_seq()
        return ok, frame

    def read_con_seq(self) -> Tuple[bool, Optional[np.ndarray], int]:
        if self._jpeg is None or time.time() - self._jpeg_ts > settings.pi_frame_max_age:
            return False, None, self._frame_seq
        if self._decoded_seq != self._frame_seq:
            arr = np.frombuffer(self._jpeg, dtype=np.uint8)
            self._decoded = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            self._decoded_seq = self._frame_seq
        if self._decoded is None:
            return False, None, self._frame_seq
        return True, self._decoded.copy(), self._frame_seq

    def ultimo_jpeg(self) -> Optional[bytes]:
        if self._jpeg is None or time.time() - self._jpeg_ts > settings.pi_frame_max_age:
            return None
        return self._jpeg

    # ------------------------------------------------------------------
    # Monitores (tablet del profesor)
    # ------------------------------------------------------------------
    def agregar_monitor(self, ws: WebSocket) -> None:
        self._monitores.add(ws)

    def quitar_monitor(self, ws: WebSocket) -> None:
        self._monitores.discard(ws)

    async def difundir(self, evento: Dict[str, Any]) -> None:
        for ws in list(self._monitores):
            try:
                await ws.send_json(evento)
            except Exception:
                self._monitores.discard(ws)

    def estado(self) -> Dict[str, Any]:
        return {
            "conectada": self.conectado,
            "info": self.info,
            "conectada_hace_seg": round(time.time() - self.conectado_desde, 1) if self.conectado_desde else None,
            "camara_fps": round(self.fps_reales, 1) if self.ultimo_jpeg() else 0.0,
            "bateria": self.bateria,
            "escena_actual": (self.ultima_escena or {}).get("escena"),
            "monitores": len(self._monitores),
        }


pi_hub = PiHub()
