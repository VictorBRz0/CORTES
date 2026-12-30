from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from cortes import escolher, ia, janelas, legendas, tempo
from cortes.config import Config

CHAVE = "sk-ant-segredo-123"


def _cfg():
    return Config(groq_key="g", openai_key=None, anthropic_key=CHAVE)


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


def _uso(nome, dado):
    return SimpleNamespace(stop_reason="tool_use", content=[SimpleNamespace(type="tool_use", name=nome, input=dado)])


FERRAMENTA = [{"name": "x", "input_schema": {"type": "object"}}]


def test_relogio():
    assert tempo.relogio(0) == "00:00:00"
    assert tempo.relogio(-5) == "00:00:00"
    assert tempo.relogio(3725.9) == "01:02:05"
    assert tempo.relogio(36000) == "10:00:00"


def test_janelas_e_escolher_usam_o_mesmo_relogio():
    assert janelas._relogio is tempo.relogio and escolher._relogio is tempo.relogio


def test_nome_lingua():
    assert ia.nome_lingua("en") == "inglês" and ia.nome_lingua("PT") == "português"
    assert ia.nome_lingua("xx") == "xx" and ia.nome_lingua("") == "desconhecida"
    assert ia.LINGUAS["es"] == "espanhol"


def test_estrangeiro():
    assert ia.estrangeiro("en-US", "pt") and not ia.estrangeiro("pt-BR", "PT")
    assert not ia.estrangeiro("", "pt") and not ia.estrangeiro(None, "pt")


def test_cliente_usa_a_chave_da_config():
    c = ia.cliente(_cfg())
    assert isinstance(c, anthropic.Anthropic) and c.api_key == CHAVE


def test_pedir_ferramenta_devolve_a_entrada_e_repassa_o_pedido():
    f = Falso([_uso("x", {"a": 1})])
    sistema = [{"type": "text", "text": "s"}]
    assert ia.pedir_ferramenta(f, _cfg(), sistema, "oi", "x", FERRAMENTA) == {"a": 1}
    kw = f.chamadas[0]
    assert kw["model"] == _cfg().modelo and kw["system"] == sistema and kw["tools"] == FERRAMENTA
    assert kw["messages"] == [{"role": "user", "content": "oi"}]


def test_pedir_ferramenta_tenta_duas_vezes_e_para_na_recusa():
    cortada = SimpleNamespace(stop_reason="max_tokens", content=[])
    f = Falso([cortada, _uso("x", {"b": 2})])
    assert ia.pedir_ferramenta(f, _cfg(), [], "oi", "x", FERRAMENTA) == {"b": 2} and len(f.chamadas) == 2
    f = Falso([_uso("outra", {}), _uso("outra", {})])
    assert ia.pedir_ferramenta(f, _cfg(), [], "oi", "x", FERRAMENTA) is None and len(f.chamadas) == 2
    f = Falso([SimpleNamespace(stop_reason="refusal", content=[])])
    assert ia.pedir_ferramenta(f, _cfg(), [], "oi", "x", FERRAMENTA) is None and len(f.chamadas) == 1


@pytest.mark.parametrize("erro", [ia.ErroIA, escolher.ErroEscolha, legendas.ErroTraducao])
def test_erro_da_api_vira_o_erro_pedido_sem_a_chave(erro):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    auth = anthropic.AuthenticationError(f"chave invalida {CHAVE}", response=httpx2.Response(401, request=req),
                                         body=None)
    with pytest.raises(erro) as info:
        ia.pedir_ferramenta(Falso([auth]), _cfg(), [], "oi", "x", FERRAMENTA, erro=erro)
    assert type(info.value) is erro and CHAVE not in str(info.value) and "chave" in str(info.value).lower()
    with pytest.raises(erro, match="internet"):
        ia.chamar(Falso([anthropic.APIConnectionError(request=req)]), erro=erro, model="m")


def test_erros_de_ia_tem_a_mesma_base():
    assert issubclass(escolher.ErroEscolha, ia.ErroIA) and issubclass(legendas.ErroTraducao, ia.ErroIA)


def test_legendas_nao_depende_de_escolher():
    import inspect
    assert "cortes.escolher" not in inspect.getsource(legendas)
