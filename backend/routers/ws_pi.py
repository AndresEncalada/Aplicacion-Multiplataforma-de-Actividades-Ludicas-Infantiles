"""
WebSockets de la nueva arquitectura con Raspberry Pi:
  - /ws/pi       : conexión persistente del agente de la Pi (video + sensores <-> escenas)
  - /ws/monitor  : la tablet del profesor recibe eventos de la sesión y vista previa de la cámara
"""
import asyncio
import hmac
import json

import cv2
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from core.config import settings
from core.security import validar_websocket_auth
from services.motor_sesion import motor_sesion
from services.pi_hub import pi_hub
from services.runtime import runtime

router = APIRouter(tags=["raspberry-pi"])


def _token_pi_valido(websocket: WebSocket) -> bool:
    token = websocket.query_params.get("token") or websocket.headers.get("x-felpudo-pi-token", "")
    return bool(token) and hmac.compare_digest(token.encode(), settings.pi_token.encode())


@router.websocket("/ws/pi")
async def websocket_pi(websocket: WebSocket):
    if not _token_pi_valido(websocket):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()

    registrado = False
    try:
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            datos_bin = msg.get("bytes")
            if datos_bin:
                if registrado:
                    pi_hub.recibir_frame(datos_bin)
                continue
            texto = msg.get("text")
            if not texto:
                continue
            try:
                data = json.loads(texto)
            except json.JSONDecodeError:
                continue
            if data.get("tipo") == "hola":
                await pi_hub.registrar(websocket, {k: v for k, v in data.items() if k != "tipo"})
                registrado = True
            elif registrado:
                await pi_hub.recibir_json(data)
    except WebSocketDisconnect:
        pass
    finally:
        await pi_hub.desregistrar(websocket)


@router.websocket("/ws/monitor")
async def websocket_monitor(websocket: WebSocket):
    """
    Tablet del profesor. Recibe JSON de eventos (acierto, fallo, instruccion, ...) y,
    con `?video=1`, frames JPEG de vista previa (~5 fps) para ver lo que capta la cámara.
    """
    auth = await validar_websocket_auth(websocket)
    if auth is None:
        return
    await websocket.accept()
    con_video = websocket.query_params.get("video", "0") in ("1", "true")
    pi_hub.agregar_monitor(websocket)
    usa_camara_local = con_video and settings.camera_mode != "pi"
    if usa_camara_local:
        runtime.cam_manager.conectar_cliente()

    try:
        await websocket.send_json({"evento": "estado", "pi": pi_hub.estado(), "motor": motor_sesion.estado()})
        while True:
            if con_video:
                jpeg = None
                if settings.camera_mode == "pi":
                    jpeg = pi_hub.ultimo_jpeg()
                else:
                    ok, frame = runtime.cam_manager.read()
                    if ok:
                        _, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 60])
                        jpeg = buf.tobytes()
                if jpeg:
                    await websocket.send_bytes(jpeg)
            try:
                # Mantiene viva la conexión y detecta el cierre del cliente
                await asyncio.wait_for(websocket.receive_text(), timeout=0.2)
            except asyncio.TimeoutError:
                pass
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        pi_hub.quitar_monitor(websocket)
        if usa_camara_local:
            runtime.cam_manager.desconectar_cliente()


@router.get("/api/pi/estado")
async def estado_pi():
    return {"pi": pi_hub.estado(), "motor": motor_sesion.estado()}
