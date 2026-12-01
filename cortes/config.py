"""Configuracao do Cortes Virais, lida de ~/.cortes-virais/config.toml."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

CAMINHO_PADRAO = Path.home() / ".cortes-virais" / "config.toml"
PASTA_SAIDA_PADRAO = Path.home() / "CortesVirais"


def pasta_casa() -> Path:
    """Pasta do programa: ~/.cortes-virais, ou CORTES_HOME (usado nos testes)."""
    return Path(os.environ.get("CORTES_HOME") or Path.home() / ".cortes-virais")


class ErroConfig(Exception):
    """Erro de configuracao, com mensagem em portugues."""


@dataclass
class Config:
    groq_key: str | None = field(repr=False)
    openai_key: str | None = field(repr=False)
    anthropic_key: str = field(repr=False)
    modelo: str = "claude-sonnet-5-5"
    transcritor: Literal["groq", "openai"] = "groq"
    pasta_saida: Path = PASTA_SAIDA_PADRAO


def carregar_config(caminho: Path | None = None) -> Config:
    caminho = Path(caminho) if caminho else CAMINHO_PADRAO
    try:
        with open(caminho, "rb") as f:
            dados = tomllib.load(f)
    except FileNotFoundError:
        raise ErroConfig(
            f"Arquivo de configuração não encontrado: {caminho}. "
            "Crie-o com suas chaves (groq_key, anthropic_key)."
        ) from None
    except tomllib.TOMLDecodeError as e:
        raise ErroConfig(f"Arquivo de configuração inválido ({caminho}): {e}") from None

    transcritor = dados.get("transcritor", "groq")
    if transcritor not in ("groq", "openai"):
        raise ErroConfig(
            f"transcritor deve ser 'groq' ou 'openai', não '{transcritor}'."
        )
    if not dados.get(f"{transcritor}_key"):
        raise ErroConfig(
            f"Falta a chave '{transcritor}_key' no arquivo {caminho} "
            f"(necessária para o transcritor '{transcritor}')."
        )
    if not dados.get("anthropic_key"):
        raise ErroConfig(f"Falta a chave 'anthropic_key' no arquivo {caminho}.")

    pasta = Path(dados["pasta_saida"]).expanduser() if "pasta_saida" in dados else PASTA_SAIDA_PADRAO
    return Config(
        groq_key=dados.get("groq_key") or None,
        openai_key=dados.get("openai_key") or None,
        anthropic_key=dados["anthropic_key"],
        modelo=dados.get("modelo", "claude-sonnet-5-5"),
        transcritor=transcritor,
        pasta_saida=pasta,
    )
