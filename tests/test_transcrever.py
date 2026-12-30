import hashlib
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


def _um_pedaco(monkeypatch, tmp_path):
    a = _audio_falso(tmp_path)
    monkeypatch.setattr(t, "partir_audio", lambda *a_, **k: [(a, 0.0)])
    return a


@pytest.mark.parametrize("entrada", ["portuguese", "pt-BR", "PT_br", " Portuguese "])
def test_lingua_e_normalizada_antes_de_enviar_e_guardar(monkeypatch, tmp_path, entrada):
    a = _um_pedaco(monkeypatch, tmp_path)
    vistas = []

    def handler(req):
        vistas.append(req.content)
        return httpx.Response(200, json=_resposta())

    r = t.transcrever(a, tmp_path, _cfg(), lingua=entrada, cliente=_cliente(handler))
    assert b'name="language"\r\n\r\npt\r\n' in vistas[0]
    assert r.lingua == "pt"
    assert Transcricao.from_json((tmp_path / "transcricao.json").read_text(encoding="utf-8")).lingua == "pt"


@pytest.mark.parametrize("entrada", ["und", "zxx", "klingon"])
def test_lingua_que_a_api_nao_conhece_nao_e_enviada(monkeypatch, tmp_path, entrada):
    a = _um_pedaco(monkeypatch, tmp_path)
    vistas = []

    def handler(req):
        vistas.append(req.content)
        return httpx.Response(200, json=_resposta(lingua="english"))

    r = t.transcrever(a, tmp_path, _cfg(), lingua=entrada, cliente=_cliente(handler))
    assert b'name="language"' not in vistas[0]
    assert r.lingua == "en"


def test_codigo_antigo_do_youtube():
    assert t._codigo_lingua("iw") == "he"
    assert t._codigo_lingua("fil") == "tl"


def test_cache_antigo_com_nome_de_lingua_e_normalizado(tmp_path):
    (tmp_path / "transcricao.json").write_text(
        Transcricao("pt-BR", []).to_json(), encoding="utf-8")
    assert t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg()).lingua == "pt"


@pytest.mark.parametrize("corpo", [
    b"<html>erro do proxy</html>",
    b"",
    b"[1, 2]",
    b"{}",
    b'{"error": "x"}',
    b'{"segments": [{"text": "a", "end": 1}]}',
    b'{"segments": [{"text": "a", "start": 0}]}',
    b'{"segments": [{"text": "a", "start": null, "end": 1}]}',
    b'{"segments": [], "words": [{"word": "a", "start": 0}]}',
    b'{"segments": ["a"]}',
    b'{"segments": [], "language": 3}',
])
def test_resposta_200_invalida_vira_erro_em_portugues(monkeypatch, tmp_path, corpo):
    a = _um_pedaco(monkeypatch, tmp_path)
    with pytest.raises(t.ErroTranscricao) as e:
        t.transcrever(a, tmp_path, _cfg(),
                      cliente=_cliente(lambda req: httpx.Response(200, content=corpo)))
    assert "resposta inválida" in str(e.value)
    assert not a.with_suffix(".json").exists()  # não guarda lixo: a próxima rodada pede de novo


def test_corpo_compactado_corrompido_vira_erro(monkeypatch, tmp_path):
    a = _um_pedaco(monkeypatch, tmp_path)

    def handler(req):
        raise httpx.DecodingError("gzip quebrado", request=req)

    with pytest.raises(t.ErroTranscricao, match="resposta inválida"):
        t.transcrever(a, tmp_path, _cfg(), cliente=_cliente(handler))


def test_pedaco_guardado_invalido_e_pedido_de_novo(monkeypatch, tmp_path):
    a = _um_pedaco(monkeypatch, tmp_path)
    chave = {"transcritor": "groq", "lingua": "", "deslocamento": 0.0,
             "sha256": hashlib.sha256(a.read_bytes()).hexdigest()}
    a.with_suffix(".json").write_text(
        json.dumps({"chave": chave, "resposta": {"segments": [{"text": "a"}]}}), encoding="utf-8")
    r = t.transcrever(a, tmp_path, _cfg(),
                      cliente=_cliente(lambda req: httpx.Response(200, json=_resposta())))
    assert r.palavras()[0].texto == "oi"


