import wave

import numpy as np

from cortes.sinais import picos_de_chat, picos_de_volume

TAXA = 16000


def _seno(segundos, db):
    t = np.arange(int(segundos * TAXA)) / TAXA
    amp = 10 ** (db / 20) * np.sqrt(2)
    return amp * np.sin(2 * np.pi * 440 * t)


def test_pico_volume(tmp_path):
    x = np.concatenate([_seno(3, -30), _seno(1, -10), _seno(4, -30)])
    arq = tmp_path / "a.wav"
    with wave.open(str(arq), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TAXA)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    picos = picos_de_volume(arq)
    assert len(picos) == 1
    assert picos[0].tipo == "volume"
    assert abs(picos[0].t - 3) <= 1
    assert picos[0].valor >= 15


def test_chat_vazio():
    assert picos_de_chat([]) == []


def test_chat_poucas_mensagens_sem_picos():
    assert picos_de_chat([float(i) for i in range(100)]) == []


def test_chat_pico():
    tempos = [i * 2.0 for i in range(1000)]  # 1 msg a cada 2 s
    tempos += [1000 + i * 0.1 for i in range(100)]  # rajada de 100 msgs em 10 s
    picos = picos_de_chat(sorted(tempos))
    assert len(picos) == 1
    assert picos[0].tipo == "chat"
    assert 995 <= picos[0].t <= 1010
    assert picos[0].valor >= 2.5
