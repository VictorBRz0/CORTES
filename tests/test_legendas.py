from types import SimpleNamespace

import pytest

from cortes import legendas as lg
from cortes.config import Config
from cortes.tipos import Momento, Palavra, Segmento, Transcricao


def _cfg():
    return Config(groq_key="g", openai_key=None, anthropic_key="sk-ant-x")


def _momento(ini=10.0, fim=40.0):
    return Momento(n=1, ini=ini, fim=fim, nota=80, motivo="", titulo="t", gancho="g", post="p", hashtags=[])


class Falso:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = []
        self.messages = self

    def create(self, **kw):
        self.chamadas.append(kw)
        return self.respostas.pop(0)


def _resp(segmentos):
    """segmentos: lista (um por segmento) de listas de (pt, origem)."""
    dado = {"segmentos": [{"pedacos": [{"pt": pt, "origem": o} for pt, o in seg]} for seg in segmentos]}
    b = SimpleNamespace(type="tool_use", id="t1", name="registrar_traducoes", input=dado)
    return SimpleNamespace(stop_reason="tool_use", content=[b])


def test_mesma_lingua():
    pal = [Palavra(f"w{i}", 10.0 + i * 0.3, 10.0 + i * 0.3 + 0.2) for i in range(7)]
    t = Transcricao("pt", [Segmento("w0 w1 w2 w3 w4 w5 w6", 10.0, 12.0, pal)])
    bl = lg.blocos_do_corte(_momento(), t, "pt", _cfg())
    assert [len(b.palavras) for b in bl] == [3, 3, 1]
    assert bl[0].ini == pytest.approx(0.0)
    assert bl[1].palavras[0].ini == pytest.approx(0.9)
    assert bl[0].texto == "w0 w1 w2"


def test_junta_numeros_e_quebra_por_pausa():
    pal = [Palavra("209", 10.0, 10.3), Palavra(".8", 10.3, 10.5), Palavra("km", 10.5, 10.7),
           Palavra("fim", 12.0, 12.2)]
    t = Transcricao("pt", [Segmento("x", 10.0, 12.2, pal)])
    bl = lg.blocos_do_corte(_momento(), t, "pt", _cfg())
    assert [b.texto for b in bl] == ["209.8 km", "fim"]


def _t_en():
    return Transcricao("en", [
        Segmento("Hello there my friend", 10.0, 12.0, []),
        Segmento("This is wild", 12.5, 14.0, []),
        Segmento("fora do corte", 90.0, 95.0, [])])


def _seg_believe():
    pal = [Palavra("I", 10.0, 10.2), Palavra("can't", 10.2, 10.5), Palavra("believe", 10.5, 10.9),
           Palavra("he", 11.2, 11.35), Palavra("did", 11.35, 11.6), Palavra("that.", 11.6, 12.0)]
    return Segmento("I can't believe he did that.", 10.0, 12.0, pal)


def _crescentes(bl, dur):
    for a, b in zip(bl, bl[1:]):
        assert a.fim <= b.ini + 1e-9
    for b in bl:
        assert 0.0 <= b.ini < b.fim <= dur + 1e-9
        assert b.palavras and b.palavras[0].ini == pytest.approx(b.ini)
        assert [p.texto for p in b.palavras] == b.texto.split()
        inis = [p.ini for p in b.palavras]
        assert inis == sorted(inis) and inis[-1] < b.fim


def test_pedacos_alinhados():
    bl = lg.alinhar_pedacos(_seg_believe(), [("Não acredito", "I can't believe"), ("que ele fez isso", "he did that")],
                            10.0, 30.0, por_bloco=4)
    assert [b.texto for b in bl] == ["Não acredito", "que ele fez isso"]
    assert bl[0].ini == pytest.approx(0.0) and bl[0].fim <= 1.2 + 1e-9
    assert bl[1].ini == pytest.approx(1.2) and bl[1].fim == pytest.approx(2.0)
    assert [len(b.palavras) for b in bl] == [2, 4]
    _crescentes(bl, 30.0)


def test_casamento_normalizado():
    bl = lg.alinhar_pedacos(_seg_believe(), [("Não acredito", '"i CANT believe,'), ("que ele fez", "He did"),
                                             ("isso", "THAT!")], 10.0, 30.0)
    assert [b.ini for b in bl] == pytest.approx([0.0, 1.2, 1.6])
    assert bl[-1].fim == pytest.approx(2.0)


