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
