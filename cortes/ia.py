"""Conversa com a IA da Anthropic: cliente, chamada com erros em português e pedido de ferramenta."""
from __future__ import annotations

import anthropic

from cortes.config import Config

LINGUAS = {
    "pt": "português", "en": "inglês", "es": "espanhol", "fr": "francês", "de": "alemão",
    "it": "italiano", "ja": "japonês", "ko": "coreano", "zh": "chinês", "ru": "russo",
}
MAX_TOKENS = 16000
TENTATIVAS = 2


class ErroIA(Exception):
    """Erro ao falar com a IA, com mensagem em português (nunca contém a chave)."""


def cliente(cfg: Config) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=cfg.anthropic_key)


def lingua2(codigo: str | None) -> str:
    return (codigo or "").strip().lower()[:2]


def nome_lingua(codigo: str | None) -> str:
    return LINGUAS.get((codigo or "").lower(), codigo or "desconhecida")


def estrangeiro(lingua_origem: str | None, lingua_saida: str | None) -> bool:
    """A fala está numa língua diferente da saída? Língua desconhecida conta como a mesma."""
    origem, saida = lingua2(lingua_origem), lingua2(lingua_saida)
    return bool(origem and saida and origem != saida)


def chamar(cli, erro: type[Exception] = ErroIA, **kw):
    """cli.messages.create(**kw), trocando os erros da Anthropic por `erro` com mensagem em português."""
    try:
        return cli.messages.create(**kw)
    except anthropic.AuthenticationError:
        raise erro("A Anthropic recusou a chave. Confira 'anthropic_key' em "
                   "~/.cortes-virais/config.toml.") from None
    except anthropic.PermissionDeniedError:
        raise erro("A chave da Anthropic não tem permissão para usar este modelo.") from None
    except anthropic.NotFoundError:
        raise erro(f"O modelo '{kw.get('model')}' não foi encontrado na Anthropic. "
                   "Confira 'modelo' no arquivo de configuração.") from None
    except anthropic.RateLimitError:
        raise erro("A Anthropic recusou por limite de uso ou de crédito. "
                   "Tente de novo em alguns minutos.") from None
    except anthropic.APIStatusError as e:
        raise erro(f"A Anthropic devolveu um erro ({e.status_code}). "
                   "Tente de novo em alguns minutos.") from None
    except anthropic.APIConnectionError:
        raise erro("Não consegui falar com a Anthropic (rede ou tempo esgotado). "
                   "Confira a internet e tente de novo.") from None
    except anthropic.APIError:
        raise erro("Erro inesperado ao falar com a Anthropic.") from None


def pedir_ferramenta(cli, cfg: Config, sistema: list[dict], texto: str, ferramenta: str,
                     ferramentas: list[dict], erro: type[Exception] = ErroIA) -> dict | None:
    """Uma pergunta à IA; devolve a entrada da ferramenta pedida (ou None). Tenta 2 vezes; recusa encerra."""
    for _ in range(TENTATIVAS):
        r = chamar(cli, erro, model=cfg.modelo, max_tokens=MAX_TOKENS, system=sistema, tools=ferramentas,
                   tool_choice={"type": "auto"}, messages=[{"role": "user", "content": texto}])
        if r.stop_reason == "refusal":
            return None
        if r.stop_reason != "max_tokens":
            for b in r.content:
                if b.type == "tool_use" and b.name == ferramenta and isinstance(b.input, dict):
                    return b.input
    return None
