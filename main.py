import asyncio
import os
import secrets
import re
import unicodedata
from contextlib import asynccontextmanager
from typing import Set

import edge_tts
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from TikTokLive import TikTokLiveClient
from TikTokLive.events import CommentEvent

TIKTOK_USERNAME = os.getenv("TIKTOK_USERNAME", "estrela2027").lstrip("@")
PANEL_TOKEN = os.getenv("PANEL_TOKEN", "")
VOICE = os.getenv("EDGE_TTS_VOICE", "pt-BR-FranciscaNeural")
RATE = os.getenv("EDGE_TTS_RATE", "+0%")
MAX_COMMENT_LENGTH = int(os.getenv("MAX_COMMENT_LENGTH", "250"))

clients: Set[WebSocket] = set()
comment_queue: asyncio.Queue = asyncio.Queue(maxsize=100)
tiktok_client = None
worker_task = None
seen = set()



def normalize_comment(text: str) -> str:
    """Normaliza acentos, pontuação e espaços para reconhecer pedidos de pergunta."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return " ".join(text.split())


def automatic_reply(comment: str):
    """
    Retorna uma resposta curta quando o comentário pede permissão para perguntar.
    Caso contrário, retorna None e o comentário original será narrado.
    """
    normalized = normalize_comment(comment)

    triggers = (
        "posso perguntar",
        "posso fazer uma pergunta",
        "posso te perguntar",
        "posso lhe perguntar",
        "posso te fazer uma pergunta",
        "posso lhe fazer uma pergunta",
        "posso fazer pergunta",
        "posso pergunta",
    )

    if any(trigger in normalized for trigger in triggers):
        return "Ah, pode perguntar! Fica à vontade."
    return None


async def broadcast(payload: dict):
    stale = []
    for ws in list(clients):
        try:
            await ws.send_json(payload)
        except Exception:
            stale.append(ws)
    for ws in stale:
        clients.discard(ws)

async def comment_worker():
    while True:
        item = await comment_queue.get()
        try:
            # Se a pessoa pedir permissão para perguntar, a voz responde de forma simpática.
            # Nos demais casos, a voz apenas lê o comentário normalmente.
            reply = automatic_reply(item["text"])
            speech_text = reply or f'{item["username"]} comentou: {item["text"]}'
            communicate = edge_tts.Communicate(speech_text, VOICE, rate=RATE)
            audio = bytearray()
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio.extend(chunk["data"])
            await broadcast({
                "type": "comment_audio",
                "comment": item,
                "spoken_text": speech_text,
                "auto_reply": bool(reply),
                "audio": __import__("base64").b64encode(audio).decode("ascii")
            })
        except Exception as exc:
            await broadcast({"type": "error", "message": f"Falha ao gerar áudio: {str(exc)[:180]}"})
        finally:
            comment_queue.task_done()

async def start_tiktok():
    global tiktok_client
    if not TIKTOK_USERNAME:
        return
    tiktok_client = TikTokLiveClient(unique_id=TIKTOK_USERNAME)

    @tiktok_client.on(CommentEvent)
    async def on_comment(event: CommentEvent):
        username = getattr(event.user, "nickname", None) or getattr(event.user, "unique_id", "usuário")
        comment = (getattr(event, "comment", "") or "").strip()
        if not comment:
            return
        comment = comment[:MAX_COMMENT_LENGTH]
        key = (username, comment)
        if key in seen:
            return
        seen.add(key)
        if len(seen) > 500:
            seen.clear()
        item = {"username": username, "text": comment}
        try:
            comment_queue.put_nowait(item)
            await broadcast({"type": "new_comment", "comment": item})
        except asyncio.QueueFull:
            await broadcast({"type": "error", "message": "Fila cheia; alguns comentários foram ignorados."})

    try:
        await tiktok_client.start()
    except Exception as exc:
        await broadcast({"type": "error", "message": f"TikTok desconectado: {str(exc)[:180]}"})

@asynccontextmanager
async def lifespan(app: FastAPI):
    global worker_task
    worker_task = asyncio.create_task(comment_worker())
    tiktok_task = asyncio.create_task(start_tiktok())
    yield
    tiktok_task.cancel()
    worker_task.cancel()
    if tiktok_client:
        try:
            await tiktok_client.disconnect()
        except Exception:
            pass

app = FastAPI(title="TikTok Live Voice Panel", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/")
async def home():
    return FileResponse("static/index.html")

@app.get("/health")
async def health():
    return {"status": "ok", "tiktok_username": TIKTOK_USERNAME, "voice": VOICE}

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    token = ws.query_params.get("token", "")
    if PANEL_TOKEN and not secrets.compare_digest(token, PANEL_TOKEN):
        await ws.close(code=1008)
        return
    await ws.accept()
    clients.add(ws)
    try:
        await ws.send_json({"type": "connected", "voice": VOICE, "username": TIKTOK_USERNAME})
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        clients.discard(ws)
