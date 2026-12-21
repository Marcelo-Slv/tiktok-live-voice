# TikTok LIVE Voice Panel — protótipo v5

## O que faz
- Captura comentários públicos da LIVE pelo TikTokLive (integração não oficial).
- Mostra os comentários no painel web.
- Gera áudio automaticamente com Edge TTS usando uma voz feminina brasileira.
- Envia o áudio ao segundo celular pelo WebSocket.
- Mantém um campo manual para copiar o comentário e colar no site da ElevenLabs.

## Configuração
1. Crie um serviço Python em um host que aceite WebSockets e processos persistentes.
2. Envie estes arquivos ao repositório.
3. Configure as variáveis de ambiente:
   - `TIKTOK_USERNAME=estrela2027`
   - `PANEL_TOKEN`: crie um código longo e único.
   - `EDGE_TTS_VOICE=pt-BR-FranciscaNeural`
4. Instale `requirements.txt` e inicie com `uvicorn main:app --host 0.0.0.0 --port $PORT`.
5. Abra o endereço HTTPS no segundo celular, informe o código e toque em **Conectar e ativar áudio**.

## Trocar a voz
Voz padrão: `pt-BR-FranciscaNeural`.
Outra opção para testar: `pt-BR-ThalitaNeural`.
Altere `EDGE_TTS_VOICE` nas variáveis de ambiente.

## Limitações importantes
- TikTokLive é não oficial e pode parar de funcionar quando o TikTok mudar seus sistemas.
- Edge TTS também usa uma interface não oficial; disponibilidade, limites e políticas podem mudar. Não há garantia de uso ilimitado.
- Hospedagem gratuita pode dormir, limitar conexões ou não manter WebSockets.
- No iPhone, o áudio precisa ser ativado com um toque e a página deve permanecer aberta.
- Este é um protótipo: teste com uma LIVE privada/de teste antes de depender dele.
- Não coloque chaves ou senhas no código nem no GitHub. Use variáveis de ambiente.


## Resposta automática para "posso perguntar?"
A versão 4 reconhece comentários como:
- "posso perguntar?"
- "posso fazer uma pergunta?"
- "posso te perguntar?"
- "posso te fazer uma pergunta?"

Quando reconhece uma dessas frases, em vez de apenas ler o comentário, a voz responde:
**"Ah, pode perguntar! Fica à vontade."**

A detecção ignora diferenças entre maiúsculas/minúsculas, acentos e pontuação. Os demais comentários continuam sendo narrados normalmente. Para alterar a resposta, edite a função `automatic_reply` em `main.py`.


## Publicar o painel no GitHub Pages
1. O arquivo `index.html` está na raiz do projeto para o GitHub Pages abrir o painel diretamente.
2. No repositório, abra **Settings → Pages**.
3. Em **Build and deployment**, selecione **Deploy from a branch**.
4. Escolha a branch `main` e a pasta `/(root)` e salve.
5. Aguarde a publicação. O endereço será `https://SEU-USUARIO.github.io/tiktok-live-voice/`.

## Conectar o painel ao servidor
O GitHub Pages hospeda apenas a interface estática. Ele não executa `main.py`.
Depois de hospedar o servidor Python em um serviço compatível com WebSocket (por exemplo, Render), abra o painel e informe o endereço HTTPS desse serviço no campo **Endereço do servidor Python**, além do `PANEL_TOKEN`.
