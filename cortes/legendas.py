"""Blocos de legenda: palavra a palavra (mesma língua) ou tradução em pedaços sincronizados com a fala."""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass

from cortes import ia
from cortes.config import Config
from cortes.ia import nome_lingua as _nome_lingua
from cortes.tipos import Momento, Palavra, Segmento, Transcricao

LETRAS_POR_BLOCO = 18
PAUSA_MAX = 0.5
SOBRA_FINAL = 0.6
TENTATIVAS = 2
MIN_PEDACO = 0.25  # segundos mínimos por pedaço sem casamento antes de dividir com o vizinho
PASSO_MIN = 0.05  # distância mínima entre inícios de pedaços
MIN_TELA = 0.4  # tempo mínimo de um pedaço na tela, se houver vão até o próximo
FALA_MIN = 0.15  # duração mínima da fala de um pedaço casado (palavra com ini == fim)

_PEDACO = {
    "type": "object",
    "additionalProperties": False,
    "required": ["pt", "origem"],
    "properties": {"pt": {"type": "string"}, "origem": {"type": "string"}},
}
FERRAMENTA_TRADUCAO = {
    "name": "registrar_traducoes",
    "description": "Registra a tradução de cada trecho em pedaços curtos, um item por trecho, na mesma ordem.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["segmentos"],
        "properties": {"segmentos": {"type": "array", "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["pedacos"],
            "properties": {"pedacos": {"type": "array", "items": _PEDACO}},
        }}},
    },
}


class ErroTraducao(ia.ErroIA):
    """Erro ao traduzir as legendas, com mensagem em português (nunca contém a chave)."""


@dataclass
class Bloco:
    texto: str
    ini: float
    fim: float
    palavras: list[Palavra] | None = None  # None → frase inteira (legendas antigas)


def traduz(lingua_origem: str | None, lingua_saida: str | None) -> bool:
    """A legenda é traduzida? Só quando as duas línguas são conhecidas e diferentes (como na escolha)."""
    return ia.estrangeiro(lingua_origem, lingua_saida)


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


# ---------- tradução em pedaços ----------

def _texto_pedaco(texto: str) -> str:
    """Limpa o pedaço como no modo palavra a palavra: sem aspas e sem , . ; : no fim das palavras."""
    return " ".join(w for w in (_limpar(x).rstrip(",.;:") for x in texto.split()) if w)


def _letras(texto: str) -> int:
    return sum(len(w) for w in texto.split())


def _cabe(palavras: list[str], por_bloco: int) -> bool:
    return len(palavras) <= max(1, por_bloco) and (len(palavras) == 1 or sum(map(len, palavras)) <= LETRAS_POR_BLOCO)


def partir_pedaco(texto: str, por_bloco: int) -> list[str]:
    """Divide um pedaço longo no menor número de partes que cabem (≤ por_bloco palavras, ≤ 18 letras),
    sem cortar palavra, deixando as partes o mais parelhas possível."""
    ws = texto.split()
    if _cabe(ws, por_bloco):
        return [texto] if ws else []
    n = len(ws)
    # melhor[i] = (partes, maior parte em letras, cortes) para ws[:i]
    melhor: list[tuple[int, int, list[int]] | None] = [None] * (n + 1)
    melhor[0] = (0, 0, [])
    for i in range(1, n + 1):
        for j in range(max(0, i - max(1, por_bloco)), i):
            if melhor[j] is None or not _cabe(ws[j:i], por_bloco):
                continue
            k, mx, cortes = melhor[j]
            cand = (k + 1, max(mx, sum(map(len, ws[j:i]))), cortes + [i])
            if melhor[i] is None or cand[:2] < melhor[i][:2]:
                melhor[i] = cand
    cortes = [0] + melhor[n][2]
    return [" ".join(ws[a:b]) for a, b in zip(cortes, cortes[1:])]


def _norm(texto: str) -> str:
    return re.sub(r"[\W_]", "", texto.lower())


