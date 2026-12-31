import asyncio
import base64
import inspect
import itertools
import json
import logging
import os
import re
import secrets
import time
import unicodedata
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional, Set

import edge_tts
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from TikTokLive import TikTokLiveClient
from TikTokLive.events import CommentEvent, ConnectEvent

try:
    from TikTokLive.client.errors import UserOfflineError
except ImportError:  # versões mais antigas da biblioteca usam outro nome/módulo
    class UserOfflineError(Exception):  # type: ignore[no-redef]
        pass

APP_VERSION = "6.0.0"

TIKTOK_USERNAME = os.getenv("TIKTOK_USERNAME", "estrela2027").strip().lstrip("@")
PANEL_TOKEN = os.getenv("PANEL_TOKEN", "").strip()

# Segurança: sem PANEL_TOKEN o servidor NÃO inicia. Antes, um token vazio
# desligava a autenticação silenciosamente e deixava o painel aberto para qualquer um.
if not PANEL_TOKEN:
    raise RuntimeError(
        "PANEL_TOKEN não está configurado. Defina a variável de ambiente PANEL_TOKEN "
        "(no Render: Environment → PANEL_TOKEN) antes de iniciar o servidor."
    )

VOICE = os.getenv("EDGE_TTS_VOICE", "pt-BR-FranciscaNeural")
RATE = os.getenv("EDGE_TTS_RATE", "+0%")
MAX_COMMENT_LENGTH = int(os.getenv("MAX_COMMENT_LENGTH", "250"))
TIKTOK_RETRY_SECONDS = max(10, int(os.getenv("TIKTOK_RETRY_SECONDS", "30")))
# URL do backend do PENDULUM LIVE para encaminhar comentários reais da LIVE do TikTok.
# Se estiver vazio, o encaminhamento é desativado (o painel continua funcionando normalmente).
PENDULUM_LIVE_URL = os.getenv("PENDULUM_LIVE_URL", "").strip().rstrip("/")
# Quantos comentários podem esperar na fila de áudio. Em LIVES muito movimentadas,
# quando a fila enche, o comentário mais antigo é descartado da fila (continua aparecendo
# no feed do painel) para a voz não ficar minutos atrasada em relação ao chat.
MAX_PENDING_COMMENTS = min(100, max(1, int(os.getenv("MAX_PENDING_COMMENTS", "10"))))

AUTH_TIMEOUT_SECONDS = 10.0
DEDUPE_WINDOW_SECONDS = 5.0
BASE_DIR = Path(__file__).resolve().parent
AUDIO_DIR = BASE_DIR / "audios"
AUDIO_DIR.mkdir(exist_ok=True)

logger = logging.getLogger("uvicorn.error")

clients: Set[WebSocket] = set()
comment_queue: asyncio.Queue = asyncio.Queue(maxsize=MAX_PENDING_COMMENTS)
comment_counter = itertools.count(1)
INSTANCE_ID = secrets.token_hex(3)

# Último comentário (username, texto) -> instante em que foi visto.
# Evita processar o mesmo evento duas vezes sem bloquear comentários repetidos mais tarde.
seen: dict = {}

tiktok_state = {
    "connected": False,
    "message": f"Aguardando a conta @{TIKTOK_USERNAME} ficar ao vivo no TikTok.",
}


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


def is_duplicate(username: str, text: str) -> bool:
    """Ignora apenas repetições do mesmo comentário em uma janela curta de tempo."""
    now = time.monotonic()
    if len(seen) > 500:
        cutoff = now - DEDUPE_WINDOW_SECONDS
        for key in [k for k, when in seen.items() if when < cutoff]:
            seen.pop(key, None)

    key = (username, text)
    last = seen.get(key)
    if last is not None and now - last < DEDUPE_WINDOW_SECONDS:
        return True
    seen[key] = now
    return False


async def broadcast(payload: dict):
    stale = []
    for ws in list(clients):
        try:
            await ws.send_json(payload)
        except Exception:
            stale.append(ws)
    for ws in stale:
        clients.discard(ws)