def test_repete_erro_de_conexao(monkeypatch, tmp_path, sem_espera):
    a = _um_pedaco(monkeypatch, tmp_path)
    chamadas = []

    def handler(req):
        chamadas.append(req)
        if len(chamadas) < 3:
            raise httpx.ConnectError("sem rede", request=req)
        return httpx.Response(200, json=_resposta())

    r = t.transcrever(a, tmp_path, _cfg(), cliente=_cliente(handler))
    assert len(chamadas) == 3 and sem_espera == [2, 4]
    assert r.palavras()[0].texto == "oi"


def test_erro_de_conexao_persistente(monkeypatch, tmp_path):
    a = _um_pedaco(monkeypatch, tmp_path)
    chamadas = []

    def handler(req):
        chamadas.append(req)
        raise httpx.ReadTimeout("demorou", request=req)

    with pytest.raises(t.ErroTranscricao, match="falha de conexão"):
        t.transcrever(a, tmp_path, _cfg(), cliente=_cliente(handler))
    assert len(chamadas) == 5


def test_pedaco_grande_demais_redivide_em_10_min(monkeypatch, tmp_path):
    grande, pequeno = tmp_path / "grande.flac", tmp_path / "pequeno.flac"
    grande.write_bytes(b"x" * 11)
    pequeno.write_bytes(b"x" * 10)
    monkeypatch.setattr(t, "LIMITE_BYTES", 10)
    pedidos = []

    def partir(audio, pasta, max_min=20):
        pedidos.append(max_min)
        return [(grande if max_min == 20 else pequeno, 0.0)]

    monkeypatch.setattr(t, "partir_audio", partir)
    enviados = []

    def handler(req):
        enviados.append(req.content)
        return httpx.Response(200, json=_resposta())

    t.transcrever(_audio_falso(tmp_path), tmp_path, _cfg(), cliente=_cliente(handler))
    assert pedidos == [20, 10]
    assert len(enviados) == 1 and b'filename="pequeno.flac"' in enviados[0]


def _audio_real(tmp_path, segundos, nome="live.flac"):
    src = tmp_path / nome
    subprocess.run(
        [shutil.which("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i",
         "sine=frequency=440:sample_rate=8000", "-t", str(segundos), str(src)], check=True)
    return src


def _espiar_codificacoes(monkeypatch):
    feitas = []
    original = t.subprocess.run

    def espia(cmd, *a, **k):
        if "-c:a" in cmd:
            feitas.append(cmd)
        return original(cmd, *a, **k)

    monkeypatch.setattr(t.subprocess, "run", espia)
    return feitas


sem_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="sem ffmpeg")


@sem_ffmpeg
def test_partir_audio_reaproveita_pedacos(monkeypatch, tmp_path):
    src = _audio_real(tmp_path, 150)
    feitas = _espiar_codificacoes(monkeypatch)
    primeira = t.partir_audio(src, tmp_path / "p", max_min=1)
    assert len(feitas) == 3
    feitas.clear()
    assert t.partir_audio(src, tmp_path / "p", max_min=1) == primeira
    assert feitas == []


@sem_ffmpeg
def test_partir_audio_refaz_so_o_que_nao_serve(monkeypatch, tmp_path):
    src = _audio_real(tmp_path, 150)
    pedacos = t.partir_audio(src, tmp_path / "p", max_min=1)
    pedacos[1][0].write_bytes(b"cortado no meio")
    pedacos[2][0].unlink()
    feitas = _espiar_codificacoes(monkeypatch)
    t.partir_audio(src, tmp_path / "p", max_min=1)
    assert len(feitas) == 2
    assert t._duracao(pedacos[1][0]) == pytest.approx(60, abs=0.5)


@sem_ffmpeg
def test_partir_audio_refaz_quando_muda_a_divisao_ou_o_audio(monkeypatch, tmp_path):
    # 180 s: o pedaço 1 dura 60 s tanto na divisão de 2 min quanto na de 1 min,
    # mas começa em outro ponto; só a duração não basta.
    src = _audio_real(tmp_path, 180)
    t.partir_audio(src, tmp_path / "p", max_min=2)
    feitas = _espiar_codificacoes(monkeypatch)
    t.partir_audio(src, tmp_path / "p", max_min=1)
    assert len(feitas) == 3
    _audio_real(tmp_path, 170)
    feitas.clear()
    t.partir_audio(src, tmp_path / "p", max_min=1)
    assert len(feitas) == 3


