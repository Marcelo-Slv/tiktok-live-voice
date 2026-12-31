# TikTok LIVE Voice Panel — protótipo v6

## O que faz
- Captura comentários públicos da LIVE pelo TikTokLive (integração não oficial).
- Mostra os comentários no painel web assim que chegam.
- Gera áudio automaticamente com Edge TTS usando uma voz feminina brasileira.
- Envia o áudio ao segundo celular pelo WebSocket; o painel toca os áudios em fila, um de cada vez.
- Mantém um campo manual para copiar o comentário e colar no site da ElevenLabs.

## Como funciona
1. O TikTok LIVE recebe um comentário.
2. O servidor Python (Render) recebe o comentário pelo TikTokLive.
3. O servidor gera o áudio com Edge TTS.
4. O áudio (Base64) vai para o painel pelo WebSocket `/ws`.
5. O segundo celular toca o áudio no alto-falante; o microfone do celular principal captura o som para a LIVE.

O painel consegue conectar ao servidor **mesmo com a conta fora do ar**. Nesse caso ele mostra
`TikTok: A conta @... não está ao vivo no momento...` e o servidor verifica a cada 30 segundos se a
LIVE começou. Quando a conta entra ao vivo, a conexão é feita automaticamente.

### LIVES muito movimentadas
Gerar a voz leva cerca de 1 segundo por comentário, mas tocar cada áudio leva de 3 a 5 segundos. Em uma
LIVE com muitos comentários por segundo, guardar tudo faria a voz ficar minutos atrasada. Por isso:

- No servidor, a fila de áudio guarda até `MAX_PENDING_COMMENTS` comentários pendentes (padrão: 10).
  Quando ela enche, o comentário mais antigo sai da fila e o mais novo entra.
- No painel, além do áudio que está tocando, ficam no máximo 2 áudios na fila. Quando chegam mais,
  os comentários comuns mais antigos são pulados; **respostas automáticas têm prioridade** e só são
  puladas se a fila estiver só com respostas automáticas.
- Mesmo quando um comentário é pulado no áudio, ele continua aparecendo no feed do painel e no campo
  do modo manual. Ao terminar a fila, o painel avisa quantos comentários antigos foram pulados.

## Arquivos
- `index.html` — painel web (HTML, CSS e JavaScript puro). Servido pelo GitHub Pages e também pelo Render em `/`.
- `main.py` — backend FastAPI + TikTokLive + Edge TTS + WebSocket.
- `requirements.txt` — dependências Python.
- `Procfile` — comando de início usado por alguns serviços de hospedagem.
- `README.md` — este arquivo.

## Configuração no Render
Variáveis de ambiente:

| Variável | Obrigatória | Exemplo / padrão | Para que serve |
| --- | --- | --- | --- |
| `PANEL_TOKEN` | **Sim** | um código longo e único | Código de acesso do painel. Sem ele o servidor **não inicia**. |
| `TIKTOK_USERNAME` | Não | `seu_usuario` (sem `@`) | Conta da LIVE que será monitorada. |
| `EDGE_TTS_VOICE` | Não | `pt-BR-FranciscaNeural` | Voz do Edge TTS. |
| `EDGE_TTS_RATE` | Não | `+0%` | Velocidade da fala. |
| `MAX_COMMENT_LENGTH` | Não | `250` | Tamanho máximo do comentário lido. |
| `TIKTOK_RETRY_SECONDS` | Não | `30` | Intervalo mínimo (10s) entre tentativas quando a conta está fora do ar. |
| `MAX_PENDING_COMMENTS` | Não | `10` | Comentários que podem esperar na fila de áudio (1 a 100). Quando enche, o mais antigo sai da fila. |

Build command:

```bash
pip install -r requirements.txt
```

Start command:

```bash
uvicorn main:app --host 0.0.0.0 --port $PORT
```

Depois de alterar variáveis de ambiente no Render, salve para o serviço ser reiniciado.

### Segurança do código do painel
- O código **não fica no código-fonte** nem no GitHub: só nas variáveis de ambiente do Render e no campo do painel.
- O painel **não coloca mais o código na URL**. Ele envia o código como primeira mensagem do WebSocket
  (`{"type":"auth","token":"..."}`), então o código não aparece nos logs do Render.
