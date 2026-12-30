"""Tipos compartilhados entre as etapas do pipeline."""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Literal


@dataclass
class Palavra:
    texto: str
    ini: float
    fim: float


@dataclass
class Segmento:
    texto: str
    ini: float
    fim: float
    palavras: list[Palavra] = field(default_factory=list)


@dataclass
class Transcricao:
    lingua: str
    segmentos: list[Segmento] = field(default_factory=list)

    def palavras(self) -> list[Palavra]:
        return [p for s in self.segmentos for p in s.palavras]

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, texto: str) -> Transcricao:
        d = json.loads(texto)
        return cls(
            lingua=d["lingua"],
            segmentos=[
                Segmento(
                    texto=s["texto"],
                    ini=s["ini"],
                    fim=s["fim"],
                    palavras=[Palavra(**p) for p in s["palavras"]],
                )
                for s in d["segmentos"]
            ],
        )


@dataclass
class Pico:
    t: float  # volume: o segundo mais alto; chat: o começo da primeira faixa de 10 s
    tipo: Literal["volume", "chat"]
    valor: float
    ini: float | None = None  # a sequência inteira, em segundos, de `ini` até `fim`
    fim: float | None = None  # (None em picos sem sequência: vale só o `t`)


@dataclass
class Momento:
    n: int
    ini: float
    fim: float
    nota: float
    motivo: str
    titulo: str
    gancho: str
    post: str
    hashtags: list[str]
    layout: Literal["auto", "camera", "cheia", "centro"] = "auto"
    camera: tuple[int, int, int, int] | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, texto: str) -> Momento:
        d = json.loads(texto)
        if d.get("camera") is not None:
            d["camera"] = tuple(d["camera"])
        return cls(**d)


def nome_de_arquivo(texto: str) -> str:
    """Slug seguro: sem acento, sem emoji, minusculas, hifens, ate 60 chars."""
    sem_acento = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    palavras = re.findall(r"[a-z0-9]+", sem_acento.lower())
    return "-".join(palavras)[:60].rstrip("-")
