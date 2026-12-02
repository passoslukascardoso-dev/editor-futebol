# ⚽ Editor de Futebol

Editor de vídeos verticais (TikTok/Reels/Shorts) para clipes de **reação de futebol**:

- **Câmera da galera em cima** e **1 ou 2 jogos ao mesmo tempo** embaixo (cada jogo com o nome no canto)
- **Sincronização** da reação com o arquivo do jogo: pelo som da TV, pelo grito ("GOOOL") ou na mão
- **Legenda automática** palavra por palavra (Whisper), com palavrão censurado
- **IA de edição** em português: "coloca uma edição engraçada", "zoom forte na galera aqui com som de boom", "texto 'CHORA GREMISTA' no segundo 12", "replay em câmera lenta do gol"
- Receitas prontas: 😂 engraçada, 💀 vergonha, ⚽ gol, 🔥 hype, 🎬 dramática, 😱 susto, 😢 triste
- Tudo **local e grátis**: FFmpeg + faster-whisper + Ollama (qwen2.5:3b). Nenhuma API paga.

## Instalar em um PC novo (Windows 10/11)

1. Baixe este repositório (botão **Code → Download ZIP**, ou `git clone`) e extraia numa pasta.
2. Dê dois cliques em **`INSTALAR.bat`**. Ele instala sozinho:
   - Python 3.12, FFmpeg (build com libass) e Ollama, pelo `winget`
   - as bibliotecas do `requirements.txt`
   - o modelo de legenda Whisper *small* (~480 MB)
   - a IA local `qwen2.5:3b` (~1,9 GB)
3. Se o instalador pedir, feche e abra de novo (ou reinicie o PC) para o PATH atualizar.

Precisa de uns **4 GB livres** e internet só na instalação. Roda em CPU; não precisa de placa de vídeo.

## Usar

Dê dois cliques em **`INICIAR.bat`**. O navegador abre em <http://localhost:8767>.

1. **+ Novo corte**, depois arraste o vídeo da **câmera** e o do **jogo** (ou dos 2 jogos).
2. **Sincronizar:** ao mandar o jogo, ele tenta sozinho. Para conferir, pause a câmera no grito e o jogo no lance e clique em *Sincronizar nestes pontos*. Os botões ±0.1s fazem o ajuste fino.
3. **Enquadrar:** arraste na imagem para escolher a área. *Inteiro* mostra o campo todo, com fundo desfocado.
4. **Corte e legenda:** início/fim, título, *Gerar legendas* (corrija o que o Whisper errar).
5. **IA:** escreva o pedido ou clique numa receita. A lista de edições pode ser ajustada na mão.
6. **▶ Gerar prévia** e depois **⬇ Renderizar final**. O vídeo sai na pasta `PRONTOS\`, com um `.txt` de legenda e hashtags.

## Sons

Os efeitos da pasta `sfx\` (boom, apito, torcida, fracasso, coração...) são sintetizados pelo `sfx.py`. Coloque mais `.mp3`/`.wav` nessa pasta (ex.: `risada.mp3`) e peça pelo nome: *"coloca a risada aqui"*.

## Arquivos

| arquivo | o que é |
|---|---|
| `servidor.py` | servidor local: render no FFmpeg, legenda, sincronização, IA |
| `index.html` | a tela do editor |
| `sfx.py` | gera os efeitos sonoros |
| `INSTALAR.bat` / `INICIAR.bat` | instalar / abrir |
| `trabalho\` | projetos em andamento (criada sozinha, não vai pro git) |