def _casar(origem: str, toks: list[str], desde: int) -> tuple[int, int] | None:
    """Índices (primeira, última) das palavras do segmento que formam `origem`, a partir de `desde`.

    Compara sem maiúsculas, pontuação e espaços, começando e terminando em fronteira de palavra
    ("209" + ".8" casa com "209.8"). Se não achar igual, aceita um casamento aproximado em que a
    maioria das palavras da origem aparece em sequência (paráfrase leve da IA).
    """
    alvo = _norm(origem)
    if not alvo:
        return None
    for i in range(desde, len(toks)):
        if not toks[i] or not alvo.startswith(toks[i]):
            continue
        acc = ""
        for j in range(i, len(toks)):
            acc += toks[j]
            if acc == alvo:
                return i, j
            if not alvo.startswith(acc):
                break
    o = [x for x in (_norm(w) for w in origem.split()) if x]
    resto = toks[desde:]
    if len(o) < 2 or not resto:
        return None
    blocos = [b for b in difflib.SequenceMatcher(None, o, resto, autojunk=False).get_matching_blocks() if b.size]
    if not blocos or sum(b.size for b in blocos) < 0.6 * len(o):
        return None
    i, j = desde + blocos[0].b, desde + blocos[-1].b + blocos[-1].size - 1
    return (i, j) if j - i + 1 <= 2 * len(o) + 2 else None


def _dividir(lo: float, hi: float, pesos: list[float]) -> list[float]:
    """Fronteiras (len(pesos)+1) dividindo [lo, hi] proporcionalmente aos pesos."""
    total = sum(pesos) or 1.0
    out, acc = [lo], 0.0
    for p in pesos:
        acc += p
        out.append(lo + (hi - lo) * acc / total)
    out[-1] = hi
    return out


def _peso(texto: str) -> float:
    return _letras(texto) + 1.0


def _tempos_casados(textos: list[str], origens: list[str], pal: list[Palavra],
                    s_ini: float, s_fim: float) -> list[tuple[float, float]] | None:
    """(início, fim da fala) de cada pedaço com texto, pelas palavras originais; None se não der para casar.

    Pedaços de texto vazio (`textos[k] == ""`) entram no casamento, mas somem no fim: o tempo deles
    fica com o pedaço anterior (ou, no começo do segmento, com o seguinte).
    """
    toks = [_norm(p.texto) for p in pal]
    ini: list[float | None] = []
    fala: list[float | None] = []
    desde = 0
    for o in origens:
        r = _casar(o, toks, desde)
        ini.append(pal[r[0]].ini if r else None)
        fala.append(pal[r[1]].fim if r else None)
        if r:
            desde = r[1] + 1
    casado = [x is not None for x in ini]
    if not any(casado):
        return None
    n, i = len(textos), 0
    while i < n:
        if casado[i]:
            i += 1
            continue
        j = i
        while j < n and not casado[j]:
            j += 1
        ant, prox = (i - 1 if i > 0 else None), (j if j < n else None)
        lo = fala[ant] if ant is not None else s_ini
        hi = ini[prox] if prox is not None else s_fim
        if hi - lo >= MIN_PEDACO * (j - i):
            grupo = list(range(i, j))  # cabem no vão entre os vizinhos casados
        elif ant is not None:
            grupo, lo = list(range(ant, j)), ini[ant]  # divide com o anterior
        elif prox is not None:
            grupo, hi = list(range(i, prox + 1)), fala[prox]  # divide com o seguinte
        else:
            return None
        fr = _dividir(lo, hi, [_peso(textos[k]) for k in grupo])
        for k, a, b in zip(grupo, fr, fr[1:]):
            ini[k], fala[k] = a, b
        i = j
    cheios = [k for k in range(n) if textos[k]]
    if not cheios:
        return None
    for k in range(n):  # pedaço vazio: o tempo dele vai para o vizinho
        if textos[k]:
            continue
        antes = [c for c in cheios if c < k]
        if antes:
            fala[antes[-1]] = max(fala[antes[-1]], fala[k])
        else:
            ini[cheios[0]] = min(ini[cheios[0]], ini[k])
    ini, fala = [ini[k] for k in cheios], [fala[k] for k in cheios]
    n = len(cheios)
    for k in range(n):  # palavra sem duração (ini == fim): empresta um pouco do vão até o próximo
        if fala[k] - ini[k] < FALA_MIN:
            teto = ini[k + 1] if k + 1 < n else max(s_fim, ini[k] + FALA_MIN)
            fala[k] = max(fala[k], min(ini[k] + FALA_MIN, teto))
    if any(b - a < PASSO_MIN for a, b in zip(ini, ini[1:])) or any(f <= a for a, f in zip(ini, fala)):
        return None
    return list(zip(ini, fala))