- Por compatibilidade, o servidor ainda aceita `/ws?token=...` (útil para testes manuais), mas esse formato
  pode aparecer em logs de acesso. Prefira o painel.
- Se o código do painel já foi compartilhado em prints, conversas ou logs, **troque-o**: gere um novo valor
  em `PANEL_TOKEN` no Render, salve, e use o novo valor no painel.
- Com `PANEL_TOKEN` vazio o servidor se recusa a iniciar (antes a autenticação era desligada sem aviso).

## Verificação rápida do servidor
- `GET /health` devolve algo como:

```json
{
  "status": "ok",
  "version": "6.0.0",
  "tiktok_username": "seu_usuario",
  "voice": "pt-BR-FranciscaNeural",
  "tiktok_connected": false,
  "tiktok_status": "A conta @seu_usuario não está ao vivo no momento. Verificando novamente a cada 30s…",
  "panel_clients": 0
}
```

- `version` permite confirmar se o Render já está rodando a versão nova do código.
- `tiktok_connected` e `tiktok_status` mostram se o backend está conectado à LIVE.
- `panel_clients` mostra quantos painéis estão conectados naquele momento.

## Publicar o painel no GitHub Pages
1. O arquivo `index.html` está na raiz do projeto para o GitHub Pages abrir o painel diretamente.
2. No repositório, abra **Settings → Pages**.
3. Em **Build and deployment**, selecione **Deploy from a branch**.
4. Escolha a branch `main` e a pasta `/(root)` e salve.
5. Aguarde a publicação. O endereço será `https://SEU-USUARIO.github.io/tiktok-live-voice/`.

Depois de atualizar o `index.html`, o GitHub Pages pode levar alguns minutos para mostrar a versão nova.
Se o celular teimar em mostrar a versão antiga, recarregue a página forçando atualização (ou feche e abra a aba de novo).

## Conectar o painel ao servidor
O GitHub Pages hospeda apenas a interface estática. Ele não executa `main.py`.

1. Abra o painel no segundo celular.
2. Confira o campo **Endereço do servidor Python**: ele já vem preenchido com `https://tiktok-live-voice-1.onrender.com`.
   Se o seu serviço tiver outro endereço, troque por ele (deve começar com `https://`).
3. Digite o **Código do painel** (o mesmo `PANEL_TOKEN` do Render).
4. Toque em **Conectar e ativar áudio**. O toque é necessário para o iPhone liberar o som.
5. O status deve mudar para `Conectado — voz ... • conta @...`.
   - Se o servidor gratuito do Render estiver dormindo, a primeira conexão pode levar até 1 minuto.
   - A linha `TikTok: ...` mostra se a conta já está ao vivo. Se ainda não estiver, é só começar a LIVE:
     o servidor detecta sozinho em até ~30 segundos.
6. Deixe a página aberta, o volume alto e o modo silencioso desligado no segundo celular.

## Mensagens de status do painel
- `Conectado — voz ... • conta @...` — WebSocket e autenticação funcionando.
- `Código do painel inválido...` — o código digitado não é igual ao `PANEL_TOKEN` do Render.
- `Não foi possível conectar ao servidor...` — endereço errado, sem internet ou servidor dormindo/fora do ar.
- `Conexão encerrada (código ...)` — a conexão caiu depois de aberta; toque em conectar novamente.
- `TikTok: A conta @... não está ao vivo...` — servidor conectado, aguardando a LIVE começar.
- `TikTok: Conectado à LIVE de @...` — comentários serão recebidos.
- `Falando: “...”` / `Resposta automática: “...”` — áudio sendo tocado no momento.
- `Comentário recebido, mas não foi possível tocar o áudio...` — o comentário apareceu no feed, mas o
  navegador não conseguiu decodificar/tocar o áudio (veja "Problemas comuns").

## Trocar a voz
Voz padrão: `pt-BR-FranciscaNeural`.
Outra opção para testar: `pt-BR-ThalitaNeural`.
Altere `EDGE_TTS_VOICE` nas variáveis de ambiente e salve para reiniciar o serviço.