async def forward_comment_to_pendulum(username: str, text: str, comment_id: str):
    """Encaminha um comentário real do TikTok para o backend do PENDULUM LIVE."""
    if not PENDULUM_LIVE_URL:
        return
    try:
        payload = json.dumps({
            "username": username,
            "message": text,
            "source": "TIKTOK",
            "clientEventId": f"tiktok-{comment_id}",
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{PENDULUM_LIVE_URL}/api/events/comment",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        # Não bloqueia o fluxo principal: envia em fire-and-forget com timeout curto.
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            resp.read()
    except Exception as exc:
        logger.debug("Falha ao encaminhar comentário para o PENDULUM LIVE: %s", exc)


async def set_tiktok_state(connected: bool, message: str):
    """Atualiza o estado da conexão com o TikTok e avisa os painéis quando algo muda."""
    changed = connected != tiktok_state["connected"] or message != tiktok_state["message"]
    tiktok_state["connected"] = connected
    tiktok_state["message"] = message
    if changed:
        logger.info("TikTok: %s", message)
        await broadcast({
            "type": "tiktok_status",
            "connected": connected,
            "username": TIKTOK_USERNAME,
            "message": message,
        })


async def handle_comment(username: str, text: str):
    """Coloca o comentário na fila de narração e o envia imediatamente ao painel."""
    username = " ".join(str(username or "").split())[:80] or "usuário"
    text = " ".join(str(text or "").split())[:MAX_COMMENT_LENGTH]
    if not text:
        return
    if is_duplicate(username, text):
        return

    # O id evita que o painel mostre o mesmo comentário duas vezes
    # (ele chega em "new_comment" e depois em "comment_audio"). O prefixo aleatório
    # por processo evita colisão de ids quando o servidor reinicia.
    item = {"id": f"{INSTANCE_ID}-{next(comment_counter)}", "username": username, "text": text}
    try:
        comment_queue.put_nowait(item)
    except asyncio.QueueFull:
        # Mantém a voz perto do tempo real: sai o comentário mais antigo da fila,
        # entra o mais novo. O feed do painel continua mostrando todos.
        try:
            dropped = comment_queue.get_nowait()
            comment_queue.task_done()
            comment_queue.put_nowait(item)
            logger.debug("Fila cheia: comentário antigo de %s descartado da fila de áudio", dropped.get("username"))
        except (asyncio.QueueEmpty, asyncio.QueueFull):
            pass
    await broadcast({"type": "new_comment", "comment": item})
    # Encaminha para o PENDULUM LIVE (se configurado) para classificar, narrar e animar o pêndulo.
    asyncio.create_task(forward_comment_to_pendulum(username, text, item["id"]))


async def synthesize_speech(text: str) -> bytes:
    """Gera o áudio MP3 com o Edge TTS e devolve os bytes."""
    communicate = edge_tts.Communicate(text, VOICE, rate=RATE)
    audio = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio.extend(chunk["data"])
    if not audio:
        raise RuntimeError("o serviço de voz não retornou áudio")
    return bytes(audio)


async def comment_worker():
    while True:
        item = await comment_queue.get()
        try:
            # Se a pessoa pedir permissão para perguntar, a voz responde de forma simpática.
            # Nos demais casos, a voz apenas lê o comentário normalmente.
            reply = automatic_reply(item["text"])
            speech_text = reply or f'{item["username"]} comentou: {item["text"]}'
            try:
                audio = await synthesize_speech(speech_text)
            except Exception:
                # Uma segunda tentativa antes de desistir: o Edge TTS falha de vez em quando.
                await asyncio.sleep(1.5)
                audio = await synthesize_speech(speech_text)
            # Salva o MP3 em disco para outro projeto poder baixar/tocar (ex: OBS, pêndulo, placares).
            audio_filename = f"{item['id']}.mp3"
            audio_path = AUDIO_DIR / audio_filename
            try:
                audio_path.write_bytes(audio)
            except Exception as exc:
                logger.warning("Não foi possível salvar áudio em disco: %s", shorten_error(exc, 200))

            await broadcast({
                "type": "comment_audio",
                "comment": item,
                "spoken_text": speech_text,
                "auto_reply": bool(reply),
                "audio_file": audio_filename,
                "audio_url": f"/audios/{audio_filename}",
            })
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await broadcast({"type": "error", "message": f"Falha ao gerar áudio: {str(exc)[:180]}"})
        finally:
            comment_queue.task_done()


def shorten_error(exc: Exception, limit: int = 160) -> str:
    """Resume uma exceção em uma linha, sem cortar palavras ao meio."""
    text = " ".join(f"{type(exc).__name__}: {exc}".split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


async def close_tiktok_client(client: TikTokLiveClient):
    try:
        await asyncio.wait_for(client.disconnect(close_client=True), timeout=10)
    except Exception:
        pass


async def run_tiktok_client(client: TikTokLiveClient):
    """
    Conecta ao TikTok e só retorna quando a conexão termina.

    Na versão 7+ da biblioteca TikTokLive, `start()` NÃO bloqueia: ele devolve uma
    Task com a conexão. Em versões antigas, `start()` já bloqueia até desconectar.
    Este código funciona nos dois casos.
    """
    result = await client.start()
    if inspect.isawaitable(result):
        await result


async def tiktok_connection_loop():
    """Mantém a conexão com o TikTok viva, tentando de novo quando a conta está offline."""
    if not TIKTOK_USERNAME:
        await set_tiktok_state(False, "TIKTOK_USERNAME não configurado; leitura de comentários desativada.")
        return

    while True:
        client = TikTokLiveClient(unique_id=TIKTOK_USERNAME)

        @client.on(ConnectEvent)
        async def on_connect(_event):
            await set_tiktok_state(
                True,
                f"Conectado à LIVE de @{TIKTOK_USERNAME}. Aguardando comentários…",
            )

        @client.on(CommentEvent)
        async def on_comment(event):
            user = getattr(event, "user", None)
            username = (
                getattr(user, "nickname", None)
                or getattr(user, "unique_id", None)
                or "usuário"
            )
            text = getattr(event, "comment", None) or getattr(event, "content", "") or ""
            await handle_comment(str(username), str(text))

        try:
            await run_tiktok_client(client)
            reason = (
                f"A LIVE de @{TIKTOK_USERNAME} terminou ou a conexão caiu. "
                f"Verificando novamente a cada {TIKTOK_RETRY_SECONDS}s…"
            )
        except asyncio.CancelledError:
            await close_tiktok_client(client)
            raise
        except UserOfflineError:
            reason = (
                f"A conta @{TIKTOK_USERNAME} não está ao vivo no momento. "
                f"Verificando novamente a cada {TIKTOK_RETRY_SECONDS}s…"
            )
        except Exception as exc:
            logger.warning("Falha na conexão com o TikTok: %s", shorten_error(exc, 300))
            reason = (
                f"TikTok indisponível ({shorten_error(exc)}). "
                f"Tentando novamente em {TIKTOK_RETRY_SECONDS}s…"
            )

        await close_tiktok_client(client)
        await set_tiktok_state(False, reason)
        await asyncio.sleep(TIKTOK_RETRY_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    worker_task = asyncio.create_task(comment_worker())
    tiktok_task = asyncio.create_task(tiktok_connection_loop())
    logger.info(
        "TikTok LIVE Voice %s iniciado. Conta: @%s | Voz: %s | Autenticação exigida: sim",
        APP_VERSION, TIKTOK_USERNAME, VOICE,
    )
    try:
        yield
    finally:
        for task in (tiktok_task, worker_task):
            task.cancel()
        await asyncio.gather(tiktok_task, worker_task, return_exceptions=True)


app = FastAPI(title="TikTok Live Voice Panel", lifespan=lifespan)


@app.get("/")
async def home():
    return FileResponse(BASE_DIR / "index.html")


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "version": APP_VERSION,
        "tiktok_username": TIKTOK_USERNAME,
        "voice": VOICE,
        "tiktok_connected": tiktok_state["connected"],
        "tiktok_status": tiktok_state["message"],
        "panel_clients": len(clients),
    }


@app.get("/audios")
async def list_audios():
    """Lista os arquivos de áudio MP3 gerados pelos comentários da LIVE."""
    try:
        files = sorted(
            [p.name for p in AUDIO_DIR.iterdir() if p.suffix.lower() == ".mp3"],
            reverse=True,
        )
    except FileNotFoundError:
        files = []
    return {"audios": files, "count": len(files), "url_base": "/audios/"}


@app.get("/audios/{filename}")
async def get_audio(filename: str):
    """Serve um arquivo de áudio MP3 gerado. Útil para OBS, navegador ou outro projeto."""
    # Segurança: evita path traversal (../)
    safe_name = Path(filename).name
    file_path = AUDIO_DIR / safe_name
    if not file_path.is_file():
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Áudio não encontrado")
    return FileResponse(file_path, media_type="audio/mpeg", filename=safe_name)


async def reject_websocket(ws: WebSocket, message: str):
    """
    Recusa a conexão de forma explícita: envia uma mensagem de erro que o painel
    consegue exibir e só depois fecha com o código 1008 (política violada).
    Fechar antes do accept faria o navegador mostrar apenas um erro genérico.
    """
    try:
        await ws.send_json({"type": "error", "code": "unauthorized", "message": message})
    except Exception:
        return
    try:
        await ws.close(code=1008, reason="unauthorized")
    except Exception:
        pass


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    """
    Protocolo do painel:

    1. O painel abre /ws (sem token na URL).
    2. O painel envia {"type":"auth","token":"..."} como primeira mensagem.
       (Por compatibilidade, /ws?token=... também é aceito.)
    3. O servidor responde {"type":"connected", ...} ou
       {"type":"error","code":"unauthorized", ...} e fecha com 1008.
    4. Depois o painel envia "ready" e "ping"; o servidor responde "pong".
    """
    await ws.accept()

    token: Optional[str] = ws.query_params.get("token")
    if token is None:
        try:
            message = await asyncio.wait_for(ws.receive(), timeout=AUTH_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            await reject_websocket(ws, "Tempo esgotado: o painel não enviou o código de acesso.")
            return
        except Exception:
            return

        if message.get("type") == "websocket.disconnect":
            return

        raw_text = message.get("text")
        if not raw_text:
            await reject_websocket(ws, "Formato de autenticação inválido.")
            return

        try:
            data = json.loads(raw_text)
        except (TypeError, ValueError):
            await reject_websocket(ws, "Formato de autenticação inválido.")
            return

        if not isinstance(data, dict) or data.get("type") != "auth" or not isinstance(data.get("token"), str):
            await reject_websocket(ws, "Formato de autenticação inválido.")
            return
        token = data["token"]

    # Compara em bytes para aceitar qualquer caractere (compare_digest com str
    # falha se houver caracteres fora do ASCII) e mantém a comparação em tempo constante.
    try:
        token_bytes = token.encode("utf-8")
    except UnicodeEncodeError:
        await reject_websocket(ws, "Formato de autenticação inválido.")
        return
    if not secrets.compare_digest(token_bytes, PANEL_TOKEN.encode("utf-8")):
        await reject_websocket(ws, "Código do painel inválido. Confira o código configurado no servidor (PANEL_TOKEN).")
        return

    clients.add(ws)
    try:
        await ws.send_json({
            "type": "connected",
            "voice": VOICE,
            "username": TIKTOK_USERNAME,
            "tiktok_connected": tiktok_state["connected"],
            "tiktok_message": tiktok_state["message"],
            "version": APP_VERSION,
        })

        while True:
            message = await ws.receive()
            if message.get("type") == "websocket.disconnect":
                break
            if message.get("text") == "ping":
                await ws.send_json({"type": "pong"})
            # "ready" e outras mensagens do painel são apenas confirmações.
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.debug("Conexão do painel encerrada com erro", exc_info=True)
    finally:
        clients.discard(ws)
