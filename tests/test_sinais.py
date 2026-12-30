import wave

import pytest

import numpy as np

from cortes.sinais import mediana_que_anda, picos_de_chat, picos_de_volume, volume_por_segundo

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


def _mediana_antiga(x, meia):
    x = np.asarray(x, dtype=float)
    return np.array([np.median(x[max(0, i - meia): i + meia + 1]) for i in range(len(x))], dtype=float)


@pytest.mark.parametrize("n", [0, 1, 2, 7, 30, 31, 32, 301, 10000])
@pytest.mark.parametrize("meia", [0, 1, 15, 150])
def test_mediana_vetorizada_igual_a_antiga(n, meia):
    x = np.random.default_rng(n + meia).normal(-30, 8, n).round(1)
    saida = mediana_que_anda(x, meia)
    assert saida.dtype == float
    np.testing.assert_array_equal(saida, _mediana_antiga(x, meia))


def test_mediana_nao_chama_numpy_uma_vez_por_segundo(monkeypatch):
    chamadas = []
    original = np.median
    monkeypatch.setattr(np, "median", lambda *a, **k: chamadas.append(1) or original(*a, **k))
    mediana_que_anda(np.zeros(14400), 150)  # live de 4 horas
    assert len(chamadas) < 400


def test_grito_longo_guarda_a_sequencia(tmp_path):
    x = np.concatenate([_seno(200, -30), _seno(5, -10), _seno(1, -30), _seno(2, -10), _seno(200, -30)])
    arq = tmp_path / "grito.wav"
    _wav(arq, x)
    (pico,) = picos_de_volume(arq)
    assert (pico.ini, pico.fim) == (200.0, 208.0)
    assert pico.ini <= pico.t < pico.fim


def test_chat_longo_guarda_a_sequencia():
    tempos = [i * 2.0 for i in range(1000)]
    tempos += [1000 + i * 0.1 for i in range(300)]  # rajada de 1000 s a 1030 s
    (pico,) = picos_de_chat(sorted(tempos))
    assert (pico.t, pico.ini, pico.fim) == (1000.0, 1000.0, 1030.0)
