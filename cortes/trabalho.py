"""Um trabalho: do link aos cortes prontos, com estado, progresso, cache e versões.

Pasta do trabalho: `cfg.pasta_saida / <id do vídeo>`. O id do vídeo só é conhecido depois de `baixar_info`,
então o trabalho começa numa pasta provisória (`pasta_saida/_novos/<id do trabalho>`), que é apagada assim que a
pasta definitiva é conhecida; daí em diante `tr.pasta` aponta para a pasta do vídeo e `trabalho.json` fica lá.
Um segundo trabalho do mesmo vídeo cai na mesma pasta e reaproveita o que já foi feito (áudio, transcrição,
escolha com os mesmos parâmetros, cortes já renderizados). Se a escolha é refeita, o novo momentos.json é gravado
primeiro e só então os cortes entregues (com uma cópia do momentos.json antigo) vão para cortes/anteriores-<data>/;
o cache de trechos/legendas é limpo. Cada trechos/NN.mp4 tem ao lado trechos/NN.json com a faixa da live que ele
cobre (regravada a cada download); um trecho que não cobre o momento é baixado de novo. Cada legendas/NN.json tem
ao lado legendas/NN.params.json com o "palavras por vez" e a língua de saída com que foi feita; se mudarem, a
legenda é refeita. Um momento mexido no regerar fica marcado com `editado` em momentos.json e o "sem gancho" não
apaga mais o gancho dele; a entrada de um corte já entregue nunca é reescrita.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
import shutil
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Callable, Literal

import cv2

from cortes.baixar import ErroDownload, baixar_audio, baixar_chat, baixar_info, baixar_trecho
from cortes.baixar import MARGEM
from cortes.config import Config, ErroConfig, pasta_casa
from cortes.escolher import ErroEscolha, escolher, validar_textos
from cortes.janelas import montar_janelas
from cortes.legendas import Bloco, ErroTraducao, blocos_do_corte, traduz
from cortes.post import link_com_tempo, texto_do_post
from cortes.render.layout import planos
from cortes.render.montar import TrechoSemVideo, achar_t0, montar
from cortes.render.recursos import garantir_recursos
from cortes.render.textos import Estilo, carregar_estilo
from cortes.sinais import picos_de_chat, picos_de_volume
from cortes.tipos import Momento, Palavra, Transcricao, nome_de_arquivo
from cortes.transcrever import ErroTranscricao, transcrever

log = logging.getLogger(__name__)

Estado = Literal["fila", "baixando", "transcrevendo", "escolhendo", "cortando", "pronto", "erro"]
PASTA_NOVOS = "_novos"
# Fatias do progresso total (somam 1).
PESOS = {"baixando": 0.1, "transcrevendo": 0.4, "escolhendo": 0.2, "cortando": 0.3}


class ErroTrabalho(ValueError):
    """Pedido recusado pelo estado do trabalho, com mensagem em português (a página responde 400)."""


ERROS_CONHECIDOS = (ErroTrabalho, ErroDownload, ErroConfig, ErroTranscricao, ErroEscolha, ErroTraducao, RuntimeError)
MUDANCAS = {"gancho", "titulo", "post", "ini_delta", "fim_delta", "layout", "camera"}
LAYOUTS = ("auto", "camera", "cheia", "centro")
DUR_MIN, DUR_MAX = 15.0, 60.0
MARCADOR_INCOMPLETO = ".incompleto"  # numa pasta anteriores-*: o arquivamento caiu no meio


@dataclass
class Trabalho:
    id: str
    link: str
    quantos: int = 3
    lingua_saida: str = "pt"
    gancho: bool = True
    estado: Estado = "fila"
    progresso: float = 0.0
    mensagem: str = ""
    pasta: Path | None = None
    cookies: str | None = None  # navegador de onde o yt-dlp lê o login (chrome, safari...)

    def salvar(self) -> None:
        if self.pasta is None:
            return
        d = asdict(self)
        d["pasta"] = str(self.pasta)
        _escrever_json(self.pasta / "trabalho.json", d)

    @classmethod
    def carregar(cls, pasta: Path) -> Trabalho:
        d = json.loads((Path(pasta) / "trabalho.json").read_text(encoding="utf-8"))
        d = {k: v for k, v in d.items() if k in {f.name for f in fields(cls)}}
        d["pasta"] = Path(d["pasta"]) if d.get("pasta") else None
        return cls(**d)


# ---------------------------------------------------------------- arquivos

def _escrever_json(caminho: Path, dado) -> None:
    """Grava de forma atômica (um arquivo pela metade nunca fica no lugar do bom)."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_name(caminho.name + ".tmp")
    tmp.write_text(json.dumps(dado, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, caminho)


def _ler_json(caminho: Path):
    return json.loads(caminho.read_text(encoding="utf-8"))


def _momento_de(d: dict) -> Momento:
    campos = {f.name for f in fields(Momento)}
    d = {k: v for k, v in d.items() if k in campos}
    if d.get("camera") is not None:
        d["camera"] = tuple(d["camera"])
    return Momento(**d)


def _params_da_legenda(caminho: Path) -> Path:
    return caminho.with_name(caminho.stem + ".params.json")


def _salvar_blocos(caminho: Path, blocos: list[Bloco], palavras_por_bloco: int, lingua_saida: str) -> None:
    """Grava a legenda e, ao lado, com que parâmetros ela foi feita. Os parâmetros saem antes e voltam depois:
    se cair no meio, a legenda fica sem parâmetros e é refeita (nunca vale com parâmetros de outra)."""
    params = _params_da_legenda(caminho)
    params.unlink(missing_ok=True)
    _escrever_json(caminho, [asdict(b) for b in blocos])
    _escrever_json(params, {"palavras_por_bloco": palavras_por_bloco, "lingua_saida": lingua_saida})


def _ler_blocos(caminho: Path, palavras_por_bloco: int, lingua_saida: str) -> list[Bloco] | None:
    """A legenda em cache, só se foi feita com o mesmo "palavras por vez" e a mesma língua de saída."""
    try:
        if _ler_json(_params_da_legenda(caminho)) != {"palavras_por_bloco": palavras_por_bloco,
                                                       "lingua_saida": lingua_saida}:
            return None
        dado = _ler_json(caminho)
        return [Bloco(b["texto"], b["ini"], b["fim"],
                      None if b.get("palavras") is None else [Palavra(**p) for p in b["palavras"]]) for b in dado]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _pasta_do_video(cfg: Config, info: dict, tr: Trabalho) -> Path:
    nome = re.sub(r"[^\w.-]", "_", str(info.get("id") or "")).strip("._")
    return Path(cfg.pasta_saida) / (nome or tr.id)


def estilo_do_video(pasta: Path) -> Estilo:
    """O estilo global da página (<casa>/estilo.json), com o estilo.json do vídeo (se houver) por cima."""
    return carregar_estilo(Path(pasta) / "estilo.json", carregar_estilo(pasta_casa() / "estilo.json"))


def _base(n: int, titulo: str) -> str:
    return "%02d-%s" % (n, nome_de_arquivo(titulo) or "corte")


def _proxima_versao(cortes: Path, n: int) -> int:
    """Maior versão já gravada do corte NN (o arquivo sem sufixo conta como 1) + 1; 1 se não há nenhuma."""
    maior = 0
    for arq in cortes.glob("%02d-*.mp4" % n):
        if arq.name.endswith(".parcial.mp4"):
            continue
        achado = re.search(r"-v(\d+)$", arq.stem)
        maior = max(maior, int(achado.group(1)) if achado else 1)
    return maior + 1


# ---------------------------------------------------------------- render de um corte

def _trecho(m: Momento, pasta: Path, info: dict, cookies: str | None) -> tuple[Path, list[float]]:
    """trechos/NN.mp4 cobrindo [m.ini, m.fim], e a faixa da live que ele cobre (gravada em trechos/NN.json).
    Um arquivo que não cobre o momento (ou sem faixa conhecida) é apagado e baixado de novo; sempre que o trecho
    é baixado, a faixa gravada passa a ser a do download novo."""
    arq = pasta / "trechos" / ("%02d.mp4" % m.n)
    meta = pasta / "trechos" / ("%02d.json" % m.n)
    try:
        faixa = [float(x) for x in _ler_json(meta)]
    except (OSError, ValueError, TypeError):
        faixa = None
    if faixa is None or len(faixa) != 2 or not faixa[0] <= m.ini < m.fim <= faixa[1]:
        arq.unlink(missing_ok=True)
        faixa = None
    if not arq.exists():  # vai baixar: a faixa antiga (de outro download) não vale mais
        meta.unlink(missing_ok=True)
        faixa = None
    trecho = baixar_trecho(info, pasta, m.n, m.ini, m.fim, cookies)
    if faixa is None:
        faixa = _trecho_baixado(m)
        _escrever_json(meta, faixa)
    return trecho, faixa


def _salvar_quadro(trecho: Path, t: float, destino: Path) -> None:
    """Um quadro inteiro do vídeo original no segundo `t` do trecho (para a página marcar a câmera)."""
    cap = cv2.VideoCapture(str(trecho))
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        k = int(t * fps)
        if total > 0:
            k = min(k, total - 1)
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, k))
        ok, quadro = cap.read()
    finally:
        cap.release()
    if not ok or quadro is None or not cv2.imwrite(str(destino), quadro, [cv2.IMWRITE_JPEG_QUALITY, 90]):
        log.warning("Não consegui tirar o quadro de %s", Path(trecho).name)