def _palavras_sinteticas(texto: str, ini: float, fim: float) -> list[Palavra]:
    ws = texto.split()
    fr = _dividir(ini, fim, [max(1, len(w)) for w in ws])
    return [Palavra(w, a, b) for w, a, b in zip(ws, fr, fr[1:])]


def alinhar_pedacos(seg: Segmento, pedacos: list[tuple[str, str]], m_ini: float, dur: float,
                    por_bloco: int = 3) -> list[Bloco]:
    """Pedaços (pt, origem) de um segmento → blocos com tempos relativos ao corte.

    Cada pedaço começa na primeira palavra original que ele traduz; os que não casam ficam entre
    os vizinhos, proporcionais ao tamanho do texto; se nada casar, o segmento todo é dividido
    proporcionalmente (do início da primeira palavra ao fim da última, quando há palavras).
    Pedaços que ficam sem texto depois da limpeza (",", '"..."') somem e o tempo deles vai para o
    vizinho. Pedaços acima do limite são divididos mantendo o seu tempo.
    """
    todos = [_texto_pedaco(pt) for pt, _ in pedacos]
    textos = [t for t in todos if t]
    if not textos:
        return []
    pal = [Palavra(p.texto, p.ini - m_ini, p.fim - m_ini) for p in seg.palavras]
    s_ini, s_fim = seg.ini - m_ini, seg.fim - m_ini
    if pal:
        p_ini, p_fim = min(p.ini for p in pal), max(p.fim for p in pal)
        if p_fim > p_ini:  # a fala, sem o silêncio em volta
            s_ini, s_fim = p_ini, p_fim
        else:  # palavras sem duração: o segmento, esticado até elas
            s_ini, s_fim = min(s_ini, p_ini), max(s_fim, p_fim)
    if s_fim <= s_ini:
        return []
    tempos = _tempos_casados(todos, [o for _, o in pedacos], pal, s_ini, s_fim)
    if tempos is None:
        fr = _dividir(s_ini, s_fim, [_peso(t) for t in textos])
        tempos = list(zip(fr, fr[1:]))
    blocos: list[Bloco] = []
    for k, (texto, (ini, fala)) in enumerate(zip(textos, tempos)):
        teto = tempos[k + 1][0] if k + 1 < len(tempos) else fala + SOBRA_FINAL  # _no_corte apara no próximo
        partes = partir_pedaco(texto, por_bloco)
        fim = min(teto, max(fala + SOBRA_FINAL, ini + MIN_TELA * len(partes)))
        if fala - ini >= MIN_TELA * len(partes):
            fr = _dividir(ini, min(fala, fim), [_peso(p) for p in partes])
        else:  # fala curta: cada parte ganha até MIN_TELA, usando o vão depois da fala
            fr = _dividir(ini, max(min(fala, fim), min(fim, ini + MIN_TELA * len(partes))), [1.0] * len(partes))
        for q, parte in enumerate(partes):
            p_ini, p_fala = fr[q], fr[q + 1]
            p_fim = p_fala if q + 1 < len(partes) else fim
            blocos.append(Bloco(parte, p_ini, p_fim, _palavras_sinteticas(parte, p_ini, p_fala)))
    return _no_corte(blocos, dur)


