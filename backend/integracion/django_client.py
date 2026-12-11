"""
Gestor de Datos Pedagógicos respaldado por SQLAlchemy 2 (PostgreSQL 16 con fallback SQLite WAL)
y sincronización opcional no bloqueante con Django legado si está en red.
"""
import asyncio
from datetime import datetime
import json
import threading
from typing import Any, Dict, List, Optional
import urllib.request

from sqlalchemy import func
from sqlalchemy.orm import selectinload

from core.config import settings
from core.security import verificar_password
from db.database import SessionLocal, init_db
from db.models import AlumnoModel, EventoActividadModel, ProfesorModel, SesionModel


def _profesor_a_dict(p: ProfesorModel) -> Dict[str, Any]:
    return {
        "id": p.id,
        "username": p.username,
        "first_name": p.first_name,
        "last_name": p.last_name,
        "name": f"{p.first_name} {p.last_name}".strip(),
        "email": p.email,
    }


def _alumno_a_dict(a: AlumnoModel) -> Dict[str, Any]:
    return {
        "id": a.id,
        "usuario": a.usuario_id,
        "nombre": a.nombre,
        "apellido": a.apellido,
        "fec_nacimiento": a.fec_nacimiento,
        "edad": a.edad,
        "nivel": a.nivel,
        "discapacidad": a.discapacidad,
    }


def _evento_a_dict(ev: EventoActividadModel) -> Dict[str, Any]:
    return {
        "tipo": ev.tipo,
        "codigo_bd": ev.codigo_bd,
        "area_ref": ev.area_ref,
        "area_nombre": ev.area_nombre,
        "actividad_nombre": ev.actividad_nombre,
        "instruccion": ev.instruccion,
        "exito": bool(ev.exito),
        "intentos": ev.intentos,
        "tiempo_seg": ev.tiempo_seg,
        "indicador": ev.indicador,
        "timestamp": ev.timestamp,
    }


def _sesion_a_dict(s: SesionModel) -> Dict[str, Any]:
    return {
        "id": s.id,
        "nn": s.nn_id,
        "profesor_id": s.profesor_id,
        "categoria": s.categoria_id,
        "fecha_ini": s.fecha_ini,
        "fecha_fin": s.fecha_fin,
        "area_visitada": s.area_visitada,
        "estado": s.estado,
        "eventos": [_evento_a_dict(ev) for ev in s.eventos],
    }


