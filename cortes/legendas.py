"""Blocos de legenda: palavra a palavra (mesma língua) ou frase traduzida pela IA."""
from __future__ import annotations

import re
from dataclasses import dataclass

import anthropic

from cortes.config import Config
from cortes.escolher import ErroEscolha, _pedir_ferramenta
from cortes.tipos import Momento, Palavra, Transcricao

LETRAS_POR_BLOCO = 18
PAUSA_MAX = 0.5
SOBRA_FINAL = 0.6
MAX_LINHA = 32
TENTATIVAS = 2

_LINGUAS = {
    "pt": "português", "en": "inglês", "es": "espanhol", "fr": "francês", "de": "alemão",
    "it": "italiano", "ja": "japonês", "ko": "coreano", "zh": "chinês", "ru": "russo",
}

FERRAMENTA_TRADUCAO = {
    "name": "registrar_traducoes",
    "description": "Registra as traduções, uma por trecho, na mesma ordem e na mesma quantidade.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["traducoes"],
        "properties": {"traducoes": {"type": "array", "items": {"type": "string"}}},
    },
}


class ErroTraducao(Exception):
    """Erro ao traduzir as legendas, com mensagem em português (nunca contém a chave)."""


@dataclass
class Bloco:
    texto: str
    ini: float
    fim: float
    palavras: list[Palavra] | None = None  # None → frase inteira


def _lingua2(codigo: str) -> str:
    return (codigo or "").strip().lower()[:2]


def _limpar(w: str) -> str:
    return re.sub(r"[\"“”]", "", w).strip()


def juntar_numeros(palavras: list[Palavra]) -> list[Palavra]:
    """"209" + ".8" → "209.8" (o transcritor separa o número no ponto/vírgula)."""
    out: list[Palavra] = []
    for p in palavras:
        if out and re.match(r"^[.,]\d", p.texto):
            out[-1] = Palavra(out[-1].texto + p.texto, out[-1].ini, p.fim)
        else:
            out.append(p)
    return out


def grupos_de_legenda(palavras: list[Palavra], por_bloco: int = 3) -> list[list[Palavra]]:
    """Agrupa palavras: quebra por quantidade, letras, pausa > 0,5 s ou fim de frase."""
    grupos: list[list[Palavra]] = []
    atual: list[Palavra] = []
    fim_de_frase = False
    for p in palavras:
        w = _limpar(p.texto)
        item = Palavra(w.rstrip(",.;:"), p.ini, p.fim)
        if not item.texto:
            continue
        letras = sum(len(x.texto) for x in atual) + len(item.texto)
        if atual and (len(atual) >= por_bloco or letras > LETRAS_POR_BLOCO
                      or p.ini - atual[-1].fim > PAUSA_MAX or fim_de_frase):
            grupos.append(atual)
            atual = []
        fim_de_frase = bool(re.search(r"[.!?]$", w))
        atual.append(item)
    if atual:
        grupos.append(atual)
    return grupos


def quebrar_linhas(texto: str) -> str:
    """Até 2 linhas de ≤32 caracteres, quebrando na fronteira de palavra mais perto do meio.

    Se não couber em 2×32, mantém 2 linhas assim mesmo (o renderizador reduz a fonte).
    """
    texto = " ".join(texto.split())
    if len(texto) <= MAX_LINHA or " " not in texto:
        return texto
    palavras = texto.split(" ")
    cortes = []
    for i in range(1, len(palavras)):
        a, b = " ".join(palavras[:i]), " ".join(palavras[i:])
        cabe = len(a) <= MAX_LINHA and len(b) <= MAX_LINHA
        cortes.append((not cabe, abs(len(a) - len(texto) / 2), a, b))
    _, _, a, b = min(cortes)
    return f"{a}\n{b}"


def _blocos_palavra_a_palavra(m: Momento, t: Transcricao, por_bloco: int) -> list[Bloco]:
    dur = m.fim - m.ini
    palavras = [p for p in t.palavras() if p.fim > m.ini and p.ini < m.fim]
    palavras = [Palavra(p.texto, p.ini - m.ini, p.fim - m.ini) for p in juntar_numeros(palavras)]
    grupos = grupos_de_legenda(palavras, por_bloco)
    blocos = []
    for i, g in enumerate(grupos):
        g = [Palavra(p.texto, max(0.0, p.ini), min(dur, p.fim)) for p in g]
        proximo = grupos[i + 1][0].ini if i + 1 < len(grupos) else g[-1].fim + SOBRA_FINAL
        fim = min(dur, proximo, g[-1].fim + SOBRA_FINAL)
        blocos.append(Bloco(" ".join(p.texto for p in g), g[0].ini, max(fim, g[0].ini), g))
    return blocos


def _traduzir(textos: list[str], de: str, para: str, cfg: Config, cliente) -> list[str]:
    nome = lambda c: _LINGUAS.get(c, c or "desconhecida")  # noqa: E731
    sistema = [{"type": "text", "text": (
        f"Você traduz legendas de vídeo de {nome(de)} para {nome(para)}. Traduza cada trecho de forma "
        "natural e curta, como se fala, sem explicar nada. Devolva exatamente um item por trecho, na "
        "mesma ordem, chamando a ferramenta `registrar_traducoes`.")}]
    pedido = "Trechos (um por linha numerada):\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(textos, 1))
    for _ in range(TENTATIVAS):
        try:
            d = _pedir_ferramenta(cliente, cfg, sistema, pedido, "registrar_traducoes", [FERRAMENTA_TRADUCAO])
        except ErroEscolha as e:
            raise ErroTraducao(str(e)) from None
        tr = d.get("traducoes") if d else None
        if isinstance(tr, list) and len(tr) == len(textos) and all(isinstance(x, str) for x in tr):
            return tr
    raise ErroTraducao("A IA não devolveu a tradução das legendas na quantidade certa. "
                       "Tente de novo em alguns minutos.")


def blocos_do_corte(m: Momento, t: Transcricao, lingua_saida: str, cfg: Config,
                    palavras_por_bloco: int = 3, cliente=None) -> list[Bloco]:
    """Blocos de legenda do corte, com tempos relativos ao início dele."""
    if _lingua2(t.lingua) == _lingua2(lingua_saida):
        return _blocos_palavra_a_palavra(m, t, palavras_por_bloco)
    segs = [s for s in t.segmentos if s.fim > m.ini and s.ini < m.fim and s.texto.strip()]
    if not segs:
        return []
    if cliente is None:
        cliente = anthropic.Anthropic(api_key=cfg.anthropic_key)
    traducoes = _traduzir([" ".join(s.texto.split()) for s in segs],
                          _lingua2(t.lingua), _lingua2(lingua_saida), cfg, cliente)
    dur = m.fim - m.ini
    blocos = []
    for s, tr in zip(segs, traducoes):
        ini, fim = max(0.0, s.ini - m.ini), min(dur, s.fim - m.ini)
        if tr.strip() and fim > ini:
            blocos.append(Bloco(quebrar_linhas(tr), ini, fim, None))
    return blocos
