from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from cortes import escolher as e
from cortes.config import Config
from cortes.tipos import Momento, Palavra, Segmento, Transcricao

CHAVE = "sk-ant-segredo-123"


def _cfg():
    return Config(groq_key="g", openai_key=None, anthropic_key=CHAVE)


def _transcricao(lingua="pt", total=400):
    """Uma frase de 4,6 s a cada 5 s: [5k+0,2 ; 5k+4,8]."""
    segs = []
    for k in range(total // 5):
        ini, fim = 5 * k + 0.2, 5 * k + 4.8
        segs.append(Segmento(texto=f"frase {k}.", ini=ini, fim=fim, palavras=[
            Palavra("frase", ini, ini + 2), Palavra(f"{k}.", ini + 2.5, fim)]))
    return Transcricao(lingua=lingua, segmentos=segs)


INFO = {"uploader": "Gaules", "channel": "Gaules", "title": "LIVE GTA 6"}


def _cand(ini, fim, nota, gancho="ELE NÃO ACREDITOU NO MAPA", titulo="Gaules vê o mapa novo",
          post="A cara dele quando o mapa abriu. Você também ficou assim?",
          hashtags=("gta6", "gaules", "cortes", "live"), **extra):
    """Candidato no esquema da ferramenta; `nota` é repartida nos critérios (marca por último)."""
    pontos, resto = {}, nota
    for campo, mx in (("pontos_3s", 30), ("sozinho", 25), ("ponto_alto", 25),
                      ("compartilhavel", 10), ("marca", 10)):
        pontos[campo] = min(mx, resto)
        resto -= pontos[campo]
    d = {"inicio": ini, "fim": fim, "tipo": "primeira reação", "motivo": "espanto de verdade",
         "entende_em_3s": True, "comeca_na_frase_que_arma": True,
         "termina_no_ponto_alto": True, "uma_ideia_so": True, "funciona_traduzido": True, **pontos,
         "titulo": titulo, "gancho": gancho, "post": post, "hashtags": list(hashtags)}
    d.update(extra)
    return d


def _resp(nome, entrada):
    bloco = SimpleNamespace(type="tool_use", id="toolu_1", name=nome, input=entrada)
    return SimpleNamespace(stop_reason="tool_use", content=[bloco])


def _janela(*cands):
    return _resp("registrar_momentos", {"momentos": list(cands)})


class Falso:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = []
        self.messages = self

    def create(self, **kw):
        self.chamadas.append(kw)
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _rodar(respostas, janelas=None, lingua_saida="pt", quantos=3, t=None):
    falso = Falso(respostas)
    janelas = janelas or ["# Janela 1 — 00:00:00 a 00:12:00\n\n[00:01:40] frase 20.\n"]
    r = e.escolher(janelas, t or _transcricao(), INFO, _cfg(), lingua_saida, quantos, cliente=falso)
    return r, falso


def test_descarta_abaixo_60():
    (mant, quase), _ = _rodar([_janela(_cand("00:01:40", "00:02:10", 59),
                                       _cand("00:03:20", "00:03:50", 80))])
    assert [m.nota for m in mant] == [80]
    assert quase == []


def test_sobreposicao():
    (mant, quase), _ = _rodar([_janela(_cand("00:01:40", "00:02:10", 70),
                                       _cand("00:01:55", "00:02:25", 85))])
    assert [m.nota for m in mant + quase] == [85]


def test_bordas():
    (mant, _), _ = _rodar([_janela(_cand("00:01:42", "00:02:10", 80))])
    assert mant[0].ini == 100.2  # 102 está no meio da frase que começa em 100,2
    assert mant[0].fim == 134.8  # [00:02:10] é a linha que começa em 130,2: entra inteira


def test_bordas_rotulo_com_segmentos_colados():
    segs = [Segmento("Então ele foi.", 95.0, 100.4), Segmento("Olha isso!", 100.6, 104.9),
            Segmento("Abriu o baú.", 105.0, 110.0), Segmento("E veio a lendária.", 110.1, 118.0),
            Segmento("NÃO ACREDITO!", 118.1, 125.0), Segmento("Bom, voltando.", 125.1, 130.0)]
    t = Transcricao(lingua="pt", segmentos=segs)
    m = Momento(n=0, ini=100.0, fim=118.0, nota=80, motivo="", titulo="", gancho="", post="",
                hashtags=[])  # rótulos [00:01:40] e [00:01:58] das janelas
    a = e.ajustar_bordas(m, t)
    assert a.ini == 100.6  # não começa no "Então" de 95,0
    assert a.fim == 125.0  # a linha do ponto alto entra inteira


def test_duracao_limite():
    (mant, _), falso = _rodar([
        _janela(_cand(100.2, 190, 80)),
        _resp("corrigir_textos", {"gancho": "ELE VIU O MAPA", "titulo": "Gaules vê o mapa",
                                  "post": "Olha isso.", "hashtags": ["a", "b", "c", "d"]}),
    ])
    m = mant[0]
    assert m.fim - m.ini <= 60
    assert m.fim == 159.8  # borda de frase
    # encurtado em 30 s: os textos são refeitos com a fala que ficou no corte
    pedido = falso.chamadas[1]["messages"][0]["content"]
    assert "[00:02:35] frase 31." in pedido and "frase 32." not in pedido
    assert m.gancho == "ELE VIU O MAPA"


def test_curto_demais_estica():
    (mant, _), _ = _rodar([_janela(_cand("00:01:41", "00:01:44", 80))])
    m = mant[0]
    assert 15 <= m.fim - m.ini <= 60
    assert m.ini == 100.2 and m.fim == 119.8


def test_gancho_longo_corrigido():
    longo = "ELE NÃO ACREDITOU QUANDO VIU O MAPA NOVO SE ABRIR"
    curto = "ELE NÃO ACREDITOU NO MAPA NOVO"
    (mant, _), falso = _rodar([
        _janela(_cand("00:01:40", "00:02:10", 80, gancho=longo)),
        _resp("corrigir_textos", {"gancho": curto, "titulo": "Gaules vê o mapa novo",
                                  "post": "A cara dele quando o mapa abriu.",
                                  "hashtags": ["gta6", "gaules", "cortes", "live"]}),
    ])
    assert len(longo.split()) == 10
    assert mant[0].gancho == curto
    assert len(mant[0].gancho.split()) == 6
    assert len(falso.chamadas) == 2


def test_correcao_falha_corta_no_limite():
    longo = "ELE NÃO ACREDITOU QUANDO VIU O MAPA NOVO SE ABRIR"
    (mant, _), _ = _rodar([
        _janela(_cand("00:01:40", "00:02:10", 80, gancho=longo, titulo="x" * 80,
                      hashtags=("#gta6", "#gaules"))),
        _resp("corrigir_textos", {"gancho": longo, "titulo": "y" * 80, "post": "p" * 400,
                                  "hashtags": ["#a", "b"]}),
    ])
    m = mant[0]
    assert e.validar_textos(m) == []
    assert len(m.gancho.split()) == 7
    assert all(not h.startswith("#") for h in m.hashtags)


def test_nada_bom():
    r, _ = _rodar([_janela(_cand("00:01:40", "00:02:10", 30)), _janela()],
                  janelas=["# Janela 1\n", "# Janela 2\n"])
    assert r == ([], [])


def test_lingua_no_prompt():
    _, falso = _rodar([_janela()], lingua_saida="pt", t=_transcricao(lingua="en"))
    kw = falso.chamadas[0]
    enviado = str(kw["system"]) + str(kw["messages"])
    assert "em português" in enviado
    assert "inglês" in enviado
    assert "Gaules" in enviado and "LIVE GTA 6" in enviado
    assert kw["model"] == "claude-sonnet-5-5"
    assert kw["tools"][0]["name"] == "registrar_momentos"


def test_mantidos_e_quase_numerados_por_nota():
    (mant, quase), falso = _rodar(
        [_janela(_cand("00:00:20", "00:00:50", 65), _cand("00:02:00", "00:02:30", 90)),
         _janela(_cand("00:13:00", "00:13:30", 75))],
        janelas=["# Janela 1\n", "# Janela 2\n"], quantos=2, t=_transcricao(total=1000))
    assert [(m.n, m.nota) for m in mant] == [(1, 90), (2, 75)]
    assert [(m.n, m.nota) for m in quase] == [(3, 65)]
    assert len(falso.chamadas) == 2  # uma por janela, nenhuma correção


def test_tempos_aceita_relogio_e_segundos():
    assert e._segundos("1:23:45") == 5025.0
    assert e._segundos("02:05") == 125.0
    assert e._segundos("83.5") == 83.5
    assert e._segundos(83) == 83.0


def test_validar_textos():
    m = Momento(n=1, ini=0, fim=30, nota=80, motivo="", titulo="t" * 46,
                gancho="UM DOIS TRÊS QUATRO CINCO SEIS SETE OITO 😱🔥", post="p" * 301,
                hashtags=["a", "b", "c"])
    problemas = e.validar_textos(m)
    assert len(problemas) == 5
    ok = Momento(n=1, ini=0, fim=30, nota=80, motivo="", titulo="Título curto",
                 gancho="ELE GRITOU 😱", post="Post.", hashtags=["a", "b", "c", "d"])
    assert e.validar_textos(ok) == []


def test_erro_de_autenticacao_vira_erro_escolha():
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    resp = httpx2.Response(401, request=req)
    erro = anthropic.AuthenticationError(f"chave invalida {CHAVE}", response=resp, body=None)
    with pytest.raises(e.ErroEscolha) as info:
        _rodar([erro])
    assert CHAVE not in str(info.value)
    assert "chave" in str(info.value).lower()


def test_erro_de_rede_vira_erro_escolha():
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    with pytest.raises(e.ErroEscolha):
        _rodar([anthropic.APIConnectionError(request=req)])


def test_prompt_vai_no_pacote():
    texto = e._modelo_prompt()
    assert "Seja duro" in texto and "## As perguntas" in texto
    assert "quatro perguntas" not in texto and "quinta pergunta" not in e._secao_estrangeiro()


def test_nota_e_a_soma_calculada_aqui():
    c = _cand("00:01:40", "00:02:10", 0, pontos_3s=25, sozinho=20, ponto_alto=20,
              compartilhavel=8, marca=0)
    c["nota"] = 99  # uma nota que a IA mandasse seria ignorada
    (mant, _), _ = _rodar([_janela(c)])
    assert mant[0].nota == 73


def test_pontos_acima_do_maximo_sao_limitados():
    c = _cand("00:01:40", "00:02:10", 0, pontos_3s=90, sozinho=0, ponto_alto=0,
              compartilhavel=0, marca=0)
    r, _ = _rodar([_janela(c)])
    assert r == ([], [])  # 90 vira 30: abaixo de 60


def test_resposta_nao_em_uma_pergunta_descarta():
    c = _cand("00:01:40", "00:02:10", 90, entende_em_3s=False)
    r, _ = _rodar([_janela(c)])
    assert r == ([], [])


def test_marca_zerada_sem_alto_nem_chat():
    janela = ("# Janela 1\n\n[00:01:40] frase 20.\n[00:03:20] ALTO+9dB | frase 40.\n")
    sem = _cand("00:01:40", "00:02:10", 55, marca=10)  # 55 + 10 de marca, mas sem marca → 55
    com = _cand("00:03:15", "00:03:45", 55, marca=10)  # [00:03:20] ALTO está no corte → 65
    (mant, quase), _ = _rodar([_janela(sem, com)], janelas=[janela])
    assert [m.nota for m in mant + quase] == [65]
    assert mant[0].ini == 195.2


def test_todas_as_janelas_falham_vira_erro():
    recusa = SimpleNamespace(stop_reason="refusal", content=[])
    sem_ferramenta = SimpleNamespace(stop_reason="end_turn",
                                     content=[SimpleNamespace(type="text", text="oi")])
    with pytest.raises(e.ErroEscolha) as info:
        _rodar([recusa, sem_ferramenta, sem_ferramenta], janelas=["# Janela 1\n", "# Janela 2\n"])
    assert "formato esperado" in str(info.value)


def test_uma_janela_falha_as_outras_valem(caplog):
    recusa = SimpleNamespace(stop_reason="refusal", content=[])
    with caplog.at_level("WARNING"):
        (mant, _), _ = _rodar([recusa, _janela(_cand("00:01:40", "00:02:10", 80))],
                              janelas=["# Janela 1\n", "# Janela 2\n"])
    assert [m.nota for m in mant] == [80]
    assert "1 de 2 janelas" in caplog.text


def test_prompt_usa_canal_e_titulo_de_baixar_info():
    """baixar_info devolve "canal" e "titulo" (não "uploader"/"title")."""
    texto = e.montar_prompt({"canal": "Casimiro", "titulo": "LIVE DO CAZÉ"}, "pt", "pt")
    assert "Casimiro" in texto and "LIVE DO CAZÉ" in texto
    assert "desconhecido" not in texto


def test_funciona_traduzido_false_descarta_em_gringo():
    c = _cand("00:01:40", "00:02:10", 90, funciona_traduzido=False)
    r, _ = _rodar([_janela(c)], lingua_saida="pt", t=_transcricao(lingua="en"))
    assert r == ([], [])


def test_funciona_traduzido_false_descarta_com_codigo_regional():
    c = _cand("00:01:40", "00:02:10", 90, funciona_traduzido=False)
    r, _ = _rodar([_janela(c)], lingua_saida="pt-BR", t=_transcricao(lingua="EN"))
    assert r == ([], [])


def test_funciona_traduzido_ignorado_mesma_lingua():
    c = _cand("00:01:40", "00:02:10", 90, funciona_traduzido=False)
    (mant, _), _ = _rodar([_janela(c)], lingua_saida="pt-BR", t=_transcricao(lingua="pt"))
    assert [m.nota for m in mant] == [90]


def test_funciona_traduzido_e_obrigatorio_no_esquema():
    item = e.FERRAMENTA_MOMENTOS["input_schema"]["properties"]["momentos"]["items"]
    assert "funciona_traduzido" in item["required"]
    assert item["properties"]["funciona_traduzido"]["type"] == "boolean"


def test_prompt_secao_gringo():
    gringo = e.montar_prompt(INFO, "en", "pt")
    mesma = e.montar_prompt(INFO, "pt", "pt")
    assert "Quando a fala está em outra língua" in gringo
    assert "pelo papel" in gringo and "BILIONÁRIO" in gringo and "trocadilho" in gringo
    assert "Quando a fala está em outra língua" not in mesma
    assert "pelo papel" not in mesma and "BILIONÁRIO" not in mesma
    assert "{{" not in gringo and "{{" not in mesma
    assert "funciona_traduzido" in mesma  # mesma língua: o modelo é avisado para responder sim
    # exceção à regra "só o que é dito no trecho", nos dois casos
    excecao = "(o papel da pessoa e o nome do canal podem vir dos dados do vídeo)"
    assert excecao in gringo and excecao in mesma
    # lembrete da regra do papel dentro de "Os textos de cada corte", só em gringo
    textos_g = gringo[gringo.index("## Os textos de cada corte"):]
    textos_m = mesma[mesma.index("## Os textos de cada corte"):]
    assert "siga a regra do papel" in textos_g and "siga a regra do papel" not in textos_m
    # nacionalidade não é inventada
    assert "AMERICANO" not in gringo and "PODCASTER GRINGO" in gringo
    assert "inglês não quer dizer americano" in gringo


def test_correcao_em_gringo_pede_pessoa_pelo_papel():
    longo = "ELE NÃO ACREDITOU QUANDO VIU O MAPA NOVO SE ABRIR"
    _, falso = _rodar([
        _janela(_cand("00:01:40", "00:02:10", 80, gancho=longo)),
        _resp("corrigir_textos", {"gancho": "ELE NÃO ACREDITOU", "titulo": "t", "post": "p",
                                  "hashtags": ["a", "b", "c", "d"]}),
    ], t=_transcricao(lingua="en"))
    pedido = falso.chamadas[1]["messages"][0]["content"]
    assert "pelo papel" in pedido
    assert "(o papel da pessoa e o nome do canal podem vir dos dados do vídeo)" in pedido
    assert "inglês não quer dizer americano" in pedido and "AMERICANO" not in pedido


def test_correcao_mesma_lingua_sem_regra_gringo():
    longo = "ELE NÃO ACREDITOU QUANDO VIU O MAPA NOVO SE ABRIR"
    _, falso = _rodar([
        _janela(_cand("00:01:40", "00:02:10", 80, gancho=longo)),
        _resp("corrigir_textos", {"gancho": "ELE NÃO ACREDITOU", "titulo": "t", "post": "p",
                                  "hashtags": ["a", "b", "c", "d"]}),
    ])
    assert "pelo papel" not in falso.chamadas[1]["messages"][0]["content"]
