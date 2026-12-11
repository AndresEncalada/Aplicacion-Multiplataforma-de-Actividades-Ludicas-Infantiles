"""
Modelos relacionales SQLAlchemy 2 compatibles con el esquema pedagógico de base_tesis.
Se usa el prefijo `felpudo_` para convivir sin colisiones si comparte base con tablas legadas.
"""
from typing import List

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class ProfesorModel(Base):
    __tablename__ = "felpudo_profesores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    first_name: Mapped[str] = mapped_column(String(100), default="")
    last_name: Mapped[str] = mapped_column(String(100), default="")
    email: Mapped[str] = mapped_column(String(150), default="")

    alumnos: Mapped[List["AlumnoModel"]] = relationship(back_populates="profesor")


class AlumnoModel(Base):
    __tablename__ = "felpudo_alumnos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("felpudo_profesores.id", ondelete="CASCADE"), index=True, nullable=False
    )
    nombre: Mapped[str] = mapped_column(String(100), nullable=False)
    apellido: Mapped[str] = mapped_column(String(100), nullable=False)
    fec_nacimiento: Mapped[str] = mapped_column(String(20), default="")
    edad: Mapped[int] = mapped_column(Integer, default=4)
    nivel: Mapped[str] = mapped_column(String(40), default="Inicial")
    discapacidad: Mapped[str] = mapped_column(String(120), default="Ninguna")

    profesor: Mapped["ProfesorModel"] = relationship(back_populates="alumnos")
    sesiones: Mapped[List["SesionModel"]] = relationship(back_populates="alumno")


class SesionModel(Base):
    __tablename__ = "felpudo_sesiones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nn_id: Mapped[int] = mapped_column(
        ForeignKey("felpudo_alumnos.id", ondelete="CASCADE"), index=True, nullable=False
    )
    profesor_id: Mapped[int] = mapped_column(
        ForeignKey("felpudo_profesores.id", ondelete="CASCADE"), index=True, nullable=False
    )
    categoria_id: Mapped[int] = mapped_column(Integer, default=1)
    fecha_ini: Mapped[str] = mapped_column(String(30), nullable=False)
    fecha_fin: Mapped[str] = mapped_column(String(30), nullable=False)
    area_visitada: Mapped[str] = mapped_column(String(255), default="En curso")
    estado: Mapped[str] = mapped_column(String(30), default="activa")

    alumno: Mapped["AlumnoModel"] = relationship(back_populates="sesiones")
    eventos: Mapped[List["EventoActividadModel"]] = relationship(
        back_populates="sesion", cascade="all, delete-orphan", order_by="EventoActividadModel.id"
    )


class EventoActividadModel(Base):
    __tablename__ = "felpudo_eventos_actividad"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sesion_id: Mapped[int] = mapped_column(
        ForeignKey("felpudo_sesiones.id", ondelete="CASCADE"), index=True, nullable=False
    )
    tipo: Mapped[str] = mapped_column(String(40), nullable=False)
    codigo_bd: Mapped[str] = mapped_column(String(60), default="")
    area_ref: Mapped[str] = mapped_column(String(40), default="")
    area_nombre: Mapped[str] = mapped_column(String(160), default="")
    actividad_nombre: Mapped[str] = mapped_column(String(160), default="")
    instruccion: Mapped[str] = mapped_column(String(255), default="")
    exito: Mapped[bool] = mapped_column(Boolean, default=False)
    intentos: Mapped[int] = mapped_column(Integer, default=1)
    tiempo_seg: Mapped[float] = mapped_column(Float, default=0.0)
    indicador: Mapped[str] = mapped_column(String(30), default="iniciado")
    timestamp: Mapped[str] = mapped_column(String(30), default="")

    sesion: Mapped["SesionModel"] = relationship(back_populates="eventos")
