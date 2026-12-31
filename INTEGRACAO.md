# Integração — TikTok LIVE Voice com outro projeto (pêndulo, placares, IA)

Este backend já está pronto para ser consumido por outro projeto seu. Veja abaixo as formas de se conectar.

## 1. WebSocket (tempo real) — `ws://.../ws`

O painel já usa isso. Teu projeto pode se conectar da mesma forma:

1. Abre `ws://<servidor>/ws` (sem token na URL)
2. Envia como primeira mensagem: `{"type":"auth","token":"<PANEL_TOKEN>"}`
3. Aguarda `{"type":"connected", ...}`
4. Depois recebe em tempo real:
   - `{"type":"new_comment", "comment":{"id","username","text"}}` — comentário novo da LIVE
   - `{"type":"comment_audio", "comment":{...}, "spoken_text": "...", "auto_reply": true/false, "audio_file": "X.mp3", "audio_url": "/audios/X.mp3"}` — áudio gerado
   - `{"type":"tiktok_status", "connected": true/false, "message": "..."}` — status da LIVE

Exemplo rápido em Python:

```python
import asyncio, json, websockets

async def main():
    async with websockets.connect("ws://seu-servidor.onrender.com/ws") as ws:
        await ws.send(json.dumps({"type":"auth","token":"SEU_PANEL_TOKEN"}))
        print(await ws.recv())  # connected
        async for msg in ws:
            data = json.loads(msg)
            print(data["type"], data)

asyncio.run(main())
```

## 2. REST — áudios gerados

### Listar todos os MP3s
```
GET /audios
```
Resposta:
```json
{"audios": ["abc-1.mp3", "abc-2.mp3"], "count": 2, "url_base": "/audios/"}
```

### Baixar/tocar um MP3 específico
```
GET /audios/<arquivo>.mp3
```
Retorna o arquivo binário `audio/mpeg`. Exemplo de uso no navegador:
```html
<audio src="https://seu-servidor.onrender.com/audios/abc-1.mp3" controls></audio>
```

## 3. Saúde do servidor
```
GET /health
```
Resposta com `version`, `tiktok_connected`, `tiktok_status`, `panel_clients`.

## 4. Áudio direto na LIVE do TikTok

⚠️ **Não existe API pública do TikTok que permita injetar áudio dentro de uma LIVE ao vivo via código.** O TikTokLive (biblioteca Python) apenas LÊ comentários, não escreve nem manda áudio para a LIVE.

Para os espectadores ouvirem o áudio gerado neste sistema dentro da LIVE, use **OBS Studio** (grátis):
1. Instala o OBS Studio
2. Configura transmissão no TikTok Live
3. No OBS, ativa **Desktop Audio** (áudio do computador)
4. Abre o painel TikTok LIVE Voice no navegador
5. Quando o painel falar um comentário, o OBS captura esse som e joga na LIVE
6. Os espectadores ouvem direto na LIVE

Alternativa: use o **TikTok Live Studio** (programa oficial) para transmitir pelo computador com áudio do sistema.

## Variáveis de ambiente importantes

| Variável | Padrão | Descrição |
|----------|--------|-----------|
| `PANEL_TOKEN` | (obrigatório) | Código de acesso do painel |
| `TIKTOK_USERNAME` | `estrela2027` | Conta do TikTok para ler comentários |
| `EDGE_TTS_VOICE` | `pt-BR-FranciscaNeural` | Voz do Edge TTS |
| `TIKTOK_RETRY_SECONDS` | `30` | Intervalo de reconexão ao TikTok |
| `MAX_PENDING_COMMENTS` | `10` | Tamanho da fila de áudio |

## Exemplo: reproduzir áudio assim que chega via WebSocket

```javascript
const ws = new WebSocket("wss://seu-servidor.onrender.com/ws");
ws.onopen = () => ws.send(JSON.stringify({type:"auth", token:"SEU_TOKEN"}));
ws.onmessage = (e) => {
  const d = JSON.parse(e.data);
  if (d.type === "comment_audio" && d.audio_url) {
    const audio = new Audio(d.audio_url);
    audio.play();
  }
};
```

---

Arquivo gerado automaticamente pelo sistema TikTok LIVE Voice v6.0.0.