import json
import os
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cortes.baixar import ErroDownload
from cortes.config import Config, ErroConfig
from cortes.web import app as web

INFO = {"id": "abc123", "titulo": "Live boa", "canal": "Fulano", "duracao": 7200,
        "link": "https://www.youtube.com/watch?v=abc123", "site": "Youtube", "lingua": "pt"}
LINK = "https://www.youtube.com/watch?v=abc123"


def _momento(n, titulo, arquivo):
    return {"n": n, "ini": 100.0 * n, "fim": 100.0 * n + 30, "nota": 80, "motivo": "motivo", "titulo": titulo,
            "gancho": "ELE NÃO ACREDITOU", "post": "O streamer travou.", "hashtags": ["a", "b", "c", "d"],
            "layout": "auto", "camera": None, "arquivo": arquivo, "erro": None, "trecho": [0, 1]}


@pytest.fixture
def cfg(tmp_path):
    return Config(groq_key="g", openai_key=None, anthropic_key="a", pasta_saida=tmp_path / "saida")


@pytest.fixture
def casa(tmp_path, monkeypatch):
    casa = tmp_path / "casa"
    monkeypatch.setenv("CORTES_HOME", str(casa))
    return casa


@pytest.fixture
def falso(monkeypatch, cfg):
    """rodar falso: escreve um trabalho pronto com dois cortes; pode ser segurado por um Event."""
    ctl = {"segurar": None, "rodados": []}

    def rodar(tr, cfg_, avisar):
        ctl["rodados"].append(tr.id)
        tr.estado = "baixando"
        avisar(tr)
        if ctl["segurar"] is not None:
            ctl["segurar"].wait(5)
        pasta = cfg_.pasta_saida / "abc123"
        (pasta / "cortes").mkdir(parents=True, exist_ok=True)
        (pasta / "info.json").write_text(json.dumps(INFO), encoding="utf-8")
        (pasta / "cortes" / "01-x.mp4").write_bytes(b"mp4")
        (pasta / "cortes" / "01-x.txt").write_text("O streamer travou.\n\n#a #b\n\n🎥 @Fulano", encoding="utf-8")
        (pasta / "momentos.json").write_text(json.dumps([_momento(1, "X", "cortes/01-x.mp4")]), encoding="utf-8")
        (pasta / "quase.json").write_text(json.dumps([_momento(2, "Quase", None)]), encoding="utf-8")
        tr.pasta = pasta
        tr.estado, tr.progresso, tr.mensagem = "pronto", 1.0, "Pronto: 1 corte."
        avisar(tr)

    monkeypatch.setattr(web, "rodar", rodar)
    monkeypatch.setattr(web, "baixar_info", lambda link, pasta, cookies=None: dict(INFO))
    return ctl


@pytest.fixture
def cliente(cfg, casa, falso):
    with TestClient(web.criar_app(obter_config=lambda: cfg), base_url="http://127.0.0.1") as c:
        yield c


def _esperar(cliente, id_, estados, timeout=5.0):
    fim = time.time() + timeout
    while time.time() < fim:
        d = cliente.get("/api/trabalhos/%s" % id_).json()
        if d["estado"] in estados:
            return d
        time.sleep(0.02)
    raise AssertionError("trabalho %s não chegou em %s (está %s)" % (id_, estados, d["estado"]))


def _novo(cliente, **kw):
    r = cliente.post("/api/trabalhos", json=dict({"link": LINK}, **kw))
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_cria_trabalho(cliente):
    id_ = _novo(cliente, quantos=2, lingua_saida="en", gancho=False)
    d = cliente.get("/api/trabalhos/%s" % id_).json()
    assert d["estado"] in ("fila", "baixando", "pronto")
    assert d["quantos"] == 2 and d["lingua_saida"] == "en" and d["gancho"] is False
    d = _esperar(cliente, id_, ("pronto",))
    assert d["titulo"] == "Live boa"
    assert [m["n"] for m in d["momentos"]] == [1]
    m = d["momentos"][0]
    assert m["video"] == "/arquivos/abc123/cortes/01-x.mp4"
    assert m["texto_post"].startswith("O streamer travou.")
    assert [q["titulo"] for q in d["quase"]] == ["Quase"]
    assert [t["id"] for t in cliente.get("/api/trabalhos").json()] == [id_]


