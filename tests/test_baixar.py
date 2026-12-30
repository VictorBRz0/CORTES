import json
import subprocess

import pytest

from cortes import baixar
from cortes.baixar import ErroDownload


def _ok(saida="", erro="", codigo=0):
    return subprocess.CompletedProcess([], codigo, saida, erro)


def _runner(monkeypatch, fn):
    chamadas = []

    def falso(args, timeout=None):
        chamadas.append(list(args))
        falso.timeouts.append(timeout)
        return fn(args)

    falso.timeouts = []

    monkeypatch.setattr(baixar, "_rodar", falso)
    return chamadas


def test_playlist_recusada(monkeypatch, tmp_path):
    _runner(monkeypatch, lambda a: _ok(json.dumps({"_type": "playlist", "id": "x"})))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_info("https://youtube.com/playlist?list=1", tmp_path)
    assert "playlist" in str(e.value)


def test_ao_vivo_recusado(monkeypatch, tmp_path):
    _runner(monkeypatch, lambda a: _ok(json.dumps({"id": "x", "is_live": True})))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_info("https://youtube.com/watch?v=x", tmp_path)
    assert "ainda não terminou" in str(e.value)


def test_login(monkeypatch, tmp_path):
    _runner(monkeypatch, lambda a: _ok(erro="ERROR: Sign in to confirm you're not a bot", codigo=1))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_info("https://youtube.com/watch?v=x", tmp_path)
    assert "cookies" in str(e.value)


def test_site_nao_suportado(monkeypatch, tmp_path):
    _runner(monkeypatch, lambda a: _ok(erro="ERROR: Unsupported URL: https://x.com", codigo=1))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_info("https://x.com", tmp_path)
    assert "suportado" in str(e.value)


def test_info_ok_grava_json_e_cookies(monkeypatch, tmp_path):
    d = {"id": "abc", "title": "T", "channel": "C", "duration": 100, "webpage_url": "https://y/abc",
         "extractor_key": "Youtube", "language": "pt-BR", "is_live": False}
    chamadas = _runner(monkeypatch, lambda a: _ok(json.dumps(d)))
    info = baixar.baixar_info("https://y/abc", tmp_path, cookies="chrome")
    assert info["id"] == "abc" and info["canal"] == "C" and info["lingua"] == "pt-br"
    assert json.loads((tmp_path / "info.json").read_text(encoding="utf-8"))["titulo"] == "T"
    assert "--cookies-from-browser" in chamadas[0] and "chrome" in chamadas[0]


def test_chat_sem_replay(monkeypatch, tmp_path):
    _runner(monkeypatch, lambda a: _ok())
    assert baixar.baixar_chat({"link": "l", "site": "Youtube"}, tmp_path) == []


def test_chat_youtube_ordenado(monkeypatch, tmp_path):
    def fn(a):
        linhas = ['{"replayChatItemAction":{"actions":[{"addChatItemAction":{}}],"videoOffsetTimeMsec":"5000"}}',
                  '{"replayChatItemAction":{"actions":[{"addChatItemAction":{}}],"videoOffsetTimeMsec":"1500"}}']
        (tmp_path / "chat.live_chat.json").write_text("\n".join(linhas), encoding="utf-8")
        return _ok()

    _runner(monkeypatch, fn)
    assert baixar.baixar_chat({"link": "l", "site": "Youtube"}, tmp_path) == [1.5, 5.0]


def test_audio_baixa(monkeypatch, tmp_path):
    def fn(a):
        (tmp_path / "audio.m4a").write_bytes(b"x")
        return _ok()

    _runner(monkeypatch, fn)
    assert baixar.baixar_audio({"link": "l"}, tmp_path) == tmp_path / "audio.m4a"


def test_audio_falha(monkeypatch, tmp_path):
    _runner(monkeypatch, lambda a: _ok(erro="boom", codigo=1))
    with pytest.raises(ErroDownload):
        baixar.baixar_audio({"link": "l"}, tmp_path)


def test_trecho_reaproveitado(monkeypatch, tmp_path):
    (tmp_path / "trechos").mkdir()
    (tmp_path / "trechos" / "03.mp4").write_bytes(b"x" * 200000)
    chamadas = _runner(monkeypatch, lambda a: _ok())
    r = baixar.baixar_trecho({"link": "l"}, tmp_path, 3, 100, 130)
    assert r == tmp_path / "trechos" / "03.mp4" and chamadas == []


def test_trecho_baixa_com_folga(monkeypatch, tmp_path):
    def fn(a):
        (tmp_path / "trechos" / "01.mp4").write_bytes(b"x" * 200000)
        return _ok()

    chamadas = _runner(monkeypatch, fn)
    r = baixar.baixar_trecho({"link": "l"}, tmp_path, 1, 1.0, 30.0)
    assert r == tmp_path / "trechos" / "01.mp4"
    i = chamadas[0].index("--download-sections")
    assert chamadas[0][i + 1] == "*0:00:00-0:00:32"


