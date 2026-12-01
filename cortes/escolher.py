"""Escolha dos momentos e textos (gancho, título, post) pela IA da Anthropic."""
from __future__ import annotations

import dataclasses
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

_LINGUAS = {
    "pt": "português", "en": "inglês", "es": "espanhol", "fr": "francês", "de": "alemão",
    "it": "italiano", "ja": "japonês", "ko": "coreano", "zh": "chinês", "ru": "russo",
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
            "required": ["inicio", "fim", "nota", "tipo", "motivo", "titulo", "gancho", "post", "hashtags"],
            "properties": {
                "inicio": {"type": "string", "description": "hh:mm:ss da linha que arma a cena."},
                "fim": {"type": "string", "description": "hh:mm:ss da linha do ponto alto."},
                "nota": {"type": "integer", "description": "0 a 100, pela tabela. Seja duro."},
                "tipo": {"type": "string", "description": "primeira reação, descoberta, surto, falha engraçada, "
                                                          "opinião forte, história curta ou com o chat."},
                "motivo": {"type": "string", "description": "Uma frase: por que funciona."},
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


def montar_prompt(info: dict, lingua_origem: str, lingua_saida: str) -> str:
    canal = info.get("uploader") or info.get("channel") or "desconhecido"
    trocas = {
        "{{CANAL}}": str(canal),
        "{{TITULO_VIDEO}}": str(info.get("title") or "desconhecido"),
        "{{LINGUA_ORIGEM}}": _nome_lingua(lingua_origem),
        "{{LINGUA_SAIDA}}": _nome_lingua(lingua_saida),
    }
    texto = _modelo_prompt()
    for chave, valor in trocas.items():
        texto = texto.replace(chave, valor)
    return texto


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


def ajustar_bordas(m: Momento, t: Transcricao) -> Momento:
    """Início no começo da frase que contém m.ini, fim no fim da frase que contém m.fim; 15–60 s."""
    frases = _frases(t)
    if not frases:
        return m
    ini, fim = m.ini, m.fim
    dentro = [f for f in frases if f[0] <= ini <= f[1]]
    depois = [f for f in frases if f[0] >= ini]
    ini = dentro[0][0] if dentro else (depois[0][0] if depois else ini)

    dentro = [f for f in frases if f[0] <= fim <= f[1]]
    antes = [f for f in frases if ini < f[1] <= fim]
    fim = dentro[-1][1] if dentro else (antes[-1][1] if antes else fim)

    if not DUR_MIN <= fim - ini <= DUR_MAX:
        bons = [f[1] for f in frases if ini + DUR_MIN <= f[1] <= ini + DUR_MAX]
        if bons:
            fim = max(bons) if fim - ini > DUR_MAX else min(bons)
        elif fim - ini > DUR_MAX:
            fim = ini + DUR_MAX
        else:
            fim = min(ini + DUR_MIN, frases[-1][1])
            ini = max(0.0, min(ini, fim - DUR_MIN))
    return dataclasses.replace(m, ini=ini, fim=fim)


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


def _pedir_ferramenta(cliente, cfg: Config, sistema: list[dict], texto: str, ferramenta: str) -> dict | None:
    """Uma pergunta à IA; devolve a entrada da ferramenta pedida (ou None). Tenta 2 vezes."""
    for _ in range(2):
        r = _chamar(cliente, model=cfg.modelo, max_tokens=16000, system=sistema, tools=FERRAMENTAS,
                    tool_choice={"type": "auto"}, messages=[{"role": "user", "content": texto}])
        if r.stop_reason == "refusal":
            return None
        if r.stop_reason != "max_tokens":
            for b in r.content:
                if b.type == "tool_use" and b.name == ferramenta and isinstance(b.input, dict):
                    return b.input
    return None


def _candidato(d: dict) -> Momento | None:
    try:
        ini, fim = _segundos(d["inicio"]), _segundos(d["fim"])
        nota = max(0.0, min(100.0, float(d["nota"])))
        m = Momento(n=0, ini=ini, fim=fim, nota=nota, motivo=str(d.get("motivo", "")),
                    titulo=str(d["titulo"]), gancho=str(d["gancho"]), post=str(d["post"]),
                    hashtags=list(d.get("hashtags") or []))
    except (KeyError, TypeError, ValueError):
        return None
    return _normalizar(m) if fim > ini else None


def _trecho(t: Transcricao, m: Momento) -> str:
    return "\n".join(f"[{_relogio(s.ini)}] {s.texto.strip()}" for s in t.segmentos
                     if s.ini < m.fim and s.fim > m.ini)


def _corrigir(m: Momento, problemas: list[str], t: Transcricao, cliente, cfg: Config,
              sistema: list[dict]) -> Momento:
    pedido = (
        "Os textos deste corte passaram dos limites:\n- " + "\n- ".join(problemas)
        + f"\n\nFala do corte:\n{_trecho(t, m)}\n\nTextos atuais:\n"
        f"gancho: {m.gancho}\ntítulo: {m.titulo}\npost: {m.post}\nhashtags: {', '.join(m.hashtags)}\n\n"
        "Reescreva dentro dos limites, mantendo as mesmas regras, e responda chamando a "
        "ferramenta `corrigir_textos`."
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

    candidatos: list[Momento] = []
    for janela in janelas:
        pedido = (janela + "\n\nEscolha de zero a três momentos deste trecho e responda "
                  "chamando a ferramenta `registrar_momentos`.")
        d = _pedir_ferramenta(cliente, cfg, sistema, pedido, "registrar_momentos")
        for bruto in (d or {}).get("momentos") or []:
            m = _candidato(bruto) if isinstance(bruto, dict) else None
            if m is not None and m.nota >= NOTA_MINIMA:
                candidatos.append(ajustar_bordas(m, t))

    escolhidos: list[Momento] = []
    for m in sorted(candidatos, key=lambda m: m.nota, reverse=True):
        if not any(_sobrepoe(m, o) for o in escolhidos):
            escolhidos.append(m)

    canal = str(info.get("uploader") or info.get("channel") or "")
    finais = []
    for i, m in enumerate(escolhidos, start=1):
        problemas = validar_textos(m)
        if problemas:
            m = _corrigir(m, problemas, t, cliente, cfg, sistema)
            if validar_textos(m):
                m = _cortar_no_limite(m, canal)
        finais.append(dataclasses.replace(m, n=i))
    return finais[:quantos], finais[quantos:]
