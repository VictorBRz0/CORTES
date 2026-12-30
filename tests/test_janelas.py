import pytest

from cortes.janelas import montar_janelas
from cortes.tipos import Pico, Segmento, Transcricao


def _trans():
    segs = [Segmento(texto="frase %d" % i, ini=i * 10.0, fim=i * 10.0 + 8) for i in range(180)]
    segs[6].ini, segs[6].fim = 65.0, 68.0
    segs[6].texto = "olha isso"
    return Transcricao(lingua="pt", segmentos=segs)


def test_janelas():
    j = montar_janelas(_trans(), [Pico(66, "volume", 9.2)])
    assert len(j) == 3
    assert j[0].startswith("# Janela 1 — 00:00:00 a 00:12:00")
    assert "[00:01:05] ALTO+9dB | olha isso" in j[0]
    assert "[00:12:00]" in j[1]


def test_marca_chat_atrasada():
    j = montar_janelas(_trans(), [Pico(75, "chat", 3.14)])
    assert "[00:01:05] CHAT x3.1 | olha isso" in j[0]
    assert "[00:00:00] frase 0" in j[0]


def test_sem_marca_longe():
    j = montar_janelas(_trans(), [Pico(300, "volume", 9)])
    assert "[00:01:05] olha isso" in j[0]


def _linhas_marcadas(picos, marca):
    j = montar_janelas(_trans(), picos)
    return [l[1:9] for texto in j for l in texto.splitlines() if l.startswith("[") and marca in l]


def test_grito_longo_marca_a_sequencia_inteira():
    pico = Pico(t=101, tipo="volume", valor=12.0, ini=100.0, fim=126.0)  # gritou de 100 s a 126 s
    assert _linhas_marcadas([pico], "ALTO+12dB") == ["00:01:40", "00:01:50", "00:02:00"]


def test_chat_de_varias_caixas_marca_a_sequencia_inteira():
    pico = Pico(t=100, tipo="chat", valor=4.0, ini=100.0, fim=130.0)  # caixas 100, 110 e 120
    # de 10 s antes (o chat reage depois) até o fim da última caixa
    assert _linhas_marcadas([pico], "CHAT x4.0") == ["00:01:30", "00:01:40", "00:01:50", "00:02:00", "00:02:10"]


@pytest.mark.parametrize("tipo, depois", [("volume", 1), ("chat", 10)])
def test_folga_nas_bordas_da_sequencia(tipo, depois):
    seg = Segmento(texto="x", ini=50.0, fim=60.0)
    t = Transcricao(lingua="pt", segmentos=[seg])

    def marcado(ini, fim):
        return "| x" in montar_janelas(t, [Pico(ini, tipo, 9.0, ini=ini, fim=fim)])[0]

    assert marcado(60.0 + depois, 90.0)
    assert not marcado(60.1 + depois, 90.0)
    assert marcado(20.0, 50.0)
    assert not marcado(20.0, 49.9)


def test_pico_antigo_sem_sequencia_continua_valendo():
    antigo = Pico(**{"t": 66.0, "tipo": "volume", "valor": 9.2})  # formato salvo antes
    assert (antigo.ini, antigo.fim) == (None, None)
    assert _linhas_marcadas([antigo], "ALTO+9dB") == ["00:01:05"]


@pytest.mark.parametrize("valor, escrito", [(8.5, "ALTO+9dB"), (9.5, "ALTO+10dB"), (8.4, "ALTO+8dB"), (6.5, "ALTO+7dB")])
def test_meio_arredonda_para_cima(valor, escrito):
    assert _linhas_marcadas([Pico(66, "volume", valor)], escrito) == ["00:01:05"]
