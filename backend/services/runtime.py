"""
Contenedor del ciclo de vida (runtime) de modelos IA y cámara.
Evita variables globales dispersas en main.py.
"""
from typing import Optional

from llama_cpp import Llama
from pywhispercpp.model import Model as WhisperModel

from actividad_cuerpo.actividades import ActivityManager
from actividad_cuerpo.detector import PoseDetector
from actividad_cuerpo.game_manager import GameManager
from actividad_cuerpo.procesamiento import ImageProcessor
from actividad_pictogramas.recognizer import PictogramRecognizer
from camera_manager import CameraManager
from core.config import settings
from integracion.arduino_client import arduino_client


class AppRuntime:
    def __init__(self):
        self.cam_manager = CameraManager()
        self.running: bool = False
        self.detector: Optional[PoseDetector] = None
        self.activity_manager: Optional[ActivityManager] = None
        self.image_processor: Optional[ImageProcessor] = None
        self.game_manager: Optional[GameManager] = None
        self.pictogram_recognizer: Optional[PictogramRecognizer] = None
        self.whisper_model: Optional[WhisperModel] = None
        self.llm_model: Optional[Llama] = None

    def inicializar(self) -> None:
        settings.validar_seguridad()
        print("Iniciando servidor...")

        self.detector = PoseDetector(model_path="modelos_pose/yolo26n-pose.pt", conf_threshold=0.5)
        self.activity_manager = ActivityManager()
        self.image_processor = ImageProcessor()
        self.game_manager = GameManager()
        self.pictogram_recognizer = PictogramRecognizer()

        try:
            self.whisper_model = WhisperModel(
                "modelos_whisper/ggml-small.bin",
                n_threads=4,
                language="es",
                print_progress=False,
            )
            print("Whisper.cpp cargado correctamente.")
        except Exception as e:
            print(f"Error cargando Whisper: {e}")
            self.whisper_model = None

        try:
            self.llm_model = Llama(
                model_path="modelos_llm/qwen2.5-1.5b-instruct-q4_k_m.gguf",
                n_ctx=512,
                n_threads=4,
                verbose=False,
            )
            print("LLM cargado en CPU.")
        except Exception as e:
            print(f"Error cargando LLM: {e}")
            self.llm_model = None

        self.running = True

    def apagar(self) -> None:
        self.running = False
        self.cam_manager.liberar_todo()
        arduino_client.cerrar()


runtime = AppRuntime()
