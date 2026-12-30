"""Imagens do texto na tela (gancho, título, legenda), o Estilo e a área segura."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, fields, replace
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from cortes.legendas import Bloco
from cortes.render import recursos

L, A = 1080, 1920
X_MIN, X_MAX = int(0.10 * L), int(0.90 * L)   # nada nos 10% da direita (e o mesmo na esquerda, para centralizar)
Y_MAX = int(0.88 * A) - 8                      # nada nos 12% de baixo
LARGURA_MAX = X_MAX - X_MIN
TOPO_GANCHO = int(0.08 * A)
TAMANHO_TITULO, TAMANHO_GANCHO = 62, 88
BRANCO, PRETO, TEXTO_TITULO = (255, 255, 255), (0, 0, 0), (17, 17, 17)

log = logging.getLogger(__name__)
_avisou_emoji = False  # o aviso da fonte de emoji sai uma vez por processo

FONTE_EMOJI = Path("/System/Library/Fonts/Apple Color Emoji.ttc")
TAMANHO_EMOJI = 160  # o único tamanho que a fonte de emoji da Apple desenha
_EMOJI = re.compile("([\U0001F000-\U0001FAFF⌀-⏿☀-➿⬀-⯿︎️‍⃣]+)")
FONTES_RESERVA = ["/System/Library/Fonts/Supplemental/Impact.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


@dataclass
class Estilo:
    cor_destaque: str = "#FFD60A"   # a palavra sendo dita e a caixa do título
    tamanho_legenda: int = 92
    palavras_por_bloco: int = 3
    altura_legenda: float = 0.68    # 0 = topo do vídeo, 1 = base
    maiusculas: bool = True


# Limites aceitos para cada campo do estilo (vale para estilo.json e para a página).
LIMITES_ESTILO = {"tamanho_legenda": (50, 140), "palavras_por_bloco": (1, 6), "altura_legenda": (0.3, 0.85)}
_COR = re.compile(r"^#[0-9A-Fa-f]{6}$")
_NOMES_ESTILO = {"cor_destaque": "Cor de destaque", "tamanho_legenda": "Tamanho da legenda",
                 "palavras_por_bloco": "Palavras por vez", "altura_legenda": "Altura da legenda",
                 "maiusculas": "Maiúsculas"}


def _valor_do_estilo(nome: str, v):
    """O valor normalizado do campo `nome`, ou ValueError (em português) se ele não serve."""
    base = getattr(Estilo(), nome)
    rotulo = _NOMES_ESTILO[nome]
    if nome == "cor_destaque":
        if not isinstance(v, str) or not _COR.match(v.strip()):
            raise ValueError("%s inválida: use uma cor no formato #RRGGBB." % rotulo)
        return v.strip().upper()
    if isinstance(base, bool):
        if not isinstance(v, bool):
            raise ValueError("%s: use verdadeiro ou falso." % rotulo)
        return v
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(base, int) and v != int(v)):
        raise ValueError("%s inválido: precisa ser um número." % rotulo)
    lo, hi = LIMITES_ESTILO[nome]
    if not lo <= v <= hi:
        raise ValueError("%s precisa ficar entre %s e %s." % (rotulo, lo, hi))
    return type(base)(v)


def validar_estilo(dado, base: Estilo | None = None) -> Estilo:
    """Versão estrita (para a página): campo desconhecido ou valor ruim levanta ValueError em português."""
    if not isinstance(dado, dict):
        raise ValueError("Estilo inválido.")
    desconhecidos = sorted(set(dado) - set(_NOMES_ESTILO))
    if desconhecidos:
        raise ValueError("Campo de estilo desconhecido: %s." % ", ".join(desconhecidos))
    return replace(base or Estilo(), **{k: _valor_do_estilo(k, v) for k, v in dado.items()})


def carregar_estilo(caminho: Path, base: Estilo | None = None) -> Estilo:
    """Lê estilo.json por cima de `base` (padrão: Estilo()); chaves desconhecidas ou valores ruins são ignorados."""
    base = base or Estilo()
    try:
        dado = json.loads(Path(caminho).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return base
    if not isinstance(dado, dict):
        return base
    troca = {}
    for f in fields(Estilo):
        if dado.get(f.name) is None:
            continue
        try:
            troca[f.name] = _valor_do_estilo(f.name, dado[f.name])
        except ValueError:
            continue
    return replace(base, **troca)


def cor(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


@lru_cache(maxsize=64)
def _fonte(caminho: str, tamanho: int):
    return ImageFont.truetype(caminho, tamanho)


def fonte(tamanho: int):
    for f in [str(recursos.pasta_de_recursos() / recursos.FONTE)] + FONTES_RESERVA:
        if Path(f).exists():
            return _fonte(f, tamanho)
    return ImageFont.load_default(size=tamanho)


# ---------- emoji ----------

def texto_visivel(texto: str) -> str:
    """O texto como vai ser desenhado: emoji que não dá para desenhar (sem a fonte, ou com ela quebrada) sai,
    em vez de virar quadradinho ou deixar um espaço duplo."""
    if not FONTE_EMOJI.exists():
        texto = _EMOJI.sub(" ", texto)
    else:
        texto = _EMOJI.sub(lambda m: m[0] if _largura(m[0], None, TAMANHO_TITULO) > 0 else " ", texto)
    return " ".join(texto.split())


def _pedacos(texto: str):
    return [(p, bool(_EMOJI.fullmatch(p))) for p in _EMOJI.split(texto) if p]


@lru_cache(maxsize=256)
def _emoji(pedaco: str, tam: int):
    """O pedaço de emoji na altura `tam` (imagem guardada em cache: não alterar), ou None se não der para desenhar."""
    global _avisou_emoji
    try:
        ef = ImageFont.truetype(str(FONTE_EMOJI), TAMANHO_EMOJI)
        w = max(1, int(ef.getlength(pedaco)))
        img = Image.new("RGBA", (w, int(TAMANHO_EMOJI * 1.2)), (0, 0, 0, 0))
        ImageDraw.Draw(img).text((0, 0), pedaco, font=ef, embedded_color=True)
        k = tam / TAMANHO_EMOJI
        return img.resize((max(1, int(w * k)), max(1, int(img.height * k))), Image.LANCZOS)
    except Exception as e:
        if not _avisou_emoji:
            _avisou_emoji = True
            log.warning("Não consegui desenhar emoji com a fonte %s; o texto vai sair sem eles. Motivo: %s", FONTE_EMOJI, e)
        return None


def _largura(texto: str, f, tam: int) -> float:
    total = 0.0
    for p, e in _pedacos(texto):
        if e:
            im = _emoji(p, tam)
            total += im.width if im else 0
        else:
            total += f.getlength(p)
    return total


def _desenhar(img, xy, texto, f, tam, preenche, borda=0):
    x, y = xy
    d = ImageDraw.Draw(img)
    for p, e in _pedacos(texto):
        if e:
            im = _emoji(p, tam)
            if im is not None:
                img.alpha_composite(im, (int(x), int(y + tam * 0.12)))
                x += im.width
        else:
            d.text((x, y), p, font=f, fill=preenche + (255,), stroke_width=borda, stroke_fill=PRETO + (255,))
            x += f.getlength(p)


def _maiusculas(texto: str, estilo: Estilo) -> str:
    return texto.upper() if estilo.maiusculas else texto


def _quebrar(texto, f, tam, largura):
    linhas, atual = [], ""
    for p in texto.split():
        tenta = (atual + " " + p).strip()
        if _largura(tenta, f, tam) <= largura or not atual:
            atual = tenta
        else:
            linhas.append(atual)
            atual = p
    return linhas + [atual]


# ---------- as imagens ----------

def imagem_da_legenda(bloco: Bloco, ativo: int | None, estilo: Estilo) -> np.ndarray:
    """Legenda RGBA. Com palavras: uma linha e a palavra `ativo` em destaque. Sem: a frase (até 2 linhas), toda branca."""
    if bloco.palavras:
        # palavra que não desenha nada (só emoji, sem fonte de emoji) sai, para não deixar um vão na linha
        tam = estilo.tamanho_legenda
        visiveis = [(i, w) for i, w in enumerate(_maiusculas(texto_visivel(p.texto), estilo) for p in bloco.palavras)
                    if _largura(w, fonte(tam), tam) > 0]
        linhas = [[w for _, w in visiveis] or [""]]
        ativo = next((k for k, (i, _) in enumerate(visiveis) if i == ativo), None)
    else:
        linhas = [_maiusculas(texto_visivel(x), estilo).split() for x in bloco.texto.split("\n")]
        linhas, ativo = [x for x in linhas if x] or [[""]], None
    tam = estilo.tamanho_legenda
    while True:
        f, borda = fonte(tam), max(6, tam // 10)
        espaco = f.getlength(" ")
        larguras = [[_largura(w, f, tam) for w in ln] for ln in linhas]
        totais = [sum(ls) + espaco * (len(ls) - 1) for ls in larguras]
        if max(totais) + 4 * borda <= LARGURA_MAX or tam <= 36:
            break
        tam -= 4
    alt_linha = int(tam * 1.2)
    img = Image.new("RGBA", (int(max(totais)) + 4 * borda, int(tam * 1.5) + alt_linha * (len(linhas) - 1) + 4 * borda), (0, 0, 0, 0))
    k = 0
    for i, ln in enumerate(linhas):
        x = 2 * borda + (max(totais) - totais[i]) / 2
        for j, w in enumerate(ln):
            preenche = cor(estilo.cor_destaque) if k == ativo else BRANCO
            _desenhar(img, (x, 2 * borda + i * alt_linha), w, f, tam, preenche, borda)
            x += larguras[i][j] + espaco
            k += 1
    return np.array(img)


def imagem_do_titulo(texto: str, estilo: Estilo) -> np.ndarray:
    """Título numa caixa da cor de destaque, até 2 linhas."""
    texto = _maiusculas(texto_visivel(texto), estilo)
    tam = TAMANHO_TITULO
    while True:
        f = fonte(tam)
        linhas = _quebrar(texto, f, tam, LARGURA_MAX - 100)
        if len(linhas) <= 2 or tam <= 36:
            break
        tam -= 4
    alt_linha = int(tam * 1.28)
    larg = min(LARGURA_MAX - 16, int(max(_largura(x, f, tam) for x in linhas)) + 72)
    alt = alt_linha * len(linhas) + 40
    img = Image.new("RGBA", (larg + 16, alt + 16), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((12, 12, larg + 12, alt + 12), radius=22, fill=(0, 0, 0, 110))  # sombra
    d.rounded_rectangle((4, 4, larg + 4, alt + 4), radius=22, fill=cor(estilo.cor_destaque) + (255,))
    for i, linha in enumerate(linhas):
        _desenhar(img, (4 + (larg - _largura(linha, f, tam)) / 2, 4 + 14 + i * alt_linha), linha, f, tam, TEXTO_TITULO)
    return np.array(img)


def imagem_do_gancho(texto: str, estilo: Estilo) -> np.ndarray:
    """Gancho dos 3 primeiros segundos: letras grandes, brancas com contorno, sempre em maiúsculas."""
    texto = texto_visivel(texto).upper()
    tam = TAMANHO_GANCHO
    while True:
        f, borda = fonte(tam), max(6, tam // 9)
        linhas = _quebrar(texto, f, tam, LARGURA_MAX - 4 * borda)
        if (len(linhas) <= 3 and max(_largura(x, f, tam) for x in linhas) + 4 * borda <= LARGURA_MAX) or tam <= 40:
            break
        tam -= 4
    alt_linha = int(tam * 1.2)
    larg = int(max(_largura(x, f, tam) for x in linhas))
    img = Image.new("RGBA", (larg + 4 * borda, int(tam * 1.5) + alt_linha * (len(linhas) - 1) + 4 * borda), (0, 0, 0, 0))
    for i, linha in enumerate(linhas):
        _desenhar(img, (2 * borda + (larg - _largura(linha, f, tam)) / 2, 2 * borda + i * alt_linha), linha, f, tam, BRANCO, borda)
    return np.array(img)


# ---------- onde cada um vai (canto de cima à esquerda), sempre dentro da área segura ----------

def _posicao(img: np.ndarray, cx: float, cy: float) -> tuple[int, int]:
    h, w = img.shape[:2]
    x0 = int(min(max(cx - w / 2, 0), X_MAX - w))
    y0 = int(min(max(cy - h / 2, 0), Y_MAX - h))
    return max(0, x0), max(0, y0)


def posicao_da_legenda(img: np.ndarray, estilo: Estilo) -> tuple[int, int]:
    return _posicao(img, L / 2, A * estilo.altura_legenda)


def posicao_do_titulo(img: np.ndarray, emenda: float) -> tuple[int, int]:
    return _posicao(img, L / 2, emenda)


def posicao_do_gancho(img: np.ndarray) -> tuple[int, int]:
    return _posicao(img, L / 2, TOPO_GANCHO + img.shape[0] / 2)
