import json
import shutil
import subprocess

import httpx
import pytest

from cortes import transcrever as t
from cortes.config import Config
from cortes.tipos import Transcricao


def _cfg(transcritor="groq"):
    return Config(groq_key="gsk_segredo", openai_key="sk_segredo", anthropic_key="a",
                  transcritor=transcritor)


def _resposta(palavra="oi", ini=1.0, lingua="portuguese"):
    return {
        "language": lingua,
        "segments": [{"start": 0.0, "end": 5.0, "text": f" {palavra} mundo"}],
        "words": [{"word": palavra, "start": ini, "end": ini + 0.4},
                  {"word": "mundo", "start": ini + 0.5, "end": ini + 0.9}],
    }


def _cliente(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch):
    esperas = []
    monkeypatch.setattr(t, "_dormir", esperas.append)
    return esperas


def _audio_falso(tmp_path):
    a = tmp_path / "a.flac"
    a.write_bytes(b"x")
    return a


def test_deslocamento(monkeypatch, tmp_path):
    a1, a2 = tmp_path / "p1.flac", tmp_path / "p2.flac"
    a1.write_bytes(b"1")
    a2.write_bytes(b"2")
    monkeypatch.setattr(t, "partir_audio", lambda *a, **k: [(a1, 0.0), (a2, 1200.0)])
    chamadas = []

    def handler(req):
        chamadas.append(req)
        return httpx.Response(200, json=_resposta(ini=1.0 if len(chamadas) == 2 else 3.0))

    prog = []
    r = t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(), cliente=_cliente(handler),
                      progresso=prog.append)
    palavras = r.palavras()
    assert palavras[2].ini == 1201.0
    assert r.segmentos[1].ini == 1200.0
    assert r.lingua == "pt"
    assert prog == [0.5, 1.0]


def test_repete_429(monkeypatch, tmp_path, sem_espera):
    monkeypatch.setattr(t, "partir_audio", lambda *a, **k: [(_audio_falso(tmp_path), 0.0)])
    respostas = [httpx.Response(429), httpx.Response(200, json=_resposta())]
    chamadas = []

    def handler(req):
        chamadas.append(req)
        return respostas[len(chamadas) - 1]

    r = t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(), cliente=_cliente(handler))
    assert len(chamadas) == 2
    assert len(sem_espera) == 1
    assert r.palavras()[0].texto == "oi"


def test_esgota_tentativas_sem_vazar_chave(monkeypatch, tmp_path):
    monkeypatch.setattr(t, "partir_audio", lambda *a, **k: [(_audio_falso(tmp_path), 0.0)])
    chamadas = []

    def handler(req):
        chamadas.append(req)
        return httpx.Response(503)

    with pytest.raises(t.ErroTranscricao) as e:
        t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(), cliente=_cliente(handler))
    assert len(chamadas) == 5
    assert "gsk_segredo" not in str(e.value)


def test_401_nao_repete(monkeypatch, tmp_path):
    monkeypatch.setattr(t, "partir_audio", lambda *a, **k: [(_audio_falso(tmp_path), 0.0)])
    chamadas = []

    def handler(req):
        chamadas.append(req)
        return httpx.Response(401, json={"error": {"message": "bad key gsk_segredo"}})

    with pytest.raises(t.ErroTranscricao) as e:
        t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(), cliente=_cliente(handler))
    assert len(chamadas) == 1
    assert "chave" in str(e.value)
    assert "gsk_segredo" not in str(e.value)


def test_cache(tmp_path):
    cache = Transcricao("en", [])
    (tmp_path / "transcricao.json").write_text(cache.to_json(), encoding="utf-8")

    def handler(req):
        raise AssertionError("não deveria chamar a API")

    r = t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(), cliente=_cliente(handler))
    assert r.lingua == "en"


def test_requisicao_groq_e_openai(monkeypatch, tmp_path):
    monkeypatch.setattr(t, "partir_audio", lambda *a, **k: [(_audio_falso(tmp_path), 0.0)])
    vistas = []

    def handler(req):
        vistas.append(req)
        return httpx.Response(200, json=_resposta(lingua="en"))

    t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg("groq"), lingua="pt",
                  cliente=_cliente(handler))
    (tmp_path / "transcricao.json").unlink()
    t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg("openai"), cliente=_cliente(handler))
    g, o = vistas
    assert str(g.url) == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert g.headers["authorization"] == "Bearer gsk_segredo"
    corpo = g.content
    assert b"whisper-large-v3-turbo" in corpo and b"verbose_json" in corpo
    assert corpo.count(b'name="timestamp_granularities[]"') == 2
    assert b'name="language"' in corpo
    assert str(o.url) == "https://api.openai.com/v1/audio/transcriptions"
    assert b"whisper-1" in o.content and b'name="language"' not in o.content


def test_palavras_por_tempo(monkeypatch, tmp_path):
    monkeypatch.setattr(t, "partir_audio", lambda *a, **k: [(_audio_falso(tmp_path), 0.0)])
    resp = {
        "language": "pt",
        "segments": [{"start": 0, "end": 2, "text": "a b"}, {"start": 2, "end": 4, "text": "c"}],
        "words": [{"word": "a", "start": 0.1, "end": 0.5}, {"word": "b", "start": 1.0, "end": 1.5},
                  {"word": "c", "start": 2.5, "end": 3.0}],
    }
    r = t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(),
                      cliente=_cliente(lambda req: httpx.Response(200, json=resp)))
    assert [len(s.palavras) for s in r.segmentos] == [2, 1]