def test_link_vazio(cliente):
    r = cliente.post("/api/trabalhos", json={"link": "  "})
    assert r.status_code == 422
    assert "link" in r.json()["erro"].lower()
    r = cliente.post("/api/trabalhos", json={"link": LINK, "quantos": "muitos"})
    assert r.status_code == 422 and "inválid" in r.json()["erro"]
    assert cliente.get("/api/trabalhos").json() == []


def test_fila_um_por_vez(cliente, falso):
    falso["segurar"] = threading.Event()
    a = _novo(cliente)
    _esperar(cliente, a, ("baixando",))
    b = _novo(cliente)
    time.sleep(0.2)
    assert cliente.get("/api/trabalhos/%s" % b).json()["estado"] == "fila"
    assert falso["rodados"] == [a]
    falso["segurar"].set()
    _esperar(cliente, a, ("pronto",))
    _esperar(cliente, b, ("pronto",))
    assert falso["rodados"] == [a, b]


def test_regerar_endpoint(cliente, monkeypatch, cfg):
    id_ = _novo(cliente)
    _esperar(cliente, id_, ("pronto",))
    chamadas = []

    def regerar(tr, n, mudancas, cfg_):
        chamadas.append((tr.id, n, mudancas))
        saida = tr.pasta / "cortes" / "01-x-v2.mp4"
        saida.write_bytes(b"v2")
        return saida

    monkeypatch.setattr(web, "regerar", regerar)
    mud = {"gancho": "NOVO", "ini_delta": -2, "layout": "camera", "camera": [1, 2, 30, 40]}
    r = cliente.post("/api/trabalhos/%s/cortes/1" % id_, json={"mudancas": mud})
    assert r.status_code == 200, r.text
    assert chamadas == [(id_, 1, mud)]
    assert r.json()["arquivo"].endswith("01-x-v2.mp4") and "-v2" in r.json()["arquivo"]

    def recusa(tr, n, mudancas, cfg_):
        raise ValueError("O corte precisa ter entre 15 e 60 segundos (ficaria com 70 s).")

    monkeypatch.setattr(web, "regerar", recusa)
    r = cliente.post("/api/trabalhos/%s/cortes/1" % id_, json={"mudancas": {"fim_delta": 40}})
    assert r.status_code == 400 and "entre 15 e 60" in r.json()["erro"]

    def quebra(tr, n, mudancas, cfg_):
        raise ErroDownload("Não consegui baixar o trecho 1")

    monkeypatch.setattr(web, "regerar", quebra)
    r = cliente.post("/api/trabalhos/%s/cortes/1" % id_, json={"mudancas": {}})
    assert r.status_code == 500 and r.json()["erro"] == "Não consegui baixar o trecho 1"
    assert cliente.post("/api/trabalhos/nao-existe/cortes/1", json={"mudancas": {}}).status_code == 404


def test_promover_endpoint(cliente, monkeypatch):
    id_ = _novo(cliente)
    _esperar(cliente, id_, ("pronto",))
    chamadas = []

    def promover(tr, k, cfg_):
        chamadas.append((tr.id, k))
        return tr.pasta / "cortes" / "02-quase.mp4"

    monkeypatch.setattr(web, "promover", promover)
    r = cliente.post("/api/trabalhos/%s/quase/0" % id_)
    assert r.status_code == 200, r.text
    assert chamadas == [(id_, 0)] and r.json()["arquivo"] == "/arquivos/abc123/cortes/02-quase.mp4"