## Resposta automática para "posso perguntar?"
O sistema reconhece comentários como:
- "posso perguntar?"
- "posso fazer uma pergunta?"
- "posso te perguntar?"
- "posso te fazer uma pergunta?"

Quando reconhece uma dessas frases, em vez de apenas ler o comentário, a voz responde:
**"Ah, pode perguntar! Fica à vontade."**

A detecção ignora diferenças entre maiúsculas/minúsculas, acentos e pontuação. Os demais comentários
continuam sendo narrados normalmente, no formato `Username comentou: [comentário]`. Para alterar a
resposta ou as frases reconhecidas, edite `automatic_reply` em `main.py`.

## Problemas comuns
- **O painel não sai de "Desconectado" e nada aparece nos logs do Render**: confirme se o `index.html`
  novo foi publicado (o antigo tinha um erro de JavaScript que impedia o botão de funcionar).
- **"Código do painel inválido"**: o valor digitado no painel é diferente do `PANEL_TOKEN` do Render.
  Copie de novo, sem espaços extras. Se você trocou o token no Render, aguarde o serviço reiniciar.
- **"Não foi possível conectar ao servidor"**: confira se o endereço começa com `https://` (pode colar
  com ou sem `/` no final), se o celular tem internet e se o serviço do Render está "Live". Se estava
  dormindo, aguarde e tente de novo.
- **Conecta, mas nenhum comentário chega**: veja a linha `TikTok:` no painel e o `/health`
  (`tiktok_connected`). Se a conta não estiver ao vivo, o servidor continua tentando a cada 30s.
  Se aparecer `TikTok indisponível (...)`, o TikTok pode estar bloqueando temporariamente as consultas;
  aguarde e verifique os logs do Render.
- **Comentário aparece no feed, mas o áudio não toca**: toque em conectar novamente (o toque libera o
  áudio no iPhone), verifique o volume, desligue o modo silencioso e mantenha a página aberta.
  Se a mensagem citar "não pôde ser decodificado", o áudio gerado veio vazio/corrompido; tente de novo.
- **Alguns comentários aparecem no feed mas não são lidos em voz alta**: em LIVES muito movimentadas
  o sistema pula os comentários comuns mais antigos para acompanhar o chat (veja "LIVES muito
  movimentadas"). O painel avisa no fim da fila quantos foram pulados.
- **Áudios atrasados**: o painel toca um comentário por vez, na ordem em que chegaram, com no máximo
  2 áudios esperando além do que está tocando. Se a voz ficar muito atrás do chat, reduza
  `MAX_PENDING_COMMENTS` no Render (por exemplo, para 5) ou acelere a voz com `EDGE_TTS_RATE=+15%`.
- **No iPhone o som para quando a tela bloqueia**: mantenha a tela ligada (Ajustes → Tela e Brilho →
  Bloqueio Automático → Nunca) e o painel em primeiro plano.

## Limitações importantes
- TikTokLive é não oficial e pode parar de funcionar quando o TikTok mudar seus sistemas.
- Edge TTS também usa uma interface não oficial; disponibilidade, limites e políticas podem mudar. Não há garantia de uso ilimitado.
- Hospedagem gratuita pode dormir, limitar conexões ou não manter WebSockets. O painel envia um `ping`
  a cada 25 segundos para ajudar a manter a conexão viva, mas se o serviço dormir será preciso tocar em conectar novamente.
- Fora do ar, o servidor consulta o TikTok a cada 30 segundos; intervalos muito curtos podem gerar bloqueios temporários.
- Este é um protótipo: teste com uma LIVE privada/de teste antes de depender dele.
- Não coloque chaves ou senhas no código nem no GitHub. Use variáveis de ambiente.

## Rodar localmente (opcional, para testes)
No PowerShell, com Python 3.11+:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PANEL_TOKEN = "um-codigo-de-teste"
$env:TIKTOK_USERNAME = "seu_usuario"
uvicorn main:app --host 127.0.0.1 --port 8000
```

Abra `http://127.0.0.1:8000/` no computador, use `http://127.0.0.1:8000` como endereço do servidor e o
código de teste. Para testar sem TikTok, use `$env:TIKTOK_USERNAME = " "` (um espaço; no PowerShell não
dá para deixar a variável vazia): o painel conecta e mostra que a leitura de comentários está desativada.
