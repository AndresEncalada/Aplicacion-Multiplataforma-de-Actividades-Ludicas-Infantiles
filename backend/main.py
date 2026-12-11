"""
Punto de entrada principal del servidor FastAPI de Felpudo.
La lógica se organiza en capas:
- core/      : configuración (.env) y seguridad JWT/anti-IDOR
- db/        : SQLAlchemy 2 (PostgreSQL 16 con fallback automático a SQLite WAL)
- services/  : ciclo de vida de modelos IA y procesamiento de audio no bloqueante
- routers/   : endpoints HTTP y WebSockets desacoplados (incluye /ws/pi para la Raspberry Pi)
- media/    : imágenes y sonidos que la Pi descarga para la pantalla del niño (/media)
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from core.config import BACKEND_DIR, settings
from routers import auth_router, reportes_router, sesiones_router, ws_juegos_router, ws_pi_router
from services.runtime import runtime


@asynccontextmanager
async def lifespan(_app: FastAPI):
    runtime.inicializar()
    yield
    runtime.apagar()


app = FastAPI(title="Felpudo API", version="2.0.0", lifespan=lifespan)

app.include_router(auth_router)
app.include_router(sesiones_router)
app.include_router(reportes_router)
app.include_router(ws_juegos_router)
app.include_router(ws_pi_router)

# Recursos que la Raspberry Pi descarga y guarda en caché para la pantalla HDMI del niño
app.mount("/media/pictogramas", StaticFiles(directory=BACKEND_DIR / "pictogramas_originales"), name="pictogramas")
app.mount("/media/sonidos", StaticFiles(directory=BACKEND_DIR / "media" / "sonidos"), name="sonidos")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.server_host, port=settings.server_port)