def _renderizar(m: Momento, base: str, pasta: Path, info: dict, audio: Path, blocos: list[Bloco],
                cookies: str | None) -> tuple[Path, list[float]]:
    """Baixa (ou reaproveita) o trecho e grava cortes/<base>.mp4, o -conferir.jpg, o .txt e
    trechos/NN-quadro.jpg. Devolve (mp4, faixa da live coberta pelo trecho)."""
    cortes = pasta / "cortes"
    cortes.mkdir(parents=True, exist_ok=True)
    trecho, faixa = _trecho(m, pasta, info, cookies)
    dur = m.fim - m.ini
    t0 = achar_t0(trecho, audio, m.ini, margem=max(0.0, m.ini - faixa[0]))
    _salvar_quadro(trecho, t0 + dur / 2, pasta / "trechos" / ("%02d-quadro.jpg" % m.n))
    pls = planos(trecho, t0, dur, m.layout, m.camera)
    estilo = estilo_do_video(pasta)
    saida = cortes / (base + ".mp4")
    parcial = cortes / (base + ".parcial.mp4")  # só vira o .mp4 se o render terminar
    try:
        montar(trecho, t0, dur, pls, blocos, m, estilo, parcial, cortes / (base + "-conferir.jpg"))
        os.replace(parcial, saida)
    except TrechoSemVideo:
        # O trecho baixado veio sem vídeo: apaga para a próxima tentativa baixar de novo
        trecho.unlink(missing_ok=True)
        (pasta / "trechos" / ("%02d.json" % m.n)).unlink(missing_ok=True)
        raise
    finally:
        parcial.unlink(missing_ok=True)
    _escrever_txt(m, base, cortes, info)
    return saida, faixa


