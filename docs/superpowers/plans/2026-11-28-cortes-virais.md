# Cortes Virais Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ferramenta local (Mac Intel) onde o dono cola um link e recebe cortes verticais virais com gancho em texto, legenda animada e texto do post pronto.

**Architecture:** Pacote Python `cortes/` com um pipeline em etapas (baixar → transcrever → sinais → escolher → traduzir → renderizar → entregar), cada etapa um módulo com entrada/saída em dataclasses e cache em disco por trabalho. Uma página FastAPI em `localhost:8765` cria trabalhos, mostra andamento e permite ajustes por corte. A lógica de layout/legenda é portada da skill cortes-de-live (`$SKILL/ferramentas/cortar.py`, `ouvir.py`).

**Tech Stack:** Python 3.11+, yt-dlp, ffmpeg/ffprobe, httpx (Groq), anthropic SDK, Pillow, OpenCV + modelo de rosto (como em cortes-de-live), numpy, FastAPI + uvicorn, pytest.

**Spec:** `docs/design.md`

`$SKILL` = `/root/.claude/skills/synced/f2267fdf-9b3e-4666-b6ad-9751c0db6e7c_b6532f03-b7ad-4121-87da-c662da9a43de/cortes-de-live`

## Global Constraints

- Áudio do corte = sempre o original. Nenhuma voz sintética, nenhum serviço de TTS.
- Saída 1080×1920, H.264 + AAC; duração do corte 15–60 s, alvo 20–45 s.
- Gancho na tela: ≤7 palavras, MAIÚSCULAS, ≤1 emoji, de 0 a 3,0 s no topo; só fatos ditos no trecho; não entrega o final.
- Título ≤45 caracteres. Post ≤300 caracteres + 4–6 hashtags + linha `🎥 @<canal original>`.
- Área segura: nada de texto nos 12% de baixo nem nos 10% da direita.
- Transcrição: Groq `whisper-large-v3-turbo`, `response_format=verbose_json`, `timestamp_granularities[]=word`; pedaços de ≤20 min; OpenAI `whisper-1` como alternativa por configuração.
- IA de escolha/texto: Anthropic, modelo configurável, padrão `claude-sonnet-5-5`.
- Língua de saída por trabalho, padrão `pt`. Origem ≠ saída → legenda por frase (traduzida); origem = saída → legenda palavra por palavra.
- Nota 0–100 pela tabela de `$SKILL/referencias/como-escolher.md`; só entra nota ≥60; IA instruída a ser dura.
- Chaves em `~/.cortes-virais/config.toml`; nunca no código nem nos logs.
- Arquivos de um trabalho em `~/CortesVirais/<id-do-video>/`. Nunca sobrescrever um corte já entregue: versão nova = sufixo `-v2`, `-v3`.
- Interface e mensagens de erro em português.

## Review Focus

1. Link de playlist, canal ou site não suportado → erro claro em português na página, sem travar a fila.
2. Live ainda ao vivo ou sem replay → recusa com "a live ainda não terminou / sem replay".
3. Vídeo sem fala útil (música, gameplay calado) → zero cortes com a mensagem "nenhum momento passou de 60", não um erro.
4. Live de 8 h+ → transcrição em pedaços com deslocamento certo; a página mostra o custo estimado antes de começar.
5. Título/gancho com acento, emoji ou `/` → nome de arquivo limpo e texto renderizado sem quadradinho (emoji sem fonte → removido).

---

### Task 1: Esqueleto, configuração e tipos

**Files:**
- Create: `pyproject.toml`, `cortes/__init__.py`, `cortes/config.py`, `cortes/tipos.py`
- Test: `tests/test_config.py`, `tests/test_tipos.py`

