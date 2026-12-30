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
    assert bl[1].ini == pytest.approx(1.2) and 2.0 <= bl[1].fim <= 2.0 + lg.SOBRA_FINAL + 1e-9
    assert bl[1].palavras[-1].ini < 2.0  # o destaque anda durante a fala, não na sobra
    assert [len(b.palavras) for b in bl] == [2, 4]
    _crescentes(bl, 30.0)


def test_casamento_normalizado():
    bl = lg.alinhar_pedacos(_seg_believe(), [("Não acredito", '"i CANT believe,'), ("que ele fez", "He did"),
                                             ("isso", "THAT!")], 10.0, 30.0)
    assert [b.ini for b in bl] == pytest.approx([0.0, 1.2, 1.6])
    assert bl[-1].fim == pytest.approx(2.6)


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
        assert bl[0].ini == pytest.approx(0.0) and bl[-1].fim == pytest.approx(2.6)
        assert 0.3 < bl[1].ini < 1.0  # proporcional ao tamanho do texto
        _crescentes(bl, 30.0)


def test_segmento_de_uma_palavra_com_traducao_maior():
    seg = Segmento("Wow", 10.0, 10.4, [Palavra("Wow", 10.0, 10.4)])
    bl = lg.alinhar_pedacos(seg, [("Caramba, que coisa", "Wow"), ("mais louca", "Wow")], 10.0, 30.0)
    assert len(bl) >= 2
    assert bl[0].ini == pytest.approx(0.0) and bl[-1].fim <= 0.4 + lg.SOBRA_FINAL + 1e-9
    _crescentes(bl, 30.0)


def test_limite_de_palavras():
    t = Transcricao("en", [Segmento("that was crazy as hell", 10.0, 12.0, [])])
    f = Falso([_resp([[("isso foi muito louco mesmo", "that was crazy as hell")]])])
    bl = lg.blocos_do_corte(_momento(), t, "pt", _cfg(), palavras_por_bloco=3, cliente=f)
    assert len(bl) == 2 and all(len(b.texto.split()) <= 3 for b in bl)
    assert " ".join(b.texto for b in bl) == "isso foi muito louco mesmo"
    assert all(sum(len(w) for w in b.texto.split()) <= lg.LETRAS_POR_BLOCO for b in bl)
    assert bl[0].ini == pytest.approx(0.0) and bl[-1].fim == pytest.approx(2.6)
    _crescentes(bl, 30.0)


def test_limite_de_letras():
    bl = lg.alinhar_pedacos(_seg_believe(), [("inacreditavelmente absurdo", "I can't believe he did that")],
                            10.0, 30.0)
    assert [b.texto for b in bl] == ["inacreditavelmente", "absurdo"]


def test_traduzido():
    f = Falso([_resp([[("Olá, meu amigo", "Hello there my friend")], [("Isso é loucura", "This is wild")]])])
    bl = lg.blocos_do_corte(_momento(), _t_en(), "pt", _cfg(), cliente=f)
    assert [b.texto for b in bl] == ["Olá meu amigo", "Isso é loucura"]
    assert (bl[0].ini, bl[0].fim) == (0.0, 2.5)  # sobra até o próximo segmento
    assert (bl[1].ini, bl[1].fim) == (2.5, 4.6)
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
    assert len(bl) == 1 and bl[0].ini == 0.0 and bl[0].fim == pytest.approx(0.5 + lg.SOBRA_FINAL)
    inis = [p.ini for p in bl[0].palavras]
    assert inis[0] == 0.0 and all(b - a > 0.05 for a, b in zip(inis, inis[1:])) and inis[-1] < 0.5


def test_prompt_ordem_enrolacao_e_emoji():
    texto = lg._prompt_traducao("en", "pt", 3)
    assert "dentro do pedaço" in texto and "sem emoji" in texto
    assert "enrolação" in texto and "origem do pedaço vizinho" in texto


def test_ultimo_pedaco_fica_um_pouco_depois_da_fala():
    t = Transcricao("en", [Segmento("I won", 10.0, 11.0, [Palavra("I", 10.0, 10.3), Palavra("won", 10.3, 11.0)]),
                           Segmento("Yes", 14.0, 15.0, [Palavra("Yes", 14.0, 15.0)])])
    f = Falso([_resp([[("Eu ganhei", "I won")], [("Sim", "Yes")]])])
    bl = lg.blocos_do_corte(_momento(), t, "pt", _cfg(), cliente=f)
    assert bl[0].fim == pytest.approx(1.0 + lg.SOBRA_FINAL) and bl[1].ini == pytest.approx(4.0)
    _crescentes(bl, 30.0)


def test_pedaco_curto_tem_tempo_minimo_na_tela():
    seg = Segmento("Wow", 10.0, 10.25, [Palavra("Wow", 10.0, 10.25)])
    bl = lg.alinhar_pedacos(seg, [("isso foi muito louco mesmo", "Wow")], 10.0, 30.0)
    assert len(bl) == 2 and all(b.fim - b.ini >= lg.MIN_TELA - 1e-9 for b in bl)
    _crescentes(bl, 30.0)
    seg = Segmento("Oh wow man", 10.0, 11.0, [Palavra("Oh", 10.0, 10.25), Palavra("wow", 10.5, 10.6),
                                              Palavra("man", 10.6, 11.0)])
    bl = lg.alinhar_pedacos(seg, [("Nossa, que isso", "Oh"), ("cara", "wow"), ("mano", "man")], 10.0, 30.0)
    assert bl[0].fim - bl[0].ini >= lg.MIN_TELA - 1e-9  # usa o vão até o próximo
    assert bl[1].ini == pytest.approx(0.5) and bl[1].fim == pytest.approx(0.6)  # sem vão: fica como está
    _crescentes(bl, 30.0)