def _no_corte(blocos: list[Bloco], dur: float) -> list[Bloco]:
    """Prende ao corte [0, dur], sem sobreposição; some com o que ficou sem tempo."""
    blocos = sorted(blocos, key=lambda b: b.ini)
    out = []
    for i, b in enumerate(blocos):
        ini = max(0.0, b.ini)
        fim = min(dur, b.fim, blocos[i + 1].ini if i + 1 < len(blocos) else dur)
        if fim - ini < 0.01:
            continue
        r = lambda x: round(min(max(ini, x), fim), 3)  # noqa: E731
        pal = b.palavras or []
        if pal and b.ini < ini:  # começou antes do corte: espalha as palavras no que sobrou
            fala = pal[-1].fim if pal[-1].fim - ini >= PASSO_MIN * len(pal) else fim
            pal = _palavras_sinteticas(" ".join(p.texto for p in pal), ini, min(fim, fala))
        pal = [Palavra(p.texto, r(p.ini), r(p.fim)) for p in pal]
        out.append(Bloco(b.texto, r(ini), r(fim), pal or None))
    return out


def _prompt_traducao(de: str, para: str, por_bloco: int) -> str:
    n = max(1, por_bloco)
    if para == "pt":
        alvo = (f"Você legenda vídeos de {_nome_lingua(de)} para o português do Brasil, do jeito que um "
                "brasileiro fala no dia a dia.")
        estilo = (
            "- Português falado do Brasil: curto, natural e direto, como numa conversa entre amigos. Nada de "
            "tradução literal, nada de \"dublagem de filme antigo\" (\"cara\" sim, \"camarada\" não).\n"
            "- Adapte gírias e palavrões para o equivalente brasileiro, nunca ao pé da letra (\"dude\"/\"bro\" → "
            "\"mano\"; \"holy shit\" → \"puta merda\"; \"that's insane\" → \"isso é surreal\"; \"I'm dead\" → "
            "\"morri\"). Mantenha o tom: se a pessoa xinga, a legenda xinga.\n")
        trecho = "Dude, I can't believe he actually did that shit"
        exemplos = {
            1: [("Mano,", "Dude,"), ("inacreditável,", "I can't believe"), ("ele", "he"), ("fez", "actually did"),
                ("essa", "that"), ("porra", "shit")],
            2: [("Mano,", "Dude,"), ("não acredito,", "I can't believe"), ("ele fez", "he actually did"),
                ("essa porra", "that shit")],
            3: [("Mano, não acredito", "Dude, I can't believe"), ("que ele fez", "he actually did"),
                ("essa porra", "that shit")],
        }
    else:
        alvo = (f"Você legenda vídeos de {_nome_lingua(de)} para {_nome_lingua(para)}, do jeito que se fala no dia "
                "a dia.")
        estilo = (
            f"- {_nome_lingua(para).capitalize()} falado: curto, natural e direto, como numa conversa. Nada de "
            "tradução literal.\n"
            "- Adapte gírias e palavrões para o equivalente natural, nunca ao pé da letra. Mantenha o tom: se a "
            "pessoa xinga, a legenda xinga.\n")
        trecho = "Mano, não acredito que ele fez essa porra"
        exemplos = {
            1: [("Dude,", "Mano,"), ("unbelievable,", "não acredito"), ("he", "que ele"), ("did", "fez"),
                ("that", "essa"), ("shit", "porra")],
            2: [("Dude,", "Mano,"), ("no way,", "não acredito"), ("he did", "que ele fez"),
                ("that shit", "essa porra")],
            3: [("Dude, no way", "Mano, não acredito"), ("he actually did", "que ele fez"),
                ("that shit", "essa porra")],
        }
    palavras = "1 palavra" if n == 1 else f"{n} palavras"
    pedacos = json.dumps([{"pt": pt, "origem": o} for pt, o in exemplos[min(n, 3)]], ensure_ascii=False)
    exemplo = f"Trecho: {trecho}\nPedaços: {pedacos}"
    return (
        f"{alvo}\n\nRegras:\n{estilo}"
        "- Traduza o sentido da frase, não palavra por palavra. Pode reordenar as palavras só dentro do pedaço; "
        "os pedaços seguem a ordem da fala.\n"
        "- Pode cortar enrolação (\"you know\", \"like\", \"I mean\", \"tipo\", \"né\") quando não fizer "
        "falta, mas o trecho cortado entra na origem do pedaço vizinho, para as origens continuarem cobrindo a "
        "fala toda, na ordem.\n"
        "- Só texto, sem emoji.\n"
        "- Nomes (pessoas, marcas, lugares) e números ficam como estão; números em algarismos.\n"
        f"- Divida a tradução de cada trecho em pedaços de no máximo {palavras} e {LETRAS_POR_BLOCO} letras, sem "
        "cortar palavra, na ordem em que vão aparecer na tela (o campo `pt` é o texto da legenda).\n"
        "- Em cada pedaço, `origem` é o trecho exato da fala original que aquele pedaço traduz, copiado como "
        "está escrito no trecho. As origens seguem a ordem da fala, não se repetem e, juntas, cobrem a fala toda.\n"
        "- Todo trecho recebe pelo menos um pedaço; se for só ruído ou música, traduza a marcação "
        "(ex.: [Música]).\n"
        "- Devolva exatamente um item em `segmentos` por trecho, na mesma ordem, chamando a ferramenta "
        "`registrar_traducoes`. Não explique nada.\n\n"
        f"Exemplo (até {palavras} por pedaço):\n{exemplo}")