**Interfaces:**
- Produces:
  - `@dataclass Config(groq_key: str|None, openai_key: str|None, anthropic_key: str, modelo: str = "claude-sonnet-5-5", transcritor: Literal["groq","openai"]="groq", pasta_saida: Path = ~/CortesVirais)`
  - `carregar_config(caminho: Path|None=None) -> Config` — levanta `ErroConfig(msg_pt)` se faltar chave do transcritor escolhido ou da Anthropic.
  - `tipos.py`: `Palavra(texto, ini, fim)`, `Segmento(texto, ini, fim, palavras: list[Palavra])`, `Transcricao(lingua: str, segmentos: list[Segmento])` com `palavras() -> list[Palavra]` e `to_json/from_json`; `Pico(t: float, tipo: Literal["volume","chat"], valor: float)`; `Momento(n, ini, fim, nota, motivo, titulo, gancho, post, hashtags: list[str], layout: Literal["auto","camera","cheia","centro"]="auto", camera: tuple[int,int,int,int]|None=None)` com `to_json/from_json`.
  - `nome_de_arquivo(texto: str) -> str` (sem acento, sem `/`, ≤60 chars, minúsculas com hífen).

- [ ] **Step 1:** Init git em `/home/user/cortes-virais`, `pyproject.toml` com as dependências do Tech Stack + `pytest`.
- [ ] **Step 2: testes**
  - `test_falta_chave_anthropic`: toml só com `groq_key` → `ErroConfig` cuja mensagem contém `"anthropic"`.
  - `test_padroes`: toml com `groq_key` e `anthropic_key` → `modelo == "claude-sonnet-5-5"`, `transcritor == "groq"`.
  - `test_transcricao_ida_e_volta`: `Transcricao.from_json(t.to_json()) == t`.
  - `test_nome_de_arquivo`: `nome_de_arquivo("Ele NÃO esperava/isso 😳") == "ele-nao-esperava-isso"`.
- [ ] **Step 3:** Rodar `pytest tests -v` → FAIL. Implementar. Rodar → PASS.
- [ ] **Step 4:** Commit `feat: esqueleto, config e tipos`.

### Task 2: Baixar (info, áudio, chat, trecho)

**Files:**
- Create: `cortes/baixar.py`
- Test: `tests/test_baixar.py`

**Interfaces:**
- Consumes: `Config`.
- Produces:
  - `baixar_info(link: str, pasta: Path, cookies: str|None=None) -> dict` — grava `info.json`; levanta `ErroDownload(msg_pt)` para: playlist/canal (`_type == "playlist"`), `is_live == True` ("a live ainda não terminou"), site não suportado, login/idade ("abra o navegador logado e escolha cookies").
  - `baixar_audio(info, pasta, cookies=None) -> Path` (m4a/opus, só áudio).
  - `baixar_chat(info, pasta, cookies=None) -> list[float]` (segundos de cada mensagem; `[]` sem replay).
  - `baixar_trecho(info, pasta, n: int, ini: float, fim: float, cookies=None) -> Path` (vídeo do trecho com 2 s de folga em cada lado, reaproveita se já existe).
- Portar de `$SKILL/ferramentas/ouvir.py` (`baixar_info`, `baixar_audio`, `baixar_chat`, `tempos_do_chat`) e `cortar.py:baixar_trecho`; chamar yt-dlp como módulo via subprocess.

- [ ] **Step 1: testes** (monkeypatch do runner de subprocess devolvendo JSON fixo):
  - `test_playlist_recusada`: info com `_type: "playlist"` → `ErroDownload`, mensagem contém `"playlist"`.
  - `test_ao_vivo_recusado`: `is_live: True` → mensagem contém `"ainda não terminou"`.
  - `test_login`: stderr com `"Sign in to confirm"` → mensagem contém `"cookies"`.
  - `test_chat_sem_replay`: runner sem arquivo de chat → `[]`.
  - `test_trecho_reaproveitado`: arquivo do trecho já existe → runner não é chamado.
- [ ] **Step 2:** FAIL → implementar → PASS.
- [ ] **Step 3:** Commit `feat: download via yt-dlp`.

### Task 3: Transcrever (Groq / OpenAI)

**Files:**
- Create: `cortes/transcrever.py`
- Test: `tests/test_transcrever.py`

**Interfaces:**
- Consumes: `Config`, `Transcricao`, `Segmento`, `Palavra`.
- Produces:
  - `partir_audio(audio: Path, pasta: Path, max_min: int = 20) -> list[tuple[Path, float]]` — ffmpeg para FLAC 16 kHz mono; devolve (arquivo, deslocamento_s).
  - `transcrever(audio: Path, pasta: Path, cfg: Config, lingua: str|None=None, progresso: Callable[[float], None]=lambda p: None) -> Transcricao` — cache em `pasta/transcricao.json`; soma o deslocamento em todos os tempos; repete até 4× com espera exponencial em 429/5xx; atribui palavras aos segmentos por tempo.
  - `estimar_custo(duracao_s: float, cfg) -> float` em US$ (Groq 0,04/h; OpenAI 0,006/min).
