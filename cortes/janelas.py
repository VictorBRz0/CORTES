"""A transcrição em janelas de texto, com as marcas ALTO e CHAT, para a IA ler."""
from __future__ import annotations

import math

from cortes.tipos import Pico, Transcricao

LEGENDA = ("ALTO+9dB = o streamer ficou 9 dB acima do normal daqueles minutos. "
           "CHAT x3.1 = o chat andou 3,1 vezes mais rápido.")


def _relogio(s: float) -> str:
    h, r = divmod(int(max(0.0, s)), 3600)
    m, seg = divmod(r, 60)
    return "%02d:%02d:%02d" % (h, m, seg)


def _encosta(p: Pico, ini: float, fim: float, depois: float) -> bool:
    """A frase (de `ini` a `fim`) encosta na sequência do pico? `depois` é a folga após a frase."""
    comeco = p.t if p.ini is None else p.ini
    final = p.t + 1 if p.fim is None else p.fim
    return comeco <= fim + depois and ini <= final


def _marca(ini: float, fim: float, picos: list[Pico]) -> str:
    m = ""
    v = [p.valor for p in picos if p.tipo == "volume" and _encosta(p, ini, fim, 1)]
    if v:
        m += "ALTO+%ddB " % math.floor(max(v) + 0.5)  # meio para cima (%.0f levaria 8,5 para 8)
    c = [p.valor for p in picos if p.tipo == "chat" and _encosta(p, ini, fim, 10)]  # o chat reage depois
    if c:
        m += "CHAT x%.1f " % max(c)
    return m + "| " if m else ""


def montar_janelas(t: Transcricao, picos: list[Pico], minutos: int = 12) -> list[str]:
    passo = minutos * 60
    total = max((s.fim for s in t.segmentos), default=0.0)
    n = max(1, math.ceil(total / passo))
    janelas = []
    for i in range(n):
        ini, fim = i * passo, (i + 1) * passo
        linhas = ["# Janela %d — %s a %s" % (i + 1, _relogio(ini), _relogio(min(fim, total))), "", LEGENDA, ""]
        for s in t.segmentos:
            if ini <= s.ini < fim:
                linhas.append("[%s] %s%s" % (_relogio(s.ini), _marca(s.ini, s.fim, picos), s.texto))
        janelas.append("\n".join(linhas) + "\n")
    return janelas
