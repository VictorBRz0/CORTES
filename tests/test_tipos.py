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