- Pedaço de 20 min em FLAC 16 kHz mono fica abaixo de 25 MB; se passar, partir em 10 min.

- [ ] **Step 1: testes** (httpx mockado com `respx` ou transporte falso):
  - `test_deslocamento`: dois pedaços, segundo com palavra em 1,0 s e deslocamento 1200 → palavra final com `ini == 1201.0`.
  - `test_repete_429`: primeiro 429, depois 200 → resultado ok, 2 chamadas.
  - `test_cache`: `transcricao.json` existe → nenhuma chamada HTTP.
  - `test_partir_audio`: áudio sintético de 50 min (`ffmpeg -f lavfi sine`) → 3 pedaços, deslocamentos `[0, 1200, 2400]`.
  - `test_custo`: `estimar_custo(4*3600, groq) == pytest.approx(0.16)`.
- [ ] **Step 2:** FAIL → implementar → PASS.
- [ ] **Step 3:** Commit `feat: transcrição por API com pedaços`.

### Task 4: Sinais e janelas

**Files:**
- Create: `cortes/sinais.py`, `cortes/janelas.py`
- Test: `tests/test_sinais.py`, `tests/test_janelas.py`

**Interfaces:**
- Consumes: `Transcricao`, `Pico`.
- Produces:
  - `picos_de_volume(audio: Path) -> list[Pico]` (valor = dB acima da mediana móvel; porta `volume_por_segundo`, `mediana_que_anda`, `juntar` de `ouvir.py`).
  - `picos_de_chat(tempos: list[float]) -> list[Pico]` (valor = múltiplo da taxa normal).
  - `montar_janelas(t: Transcricao, picos: list[Pico], minutos: int = 12) -> list[str]` — texto com `[hh:mm:ss]` por frase e marcas `ALTO+9dB` / `CHAT x3.1` no mesmo formato da skill.
- [ ] **Step 1: testes**
  - `test_pico_volume`: áudio sintético com 5 s de seno a −30 dB e 1 s a −10 dB em t=3 → um `Pico` volume perto de t=3 com `valor >= 15`.
  - `test_chat_vazio`: `picos_de_chat([]) == []`.
  - `test_janelas`: transcrição de 30 min → 3 janelas; frase em t=65 com pico de volume em t=66 aparece como `[00:01:05] ... ALTO+`.
- [ ] **Step 2:** FAIL → implementar → PASS.
- [ ] **Step 3:** Commit `feat: sinais de volume/chat e janelas`.

### Task 5: Escolher momentos e escrever gancho/título/post (Claude)

**Files:**
- Create: `cortes/escolher.py`, `cortes/prompts/escolher.md`
- Test: `tests/test_escolher.py`

**Interfaces:**
- Consumes: `Config`, `Transcricao`, janelas, `Momento`, `info.json` (nome do canal e título do vídeo).
- Produces:
  - `escolher(janelas: list[str], t: Transcricao, info: dict, cfg: Config, lingua_saida: str, quantos: int, cliente=None) -> tuple[list[Momento], list[Momento]]` → (mantidos, quase).
  - `ajustar_bordas(m: Momento, t: Transcricao) -> Momento` — início no começo da frase que contém `m.ini`, fim no fim da frase que contém `m.fim`; reforça 15–60 s.
  - `validar_textos(m: Momento) -> list[str]` — lista de problemas (gancho >7 palavras, >1 emoji, título >45, post >300, hashtags fora de 4–6).
- O prompt em `prompts/escolher.md` copia as regras de `$SKILL/referencias/como-escolher.md` (o que vira corte, as quatro perguntas, tamanho, tabela da nota, "seja duro") + as regras de gancho e post das Global Constraints + "escreva gancho/título/post em {lingua_saida}" + "só o que é dito no trecho". Uma chamada por janela, saída via tool use com esquema JSON dos campos de `Momento`. Depois: juntar candidatos, descartar nota <60, remover sobreposições (fica o de maior nota), `ajustar_bordas`, ordenar por nota; os `quantos` primeiros são mantidos, os demais vão para "quase". Se `validar_textos` acusar problema, uma chamada de correção para aquele momento; se persistir, cortar o texto no limite.
- Antes de implementar, carregar a skill `claude-api` para a forma atual de tool use.

