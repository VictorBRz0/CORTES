"""Fonte e modelo de rosto: baixados uma vez para ~/.cortes-virais/assets (nada binário no repositório)."""
from __future__ import annotations

import os
from pathlib import Path

import httpx

FONTE = "Anton-Regular.ttf"
MODELO_ROSTO = "face_detection_yunet_2023mar.onnx"
URLS = {
    FONTE: ["https://raw.githubusercontent.com/google/fonts/main/ofl/anton/Anton-Regular.ttf"],
    MODELO_ROSTO: [
        "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/"
        "face_detection_yunet_2023mar.onnx",
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    ],
}
MINIMO = 20_000  # bytes: uma página de erro não passa disso


def pasta_padrao() -> Path:
    return Path.home() / ".cortes-virais" / "assets"


def pasta_de_recursos() -> Path:
    """A pasta dos recursos; a variável CORTES_ASSETS troca o lugar."""
    outra = os.environ.get("CORTES_ASSETS")
    return Path(outra).expanduser() if outra else pasta_padrao()


def _baixar(urls: list[str], destino: Path) -> bool:
    """Tenta cada endereço; grava só um arquivo completo (via .part). Devolve se conseguiu."""
    parcial = destino.with_name(destino.name + ".part")
    for url in urls:
        try:
            with httpx.stream("GET", url, follow_redirects=True, timeout=60) as r:
                if r.status_code != 200:
                    continue
                with open(parcial, "wb") as f:
                    for pedaco in r.iter_bytes():
                        f.write(pedaco)
            if parcial.stat().st_size >= MINIMO:
                parcial.replace(destino)
                return True
        except (httpx.HTTPError, OSError):
            pass
        parcial.unlink(missing_ok=True)
    return False


def garantir_recursos() -> Path:
    """Baixa o que faltar. Sem rede, segue assim mesmo: sem a fonte usa outra do sistema;
    sem o modelo de rosto, o layout automático vira o centralizado."""
    pasta = pasta_de_recursos()
    pasta.mkdir(parents=True, exist_ok=True)
    for nome, urls in URLS.items():
        destino = pasta / nome
        if not destino.exists():
            _baixar(urls, destino)
    return pasta
