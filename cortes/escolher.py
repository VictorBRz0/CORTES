"""Escolha dos momentos e textos (gancho, título, post) pela IA da Anthropic."""
from __future__ import annotations

import dataclasses
import logging
import re
from importlib import resources
from typing import Any

import anthropic

from cortes.config import Config
from cortes.tipos import Momento, Transcricao

NOTA_MINIMA = 60
DUR_MIN, DUR_MAX = 15.0, 60.0
MAX_PALAVRAS_GANCHO = 7
MAX_TITULO = 45
MAX_POST = 300
HASHTAGS_MIN, HASHTAGS_MAX = 4, 6

log = logging.getLogger(__name__)

_LINGUAS = {
    "pt": "português", "en": "inglês", "es": "espanhol", "fr": "francês", "de": "alemão",
    "it": "italiano", "ja": "japonês", "ko": "coreano", "zh": "chinês", "ru": "russo",
}

PERGUNTAS = {
    "entende_em_3s": "Quem nunca viu o vídeo entende em três segundos?",
    "comeca_na_frase_que_arma": "Começa na frase que arma a cena (não em 'então', 'aí', 'tipo')?",
    "termina_no_ponto_alto": "Termina no ponto alto, sem a explicação que vem depois?",
    "uma_ideia_so": "É uma ideia só?",
    "funciona_traduzido": "Funciona traduzido para quem não conhece a pessoa?",
}
_SO_GRINGO = {"funciona_traduzido"}  # perguntas que só eliminam quando a fala está em outra língua
PONTOS = {  # campo: (máximo, critério) — a nota é a soma, calculada aqui
    "pontos_3s": (30, "Os três primeiros segundos prendem."),
    "sozinho": (25, "Se sustenta sozinho."),
    "ponto_alto": (25, "Tem um ponto alto claro."),
    "marca": (10, "Tem marca ALTO ou CHAT nas linhas do corte."),
    "compartilhavel": (10, "Dá vontade de comentar ou mandar para alguém."),
}

_CAMPOS_TEXTO = {
    "titulo": {"type": "string", "description": "Até 45 caracteres. Quem e o que acontece, sem entregar o final."},
    "gancho": {"type": "string", "description": "Até 7 palavras, MAIÚSCULAS, no máximo 1 emoji. Não entrega o final."},
    "post": {"type": "string", "description": "Até 300 caracteres, sem hashtags e sem crédito ao canal."},
    "hashtags": {"type": "array", "items": {"type": "string"}, "description": "De 4 a 6, sem '#'."},
}

FERRAMENTA_MOMENTOS = {
    "name": "registrar_momentos",
    "description": "Registra os candidatos a corte deste trecho (de zero a três). "
                   "Chame sempre, uma vez, mesmo com a lista vazia.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["momentos"],
        "properties": {"momentos": {"type": "array", "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["inicio", "fim", "tipo", "motivo", *PERGUNTAS, *PONTOS,
                         "titulo", "gancho", "post", "hashtags"],
            "properties": {
                "inicio": {"type": "string", "description": "hh:mm:ss exato da linha que arma a cena."},
                "fim": {"type": "string", "description": "hh:mm:ss exato da linha do ponto alto."},
                "tipo": {"type": "string", "description": "primeira reação, descoberta, surto, falha engraçada, "
                                                          "opinião forte, história curta ou com o chat."},
                "motivo": {"type": "string", "description": "Uma frase: por que funciona (ou por que é fraco)."},
                **{k: {"type": "boolean", "description": d} for k, d in PERGUNTAS.items()},
                **{k: {"type": "integer", "description": f"0 a {mx}. {d}"} for k, (mx, d) in PONTOS.items()},
                **_CAMPOS_TEXTO,
            },
        }}},
    },
}

FERRAMENTA_CORRECAO = {
    "name": "corrigir_textos",
    "description": "Devolve os textos corrigidos de um corte, dentro dos limites.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["titulo", "gancho", "post", "hashtags"],
        "properties": _CAMPOS_TEXTO,
    },
}

FERRAMENTAS = [FERRAMENTA_MOMENTOS, FERRAMENTA_CORRECAO]


class ErroEscolha(Exception):
    """Erro ao falar com a IA, com mensagem em português (nunca contém a chave)."""


# ---------------------------------------------------------------- prompt

def _modelo_prompt() -> str:
    return resources.files("cortes").joinpath("prompts/escolher.md").read_text(encoding="utf-8")


def _nome_lingua(codigo: str) -> str:
    return _LINGUAS.get((codigo or "").lower(), codigo or "desconhecida")


