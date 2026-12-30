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


_NOMES_DE_TIPO = {
    bool: "um valor verdadeiro/falso",
    int: "um número",
    float: "um número",
    list: "uma lista",
    dict: "uma tabela",
}


def _validar_tipos(dados: dict, caminho: Path) -> None:
    """Todos os campos são texto. A mensagem nunca mostra o valor (pode ser uma chave)."""
    for campo in ("groq_key", "openai_key", "anthropic_key", "modelo", "transcritor", "pasta_saida"):
        if campo not in dados:
            continue
        valor = dados[campo]
        if not isinstance(valor, str):
            recebido = _NOMES_DE_TIPO.get(type(valor), "uma data/hora")
            raise ErroConfig(
                f"'{campo}' deve ser um texto entre aspas, não {recebido} (arquivo {caminho})."
            )
        if campo in ("modelo", "pasta_saida") and not valor.strip():
            raise ErroConfig(
                f"'{campo}' está vazio: escreva um texto entre aspas ou apague a linha "
                f"para usar o padrão (arquivo {caminho})."
            )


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
    except UnicodeDecodeError:
        raise ErroConfig(
            f"Arquivo de configuração não está em UTF-8 ({caminho}). "
            "Salve-o de novo escolhendo a codificação UTF-8."
        ) from None
    except tomllib.TOMLDecodeError as e:
        raise ErroConfig(f"Arquivo de configuração inválido ({caminho}): {e}") from None

    _validar_tipos(dados, caminho)
    transcritor = dados.get("transcritor", "groq")
    if transcritor not in ("groq", "openai"):
        raise ErroConfig(
            f"'transcritor' deve ser o texto 'groq' ou 'openai' (arquivo {caminho})."
        )
    if not dados.get(f"{transcritor}_key"):
        raise ErroConfig(
            f"Falta a chave '{transcritor}_key' no arquivo {caminho} "
            f"(necessária para o transcritor '{transcritor}')."
        )
    if not dados.get("anthropic_key"):
        raise ErroConfig(f"Falta a chave 'anthropic_key' no arquivo {caminho}.")

    try:
        pasta = Path(dados["pasta_saida"]).expanduser() if "pasta_saida" in dados else PASTA_SAIDA_PADRAO
    except RuntimeError:  # "~usuario" que não existe
        raise ErroConfig(
            f"'pasta_saida' deve ser um caminho de pasta válido, como \"~/CortesVirais\"; "
            f"o usuário depois do '~' não existe (arquivo {caminho})."
        ) from None
    return Config(
        groq_key=dados.get("groq_key") or None,
        openai_key=dados.get("openai_key") or None,
        anthropic_key=dados["anthropic_key"],
        modelo=dados.get("modelo", "claude-sonnet-5-5"),
        transcritor=transcritor,
        pasta_saida=pasta,
    )
