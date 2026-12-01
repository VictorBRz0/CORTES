"""Texto do post de cada corte: legenda, hashtags e crédito ao canal com o link no momento certo."""
from __future__ import annotations

from cortes.tipos import Momento

MAX_POST = 300


def link_com_tempo(info: dict, ini: float) -> str:
    """Link do vídeo original já no segundo em que o corte começa."""
    segundos = int(max(0.0, ini))
    if info.get("site") == "Youtube" and info.get("id"):
        return "https://youtu.be/%s?t=%d" % (info["id"], segundos)
    link = info.get("link") or info.get("webpage_url") or ""
    if str(info.get("site") or "").startswith("Twitch") or "twitch.tv/" in link:
        h, r = divmod(segundos, 3600)
        return link + ("&t=" if "?" in link else "?t=") + "%dh%02dm%02ds" % (h, r // 60, r % 60)
    return link + ("&t=" if "?" in link else "?t=") + str(segundos)


def _cortar(texto: str, limite: int) -> str:
    if len(texto) <= limite:
        return texto
    corte = texto[: limite - 1]
    if " " in corte:
        corte = corte[: corte.rindex(" ")]
    return corte.rstrip(" ,;:-") + "…"


def texto_do_post(m: Momento, info: dict, link_com_tempo: str) -> str:
    """Post (≤300 caracteres) + linha em branco + hashtags + linha em branco + 🎥 @canal e o link."""
    canal = str(info.get("uploader") or info.get("canal") or info.get("channel") or "").strip().lstrip("@")
    tags = " ".join("#" + h.strip().lstrip("#") for h in m.hashtags if h.strip().lstrip("#"))
    post = _cortar(" ".join(m.post.split()), MAX_POST)
    credito = ("🎥 @%s %s" % (canal, link_com_tempo)) if canal else "🎥 %s" % link_com_tempo
    return "\n\n".join([post, tags, credito])