def _pedacos_validos(d: dict | None, quantos: int) -> list[list[tuple[str, str]]] | None:
    segs = d.get("segmentos") if isinstance(d, dict) else None
    if not isinstance(segs, list) or len(segs) != quantos:
        return None
    out = []
    for s in segs:
        ps = s.get("pedacos") if isinstance(s, dict) else None
        if not isinstance(ps, list) or not ps:
            return None
        if not all(isinstance(p, dict) and isinstance(p.get("pt"), str) and isinstance(p.get("origem"), str)
                   for p in ps):
            return None
        if not any(_texto_pedaco(p["pt"]) for p in ps):  # tudo vira vazio depois da limpeza
            return None
        out.append([(p["pt"], p["origem"]) for p in ps])
    return out


def _traduzir(textos: list[str], de: str, para: str, cfg: Config, cliente,
              por_bloco: int = 3) -> list[list[tuple[str, str]]]:
    """Uma chamada por corte: para cada trecho, a lista de pedaços (tradução, trecho original)."""
    sistema = [{"type": "text", "text": _prompt_traducao(de, para, por_bloco)}]
    pedido = "Trechos (um por linha numerada):\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(textos, 1))
    for _ in range(TENTATIVAS):
        d = ia.pedir_ferramenta(cliente, cfg, sistema, pedido, "registrar_traducoes", [FERRAMENTA_TRADUCAO],
                                erro=ErroTraducao)
        pedacos = _pedacos_validos(d, len(textos))
        if pedacos is not None:
            return pedacos
    raise ErroTraducao("A IA não devolveu a tradução das legendas completa. "
                       "Tente de novo em alguns minutos.")


def blocos_do_corte(m: Momento, t: Transcricao, lingua_saida: str, cfg: Config,
                    palavras_por_bloco: int = 3, cliente=None) -> list[Bloco]:
    """Blocos de legenda do corte, com tempos relativos ao início dele."""
    if not traduz(t.lingua, lingua_saida):
        return _blocos_palavra_a_palavra(m, t, palavras_por_bloco)
    segs = [s for s in t.segmentos if s.fim > m.ini and s.ini < m.fim and s.texto.strip()]
    if not segs:
        return []
    if cliente is None:
        cliente = ia.cliente(cfg)
    traducoes = _traduzir([" ".join(s.texto.split()) for s in segs], ia.lingua2(t.lingua),
                          ia.lingua2(lingua_saida), cfg, cliente, palavras_por_bloco)
    dur = m.fim - m.ini
    blocos = []
    for s, pedacos in zip(segs, traducoes):
        blocos += alinhar_pedacos(s, pedacos, m.ini, dur, palavras_por_bloco)
    return _no_corte(blocos, dur)
