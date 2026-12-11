"""
Audio de la Pi: efectos (ogg/wav descargados del backend) y voz sintetizada offline
con espeak-ng. La voz se guarda en caché (WAV) para que las frases repetidas sean instantáneas.
Una orden nueva interrumpe lo que esté sonando (la pantalla siempre manda).
"""
import hashlib
import queue
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Optional

import pygame


class Audio:
    def __init__(self, cfg, cache_dir: Path):
        self.cfg = cfg
        self.dir_voz = cache_dir / "voz"
        self.dir_voz.mkdir(parents=True, exist_ok=True)
        self.espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        self.disponible = False
        self._cola: "queue.Queue[tuple]" = queue.Queue()
        self._generacion = 0
        self._lock = threading.Lock()

    def iniciar(self) -> None:
        try:
            pygame.mixer.pre_init(frequency=22050, size=-16, channels=2, buffer=1024)
            pygame.mixer.init()
            pygame.mixer.set_num_channels(4)
            self.disponible = True
        except pygame.error as exc:
            print(f"[Audio] Sin salida de audio: {exc}")
        if not self.espeak:
            print("[Audio] espeak-ng no está instalado: no habrá voz (sudo apt install espeak-ng).")
        threading.Thread(target=self._bucle, name="audio", daemon=True).start()

    def reproducir(self, archivo: Optional[Path], decir: Optional[str]) -> None:
        with self._lock:
            self._generacion += 1
            gen = self._generacion
        self._cola.put((gen, archivo, decir))

    def _vigente(self, gen: int) -> bool:
        with self._lock:
            return gen == self._generacion

    def _wav_voz(self, texto: str) -> Optional[Path]:
        if not self.espeak:
            return None
        clave = f"{self.cfg.voz}|{self.cfg.voz_velocidad}|{self.cfg.voz_tono}|{texto}"
        ruta = self.dir_voz / (hashlib.sha1(clave.encode()).hexdigest()[:16] + ".wav")
        if not ruta.exists():
            try:
                subprocess.run(
                    [self.espeak, "-v", self.cfg.voz, "-s", str(self.cfg.voz_velocidad),
                     "-p", str(self.cfg.voz_tono), "-w", str(ruta), texto],
                    check=True, timeout=10, capture_output=True,
                )
            except Exception as exc:
                print(f"[Audio] Error generando voz: {exc}")
                return None
        return ruta

    def _bucle(self) -> None:
        while True:
            gen, archivo, decir = self._cola.get()
            if not self.disponible or not self._vigente(gen):
                continue
            voz = self._wav_voz(decir) if decir else None
            if not self._vigente(gen):
                continue
            try:
                pygame.mixer.stop()
                canal = pygame.mixer.Channel(0)
                sonidos = [pygame.mixer.Sound(str(p)) for p in (archivo, voz) if p and Path(p).exists()]
                if sonidos:
                    canal.play(sonidos[0])
                    if len(sonidos) > 1:
                        canal.queue(sonidos[1])  # la voz suena justo después del efecto
            except pygame.error as exc:
                print(f"[Audio] Error reproduciendo: {exc}")