- [ ] **Step 1: testes** (cliente falso que devolve respostas fixas):
  - `test_descarta_abaixo_60`: candidatos com nota 59 e 80 → só o de 80.
  - `test_sobreposicao`: dois candidatos sobrepostos (70 e 85) → fica o de 85.
  - `test_bordas`: `ini` no meio de uma frase iniciada em 100,2 → `ini == 100.2`.
  - `test_duracao_limite`: candidato de 90 s → fim recuado para ≤60 s numa borda de frase.
  - `test_gancho_longo_corrigido`: primeira resposta com gancho de 10 palavras, correção com 6 → gancho final com 6 palavras.
  - `test_nada_bom`: todas as notas <60 → `([], [])`.
  - `test_lingua_no_prompt`: `lingua_saida="pt"` com transcrição `en` → o texto enviado contém a instrução de escrever em português.
- [ ] **Step 2:** FAIL → implementar → PASS.
- [ ] **Step 3:** Commit `feat: escolha de momentos e textos pela IA`.

### Task 6: Legendas (palavra a palavra ou frase traduzida)

**Files:**
- Create: `cortes/legendas.py`
- Test: `tests/test_legendas.py`

**Interfaces:**
- Consumes: `Transcricao`, `Momento`, `Config`.
- Produces:
  - `@dataclass Bloco(texto: str, ini: float, fim: float, palavras: list[Palavra]|None)` — `palavras` presente → destaque palavra a palavra; `None` → frase inteira.
  - `blocos_do_corte(m: Momento, t: Transcricao, lingua_saida: str, cfg: Config, palavras_por_bloco: int = 3, cliente=None) -> list[Bloco]` — tempos relativos ao início do corte. Mesma língua: grupos de `palavras_por_bloco` (porta `grupos_de_legenda` e `juntar_numeros`). Língua diferente: uma chamada ao Claude traduz os segmentos do trecho mantendo a contagem; cada segmento vira um bloco com os tempos do original, partido em ≤2 linhas de ≤32 caracteres.
- [ ] **Step 1: testes**
  - `test_mesma_lingua`: 7 palavras, 3 por bloco → 3 blocos, `blocos[0].palavras` com 3 itens, tempos começando em `palavra.ini - m.ini`.
  - `test_traduzido`: transcrição `en` com 2 segmentos, cliente falso devolve 2 traduções → 2 blocos com `palavras is None` e os tempos dos segmentos.
  - `test_traducao_contagem_errada`: tradução devolve 1 item para 2 segmentos → nova tentativa; persistindo, `ErroTraducao`.
- [ ] **Step 2:** FAIL → implementar → PASS.
- [ ] **Step 3:** Commit `feat: blocos de legenda com tradução`.

### Task 7: Renderizar o corte vertical

**Files:**
- Create: `cortes/render/layout.py`, `cortes/render/textos.py`, `cortes/render/montar.py`, `cortes/assets/` (fonte e modelo de rosto, como o `preparar.py` da skill baixa)
- Test: `tests/test_render.py`

**Interfaces:**
- Consumes: `Momento`, `Bloco`, trecho de vídeo da Task 2.
- Produces:
  - `planos(trecho: Path, t0: float, dur: float, layout: str, camera: tuple|None) -> list[Plano]` — porta `Rostos`, `amostrar`, `rosto_parado`, `caixa_da_camera`, `planos`, `recortes` de `cortar.py`.
  - `imagem_do_gancho(texto: str, estilo: Estilo) -> RGBA`, `imagem_do_titulo(...)`, `imagem_da_legenda(bloco, ativo: int|None, estilo)` — portar de `cortar.py`; emoji com a fonte Apple Color Emoji se existir; se não existir, remover o emoji.
  - `@dataclass Estilo(cor_destaque="#FFD60A", tamanho_legenda=92, palavras_por_bloco=3, altura_legenda=0.68, maiusculas=True)` + carregamento de `estilo.json`.
  - `montar(trecho, t0, dur, planos, blocos, momento, estilo, saida: Path, folha: Path) -> None` — se `momento.gancho == ""` (gancho desligado no trabalho), o título aparece desde 0 s; senão gancho no topo de 0 a 3,0 s (entrada com escala 0,8→1,0 em 0,2 s), depois o título fixo; legenda por bloco; tudo fora da área segura (12% de baixo, 10% da direita); codificador `h264_videotoolbox` se o ffmpeg tiver, senão `libx264 -preset veryfast`; grava a folha de conferência com 6 quadros.