class GestorDatosPedagogicos:
    def __init__(self):
        self._lock = threading.Lock()
        self.django_online = False
        self.sesion_activa_id: Optional[int] = None
        self.alumno_activo_id: Optional[int] = None
        self.profesor_activo_id: Optional[int] = None
        init_db()

    # =================================================================
    # 1. SINCRONIZACIÓN OPCIONAL CON DJANGO LEGADO (NO BLOQUEANTE)
    # =================================================================

    def _post_django_sync(self, ruta: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        url = f"{settings.django_url.rstrip('/')}/{ruta.lstrip('/')}"
        try:
            body = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=settings.django_timeout) as resp:
                self.django_online = True
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except Exception:
            self.django_online = False
            return None

    async def sincronizar_django_async(self, ruta: str, payload: Dict[str, Any]) -> None:
        loop = asyncio.get_running_loop()
        loop.run_in_executor(None, self._post_django_sync, ruta, payload)

    # =================================================================
    # 2. AUTENTICACIÓN Y CONSULTA DE PROFESORES / ALUMNOS
    # =================================================================

    def autenticar_profesor(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        uname = (username or "").strip().lower()
        with SessionLocal() as db:
            prof = (
                db.query(ProfesorModel)
                .filter(func.lower(ProfesorModel.username) == uname)
                .first()
            )
            if prof and verificar_password(password, prof.password_hash):
                return _profesor_a_dict(prof)
        return None

    def obtener_profesor_por_id(self, profesor_id: int) -> Optional[Dict[str, Any]]:
        with SessionLocal() as db:
            prof = db.get(ProfesorModel, int(profesor_id))
            return _profesor_a_dict(prof) if prof else None

    def listar_alumnos_por_profesor(self, profesor_id: int, es_admin: bool = False) -> List[Dict[str, Any]]:
        with SessionLocal() as db:
            q = db.query(AlumnoModel)
            if not es_admin:
                q = q.filter(AlumnoModel.usuario_id == int(profesor_id))
            alumnos = q.order_by(AlumnoModel.id).all()
            return [_alumno_a_dict(a) for a in alumnos]

    def obtener_alumno(self, nn_id: int) -> Optional[Dict[str, Any]]:
        with SessionLocal() as db:
            al = db.get(AlumnoModel, int(nn_id))
            return _alumno_a_dict(al) if al else None

    # =================================================================
    # 3. SESIONES Y REGISTRO DE EVENTOS PEDAGÓGICOS
    # =================================================================

    def iniciar_sesion(self, nn_id: int, profesor_id: int, categoria_id: int = 1) -> Dict[str, Any]:
        ahora_str = datetime.now().strftime("%d-%m-%Y %H:%M")
        with SessionLocal() as db:
            nueva = SesionModel(
                nn_id=int(nn_id),
                profesor_id=int(profesor_id),
                categoria_id=int(categoria_id),
                fecha_ini=ahora_str,
                fecha_fin=ahora_str,
                area_visitada="En curso",
                estado="activa",
            )
            db.add(nueva)
            db.commit()
            db.refresh(nueva)
            with self._lock:
                self.sesion_activa_id = nueva.id
                self.alumno_activo_id = int(nn_id)
                self.profesor_activo_id = int(profesor_id)
            return {
                "id": nueva.id,
                "nn": nueva.nn_id,
                "profesor_id": nueva.profesor_id,
                "categoria": nueva.categoria_id,
                "fecha_ini": nueva.fecha_ini,
                "fecha_fin": nueva.fecha_fin,
                "area_visitada": nueva.area_visitada,
                "estado": nueva.estado,
                "eventos": [],
            }

    def registrar_evento_actividad(
        self,
        tipo: str,
        codigo_bd: str,
        area_ref: str,
        area_nombre: str,
        actividad_nombre: str,
        instruccion: str,
        exito: bool,
        tiempo_seg: float,
        indicador: str,
        intentos: int = 1,
        orden_id: Optional[int] = None,
        actividad_juego_id: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            sid = self.sesion_activa_id
        if not sid:
            return None

        ahora_str = datetime.now().strftime("%d-%m-%Y %H:%M")
        with SessionLocal() as db:
            sesion = (
                db.query(SesionModel)
                .options(selectinload(SesionModel.eventos))
                .filter(SesionModel.id == int(sid))
                .first()
            )
            if not sesion:
                return None

            ev = EventoActividadModel(
                sesion_id=sesion.id,
                tipo=tipo,
                codigo_bd=codigo_bd,
                area_ref=area_ref,
                area_nombre=area_nombre,
                actividad_nombre=actividad_nombre,
                instruccion=instruccion,
                exito=bool(exito),
                intentos=int(max(1, intentos)),
                tiempo_seg=round(float(tiempo_seg), 2),
                indicador=indicador,
                timestamp=ahora_str,
            )
            db.add(ev)
            areas = {e.area_nombre for e in sesion.eventos if e.area_nombre}
            if area_nombre:
                areas.add(area_nombre)
            sesion.area_visitada = ", ".join(sorted(areas)) if areas else "General"
            sesion.fecha_fin = ahora_str
            db.commit()
            return _evento_a_dict(ev)

    def finalizar_sesion(self, sesion_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            target_id = sesion_id or self.sesion_activa_id
        if not target_id:
            return None

        ahora_str = datetime.now().strftime("%d-%m-%Y %H:%M")
        with SessionLocal() as db:
            sesion = (
                db.query(SesionModel)
                .options(selectinload(SesionModel.eventos))
                .filter(SesionModel.id == int(target_id))
                .first()
            )
            if not sesion:
                return None

            sesion.fecha_fin = ahora_str
            sesion.estado = "finalizada"
            if sesion.area_visitada == "En curso":
                sesion.area_visitada = "Sesión General"
            db.commit()
            resultado = _sesion_a_dict(sesion)

        with self._lock:
            if self.sesion_activa_id and int(self.sesion_activa_id) == int(target_id):
                self.sesion_activa_id = None
        return resultado

    def obtener_sesiones_alumno(self, nn_id: int) -> List[Dict[str, Any]]:
        with SessionLocal() as db:
            sesiones = (
                db.query(SesionModel)
                .options(selectinload(SesionModel.eventos))
                .filter(SesionModel.nn_id == int(nn_id))
                .order_by(SesionModel.id)
                .all()
            )
            return [_sesion_a_dict(s) for s in sesiones]

    def obtener_sesion(self, sesion_id: int) -> Optional[Dict[str, Any]]:
        with SessionLocal() as db:
            sesion = (
                db.query(SesionModel)
                .options(selectinload(SesionModel.eventos))
                .filter(SesionModel.id == int(sesion_id))
                .first()
            )
            return _sesion_a_dict(sesion) if sesion else None


# Instancia global compartida
gestor_datos = GestorDatosPedagogicos()