def test_arquivos_fora_da_pasta(cliente, cfg, tmp_path):
    (tmp_path / "segredo.txt").write_text("não", encoding="utf-8")
    assert cliente.get("/arquivos/../../etc/passwd").status_code == 404
    assert cliente.get("/arquivos/%2e%2e/segredo.txt").status_code == 404
    assert cliente.get("/arquivos/..%2fsegredo.txt").status_code == 404
    assert cliente.get("/arquivos/nada.mp4").status_code == 404
    (cfg.pasta_saida / "v").mkdir(parents=True)
    (cfg.pasta_saida / "v" / "a.txt").write_text("ok", encoding="utf-8")
    r = cliente.get("/arquivos/v/a.txt")
    assert r.status_code == 200 and r.text == "ok"


def test_estimar_e_canal_visto(cliente, casa):
    r = cliente.get("/api/estimar", params={"link": LINK})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["duracao_s"] == 7200 and d["canal"] == "Fulano" and d["primeira_vez_do_canal"] is True
    assert d["custo_usd"] == pytest.approx(0.08)
    id_ = _novo(cliente)
    _esperar(cliente, id_, ("pronto",))
    assert cliente.get("/api/estimar", params={"link": LINK}).json()["primeira_vez_do_canal"] is False
    assert json.loads((casa / "canais.json").read_text(encoding="utf-8")) == ["Fulano"]


def test_estimar_erro_em_portugues(cliente, monkeypatch):
    def falha(link, pasta, cookies=None):
        raise ErroDownload("Esse link é de uma playlist ou canal. Envie o link de um único vídeo.")
    monkeypatch.setattr(web, "baixar_info", falha)
    r = cliente.get("/api/estimar", params={"link": LINK})
    assert r.status_code == 400 and "playlist" in r.json()["erro"]
    assert cliente.get("/api/estimar", params={"link": ""}).status_code == 422


def test_config_invalida_nao_derruba(casa, falso):
    def sem_config():
        raise ErroConfig("Falta a chave 'anthropic_key' no arquivo /x/config.toml.")
    with TestClient(web.criar_app(obter_config=sem_config), base_url="http://127.0.0.1") as c:
        assert c.get("/").status_code == 200
        d = c.get("/api/config").json()
        assert d["ok"] is False and "anthropic_key" in d["erro"] and d["caminho"].endswith("config.toml")
        r = c.post("/api/trabalhos", json={"link": LINK})
        assert r.status_code == 400 and "anthropic_key" in r.json()["erro"]