@sem_ffmpeg
def test_falha_do_ffmpeg_nao_deixa_pedaco_reaproveitavel(monkeypatch, tmp_path):
    src = _audio_real(tmp_path, 30)
    original = t.subprocess.run

    def quebra(cmd, *a, **k):
        if "-c:a" in cmd:
            t.Path(cmd[-1]).write_bytes(b"pela metade")
            return subprocess.CompletedProcess(cmd, 1, "", "erro")
        return original(cmd, *a, **k)

    monkeypatch.setattr(t.subprocess, "run", quebra)
    with pytest.raises(t.ErroTranscricao, match="ffmpeg"):
        t.partir_audio(src, tmp_path / "p")
    assert list((tmp_path / "p").iterdir()) == []


@sem_ffmpeg
def test_nova_rodada_com_divisao_de_10_min_nao_recodifica(monkeypatch, tmp_path):
    src = _audio_real(tmp_path, 1500)
    original = t.partir_audio
    pasta = tmp_path / "pedacos"
    # limite entre o tamanho de um pedaço de 20 min e um de 10 min
    grandes = original(src, tmp_path / "medida")
    monkeypatch.setattr(t, "LIMITE_BYTES", int(grandes[0][0].stat().st_size * 0.75))
    feitas = _espiar_codificacoes(monkeypatch)
    handler = lambda req: httpx.Response(200, json=_resposta())
    t.transcrever(src, tmp_path, _cfg(), cliente=_cliente(handler))
    assert len(feitas) == 2 + 3
    (tmp_path / "transcricao.json").unlink()
    feitas.clear()

    def nao_chamar(req):
        raise AssertionError("as respostas por pedaço deveriam valer")

    t.transcrever(src, tmp_path, _cfg(), cliente=_cliente(nao_chamar))
    assert feitas == []
    assert (pasta / "pedaco_000.json").exists()


@pytest.mark.parametrize("entrada,codigo", [
    ("pt-BR", "pt"), ("en-US", "en"), ("zh_Hans", "zh"), ("fil", "tl"), ("haw", "haw"),
    ("yue", "yue"), ("yue-HK", "yue"), ("Cantonese", "yue"), ("thai", "th"),
    ("vietnamese", "vi"), ("nb", "no"), ("jv", "jw"),
    ("und", None), ("zxx", None), ("mul", None), ("xx", None), ("klingon", None),
    ("", None), (None, None),
])
def test_codigo_lingua(entrada, codigo):
    assert t._codigo_lingua(entrada) == codigo


def test_conjunto_de_linguas_do_whisper():
    assert len(t._LINGUAS_WHISPER) == 100
    assert all(t._codigo_lingua(c) == c for c in t._LINGUAS_WHISPER)
    assert all(t._codigo_lingua(n) == c for c, n in t._LINGUAS_WHISPER.items())


@pytest.mark.parametrize("entrada", ["haw", "yue"])
def test_codigo_de_3_letras_e_enviado(monkeypatch, tmp_path, entrada):
    a = _um_pedaco(monkeypatch, tmp_path)
    vistas = []

    def handler(req):
        vistas.append(req.content)
        return httpx.Response(200, json=_resposta())

    r = t.transcrever(a, tmp_path, _cfg(), lingua=entrada, cliente=_cliente(handler))
    assert f'name="language"\r\n\r\n{entrada}\r\n'.encode() in vistas[0]
    assert r.lingua == entrada


def test_cache_de_pedaco_depende_do_conteudo(monkeypatch, tmp_path):
    a = _um_pedaco(monkeypatch, tmp_path)
    chamadas = []

    def handler(req):
        chamadas.append(req)
        return httpx.Response(200, json=_resposta())

    t.transcrever(a, tmp_path, _cfg(), cliente=_cliente(handler))
    (tmp_path / "transcricao.json").unlink()
    a.write_bytes(b"y")  # outro áudio, mesmo tamanho
    t.transcrever(a, tmp_path, _cfg(), cliente=_cliente(handler))
    assert len(chamadas) == 2


