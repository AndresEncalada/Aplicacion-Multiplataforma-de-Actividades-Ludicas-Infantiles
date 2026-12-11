"""
Caché local de recursos (pictogramas, sonidos) que el backend sirve en /media.
La primera vez se descargan; después funcionan aunque la red esté lenta.
"""
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

_RUTA_VALIDA = re.compile(r"^[A-Za-z0-9_\-]+(/[A-Za-z0-9_\-]+)*\.(png|jpg|jpeg|ogg|wav)$")


class Recursos:
    def __init__(self, url_media: str, cache_dir: Path):
        self.url_media = url_media
        self.dir = cache_dir / "media"
        self.dir.mkdir(parents=True, exist_ok=True)

    def asegurar(self, ruta: Optional[str]) -> Optional[Path]:
        """Devuelve la ruta local del recurso, descargándolo si hace falta (bloqueante)."""
        if not ruta or not _RUTA_VALIDA.match(ruta):
            return None
        destino = self.dir / ruta
        if destino.exists():
            return destino
        destino.parent.mkdir(parents=True, exist_ok=True)
        url = self.url_media + urllib.parse.quote(ruta)
        temporal = destino.with_suffix(destino.suffix + ".part")
        try:
            with urllib.request.urlopen(url, timeout=5) as resp, open(temporal, "wb") as f:
                f.write(resp.read())
            temporal.replace(destino)
            return destino
        except Exception as exc:
            print(f"[Recursos] No se pudo descargar {url}: {exc}")
            temporal.unlink(missing_ok=True)
            return None