def test_info_usa_no_playlist_e_timeout(monkeypatch, tmp_path):
    d = {"id": "abc", "title": "T", "webpage_url": "https://y/abc", "extractor_key": "Youtube"}
    vistos = []

    def falso(args, timeout=None):
        vistos.append((list(args), timeout))
        return _ok(json.dumps(d))

    monkeypatch.setattr(baixar, "_rodar", falso)
    baixar.baixar_info("https://www.youtube.com/watch?v=abc&list=RDabc", tmp_path)
    args, timeout = vistos[0]
    assert "--no-playlist" in args and timeout == 120


@pytest.mark.parametrize("dados,trecho", [
    ({"id": "x", "live_status": "post_live"}, "replay ainda está sendo processado"),
    ({"id": "x", "live_status": "is_upcoming"}, "ainda não começou"),
    ({"id": "x", "is_upcoming": True}, "ainda não começou"),
])
def test_live_sem_replay_ou_futura_recusada(monkeypatch, tmp_path, dados, trecho):
    _runner(monkeypatch, lambda a: _ok(json.dumps(dados)))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_info("https://youtube.com/watch?v=x", tmp_path)
    assert trecho in str(e.value)


def test_timeout_vira_erro_em_portugues(monkeypatch):
    def lento(*a, **k):
        raise subprocess.TimeoutExpired(cmd="yt-dlp", timeout=120)

    monkeypatch.setattr(baixar.subprocess, "run", lento)
    with pytest.raises(ErroDownload) as e:
        baixar._rodar(["-J", "l"], timeout=120)
    assert "demorou demais" in str(e.value)


def test_rodar_nao_esconde_avisos(monkeypatch):
    vistos = {}

    def falso(cmd, **k):
        vistos["cmd"] = cmd
        vistos["timeout"] = k.get("timeout")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(baixar.subprocess, "run", falso)
    baixar._rodar(["-J", "l"], timeout=7)
    assert "--no-warnings" not in vistos["cmd"] and vistos["timeout"] == 7


def test_aviso_aparece_no_erro(monkeypatch, tmp_path):
    erro = ("WARNING: [youtube] YouTube extraction without a JS runtime has been deprecated\n"
            "[youtube] x: Downloading webpage\n"
            "ERROR: [youtube] x: Requested format is not available")
    _runner(monkeypatch, lambda a: _ok(erro=erro, codigo=1))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_audio({"link": "l"}, tmp_path)
    msg = str(e.value)
    assert "JS runtime" in msg and "Requested format" in msg and "Downloading webpage" not in msg
    assert "deno" in msg


def test_timeouts_por_tipo(monkeypatch, tmp_path):
    def fn(a):
        if "--download-sections" in a:
            (tmp_path / "trechos" / "01.mp4").write_bytes(b"x" * 200000)
        else:
            (tmp_path / "audio.m4a").write_bytes(b"x")
        return _ok()

    vistos = []

    def falso(args, timeout=None):
        vistos.append(timeout)
        return fn(args)

    monkeypatch.setattr(baixar, "_rodar", falso)
    baixar.baixar_audio({"link": "l"}, tmp_path)
    baixar.baixar_chat({"link": "l", "site": "Youtube"}, tmp_path)
    baixar.baixar_trecho({"link": "l"}, tmp_path, 1, 1.0, 30.0)
    assert vistos == [3 * 3600, 30 * 60, 30 * 60]


def test_trecho_remux_mp4(monkeypatch, tmp_path):
    def fn(a):
        (tmp_path / "trechos" / "01.mp4").write_bytes(b"x" * 200000)
        return _ok()

    chamadas = _runner(monkeypatch, fn)
    baixar.baixar_trecho({"link": "l"}, tmp_path, 1, 1.0, 30.0)
    i = chamadas[0].index("--remux-video")
    assert chamadas[0][i + 1] == "mp4"


def test_chat_que_demora_nao_para_o_trabalho(monkeypatch, tmp_path):
    def lento(args, timeout=None):
        raise ErroDownload("O download demorou demais")

    monkeypatch.setattr(baixar, "_rodar", lento)
    assert baixar.baixar_chat({"link": "l", "site": "Youtube"}, tmp_path) == []


@pytest.mark.parametrize("erro", [
    "WARNING: [youtube] Sign in to get better formats\nERROR: [youtube] x: Video unavailable",
    "WARNING: [youtube] Skipping client that requires login\nTraceback (most recent call last):\nOSError: disk full",
])
def test_aviso_com_palavra_de_login_nao_esconde_o_erro(monkeypatch, tmp_path, erro):
    _runner(monkeypatch, lambda a: _ok(erro=erro, codigo=1))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_audio({"link": "l"}, tmp_path)
    msg = str(e.value)
    assert "pede login" not in msg
    assert erro.splitlines()[-1] in msg