def _lingua2(codigo: str | None) -> str:
    return (codigo or "").strip().lower()[:2]


def _estrangeiro(lingua_origem: str | None, lingua_saida: str | None) -> bool:
    """A fala está numa língua diferente da saída? Língua desconhecida conta como a mesma."""
    origem, saida = _lingua2(lingua_origem), _lingua2(lingua_saida)
    return bool(origem and saida and origem != saida)


def _secao_estrangeiro() -> str:
    return resources.files("cortes").joinpath("prompts/escolher_estrangeiro.md").read_text(encoding="utf-8")


REGRA_PAPEL = (
    "A fala está em outra língua e o corte vai legendado para o público brasileiro: no gancho e "
    "no título, apresente a pessoa pelo papel quando ela não é conhecida no Brasil (\"BILIONÁRIO "
    "REVELA…\", \"PODCASTER GRINGO…\", \"STREAMER GRINGO…\"), com um papel tirado da fala ou "
    "dos dados do vídeo, nunca inventado (o papel da pessoa e o nome do canal podem vir dos dados "
    "do vídeo); nacionalidade só se for dita ou estiver nos dados do vídeo, e inglês não quer dizer "
    "americano. Se ela é famosa no Brasil, pode usar o nome. Quando precisar, o post explica em "
    "uma frase quem é a pessoa.")

REGRA_PAPEL_TEXTOS = (
    "A fala está em outra língua: no gancho e no título, siga a regra do papel da seção \"Quando a "
    "fala está em outra língua\" (apresente a pessoa pelo papel quando ela não é conhecida no Brasil).")


def montar_prompt(info: dict, lingua_origem: str, lingua_saida: str) -> str:
    canal = info.get("canal") or info.get("uploader") or info.get("channel") or "desconhecido"
    estrangeiro = _estrangeiro(lingua_origem, lingua_saida)
    trocas = {
        "{{SECAO_ESTRANGEIRO}}": _secao_estrangeiro() if estrangeiro else "",
        "{{REGRA_PAPEL_TEXTOS}}": REGRA_PAPEL_TEXTOS if estrangeiro else "",
        "{{CANAL}}": str(canal),
        "{{TITULO_VIDEO}}": str(info.get("titulo") or info.get("title") or "desconhecido"),
        "{{LINGUA_ORIGEM}}": _nome_lingua(lingua_origem),
        "{{LINGUA_SAIDA}}": _nome_lingua(lingua_saida),
    }
    texto = _modelo_prompt()
    for chave, valor in trocas.items():  # a seção vem primeiro: ela também usa {{LINGUA_SAIDA}}
        texto = texto.replace(chave, valor)
    return re.sub(r"\n{3,}", "\n\n", texto)


# ---------------------------------------------------------------- tempos

def _segundos(v: Any) -> float:
    """'hh:mm:ss', 'mm:ss' ou segundos (número ou texto) → segundos."""
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().strip("[]")
    if ":" in s:
        total = 0.0
        for parte in s.split(":"):
            total = total * 60 + float(parte)
        return total
    return float(s)


def _relogio(s: float) -> str:
    h, r = divmod(int(max(0.0, s)), 3600)
    m, seg = divmod(r, 60)
    return "%02d:%02d:%02d" % (h, m, seg)


def _frases(t: Transcricao) -> list[tuple[float, float]]:
    """Frases com tempo: quebra no fim de cada segmento e em pontuação final (. ! ? …)."""
    frases = []
    for s in t.segmentos:
        if not s.palavras:
            frases.append((s.ini, s.fim))
            continue
        ini = None
        for p in s.palavras:
            if ini is None:
                ini = p.ini
            if p.texto.strip().rstrip("\"')»”").endswith((".", "!", "?", "…")):
                frases.append((ini, p.fim))
                ini = None
        if ini is not None:
            frases.append((ini, s.palavras[-1].fim))
    return sorted(frases)


def _rotulado(t: Transcricao, tempo: float):
    """Segmento cuja linha nas janelas mostra este tempo ([hh:mm:ss] = início arredondado para baixo)."""
    rotulo = _relogio(tempo)
    return next((s for s in t.segmentos if _relogio(s.ini) == rotulo), None)


