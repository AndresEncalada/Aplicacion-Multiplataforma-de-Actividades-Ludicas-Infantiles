"""
Motor SQLAlchemy 2 con soporte principal para PostgreSQL 16 y fallback automático
a SQLite en modo WAL si PostgreSQL no está disponible localmente.
"""
from pathlib import Path
from typing import Any, Dict

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from core.config import settings
from core.security import hashear_password
from db.models import AlumnoModel, Base, EventoActividadModel, ProfesorModel, SesionModel

_motor_activo: str = "no_inicializado"
_url_activa: str = ""
_ultimo_error_pg: str = ""


def _habilitar_sqlite_wal(dbapi_conn, _conn_record) -> None:
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.close()


def _crear_engine() -> Engine:
    global _motor_activo, _url_activa, _ultimo_error_pg

    url_configurada = settings.database_url.strip()
    if url_configurada.startswith("postgresql"):
        try:
            pg_engine = create_engine(
                url_configurada,
                pool_pre_ping=True,
                connect_args={"connect_timeout": 2},
            )
            with pg_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            _motor_activo = "postgresql"
            _url_activa = url_configurada.split("@")[-1]
            _ultimo_error_pg = ""
            print(f"[DB] Conectado a PostgreSQL ({_url_activa}).")
            return pg_engine
        except Exception as exc:
            _ultimo_error_pg = str(exc).splitlines()[0]
            print(
                f"[DB] PostgreSQL no disponible ({_ultimo_error_pg}). "
                "Usando fallback seguro SQLite en modo WAL."
            )

    sqlite_path = Path(settings.sqlite_fallback_path)
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    sqlite_url = f"sqlite:///{sqlite_path}"
    sq_engine = create_engine(
        sqlite_url,
        connect_args={"check_same_thread": False},
    )
    event.listen(sq_engine, "connect", _habilitar_sqlite_wal)
    _motor_activo = "sqlite_wal"
    _url_activa = str(sqlite_path)
    print(f"[DB] Conectado a SQLite WAL ({sqlite_path}).")
    return sq_engine