@pytest.mark.parametrize("n", [1, 2, 3, 5])
def test_prompt_exemplo_respeita_limite(n):
    import json
    texto = lg._prompt_traducao("en", "pt", n)
    assert ("no máximo 1 palavra e" in texto) if n == 1 else (f"no máximo {n} palavras e" in texto)
    assert "1 palavras" not in texto and "(3 palavras por pedaço)" not in texto
    linha = next(x for x in texto.splitlines() if x.startswith("Pedaços: "))
    pedacos = json.loads(linha.removeprefix("Pedaços: "))
    assert all(len(p["pt"].split()) <= n for p in pedacos)
    assert all(sum(len(w) for w in p["pt"].split()) <= lg.LETRAS_POR_BLOCO for p in pedacos)
    outro = lg._prompt_traducao("pt", "en", n)
    linha = next(x for x in outro.splitlines() if x.startswith("Pedaços: "))
    assert all(len(p["pt"].split()) <= n for p in json.loads(linha.removeprefix("Pedaços: ")))


def test_lingua_desconhecida_nao_traduz():
    f = Falso([])
    pal = [Palavra("oi", 10.0, 10.3), Palavra("gente", 10.3, 10.8)]
    for lingua in ("", None):
        t = Transcricao(lingua, [Segmento("oi gente", 10.0, 11.0, pal)])
        bl = lg.blocos_do_corte(_momento(), t, "pt", _cfg(), cliente=f)
        assert [b.texto for b in bl] == ["oi gente"] and f.chamadas == []
    assert lg.traduz("en", "pt") and not lg.traduz("", "pt") and not lg.traduz("pt-BR", "pt")


def test_proporcional_comeca_na_primeira_palavra():
    """Sem casamento, a divisão proporcional vai da primeira à última palavra, não do silêncio do segmento."""
    pal = [Palavra("I", 11.0, 11.3), Palavra("can't", 11.3, 11.7), Palavra("believe", 11.7, 12.5)]
    seg = Segmento("I can't believe", 10.0, 13.5, pal)
    bl = lg.alinhar_pedacos(seg, [("abc", "nada a ver"), ("abcdefghi", "outra coisa")], 10.0, 30.0)
    assert bl[0].ini == pytest.approx(1.0)
    assert bl[0].palavras[0].ini == pytest.approx(1.0)
    assert bl[-1].palavras[-1].ini < 2.5 and bl[-1].fim == pytest.approx(2.5 + lg.SOBRA_FINAL)
    _crescentes(bl, 30.0)


def _seg_hello():
    pal = [Palavra("Uh", 10.0, 10.5), Palavra("hello", 10.5, 11.0), Palavra("there", 11.0, 12.0),
           Palavra("world", 12.0, 12.5)]
    return Segmento("Uh hello there world", 10.0, 12.5, pal)


def test_pedaco_vazio_no_meio_da_tempo_ao_anterior():
    bl = lg.alinhar_pedacos(_seg_hello(), [("Olá", "Uh hello"), (",", "there"), ("mundo", "world")], 10.0, 30.0)
    assert [b.texto for b in bl] == ["Olá", "mundo"]
    assert bl[0].ini == pytest.approx(0.0) and bl[0].fim == pytest.approx(2.0)  # fica na tela durante "there"
    assert bl[1].ini == pytest.approx(2.0)
    _crescentes(bl, 30.0)


def test_pedaco_vazio_no_comeco_da_tempo_ao_seguinte():
    bl = lg.alinhar_pedacos(_seg_hello(), [('"..."', "Uh"), ("Olá", "hello there"), ("mundo", "world")],
                            10.0, 30.0)
    assert [b.texto for b in bl] == ["Olá", "mundo"]
    assert bl[0].ini == pytest.approx(0.0) and bl[1].ini == pytest.approx(2.0)  # "Olá" já aparece no "Uh"
    _crescentes(bl, 30.0)


def test_pedaco_vazio_no_fim_da_tempo_ao_anterior():
    bl = lg.alinhar_pedacos(_seg_hello(), [("Olá", "Uh hello"), ("mundo", "there"), ("“”", "world")],
                            10.0, 30.0)
    assert [b.texto for b in bl] == ["Olá", "mundo"]
    assert bl[1].ini == pytest.approx(1.0) and bl[1].fim == pytest.approx(2.5 + lg.SOBRA_FINAL)  # cobre "world"
    _crescentes(bl, 30.0)


def test_segmento_so_com_pedacos_vazios_tenta_de_novo():
    vazio = _resp([[(",", "Hello there my friend")], [("Isso é loucura", "This is wild")]])
    bom = _resp([[("Olá", "Hello there my friend")], [("Isso é loucura", "This is wild")]])
    f = Falso([vazio, bom])
    bl = lg.blocos_do_corte(_momento(), _t_en(), "pt", _cfg(), cliente=f)
    assert [b.texto for b in bl] == ["Olá", "Isso é loucura"] and len(f.chamadas) == 2
    f = Falso([vazio, _resp([[('"..."', "Hello"), ("", "there")], [("Isso", "This is wild")]])])
    with pytest.raises(lg.ErroTraducao):
        lg.blocos_do_corte(_momento(), _t_en(), "pt", _cfg(), cliente=f)
    assert len(f.chamadas) == 2


def test_palavras_sem_duracao_usam_o_segmento():
    seg = Segmento("Wow", 10.0, 11.0, [Palavra("Wow", 10.5, 10.5)])
    bl = lg.alinhar_pedacos(seg, [("Caramba", "nada")], 10.0, 30.0)
    assert len(bl) == 1 and bl[0].ini == pytest.approx(0.0)
    _crescentes(bl, 30.0)
