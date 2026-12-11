"""Routers HTTP y WebSocket del backend Felpudo."""
from routers.auth import router as auth_router
from routers.reportes import router as reportes_router
from routers.sesiones import router as sesiones_router
from routers.ws_juegos import router as ws_juegos_router
from routers.ws_pi import router as ws_pi_router

__all__ = [
    "auth_router",
    "sesiones_router",
    "reportes_router",
    "ws_juegos_router",
    "ws_pi_router",
]
