"""Download via yt-dlp: informacoes, audio, chat e trechos de video."""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

MARGEM = 2.0  # segundos de folga em cada lado do trecho
FORMATO_AUDIO = "ba[abr<=70][format_id!*=drc][protocol^=http]/ba[format_id!*=drc][protocol^=http]/ba[format_id!*=drc]/ba/w"
FORMATO_VIDEO = "bv*[height<=1080][fps<=30]+ba/bv*[height<=1080]+ba/b[height<=1080]/b"

# Limites de tempo de cada chamada ao yt-dlp (segundos)
TEMPO_INFO = 120
TEMPO_AUDIO = 3 * 3600
TEMPO_TRECHO = 30 * 60
TEMPO_CHAT = 30 * 60

log = logging.getLogger(__name__)


class ErroDownload(Exception):
    """Erro de download, com mensagem em portugues."""


def _rodar(args: list[str], timeout: float | None = None) -> subprocess.CompletedProcess:
    """Chama o yt-dlp como modulo. Unico ponto de subprocess (os testes trocam esta funcao).

    Os avisos do yt-dlp vao para o stderr (o stdout do -J continua JSON puro) e entram na
    mensagem de erro mostrada na pagina.
    """
    cmd = [sys.executable, "-m", "yt_dlp"]
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        cmd += ["--ffmpeg-location", ffmpeg]
    cmd += list(args)
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        minutos = max(1, round((timeout or 0) / 60))
        raise ErroDownload("O download demorou demais (mais de %d min) e foi interrompido. "
                           "Verifique a internet e tente de novo." % minutos)
    except OSError as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))


def _ytdlp(args: list[str], cookies: str | None, timeout: float) -> subprocess.CompletedProcess:
    pre = ["--cookies-from-browser", cookies] if cookies else []
    return _rodar(pre + list(args), timeout=timeout)


def _linha_de_erro(linha: str) -> bool:
    """Linha ERROR do yt-dlp (o "Error opening input" do ffmpeg não conta)."""
    return linha.lower().startswith("error:")


def _resumo_stderr(erro: str) -> str:
    """Até 800 caracteres: avisos, final do resto do stderr e linhas ERROR.

    O resto (sem o progresso "[youtube] ...") vai sempre, porque a causa pode não ter prefixo
    (traceback do Python, saída do ffmpeg). Os avisos entram só em linhas inteiras, dos mais novos.
    """
    avisos, erros, resto = [], [], []
    for linha in erro.splitlines():
        if linha.startswith("WARNING"):
            avisos.append(linha)
        elif _linha_de_erro(linha):
            erros.append(linha)
        elif not re.match(r"\[[\w:+-]+\] ", linha):  # o ffmpeg usa "[https @ 0x...]", que fica
            resto.append(linha)
    fim_erros = "\n".join(erros)[-500:]
    fim_resto = "\n".join(resto)[-min(400, 799 - len(fim_erros)):]
    partes = [p for p in (fim_resto, fim_erros) if p]
    sobra = 800 - sum(len(p) + 1 for p in partes)
    cabem: list[str] = []
    for linha in reversed(avisos):
        if len(linha) > sobra:
            break
        cabem.insert(0, linha)
        sobra -= len(linha) + 1
    return "\n".join(cabem + partes) or erro[-800:]


def _erro_de(r: subprocess.CompletedProcess, o_que: str) -> ErroDownload:
    erro = (r.stderr or "").strip()
    baixo = erro.lower()
    if "unsupported url" in baixo:
        return ErroDownload("Esse site ou link não é suportado. Use o link de um vídeo ou de uma live já encerrada.")
    # Login e idade: só na linha do erro (ou, sem ela, fora dos avisos), senão um aviso esconde a causa real.
    linhas = baixo.splitlines()
    causa = "\n".join([l for l in linhas if _linha_de_erro(l)]
                      or [l for l in linhas if not l.startswith("warning")])
    if any(t in causa for t in ("sign in", "log in", "login", "confirm your age", "age-restricted", "confirm you", "private video", "members-only")):
        return ErroDownload("O site pede login ou confirmação de idade. Abra o navegador logado no site e "
                            "escolha o navegador em cookies (por exemplo, chrome).")
    dica = ""
    if "js runtime" in baixo or "javascript runtime" in baixo or "n challenge" in baixo:
        dica = "\n\nDica: o YouTube agora exige o deno. Dê duplo clique de novo em instalar.command: ele baixa o deno."
    return ErroDownload("Não consegui %s:\n%s%s" % (o_que, _resumo_stderr(erro), dica))


