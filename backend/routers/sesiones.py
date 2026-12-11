"""Rutas de gestión de sesiones pedagógicas y control de cámara/juego."""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core.security import obtener_profesor_actual, verificar_propiedad_alumno
from integracion.django_client import gestor_datos
from integracion.reportes import calcular_estadisticas_alumno, calcular_estadisticas_sesion
from services.motor_sesion import ACTIVIDADES_DISPONIBLES, motor_sesion
from services.runtime import runtime

router = APIRouter(tags=["sesiones"])


class IniciarSesionRequest(BaseModel):
    nn_id: int
    categoria_id: int = 1
    # Si se indica ("cuerpo" | "pictogramas"), la actividad arranca de inmediato en la pantalla de la Pi
    actividad: Optional[str] = None


class ActividadRequest(BaseModel):
    actividad: str


class FinalizarSesionRequest(BaseModel):
    sesion_id: Optional[int] = None


@router.post("/reiniciar")
async def reiniciar_juego():
    if runtime.game_manager:
        runtime.game_manager.reiniciar()
    return {"mensaje": "ok"}


@router.post("/liberar_camara")
async def liberar_camara():
    runtime.cam_manager.liberar_todo()
    if runtime.game_manager:
        runtime.game_manager.reiniciar()
    return {"mensaje": "ok"}


@router.post("/api/sesion/iniciar")
async def api_iniciar_sesion(
    req: IniciarSesionRequest,
    profesor_actual: Dict[str, Any] = Depends(obtener_profesor_actual),
):
    """Inicia una sesión pedagógica validando que el alumno pertenezca al profesor (anti-IDOR)."""
    alumno = gestor_datos.obtener_alumno(req.nn_id)
    if not alumno:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")

    verificar_propiedad_alumno(alumno, profesor_actual)

    prof_id = int(profesor_actual["profesor_id"])
    sesion = gestor_datos.iniciar_sesion(
        nn_id=req.nn_id, profesor_id=prof_id, categoria_id=req.categoria_id
    )
    if runtime.game_manager:
        runtime.game_manager.reiniciar()

    await gestor_datos.sincronizar_django_async(
        "/servicios/addSesion/",
        {"nn": req.nn_id, "categoria": req.categoria_id},
    )

    if req.actividad:
        await _arrancar_actividad(req.actividad, alumno)
    else:
        await motor_sesion.detener(mostrar_espera=True)

    return {
        "mensaje": "Sesión iniciada correctamente",
        "sesion": sesion,
        "alumno": alumno,
        "motor": motor_sesion.estado(),
    }


async def _arrancar_actividad(actividad: str, alumno: Optional[Dict[str, Any]]) -> None:
    if actividad not in ACTIVIDADES_DISPONIBLES:
        raise HTTPException(
            status_code=400,
            detail=f"Actividad inválida. Opciones: {', '.join(ACTIVIDADES_DISPONIBLES)}",
        )
    nombre = str((alumno or {}).get("nombre", "")).split(" ")[0]
    await motor_sesion.iniciar(actividad, alumno_nombre=nombre)


@router.post("/api/sesion/actividad")
async def api_iniciar_actividad(
    req: ActividadRequest,
    profesor_actual: Dict[str, Any] = Depends(obtener_profesor_actual),
):
    """Inicia (o cambia) la actividad de la sesión activa; la Pi muestra la primera instrucción."""
    sid = gestor_datos.sesion_activa_id
    if not sid:
        raise HTTPException(status_code=409, detail="No hay una sesión activa. Inicie la sesión primero.")
    sesion = gestor_datos.obtener_sesion(int(sid))
    alumno = gestor_datos.obtener_alumno(int(sesion["nn"])) if sesion else None
    if alumno:
        verificar_propiedad_alumno(alumno, profesor_actual)
    await _arrancar_actividad(req.actividad, alumno)
    return {"mensaje": "Actividad iniciada", "motor": motor_sesion.estado()}


@router.post("/api/sesion/actividad/detener")
async def api_detener_actividad(
    _profesor_actual: Dict[str, Any] = Depends(obtener_profesor_actual),
):
    """Detiene la actividad en curso sin cerrar la sesión; la Pi vuelve a la pantalla de espera."""
    await motor_sesion.detener(mostrar_espera=True)
    return {"mensaje": "Actividad detenida", "motor": motor_sesion.estado()}


@router.get("/api/sesion/actividad/estado")
async def api_estado_actividad(
    _profesor_actual: Dict[str, Any] = Depends(obtener_profesor_actual),
):
    return motor_sesion.estado()


@router.post("/api/sesion/finalizar")
async def api_finalizar_sesion(
    req: FinalizarSesionRequest,
    profesor_actual: Dict[str, Any] = Depends(obtener_profesor_actual),
):
    """Finaliza la sesión activa y devuelve estadísticas de la sesión y evolución del alumno."""
    if req.sesion_id:
        sesion_prev = gestor_datos.obtener_sesion(req.sesion_id)
        if sesion_prev:
            alumno = gestor_datos.obtener_alumno(int(sesion_prev["nn"]))
            if alumno:
                verificar_propiedad_alumno(alumno, profesor_actual)

    await motor_sesion.detener(mostrar_espera=True)
    sesion_cerrada = gestor_datos.finalizar_sesion(req.sesion_id)
    if not sesion_cerrada:
        return {"mensaje": "No había sesión activa para cerrar", "sesion": None}

    await gestor_datos.sincronizar_django_async(
        f"/servicios/updateSesion/{sesion_cerrada['id']}/",
        {"area_visitada": sesion_cerrada.get("area_visitada", "General")},
    )

    stats_sesion = calcular_estadisticas_sesion(sesion_cerrada)
    stats_alumno = calcular_estadisticas_alumno(int(sesion_cerrada["nn"]))

    return {
        "mensaje": "Sesión finalizada correctamente",
        "estadisticas_sesion": stats_sesion,
        "estadisticas_alumno": stats_alumno,
    }
