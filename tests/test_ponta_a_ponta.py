"""Teste de ponta a ponta com serviços reais. Só roda com CORTES_TESTE_REAL=1 e as chaves configuradas.

Links por variável de ambiente (um vídeo público curto, 5 a 10 min):
  CORTES_LINK_PT  vídeo em português
  CORTES_LINK_EN  vídeo em inglês (saída legendada em português, em pedaços curtos)
"""
import dataclasses
import json
import os
import subprocess
import uuid

import pytest

from cortes.config import ErroConfig, carregar_config
from cortes.trabalho import Trabalho, rodar

pytestmark = pytest.mark.real


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    if os.environ.get("CORTES_TESTE_REAL") != "1":
        pytest.skip("defina CORTES_TESTE_REAL=1 para rodar com serviços reais")
    try:
        c = carregar_config()
    except ErroConfig as e:
        pytest.skip("configuração indisponível: %s" % e)
    # estilo padrão (3 palavras por vez), sem o estilo salvo pelo dono na página
    monkeypatch.setenv("CORTES_HOME", str(tmp_path / "casa"))
    return dataclasses.replace(c, pasta_saida=tmp_path / "saida")


def _link(nome):
    link = os.environ.get(nome)
    if not link:
        pytest.skip("defina %s com o link de um vídeo público curto" % nome)
    return link


def _rodar(cfg, link):
    tr = Trabalho(id=uuid.uuid4().hex[:10], link=link, quantos=2, lingua_saida="pt")
    rodar(tr, cfg, lambda _tr: None)
    assert tr.estado == "pronto", tr.mensagem
    return tr


def _tamanho(mp4):
    saida = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
         "-of", "csv=p=0", str(mp4)], capture_output=True, text=True, check=True).stdout.strip()
    return tuple(int(x) for x in saida.split(","))


def _blocos(tr):
    """Todos os blocos de legenda de todos os cortes (legendas/NN.json)."""
    arquivos = sorted((tr.pasta / "legendas").glob("*.json"))
    assert arquivos, "nenhuma legenda gerada"
    blocos = []
    for arq in arquivos:
        do_corte = json.loads(arq.read_text(encoding="utf-8"))
        assert do_corte, "legenda vazia em %s" % arq.name
        blocos += do_corte
    return blocos


def _conferir_palavra_a_palavra(blocos):
    for b in blocos:
        assert b["palavras"], "bloco sem palavras (legenda em frase inteira): %r" % b["texto"]
        assert len(b["palavras"]) <= 3, "mais de 3 palavras no bloco: %r" % b["texto"]
        assert " ".join(p["texto"] for p in b["palavras"]) == b["texto"]


def test_video_em_portugues(cfg):
    tr = _rodar(cfg, _link("CORTES_LINK_PT"))
    cortes = tr.pasta / "cortes"
    mp4s = sorted(cortes.glob("*.mp4"))
    assert mp4s, "nenhum mp4 gerado"
    assert _tamanho(mp4s[0]) == (1080, 1920)
    txts = sorted(cortes.glob("*.txt"))
    assert txts and "#" in txts[0].read_text(encoding="utf-8")
    _conferir_palavra_a_palavra(_blocos(tr))


def test_video_em_ingles_legenda_traduzida_em_pedacos(cfg):
    tr = _rodar(cfg, _link("CORTES_LINK_EN"))
    blocos = _blocos(tr)
    _conferir_palavra_a_palavra(blocos)
    # Palavras sintéticas (da tradução) são coladas uma na outra; as da transcrição têm pausas entre si.
    for b in blocos:
        for antes, depois in zip(b["palavras"], b["palavras"][1:]):
            assert antes["fim"] == depois["ini"], "tempos não são os da tradução: %r" % b["texto"]