def _escrever_txt(m: Momento, base: str, cortes: Path, info: dict) -> None:
    (cortes / (base + ".txt")).write_text(texto_do_post(m, info, link_com_tempo(info, m.ini)) + "\n",
                                          encoding="utf-8")


def _trecho_baixado(m: Momento) -> list[float]:
    return [max(0.0, m.ini - MARGEM), m.fim + MARGEM]


def _mensagem_de(e: BaseException) -> str:
    if isinstance(e, ERROS_CONHECIDOS):
        return str(e)
    log.error("Erro inesperado (%s)", type(e).__name__, exc_info=e)
    return "Erro inesperado: %s" % type(e).__name__


# ---------------------------------------------------------------- o pipeline

def rodar(tr: Trabalho, cfg: Config, avisar: Callable[[Trabalho], None]) -> None:
    """Roda todas as etapas. Nunca levanta exceção: erro vira estado="erro" com a mensagem em português."""
    inicio = {"baixando": 0.0, "transcrevendo": 0.1, "escolhendo": 0.5, "cortando": 0.7}

    def marcar(estado: str | None = None, fracao: float | None = None, mensagem: str | None = None) -> None:
        if estado is not None:
            tr.estado = estado
        if tr.estado == "pronto":
            tr.progresso = 1.0
        elif fracao is not None and tr.estado in inicio:
            tr.progresso = round(inicio[tr.estado] + PESOS[tr.estado] * min(1.0, max(0.0, fracao)), 4)
        if mensagem is not None:
            tr.mensagem = mensagem
        try:
            tr.salvar()
        except OSError:
            log.warning("Não consegui salvar trabalho.json em %s", tr.pasta)
        try:
            avisar(tr)
        except Exception:  # noqa: BLE001 — quem escuta não pode derrubar o trabalho
            log.exception("Falha ao avisar o andamento do trabalho %s", tr.id)

    try:
        _etapas(tr, cfg, marcar)
    except Exception as e:  # noqa: BLE001 — a fila nunca pode travar
        marcar("erro", mensagem=_mensagem_de(e))