engine: Engine = _crear_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _sembrar_datos_iniciales() -> None:
    """Inserta profesores, alumnos (3-5 años, nivel único 'Inicial') y sesiones de ejemplo si la DB está vacía."""
    with SessionLocal() as db:
        if db.query(ProfesorModel).first() is not None:
            return

        profesores = [
            ProfesorModel(
                id=1,
                username="prof_maria",
                password_hash=hashear_password("felpudo2026", salt="a1b2c3d4e5f60718"),
                first_name="María",
                last_name="Gómez",
                email="maria.gomez@felpudo.edu.ec",
            ),
            ProfesorModel(
                id=2,
                username="prof_carlos",
                password_hash=hashear_password("felpudo2026", salt="f1e2d3c4b5a69788"),
                first_name="Carlos",
                last_name="Mendoza",
                email="carlos.mendoza@felpudo.edu.ec",
            ),
            ProfesorModel(
                id=3,
                username="admin",
                password_hash=hashear_password("admin123", salt="1122334455667788"),
                first_name="Elena",
                last_name="Suárez",
                email="admin@felpudo.edu.ec",
            ),
        ]
        db.add_all(profesores)
        db.flush()

        alumnos = [
            AlumnoModel(id=1, usuario_id=1, nombre="Mateo", apellido="Pérez", fec_nacimiento="14-05-2022", edad=4, nivel="Inicial", discapacidad="Ninguna"),
            AlumnoModel(id=2, usuario_id=1, nombre="Valentina", apellido="Torres", fec_nacimiento="08-11-2022", edad=3, nivel="Inicial", discapacidad="Lenguaje leve"),
            AlumnoModel(id=3, usuario_id=1, nombre="Lucas", apellido="Sánchez", fec_nacimiento="20-09-2021", edad=5, nivel="Inicial", discapacidad="Motricidad fina"),
            AlumnoModel(id=4, usuario_id=1, nombre="Sofía", apellido="Ramírez", fec_nacimiento="12-02-2023", edad=3, nivel="Inicial", discapacidad="Ninguna"),
            AlumnoModel(id=5, usuario_id=2, nombre="Sebastián", apellido="Morales", fec_nacimiento="19-03-2022", edad=4, nivel="Inicial", discapacidad="Ninguna"),
            AlumnoModel(id=6, usuario_id=2, nombre="Camila", apellido="Herrera", fec_nacimiento="04-12-2021", edad=4, nivel="Inicial", discapacidad="Atención dispersa"),
            AlumnoModel(id=7, usuario_id=2, nombre="Thiago", apellido="Castro", fec_nacimiento="25-01-2023", edad=3, nivel="Inicial", discapacidad="Ninguna"),
            AlumnoModel(id=8, usuario_id=3, nombre="Lucía", apellido="Vargas", fec_nacimiento="30-07-2022", edad=4, nivel="Inicial", discapacidad="Ninguna"),
            AlumnoModel(id=9, usuario_id=3, nombre="Emiliano", apellido="Ríos", fec_nacimiento="15-10-2021", edad=5, nivel="Inicial", discapacidad="Lenguaje leve"),
        ]
        db.add_all(alumnos)
        db.flush()

        sesiones_semilla = [
            (
                SesionModel(id=1, nn_id=1, profesor_id=1, categoria_id=1, fecha_ini="12-10-2026 09:10", fecha_fin="12-10-2026 09:25", area_visitada="Aspectos de Lateralidad y Cuerpo", estado="finalizada"),
                [
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a2_17", area_ref="area2", area_nombre="Aspectos de Lateralidad", actividad_nombre="Lateralidad/LevantaManoDerecha", instruccion="Levanta tu mano derecha", exito=True, intentos=1, tiempo_seg=7.2, indicador="adquirido"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a2_18", area_ref="area2", area_nombre="Aspectos de Lateralidad", actividad_nombre="Lateralidad/LevantaManoIzquierda", instruccion="Levanta tu mano izquierda", exito=False, intentos=1, tiempo_seg=15.0, indicador="iniciado"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a3_07", area_ref="area3", area_nombre="Reconocimiento de las Partes del Cuerpo", actividad_nombre="Cuerpo/TocaCabeza", instruccion="Toca tu cabeza", exito=True, intentos=1, tiempo_seg=6.5, indicador="adquirido"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a2_10", area_ref="area2", area_nombre="Aspectos de Lateralidad", actividad_nombre="Lateralidad/TocaOrejas", instruccion="Toca tus orejas", exito=False, intentos=1, tiempo_seg=15.0, indicador="iniciado"),
                    EventoActividadModel(tipo="pictogramas", codigo_bd="pic_perro", area_ref="area1_6", area_nombre="Socialización y Comprensión Verbal", actividad_nombre="Pictogramas/Perro", instruccion="Pictograma: perro (2 preguntas)", exito=True, intentos=1, tiempo_seg=5.0, indicador="adquirido"),
                ],
            ),
            (
                SesionModel(id=2, nn_id=1, profesor_id=1, categoria_id=1, fecha_ini="15-10-2026 10:00", fecha_fin="15-10-2026 10:18", area_visitada="Aspectos de Lateralidad y Pictogramas", estado="finalizada"),
                [
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a2_17", area_ref="area2", area_nombre="Aspectos de Lateralidad", actividad_nombre="Lateralidad/LevantaManoDerecha", instruccion="Levanta tu mano derecha", exito=True, intentos=1, tiempo_seg=4.8, indicador="adquirido"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a2_18", area_ref="area2", area_nombre="Aspectos de Lateralidad", actividad_nombre="Lateralidad/LevantaManoIzquierda", instruccion="Levanta tu mano izquierda", exito=True, intentos=1, tiempo_seg=6.1, indicador="adquirido"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a3_07", area_ref="area3", area_nombre="Reconocimiento de las Partes del Cuerpo", actividad_nombre="Cuerpo/TocaCabeza", instruccion="Toca tu cabeza", exito=True, intentos=1, tiempo_seg=5.2, indicador="adquirido"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a2_10", area_ref="area2", area_nombre="Aspectos de Lateralidad", actividad_nombre="Lateralidad/TocaOrejas", instruccion="Toca tus orejas", exito=False, intentos=1, tiempo_seg=15.0, indicador="iniciado"),
                    EventoActividadModel(tipo="pictogramas", codigo_bd="pic_capibara", area_ref="area1_6", area_nombre="Socialización y Comprensión Verbal", actividad_nombre="Pictogramas/Capibara", instruccion="Pictograma: capibara (3 preguntas)", exito=True, intentos=1, tiempo_seg=4.5, indicador="adquirido"),
                ],
            ),
            (
                SesionModel(id=3, nn_id=2, profesor_id=1, categoria_id=1, fecha_ini="13-10-2026 11:00", fecha_fin="13-10-2026 11:15", area_visitada="Reconocimiento de las Partes del Cuerpo", estado="finalizada"),
                [
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a3_07", area_ref="area3", area_nombre="Reconocimiento de las Partes del Cuerpo", actividad_nombre="Cuerpo/TocaCabeza", instruccion="Toca tu cabeza", exito=True, intentos=1, tiempo_seg=8.9, indicador="proceso"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a3_05", area_ref="area3", area_nombre="Reconocimiento de las Partes del Cuerpo", actividad_nombre="Cuerpo/TocaHombros", instruccion="Toca tus hombros", exito=False, intentos=1, tiempo_seg=15.0, indicador="iniciado"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a2_17", area_ref="area2", area_nombre="Aspectos de Lateralidad", actividad_nombre="Lateralidad/LevantaManoDerecha", instruccion="Levanta tu mano derecha", exito=False, intentos=1, tiempo_seg=15.0, indicador="iniciado"),
                    EventoActividadModel(tipo="pictogramas", codigo_bd="pic_medico", area_ref="area1_6", area_nombre="Socialización y Comprensión Verbal", actividad_nombre="Pictogramas/Medico", instruccion="Pictograma: medico (2 preguntas)", exito=True, intentos=1, tiempo_seg=6.0, indicador="adquirido"),
                ],
            ),
            (
                SesionModel(id=4, nn_id=2, profesor_id=1, categoria_id=1, fecha_ini="16-10-2026 11:10", fecha_fin="16-10-2026 11:25", area_visitada="Reconocimiento de las Partes del Cuerpo", estado="finalizada"),
                [
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a3_07", area_ref="area3", area_nombre="Reconocimiento de las Partes del Cuerpo", actividad_nombre="Cuerpo/TocaCabeza", instruccion="Toca tu cabeza", exito=True, intentos=1, tiempo_seg=5.5, indicador="adquirido"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a3_05", area_ref="area3", area_nombre="Reconocimiento de las Partes del Cuerpo", actividad_nombre="Cuerpo/TocaHombros", instruccion="Toca tus hombros", exito=True, intentos=1, tiempo_seg=7.1, indicador="adquirido"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a2_17", area_ref="area2", area_nombre="Aspectos de Lateralidad", actividad_nombre="Lateralidad/LevantaManoDerecha", instruccion="Levanta tu mano derecha", exito=False, intentos=1, tiempo_seg=15.0, indicador="iniciado"),
                    EventoActividadModel(tipo="pictogramas", codigo_bd="pic_leon", area_ref="area1_6", area_nombre="Socialización y Comprensión Verbal", actividad_nombre="Pictogramas/Leon", instruccion="Pictograma: leon (3 preguntas)", exito=True, intentos=1, tiempo_seg=4.9, indicador="adquirido"),
                ],
            ),
            (
                SesionModel(id=5, nn_id=3, profesor_id=1, categoria_id=1, fecha_ini="14-10-2026 09:30", fecha_fin="14-10-2026 09:45", area_visitada="Lateralidad y Cuerpo", estado="finalizada"),
                [
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a1_60", area_ref="area1_5", area_nombre="Socialización", actividad_nombre="Palmas/LevantaAmbasManos", instruccion="Levanta ambas manos", exito=True, intentos=1, tiempo_seg=5.8, indicador="adquirido"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a3_08", area_ref="area3", area_nombre="Reconocimiento de las Partes del Cuerpo", actividad_nombre="Cuerpo/CruzaBrazos", instruccion="Cruza los brazos", exito=True, intentos=1, tiempo_seg=7.4, indicador="adquirido"),
                    EventoActividadModel(tipo="cuerpo", codigo_bd="a3_09", area_ref="area3", area_nombre="Reconocimiento de las Partes del Cuerpo", actividad_nombre="Cuerpo/ManosEnCintura", instruccion="Pon las manos en la cintura", exito=False, intentos=1, tiempo_seg=15.0, indicador="iniciado"),
                ],
            ),
        ]

        for sesion, eventos in sesiones_semilla:
            sesion.eventos = eventos
            db.add(sesion)

        db.commit()

        # Sincronizar secuencias SERIAL en PostgreSQL tras insertar IDs fijos
        if _motor_activo == "postgresql":
            for tabla in (
                "felpudo_profesores",
                "felpudo_alumnos",
                "felpudo_sesiones",
                "felpudo_eventos_actividad",
            ):
                db.execute(
                    text(
                        f"SELECT setval(pg_get_serial_sequence('{tabla}', 'id'), "
                        f"COALESCE((SELECT MAX(id) FROM {tabla}), 1), true)"
                    )
                )
            db.commit()


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _sembrar_datos_iniciales()


def db_estado() -> Dict[str, Any]:
    return {
        "motor": _motor_activo,
        "destino": _url_activa,
        "postgres_fallback_motivo": _ultimo_error_pg or None,
    }
