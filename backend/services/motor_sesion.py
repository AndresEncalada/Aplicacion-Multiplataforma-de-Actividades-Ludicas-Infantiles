"""
Motor de sesión: ejecuta una actividad completa en el backend usando el video de la
Raspberry Pi y le ordena la retroalimentación para el niño (pantalla HDMI, audio, luces).

Flujo:
  tablet --POST /api/sesion/iniciar {actividad}--> backend
  backend --escena "instruccion"--> Pi (pantalla + voz + luces + peluche)
  Pi --frames JPEG--> backend --YOLO/ONNX--> acierto | fallo
  backend --escena "celebracion" | "animo"--> Pi   +   registro en BD   +   evento a la tablet
  tablet --POST /api/sesion/finalizar--> backend detiene el motor y calcula estadísticas
"""
import asyncio
import random
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from actividad_cuerpo.actividades import ActivityManager
from actividad_cuerpo.game_manager import GameManager
from core.config import BACKEND_DIR, settings
from integracion.django_client import gestor_datos
from integracion.mapeo_pedagogico import (
    ARDUINO_CMD_EXITO,
    ARDUINO_CMD_FALLO,
    calcular_indicador_corporal,
    calcular_indicador_pictograma,
    obtener_info_actividad_cuerpo,
    obtener_info_pictograma,
)
from services.pi_hub import pi_hub
from services.runtime import runtime

ACTIVIDADES_DISPONIBLES = ("cuerpo", "pictogramas")

PICTOGRAMAS_DIR = BACKEND_DIR / "pictogramas_originales"
SONIDO_EXITO = "sonidos/exito.ogg"

# Nombres con tildes/ñ para pantalla y voz (los archivos y clases no las llevan)
NOMBRES_PICTOGRAMAS = {
    "lenador": "leñador",
    "leon": "león",
    "raton": "ratón",
    "escorpion": "escorpión",
    "policia": "policía",
    "tarantula": "tarántula",
}
PICTOGRAMAS_FEMENINOS = {"jardinera", "panadera", "pastelera", "serpiente", "tarantula", "capibara"}

FRASES_EXITO = ["¡Muy bien!", "¡Excelente!", "¡Lo lograste!", "¡Genial!", "¡Súper!"]
FRASES_ANIMO = ["¡Casi! Lo intentaremos otra vez", "¡Buen intento!", "¡Tú puedes!"]

PICTO_TIEMPO_LIMITE = 20.0
PICTO_RONDAS = 5
PICTO_UMBRAL = 0.80
PICTO_FRAMES_CONFIRMAR = 3
PICTO_FRAMES_INCORRECTO = 4
PICTO_PAUSA_PISTAS = 4.0  # no repetir pistas más seguido que esto
PAUSA_RETRO = 2.5  # segundos que se deja ver la celebración / ánimo


def nombre_pictograma(clase: str) -> str:
    return NOMBRES_PICTOGRAMAS.get(clase, clase.replace("_", " "))


def con_articulo(clase: str) -> str:
    """'la serpiente', 'el león'..."""
    return f"{'la' if clase in PICTOGRAMAS_FEMENINOS else 'el'} {nombre_pictograma(clase)}"


