import json
import subprocess

import pytest

from cortes import baixar
from cortes.baixar import ErroDownload


def _ok(saida="", erro="", codigo=0):
    return subprocess.CompletedProcess([], codigo, saida, erro)


def _runner(monkeypatch, fn):
    chamadas = []

    def falso(args):
        chamadas.append(list(args))
        return fn(args)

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
    assert info["id"] == "abc" and info["canal"] == "C" and info["lingua"] == "pt"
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
