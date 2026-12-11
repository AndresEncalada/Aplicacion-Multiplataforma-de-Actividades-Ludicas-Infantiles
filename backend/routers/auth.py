"""Rutas de diagnóstico del sistema, login OAuth2/JWT y listado de alumnos del docente."""
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from core.security import crear_jwt_token, obtener_profesor_actual
from db.database import db_estado
from services.motor_sesion import motor_sesion
from services.pi_hub import pi_hub
from integracion.arduino_client import arduino_client
from integracion.django_client import gestor_datos
from integracion.reportes import calcular_estadisticas_alumno
from services.runtime import runtime

router = APIRouter(tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


def _enriquecer_alumnos_con_estadisticas(alumnos: list) -> list:
    resultado = []
    for a in alumnos:
        stats = calcular_estadisticas_alumno(int(a["id"]))
        resumen = (
            stats["resumen"]
            if stats
            else {
                "total_sesiones": 0,
                "total_intentos": 0,
                "total_aciertos": 0,
                "total_fallos": 0,
                "tasa_exito_pct": 0.0,
                "mejora_pct": 0.0,
                "estado_evolucion": "Sin sesiones",
                "detalle_evolucion": "",
            }
        )
        item = dict(a)
        item["estadisticas"] = resumen
        resultado.append(item)
    return resultado


@router.get("/api/estado")
async def estado_sistema():
    """Diagnóstico del sistema para alertas amigables en Godot."""
    return {
        "servidor": "ok",
        "camara": runtime.cam_manager.estado(),
        "base_datos": db_estado(),
        "modelos": {
            "pose_yolo": runtime.detector is not None,
            "pictogramas_onnx": runtime.pictogram_recognizer is not None,
            "whisper_voz": runtime.whisper_model is not None,
            "llm_qwen": runtime.llm_model is not None,
        },
        "arduino": arduino_client.estado(),
        "raspberry_pi": pi_hub.estado(),
        "motor_sesion": motor_sesion.estado(),
        "django_raspberry_pi": {
            "sincronizado_en_red": gestor_datos.django_online,
            "modo_respaldo_local": True,
        },
        "sesion_activa_id": gestor_datos.sesion_activa_id,
        "alumno_activo_id": gestor_datos.alumno_activo_id,
    }


@router.post("/api/auth/login")
async def login_profesor(datos: LoginRequest):
    """Autenticación exclusiva del profesor mediante PBKDF2-SHA256 y emisión de JWT HS256."""
    profesor = gestor_datos.autenticar_profesor(datos.username, datos.password)
    if not profesor:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña incorrectos. Por favor verifique sus datos o contacte al administrador.",
        )

    token = crear_jwt_token(profesor)
    es_admin = profesor.get("username") == "admin"
    alumnos = gestor_datos.listar_alumnos_por_profesor(int(profesor["id"]), es_admin=es_admin)
    alumnos_con_stats = _enriquecer_alumnos_con_estadisticas(alumnos)

    await gestor_datos.sincronizar_django_async(
        "/servicios/api-token-auth/",
        {"username": datos.username, "password": datos.password},
    )

    return {
        "access_token": token,
        "token_type": "bearer",
        "profesor": profesor,
        "alumnos": alumnos_con_stats,
    }


@router.get("/api/alumnos")
async def obtener_alumnos_profesor(
    profesor_actual: Dict[str, Any] = Depends(obtener_profesor_actual),
):
    """Devuelve únicamente los alumnos asignados al profesor autenticado (nivel único 'Inicial')."""
    prof_id = int(profesor_actual["profesor_id"])
    es_admin = profesor_actual.get("role") == "admin" or profesor_actual.get("username") == "admin"
    alumnos = gestor_datos.listar_alumnos_por_profesor(prof_id, es_admin=es_admin)
    return {
        "profesor": profesor_actual,
        "alumnos": _enriquecer_alumnos_con_estadisticas(alumnos),
    }