def _etapas(tr: Trabalho, cfg: Config, marcar) -> None:
    # ---- baixar
    provisoria = Path(cfg.pasta_saida) / PASTA_NOVOS / tr.id
    tr.pasta = tr.pasta or provisoria
    marcar("baixando", 0.0, "Lendo o vídeo…")
    info = baixar_info(tr.link, provisoria, tr.cookies)
    pasta = _pasta_do_video(cfg, info, tr)
    pasta.mkdir(parents=True, exist_ok=True)
    _escrever_json(pasta / "info.json", info)
    shutil.rmtree(provisoria, ignore_errors=True)
    tr.pasta = pasta
    marcar(fracao=0.1, mensagem="Baixando o áudio…")
    audio = baixar_audio(info, pasta, tr.cookies)
    marcar(fracao=0.7, mensagem="Lendo o chat…")
    chat = baixar_chat(info, pasta, tr.cookies)
    marcar(fracao=1.0)

    # ---- transcrever
    marcar("transcrevendo", 0.0, "Transcrevendo…")
    t = transcrever(audio, pasta, cfg, lingua=info.get("lingua"), progresso=lambda p: marcar(fracao=p))
    marcar(fracao=1.0)

    # ---- escolher
    marcar("escolhendo", 0.0, "Procurando os melhores momentos…")
    mantidos, quase, anteriores = _escolha(tr, cfg, pasta, t, info, audio, chat, marcar)
    _escrever_json(pasta / "quase.json", [asdict(m) for m in quase])
    marcar(fracao=1.0)
    if not mantidos:
        _escrever_json(pasta / "momentos.json", [])
        _escrever_json(pasta / "escolha.json",  # rodar de novo não paga a IA outra vez
                       {"lingua_saida": tr.lingua_saida, "quantos": tr.quantos, "gancho": tr.gancho})
        marcar("pronto", 1.0, "Pronto, mas nenhum momento passou de 60 pontos. "
                              "O vídeo pode não ter fala com momentos fortes o bastante.")
        return

    # ---- cortar
    marcar("cortando", 0.0, "Montando os cortes…")
    garantir_recursos()
    entradas = _cortar_todos(tr, cfg, pasta, t, info, audio, mantidos, anteriores, marcar)
    falhas = [e for e in entradas if e.get("erro")]
    if len(falhas) == len(entradas):
        marcar("erro", mensagem=falhas[0]["erro"])
    elif falhas:
        marcar("pronto", 1.0, "Pronto: %d de %d cortes falharam (%s)."
               % (len(falhas), len(entradas), falhas[0]["erro"]))
    else:
        marcar("pronto", 1.0, "Pronto: 1 corte." if len(entradas) == 1 else "Pronto: %d cortes." % len(entradas))