- [ ] **Step 1: testes** (vídeo sintético `ffmpeg -f lavfi testsrc=size=1920x1080:duration=8` + `sine`):
  - `test_saida_vertical`: ffprobe do resultado → `1080x1920`, duração ≈ dur ±0,15 s, tem faixa de áudio.
  - `test_audio_original`: o RMS do áudio de saída fica perto do RMS do trecho original (sem outra faixa misturada).
  - `test_area_segura`: `imagem_da_legenda` colada na posição final → caixa com `y_max <= 0.88*1920` e `x_max <= 0.90*1080`.
  - `test_emoji_sem_fonte`: sem a fonte de emoji → `imagem_do_gancho("UAU 😳")` não levanta erro, e o texto desenhado é `"UAU"`.
  - `test_layout_forcado`: `layout="centro"` → um plano só, do tipo centro.
- [ ] **Step 2:** FAIL → implementar → PASS.
- [ ] **Step 3:** Commit `feat: render vertical com gancho, título e legenda`.

### Task 8: Trabalho (orquestração, entrega, versões, regerar um corte)

**Files:**
- Create: `cortes/trabalho.py`, `cortes/post.py`
- Test: `tests/test_trabalho.py`, `tests/test_post.py`

**Interfaces:**
- Consumes: tudo acima.
- Produces:
  - `@dataclass Trabalho(id, link, quantos=3, lingua_saida="pt", gancho=True, estado: Literal["fila","baixando","transcrevendo","escolhendo","cortando","pronto","erro"], progresso: float, mensagem: str, pasta: Path)` persistido em `pasta/trabalho.json`.
  - `rodar(tr: Trabalho, cfg: Config, avisar: Callable[[Trabalho], None]) -> None` — etapas na ordem; com `tr.gancho == False`, zera `Momento.gancho` antes de renderizar; cada uma reaproveita o cache; qualquer `ErroDownload`/`ErroConfig`/`ErroTraducao` → `estado="erro"`, `mensagem` em português, sem levantar exceção.
  - `regerar(tr: Trabalho, n: int, mudancas: dict, cfg) -> Path` — `mudancas` aceita `gancho, titulo, post, ini_delta, fim_delta, layout, camera`; grava `NN-titulo-vK.mp4` (nunca sobrescreve).
  - `texto_do_post(m: Momento, info: dict, link_com_tempo: str) -> str` — post + linha em branco + hashtags com `#` + linha em branco + `🎥 @<uploader>` + link com `?t=` / `&t=`.
  - Saída: `cortes/NN-<nome>.mp4`, `NN-<nome>.txt`, `NN-<nome>-conferir.jpg`, `momentos.json`, `quase.json`.
- [ ] **Step 1: testes** (etapas mockadas):
  - `test_fluxo_ok`: estados passam por `baixando → transcrevendo → escolhendo → cortando → pronto`, nessa ordem.
  - `test_erro_amigavel`: `baixar_info` levanta `ErroDownload("é uma playlist")` → `estado == "erro"` e mensagem igual.
  - `test_zero_momentos`: `escolher` devolve `([], [])` → `estado == "pronto"`, mensagem contém `"nenhum momento passou de 60"`.
  - `test_regerar_versao`: `01-x.mp4` já existe → `regerar` cria `01-x-v2.mp4`; uma segunda chamada cria `-v3`.
  - `test_post`: `texto_do_post` → ≤300 caracteres antes das hashtags, 4–6 hashtags, última linha com `@` e `t=`.
- [ ] **Step 2:** FAIL → implementar → PASS.
- [ ] **Step 3:** Commit `feat: orquestração de trabalhos e texto do post`.

### Task 9: Página local