@pytest.mark.parametrize("erro", [
    "WARNING: aviso qualquer\nERROR: [youtube] x: Private video",
    "WARNING: aviso qualquer\n[youtube] x: Please log in to continue",
])
def test_login_real_continua_detectado_com_avisos(monkeypatch, tmp_path, erro):
    _runner(monkeypatch, lambda a: _ok(erro=erro, codigo=1))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_audio({"link": "l"}, tmp_path)
    assert "pede login" in str(e.value)


@pytest.mark.parametrize("causa", [
    'Traceback (most recent call last):\n  File "a.py", line 1\nKeyError: \'formats\'',
    "[https @ 0x55] Server returned 403 Forbidden\nConversion failed!",
])
def test_causa_sem_prefixo_aparece_junto_dos_avisos(monkeypatch, tmp_path, causa):
    erro = "WARNING: [youtube] um aviso\n" + causa
    _runner(monkeypatch, lambda a: _ok(erro=erro, codigo=1))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_audio({"link": "l"}, tmp_path)
    msg = str(e.value)
    assert "um aviso" in msg and causa in msg


def test_resumo_longo_guarda_aviso_e_final_da_causa(monkeypatch, tmp_path):
    erro = ("WARNING: um aviso " + "a" * 2000 + " fim do aviso\n"
            + "linha de saida do ffmpeg\n" * 200 + "Conversion failed!\n"
            + "WARNING: ultimo aviso")
    _runner(monkeypatch, lambda a: _ok(erro=erro, codigo=1))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_audio({"link": "l"}, tmp_path)
    msg = str(e.value)
    assert "Conversion failed!" in msg and "ultimo aviso" in msg
    assert len(msg) < 900


def test_chat_com_erro_do_ytdlp_registra_o_motivo(monkeypatch, tmp_path, caplog):
    _runner(monkeypatch, lambda a: _ok(erro="ERROR: HTTP Error 500", codigo=1))
    assert baixar.baixar_chat({"link": "l", "site": "Youtube"}, tmp_path) == []
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert "chat" in caplog.text and "HTTP Error 500" in caplog.text


def test_chat_com_tempo_esgotado_registra_o_motivo(monkeypatch, tmp_path, caplog):
    def lento(args, timeout=None):
        raise ErroDownload("O download demorou demais")

    monkeypatch.setattr(baixar, "_rodar", lento)
    assert baixar.baixar_chat({"link": "l", "site": "Youtube"}, tmp_path) == []
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert "demorou demais" in caplog.text


def test_chat_sem_replay_nao_registra_aviso(monkeypatch, tmp_path, caplog):
    _runner(monkeypatch, lambda a: _ok(erro="WARNING: There are no subtitles for the requested languages"))
    assert baixar.baixar_chat({"link": "l", "site": "Youtube"}, tmp_path) == []
    assert caplog.records == []


def test_chat_twitch_rechat(monkeypatch, tmp_path):
    def fn(a):
        msgs = [{"content_offset_seconds": 12.5}, {"content_offset_seconds": 3}]
        (tmp_path / "chat.rechat.json").write_text(json.dumps(msgs), encoding="utf-8")
        return _ok()

    chamadas = _runner(monkeypatch, fn)
    assert baixar.baixar_chat({"link": "l", "site": "TwitchVod"}, tmp_path) == [3.0, 12.5]
    i = chamadas[0].index("--sub-langs")
    assert chamadas[0][i + 1] == "rechat"


def test_trecho_folga_dos_dois_lados(monkeypatch, tmp_path):
    def fn(a):
        (tmp_path / "trechos" / "02.mp4").write_bytes(b"x" * 200000)
        return _ok()

    chamadas = _runner(monkeypatch, fn)
    baixar.baixar_trecho({"link": "l"}, tmp_path, 2, 100.0, 130.0)
    i = chamadas[0].index("--download-sections")
    assert chamadas[0][i + 1] == "*0:01:38-0:02:12"


@pytest.mark.parametrize("codigo", [0, 1])  # 0: o yt-dlp diz que deu certo, mas nao gerou o arquivo
def test_trecho_falha_vira_erro(monkeypatch, tmp_path, codigo):
    _runner(monkeypatch, lambda a: _ok(erro="ERROR: ffmpeg exited with code 1", codigo=codigo))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_trecho({"link": "l"}, tmp_path, 4, 100.0, 130.0)
    assert "baixar o trecho 4" in str(e.value) and "ffmpeg exited" in str(e.value)


def test_audio_reaproveitado(monkeypatch, tmp_path):
    (tmp_path / "audio.m4a").write_bytes(b"x")
    chamadas = _runner(monkeypatch, lambda a: _ok())
    assert baixar.baixar_audio({"link": "l"}, tmp_path) == tmp_path / "audio.m4a"
    assert chamadas == []