def _escolha(tr: Trabalho, cfg: Config, pasta: Path, t: Transcricao, info: dict, audio: Path,
             chat: list[float], marcar) -> tuple[list[Momento], list[Momento], dict[int, dict]]:
    """Reaproveita a escolha anterior quando os parâmetros são os mesmos (mantém as edições do regerar).
    Devolve (mantidos, quase, entradas anteriores do momentos.json por número do corte)."""
    params = {"lingua_saida": tr.lingua_saida, "quantos": tr.quantos, "gancho": tr.gancho}
    try:
        if _ler_json(pasta / "escolha.json") == params:
            entradas = _ler_json(pasta / "momentos.json")
            mantidos = [_momento_de(d) for d in entradas]
            if tr.gancho is False:  # um gancho que a pessoa escreveu no regerar fica
                mantidos = [m if d.get("editado") else dataclasses.replace(m, gancho="")
                            for m, d in zip(mantidos, entradas)]
            return (mantidos, [_momento_de(d) for d in _ler_json(pasta / "quase.json")],
                    {d["n"]: d for d in entradas})
    except (OSError, ValueError, KeyError, TypeError):
        pass
    picos = picos_de_volume(audio) + picos_de_chat(chat)
    marcar(fracao=0.2)
    janelas = montar_janelas(t, picos)
    mantidos, quase = escolher(janelas, t, info, cfg, tr.lingua_saida, tr.quantos)
    if tr.gancho is False:
        mantidos = [dataclasses.replace(m, gancho="") for m in mantidos]
        quase = [dataclasses.replace(m, gancho="") for m in quase]
    (pasta / "escolha.json").unlink(missing_ok=True)  # só vale depois de arquivar tudo e gravar momentos.json
    _arquivar_escolha_anterior(pasta, [_entrada_nova(m) for m in mantidos])
    return mantidos, quase, {}


def _entrada_nova(m: Momento) -> dict:
    return dict(asdict(m), arquivo=None, erro=None, trecho=_trecho_baixado(m))


def _arquivar_escolha_anterior(pasta: Path, novas: list[dict]) -> None:
    """Escolha nova: os números NN passam a ser outros momentos. Os cortes entregues vão para
    cortes/anteriores-<data>/ (nada é apagado nem sobrescrito); trechos e legendas, que são só cache, saem.

    Ordem pensada para uma queda em qualquer ponto não perder nada: (0) a pasta do arquivo ganha o marcador
    .incompleto; (1) recebe uma cópia do momentos.json antigo; (2) o momentos.json novo é gravado (atômico);
    (3) os cortes são movidos; (4) o marcador sai; (5) o cache sai. Enquanto escolha.json não existe (só é gravado
    depois disto), rodar de novo refaz a escolha; se achar uma pasta com o marcador, termina de mover para ELA
    (sem copiar de novo o momentos.json, que já não descreveria esses cortes). Um corte antigo nunca é tomado como
    entregue para o momento novo."""
    cortes = pasta / "cortes"
    antigos = [a for a in cortes.iterdir() if a.is_file()] if cortes.is_dir() else []
    pendentes = sorted(d for d in cortes.glob("anteriores-*") if (d / MARCADOR_INCOMPLETO).is_file()) \
        if cortes.is_dir() else []
    destino = pendentes[0] if pendentes else None
    if destino is None and antigos:
        destino = cortes / ("anteriores-" + time.strftime("%Y%m%d-%H%M%S"))
        k = 2
        while destino.exists():
            destino = destino.with_name(destino.name.split("~")[0] + "~%d" % k)
            k += 1
        destino.mkdir(parents=True)
        (destino / MARCADOR_INCOMPLETO).write_text("", encoding="utf-8")
    if destino is not None and not (destino / "momentos.json").exists():
        # só cai aqui antes do passo 2: o momentos.json principal ainda é o que descreve os cortes antigos
        try:
            momentos_antigos = _ler_json(pasta / "momentos.json")
        except (OSError, ValueError):
            momentos_antigos = None
        if momentos_antigos is not None:
            _escrever_json(destino / "momentos.json", momentos_antigos)
    _escrever_json(pasta / "momentos.json", novas)
    for a in antigos:
        os.replace(a, _livre(destino / a.name))
    if destino is not None:
        (destino / MARCADOR_INCOMPLETO).unlink(missing_ok=True)
    for cache in ("trechos", "legendas"):
        shutil.rmtree(pasta / cache, ignore_errors=True)


