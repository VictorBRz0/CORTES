"""Transcricao por API (Groq ou OpenAI), em pedacos, com tempos por palavra."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

import httpx

from cortes.config import Config
from cortes.tipos import Palavra, Segmento, Transcricao

LIMITE_BYTES = 24 * 1024 * 1024
TENTATIVAS_EXTRAS = 4
ESPERA_MAXIMA = 60.0  # teto de cada espera entre tentativas (s)
DESISTIR_SE_ESPERA = 300.0  # Retry-After maior que isso: nao adianta insistir agora
ESPERA_PADRAO_LIMITE = 15 * 60  # palpite quando o servico nao diz quanto esperar

_NOMES = {"groq": "do Groq", "openai": "da OpenAI"}

_DESTINOS = {
    "groq": ("https://api.groq.com/openai/v1/audio/transcriptions", "whisper-large-v3-turbo"),
    "openai": ("https://api.openai.com/v1/audio/transcriptions", "whisper-1"),
}

_LINGUAS = {
    "portuguese": "pt", "english": "en", "spanish": "es", "french": "fr", "german": "de",
    "italian": "it", "japanese": "ja", "korean": "ko", "chinese": "zh", "russian": "ru",
    "arabic": "ar", "hindi": "hi", "turkish": "tr", "dutch": "nl", "polish": "pl",
    "ukrainian": "uk", "indonesian": "id", "swedish": "sv", "czech": "cs", "greek": "el",
}
_CODIGOS_ANTIGOS = {"iw": "he", "in": "id", "fil": "tl"}  # o YouTube ainda usa alguns


class ErroTranscricao(Exception):
    """Erro de transcricao, com mensagem em portugues (nunca contem a chave)."""


class _LimiteAtingido(ErroTranscricao):
    def __init__(self, transcritor: str, espera_s: float | None):
        minutos = max(1, math.ceil((espera_s or ESPERA_PADRAO_LIMITE) / 60))
        super().__init__(
            "Limite de uso %s atingido. Já salvei o que foi transcrito; tente de novo em cerca de %d min."
            % (_NOMES.get(transcritor, "do transcritor"), minutos)
        )


def _gravar_atomico(caminho: Path, texto: str) -> None:
    """Grava num arquivo temporario e troca de nome: nunca deixa um JSON pela metade."""
    tmp = caminho.with_name(caminho.name + ".tmp")
    tmp.write_text(texto, encoding="utf-8")
    os.replace(tmp, caminho)


def _retry_after(r: httpx.Response) -> float | None:
    try:
        return max(0.0, float(r.headers.get("retry-after", "")))
    except ValueError:
        return None


def _dormir(segundos: float) -> None:
    time.sleep(segundos)


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise ErroTranscricao("O ffmpeg não foi encontrado. Instale-o para transcrever o áudio.")
    return exe


def _duracao(audio: Path) -> float:
    r = subprocess.run([_ffmpeg(), "-i", str(audio)], capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    if not m:
        raise ErroTranscricao("Não consegui ler a duração do áudio baixado.")
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


def _ficha(pedaco: Path) -> Path:
    """Anotacao de como o pedaco foi cortado (o pedaco_NNN.json guarda a resposta da API)."""
    return pedaco.with_suffix(".corte.json")


def _ler_ficha(pedaco: Path) -> dict:
    try:
        d = json.loads(_ficha(pedaco).read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    return d if isinstance(d, dict) else {}


def _origem(audio: Path) -> list[int]:
    info = audio.stat()
    return [info.st_size, info.st_mtime_ns]


def _codificar(exe: str, audio: Path, saida: Path, inicio: float, passo: int) -> None:
    tmp = saida.with_name(saida.stem + ".tmp.flac")
    try:
        r = subprocess.run(
            [exe, "-v", "error", "-y", "-ss", str(inicio), "-t", str(passo), "-i", str(audio),
             "-vn", "-ac", "1", "-ar", "16000", "-c:a", "flac", str(tmp)],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise ErroTranscricao("Falha ao preparar o áudio para a transcrição (ffmpeg).")
        os.replace(tmp, saida)
    finally:
        tmp.unlink(missing_ok=True)


def partir_audio(audio: Path, pasta: Path, max_min: int = 20) -> list[tuple[Path, float]]:
    """Converte para FLAC 16 kHz mono em pedacos; devolve (arquivo, deslocamento_s).

    Reaproveita o pedaco que ja existe quando foi cortado do mesmo audio, no mesmo ponto."""
    pasta.mkdir(parents=True, exist_ok=True)
    exe = _ffmpeg()
    passo = max_min * 60
    total = _duracao(audio)
    pedacos: list[tuple[Path, float]] = []
    inicio, i = 0.0, 0
    while inicio < total:
        saida = pasta / f"pedaco_{i:03d}.flac"
        ficha = {"origem": _origem(audio), "max_min": max_min, "inicio": inicio,
                 "duracao": min(float(passo), total - inicio)}
        pronta = saida.exists() and _ler_ficha(saida) == {**ficha, "bytes": saida.stat().st_size}
        if not pronta:
            _ficha(saida).unlink(missing_ok=True)
            _codificar(exe, audio, saida, inicio, passo)
            ficha["bytes"] = saida.stat().st_size
            _gravar_atomico(_ficha(saida), json.dumps(ficha))
        pedacos.append((saida, inicio))
        inicio += passo
        i += 1
    return pedacos


def estimar_custo(duracao_s: float, cfg: Config) -> float:
    """Custo estimado em US$ (Groq 0,04/h; OpenAI 0,006/min)."""
    if cfg.transcritor == "openai":
        return duracao_s / 60 * 0.006
    return duracao_s / 3600 * 0.04


def _codigo_lingua(nome: str | None) -> str:
    if not nome:
        return ""
    nome = re.split(r"[-_]", nome.strip().lower())[0]  # "pt-BR" -> "pt"
    nome = _CODIGOS_ANTIGOS.get(nome, nome)
    if len(nome) == 2:
        return nome
    return _LINGUAS.get(nome, nome)


def _chamar(cliente: httpx.Client, cfg: Config, arquivo: Path, lingua: str | None) -> dict:
    url, modelo = _DESTINOS[cfg.transcritor]
    chave = cfg.groq_key if cfg.transcritor == "groq" else cfg.openai_key
    if not chave:
        raise ErroTranscricao(f"Falta a chave de API do transcritor '{cfg.transcritor}'.")
    dados: dict = {
        "model": modelo,
        "response_format": "verbose_json",
        "timestamp_granularities[]": ["word", "segment"],
    }
    if lingua:
        dados["language"] = lingua
    conteudo = arquivo.read_bytes()
    ultimo = "falha de conexão"
    pedido: float | None = None  # Retry-After da ultima resposta
    limitado = False
    for tentativa in range(TENTATIVAS_EXTRAS + 1):
        if tentativa:
            _dormir(min(ESPERA_MAXIMA, max(2 ** tentativa, pedido or 0)))
        try:
            r = cliente.post(
                url, headers={"Authorization": f"Bearer {chave}"}, data=dados,
                files={"file": (arquivo.name, conteudo, "audio/flac")},
            )
        except httpx.DecodingError as e:
            raise _resposta_invalida() from e
        except httpx.TransportError:
            ultimo, pedido, limitado = "falha de conexão", None, False
            continue
        if r.status_code == 200:
            try:
                return r.json()
            except ValueError as e:
                raise _resposta_invalida() from e
        pedido = _retry_after(r)
        limitado = r.status_code == 429
        if limitado and pedido is not None and pedido > DESISTIR_SE_ESPERA:
            raise _LimiteAtingido(cfg.transcritor, pedido)
        if limitado or r.status_code >= 500:
            ultimo = f"serviço indisponível (HTTP {r.status_code})"
            continue
        if r.status_code in (401, 403):
            raise ErroTranscricao(
                "A chave de API da transcrição foi recusada. Confira a chave no arquivo de configuração."
            )
        raise ErroTranscricao(f"A transcrição foi recusada pelo serviço (HTTP {r.status_code}).")
    if limitado:
        raise _LimiteAtingido(cfg.transcritor, pedido)
    raise ErroTranscricao(
        f"A transcrição falhou depois de várias tentativas: {ultimo}. Tente novamente mais tarde."
    )


def _resposta_invalida() -> ErroTranscricao:
    return ErroTranscricao(
        "O serviço de transcrição devolveu uma resposta inválida. Tente novamente em alguns minutos."
    )


def _conferir(resp: object) -> None:
    """Levanta ErroTranscricao se a resposta nao tem o formato esperado (verbose_json)."""
    if not isinstance(resp, dict) or not ("segments" in resp or "words" in resp):
        raise _resposta_invalida()
    if not isinstance(resp.get("language") or "", str):
        raise _resposta_invalida()
    try:
        _montar(resp, 0.0)
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise _resposta_invalida() from e


def _montar(resp: dict, desloc: float) -> list[Segmento]:
    segs = [
        Segmento(s.get("text", "").strip(), s["start"] + desloc, s["end"] + desloc, [])
        for s in resp.get("segments") or []
    ]
    palavras = [
        Palavra(w["word"].strip(), w["start"] + desloc, w["end"] + desloc)
        for w in resp.get("words") or []
    ]
    if not segs and palavras:
        segs = [Segmento(" ".join(p.texto for p in palavras), palavras[0].ini, palavras[-1].fim, [])]
    for p in palavras:
        alvo = segs[0]
        for s in segs:
            if s.ini <= p.ini:
                alvo = s
            else:
                break
        alvo.palavras.append(p)
    return segs


def _pedaco(cliente: httpx.Client, cfg: Config, arq: Path, desloc: float, lingua: str | None) -> dict:
    """Resposta da API para um pedaco, guardada em pedaco_NNN.json (um limite de uso no meio de
    uma live longa nao joga fora o que ja foi pago)."""
    guardado = arq.with_suffix(".json")
    chave = {"transcritor": cfg.transcritor, "lingua": lingua or "", "deslocamento": desloc,
             "bytes": arq.stat().st_size}
    if guardado.exists():
        try:
            d = json.loads(guardado.read_text(encoding="utf-8"))
            if d.get("chave") == chave:
                _conferir(d.get("resposta"))
                return d["resposta"]
        except (ValueError, OSError, AttributeError, ErroTranscricao):
            pass  # corrompido: pede de novo
    resp = _chamar(cliente, cfg, arq, lingua)
    _conferir(resp)  # antes de guardar: resposta invalida nao pode ficar no cache
    _gravar_atomico(guardado, json.dumps({"chave": chave, "resposta": resp}, ensure_ascii=False))
    return resp


def _dividir(audio: Path, pasta: Path) -> list[tuple[Path, float]]:
    """Pedacos de 20 min; de 10 min se algum passar do limite de envio."""
    ficha = _ler_ficha(pasta / "pedaco_000.flac")
    # se a rodada anterior deste audio ja precisou de 10 min, nao recodifica tudo em 20 de novo
    if ficha.get("max_min") != 10 or not audio.exists() or ficha.get("origem") != _origem(audio):
        pedacos = partir_audio(audio, pasta)
        if not any(p.stat().st_size > LIMITE_BYTES for p, _ in pedacos):
            return pedacos
    return partir_audio(audio, pasta, max_min=10)


def transcrever(
    audio: Path,
    pasta: Path,
    cfg: Config,
    lingua: str | None = None,
    progresso: Callable[[float], None] = lambda p: None,
    *,
    cliente: httpx.Client | None = None,
) -> Transcricao:
    pasta = Path(pasta)
    cache = pasta / "transcricao.json"
    if cache.exists():
        try:
            pronta = Transcricao.from_json(cache.read_text(encoding="utf-8"))
            pronta.lingua = _codigo_lingua(pronta.lingua) or "pt"
            return pronta
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            pass  # cache corrompido (ex.: o Mac desligou no meio da gravacao): refaz

    # codigo que a API aceita (2 letras); "und", nomes desconhecidos etc.: deixa detectar
    lingua = _codigo_lingua(lingua)
    if len(lingua) != 2:
        lingua = ""

    pedacos = _dividir(Path(audio), pasta / "pedacos")

    proprio = cliente is None
    cliente = cliente or httpx.Client(timeout=httpx.Timeout(600.0, connect=30.0))
    try:
        segmentos: list[Segmento] = []
        detectada = ""
        for i, (arq, desloc) in enumerate(pedacos):
            resp = _pedaco(cliente, cfg, arq, desloc, lingua)
            detectada = detectada or _codigo_lingua(resp.get("language"))
            segmentos += _montar(resp, desloc)
            progresso((i + 1) / len(pedacos))
    finally:
        if proprio:
            cliente.close()

    resultado = Transcricao(lingua=lingua or detectada or "pt", segmentos=segmentos)
    pasta.mkdir(parents=True, exist_ok=True)
    _gravar_atomico(cache, resultado.to_json())
    return resultado