def _resolver_rotulos(m: Momento, t: Transcricao) -> Momento:
    """ini/fim nas bordas: a linha que a IA citou, senão a frase que contém o tempo."""
    frases = _frases(t)
    if not frases:
        return m
    ini, fim = m.ini, m.fim
    seg = _rotulado(t, ini)
    if seg is not None:
        ini = seg.ini
    else:
        dentro = [f for f in frases if f[0] <= ini <= f[1]]
        depois = [f for f in frases if f[0] >= ini]
        ini = dentro[0][0] if dentro else (depois[0][0] if depois else ini)

    seg = _rotulado(t, fim)
    if seg is not None and seg.fim > ini:
        fim = seg.fim
    else:
        dentro = [f for f in frases if f[0] <= fim <= f[1]]
        antes = [f for f in frases if ini < f[1] <= fim]
        fim = dentro[-1][1] if dentro else (antes[-1][1] if antes else fim)
    return dataclasses.replace(m, ini=ini, fim=fim)


def _limitar_duracao(m: Momento, t: Transcricao) -> Momento:
    """Reforça 15–60 s movendo o fim para uma borda de frase."""
    frases = _frases(t)
    ini, fim = m.ini, m.fim
    if frases and not DUR_MIN <= fim - ini <= DUR_MAX:
        bons = [f[1] for f in frases if ini + DUR_MIN <= f[1] <= ini + DUR_MAX]
        if bons:
            fim = max(bons) if fim - ini > DUR_MAX else min(bons)
        elif fim - ini > DUR_MAX:
            fim = ini + DUR_MAX
        else:
            fim = min(ini + DUR_MIN, frases[-1][1])
            ini = max(0.0, min(ini, fim - DUR_MIN))
    return dataclasses.replace(m, ini=ini, fim=fim)


def ajustar_bordas(m: Momento, t: Transcricao) -> Momento:
    """Início no começo da linha/frase de m.ini, fim no fim da linha/frase de m.fim; 15–60 s.

    m.ini/m.fim são os rótulos [hh:mm:ss] das janelas (o início do segmento arredondado
    para baixo): o segmento com esse rótulo vence; sem rótulo exato, vale a frase que contém o tempo.
    """
    return _limitar_duracao(_resolver_rotulos(m, t), t)


def _sobrepoe(a: Momento, b: Momento) -> bool:
    return a.ini < b.fim and b.ini < a.fim


# ---------------------------------------------------------------- textos

def _e_emoji(c: str) -> bool:
    o = ord(c)
    if 0x1F3FB <= o <= 0x1F3FF:  # tom de pele: faz parte do emoji anterior
        return False
    return o >= 0x1F000 or 0x2600 <= o <= 0x27BF or 0x2B00 <= o <= 0x2BFF


def _emojis(texto: str) -> list[int]:
    """Posições dos emojis (sequências unidas por ZWJ contam como um)."""
    pos = []
    for i, c in enumerate(texto):
        if _e_emoji(c) and not (i > 0 and texto[i - 1] == "‍"):
            pos.append(i)
    return pos


def validar_textos(m: Momento) -> list[str]:
    problemas = []
    if len(m.gancho.split()) > MAX_PALAVRAS_GANCHO:
        problemas.append(f"o gancho tem {len(m.gancho.split())} palavras (máximo {MAX_PALAVRAS_GANCHO})")
    if len(_emojis(m.gancho)) > 1:
        problemas.append(f"o gancho tem {len(_emojis(m.gancho))} emojis (máximo 1)")
    if len(m.titulo) > MAX_TITULO:
        problemas.append(f"o título tem {len(m.titulo)} caracteres (máximo {MAX_TITULO})")
    if len(m.post) > MAX_POST:
        problemas.append(f"o post tem {len(m.post)} caracteres (máximo {MAX_POST})")
    if not HASHTAGS_MIN <= len(m.hashtags) <= HASHTAGS_MAX:
        problemas.append(f"são {len(m.hashtags)} hashtags (precisa de {HASHTAGS_MIN} a {HASHTAGS_MAX})")
    return problemas


def _limpar_hashtags(tags: Any) -> list[str]:
    limpas: list[str] = []
    for h in tags or []:
        h = re.sub(r"\s+", "", str(h)).lstrip("#")
        if h and h.lower() not in (x.lower() for x in limpas):
            limpas.append(h)
    return limpas


def _normalizar(m: Momento) -> Momento:
    return dataclasses.replace(
        m, gancho=" ".join(m.gancho.split()).upper(), titulo=" ".join(m.titulo.split()),
        post=m.post.strip(), hashtags=_limpar_hashtags(m.hashtags))


def _cortar_em(texto: str, limite: int) -> str:
    if len(texto) <= limite:
        return texto
    corte = texto[: limite - 1]
    if " " in corte:
        corte = corte[: corte.rindex(" ")]
    return corte.rstrip(" ,;:-") + "…"