def _livre(caminho: Path) -> Path:
    """`caminho`, ou o primeiro nome-~k.ext que ainda não existe (mover para o arquivo nunca sobrescreve)."""
    k = 2
    livre = caminho
    while livre.exists():
        livre = caminho.with_name("%s~%d%s" % (caminho.stem, k, caminho.suffix))
        k += 1
    return livre


def _conferir_concluido(pasta: Path) -> None:
    """Regerar/promover só depois de uma escolha concluída: com o arquivamento pela metade (queda no meio),
    _proxima_versao poderia dar um nome que ainda vai ser arquivado, e o momentos.json não descreve cortes/."""
    pendente = any((d / MARCADOR_INCOMPLETO).is_file() for d in (pasta / "cortes").glob("anteriores-*"))
    if pendente or not (pasta / "escolha.json").is_file():
        raise ErroTrabalho("Este vídeo não terminou de ser processado; rode de novo antes de regerar.")


def _cortar_todos(tr: Trabalho, cfg: Config, pasta: Path, t: Transcricao, info: dict, audio: Path,
                  mantidos: list[Momento], anteriores: dict[int, dict], marcar) -> list[dict]:
    cortes = pasta / "cortes"
    cortes.mkdir(parents=True, exist_ok=True)
    entradas = []
    for m in mantidos:
        anterior = anteriores.get(m.n, {})
        if anterior.get("arquivo") and (pasta / anterior["arquivo"]).exists():
            entradas.append(dict(anterior))  # corte já entregue: a entrada fica como está
            continue
        entrada = _entrada_nova(m)
        entrada["trecho"] = anterior.get("trecho") or entrada["trecho"]
        if anterior.get("editado"):
            entrada["editado"] = True
        entradas.append(entrada)

    def gravar() -> None:
        _escrever_json(pasta / "momentos.json", entradas)

    gravar()
    _escrever_json(pasta / "escolha.json",
                   {"lingua_saida": tr.lingua_saida, "quantos": tr.quantos, "gancho": tr.gancho})
    estilo = estilo_do_video(pasta)
    for i, (m, entrada) in enumerate(zip(mantidos, entradas)):
        marcar(fracao=i / len(mantidos), mensagem="Montando o corte %d de %d…" % (i + 1, len(mantidos)))
        base = _base(m.n, m.titulo)
        pronto = cortes / (base + ".mp4")
        anterior = anteriores.get(m.n, {}).get("arquivo")
        if anterior and (pasta / anterior).exists():  # a versão mais nova, de um regerar
            pronto = pasta / anterior
            base = pronto.stem
        if pronto.exists():  # R4: um corte já entregue nunca é renderizado de novo, nem o .txt reescrito
            if not (cortes / (base + ".txt")).exists():
                try:
                    _escrever_txt(_momento_de(entrada), base, cortes, info)
                except Exception as e:  # noqa: BLE001 — o corte continua entregue; só falta o texto
                    log.warning("Não consegui escrever o texto do corte %d: %s", m.n, _mensagem_de(e))
            entrada["arquivo"] = pronto.relative_to(pasta).as_posix()
            gravar()
            continue
        try:
            blocos = blocos_do_corte(m, t, tr.lingua_saida, cfg, estilo.palavras_por_bloco)
            _salvar_blocos(pasta / "legendas" / ("%02d.json" % m.n), blocos,
                           estilo.palavras_por_bloco, tr.lingua_saida)
            pronto, entrada["trecho"] = _renderizar(m, base, pasta, info, audio, blocos, tr.cookies)
            entrada["arquivo"] = pronto.relative_to(pasta).as_posix()
        except Exception as e:  # noqa: BLE001 — um corte que falha não derruba os outros
            entrada["erro"] = _mensagem_de(e)
            log.warning("Corte %d falhou: %s", m.n, entrada["erro"])
        gravar()
    marcar(fracao=1.0)
    return entradas


