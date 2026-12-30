"""Sinais do áudio e do chat: onde o streamer gritou e onde o chat disparou."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from cortes.tipos import Pico

TAXA = 16000  # amostras por segundo analisadas
MIN_MENSAGENS_CHAT = 200  # abaixo disso, tratamos como "sem replay do chat"


def _audio_em_blocos(arquivo: Path, bloco: int = TAXA * 60):
    """Decodifica qualquer áudio/vídeo para 16 kHz mono e entrega em pedaços (int16)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg não encontrado. Instale o ffmpeg e tente de novo.")
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-i", str(arquivo),
           "-vn", "-ac", "1", "-ar", str(TAXA), "-f", "s16le", "-"]
    with tempfile.TemporaryFile() as erro:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=erro)
        terminou = False
        try:
            sobra = b""
            while True:
                dado = p.stdout.read(bloco * 2)
                if not dado:
                    break
                dado = sobra + dado
                n = len(dado) // 2 * 2
                sobra = dado[n:]
                if n:
                    yield np.frombuffer(dado[:n], dtype=np.int16)
            terminou = True
        finally:
            p.stdout.close()
            if not terminou:
                p.kill()  # fechado antes do fim: não é erro do ffmpeg
            p.wait()
        if terminou and p.returncode != 0:
            erro.seek(0, 2)
            erro.seek(max(0, erro.tell() - 1500))
            cauda = erro.read().decode("utf-8", errors="replace").strip()
            raise RuntimeError("Não consegui ler o áudio: " + cauda)


def volume_por_segundo(arquivo: Path) -> list[float]:
    """Nível de cada segundo em dB, no relógio do próprio áudio (nenhum segundo é pulado)."""
    niveis: list[float] = []
    resto = np.zeros(0, dtype=np.int16)
    for pedaco in _audio_em_blocos(arquivo):
        junto = np.concatenate([resto, pedaco])
        n = len(junto) // TAXA * TAXA
        if n:
            x = junto[:n].astype(np.float32) / 32768.0
            rms = np.sqrt((x.reshape(-1, TAXA) ** 2).mean(axis=1) + 1e-10)
            niveis.extend((20 * np.log10(rms)).round(1).tolist())
        resto = junto[n:]
    if len(resto) >= TAXA // 2:
        x = resto.astype(np.float32) / 32768.0
        niveis.append(round(float(20 * np.log10(np.sqrt((x ** 2).mean() + 1e-10))), 1))
    return niveis


def mediana_que_anda(x, meia: int) -> np.ndarray:
    """Mediana dos `meia` valores antes e depois de cada posição (nas pontas, só os que existem)."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    out = np.zeros(n)
    largura = 2 * meia + 1
    if n >= largura:  # o miolo tem a janela completa: vai de uma vez, em lotes para poupar memória
        janelas = np.lib.stride_tricks.sliding_window_view(x, largura)
        for i in range(0, len(janelas), 4096):
            lote = janelas[i:i + 4096]
            out[meia + i:meia + i + len(lote)] = np.median(lote, axis=1)
    for i in [*range(min(meia, n)), *range(max(n - meia, meia), n)]:  # as pontas, uma a uma
        out[i] = np.median(x[max(0, i - meia): i + meia + 1])
    return out


def juntar(marcas, vao: int, minimo: int) -> list[tuple[int, int]]:
    """Índices ligados -> (primeiro, último); junta buracos até `vao` e descarta trechos menores que `minimo`."""
    eventos: list[list[int]] = []
    for i in np.flatnonzero(marcas):
        i = int(i)
        if eventos and i - eventos[-1][1] <= vao:
            eventos[-1][1] = i
        else:
            eventos.append([i, i])
    return [(a, b) for a, b in eventos if b - a + 1 >= minimo]


def picos_de_volume(audio: Path) -> list[Pico]:
    """Momentos em que o volume ficou bem acima da mediana dos minutos em volta (valor = dB acima)."""
    volume = np.array(volume_por_segundo(Path(audio)))
    if not len(volume):
        return []
    sobra = volume - mediana_que_anda(volume, 150)
    falado = volume > np.percentile(volume, 40)
    limite = max(6.0, float(np.percentile(sobra[falado], 97))) if falado.any() else 6.0
    picos = []
    for a, b in juntar((sobra >= limite) & falado, 2, 1):
        trecho = sobra[a:b + 1]
        picos.append(Pico(t=float(a + int(np.argmax(trecho))), tipo="volume", valor=round(float(trecho.max()), 1),
                          ini=float(a), fim=float(b + 1)))
    return picos


def picos_de_chat(tempos: list[float]) -> list[Pico]:
    """Momentos em que o chat andou bem mais rápido que o normal (valor = múltiplo da taxa normal).
    `t` é o início da faixa de 10 s. Com menos de 200 mensagens devolve vazio (sem replay útil)."""
    if len(tempos) < MIN_MENSAGENS_CHAT:
        return []
    marcas = np.array(sorted(t for t in tempos if t >= 0), dtype=float)
    if len(marcas) < MIN_MENSAGENS_CHAT:
        return []
    ate = float(marcas.max())
    caixas = np.bincount((marcas // 10).astype(int), minlength=int(ate // 10) + 1).astype(float)
    normal = np.maximum(mediana_que_anda(caixas, 15), 1.0)
    vezes = caixas / normal
    minimo = max(5.0, float(np.percentile(caixas, 90)))
    caixas[0] = 0  # o que foi digitado antes da live começar cai no segundo zero
    picos = []
    for a, b in juntar((vezes >= 2.5) & (caixas >= minimo), 1, 1):
        picos.append(Pico(t=float(a * 10), tipo="chat", valor=round(float(vezes[a:b + 1].max()), 1),
                          ini=float(a * 10), fim=float((b + 1) * 10)))
    return picos