def _cortar_no_limite(m: Momento, canal: str) -> Momento:
    gancho = m.gancho
    emojis = _emojis(gancho)
    if len(emojis) > 1:
        gancho = "".join(c for i, c in enumerate(gancho) if i not in emojis[1:])
    gancho = " ".join(gancho.split()[:MAX_PALAVRAS_GANCHO])
    tags = m.hashtags[:HASHTAGS_MAX]
    if len(tags) < HASHTAGS_MIN:
        extras = [re.sub(r"[^\w]", "", canal).lower(), "cortes", "viral", "shorts", "clips"]
        tags = _limpar_hashtags(tags + [x for x in extras if x])[:HASHTAGS_MIN]
    return dataclasses.replace(m, gancho=gancho, titulo=_cortar_em(m.titulo, MAX_TITULO),
                               post=_cortar_em(m.post, MAX_POST), hashtags=tags)


# ---------------------------------------------------------------- API

def _chamar(cliente, **kw):
    try:
        return cliente.messages.create(**kw)
    except anthropic.AuthenticationError:
        raise ErroEscolha("A Anthropic recusou a chave. Confira 'anthropic_key' em "
                          "~/.cortes-virais/config.toml.") from None
    except anthropic.PermissionDeniedError:
        raise ErroEscolha("A chave da Anthropic não tem permissão para usar este modelo.") from None
    except anthropic.NotFoundError:
        raise ErroEscolha(f"O modelo '{kw.get('model')}' não foi encontrado na Anthropic. "
                          "Confira 'modelo' no arquivo de configuração.") from None
    except anthropic.RateLimitError:
        raise ErroEscolha("A Anthropic recusou por limite de uso ou de crédito. "
                          "Tente de novo em alguns minutos.") from None
    except anthropic.APIStatusError as e:
        raise ErroEscolha(f"A Anthropic devolveu um erro ({e.status_code}). "
                          "Tente de novo em alguns minutos.") from None
    except anthropic.APIConnectionError:
        raise ErroEscolha("Não consegui falar com a Anthropic (rede ou tempo esgotado). "
                          "Confira a internet e tente de novo.") from None
    except anthropic.APIError:
        raise ErroEscolha("Erro inesperado ao falar com a Anthropic.") from None


def _pedir_ferramenta(cliente, cfg: Config, sistema: list[dict], texto: str, ferramenta: str,
                      ferramentas: list[dict] | None = None) -> dict | None:
    """Uma pergunta à IA; devolve a entrada da ferramenta pedida (ou None). Tenta 2 vezes."""
    for _ in range(2):
        r = _chamar(cliente, model=cfg.modelo, max_tokens=16000, system=sistema, tools=ferramentas or FERRAMENTAS,
                    tool_choice={"type": "auto"}, messages=[{"role": "user", "content": texto}])
        if r.stop_reason == "refusal":
            return None
        if r.stop_reason != "max_tokens":
            for b in r.content:
                if b.type == "tool_use" and b.name == ferramenta and isinstance(b.input, dict):
                    return b.input
    return None


_LINHA_MARCADA = re.compile(r"^\[(\d+:\d\d:\d\d)\] ((?:ALTO\+\d+dB |CHAT x[\d.]+ )+)\| ", re.M)


def _tem_marca(janela: str, ini: float, fim: float) -> bool:
    """Alguma linha da janela entre os rótulos ini e fim tem marca ALTO ou CHAT?"""
    return any(ini <= _segundos(r[0]) <= fim for r in _LINHA_MARCADA.findall(janela))


def _candidato(d: dict, janela: str, estrangeiro: bool = False) -> Momento | None:
    """Candidato da IA → Momento; None se faltar campo ou alguma pergunta for não.

    `funciona_traduzido` só elimina quando a fala está em outra língua (`estrangeiro`); com a
    mesma língua, um "não" do modelo é ignorado.

    A nota é a soma dos pontos por critério (limitados ao máximo de cada um), calculada aqui;
    os pontos de marca só contam se as linhas do corte tiverem ALTO ou CHAT na janela.
    """
    try:
        if not all(d[k] is True for k in PERGUNTAS if estrangeiro or k not in _SO_GRINGO):
            return None
        ini, fim = _segundos(d["inicio"]), _segundos(d["fim"])
        pontos = {k: max(0.0, min(float(mx), float(d[k]))) for k, (mx, _) in PONTOS.items()}
        if not _tem_marca(janela, ini, fim):
            pontos["marca"] = 0.0
        m = Momento(n=0, ini=ini, fim=fim, nota=sum(pontos.values()), motivo=str(d.get("motivo", "")),
                    titulo=str(d["titulo"]), gancho=str(d["gancho"]), post=str(d["post"]),
                    hashtags=list(d.get("hashtags") or []))
    except (KeyError, TypeError, ValueError):
        return None
    return _normalizar(m) if fim > ini else None