def baixar_info(link: str, pasta: Path, cookies: str | None = None) -> dict:
    pasta = Path(pasta)
    r = _ytdlp(["-J", "--skip-download", "--no-playlist", link], cookies, TEMPO_INFO)
    if r.returncode:
        raise _erro_de(r, "ler o vídeo")
    try:
        d = json.loads(r.stdout)
    except ValueError:
        raise ErroDownload("Não consegui entender a resposta do site para esse link.")
    if d.get("_type") == "playlist":
        raise ErroDownload("Esse link é de uma playlist ou canal. Envie o link de um único vídeo.")
    if d.get("is_live") is True or d.get("live_status") == "is_live":
        raise ErroDownload("Essa live ainda não terminou. Espere ela acabar e o replay aparecer.")
    if d.get("is_upcoming") is True or d.get("live_status") == "is_upcoming":
        raise ErroDownload("Essa live ainda não começou.")
    if d.get("live_status") == "post_live":
        raise ErroDownload("A live acabou agora e o replay ainda está sendo processado. Tente de novo mais tarde.")
    info = {"id": d.get("id"), "titulo": d.get("title"), "canal": d.get("channel") or d.get("uploader"),
            "duracao": d.get("duration"), "link": d.get("webpage_url") or link, "site": d.get("extractor_key"),
            "lingua": (d.get("language") or "").strip().lower() or None, "visualizacoes": d.get("view_count")}
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return info


def _prontos(pasta: Path, padrao: str) -> list[Path]:
    return [p for p in sorted(pasta.glob(padrao)) if p.suffix not in (".part", ".ytdl")]


def baixar_audio(info: dict, pasta: Path, cookies: str | None = None) -> Path:
    pasta = Path(pasta)
    pronto = _prontos(pasta, "audio.*")
    if pronto:
        return pronto[0]
    pasta.mkdir(parents=True, exist_ok=True)
    r = _ytdlp(["-f", FORMATO_AUDIO, "-o", str(pasta / "audio.%(ext)s"), info["link"]], cookies, TEMPO_AUDIO)
    pronto = _prontos(pasta, "audio.*")
    if r.returncode or not pronto:
        raise _erro_de(r, "baixar o áudio")
    return pronto[0]


def _arquivos_de_chat(pasta: Path) -> list[Path]:
    return [p for p in sorted(pasta.glob("chat*.json")) if p.name != "chat-contagem.json"]


def _tempos(pasta: Path) -> list[float]:
    tempos: list[float] = []
    for arq in _arquivos_de_chat(pasta):
        try:
            texto = arq.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "rechat" in arq.name:  # Twitch: uma lista JSON
            try:
                tempos += [float(m.get("content_offset_seconds", 0)) for m in json.loads(texto)]
            except (ValueError, AttributeError, TypeError):
                pass
            continue
        for linha in texto.splitlines():  # YouTube: um JSON por linha
            m = re.search(r'"videoOffsetTimeMsec":\s*"?(-?\d+)', linha)
            if m and int(m.group(1)) >= 0 and '"addChatItemAction"' in linha:
                tempos.append(int(m.group(1)) / 1000.0)
    return sorted(tempos)


def baixar_chat(info: dict, pasta: Path, cookies: str | None = None) -> list[float]:
    """Segundos de cada mensagem do replay do chat; [] se nao ha replay."""
    pasta = Path(pasta)
    if not _arquivos_de_chat(pasta):
        pasta.mkdir(parents=True, exist_ok=True)
        lingua = {"Youtube": "live_chat", "TwitchVod": "rechat"}.get(info.get("site") or "", "live_chat")
        try:  # melhor esforco: chat que falha ou demora nunca para o trabalho
            r = _ytdlp(["--skip-download", "--write-subs", "--sub-langs", lingua,
                        "-o", str(pasta / "chat"), info["link"]], cookies, TEMPO_CHAT)
            motivo = _resumo_stderr((r.stderr or "").strip()) if r.returncode else None
        except ErroDownload as e:
            motivo = str(e)
        if motivo is not None:
            log.warning("Não consegui baixar o chat; o trabalho continua, mas o chat pode estar ausente ou incompleto. Motivo: %s", motivo)
    return _tempos(pasta)


# De propósito diferente de cortes.tempo.relogio: o yt-dlp quer "H:MM:SS" sem zero à esquerda na hora.
def _relogio(s: float) -> str:
    s = int(max(0, s))
    h, r = divmod(s, 3600)
    m, seg = divmod(r, 60)
    return "%d:%02d:%02d" % (h, m, seg)


def baixar_trecho(info: dict, pasta: Path, n: int, ini: float, fim: float, cookies: str | None = None) -> Path:
    """Baixa so o trecho [ini, fim] com 2 s de folga de cada lado. O inicio real do arquivo e max(0, ini-2)."""
    destino_dir = Path(pasta) / "trechos"
    destino = destino_dir / ("%02d.mp4" % n)
    if destino.exists() and destino.stat().st_size > 100000:
        return destino
    destino_dir.mkdir(parents=True, exist_ok=True)
    a, b = max(0.0, ini - MARGEM), fim + MARGEM
    secao = "*%s-%s" % (_relogio(math.floor(a)), _relogio(math.ceil(b)))
    try:
        r = _ytdlp(["-f", FORMATO_VIDEO, "--download-sections", secao, "--force-keyframes-at-cuts",
                    "--merge-output-format", "mp4", "--remux-video", "mp4",
                    "-o", str(destino_dir / ("%02d.%%(ext)s" % n)), info["link"]], cookies, TEMPO_TRECHO)
        if r.returncode or not destino.exists():
            raise _erro_de(r, "baixar o trecho %d" % n)
    except ErroDownload:
        destino.unlink(missing_ok=True)  # parcial: a próxima tentativa não pode aproveitar
        raise
    return destino
