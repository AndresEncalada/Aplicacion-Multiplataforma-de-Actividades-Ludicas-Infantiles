"""
Cliente WebSocket hacia el backend (`/ws/pi`), en un hilo con su propio event loop asyncio.

- Envía: saludo, frames JPEG de la cámara (cuando el backend lo pide), toques del peluche, batería.
- Recibe: escenas (pantalla + audio + luces + peluche), activar/desactivar cámara, comandos del peluche.
Se reconecta solo si se cae el WiFi o se reinicia el backend.
"""
import asyncio
import json
import platform
import queue
import threading
import time
from typing import Any, Dict, Optional

import websockets

VERSION = "1.0.0"


class ClienteBackend:
    def __init__(self, cfg, camara, perifericos, audio, recursos, cola_ui: "queue.Queue[Dict[str, Any]]"):
        self.cfg = cfg
        self.camara = camara
        self.perifericos = perifericos
        self.audio = audio
        self.recursos = recursos
        self.cola_ui = cola_ui
        self.fps_envio = cfg.camara_fps
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._salida: Optional[asyncio.Queue] = None
        self._activo = True
        self.resolucion_pantalla = ""

    # ---------------- API thread-safe para otros hilos ----------------
    def iniciar(self) -> None:
        threading.Thread(target=self._hilo, name="red", daemon=True).start()

    def detener(self) -> None:
        self._activo = False
        if self._loop:
            self._loop.call_soon_threadsafe(self._loop.stop)

    def enviar_evento(self, evento: Dict[str, Any]) -> None:
        if self._loop and self._salida is not None:
            self._loop.call_soon_threadsafe(self._encolar, evento)

    def _encolar(self, evento: Dict[str, Any]) -> None:
        if self._salida.full():
            self._salida.get_nowait()
        self._salida.put_nowait(evento)

    # ------------------------------------------------------------------
    def _hilo(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._salida = asyncio.Queue(maxsize=64)
        try:
            self._loop.run_until_complete(self._ejecutar())
        except RuntimeError:
            pass  # loop detenido al apagar

    async def _ejecutar(self) -> None:
        espera = 1.0
        while self._activo:
            self.cola_ui.put({"tipo": "_conexion", "conectado": False})
            try:
                async with websockets.connect(
                    self.cfg.url_ws, max_size=2 ** 22, ping_interval=10, ping_timeout=10, open_timeout=5
                ) as ws:
                    print(f"[Red] Conectado al backend {self.cfg.backend}.")
                    espera = 1.0
                    await ws.send(json.dumps({
                        "tipo": "hola",
                        "version": VERSION,
                        "equipo": platform.node(),
                        "pantalla": self.resolucion_pantalla,
                        "perifericos": self.perifericos.estado(),
                    }))
                    self.cola_ui.put({"tipo": "_conexion", "conectado": True})
                    tareas = [
                        asyncio.create_task(self._recibir(ws)),
                        asyncio.create_task(self._enviar_video(ws)),
                        asyncio.create_task(self._enviar_eventos(ws)),
                    ]
                    _, pendientes = await asyncio.wait(tareas, return_when=asyncio.FIRST_COMPLETED)
                    for t in pendientes:
                        t.cancel()
            except Exception as exc:
                print(f"[Red] Sin conexión con {self.cfg.backend}: {exc}. Reintento en {espera:.0f}s")
            self.camara.activar(False)
            await asyncio.sleep(espera)
            espera = min(espera * 2, 10.0)

    async def _recibir(self, ws) -> None:
        async for mensaje in ws:
            if isinstance(mensaje, bytes):
                continue
            try:
                data = json.loads(mensaje)
            except json.JSONDecodeError:
                continue
            tipo = data.get("tipo")
            if tipo == "escena":
                await self._aplicar_escena(data)
            elif tipo == "camara":
                self.fps_envio = max(1, min(30, int(data.get("fps", self.fps_envio))))
                await asyncio.to_thread(self.camara.activar, bool(data.get("activa")))
                self.cola_ui.put({"tipo": "_camara", "activa": bool(data.get("activa"))})
            elif tipo == "peluche":
                await asyncio.to_thread(self.perifericos.enviar_peluche, str(data.get("codigo", "")))

    async def _aplicar_escena(self, data: Dict[str, Any]) -> None:
        # Descargar (o tomar de caché) imagen y sonido ANTES de mostrar, para que todo salga sincronizado
        imagen_local = await asyncio.to_thread(self.recursos.asegurar, data.get("imagen"))
        audio = data.get("audio") or {}
        sonido_local = await asyncio.to_thread(self.recursos.asegurar, audio.get("archivo"))

        data["imagen_local"] = str(imagen_local) if imagen_local else None
        self.cola_ui.put(data)
        if audio:
            self.audio.reproducir(sonido_local, audio.get("decir"))
        if data.get("luces"):
            await asyncio.to_thread(self.perifericos.enviar_luces, data["luces"])
        if data.get("peluche"):
            await asyncio.to_thread(self.perifericos.enviar_peluche, data["peluche"])

    async def _enviar_video(self, ws) -> None:
        ultimo_seq = -1
        while True:
            inicio = time.monotonic()
            if self.camara.activa:
                seq, jpeg = self.camara.ultimo_jpeg()
                if jpeg and seq != ultimo_seq:
                    ultimo_seq = seq
                    await ws.send(jpeg)
            await asyncio.sleep(max(0.0, 1.0 / self.fps_envio - (time.monotonic() - inicio)))

    async def _enviar_eventos(self, ws) -> None:
        while True:
            evento = await self._salida.get()
            await ws.send(json.dumps(evento))