**Files:**
- Create: `cortes/web/app.py`, `cortes/web/static/index.html`, `cortes/web/static/app.js`, `cortes/web/static/app.css`, `cortes/__main__.py`
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: `Trabalho`, `rodar`, `regerar`, `estimar_custo`, `carregar_config`.
- Produces (FastAPI, uma fila com um trabalho por vez numa thread):
  - `POST /api/trabalhos {link, quantos, lingua_saida, gancho}` → `{id}`.
  - `GET /api/trabalhos` e `GET /api/trabalhos/{id}` → estado, progresso, mensagem, momentos, quase.
  - `GET /api/estimar?link=` → `{duracao_s, custo_usd, canal, primeira_vez_do_canal: bool}`.
  - `POST /api/trabalhos/{id}/cortes/{n}` com `mudancas` → regera e devolve o novo arquivo.
  - `POST /api/trabalhos/{id}/quase/{k}` → promove um "quase" para corte e renderiza.
  - `GET /arquivos/...` → mp4/jpg/txt da pasta de saída.
  - `python -m cortes` sobe o uvicorn em `127.0.0.1:8765` e abre o navegador.
- A página: campo de link + quantos (padrão 3) + língua de saída (pt/en) + gancho on/off; antes de começar mostra duração, custo e, na primeira vez do canal, o aviso "veja se o canal permite cortes"; lista de trabalhos com barra de andamento; por corte: player, nota, motivo, gancho/título/post editáveis, botão "copiar post", ±2 s no início/fim, seletor de layout, caixa de câmera arrastável sobre `NN-quadro.jpg`, "regerar"; seção "quase entraram" com "gerar". Sem build de front (HTML + JS puro). Carregar a skill `frontend-design` antes de escrever o HTML/CSS.
- [ ] **Step 1: testes** (`TestClient`, `rodar` mockado):
  - `test_cria_trabalho`: POST → 200 com `id`; GET mostra `estado == "fila"` ou adiante.
  - `test_link_vazio`: POST com `link=""` → 422 com mensagem em português.
  - `test_fila_um_por_vez`: dois POSTs → o segundo fica `"fila"` até o primeiro terminar.
  - `test_regerar_endpoint`: POST de mudança → chama `regerar` com as mudanças, devolve um caminho com `-v2`.
  - `test_arquivos_fora_da_pasta`: `GET /arquivos/../../etc/passwd` → 404.
- [ ] **Step 2:** FAIL → implementar → PASS.
- [ ] **Step 3:** Rodar `python -m cortes`, abrir no Playwright, criar um trabalho com `rodar` falso, tirar um screenshot e conferir.
- [ ] **Step 4:** Commit `feat: página local`.

### Task 10: Instalador para Mac e teste de ponta a ponta

**Files:**
- Create: `instalar.command`, `Abrir Cortes Virais.command`, `LEIA-ME.md`, `config.exemplo.toml`
- Test: `tests/test_ponta_a_ponta.py` (marcado `@pytest.mark.real`, roda só com chaves)

- [ ] **Step 1:** `instalar.command`: confere/instala Homebrew, `brew install ffmpeg python@3.12`, cria o venv em `~/.cortes-virais/venv`, `pip install .`, baixa a fonte e o modelo de rosto para `~/.cortes-virais/assets`, copia `config.exemplo.toml` para `~/.cortes-virais/config.toml` se não existir e abre o arquivo para o dono colar as chaves. `Abrir Cortes Virais.command`: ativa o venv e roda `python -m cortes`.
- [ ] **Step 2:** `LEIA-ME.md` em português simples: instalar, onde pegar a chave do Groq e da Anthropic, como usar, custos esperados, o aviso sobre regras de corte dos canais.
- [ ] **Step 3:** `test_ponta_a_ponta`: um vídeo público curto (5–10 min, em pt) → `pronto`, pelo menos 1 mp4 de 1080×1920 e um `.txt` com hashtags. Um segundo vídeo em inglês com `lingua_saida="pt"` → legenda no modo frase.
- [ ] **Step 4:** Rodar com chaves reais, abrir os `-conferir.jpg` e conferir câmera, gancho, título e legenda.
- [ ] **Step 5:** Commit `feat: instalador para Mac e teste de ponta a ponta`.