# ---------------------------------------------------------------- regerar um corte

def regerar(tr: Trabalho, n: int, mudancas: dict, cfg: Config) -> Path:
    """Aplica as mudanças ao corte `n` e grava uma versão nova (NN-titulo-vK.mp4); nunca sobrescreve.
    Levanta ValueError (mensagem em português) para pedidos inválidos e os erros das etapas como vierem."""
    if tr.pasta is None:
        raise ValueError("Esse trabalho ainda não tem pasta.")
    pasta = Path(tr.pasta)
    _conferir_concluido(pasta)
    desconhecidas = set(mudancas) - MUDANCAS
    if desconhecidas:
        raise ValueError("Mudança não reconhecida: %s." % ", ".join(sorted(desconhecidas)))
    entradas = _ler_json(pasta / "momentos.json")
    achadas = [e for e in entradas if e.get("n") == n]
    if not achadas:
        raise ValueError("O corte %d não existe nesse trabalho." % n)
    entrada = achadas[0]
    antes = _momento_de(entrada)
    m = _aplicar(antes, mudancas)

    info = _ler_json(pasta / "info.json")
    audio = baixar_audio(info, pasta, tr.cookies)
    t = transcrever(audio, pasta, cfg)  # vem do cache
    mudou_tempo = (m.ini, m.fim) != (antes.ini, antes.fim)
    caminho_blocos = pasta / "legendas" / ("%02d.json" % n)
    estilo = estilo_do_video(pasta)  # "palavras por vez" mudou na página: a legenda em cache não serve
    blocos = None if mudou_tempo else _ler_blocos(caminho_blocos, estilo.palavras_por_bloco, tr.lingua_saida)
    if blocos and traduz(t.lingua, tr.lingua_saida) and any(b.palavras is None for b in blocos):
        blocos = None  # legenda traduzida antiga (frase inteira): refaz em pedaços sincronizados
    if blocos is None:
        blocos = blocos_do_corte(m, t, tr.lingua_saida, cfg, estilo.palavras_por_bloco)
        _salvar_blocos(caminho_blocos, blocos, estilo.palavras_por_bloco, tr.lingua_saida)

    garantir_recursos()
    cortes = pasta / "cortes"
    cortes.mkdir(parents=True, exist_ok=True)
    versao = _proxima_versao(cortes, n)
    base = _base(n, m.titulo) + ("-v%d" % versao if versao > 1 else "")
    saida, trecho = _renderizar(m, base, pasta, info, audio, blocos, tr.cookies)  # baixa de novo se precisar

    entrada.clear()  # editado: o "sem gancho" de um rodar de novo não apaga o que a pessoa escreveu
    entrada.update(dict(asdict(m), arquivo=saida.relative_to(pasta).as_posix(), erro=None, trecho=trecho,
                        editado=True))
    _escrever_json(pasta / "momentos.json", entradas)
    return saida


