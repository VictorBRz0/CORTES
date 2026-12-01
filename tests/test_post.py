from cortes.post import link_com_tempo, texto_do_post
from cortes.tipos import Momento


def _momento(**kw):
    base = dict(n=1, ini=754.6, fim=790.0, nota=82, motivo="m", titulo="Ele não acreditou",
                gancho="ELE NÃO ACREDITOU 😱", post="O streamer viu o carro sumir na frente dele e travou. " * 3,
                hashtags=["gta6", "#cortes", "live", "games", "viral"])
    base.update(kw)
    return Momento(**base)


def test_post():
    info = {"id": "abc123", "site": "Youtube", "canal": "Fulano", "link": "https://www.youtube.com/watch?v=abc123"}
    texto = texto_do_post(_momento(), info, link_com_tempo(info, 754.6))
    partes = texto.split("\n\n")
    assert len(partes) == 3
    post, tags, credito = partes
    assert 0 < len(post) <= 300
    hashtags = tags.split()
    assert 4 <= len(hashtags) <= 6
    assert all(h.startswith("#") and not h.startswith("##") for h in hashtags)
    ultima = texto.splitlines()[-1]
    assert "@" in ultima and "t=" in ultima
    assert ultima.startswith("🎥 @Fulano")


def test_link_com_tempo():
    yt = {"id": "abc123", "site": "Youtube", "link": "https://www.youtube.com/watch?v=abc123"}
    assert link_com_tempo(yt, 754.9) == "https://youtu.be/abc123?t=754"
    tw = {"id": "v99", "site": "TwitchVod", "link": "https://www.twitch.tv/videos/99"}
    assert link_com_tempo(tw, 61.2) == "https://www.twitch.tv/videos/99?t=0h01m01s"
    assert link_com_tempo(tw, 3723.9) == "https://www.twitch.tv/videos/99?t=1h02m03s"
    outro = {"id": "x", "site": "Generic", "link": "https://exemplo.com/v?id=3"}
    assert link_com_tempo(outro, 5) == "https://exemplo.com/v?id=3&t=5"


def test_post_sem_hashtags_extras():
    info = {"id": "abc", "site": "Youtube", "uploader": "Ciclano", "link": "https://youtu.be/abc"}
    texto = texto_do_post(_momento(post="Curto.", hashtags=["a", "b", "c", "d"]), info, "https://youtu.be/abc?t=1")
    assert texto == "Curto.\n\n#a #b #c #d\n\n🎥 @Ciclano https://youtu.be/abc?t=1"
