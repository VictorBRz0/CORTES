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
          hashtags=("gta6", "gaules", "cortes", "live")):
    return {"inicio": ini, "fim": fim, "nota": nota, "tipo": "primeira reação",
            "motivo": "espanto de verdade", "titulo": titulo, "gancho": gancho,
            "post": post, "hashtags": list(hashtags)}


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
    assert mant[0].ini == 100.2
    assert mant[0].fim == 129.8  # 130 cai no silêncio: fim da frase anterior


def test_duracao_limite():
    (mant, _), _ = _rodar([_janela(_cand(100.2, 190, 80))])
    m = mant[0]
    assert m.fim - m.ini <= 60
    assert m.fim == 159.8  # borda de frase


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
    assert "Seja duro" in texto and "quatro perguntas" in texto
