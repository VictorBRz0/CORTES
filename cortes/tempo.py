"""Formatação de tempo comum aos módulos que mostram rótulos [hh:mm:ss] para a IA."""
from __future__ import annotations


def relogio(s: float) -> str:
    """Segundos → 'hh:mm:ss' (arredonda para baixo; negativo vira 00:00:00)."""
    h, r = divmod(int(max(0.0, s)), 3600)
    m, seg = divmod(r, 60)
    return "%02d:%02d:%02d" % (h, m, seg)