class MotorSesion:
    def __init__(self) -> None:
        self._task: Optional[asyncio.Task] = None
        self.actividad: Optional[str] = None
        self.alumno_nombre: str = ""
        self.aciertos: int = 0
        self.fallos: int = 0
        self.progreso: str = ""
        self.ultimo_evento: Dict[str, Any] = {}
        self._ultimo_seq: Optional[int] = None

    # ------------------------------------------------------------------
    # Control
    # ------------------------------------------------------------------
    @property
    def en_curso(self) -> bool:
        return self._task is not None and not self._task.done()

    def _fuente(self):
        return pi_hub if settings.camera_mode == "pi" else runtime.cam_manager

    async def iniciar(self, actividad: str, alumno_nombre: str = "") -> None:
        if actividad not in ACTIVIDADES_DISPONIBLES:
            raise ValueError(f"Actividad desconocida: {actividad}")
        await self.detener(mostrar_espera=False)
        self.actividad = actividad
        self.alumno_nombre = alumno_nombre
        self.aciertos = 0
        self.fallos = 0
        self.progreso = ""
        self._ultimo_seq = None
        self._task = asyncio.create_task(self._ejecutar(actividad), name=f"motor-{actividad}")

    async def detener(self, mostrar_espera: bool = True) -> None:
        if self.en_curso:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        self._task = None
        if mostrar_espera:
            await pi_hub.mostrar("espera", "¡Hola! Espera a tu profe", luces="espera")

    def estado(self) -> Dict[str, Any]:
        return {
            "en_curso": self.en_curso,
            "actividad": self.actividad,
            "aciertos": self.aciertos,
            "fallos": self.fallos,
            "progreso": self.progreso,
            "ultimo_evento": self.ultimo_evento,
            "fuente_video": settings.camera_mode,
        }

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------
    async def _emitir(self, evento: str, **datos: Any) -> None:
        payload = {
            "evento": evento,
            "actividad": self.actividad,
            "aciertos": self.aciertos,
            "fallos": self.fallos,
            "progreso": self.progreso,
            **datos,
        }
        self.ultimo_evento = payload
        await pi_hub.difundir(payload)

    async def _esperar_frame(self, fuente) -> Any:
        """Espera un frame NUEVO (evita analizar dos veces el mismo frame de la Pi)."""
        inicio = time.time()
        avisado = False
        while True:
            if hasattr(fuente, "read_con_seq"):
                ok, frame, seq = fuente.read_con_seq()
                nuevo = ok and seq != self._ultimo_seq
            else:
                ok, frame = fuente.read()
                seq, nuevo = None, ok
            if nuevo and frame is not None:
                self._ultimo_seq = seq
                if avisado:
                    await self._emitir("video_recuperado")
                return frame
            if not avisado and time.time() - inicio > 3.0:
                avisado = True
                await self._emitir(
                    "sin_video",
                    mensaje="No llegan imágenes de la cámara. Revise la Raspberry Pi y su conexión WiFi.",
                )
            await asyncio.sleep(0.02)

    async def _registrar(self, *, tipo: str, info: Dict[str, Any], instruccion: str, exito: bool,
                         tiempo_seg: float, indicador: str, intentos: int = 1) -> None:
        gestor_datos.registrar_evento_actividad(
            tipo=tipo,
            codigo_bd=info["codigo_bd"],
            area_ref=info["area_ref"],
            area_nombre=info["area_nombre"],
            actividad_nombre=info["actividad_nombre"],
            instruccion=instruccion,
            exito=exito,
            tiempo_seg=tiempo_seg,
            indicador=indicador,
            intentos=intentos,
            orden_id=info.get("orden_id"),
            actividad_juego_id=info.get("actividad_juego_id"),
        )
        sid = gestor_datos.sesion_activa_id
        if not sid:
            return
        if tipo == "cuerpo":
            await gestor_datos.sincronizar_django_async(
                "/servicios/addCalificacion_Orden/",
                {"orden": info["orden_id"], "sesion": sid, "indicador": indicador},
            )
        else:
            await gestor_datos.sincronizar_django_async(
                "/servicios/addCalificacion_Juego/",
                {"actividad_juego": info["actividad_juego_id"], "sesion": sid, "indicador": indicador},
            )

    async def _celebrar(self, texto_extra: str = "") -> None:
        frase = random.choice(FRASES_EXITO)
        await pi_hub.mostrar(
            "celebracion", frase, subtitulo=texto_extra, decir=frase, sonido=SONIDO_EXITO,
            luces="exito", peluche=ARDUINO_CMD_EXITO, duracion=PAUSA_RETRO,
        )

    async def _animar(self, texto: str, decir: Optional[str] = None, imagen: Optional[str] = None) -> None:
        await pi_hub.mostrar(
            "animo", texto, imagen=imagen, decir=decir or texto, luces="fallo",
            peluche=ARDUINO_CMD_FALLO, duracion=PAUSA_RETRO,
        )

    async def _finalizar_actividad(self, total: int) -> None:
        texto = "¡Terminaste! Lo hiciste muy bien"
        await pi_hub.mostrar(
            "fin", texto, aciertos=self.aciertos, total=total, decir=texto,
            sonido=SONIDO_EXITO, luces="fin", peluche=ARDUINO_CMD_EXITO,
        )
        await self._emitir("actividad_terminada", mensaje="Actividad completada", total=total)

    # ------------------------------------------------------------------
    # Ejecución
    # ------------------------------------------------------------------
    async def _ejecutar(self, actividad: str) -> None:
        fuente = self._fuente().conectar_cliente()
        await pi_hub.camara(True)
        await self._emitir("actividad_iniciada", mensaje=f"Actividad '{actividad}' iniciada")
        try:
            if actividad == "cuerpo":
                await self._bucle_cuerpo(fuente)
            else:
                await self._bucle_pictogramas(fuente)
        except asyncio.CancelledError:
            await self._emitir("actividad_detenida", mensaje="Actividad detenida por el profesor")
            raise
        except Exception as exc:
            print(f"[Motor] Error en la actividad '{actividad}': {exc}")
            await self._emitir("error", mensaje=f"Error en la actividad: {exc}")
            await pi_hub.mostrar("espera", "¡Hola! Espera a tu profe", luces="espera")
        finally:
            await pi_hub.camara(False)
            fuente.desconectar_cliente()

    # ---------------------------- CUERPO ------------------------------
    async def _anunciar_cuerpo(self, msg: Dict[str, Any]) -> None:
        info = obtener_info_actividad_cuerpo(msg.get("id_actividad", ""))
        self.progreso = str(msg.get("progreso", ""))
        texto = info["instruccion"]
        await pi_hub.mostrar(
            "instruccion", texto, decir=texto, luces="instruccion", peluche=info["arduino_cmd"],
            progreso=self.progreso, tiempo_limite=round(float(msg.get("tiempo_restante", 15.0)), 1),
            icono="cuerpo",
        )
        await self._emitir("instruccion", mensaje=texto, id_actividad=msg.get("id_actividad"))

    async def _bucle_cuerpo(self, fuente) -> None:
        loop = asyncio.get_running_loop()
        gm, am = GameManager(), ActivityManager()
        saludo = f"¡Hola {self.alumno_nombre}! Párate frente a la cámara".replace("Hola !", "Hola!")
        await pi_hub.mostrar("instruccion", saludo, decir=saludo, luces="espera", icono="camara")
        await self._emitir("esperando_nino", mensaje="Esperando que el niño se ubique frente a la cámara")

        while True:
            frame = await self._esperar_frame(fuente)
            kps = await loop.run_in_executor(None, runtime.detector.detectar_keypoints, frame)

            if gm.estado == "esperando_torso":
                if kps is not None and am.detectar_torso_completo(kps):
                    gm.torso_detectado()
                    texto = "¡Muy bien! Ahora levanta una mano"
                    await pi_hub.mostrar("instruccion", texto, decir=texto, luces="instruccion", icono="mano")
                    await self._emitir("nino_detectado", mensaje="Niño frente a la cámara")

            elif gm.estado == "esperando_mano":
                if am.evaluar_actividad_simple(kps) in ("mano_derecha_levantada", "mano_izquierda_levantada"):
                    gm.seleccionar_jugador()
                    await pi_hub.mostrar("cuenta_regresiva", "¡Prepárate!", decir="¡Prepárate!",
                                         luces="instruccion", peluche="A3", duracion=3)
                    await self._emitir("cuenta_regresiva", mensaje="Comienza en 3 segundos")

            elif gm.estado == "seleccionado":
                if time.time() - gm.tiempo_seleccion > 3.0:
                    await self._anunciar_cuerpo(gm.iniciar_juego())

            elif gm.estado == "jugando":
                evento = "ambas_manos_arriba" if am.evaluar_ambas_manos_arriba(kps) else am.evaluar_actividad_simple(kps)
                coincide, resp = gm.verificar_actividad(evento, kps, am)
                if coincide:
                    await self._acierto_cuerpo(resp)
                    await asyncio.sleep(PAUSA_RETRO)
                    if gm.estado == "terminado":
                        break
                    gm.tiempo_inicio_actividad = time.time()  # el tiempo de celebración no cuenta
                    await self._anunciar_cuerpo(gm.obtener_instruccion_actual())
                    continue

                msg = gm.obtener_instruccion_actual()
                if msg.get("evento") == "tiempo_agotado" and msg.get("nuevo_fallo"):
                    await self._fallo_cuerpo(msg)
                    await asyncio.sleep(PAUSA_RETRO)
                    siguiente = gm.saltar_actividad()
                    if gm.estado == "terminado":
                        break
                    gm.tiempo_inicio_actividad = time.time()
                    siguiente["tiempo_restante"] = gm.tiempo_limite_actividad
                    await self._anunciar_cuerpo(siguiente)

            if gm.estado == "terminado":
                break

        await self._finalizar_actividad(total=len(gm.secuencia_actividades) or 10)

    async def _acierto_cuerpo(self, resp: Dict[str, Any]) -> None:
        info = obtener_info_actividad_cuerpo(resp.get("id_actividad", ""))
        tiempo = float(resp.get("tiempo_respuesta", 5.0))
        indicador = calcular_indicador_corporal(True, tiempo)
        self.aciertos += 1
        await self._celebrar()
        await self._registrar(tipo="cuerpo", info=info, instruccion=info["instruccion"], exito=True,
                              tiempo_seg=tiempo, indicador=indicador)
        await self._emitir("acierto", mensaje=info["instruccion"], tiempo_seg=tiempo, indicador=indicador)

    async def _fallo_cuerpo(self, msg: Dict[str, Any]) -> None:
        info = obtener_info_actividad_cuerpo(msg.get("id_actividad", ""))
        tiempo = float(msg.get("tiempo_respuesta", 15.0))
        self.fallos += 1
        await self._animar(random.choice(FRASES_ANIMO))
        await self._registrar(tipo="cuerpo", info=info, instruccion=info["instruccion"], exito=False,
                              tiempo_seg=tiempo, indicador="iniciado")
        await self._emitir("fallo", mensaje=f"Tiempo agotado: {info['instruccion']}", tiempo_seg=tiempo,
                           indicador="iniciado")

    # -------------------------- PICTOGRAMAS ---------------------------
    def _elegir_pictogramas(self) -> List[str]:
        clases = [str(c) for c in runtime.pictogram_recognizer.classes.values()]
        con_imagen = [c for c in clases if (PICTOGRAMAS_DIR / f"{c}.png").exists()]
        candidatos = con_imagen or clases
        return random.sample(candidatos, min(PICTO_RONDAS, len(candidatos)))

    async def _bucle_pictogramas(self, fuente) -> None:
        loop = asyncio.get_running_loop()
        objetivos = self._elegir_pictogramas()
        total = len(objetivos)

        for i, objetivo in enumerate(objetivos):
            nombre = nombre_pictograma(objetivo)
            imagen = f"pictogramas/{objetivo}.png" if (PICTOGRAMAS_DIR / f"{objetivo}.png").exists() else None
            self.progreso = f"{i + 1}/{total}"
            texto = f"¡Muéstrale a Felpudo {con_articulo(objetivo)}!"
            await pi_hub.mostrar("instruccion", texto, imagen=imagen, decir=texto, luces="instruccion",
                                 progreso=self.progreso, tiempo_limite=PICTO_TIEMPO_LIMITE, icono="pictograma")
            await self._emitir("instruccion", mensaje=f"Buscar pictograma: {nombre}", objetivo=objetivo)

            inicio = time.time()
            intentos, racha_ok, racha_mal = 1, 0, 0
            candidato_mal, ultimo_mal = None, None
            ultima_pista = 0.0
            exito = False

            while time.time() - inicio < PICTO_TIEMPO_LIMITE:
                frame = await self._esperar_frame(fuente)
                h, w = frame.shape[:2]
                lado = int(min(w, h) * 0.60)
                cx, cy = w // 2, h // 2
                zona = frame[cy - lado // 2: cy + lado // 2, cx - lado // 2: cx + lado // 2]
                clase, score, _ = await loop.run_in_executor(None, runtime.pictogram_recognizer.reconocer, zona)

                if clase == objetivo and score >= PICTO_UMBRAL:
                    racha_ok, racha_mal = racha_ok + 1, 0
                    if racha_ok >= PICTO_FRAMES_CONFIRMAR:
                        exito = True
                        break
                elif clase and score >= PICTO_UMBRAL + 0.05:
                    racha_ok = 0
                    racha_mal = racha_mal + 1 if clase == candidato_mal else 1
                    candidato_mal = clase
                    if (racha_mal >= PICTO_FRAMES_INCORRECTO and clase != ultimo_mal
                            and time.time() - ultima_pista >= PICTO_PAUSA_PISTAS):
                        # Mostró otro pictograma: pista amable y cuenta como intento
                        intentos += 1
                        ultimo_mal = clase
                        ultima_pista = time.time()
                        ese = "Esa" if clase in PICTOGRAMAS_FEMENINOS else "Ese"
                        pista = f"{ese} es {con_articulo(clase)}. ¡Busca {con_articulo(objetivo)}!"
                        await pi_hub.mostrar("pista", pista, imagen=imagen, decir=pista, luces="fallo",
                                             progreso=self.progreso, icono="pictograma")
                        await self._emitir("pictograma_incorrecto", mensaje=pista, detectado=clase)
                else:
                    racha_ok = 0
                await asyncio.sleep(0.08)  # ~10 inferencias/s bastan y alivian la CPU

            tiempo = round(time.time() - inicio, 2)
            info = obtener_info_pictograma(objetivo)
            if exito:
                self.aciertos += 1
                indicador = calcular_indicador_pictograma(True, intentos)
                await self._celebrar(f"Es {con_articulo(objetivo)}")
                await self._registrar(tipo="pictogramas", info=info, instruccion=f"Mostrar pictograma: {nombre}",
                                      exito=True, tiempo_seg=tiempo, indicador=indicador, intentos=intentos)
                await self._emitir("acierto", mensaje=f"Pictograma correcto: {nombre}", tiempo_seg=tiempo,
                                   indicador=indicador)
            else:
                self.fallos += 1
                await self._animar(f"¡Buen intento! Era {con_articulo(objetivo)}", imagen=imagen)
                await self._registrar(tipo="pictogramas", info=info, instruccion=f"Mostrar pictograma: {nombre}",
                                      exito=False, tiempo_seg=tiempo, indicador="iniciado", intentos=intentos)
                await self._emitir("fallo", mensaje=f"No mostró el pictograma: {nombre}", tiempo_seg=tiempo,
                                   indicador="iniciado")
            await asyncio.sleep(PAUSA_RETRO)

        await self._finalizar_actividad(total=total)


motor_sesion = MotorSesion()