def test_pedaco_que_nao_casa_fica_entre_vizinhos():
    bl = lg.alinhar_pedacos(_seg_believe(), [("Não acredito", "I can't believe"), ("que ele", "inventado"),
                                             ("fez isso", "did that")], 10.0, 30.0)
    assert bl[0].ini == pytest.approx(0.0)
    assert 0.0 < bl[1].ini < bl[2].ini == pytest.approx(1.35)
    _crescentes(bl, 30.0)


def test_origem_nao_casa_usa_proporcional():
    for pal in (_seg_believe().palavras, []):
        seg = Segmento("I can't believe he did that.", 10.0, 12.0, pal)
        bl = lg.alinhar_pedacos(seg, [("abc", "nada a ver"), ("abcdefghi", "outra coisa")], 10.0, 30.0)
        assert bl[0].ini == pytest.approx(0.0) and bl[-1].fim == pytest.approx(2.0)
        assert 0.3 < bl[1].ini < 1.0  # proporcional ao tamanho do texto
        _crescentes(bl, 30.0)


def test_segmento_de_uma_palavra_com_traducao_maior():
    seg = Segmento("Wow", 10.0, 10.4, [Palavra("Wow", 10.0, 10.4)])
    bl = lg.alinhar_pedacos(seg, [("Caramba, que coisa", "Wow"), ("mais louca", "Wow")], 10.0, 30.0)
    assert len(bl) >= 2
    assert bl[0].ini == pytest.approx(0.0) and bl[-1].fim <= 0.4 + 1e-9
    _crescentes(bl, 30.0)


def test_limite_de_palavras():
    t = Transcricao("en", [Segmento("that was crazy as hell", 10.0, 12.0, [])])
    f = Falso([_resp([[("isso foi muito louco mesmo", "that was crazy as hell")]])])
    bl = lg.blocos_do_corte(_momento(), t, "pt", _cfg(), palavras_por_bloco=3, cliente=f)
    assert len(bl) == 2 and all(len(b.texto.split()) <= 3 for b in bl)
    assert " ".join(b.texto for b in bl) == "isso foi muito louco mesmo"
    assert all(sum(len(w) for w in b.texto.split()) <= lg.LETRAS_POR_BLOCO for b in bl)
    assert bl[0].ini == pytest.approx(0.0) and bl[-1].fim == pytest.approx(2.0)
    _crescentes(bl, 30.0)


def test_limite_de_letras():
    bl = lg.alinhar_pedacos(_seg_believe(), [("inacreditavelmente absurdo", "I can't believe he did that")],
                            10.0, 30.0)
    assert [b.texto for b in bl] == ["inacreditavelmente", "absurdo"]


def test_traduzido():
    f = Falso([_resp([[("Olá, meu amigo", "Hello there my friend")], [("Isso é loucura", "This is wild")]])])
    bl = lg.blocos_do_corte(_momento(), _t_en(), "pt", _cfg(), cliente=f)
    assert [b.texto for b in bl] == ["Olá meu amigo", "Isso é loucura"]
    assert (bl[0].ini, bl[0].fim) == (0.0, 2.0)
    assert (bl[1].ini, bl[1].fim) == (2.5, 4.0)
    assert len(f.chamadas) == 1
    _crescentes(bl, 30.0)


def test_aspas_limpas():
    t = Transcricao("en", [Segmento("Damn", 10.0, 11.0, [])])
    f = Falso([_resp([[('"Caramba!"', "Damn")]])])
    bl = lg.blocos_do_corte(_momento(), t, "pt", _cfg(), cliente=f)
    assert [b.texto for b in bl] == ["Caramba!"]


def test_contagem_errada_tenta_de_novo():
    f = Falso([_resp([[("um só", "Hello")]]), _resp([[("a", "Hello")], [("b", "This")]])])
    bl = lg.blocos_do_corte(_momento(), _t_en(), "pt", _cfg(), cliente=f)
    assert [b.texto for b in bl] == ["a", "b"] and len(f.chamadas) == 2
    f = Falso([_resp([[("um só", "Hello")]]), _resp([[("a", "x")], []])])
    with pytest.raises(lg.ErroTraducao):
        lg.blocos_do_corte(_momento(), _t_en(), "pt", _cfg(), cliente=f)
    assert len(f.chamadas) == 2


