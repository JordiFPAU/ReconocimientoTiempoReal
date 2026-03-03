import asyncio
import json
import logging
import redis.asyncio as redis
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()
redis_conn = None
REDIS_CHANNEL = "frames_channel"

@app.on_event("startup")
async def startup_event():
    """Conecta a Redis al iniciar."""
    global redis_conn
    try:
        redis_conn = redis.from_url("redis://redis", decode_responses=True)
        await redis_conn.ping()
        logger.info("Conexión con Redis establecida para la ingesta.")
    except Exception as e:
        logger.error(f"FATAL: No se pudo conectar a Redis: {e}")
        redis_conn = None

@app.websocket("/ws/ingest/{session_id}/{video_id}")
async def ingest_frame(websocket: WebSocket, session_id: str, video_id: str):
    await websocket.accept()
    if not redis_conn:
        await websocket.close(code=1011, reason="Redis not available")
        return

    logger.info(f"Cliente conectado para ingesta: {session_id} [Video: {video_id}]")
    try:
        while True:
            data_str = await websocket.receive_text()
            data_json = json.loads(data_str)
            
            # Añadimos el session_id al payload para que Spark sepa a quién pertenecen los resultados
            data_json['session_id'] = session_id
            
            # Publicamos el frame directamente en el canal de Redis
            await redis_conn.publish(REDIS_CHANNEL, json.dumps(data_json))
    except WebSocketDisconnect:
        logger.info(f"Cliente desconectado: {session_id}")
    except Exception as e:
        logger.error(f"Error en WebSocket de ingesta para sesión {session_id}: {e}")