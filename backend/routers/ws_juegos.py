"""Endpoints WebSocket para Actividad Corporal (/ws) y Pictogramas (/ws_pictogramas)."""
import asyncio
import math
import queue
import time

import cv2
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
import numpy as np
import sounddevice as sd

from core.security import validar_websocket_auth
from integracion.arduino_client import arduino_client
from integracion.django_client import gestor_datos
from integracion.mapeo_pedagogico import (
    ARDUINO_CMD_EXITO,
    ARDUINO_CMD_FALLO,
    calcular_indicador_corporal,
    calcular_indicador_pictograma,
    obtener_info_actividad_cuerpo,
    obtener_info_pictograma,
)
from services.audio_service import procesar_audio_async
from services.runtime import runtime

router = APIRouter(tags=["websockets"])


@router.websocket("/ws")
async def websocket_cuerpo(websocket: WebSocket):
    auth = await validar_websocket_auth(websocket)
    if auth is None:
        return

    await websocket.accept()
    cam = runtime.cam_manager.conectar_cliente()
    loop = asyncio.get_running_loop()

    try:
        while runtime.running:
            ret, frame = cam.read()
            if not ret or frame is None:
                await asyncio.sleep(0.01)
                continue

            keypoints = await loop.run_in_executor(None, runtime.detector.detectar_keypoints, frame)
            mensaje_enviar = {}
            frame_procesado = frame.copy()
            gm = runtime.game_manager
            am = runtime.activity_manager

            if gm.estado == "esperando_torso":
                if keypoints is not None and am.detectar_torso_completo(keypoints):
                    mensaje_enviar = gm.torso_detectado()
                else:
                    mensaje_enviar = {
                        "evento": "instruccion_postura",
                        "mensaje": "Parate frente a la camara",
                    }
            elif gm.estado == "esperando_mano":
                actividad = am.evaluar_actividad_simple(keypoints)
                if actividad in ["mano_derecha_levantada", "mano_izquierda_levantada"]:
                    mensaje_enviar = gm.seleccionar_jugador()
                    await arduino_client.enviar_comando("A3", "Inicio Actividad Corporal")
                else:
                    mensaje_enviar = {
                        "evento": "esperando_mano",
                        "mensaje": "Levanta la mano para comenzar!",
                    }
            elif gm.estado == "seleccionado":
                if time.time() - gm.tiempo_seleccion > 3.0:
                    mensaje_enviar = gm.iniciar_juego()
                else:
                    mensaje_enviar = {"evento": "esperando_inicio", "mensaje": "Preparate!"}
            elif gm.estado == "jugando":
                act_simple = am.evaluar_actividad_simple(keypoints)
                act_ambas = am.evaluar_ambas_manos_arriba(keypoints)
                evento_a_verificar = "ambas_manos_arriba" if act_ambas else act_simple

                coincide, respuesta = gm.verificar_actividad(evento_a_verificar, keypoints, am)
                if coincide:
                    mensaje_enviar = respuesta
                    mensaje_enviar["efecto_visual"] = "flash_exito"

                    id_act = mensaje_enviar.get("id_actividad", "")
                    tiempo_resp = float(mensaje_enviar.get("tiempo_respuesta", 5.0))
                    info_map = obtener_info_actividad_cuerpo(id_act)
                    ind_ped = calcular_indicador_corporal(True, tiempo_resp)

                    await arduino_client.enviar_comando(
                        ARDUINO_CMD_EXITO, f"Acierto: {info_map['instruccion']}"
                    )
                    gestor_datos.registrar_evento_actividad(
                        tipo="cuerpo",
                        codigo_bd=info_map["codigo_bd"],
                        area_ref=info_map["area_ref"],
                        area_nombre=info_map["area_nombre"],
                        actividad_nombre=info_map["actividad_nombre"],
                        instruccion=info_map["instruccion"],
                        exito=True,
                        tiempo_seg=tiempo_resp,
                        indicador=ind_ped,
                        intentos=1,
                        orden_id=info_map["orden_id"],
                    )
                    if gestor_datos.sesion_activa_id:
                        await gestor_datos.sincronizar_django_async(
                            "/servicios/addCalificacion_Orden/",
                            {
                                "orden": info_map["orden_id"],
                                "sesion": gestor_datos.sesion_activa_id,
                                "indicador": ind_ped,
                            },
                        )
                else:
                    mensaje_enviar = gm.obtener_instruccion_actual()

                    if mensaje_enviar.get("evento") == "instruccion_actividad" and mensaje_enviar.get(
                        "nueva_instruccion"
                    ):
                        info_map = obtener_info_actividad_cuerpo(
                            mensaje_enviar.get("id_actividad", "")
                        )
                        await arduino_client.enviar_comando(
                            info_map["arduino_cmd"], info_map["instruccion"]
                        )
                    elif mensaje_enviar.get("evento") == "tiempo_agotado" and mensaje_enviar.get(
                        "nuevo_fallo"
                    ):
                        info_map = obtener_info_actividad_cuerpo(
                            mensaje_enviar.get("id_actividad", "")
                        )
                        tiempo_lim = float(mensaje_enviar.get("tiempo_respuesta", 15.0))
                        await arduino_client.enviar_comando(
                            ARDUINO_CMD_FALLO, f"Tiempo agotado: {info_map['instruccion']}"
                        )
                        gestor_datos.registrar_evento_actividad(
                            tipo="cuerpo",
                            codigo_bd=info_map["codigo_bd"],
                            area_ref=info_map["area_ref"],
                            area_nombre=info_map["area_nombre"],
                            actividad_nombre=info_map["actividad_nombre"],
                            instruccion=info_map["instruccion"],
                            exito=False,
                            tiempo_seg=tiempo_lim,
                            indicador="iniciado",
                            intentos=1,
                            orden_id=info_map["orden_id"],
                        )
                        if gestor_datos.sesion_activa_id:
                            await gestor_datos.sincronizar_django_async(
                                "/servicios/addCalificacion_Orden/",
                                {
                                    "orden": info_map["orden_id"],
                                    "sesion": gestor_datos.sesion_activa_id,
                                    "indicador": "iniciado",
                                },
                            )
            elif gm.estado == "terminado":
                mensaje_enviar = {
                    "evento": "juego_completado",
                    "mensaje": "Felicidades, completaste todas las actividades",
                }
                frame_procesado = runtime.image_processor.crear_confeti_exito(frame_procesado)

            if (
                mensaje_enviar.get("efecto_visual") == "flash_exito"
                and keypoints is not None
                and len(keypoints) >= 7
            ):
                kp = keypoints.tolist() if hasattr(keypoints, "tolist") else keypoints
                h_izq, h_der = kp[5], kp[6]
                if float(h_izq[2]) > 0.5 and float(h_der[2]) > 0.5:
                    frame_h, frame_w = frame_procesado.shape[:2]
                    cx = (float(h_izq[0]) + float(h_der[0])) / 2.0
                    cy = (float(h_izq[1]) + float(h_der[1])) / 2.0
                    ancho = math.hypot(
                        float(h_izq[0]) - float(h_der[0]), float(h_izq[1]) - float(h_der[1])
                    )
                    mensaje_enviar["centro_cuerpo"] = {
                        "x": cx / float(max(frame_w, 1)),
                        "y": cy / float(max(frame_h, 1)),
                        "ancho_hombros": ancho,
                    }

            frame_to_send = cv2.flip(frame_procesado, 1)
            _, buffer = cv2.imencode(".jpg", frame_to_send, [int(cv2.IMWRITE_JPEG_QUALITY), 65])
            try:
                await websocket.send_bytes(buffer.tobytes())
                await websocket.send_json(mensaje_enviar)
            except Exception:
                break
    except WebSocketDisconnect:
        print("Cliente desconectado")
    finally:
        runtime.cam_manager.desconectar_cliente()
        try:
            await websocket.close()
        except Exception:
            pass


