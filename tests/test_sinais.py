import wave

import pytest

import numpy as np

from cortes.sinais import picos_de_chat, picos_de_volume, volume_por_segundo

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


def _wav(caminho, x):
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TAXA)
        w.writeframes((x * 32767).astype(np.int16).tobytes())


def test_arquivo_que_nao_e_audio(tmp_path):
    arq = tmp_path / "lixo.wav"
    arq.write_bytes(b"junk")
    with pytest.raises(RuntimeError, match="Não consegui ler o áudio"):
        picos_de_volume(arq)


def test_chat_com_tempo_negativo():
    tempos = [-5.0] + [i * 2.0 for i in range(300)]
    assert picos_de_chat(tempos) == []


def test_volume_atravessa_blocos(tmp_path):
    x = np.concatenate([_seno(61, -30), _seno(1, -10), _seno(68, -30)])  # 130 s, pico em t=61
    arq = tmp_path / "longo.wav"
    _wav(arq, x)
    assert len(volume_por_segundo(arq)) == 130
    picos = picos_de_volume(arq)
    assert len(picos) == 1
    assert picos[0].t == 61
