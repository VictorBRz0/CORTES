"""Monta o corte 1080x1920: enquadramento, gancho, título, legenda, áudio original e a folha de conferência."""
from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from cortes.legendas import Bloco
from cortes.render import textos
from cortes.render.layout import Plano, recortes
from cortes.tipos import Momento

L, A, FPS = 1080, 1920, 30
TAXA = 16000
DURACAO_GANCHO = 3.0
ENTRADA_GANCHO = 0.2  # segundos da escala 0,8 → 1,0
FOLGA_ALINHAR = 25.0
CERTEZA_MINIMA = 6.0
FALTA_TOLERADA = 0.5  # segundos de vídeo que podem faltar no fim do trecho sem aviso

log = logging.getLogger(__name__)


class TrechoSemVideo(RuntimeError):
    """O trecho baixado não tem nenhum quadro de vídeo para o corte."""


def _ffmpeg() -> str:
    f = shutil.which("ffmpeg")
    if not f:
        raise RuntimeError("ffmpeg não encontrado. Instale o ffmpeg e tente de novo.")
    return f


# ---------- onde o corte começa dentro do trecho baixado ----------

def audio(arquivo: Path, inicio: float | None = None, duracao: float | None = None) -> np.ndarray:
    """Som do arquivo em 16 kHz mono (int16)."""
    cmd = [_ffmpeg(), "-v", "error", "-nostdin"]
    if inicio is not None:
        cmd += ["-ss", "%.3f" % max(0.0, inicio)]
    cmd += ["-i", str(arquivo)]
    if duracao is not None:
        cmd += ["-t", "%.3f" % duracao]
    r = subprocess.run(cmd + ["-vn", "-ac", "1", "-ar", str(TAXA), "-f", "s16le", "-"], capture_output=True)
    if r.returncode != 0:
        log.warning("O ffmpeg não conseguiu ler o áudio de %s (código %d): %s", Path(arquivo).name, r.returncode,
                    r.stderr.decode("utf-8", "replace").strip()[-500:])
    return np.frombuffer(r.stdout[: len(r.stdout) // 2 * 2], dtype=np.int16)


def envelope(x: np.ndarray) -> np.ndarray:
    x = np.abs(x.astype(np.float32))
    n = len(x) // 160 * 160
    e = x[:n].reshape(-1, 160).mean(axis=1)  # 100 valores por segundo
    return (e - e.mean()) / (e.std() + 1e-9)


def alinhar(trecho: Path, audio_da_live: Path, pedido: float) -> tuple[float, float, float]:
    """Onde (segundos da live) o trecho baixado começa de verdade, casando o som dele com o da live.
    Devolve (começo, certeza, duração do som do trecho)."""
    som = audio(trecho)
    dur = len(som) / TAXA
    if len(som) < TAXA * 5:
        return pedido, 0.0, dur
    base = max(0.0, pedido - FOLGA_ALINHAR)
    x, y = envelope(som), envelope(audio(audio_da_live, base, dur + 2 * FOLGA_ALINHAR))
    if len(y) <= len(x):
        return pedido, 0.0, dur
    c = np.correlate(y, x, mode="valid") / len(x)
    k = int(np.argmax(c))
    certeza = float((c[k] - c.mean()) / (c.std() + 1e-9))
    if certeza < CERTEZA_MINIMA:
        return pedido, certeza, dur
    return base + k / 100.0, certeza, dur


def achar_t0(trecho: Path, audio_da_live: Path, ini: float, margem: float = 2.0) -> float:
    """Segundos, dentro do trecho, em que o momento `ini` (segundos da live) começa. O corte do download cai no
    keyframe, então o começo real do arquivo é achado pelo som; sem casar, usa a margem pedida."""
    reserva = min(margem, ini)
    comeco, certeza, dur = alinhar(trecho, audio_da_live, max(0.0, ini - margem))
    t0 = ini - comeco
    if certeza < CERTEZA_MINIMA or t0 < 0 or t0 > dur:
        return reserva
    return t0


def _tem_audio(arquivo: Path) -> bool:
    r = subprocess.run([_ffmpeg(), "-hide_banner", "-nostdin", "-i", str(arquivo)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return any("Stream #" in ln and "Audio:" in ln for ln in r.stderr.splitlines())


# ---------- codificador ----------

def _encoders() -> str:
    return subprocess.run([_ffmpeg(), "-hide_banner", "-encoders"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout


SOFTWARE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"]
_so_software = False  # vira True quando o VideoToolbox falha: o resto do processo usa libx264


@lru_cache(maxsize=1)
def codificador() -> list[str]:
    if "h264_videotoolbox" in _encoders():
        return ["-c:v", "h264_videotoolbox", "-b:v", "9M"]
    return list(SOFTWARE)


def codificador_atual() -> list[str]:
    return list(SOFTWARE) if _so_software else codificador()


# ---------- o que aparece quando ----------

def qual_texto(t: float, gancho: str, titulo: str) -> str | None:
    """Gancho de 0 a 3,0 s (se ligado); depois, ou desde 0 s sem gancho, o título fixo."""
    if gancho and t < DURACAO_GANCHO:
        return "gancho"
    return "titulo" if titulo else None


def escala_do_gancho(t: float) -> float:
    return 0.8 + 0.2 * min(1.0, max(0.0, t) / ENTRADA_GANCHO)


def _legenda_em(blocos: list[Bloco], t: float) -> tuple[int, int | None] | None:
    for i, b in enumerate(blocos):
        if b.ini - 0.03 <= t < b.fim:
            if not b.palavras:
                return i, None
            return i, max([k for k, p in enumerate(b.palavras) if p.ini - 0.03 <= t] or [0])
    return None


# ---------- a tela ----------

def _colar(tela: np.ndarray, rgba: np.ndarray, x0: int, y0: int) -> None:
    """Cola uma imagem RGBA com o canto de cima à esquerda em (x0, y0) da tela BGR."""
    h, w = rgba.shape[:2]
    x1, y1 = max(0, x0), max(0, y0)
    x2, y2 = min(tela.shape[1], x0 + w), min(tela.shape[0], y0 + h)
    if x2 <= x1 or y2 <= y1:
        return
    pedaco = rgba[y1 - y0:y2 - y0, x1 - x0:x2 - x0]
    alfa = pedaco[:, :, 3:4].astype(np.float32) / 255.0
    tela[y1:y2, x1:x2] = (tela[y1:y2, x1:x2] * (1 - alfa) + pedaco[:, :, 2::-1] * alfa).astype(np.uint8)


def _compor(quadro: np.ndarray, rc: dict, W: int, H: int) -> np.ndarray:
    tela = np.zeros((A, L, 3), np.uint8)
    if rc.get("fundo"):  # o mesmo vídeo, desfocado e escurecido, atrás
        cw = min(W, int(H * L / float(A)))
        f = cv2.resize(quadro[:, (W - cw) // 2:(W - cw) // 2 + cw], (L // 16, A // 16), interpolation=cv2.INTER_AREA)
        tela[:] = (cv2.resize(cv2.GaussianBlur(f, (0, 0), 3), (L, A), interpolation=cv2.INTER_LINEAR) * 0.45).astype(np.uint8)
    for chave in ("jogo", "topo"):
        if chave in rc:
            sx, sy, sw, sh, dx, dy, dw, dh = rc[chave]
            tela[dy:dy + dh, dx:dx + dw] = cv2.resize(quadro[sy:sy + sh, sx:sx + sw], (dw, dh),
                                                      interpolation=cv2.INTER_AREA if dw < sw else cv2.INTER_CUBIC)
    return tela


def _gancho_no_tempo(img: np.ndarray, t: float) -> tuple[np.ndarray, int, int]:
    """O gancho na escala do instante t, com o mesmo centro do gancho inteiro."""
    x0, y0 = textos.posicao_do_gancho(img)
    k = escala_do_gancho(t)
    if k < 1.0:
        h, w = img.shape[:2]
        nw, nh = max(1, int(w * k)), max(1, int(h * k))
        menor = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
        return menor, int(x0 + (w - nw) / 2), int(y0 + (h - nh) / 2)
    return img, x0, y0


def montar(trecho: Path, t0: float, dur: float, planos: list[Plano], blocos: list[Bloco], momento: Momento,
           estilo: textos.Estilo, saida: Path, folha: Path) -> None:
    """Grava o corte (H.264 + AAC, só o áudio original) e a folha de conferência com 6 quadros.
    Se o VideoToolbox falhar (comum em Mac Intel antigo), grava de novo com libx264 e passa a usá-lo.
    Vídeo que acaba antes do fim do corte gera um aviso; sem nenhum quadro para o corte, levanta TrechoSemVideo."""
    global _so_software
    cod = codificador_atual()
    codigo, erro, minis, falta = _gravar(trecho, t0, dur, planos, blocos, momento, estilo, saida, cod)
    if codigo != 0 and "h264_videotoolbox" in cod:
        _so_software = True
        codigo, erro, minis, falta = _gravar(trecho, t0, dur, planos, blocos, momento, estilo, saida, SOFTWARE)
    if codigo != 0:
        raise RuntimeError("O ffmpeg não conseguiu montar o corte: " + erro)
    if falta > FALTA_TOLERADA:
        log.warning("Faltam %s s de vídeo no trecho %s: o corte pode sair mais curto ou com a imagem congelada no fim.",
                    ("%.1f" % falta).replace(".", ","), Path(trecho).name)
    if minis:
        ok, dado = cv2.imencode(".jpg", np.hstack(minis), [cv2.IMWRITE_JPEG_QUALITY, 88])
        if ok:
            Path(folha).write_bytes(dado.tobytes())


def _gravar(trecho: Path, t0: float, dur: float, planos: list[Plano], blocos: list[Bloco], momento: Momento,
            estilo: textos.Estilo, saida: Path, cod: list[str]) -> tuple[int, str, list[np.ndarray], float]:
    """Desenha os quadros e manda para o ffmpeg.
    Devolve (código de saída, fim do stderr, miniaturas, segundos de vídeo que faltaram no fim)."""
    cap = cv2.VideoCapture(str(trecho))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if not W or not H:
        cap.release()
        raise RuntimeError("Não consegui ler o vídeo do trecho: %s" % Path(trecho).name)
    planos = planos or [Plano(0.0, 0.0, "centro")]
    rcs = [recortes(p, W, H) for p in planos]
    total = max(1, int(round(dur * FPS)))
    dur_real = total / float(FPS)
    if not _tem_audio(trecho):
        cap.release()
        raise RuntimeError("O trecho baixado não tem áudio.")
    som = "loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:d=0.04,afade=t=out:st=%.3f:d=0.1" % max(0.0, dur_real - 0.1)
    cmd = [_ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "%dx%d" % (L, A), "-r", str(FPS),
           "-i", "-", "-ss", "%.3f" % t0, "-t", "%.3f" % dur_real, "-i", str(trecho),
           "-map", "0:v", "-map", "1:a:0", "-af", som] + cod + [
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
           "-shortest", str(saida)]
    img_gancho = textos.imagem_do_gancho(momento.gancho, estilo) if momento.gancho else None
    img_titulo = textos.imagem_do_titulo(momento.titulo, estilo) if momento.titulo else None
    cache: dict = {}
    guardar = {int(total * (i + 0.5) / 6): None for i in range(6)}
    primeiro, ultimo = int(round(t0 * fps)), int(round(t0 * fps + (total - 1) * fps / FPS))  # quadros da fonte
    lido, quadro = -1, None
    with tempfile.TemporaryFile() as erro:
        enc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=erro)
        try:
            atual, mini_antes = 0, None
            for k in range(total):
                t = k / float(FPS)
                alvo = int(round(t0 * fps + k * fps / FPS))
                while lido < alvo:
                    ok, q = cap.read()
                    if not ok:
                        break
                    quadro, lido = q, lido + 1
                if lido < primeiro:  # o vídeo acaba antes de o corte começar
                    break
                if atual + 1 < len(planos):  # a tela mudou? (corte seco aqui, ou na olhada que viu a mudança)
                    prox = planos[atual + 1]
                    mini = cv2.resize(cv2.cvtColor(quadro, cv2.COLOR_BGR2GRAY), (64, 36), interpolation=cv2.INTER_AREA).astype(np.float32)
                    virou = mini_antes is not None and t > prox.entre and float(np.abs(mini - mini_antes).mean()) > 22
                    mini_antes = mini
                    if virou or t >= prox.de:
                        atual += 1
                tela = _compor(quadro, rcs[atual], W, H)
                qual = qual_texto(t, momento.gancho, momento.titulo)
                if qual == "gancho":
                    _colar(tela, *_gancho_no_tempo(img_gancho, t))
                elif qual == "titulo":
                    _colar(tela, img_titulo, *textos.posicao_do_titulo(img_titulo, rcs[atual]["emenda"]))
                achado = _legenda_em(blocos, t)
                if achado is not None:
                    if achado not in cache:
                        cache[achado] = textos.imagem_da_legenda(blocos[achado[0]], achado[1], estilo)
                    _colar(tela, cache[achado], *textos.posicao_da_legenda(cache[achado], estilo))
                if k in guardar:
                    guardar[k] = cv2.resize(tela, (360, 640), interpolation=cv2.INTER_AREA)
                enc.stdin.write(tela.tobytes())
        except BrokenPipeError:
            pass
        finally:
            # o -shortest pode fechar o cano antes do fim: conta o que o vídeo ainda tinha
            while lido < ultimo and cap.grab():
                lido += 1
            cap.release()
            try:
                enc.stdin.close()
            except BrokenPipeError:
                pass
            enc.wait()
        if lido < primeiro:
            Path(saida).unlink(missing_ok=True)
            raise TrechoSemVideo("Nenhum quadro de vídeo para o corte no trecho %s. Clique em Regerar corte (ou Tentar de novo): o trecho vai ser baixado outra vez."
                               % Path(trecho).name)
        texto = ""
        if enc.returncode != 0:
            erro.seek(0, 2)
            erro.seek(max(0, erro.tell() - 1500))
            texto = erro.read().decode("utf-8", "replace").strip()
    return enc.returncode, texto, [m for m in guardar.values() if m is not None], (ultimo - lido) / fps
