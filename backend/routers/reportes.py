"""Rutas de estadísticas de evolución y reportes HTML/PDF con protección anti-IDOR y enlaces efímeros."""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse

from core.config import settings
from core.security import (
    crear_token_reporte,
    decodificar_jwt_token,
    obtener_profesor_actual,
    verificar_propiedad_alumno,
    verificar_token_reporte,
)
from integracion.django_client import gestor_datos
from integracion.reportes import calcular_estadisticas_alumno, generar_reporte_html_alumno

router = APIRouter(tags=["reportes"])


@router.get("/api/estadisticas/alumno/{nn_id}")
async def api_estadisticas_alumno(
    nn_id: int,
    profesor_actual: Dict[str, Any] = Depends(obtener_profesor_actual),
):
    """Obtiene el historial completo de intentos, aciertos, fallos y mejora de un alumno propio."""
    alumno = gestor_datos.obtener_alumno(nn_id)
    if not alumno:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")

    verificar_propiedad_alumno(alumno, profesor_actual)

    stats = calcular_estadisticas_alumno(nn_id)
    if not stats:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")
    return stats


@router.post("/api/reportes/alumno/{nn_id}/enlace")
async def api_generar_enlace_reporte(
    nn_id: int,
    sesion_id: Optional[int] = None,
    profesor_actual: Dict[str, Any] = Depends(obtener_profesor_actual),
):
    """
    Emite un enlace temporal firmado (60s) para abrir el reporte HTML/PDF en navegador
    sin exponer el token JWT principal de la sesión del profesor.
    """
    alumno = gestor_datos.obtener_alumno(nn_id)
    if not alumno:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")

    verificar_propiedad_alumno(alumno, profesor_actual)

    token_efimero = crear_token_reporte(nn_id=nn_id, profesor_id=int(profesor_actual["profesor_id"]))
    query = f"?rt={token_efimero}"
    if sesion_id is not None:
        query += f"&sesion_id={sesion_id}"

    return {
        "url_relativa": f"/api/reportes/alumno/{nn_id}/html{query}",
        "expira_en_segundos": settings.report_token_exp_seconds,
    }


@router.get("/api/reportes/alumno/{nn_id}/html", response_class=HTMLResponse)
async def api_reporte_alumno_html(
    nn_id: int,
    request: Request,
    sesion_id: Optional[int] = None,
    rt: Optional[str] = None,
):
    """
    Devuelve el reporte oficial individual en HTML listo para imprimir/PDF.
    Acepta token efímero `?rt=<token_60s>` o cabecera `Authorization: Bearer <jwt>`.
    """
    alumno = gestor_datos.obtener_alumno(nn_id)
    if not alumno:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")

    auth_header = request.headers.get("authorization", "")
    if rt:
        verificar_token_reporte(rt, nn_id)
    elif auth_header.lower().startswith("bearer "):
        prof = decodificar_jwt_token(auth_header[7:].strip())
        verificar_propiedad_alumno(alumno, prof)
    elif settings.env == "prod":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Se requiere enlace temporal válido o autenticación Bearer para ver el reporte.",
        )

    html_content = generar_reporte_html_alumno(nn_id=nn_id, sesion_id=sesion_id)
    if not html_content:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado.")
    return HTMLResponse(content=html_content, status_code=200)
