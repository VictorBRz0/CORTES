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


def _resp(traducoes):
    b = SimpleNamespace(type="tool_use", id="t1", name="registrar_traducoes", input={"traducoes": traducoes})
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


def test_traduzido():
    f = Falso([_resp(["Olá, meu amigo", "Isso é loucura"])])
    bl = lg.blocos_do_corte(_momento(), _t_en(), "pt", _cfg(), cliente=f)
    assert len(bl) == 2 and all(b.palavras is None for b in bl)
    assert (bl[0].ini, bl[0].fim) == (0.0, 2.0)
    assert (bl[1].ini, bl[1].fim) == (2.5, 4.0)
    assert bl[0].texto == "Olá, meu amigo"
    assert len(f.chamadas) == 1


def test_traducao_contagem_errada():
    f = Falso([_resp(["um só"]), _resp(["um só"])])
    with pytest.raises(lg.ErroTraducao):
        lg.blocos_do_corte(_momento(), _t_en(), "pt", _cfg(), cliente=f)
    assert len(f.chamadas) == 2


def test_traducao_contagem_errada_depois_certa():
    f = Falso([_resp(["um só"]), _resp(["a", "b"])])
    bl = lg.blocos_do_corte(_momento(), _t_en(), "pt", _cfg(), cliente=f)
    assert [b.texto for b in bl] == ["a", "b"]


def test_quebra_em_duas_linhas():
    assert lg.quebrar_linhas("curto") == "curto"
    txt = "esta é uma frase bem mais comprida que cabe em duas linhas"
    a, b = lg.quebrar_linhas(txt).split("\n")
    assert len(a) <= 32 and len(b) <= 32 and f"{a} {b}" == txt
    longa = " ".join(["palavrão"] * 12)
    assert lg.quebrar_linhas(longa).count("\n") == 1
    assert lg.quebrar_linhas(longa).replace("\n", " ") == longa


def test_blocos_clampados_ao_corte():
    t = Transcricao("en", [Segmento("a b", 8.0, 12.0, [])])
    f = Falso([_resp(["x"])])
    bl = lg.blocos_do_corte(_momento(10.0, 11.0), t, "pt", _cfg(), cliente=f)
    assert (bl[0].ini, bl[0].fim) == (0.0, 1.0)
