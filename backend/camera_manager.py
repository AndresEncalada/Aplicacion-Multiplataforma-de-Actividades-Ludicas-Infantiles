"""
Gestor de cámara thread-safe configurable por entorno (.env).
Optimizado para cámaras USB con soporte MJPG (ej. HD USB Camera 640x480 @ 30fps)
y rutas persistentes en Linux (/dev/video2 o /dev/v4l/by-id/...).
"""
import sys
import threading
import time
from typing import Any, Dict, Optional, Tuple, Union

import cv2

from core.config import settings


class CameraManager:
    def __init__(
        self,
        source: Optional[Union[int, str]] = None,
        fourcc: Optional[str] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        fps: Optional[int] = None,
        warmup_frames: Optional[int] = None,
    ):
        self.source: Union[int, str] = (
            settings.camera_source_parsed if source is None else source
        )
        self.fourcc: str = (fourcc or settings.camera_fourcc).upper()
        self.width: int = settings.camera_width if width is None else width
        self.height: int = settings.camera_height if height is None else height
        self.fps: int = settings.camera_fps if fps is None else fps
        self.warmup_frames: int = (
            settings.camera_warmup_frames if warmup_frames is None else warmup_frames
        )

        self.camera: Optional[cv2.VideoCapture] = None
        self.clientes_conectados: int = 0
        self._latest_frame = None
        self._frame_lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self._capture_thread: Optional[threading.Thread] = None
        self._capturing: bool = False

        self.ultimo_error: Optional[str] = None
        self.fps_reales: float = 0.0
        self.resolucion_actual: Tuple[int, int] = (0, 0)

    def _abrir_dispositivo(self) -> cv2.VideoCapture:
        """Abre la cámara usando V4L2 en Linux (evita fallos de backend) con respaldo estándar."""
        if sys.platform.startswith("linux"):
            cap = cv2.VideoCapture(self.source, cv2.CAP_V4L2)
            if cap.isOpened():
                return cap
            cap.release()
        return cv2.VideoCapture(self.source)

    def _configurar_captura(self, cap: cv2.VideoCapture) -> None:
        if len(self.fourcc) == 4:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*self.fourcc))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        cap.set(cv2.CAP_PROP_FPS, self.fps)

    def conectar_cliente(self) -> "CameraManager":
        with self._lifecycle_lock:
            self.clientes_conectados += 1
            if self.camera is None or not self.camera.isOpened():
                print(
                    f"[Cámara] Abriendo fuente={self.source} "
                    f"({self.fourcc} {self.width}x{self.height}@{self.fps}fps)..."
                )
                cap = self._abrir_dispositivo()
                if not cap.isOpened():
                    cap.release()
                    self.camera = None
                    self.ultimo_error = (
                        f"No se pudo abrir la cámara ({self.source}). "
                        "Verifique la conexión USB o el valor de FELPUDO_CAMERA_SOURCE."
                    )
                    print(f"[Cámara] ERROR: {self.ultimo_error}")
                    return self

                self._configurar_captura(cap)

                # Descartar frames iniciales de calentamiento del sensor
                for _ in range(max(0, self.warmup_frames)):
                    cap.read()

                real_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                real_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                self.resolucion_actual = (real_w, real_h)
                self.camera = cap
                self.ultimo_error = None
                self._capturing = True
                self._latest_frame = None
                self._capture_thread = threading.Thread(
                    target=self._capture_loop, daemon=True, name="cam-capture"
                )
                self._capture_thread.start()
                print(f"[Cámara] Activa en {real_w}x{real_h} ({self.fourcc}).")
        return self

    def _capture_loop(self) -> None:
        """Hilo dedicado: lee frames continuamente sin bloquear el event loop."""
        ultimo_ts = time.perf_counter()
        fallos_consecutivos = 0
        while self._capturing and self.camera is not None and self.camera.isOpened():
            ret, frame = self.camera.read()
            if ret and frame is not None:
                fallos_consecutivos = 0
                ahora = time.perf_counter()
                dt = max(ahora - ultimo_ts, 1e-4)
                ultimo_ts = ahora
                fps_inst = 1.0 / dt
                self.fps_reales = (
                    fps_inst if self.fps_reales == 0.0 else (0.85 * self.fps_reales + 0.15 * fps_inst)
                )
                with self._frame_lock:
                    self._latest_frame = frame
            else:
                fallos_consecutivos += 1
                if fallos_consecutivos >= 30:
                    self.ultimo_error = "La cámara dejó de enviar frames (posible desconexión USB)."
                    time.sleep(0.05)
                else:
                    time.sleep(0.01)

    def read(self):
        """Retorna el frame más reciente (no bloquea)."""
        with self._frame_lock:
            if self._latest_frame is None:
                return False, None
            return True, self._latest_frame.copy()

    def _detener_y_liberar_sin_lock(self) -> None:
        self._capturing = False
        if self._capture_thread and self._capture_thread.is_alive():
            self._capture_thread.join(timeout=1.0)
        self._capture_thread = None
        if self.camera is not None and self.camera.isOpened():
            self.camera.release()
        self.camera = None
        with self._frame_lock:
            self._latest_frame = None
        self.fps_reales = 0.0

    def desconectar_cliente(self) -> None:
        with self._lifecycle_lock:
            self.clientes_conectados -= 1
            if self.clientes_conectados <= 0:
                self.clientes_conectados = 0
                self._detener_y_liberar_sin_lock()
                print("[Cámara] Liberada.")

    def liberar_todo(self) -> None:
        with self._lifecycle_lock:
            self.clientes_conectados = 0
            self._detener_y_liberar_sin_lock()

    def estado(self) -> Dict[str, Any]:
        abierta = self.camera is not None and self.camera.isOpened()
        return {
            "fuente": self.source,
            "fourcc": self.fourcc,
            "resolucion_configurada": f"{self.width}x{self.height}",
            "resolucion_actual": f"{self.resolucion_actual[0]}x{self.resolucion_actual[1]}" if abierta else None,
            "fps_objetivo": self.fps,
            "fps_reales": round(self.fps_reales, 1) if abierta else 0.0,
            "activa": abierta,
            "clientes_conectados": self.clientes_conectados,
            "error": self.ultimo_error,
        }
