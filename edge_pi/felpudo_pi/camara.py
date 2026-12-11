"""
Captura de la cámara USB de la Pi en un hilo propio.

Optimización clave para la Pi 3B+: si la cámara entrega MJPG, se pide a OpenCV el
buffer JPEG crudo (CAP_PROP_CONVERT_RGB=0) y se reenvía al backend SIN decodificar ni
recomprimir. Solo se decodifica a media resolución cuando la pantalla muestra el "espejo".
"""
import sys
import threading
import time
from typing import Optional, Tuple

import cv2
import numpy as np


class Camara:
    def __init__(self, fuente, ancho: int, alto: int, fps: int, jpeg_calidad: int = 70):
        self.fuente = fuente
        self.ancho, self.alto, self.fps = ancho, alto, fps
        self.jpeg_calidad = jpeg_calidad
        self._lock = threading.Lock()
        self._jpeg: Optional[bytes] = None
        self._seq = 0
        self._hilo: Optional[threading.Thread] = None
        self._activa = False
        self.modo_crudo = False
        self.error: Optional[str] = None

    @property
    def activa(self) -> bool:
        return self._activa

    def activar(self, activa: bool) -> None:
        if activa and not self._activa:
            self._activa = True
            self._hilo = threading.Thread(target=self._bucle, name="camara", daemon=True)
            self._hilo.start()
        elif not activa and self._activa:
            self._activa = False
            if self._hilo:
                self._hilo.join(timeout=2.0)
            self._hilo = None
            with self._lock:
                self._jpeg = None

    def _abrir(self) -> Optional[cv2.VideoCapture]:
        cap = cv2.VideoCapture(self.fuente, cv2.CAP_V4L2) if sys.platform.startswith("linux") else None
        if cap is None or not cap.isOpened():
            cap = cv2.VideoCapture(self.fuente)
        if not cap.isOpened():
            return None
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.ancho)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.alto)
        cap.set(cv2.CAP_PROP_FPS, self.fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        # Intentar modo crudo (JPEG directo de la cámara)
        self.modo_crudo = bool(cap.set(cv2.CAP_PROP_CONVERT_RGB, 0))
        return cap

    def _a_jpeg(self, frame: np.ndarray) -> Optional[bytes]:
        if frame.ndim == 1 or (frame.ndim == 2 and frame.shape[0] == 1):
            datos = frame.reshape(-1).tobytes()
            if datos[:2] == b"\xff\xd8":
                return datos
            return None
        if frame.ndim == 3:
            ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_calidad])
            return buf.tobytes() if ok else None
        return None

    def _bucle(self) -> None:
        while self._activa:
            cap = self._abrir()
            if cap is None:
                self.error = f"No se pudo abrir la cámara {self.fuente}"
                print(f"[Cámara] {self.error}. Reintentando...")
                time.sleep(2.0)
                continue
            self.error = None
            print(f"[Cámara] Activa ({'JPEG crudo' if self.modo_crudo else 'recompresión'}).")
            fallos = 0
            while self._activa:
                ok, frame = cap.read()
                if not ok or frame is None:
                    fallos += 1
                    if fallos > 30:
                        self.error = "La cámara dejó de enviar imágenes"
                        break
                    time.sleep(0.02)
                    continue
                fallos = 0
                jpeg = self._a_jpeg(frame)
                if jpeg is None and self.modo_crudo:
                    # El driver no entregó JPEG crudo: volver a modo normal
                    cap.set(cv2.CAP_PROP_CONVERT_RGB, 1)
                    self.modo_crudo = False
                    continue
                if jpeg:
                    with self._lock:
                        self._jpeg = jpeg
                        self._seq += 1
            cap.release()
        print("[Cámara] Detenida.")

    def ultimo_jpeg(self) -> Tuple[int, Optional[bytes]]:
        with self._lock:
            return self._seq, self._jpeg

    def frame_espejo(self) -> Optional[np.ndarray]:
        """Frame RGB a media resolución y volteado (como un espejo) para la pantalla."""
        _, jpeg = self.ultimo_jpeg()
        if not jpeg:
            return None
        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_REDUCED_COLOR_2)
        if img is None:
            return None
        return cv2.cvtColor(cv2.flip(img, 1), cv2.COLOR_BGR2RGB)