def _trecho(t: Transcricao, m: Momento) -> str:
    return "\n".join(f"[{_relogio(s.ini)}] {s.texto.strip()}" for s in t.segmentos
                     if s.ini < m.fim and s.fim > m.ini)


def _corrigir(m: Momento, problemas: list[str], t: Transcricao, cliente, cfg: Config,
              sistema: list[dict], estrangeiro: bool = False) -> Momento:
    pedido = (
        "Os textos deste corte precisam ser refeitos:\n- " + "\n- ".join(problemas)
        + f"\n\nFala do corte (só isto entra no vídeo):\n{_trecho(t, m)}\n\nTextos atuais:\n"
        f"gancho: {m.gancho}\ntítulo: {m.titulo}\npost: {m.post}\nhashtags: {', '.join(m.hashtags)}\n\n"
        "Reescreva dentro dos limites, mantendo as mesmas regras e só com o que é dito nesta fala, "
        "e responda chamando a ferramenta `corrigir_textos`."
        + (f"\n\n{REGRA_PAPEL}" if estrangeiro else "")
    )
    d = _pedir_ferramenta(cliente, cfg, sistema, pedido, "corrigir_textos")
    if not d:
        return m
    try:
        novo = dataclasses.replace(m, titulo=str(d["titulo"]), gancho=str(d["gancho"]),
                                   post=str(d["post"]), hashtags=list(d["hashtags"]))
    except (KeyError, TypeError):
        return m
    return _normalizar(novo)


def escolher(janelas: list[str], t: Transcricao, info: dict, cfg: Config, lingua_saida: str,
             quantos: int, cliente=None) -> tuple[list[Momento], list[Momento]]:
    """Lê as janelas, devolve (mantidos, quase) ordenados por nota, já com textos válidos."""
    if cliente is None:
        cliente = anthropic.Anthropic(api_key=cfg.anthropic_key)
    sistema = [{"type": "text", "text": montar_prompt(info, t.lingua, lingua_saida),
                "cache_control": {"type": "ephemeral"}}]
    estrangeiro = _estrangeiro(t.lingua, lingua_saida)

    candidatos: list[tuple[Momento, bool]] = []  # (momento, encurtado pelas regras de duração)
    falhas = 0
    for janela in janelas:
        pedido = (janela + "\n\nEscolha de zero a três momentos deste trecho e responda "
                  "chamando a ferramenta `registrar_momentos`.")
        d = _pedir_ferramenta(cliente, cfg, sistema, pedido, "registrar_momentos")
        if d is None or not isinstance(d.get("momentos"), list):
            falhas += 1
            continue
        for bruto in d["momentos"]:
            m = _candidato(bruto, janela, estrangeiro) if isinstance(bruto, dict) else None
            if m is None or m.nota < NOTA_MINIMA:
                continue
            rotulado = _resolver_rotulos(m, t)
            final = _limitar_duracao(rotulado, t)
            mudou = final.ini != rotulado.ini or final.fim < rotulado.fim - 3
            candidatos.append((final, mudou))
    if janelas and falhas == len(janelas):
        raise ErroEscolha("A IA não respondeu no formato esperado em nenhuma parte do vídeo. "
                          "Tente de novo em alguns minutos.")
    if falhas:
        log.warning("%d de %d janelas sem resposta válida da IA", falhas, len(janelas))

    escolhidos: list[tuple[Momento, bool]] = []
    for m, mudou in sorted(candidatos, key=lambda c: c[0].nota, reverse=True):
        if not any(_sobrepoe(m, o) for o, _ in escolhidos):
            escolhidos.append((m, mudou))

    canal = str(info.get("canal") or info.get("uploader") or info.get("channel") or "")
    finais = []
    for i, (m, mudou) in enumerate(escolhidos, start=1):
        problemas = validar_textos(m)
        if mudou:
            problemas.insert(0, "o corte ficou mais curto que o trecho escolhido: gancho, título e "
                                "post precisam falar só do que está na fala abaixo")
        if problemas:
            m = _corrigir(m, problemas, t, cliente, cfg, sistema, estrangeiro)
            if validar_textos(m):
                m = _cortar_no_limite(m, canal)
        finais.append(dataclasses.replace(m, n=i))
    return finais[:quantos], finais[quantos:]