def test_audio_pela_metade_nao_e_reaproveitado(monkeypatch, tmp_path):
    (tmp_path / "audio.m4a.part").write_bytes(b"x")

    def fn(a):
        (tmp_path / "audio.m4a").write_bytes(b"x")
        return _ok()

    chamadas = _runner(monkeypatch, fn)
    assert baixar.baixar_audio({"link": "l"}, tmp_path) == tmp_path / "audio.m4a"
    assert len(chamadas) == 1


def test_causa_sem_prefixo_aparece_mesmo_com_linha_error(monkeypatch, tmp_path):
    erro = ("WARNING: um aviso\n[https @ 0x55] Server returned 403 Forbidden\n"
            "ERROR: ffmpeg exited with code 1")
    _runner(monkeypatch, lambda a: _ok(erro=erro, codigo=1))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_audio({"link": "l"}, tmp_path)
    msg = str(e.value)
    assert "um aviso" in msg and "403 Forbidden" in msg and "ffmpeg exited" in msg


def test_linha_error_nao_se_perde_no_meio_de_saida_longa(monkeypatch, tmp_path):
    erro = "ERROR: causa principal\n" + "linha de saida do ffmpeg\n" * 200 + "Conversion failed!"
    _runner(monkeypatch, lambda a: _ok(erro=erro, codigo=1))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_audio({"link": "l"}, tmp_path)
    msg = str(e.value)
    assert "ERROR: causa principal" in msg and "Conversion failed!" in msg and len(msg) < 900


def test_error_do_ffmpeg_nao_conta_como_linha_error(monkeypatch, tmp_path):
    erro = "[youtube] x: Please log in to continue\nError opening input"
    _runner(monkeypatch, lambda a: _ok(erro=erro, codigo=1))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_audio({"link": "l"}, tmp_path)
    assert "pede login" in str(e.value)


def test_avisos_cortados_por_linhas_inteiras(monkeypatch, tmp_path):
    avisos = ["WARNING: aviso %02d %s" % (i, "a" * 80) for i in range(20)]
    erro = "\n".join(avisos + ["ERROR: falhou"])
    _runner(monkeypatch, lambda a: _ok(erro=erro, codigo=1))
    with pytest.raises(ErroDownload) as e:
        baixar.baixar_audio({"link": "l"}, tmp_path)
    linhas = str(e.value).splitlines()[1:]
    assert linhas[-1] == "ERROR: falhou" and avisos[-1] in linhas
    assert all(l in avisos for l in linhas[:-1]) and len("\n".join(linhas)) <= 800


def test_aviso_do_chat_diz_que_pode_estar_incompleto(monkeypatch, tmp_path, caplog):
    _runner(monkeypatch, lambda a: _ok(erro="ERROR: x", codigo=1))
    baixar.baixar_chat({"link": "l", "site": "Youtube"}, tmp_path)
    assert "o chat pode estar ausente ou incompleto" in caplog.text


def test_trecho_com_codigo_de_erro_e_arquivo_presente_vira_erro(monkeypatch, tmp_path):
    def fn(a):
        (tmp_path / "trechos" / "05.mp4").write_bytes(b"x" * 200000)
        return _ok(erro="ERROR: interrompido", codigo=1)

    _runner(monkeypatch, fn)
    with pytest.raises(ErroDownload):
        baixar.baixar_trecho({"link": "l"}, tmp_path, 5, 100.0, 130.0)


@pytest.mark.parametrize("estoura_tempo", [False, True])
def test_trecho_que_falha_apaga_o_parcial(monkeypatch, tmp_path, estoura_tempo):
    destino = tmp_path / "trechos" / "06.mp4"

    def fn(a):
        destino.write_bytes(b"x" * 200000)
        if estoura_tempo:
            raise ErroDownload("O download demorou demais")
        return _ok(erro="ERROR: interrompido", codigo=1)

    chamadas = _runner(monkeypatch, fn)
    for _ in range(2):  # a segunda tentativa baixa de novo, sem aproveitar o arquivo quebrado
        with pytest.raises(ErroDownload):
            baixar.baixar_trecho({"link": "l"}, tmp_path, 6, 100.0, 130.0)
        assert not destino.exists()
    assert len(chamadas) == 2


@pytest.mark.parametrize("do_site,esperado", [("fil", "fil"), (" pt-BR ", "pt-br"), ("und", "und"), ("  ", None)])
def test_info_passa_o_codigo_de_lingua_inteiro(monkeypatch, tmp_path, do_site, esperado):
    _runner(monkeypatch, lambda a: _ok(json.dumps({"id": "x", "language": do_site})))
    assert baixar.baixar_info("https://y/x", tmp_path)["lingua"] == esperado
