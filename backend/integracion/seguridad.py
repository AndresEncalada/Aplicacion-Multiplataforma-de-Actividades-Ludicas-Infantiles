"""
Fachada de compatibilidad hacia atrás. La implementación principal vive en `core.security`.
"""
from core.security import (
    JWT_ALGORITHM,
    PBKDF2_ITERATIONS,
    crear_jwt_token,
    crear_token_reporte,
    decodificar_jwt_token,
    hashear_password,
    obtener_profesor_actual,
    validar_websocket_auth,
    verificar_password,
    verificar_propiedad_alumno,
    verificar_token_reporte,
)

__all__ = [
    "JWT_ALGORITHM",
    "PBKDF2_ITERATIONS",
    "hashear_password",
    "verificar_password",
    "crear_jwt_token",
    "decodificar_jwt_token",
    "crear_token_reporte",
    "verificar_token_reporte",
    "obtener_profesor_actual",
    "verificar_propiedad_alumno",
    "validar_websocket_auth",
]