def test_mesma_lingua_inalterado():
    f = Falso([])
    pal = [Palavra(f"w{i}", 10.0 + i * 0.3, 10.0 + i * 0.3 + 0.2) for i in range(4)]
    t = Transcricao("pt", [Segmento("w0 w1 w2 w3", 10.0, 12.0, pal)])
    bl = lg.blocos_do_corte(_momento(), t, "pt-BR", _cfg(), cliente=f)
    assert [b.texto for b in bl] == ["w0 w1 w2", "w3"] and f.chamadas == []
    assert bl[1].palavras == [Palavra("w3", pytest.approx(0.9), pytest.approx(1.1))]


def test_prompt_ptbr():
    f = Falso([_resp([[("a", "Hello")], [("b", "This")]])])
    lg.blocos_do_corte(_momento(), _t_en(), "pt", _cfg(), palavras_por_bloco=2, cliente=f)
    sistema = " ".join(x["text"] for x in f.chamadas[0]["system"])
    assert "português do Brasil" in sistema and "gírias" in sistema
    assert "2 palavras" in sistema and "18 letras" in sistema
    assert "Hello there my friend" in f.chamadas[0]["messages"][0]["content"]
    assert f.chamadas[0]["tools"][0]["input_schema"]["properties"]["segmentos"]


def test_pedacos_entre_segmentos_sem_sobreposicao():
    t = Transcricao("en", [Segmento("a b", 8.0, 11.0, [Palavra("a", 8.0, 9.0), Palavra("b", 10.5, 11.0)]),
                           Segmento("c", 10.8, 12.0, [Palavra("c", 10.8, 12.0)])])
    f = Falso([_resp([[("um", "a"), ("dois", "b")], [("três", "c")]])])
    bl = lg.blocos_do_corte(_momento(10.0, 11.5), t, "pt", _cfg(), cliente=f)
    assert [b.texto for b in bl] == ["dois", "três"]  # "um" foi falado antes do corte
    assert bl[0].ini == pytest.approx(0.5) and bl[-1].fim == pytest.approx(1.5)
    _crescentes(bl, 1.5)


def test_blocos_clampados_ao_corte():
    t = Transcricao("en", [Segmento("a b", 8.0, 12.0, [])])
    f = Falso([_resp([[("x", "a b")]])])
    bl = lg.blocos_do_corte(_momento(10.0, 11.0), t, "pt", _cfg(), cliente=f)
    assert (bl[0].ini, bl[0].fim) == (0.0, 1.0)


def test_palavra_sem_duracao_nao_perde_alinhamento():
    pal = [Palavra("I", 10.0, 10.2), Palavra("can't", 10.2, 10.5), Palavra("believe", 10.5, 10.9),
           Palavra("he", 11.2, 11.2), Palavra("did", 11.35, 11.6), Palavra("that", 11.6, 12.0)]
    seg = Segmento("I can't believe he did that", 10.0, 12.0, pal)
    bl = lg.alinhar_pedacos(seg, [("Não acredito", "I can't believe"), ("ele", "he"), ("fez isso", "did that")],
                            10.0, 30.0)
    assert [b.ini for b in bl] == pytest.approx([0.0, 1.2, 1.35])
    assert bl[1].fim == pytest.approx(1.35)
    _crescentes(bl, 30.0)


def test_pedaco_que_comeca_antes_do_corte_redistribui_palavras():
    t = Transcricao("en", [Segmento("one two three", 9.5, 10.5, [])])
    f = Falso([_resp([[("um dois três", "one two three")]])])
    bl = lg.blocos_do_corte(_momento(), t, "pt", _cfg(), cliente=f)
    assert len(bl) == 1 and bl[0].ini == 0.0 and bl[0].fim == pytest.approx(0.5)
    inis = [p.ini for p in bl[0].palavras]
    assert inis[0] == 0.0 and all(b - a > 0.05 for a, b in zip(inis, inis[1:])) and inis[-1] < 0.5


def test_prompt_ordem_enrolacao_e_emoji():
    texto = lg._prompt_traducao("en", "pt", 3)
    assert "dentro do pedaço" in texto and "sem emoji" in texto
    assert "enrolação" in texto and "origem do pedaço vizinho" in texto