@router.websocket("/ws_pictogramas")
async def websocket_pictogramas(websocket: WebSocket):
    auth = await validar_websocket_auth(websocket)
    if auth is None:
        return

    await websocket.accept()
    cam = runtime.cam_manager.conectar_cliente()
    recv_task = None

    # Estado de audio aislado por conexión (sin variables globales compartidas)
    audio_queue: queue.Queue = queue.Queue()
    recording_flag = {"activo": False}
    audio_stream = None

    def callback_audio(indata, _frames, _time_info, _status):
        if recording_flag["activo"]:
            audio_queue.put(indata.copy())

    try:
        while runtime.running:
            recv_task = asyncio.create_task(websocket.receive_json())
            while not recv_task.done():
                ret, frame = cam.read()
                if ret and frame is not None:
                    _, buf = cv2.imencode(
                        ".jpg", cv2.flip(frame, 1), [int(cv2.IMWRITE_JPEG_QUALITY), 50]
                    )
                    await websocket.send_bytes(buf.tobytes())
                await asyncio.sleep(0.05)
            data = await recv_task
            recv_task = None
            if data.get("accion") != "iniciar_escaneo":
                continue

            intentos = 0
            max_intentos = 2
            await arduino_client.enviar_comando("A1", "Escaneo de Pictograma")

            while intentos < max_intentos:
                scan_start = time.time()
                best_score, best_name = -1.0, None

                while time.time() - scan_start < 5.0:
                    ret, frame = cam.read()
                    if not ret or frame is None:
                        await asyncio.sleep(0.01)
                        continue

                    h, w = frame.shape[:2]
                    lado = int(min(w, h) * 0.60)
                    cx, cy = w // 2, h // 2
                    zona_escaneo = frame[
                        cy - lado // 2 : cy + lado // 2, cx - lado // 2 : cx + lado // 2
                    ]

                    nombre, score, _ = runtime.pictogram_recognizer.reconocer(zona_escaneo)

                    if score > 0.9:
                        best_score, best_name = score, nombre
                        break
                    if score > best_score:
                        best_score, best_name = score, nombre

                    _, buffer = cv2.imencode(
                        ".jpg", cv2.flip(frame, 1), [int(cv2.IMWRITE_JPEG_QUALITY), 50]
                    )
                    try:
                        await websocket.send_bytes(buffer.tobytes())
                    except Exception:
                        return
                    await asyncio.sleep(0.033)

                tiempo_escaneo = round(time.time() - scan_start, 2)
                if best_score < 0.7:
                    try:
                        await arduino_client.enviar_comando(
                            ARDUINO_CMD_FALLO, "Pictograma no detectado"
                        )
                        gestor_datos.registrar_evento_actividad(
                            tipo="pictogramas",
                            codigo_bd="pic_no_detectado",
                            area_ref="area1_6",
                            area_nombre="Socialización y Comprensión Verbal (Pictogramas)",
                            actividad_nombre="Pictogramas/NoDetectado",
                            instruccion="Escaneo de pictograma sin detección clara",
                            exito=False,
                            tiempo_seg=tiempo_escaneo,
                            indicador="iniciado",
                            intentos=intentos + 1,
                        )
                        await websocket.send_json(
                            {"evento": "fallo_deteccion", "tipo": "no_detectado"}
                        )
                        await asyncio.sleep(2.0)
                    except Exception:
                        pass
                    break

                try:
                    await websocket.send_json(
                        {
                            "evento": "propuesta_pictograma",
                            "nombre": best_name or "desconocido",
                            "score": float(best_score),
                        }
                    )

                    data_resp = await websocket.receive_json()
                    if data_resp.get("accion") == "confirmar":
                        pictograma_confirmado = best_name or "desconocido"
                        info_pic = obtener_info_pictograma(pictograma_confirmado)
                        ind_pic = calcular_indicador_pictograma(True, intentos + 1)
                        await arduino_client.enviar_comando(
                            ARDUINO_CMD_EXITO, f"Pictograma confirmado: {pictograma_confirmado}"
                        )

                        preguntas_realizadas = 0
                        while runtime.running:
                            msg = await websocket.receive_json()
                            cmd = msg.get("comando")

                            if cmd == "iniciar_grabacion":
                                recording_flag["activo"] = True
                                while not audio_queue.empty():
                                    audio_queue.get_nowait()

                                audio_stream = sd.InputStream(
                                    samplerate=16000,
                                    channels=1,
                                    dtype="int16",
                                    callback=callback_audio,
                                )
                                audio_stream.start()
                                await websocket.send_json({"evento": "grabacion_iniciada"})

                            elif cmd == "detener_grabacion":
                                recording_flag["activo"] = False
                                if audio_stream:
                                    audio_stream.stop()
                                    audio_stream.close()
                                    audio_stream = None

                                audio_chunks = []
                                while not audio_queue.empty():
                                    try:
                                        audio_chunks.append(audio_queue.get_nowait())
                                    except Exception:
                                        break

                                if audio_chunks:
                                    preguntas_realizadas += 1
                                    audio_data = np.concatenate(audio_chunks, axis=0)
                                    await procesar_audio_async(
                                        websocket, audio_data, pictograma_confirmado, runtime
                                    )

                            elif cmd == "volver":
                                break

                        gestor_datos.registrar_evento_actividad(
                            tipo="pictogramas",
                            codigo_bd=info_pic["codigo_bd"],
                            area_ref=info_pic["area_ref"],
                            area_nombre=info_pic["area_nombre"],
                            actividad_nombre=info_pic["actividad_nombre"],
                            instruccion=f"Pictograma: {pictograma_confirmado} ({preguntas_realizadas} preguntas)",
                            exito=True,
                            tiempo_seg=tiempo_escaneo,
                            indicador=ind_pic,
                            intentos=intentos + 1,
                            actividad_juego_id=info_pic["actividad_juego_id"],
                        )
                        if gestor_datos.sesion_activa_id:
                            await gestor_datos.sincronizar_django_async(
                                "/servicios/addCalificacion_Juego/",
                                {
                                    "actividad_juego": info_pic["actividad_juego_id"],
                                    "sesion": gestor_datos.sesion_activa_id,
                                    "indicador": ind_pic,
                                },
                            )
                        break

                    elif data_resp.get("accion") == "rechazar":
                        intentos += 1
                except Exception as e:
                    print(f"Error en comunicación: {e}")
                    break

            if intentos >= max_intentos:
                try:
                    await arduino_client.enviar_comando(
                        ARDUINO_CMD_FALLO, "Pictograma rechazado 2 veces"
                    )
                    gestor_datos.registrar_evento_actividad(
                        tipo="pictogramas",
                        codigo_bd="pic_rechazado",
                        area_ref="area1_6",
                        area_nombre="Socialización y Comprensión Verbal (Pictogramas)",
                        actividad_nombre="Pictogramas/Rechazado",
                        instruccion="Escaneo rechazado en 2 intentos",
                        exito=False,
                        tiempo_seg=10.0,
                        indicador="iniciado",
                        intentos=max_intentos,
                    )
                    await websocket.send_json(
                        {"evento": "fallo_deteccion", "tipo": "rechazado_2_veces"}
                    )
                    await asyncio.sleep(2.0)
                except Exception:
                    pass

    except WebSocketDisconnect:
        print("Cliente desconectado.")
    finally:
        recording_flag["activo"] = False
        if recv_task and not recv_task.done():
            recv_task.cancel()
        if audio_stream:
            try:
                audio_stream.close()
            except Exception:
                pass
        runtime.cam_manager.desconectar_cliente()
