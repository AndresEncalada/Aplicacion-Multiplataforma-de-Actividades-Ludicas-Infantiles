"""
Servicio de procesamiento de voz (Whisper.cpp) y generación de respuesta (Qwen LLM).
Ejecuta las inferencias bloqueantes de CPU mediante `asyncio.to_thread` para no congelar
el event loop de FastAPI ni el streaming de video.
"""
import asyncio
import traceback

from fastapi import WebSocket
import numpy as np

from actividad_pictogramas.conocimiento import obtener_contexto, obtener_respuesta_directa
from services.runtime import AppRuntime


def _transcribir_sync(whisper_model, audio_float: np.ndarray) -> str:
    segments = whisper_model.transcribe(audio_float, n_threads=4)
    return " ".join([segment.text for segment in segments]).strip()


def _generar_respuesta_llm_sync(llm_model, pictograma: str, texto_usuario: str) -> str:
    contexto_real = obtener_contexto(pictograma)
    prompt = f"""Eres un amigo que habla con niños de 3 a 5 años.
Tema: {pictograma.upper()}
Dato real: {contexto_real}
Pregunta del niño: "{texto_usuario}"

Responde con una sola oración corta, alegre y basada SOLO en el dato real. No repitas las reglas.
Respuesta:"""

    output = llm_model(
        prompt,
        max_tokens=35,
        temperature=0.2,
        repeat_penalty=1.5,
        stop=["\n", "Reglas", "Respuesta:", "Niño:"],
    )

    respuesta_ia = output["choices"][0]["text"].strip().strip("\"'")
    if "responde" in respuesta_ia.lower() or "regla" in respuesta_ia.lower():
        respuesta_ia = f"El {pictograma} es muy interesante y tiene cosas increíbles por descubrir."

    palabras = respuesta_ia.split()
    if len(palabras) > 18:
        for i, palabra in enumerate(palabras):
            if palabra.endswith((".", "!", "?")) and i > 5:
                respuesta_ia = " ".join(palabras[: i + 1])
                break
        else:
            respuesta_ia = " ".join(palabras[:15]) + "..."
    return respuesta_ia


async def procesar_audio_async(
    websocket: WebSocket,
    audio_data: np.ndarray,
    pictograma: str,
    app_runtime: AppRuntime,
) -> None:
    try:
        if not app_runtime.whisper_model or not app_runtime.llm_model:
            await websocket.send_json({"evento": "error_audio", "mensaje": "Modelos no cargados."})
            return

        audio_float = audio_data.astype(np.float32) / 32768.0
        texto_usuario = await asyncio.to_thread(
            _transcribir_sync, app_runtime.whisper_model, audio_float
        )
        print(f"Entrada de audio: '{texto_usuario}'")

        if not texto_usuario or len(texto_usuario) < 3:
            await websocket.send_json(
                {
                    "evento": "respuesta_audio",
                    "texto_usuario": "(No se escuchó claramente)",
                    "respuesta_sistema": "No te escuché bien, ¿puedes hablar más cerca?",
                }
            )
            return

        respuesta_directa = obtener_respuesta_directa(pictograma, texto_usuario)
        if respuesta_directa:
            respuesta_ia = respuesta_directa
        else:
            respuesta_ia = await asyncio.to_thread(
                _generar_respuesta_llm_sync,
                app_runtime.llm_model,
                pictograma,
                texto_usuario,
            )

        await websocket.send_json(
            {
                "evento": "respuesta_audio",
                "texto_usuario": texto_usuario,
                "respuesta_sistema": respuesta_ia,
            }
        )
    except Exception as e:
        print(f"ERROR CRÍTICO en audio: {e}")
        traceback.print_exc()
        await websocket.send_json(
            {
                "evento": "error_audio",
                "mensaje": "Ups, algo falló. ¡Intenta preguntar de nuevo!",
            }
        )