@sem_ffmpeg
def test_pedaco_que_nem_abre_e_rejeitado(monkeypatch, tmp_path):
    src = _audio_real(tmp_path, 30)
    original = t.subprocess.run

    def estraga(cmd, *a, **k):
        if "-c:a" not in cmd:
            return original(cmd, *a, **k)
        t.Path(cmd[-1]).write_bytes(b"lixo")  # ffmpeg "deu certo" mas o arquivo é ilegível
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(t.subprocess, "run", estraga)
    with pytest.raises(t.ErroTranscricao, match="corrompido"):
        t.partir_audio(src, tmp_path / "p")
    assert list((tmp_path / "p").iterdir()) == []


def _lavfi(destino, *args):
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y", *args, str(destino)], check=True)
    return destino


def _video_com_audio_curto(tmp_path, video_s, audio_s):
    return _lavfi(tmp_path / "curto.mp4",
                  "-f", "lavfi", "-i", f"color=s=64x64:d={video_s}",
                  "-f", "lavfi", "-i", f"sine=sample_rate=8000:duration={audio_s}",
                  "-c:v", "mpeg4", "-c:a", "aac")


@sem_ffmpeg
def test_audio_mais_curto_que_o_conteiner_e_aceito(monkeypatch, tmp_path, caplog):
    src = _video_com_audio_curto(tmp_path, 30, 20)
    pedacos = t.partir_audio(src, tmp_path / "p")
    assert [d for _, d in pedacos] == [0]
    assert t._duracao(pedacos[0][0]) == pytest.approx(20, abs=0.5)
    ficha = json.loads(pedacos[0][0].with_suffix(".corte.json").read_text(encoding="utf-8"))
    assert ficha["duracao"] == pytest.approx(20, abs=0.5)  # a medida, não a esperada
    assert "de áudio" in caplog.text
    feitas = _espiar_codificacoes(monkeypatch)
    assert t.partir_audio(src, tmp_path / "p") == pedacos
    assert feitas == []


@sem_ffmpeg
def test_trecho_final_sem_audio_nenhum_e_ignorado(tmp_path):
    src = _video_com_audio_curto(tmp_path, 150, 70)
    assert [d for _, d in t.partir_audio(src, tmp_path / "p", max_min=1)] == [0, 60]


@sem_ffmpeg
def test_nenhum_audio_no_arquivo_e_erro(monkeypatch, tmp_path):
    src = _audio_real(tmp_path, 30)
    monkeypatch.setattr(t, "_medir", lambda p: 0.0)
    with pytest.raises(t.ErroTranscricao, match="Não encontrei áudio"):
        t.partir_audio(src, tmp_path / "p")


@sem_ffmpeg
def test_buraco_nos_tempos_vira_silencio(tmp_path):
    # som de 0 a 10 s e de 15 a 30 s, sem nada (nem silêncio) no meio
    src = _lavfi(tmp_path / "buraco.mka", "-f", "lavfi", "-i", "sine=sample_rate=8000:duration=30",
                 "-af", "aselect='not(between(t,10,15))'", "-c:a", "aac")
    pedacos = t.partir_audio(src, tmp_path / "p")
    assert t._duracao(pedacos[0][0]) == pytest.approx(30, abs=0.5)
    r = subprocess.run(
        [shutil.which("ffmpeg"), "-i", str(pedacos[0][0]), "-af", "silencedetect=d=1", "-f",
         "null", "-"], capture_output=True, text=True, check=True)
    ini, fim = (float(r.stderr.split(f"silence_{x}: ")[1].split()[0]) for x in ("start", "end"))
    assert (ini, fim) == (pytest.approx(10, abs=0.5), pytest.approx(15, abs=0.5))


@sem_ffmpeg
def test_sobra_minuscula_no_fim_nao_e_rejeitada(tmp_path):
    src = _audio_real(tmp_path, 60.3)
    assert len(t.partir_audio(src, tmp_path / "p", max_min=1)) == 2


def test_sobra_de_centesimos_no_fim_nao_vira_pedaco():
    from cortes import transcrever
    assert transcrever.MINIMO_PEDACO == 0.1