def _aplicar(m: Momento, mudancas: dict) -> Momento:
    troca: dict = {}
    for campo in ("gancho", "titulo", "post"):
        if campo in mudancas:
            troca[campo] = " ".join(str(mudancas[campo] or "").split()) if campo != "post" \
                else str(mudancas[campo] or "").strip()
    if "gancho" in troca:
        troca["gancho"] = troca["gancho"].upper()
    if "layout" in mudancas:
        if mudancas["layout"] not in LAYOUTS:
            raise ValueError("Layout inválido: use auto, camera, cheia ou centro.")
        troca["layout"] = mudancas["layout"]
    if "camera" in mudancas:
        cam = mudancas["camera"]
        if cam is not None:
            try:
                cam = tuple(int(round(float(v))) for v in cam)
            except (TypeError, ValueError):
                cam = ()
            if len(cam) != 4 or cam[2] <= 0 or cam[3] <= 0 or min(cam) < 0:
                raise ValueError("Caixa da câmera inválida: use x, y, largura e altura.")
        troca["camera"] = cam
    try:
        ini = m.ini + float(mudancas.get("ini_delta") or 0.0)
        fim = m.fim + float(mudancas.get("fim_delta") or 0.0)
    except (TypeError, ValueError):
        raise ValueError("Ajuste de tempo inválido.") from None
    if ini < 0:
        raise ValueError("O corte não pode começar antes do início do vídeo.")
    if not DUR_MIN <= round(fim - ini, 3) <= DUR_MAX:
        raise ValueError("O corte precisa ter entre 15 e 60 segundos (ficaria com %.0f s)." % (fim - ini))
    troca["ini"], troca["fim"] = round(ini, 3), round(fim, 3)
    novo = dataclasses.replace(m, **troca)
    editados = tuple("o " + {"titulo": "título"}.get(c, c) for c in ("gancho", "titulo", "post") if c in mudancas)
    problemas = [p for p in validar_textos(novo) if p.startswith(editados)] if editados else []
    if problemas:
        raise ValueError("Não dá para regerar: " + "; ".join(problemas) + ".")
    return novo


# ---------------------------------------------------------------- promover um "quase"

def promover(tr: Trabalho, k: int, cfg: Config) -> Path:
    """Tira o k-ésimo (a partir de 0) momento de quase.json, renderiza como o próximo corte e o põe no fim de
    momentos.json. As listas só mudam se o render der certo. Levanta ValueError (em português) para k inválido."""
    if tr.pasta is None:
        raise ValueError("Esse trabalho ainda não tem pasta.")
    pasta = Path(tr.pasta)
    _conferir_concluido(pasta)
    try:
        quase = _ler_json(pasta / "quase.json")
    except (OSError, ValueError):
        quase = []
    if not isinstance(k, int) or not 0 <= k < len(quase):
        raise ValueError("Esse momento não está mais na lista dos quase entraram.")
    try:
        entradas = _ler_json(pasta / "momentos.json")
    except (OSError, ValueError):
        entradas = []
    n = max([int(e.get("n", 0)) for e in entradas] + [0]) + 1
    m = dataclasses.replace(_momento_de(quase[k]), n=n)

    info = _ler_json(pasta / "info.json")
    audio = baixar_audio(info, pasta, tr.cookies)
    t = transcrever(audio, pasta, cfg)  # vem do cache
    estilo = estilo_do_video(pasta)
    blocos = blocos_do_corte(m, t, tr.lingua_saida, cfg, estilo.palavras_por_bloco)
    _salvar_blocos(pasta / "legendas" / ("%02d.json" % n), blocos, estilo.palavras_por_bloco, tr.lingua_saida)
    garantir_recursos()
    cortes = pasta / "cortes"
    cortes.mkdir(parents=True, exist_ok=True)
    versao = _proxima_versao(cortes, n)  # um NN antigo (de uma escolha arquivada) nunca é sobrescrito
    base = _base(n, m.titulo) + ("-v%d" % versao if versao > 1 else "")
    saida, trecho = _renderizar(m, base, pasta, info, audio, blocos, tr.cookies)

    entradas.append(dict(asdict(m), arquivo=saida.relative_to(pasta).as_posix(), erro=None, trecho=trecho))
    del quase[k]
    _escrever_json(pasta / "momentos.json", entradas)
    _escrever_json(pasta / "quase.json", quase)
    return saida