def test_custo():
    assert t.estimar_custo(4 * 3600, _cfg("groq")) == pytest.approx(0.16)
    assert t.estimar_custo(600, _cfg("openai")) == pytest.approx(0.06)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="sem ffmpeg")
def test_partir_audio(tmp_path):
    src = tmp_path / "longo.m4a"
    subprocess.run(
        [shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000",
         "-t", "3000", "-c:a", "aac", "-b:a", "16k", str(src)], check=True)
    pedacos = t.partir_audio(src, tmp_path / "p")
    assert [d for _, d in pedacos] == [0, 1200, 2400]
    assert all(p.suffix == ".flac" and p.exists() for p, _ in pedacos)


def _dois_pedacos(monkeypatch, tmp_path):
    p = tmp_path / "pedacos"
    p.mkdir(exist_ok=True)
    a1, a2 = p / "pedaco_000.flac", p / "pedaco_001.flac"
    a1.write_bytes(b"1")
    a2.write_bytes(b"2")
    monkeypatch.setattr(t, "partir_audio", lambda *a, **k: [(a1, 0.0), (a2, 1200.0)])
    return a1, a2


def test_429_esgotado_salva_pedacos_e_rerun_reaproveita(monkeypatch, tmp_path):
    _dois_pedacos(monkeypatch, tmp_path)
    chamadas = []

    def limite(req):
        chamadas.append(req)
        if len(chamadas) == 1:
            return httpx.Response(200, json=_resposta())
        return httpx.Response(429, headers={"retry-after": "600"})

    with pytest.raises(t.ErroTranscricao) as e:
        t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(), cliente=_cliente(limite))
    msg = str(e.value)
    assert "Limite de uso do Groq atingido" in msg and "Já salvei o que foi transcrito" in msg
    assert "cerca de 10 min" in msg
    assert (tmp_path / "pedacos" / "pedaco_000.json").exists()
    assert not (tmp_path / "pedacos" / "pedaco_001.json").exists()

    depois = []

    def ok(req):
        depois.append(req)
        return httpx.Response(200, json=_resposta(ini=2.0))

    r = t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(), cliente=_cliente(ok))
    assert len(depois) == 1  # só o pedaço que faltava
    assert [p.ini for p in r.palavras()] == [1.0, 1.5, 1202.0, 1202.5]


def test_cache_de_pedaco_depende_de_transcritor_e_lingua(monkeypatch, tmp_path):
    _dois_pedacos(monkeypatch, tmp_path)
    chamadas = []

    def handler(req):
        chamadas.append(req)
        return httpx.Response(200, json=_resposta())

    t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg("groq"), cliente=_cliente(handler))
    (tmp_path / "transcricao.json").unlink()
    t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg("groq"), cliente=_cliente(handler))
    assert len(chamadas) == 2  # tudo do cache dos pedaços
    (tmp_path / "transcricao.json").unlink()
    t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg("openai"), cliente=_cliente(handler))
    assert len(chamadas) == 4
    (tmp_path / "transcricao.json").unlink()
    t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg("openai"), lingua="en", cliente=_cliente(handler))
    assert len(chamadas) == 6


def test_respeita_retry_after_com_teto(monkeypatch, tmp_path, sem_espera):
    monkeypatch.setattr(t, "partir_audio", lambda *a, **k: [(_audio_falso(tmp_path), 0.0)])
    respostas = [httpx.Response(429, headers={"retry-after": "7"}),
                 httpx.Response(429, headers={"retry-after": "250"}),
                 httpx.Response(200, json=_resposta())]
    chamadas = []

    def handler(req):
        chamadas.append(req)
        return respostas[len(chamadas) - 1]

    t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(), cliente=_cliente(handler))
    assert sem_espera == [7, 60]


def test_cache_corrompido_e_refeito(monkeypatch, tmp_path):
    a1, _ = _dois_pedacos(monkeypatch, tmp_path)
    (tmp_path / "transcricao.json").write_text('{"lingua": "pt", "segm', encoding="utf-8")
    (tmp_path / "pedacos" / "pedaco_000.json").write_text("{lixo", encoding="utf-8")
    chamadas = []

    def handler(req):
        chamadas.append(req)
        return httpx.Response(200, json=_resposta())

    r = t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(), cliente=_cliente(handler))
    assert len(chamadas) == 2 and len(r.palavras()) == 4
    assert Transcricao.from_json((tmp_path / "transcricao.json").read_text(encoding="utf-8")).lingua == "pt"
    assert json.loads((tmp_path / "pedacos" / "pedaco_000.json").read_text(encoding="utf-8"))


def test_gravacao_atomica(monkeypatch, tmp_path):
    monkeypatch.setattr(t, "partir_audio", lambda *a, **k: [(_audio_falso(tmp_path), 0.0)])
    trocas = []
    original = t.os.replace

    def espia(a, b):
        trocas.append((str(a), str(b)))
        return original(a, b)

    monkeypatch.setattr(t.os, "replace", espia)
    t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(),
                  cliente=_cliente(lambda req: httpx.Response(200, json=_resposta())))
    assert any(b.endswith("transcricao.json") and a != b for a, b in trocas)
    assert not list(tmp_path.glob("*.tmp"))
