import json

import pytest

from cortes.tipos import (
    Momento,
    Palavra,
    Segmento,
    Transcricao,
    nome_de_arquivo,
)


def _transcricao():
    p1, p2 = Palavra("oi", 0.0, 0.5), Palavra("gente", 0.5, 1.0)
    return Transcricao("pt", [Segmento("oi gente", 0.0, 1.0, [p1, p2])])


def test_transcricao_ida_e_volta():
    t = _transcricao()
    assert Transcricao.from_json(t.to_json()) == t


def test_palavras_achatadas():
    assert [p.texto for p in _transcricao().palavras()] == ["oi", "gente"]


def test_momento_camera_tupla():
    m = Momento(1, 0.0, 30.0, 9.0, "m", "t", "g", "p", ["#a"], camera=(1, 2, 3, 4))
    m2 = Momento.from_json(m.to_json())
    assert m2 == m
    assert m2.camera == (1, 2, 3, 4)
    assert Momento.from_json(Momento(1, 0, 1, 1, "", "", "", "", []).to_json()).camera is None


def test_nome_de_arquivo():
    assert nome_de_arquivo("Ele NÃO esperava/isso 😳") == "ele-nao-esperava-isso"


def test_nome_de_arquivo_limite():
    r = nome_de_arquivo("palavra " * 30)
    assert len(r) <= 60 and not r.endswith("-")


@pytest.mark.parametrize(
    "texto, esperado",
    [
        ("Straße", "strasse"),
        ("STRAẞE", "strasse"),
        ("Øl Łódź", "ol-lodz"),
        ("æther Œuvre", "aether-oeuvre"),
        ("Đặng ðe þor", "dang-de-thor"),
        ("ħal ı ŧa ŋ", "hal-i-ta-ng"),
        ("Ǿ ǽ", "o-ae"),
    ],
)
def test_nome_de_arquivo_translitera(texto, esperado):
    assert nome_de_arquivo(texto) == esperado


@pytest.mark.parametrize("texto", ["", "😳🔥", "Привет мир", "!!! ---"])
def test_nome_de_arquivo_vazio_vira_corte(texto):
    assert nome_de_arquivo(texto) == "corte"


def _json_momento(**extra):
    d = json.loads(Momento(1, 0.0, 30.0, 9.0, "m", "t", "g", "p", ["#a"]).to_json())
    d.update(extra)
    return json.dumps(d)


def test_momento_ignora_chaves_desconhecidas():
    m = Momento.from_json(_json_momento(campo_do_futuro=True, futuro={"x": 1}))
    assert m == Momento(1, 0.0, 30.0, 9.0, "m", "t", "g", "p", ["#a"])


@pytest.mark.parametrize("layout", ["xyz", "", None, 3, ["camera"]])
def test_momento_layout_invalido_vira_auto(layout):
    assert Momento.from_json(_json_momento(layout=layout)).layout == "auto"


@pytest.mark.parametrize("layout", ["auto", "camera", "cheia", "centro"])
def test_momento_layout_valido_mantido(layout):
    assert Momento.from_json(_json_momento(layout=layout)).layout == layout
