"""Capa de persistencia relacional con SQLAlchemy 2 (PostgreSQL 16 + fallback SQLite WAL)."""
from db.database import SessionLocal, db_estado, init_db
from db.models import AlumnoModel, Base, EventoActividadModel, ProfesorModel, SesionModel

__all__ = [
    "Base",
    "ProfesorModel",
    "AlumnoModel",
    "SesionModel",
    "EventoActividadModel",
    "SessionLocal",
    "init_db",
    "db_estado",
]