def test_reinicio_marca_interrompido_e_tenta_de_novo(cfg, casa, falso):
    falso["segurar"] = threading.Event()
    with TestClient(web.criar_app(obter_config=lambda: cfg), base_url="http://127.0.0.1") as c:
        a = _novo(c)
        _esperar(c, a, ("baixando",))
    salvo = json.loads((casa / "trabalhos.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in salvo] == [a] and salvo[0]["estado"] == "baixando"
    falso["segurar"].set()
    time.sleep(0.1)  # o worker do app antigo termina; o estado salvo continua o de antes do reinício
    salvo[0]["estado"] = "baixando"
    (casa / "trabalhos.json").write_text(json.dumps(salvo), encoding="utf-8")
    falso["segurar"] = None
    with TestClient(web.criar_app(obter_config=lambda: cfg), base_url="http://127.0.0.1") as c:
        d = c.get("/api/trabalhos/%s" % a).json()
        assert d["estado"] == "erro" and "Interrompido" in d["mensagem"]
        assert c.post("/api/trabalhos/%s/tentar" % a).status_code == 200
        _esperar(c, a, ("pronto",))


def test_pagina_estatica(cliente):
    r = cliente.get("/")
    assert r.status_code == 200 and "Cortes Virais" in r.text
    assert cliente.get("/static/app.js").status_code == 200
    assert cliente.get("/static/app.css").status_code == 200


@pytest.mark.parametrize("link", ["--exec=rm -rf ~", "file:///etc/passwd", "https://youtu.be/a b",
                                  "https://youtu.be/a\nb", "-o/tmp/x https://youtu.be/a"])
def test_links_perigosos_recusados(cliente, link):
    r = cliente.post("/api/trabalhos", json={"link": link})
    assert r.status_code == 422, link
    assert cliente.get("/api/estimar", params={"link": link}).status_code == 422
    assert cliente.get("/api/trabalhos").json() == []


def test_host_estranho_recusado(cliente):
    assert cliente.get("/api/trabalhos", headers={"host": "malvado.com"}).status_code == 400
    assert cliente.get("/api/trabalhos", headers={"host": "localhost:8765"}).status_code == 200
    assert cliente.get("/api/trabalhos", headers={"host": "127.0.0.1:8765"}).status_code == 200


def test_config_que_quebra_nao_mata_a_fila(cfg, casa, falso):
    vezes = []

    def config_estranha():
        vezes.append(1)
        if len(vezes) == 2:  # a 1ª chamada é a do POST; a 2ª, a do worker
            raise PermissionError("sem permissão para ler config.toml")
        return cfg

    with TestClient(web.criar_app(obter_config=config_estranha), base_url="http://127.0.0.1") as c:
        a = _novo(c)
        d = _esperar(c, a, ("erro",))
        assert "configuração" in d["mensagem"] and "PermissionError" in d["mensagem"]
        b = _novo(c)
        _esperar(c, b, ("pronto",))  # o worker continua vivo


def test_estilo_global(cliente, casa):
    d = cliente.get("/api/estilo").json()
    assert d == {"cor_destaque": "#FFD60A", "tamanho_legenda": 92, "palavras_por_bloco": 3, "maiusculas": True}
    novo = {"cor_destaque": "#ff3366", "tamanho_legenda": 110, "palavras_por_bloco": 1, "maiusculas": False}
    r = cliente.put("/api/estilo", json=novo)
    assert r.status_code == 200, r.text
    assert r.json()["cor_destaque"] == "#FF3366"
    salvo = json.loads((casa / "estilo.json").read_text(encoding="utf-8"))
    assert salvo["tamanho_legenda"] == 110 and salvo["maiusculas"] is False
    assert cliente.get("/api/estilo").json()["palavras_por_bloco"] == 1


@pytest.mark.parametrize("ruim,campo", [
    ({"cor_destaque": "amarelo"}, "cor"),
    ({"tamanho_legenda": 500}, "tamanho"),
    ({"palavras_por_bloco": 0}, "palavras"),
    ({"maiusculas": "sim"}, "maiúsculas"),
    ({"tamanho_legenda": True}, "tamanho"),
    ({"fonte": "Comic Sans"}, "fonte"),
])
def test_estilo_invalido(cliente, casa, ruim, campo):
    r = cliente.put("/api/estilo", json=ruim)
    assert r.status_code == 422 and campo in r.json()["erro"].lower()
    assert not (casa / "estilo.json").exists()


# ---------------------------------------------------------------- corridas entre fila e edição

class Segurador:
    """Troca regerar/promover por versões que ficam paradas até o Event `solta` ser solto, e faz pedidos
    em paralelo. No fim do teste solta tudo e espera os pedidos, mesmo se uma asserção falhou: um pedido
    ainda pendurado quando o TestClient fecha trava o teste em vez de deixá-lo falhar."""

    def __init__(self, monkeypatch):
        self.monkeypatch, self.soltas, self.threads = monkeypatch, [], []

    def __call__(self, nome):
        entrou, solta = threading.Event(), threading.Event()
        self.soltas.append(solta)

        def acao(tr, *_args):
            entrou.set()
            solta.wait(5)
            return tr.pasta / "cortes" / "01-x.mp4"

        self.monkeypatch.setattr(web, nome, acao)
        return entrou, solta

    def pedir(self, cliente, caminho, **kw):
        resp = {}
        t = threading.Thread(target=lambda: resp.update(r=cliente.post(caminho, **kw)))
        self.threads.append(t)
        t.start()
        return t, resp

    def fim(self):
        for solta in self.soltas:
            solta.set()
        for t in self.threads:
            t.join(10)


@pytest.fixture
def segurar(cliente, monkeypatch):
    s = Segurador(monkeypatch)
    yield s
    s.fim()


def _falhar_proxima(falso):
    """A próxima rodada falha no download, sem tocar na pasta (como o rodar de verdade)."""
    def rodar(tr, cfg_, avisar):
        falso["rodados"].append(tr.id)
        tr.estado, tr.mensagem = "erro", "Não consegui baixar o vídeo."
        avisar(tr)
    return rodar


def test_tentar_recusa_enquanto_regera(cliente, falso, segurar):
    id_ = _novo(cliente)
    _esperar(cliente, id_, ("pronto",))
    cliente.app.state.central.trabalhos[id_].estado = "erro"  # pode tentar de novo
    entrou, solta = segurar("regerar")
    t, resp = segurar.pedir(cliente, "/api/trabalhos/%s/cortes/1" % id_, json={"mudancas": {}})
    assert entrou.wait(5)
    r = cliente.post("/api/trabalhos/%s/tentar" % id_)
    assert r.status_code == 409 and "Espere" in r.json()["erro"]
    assert falso["rodados"] == [id_]
    solta.set()
    t.join(5)
    assert resp["r"].status_code == 200
    assert cliente.post("/api/trabalhos/%s/tentar" % id_).status_code == 200
    _esperar(cliente, id_, ("pronto",))


def test_tentar_recusa_quando_outro_da_mesma_pasta_regera(cliente, monkeypatch, falso, segurar):
    a = _novo(cliente)
    _esperar(cliente, a, ("pronto",))
    monkeypatch.setattr(web, "rodar", _falhar_proxima(falso))
    b = _novo(cliente, link="https://youtu.be/abc123")  # o mesmo vídeo, por outro link
    _esperar(cliente, b, ("erro",))
    central = cliente.app.state.central
    central.trabalhos[b].pasta = central.trabalhos[a].pasta  # b já usou a pasta do vídeo antes
    entrou, solta = segurar("promover")
    t, resp = segurar.pedir(cliente, "/api/trabalhos/%s/quase/0" % a)
    assert entrou.wait(5)
    r = cliente.post("/api/trabalhos/%s/tentar" % b)
    assert r.status_code == 409 and "vídeo" in r.json()["erro"]
    solta.set()
    t.join(5)
    assert resp["r"].status_code == 200


def test_worker_espera_a_pasta_ficar_livre(cliente, falso, segurar):
    a = _novo(cliente)
    _esperar(cliente, a, ("pronto",))
    entrou, solta = segurar("regerar")
    t, resp = segurar.pedir(cliente, "/api/trabalhos/%s/cortes/1" % a, json={"mudancas": {}})
    assert entrou.wait(5)
    b = _novo(cliente)  # mesmo vídeo: cairia na pasta que está sendo editada
    time.sleep(0.3)
    assert falso["rodados"] == [a]
    assert cliente.get("/api/trabalhos/%s" % b).json()["estado"] == "fila"
    solta.set()
    t.join(5)
    assert resp["r"].status_code == 200
    _esperar(cliente, b, ("pronto",))  # não se perdeu
    assert falso["rodados"] == [a, b]


def test_worker_nao_trava_os_outros_enquanto_espera(cliente, falso, segurar):
    a = _novo(cliente)
    _esperar(cliente, a, ("pronto",))
    entrou, solta = segurar("regerar")
    t, resp = segurar.pedir(cliente, "/api/trabalhos/%s/cortes/1" % a, json={"mudancas": {}})
    assert entrou.wait(5)
    b = _novo(cliente)
    outro = "https://www.youtube.com/watch?v=outro"
    c = _novo(cliente, link=outro)
    _esperar(cliente, c, ("pronto",))  # outro vídeo passa na frente
    assert cliente.get("/api/trabalhos/%s" % b).json()["estado"] == "fila"
    solta.set()
    t.join(5)
    _esperar(cliente, b, ("pronto",))


# ---------------------------------------------------------------- promover confere o momento

def test_promover_confere_ini(cliente, monkeypatch):
    id_ = _novo(cliente)
    _esperar(cliente, id_, ("pronto",))
    chamadas = []
    monkeypatch.setattr(web, "promover", lambda tr, k, cfg_: chamadas.append(k) or tr.pasta / "cortes" / "x.mp4")
    r = cliente.post("/api/trabalhos/%s/quase/0" % id_, params={"ini": 150})
    assert r.status_code == 409 and r.json()["erro"] == "A lista mudou; recarregue a página."
    r = cliente.post("/api/trabalhos/%s/quase/3" % id_, params={"ini": 200})
    assert r.status_code == 409 and "recarregue" in r.json()["erro"]
    assert chamadas == []
    assert cliente.post("/api/trabalhos/%s/quase/0" % id_, params={"ini": 200.005}).status_code == 200
    assert cliente.post("/api/trabalhos/%s/quase/0" % id_, params={"ini": 200}).status_code == 200
    assert cliente.post("/api/trabalhos/%s/quase/0" % id_).status_code == 200  # sem ini: como antes
    assert chamadas == [0, 0, 0]
    assert cliente.post("/api/trabalhos/%s/quase/0" % id_, params={"ini": "x"}).status_code == 422


# ---------------------------------------------------------------- cortes de outra rodada não aparecem

def test_erro_nao_mostra_cortes_da_rodada_anterior(cliente, monkeypatch, falso):
    a = _novo(cliente)
    d = _esperar(cliente, a, ("pronto",))
    pasta = Path(d["pasta"])
    antigo = time.time() - 60
    for nome in ("momentos.json", "quase.json"):
        os.utime(pasta / nome, (antigo, antigo))

    def falha_na_pasta(tr, cfg_, avisar):  # já tinha a pasta do vídeo; falha ao transcrever
        tr.pasta = pasta
        tr.estado, tr.mensagem = "erro", "A transcrição falhou."
        avisar(tr)

    monkeypatch.setattr(web, "rodar", falha_na_pasta)
    b = _novo(cliente)
    d = _esperar(cliente, b, ("erro",))
    assert d["pasta"] == str(pasta)
    assert d["momentos"] == [] and d["quase"] == []
    assert [m["n"] for m in cliente.get("/api/trabalhos/%s" % a).json()["momentos"]] == [1]  # pronto: mostra


def test_erro_mostra_cortes_gravados_nesta_rodada(cliente, monkeypatch):
    def todos_falharam(tr, cfg_, avisar):
        pasta = cfg_.pasta_saida / "abc123"
        pasta.mkdir(parents=True, exist_ok=True)
        m = dict(_momento(1, "X", None), erro="O render falhou.")
        (pasta / "momentos.json").write_text(json.dumps([m]), encoding="utf-8")
        futuro = time.time() + 1  # o relógio do disco pode andar em passos maiores que o do Python
        os.utime(pasta / "momentos.json", (futuro, futuro))
        tr.pasta = pasta
        tr.estado, tr.mensagem = "erro", "O render falhou."
        avisar(tr)

    monkeypatch.setattr(web, "rodar", todos_falharam)
    id_ = _novo(cliente)
    d = _esperar(cliente, id_, ("erro",))
    assert [m["erro"] for m in d["momentos"]] == ["O render falhou."]


def test_inicio_da_rodada_sobrevive_ao_reinicio(cfg, casa, falso):
    with TestClient(web.criar_app(obter_config=lambda: cfg), base_url="http://127.0.0.1") as c:
        a = _novo(c)
        pasta = Path(_esperar(c, a, ("pronto",))["pasta"])
    salvo = json.loads((casa / "trabalhos.json").read_text(encoding="utf-8"))
    assert salvo[0]["inicio"] > 0
    antigo = salvo[0]["inicio"] - 60
    os.utime(pasta / "momentos.json", (antigo, antigo))
    salvo[0]["estado"] = "cortando"  # parou no meio: vira "erro" ao reabrir
    (casa / "trabalhos.json").write_text(json.dumps(salvo), encoding="utf-8")
    with TestClient(web.criar_app(obter_config=lambda: cfg), base_url="http://127.0.0.1") as c:
        d = c.get("/api/trabalhos/%s" % a).json()
        assert d["estado"] == "erro" and d["momentos"] == []


# ---------------------------------------------------------------- o mesmo vídeo por links diferentes

@pytest.mark.parametrize("link,chave", [
    ("https://www.youtube.com/watch?v=abc123", "youtube:abc123"),
    ("https://youtube.com/watch?v=abc123&t=95s", "youtube:abc123"),
    ("https://www.youtube.com/watch?feature=share&v=abc123&t=1", "youtube:abc123"),
    ("https://youtu.be/abc123", "youtube:abc123"),
    ("https://youtu.be/abc123?t=42&si=xyz", "youtube:abc123"),
    ("https://m.youtube.com/watch?v=abc123", "youtube:abc123"),
    ("https://www.youtube.com/live/abc123?si=a", "youtube:abc123"),
    ("https://www.youtube.com/shorts/abc123", "youtube:abc123"),
    ("https://www.twitch.tv/videos/987654?t=1h2m3s", "twitch:987654"),
    ("https://twitch.tv/videos/987654", "twitch:987654"),
    ("https://Kick.com/fulano/videos/x-1?a=b#c", "kick.com/fulano/videos/x-1"),
])
def test_chave_do_video(link, chave):
    assert web._chave_do_video(link) == chave


def test_chave_diferencia_videos_diferentes():
    assert web._chave_do_video("https://youtu.be/abc123") != web._chave_do_video("https://youtu.be/abc124")
    assert web._chave_do_video("https://www.twitch.tv/videos/1") != web._chave_do_video("https://www.twitch.tv/fulano")


@pytest.mark.parametrize("outro_link", ["https://youtu.be/abc123", "https://www.youtube.com/watch?v=abc123&t=95s"])
def test_worker_espera_mesmo_video_por_outro_link(cliente, falso, segurar, outro_link):
    a = _novo(cliente)
    _esperar(cliente, a, ("pronto",))
    entrou, solta = segurar("regerar")
    t, resp = segurar.pedir(cliente, "/api/trabalhos/%s/cortes/1" % a, json={"mudancas": {}})
    assert entrou.wait(5)
    b = _novo(cliente, link=outro_link)  # ainda sem pasta: só o link diz que é o mesmo vídeo
    time.sleep(0.3)
    assert falso["rodados"] == [a]
    assert cliente.get("/api/trabalhos/%s" % b).json()["estado"] == "fila"
    solta.set()
    t.join(5)
    _esperar(cliente, b, ("pronto",))


def test_regerar_recusa_com_outro_link_rodando_em_pasta_provisoria(cliente, falso, cfg):
    a = _novo(cliente)
    _esperar(cliente, a, ("pronto",))
    falso["segurar"] = threading.Event()
    b = _novo(cliente, link="https://youtu.be/abc123?t=10")
    _esperar(cliente, b, ("baixando",))
    central = cliente.app.state.central
    central.trabalhos[b].pasta = cfg.pasta_saida / "_novos" / b  # ainda na pasta provisória
    r = cliente.post("/api/trabalhos/%s/cortes/1" % a, json={"mudancas": {}})
    assert r.status_code == 409 and "mesmo vídeo" in r.json()["erro"]
    falso["segurar"].set()
    _esperar(cliente, b, ("pronto",))


def test_tirar_limpa_o_inicio(cliente):
    a = _novo(cliente)
    _esperar(cliente, a, ("pronto",))
    central = cliente.app.state.central
    assert a in central.inicios
    assert cliente.delete("/api/trabalhos/%s" % a).status_code == 200
    assert a not in central.inicios and a not in central.trabalhos


def test_chave_do_video_aguenta_link_malformado_e_separa_query():
    from cortes.web.app import _chave_do_video
    assert _chave_do_video("https://[abc/x") == "https://[abc/x"
    assert _chave_do_video("https://facebook.com/watch/?v=1") != _chave_do_video("https://facebook.com/watch/?v=2")
    assert _chave_do_video("https://youtu.be/dQw4w9WgXcQ?t=5") == _chave_do_video(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=9")
