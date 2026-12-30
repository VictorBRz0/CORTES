import json
import subprocess
from pathlib import Path

import cv2

import pytest

from cortes import trabalho as tb
from cortes.baixar import ErroDownload
from cortes.config import Config
from cortes.legendas import Bloco
from cortes.tipos import Momento, Palavra, Segmento, Transcricao

INFO = {"id": "abc123", "titulo": "Live", "canal": "Fulano", "duracao": 3600,
        "link": "https://www.youtube.com/watch?v=abc123", "site": "Youtube", "lingua": "pt"}


def _momento(n, ini, titulo):
    return Momento(n=n, ini=ini, fim=ini + 30, nota=80, motivo="motivo", titulo=titulo,
                   gancho="ELE NÃO ACREDITOU", post="O streamer travou.",
                   hashtags=["gta6", "cortes", "live", "games"])


@pytest.fixture(autouse=True)
def casa(tmp_path, monkeypatch):
    """O estilo global sai de uma casa temporária (nunca da pasta do usuário)."""
    casa = tmp_path / "casa"
    monkeypatch.setenv("CORTES_HOME", str(casa))
    return casa


@pytest.fixture
def cfg(tmp_path):
    return Config(groq_key="g", openai_key=None, anthropic_key="a", pasta_saida=tmp_path / "saida")


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    """Um vídeo de verdade (3 s, 320x180) para o trecho falso, para o quadro poder ser lido."""
    arq = tmp_path_factory.mktemp("video") / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:duration=3:rate=10",
                    "-pix_fmt", "yuv420p", str(arq)], check=True)
    return arq.read_bytes()


@pytest.fixture
def etapas(monkeypatch, video):
    """Troca todas as etapas do pipeline por versões falsas e registra as chamadas."""
    chamadas = {"montar": [], "trecho": [], "blocos": 0, "recursos": 0, "margem": []}
    escolha = {"r": ([_momento(1, 100.0, "X"), _momento(2, 300.0, "Ótimo / demais!")],
                     [_momento(3, 500.0, "Quase")])}

    def baixar_audio(info, pasta, cookies=None):
        a = Path(pasta) / "audio.m4a"
        a.write_bytes(b"x")
        return a

    def transcrever(audio, pasta, cfg, lingua=None, progresso=lambda p: None, *, cliente=None):
        progresso(0.5)
        progresso(1.0)
        t = Transcricao("pt", [Segmento("oi", 0.0, 1000.0, [Palavra("oi", 100.0, 101.0)])])
        (Path(pasta) / "transcricao.json").write_text(t.to_json(), encoding="utf-8")
        return t

    def baixar_trecho(info, pasta, n, ini, fim, cookies=None):
        d = Path(pasta) / "trechos"
        arq = d / ("%02d.mp4" % n)
        if arq.exists():  # como o de verdade: reaproveita o arquivo
            return arq
        chamadas["trecho"].append((n, ini, fim))
        d.mkdir(parents=True, exist_ok=True)
        arq.write_bytes(video)
        return arq

    def blocos_do_corte(m, t, lingua_saida, cfg, palavras_por_bloco=3, cliente=None):
        chamadas["blocos"] += 1
        return [Bloco("oi", 0.0, 1.0, [Palavra("oi", 0.0, 1.0)])]

    def montar(trecho, t0, dur, planos, blocos, momento, estilo, saida, folha):
        chamadas["montar"].append((momento, t0, dur, Path(saida)))
        Path(saida).write_bytes(b"mp4")
        Path(folha).write_bytes(b"jpg")

    def recursos():
        chamadas["recursos"] += 1
        return Path("/tmp")

    monkeypatch.setattr(tb, "baixar_info", lambda link, pasta, cookies=None: dict(INFO))
    monkeypatch.setattr(tb, "baixar_audio", baixar_audio)
    monkeypatch.setattr(tb, "baixar_chat", lambda info, pasta, cookies=None: [])
    monkeypatch.setattr(tb, "transcrever", transcrever)
    monkeypatch.setattr(tb, "picos_de_volume", lambda audio: [])
    monkeypatch.setattr(tb, "picos_de_chat", lambda tempos: [])
    monkeypatch.setattr(tb, "montar_janelas", lambda t, picos, minutos=12: ["janela"])
    monkeypatch.setattr(tb, "escolher", lambda *a, **k: escolha["r"])
    monkeypatch.setattr(tb, "garantir_recursos", recursos)
    monkeypatch.setattr(tb, "baixar_trecho", baixar_trecho)
    def achar_t0(trecho, audio, ini, margem=2.0):
        chamadas["margem"].append(margem)
        return 2.0
    monkeypatch.setattr(tb, "achar_t0", achar_t0)
    monkeypatch.setattr(tb, "planos", lambda trecho, t0, dur, layout, camera: [])
    monkeypatch.setattr(tb, "blocos_do_corte", blocos_do_corte)
    monkeypatch.setattr(tb, "montar", montar)
    chamadas["escolha"] = escolha
    return chamadas


def _rodar(cfg, **kw):
    tr = tb.Trabalho(id="t1", link="https://www.youtube.com/watch?v=abc123", **kw)
    vistos = []
    tb.rodar(tr, cfg, lambda t: vistos.append((t.estado, t.progresso, t.mensagem)))
    return tr, vistos


def _estados(vistos):
    saida = []
    for e, _, _ in vistos:
        if not saida or saida[-1] != e:
            saida.append(e)
    return saida


def test_fluxo_ok(cfg, etapas):
    tr, vistos = _rodar(cfg)
    assert _estados(vistos) == ["baixando", "transcrevendo", "escolhendo", "cortando", "pronto"]
    progressos = [p for _, p, _ in vistos]
    assert progressos == sorted(progressos) and progressos[-1] == 1.0
    assert tr.pasta == cfg.pasta_saida / "abc123"
    cortes = tr.pasta / "cortes"
    for nome in ("01-x.mp4", "01-x.txt", "01-x-conferir.jpg", "02-otimo-demais.mp4", "02-otimo-demais.txt"):
        assert (cortes / nome).exists(), nome
    assert "#gta6" in (cortes / "01-x.txt").read_text(encoding="utf-8")
    assert "https://youtu.be/abc123?t=100" in (cortes / "01-x.txt").read_text(encoding="utf-8")
    momentos = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert [m["n"] for m in momentos] == [1, 2]
    assert momentos[0]["arquivo"] == "cortes/01-x.mp4" and momentos[0]["erro"] is None
    quase = json.loads((tr.pasta / "quase.json").read_text(encoding="utf-8"))
    assert [m["titulo"] for m in quase] == ["Quase"]
    salvo = json.loads((tr.pasta / "trabalho.json").read_text(encoding="utf-8"))
    assert salvo["estado"] == "pronto" and salvo["id"] == "t1"
    assert tb.Trabalho.carregar(tr.pasta) == tr
    assert etapas["recursos"] == 1
    _, t0, dur, _ = etapas["montar"][0]
    assert t0 == 2.0 and dur == 30.0
    assert not (cfg.pasta_saida / tb.PASTA_NOVOS / "t1").exists()


def test_erro_amigavel(cfg, etapas, monkeypatch):
    def falha(link, pasta, cookies=None):
        raise ErroDownload("é uma playlist")
    monkeypatch.setattr(tb, "baixar_info", falha)
    tr, vistos = _rodar(cfg)
    assert tr.estado == "erro"
    assert tr.mensagem == "é uma playlist"
    assert vistos[-1][0] == "erro"


def test_erro_inesperado_sem_detalhes(cfg, etapas, monkeypatch, caplog):
    def falha(*a, **k):
        raise ValueError("detalhe interno")
    monkeypatch.setattr(tb, "transcrever", falha)
    tr, _ = _rodar(cfg)
    assert tr.estado == "erro"
    assert tr.mensagem == "Erro inesperado: ValueError"
    assert "Traceback" in caplog.text or caplog.records[-1].exc_info


def test_zero_momentos(cfg, etapas):
    etapas["escolha"]["r"] = ([], [])
    tr, vistos = _rodar(cfg)
    assert tr.estado == "pronto"
    assert "nenhum momento passou de 60" in tr.mensagem
    assert etapas["montar"] == []
    assert json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8")) == []


def test_gancho_desligado(cfg, etapas):
    _rodar(cfg, gancho=False)
    assert all(m.gancho == "" for m, *_ in etapas["montar"])


def test_cache_nao_renderiza_de_novo(cfg, etapas):
    _rodar(cfg)
    assert len(etapas["montar"]) == 2
    tr, _ = _rodar(cfg)
    assert tr.estado == "pronto"
    assert len(etapas["montar"]) == 2


def test_falha_parcial(cfg, etapas, monkeypatch):
    original = tb.montar

    def montar(trecho, t0, dur, planos, blocos, momento, estilo, saida, folha):
        if momento.n == 1:
            Path(saida).write_bytes(b"meio")
            raise RuntimeError("O trecho baixado não tem áudio.")
        original(trecho, t0, dur, planos, blocos, momento, estilo, saida, folha)
    monkeypatch.setattr(tb, "montar", montar)
    tr, _ = _rodar(cfg)
    assert tr.estado == "pronto"
    assert "1 de 2" in tr.mensagem
    momentos = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert momentos[0]["erro"] == "O trecho baixado não tem áudio."
    assert momentos[0]["arquivo"] is None
    assert not list((tr.pasta / "cortes").glob("01-*.mp4"))
    assert (tr.pasta / "cortes" / "02-otimo-demais.mp4").exists()


def test_todos_falham(cfg, etapas, monkeypatch):
    def montar(*a, **k):
        raise RuntimeError("O ffmpeg não conseguiu montar o corte: x")
    monkeypatch.setattr(tb, "montar", montar)
    tr, _ = _rodar(cfg)
    assert tr.estado == "erro"
    assert tr.mensagem == "O ffmpeg não conseguiu montar o corte: x"


def test_regerar_versao(cfg, etapas):
    tr, _ = _rodar(cfg)
    cortes = tr.pasta / "cortes"
    assert (cortes / "01-x.mp4").exists()
    v2 = tb.regerar(tr, 1, {"titulo": "X", "gancho": "OUTRO GANCHO"}, cfg)
    assert v2 == cortes / "01-x-v2.mp4" and v2.exists()
    assert (cortes / "01-x-v2.txt").exists() and (cortes / "01-x-v2-conferir.jpg").exists()
    v3 = tb.regerar(tr, 1, {"post": "Novo post."}, cfg)
    assert v3 == cortes / "01-x-v3.mp4" and v3.exists()
    assert (cortes / "01-x.mp4").read_bytes() == b"mp4"
    momentos = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert momentos[0]["gancho"] == "OUTRO GANCHO" and momentos[0]["post"] == "Novo post."
    assert momentos[0]["arquivo"] == "cortes/01-x-v3.mp4"
    assert "Novo post." in (cortes / "01-x-v3.txt").read_text(encoding="utf-8")
    assert etapas["blocos"] == 2  # só no rodar: texto mudou, tempo não


def test_regerar_tempo_fora_do_trecho(cfg, etapas):
    tr, _ = _rodar(cfg)
    assert len(etapas["trecho"]) == 2
    tb.regerar(tr, 1, {"ini_delta": -1.0}, cfg)  # ainda dentro da folga de 2 s
    assert len(etapas["trecho"]) == 2
    assert etapas["blocos"] == 3
    nova = tb.regerar(tr, 1, {"ini_delta": -4.0, "fim_delta": 2.0, "layout": "camera",
                              "camera": [10, 20, 300, 200]}, cfg)
    assert etapas["trecho"][-1] == (1, 95.0, 132.0)
    m, _, dur, saida = etapas["montar"][-1]
    assert saida == nova.with_name("01-x-v3.parcial.mp4") and nova.exists() and dur == 37.0
    assert m.layout == "camera" and m.camera == (10, 20, 300, 200)
    momentos = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert momentos[0]["ini"] == 95.0 and momentos[0]["fim"] == 132.0


def test_regerar_recusa_duracao_e_chave(cfg, etapas):
    tr, _ = _rodar(cfg)
    with pytest.raises(ValueError, match="entre 15 e 60 segundos"):
        tb.regerar(tr, 1, {"fim_delta": 40.0}, cfg)
    with pytest.raises(ValueError, match="não existe"):
        tb.regerar(tr, 9, {}, cfg)
    with pytest.raises(ValueError, match="cor"):
        tb.regerar(tr, 1, {"cor": "azul"}, cfg)


def test_rodar_de_novo_depois_de_regerar(cfg, etapas):
    tr, _ = _rodar(cfg)
    tb.regerar(tr, 1, {"titulo": "Novo título"}, cfg)
    feitos = len(etapas["montar"])
    tr2, _ = _rodar(cfg)
    assert tr2.estado == "pronto"
    assert len(etapas["montar"]) == feitos
    momentos = json.loads((tr2.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert momentos[0]["titulo"] == "Novo título"
    assert momentos[0]["arquivo"] == "cortes/01-novo-titulo-v2.mp4"


def test_escolha_nova_nao_reaproveita_trecho_nem_corte(cfg, etapas):
    tr, _ = _rodar(cfg)
    antigo = (tr.pasta / "cortes" / "01-x.mp4").read_bytes()
    # escolha refeita (outros parâmetros): o corte 1 tem o mesmo número e título, mas é outro momento
    etapas["escolha"]["r"] = ([_momento(1, 700.0, "X")], [])
    tr2, _ = _rodar(cfg, quantos=1, gancho=False)
    assert tr2.estado == "pronto"
    assert etapas["trecho"][-1] == (1, 700.0, 730.0)
    m, _, _, _ = etapas["montar"][-1]
    assert m.ini == 700.0 and m.gancho == ""
    assert len(etapas["montar"]) == 3
    cortes = tr2.pasta / "cortes"
    arquivados = list(cortes.glob("anteriores-*/01-x.mp4"))
    assert len(arquivados) == 1 and arquivados[0].read_bytes() == antigo
    assert list(cortes.glob("anteriores-*/02-otimo-demais.txt"))
    assert not (cortes / "02-otimo-demais.mp4").exists()
    assert json.loads((tr2.pasta / "trechos" / "01.json").read_text()) == [698.0, 732.0]
    momentos = json.loads((tr2.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert [(e["n"], e["ini"], e["trecho"]) for e in momentos] == [(1, 700.0, [698.0, 732.0])]


def test_quadro_do_trecho(cfg, etapas):
    tr, _ = _rodar(cfg)
    for n in (1, 2):
        img = cv2.imread(str(tr.pasta / "trechos" / ("%02d-quadro.jpg" % n)))
        assert img is not None and img.shape[:2] == (180, 320)
    (tr.pasta / "trechos" / "01-quadro.jpg").unlink()
    tb.regerar(tr, 1, {"titulo": "X"}, cfg)
    assert (tr.pasta / "trechos" / "01-quadro.jpg").exists()


def test_trecho_sem_faixa_conhecida_baixa_de_novo(cfg, etapas):
    tr, _ = _rodar(cfg)
    (tr.pasta / "trechos" / "01.json").unlink()
    tb.regerar(tr, 1, {"titulo": "X"}, cfg)
    assert etapas["trecho"][-1] == (1, 100.0, 130.0) and len(etapas["trecho"]) == 3
    momentos = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert momentos[0]["trecho"] == [98.0, 132.0]


def test_regerar_atualiza_faixa_baixada(cfg, etapas):
    tr, _ = _rodar(cfg)
    tb.regerar(tr, 1, {"ini_delta": -5.0}, cfg)
    momentos = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert momentos[0]["trecho"] == [93.0, 132.0]
    assert json.loads((tr.pasta / "trechos" / "01.json").read_text()) == [93.0, 132.0]


def test_margem_exata_no_regerar(cfg, etapas):
    tr, _ = _rodar(cfg)
    assert etapas["margem"] == [2.0, 2.0]
    tb.regerar(tr, 1, {"ini_delta": -1.5}, cfg)  # trecho baixado começa em 98; o corte em 98,5
    assert etapas["margem"][-1] == pytest.approx(0.5)


def test_avisar_que_falha_nao_derruba(cfg, etapas):
    tr = tb.Trabalho(id="t1", link="https://www.youtube.com/watch?v=abc123")

    def avisar(t):
        raise RuntimeError("página fechou")
    tb.rodar(tr, cfg, avisar)
    assert tr.estado == "pronto"


def test_regerar_limites_de_texto(cfg, etapas):
    tr, _ = _rodar(cfg)
    with pytest.raises(ValueError, match="gancho tem 8 palavras"):
        tb.regerar(tr, 1, {"gancho": "um dois tres quatro cinco seis sete oito"}, cfg)
    with pytest.raises(ValueError, match="gancho tem 2 emojis"):
        tb.regerar(tr, 1, {"gancho": "OLHA ISSO 😱 🔥"}, cfg)
    with pytest.raises(ValueError, match="título tem 46 caracteres"):
        tb.regerar(tr, 1, {"titulo": "a" * 46}, cfg)
    with pytest.raises(ValueError, match="post tem 301 caracteres"):
        tb.regerar(tr, 1, {"post": "b" * 301}, cfg)
    assert len(etapas["montar"]) == 2


def test_promover_quase(cfg, etapas):
    tr, _ = _rodar(cfg)
    saida = tb.promover(tr, 0, cfg)
    assert saida == tr.pasta / "cortes" / "03-quase.mp4" and saida.exists()
    assert (tr.pasta / "cortes" / "03-quase.txt").exists()
    assert (tr.pasta / "trechos" / "03-quadro.jpg").exists()
    momentos = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert [m["n"] for m in momentos] == [1, 2, 3]
    assert momentos[2]["titulo"] == "Quase" and momentos[2]["arquivo"] == "cortes/03-quase.mp4"
    assert json.loads((tr.pasta / "quase.json").read_text(encoding="utf-8")) == []
    with pytest.raises(ValueError, match="quase"):
        tb.promover(tr, 0, cfg)
    # rodar de novo com os mesmos parâmetros mantém o promovido sem renderizar de novo
    renders = len(etapas["montar"])
    tb.rodar(tr, cfg, lambda t: None)
    assert tr.estado == "pronto" and len(etapas["montar"]) == renders


def test_promover_falha_nao_mexe_nas_listas(cfg, etapas, monkeypatch):
    tr, _ = _rodar(cfg)
    def montar(*a, **k):
        raise RuntimeError("O ffmpeg não conseguiu montar o corte: x")
    monkeypatch.setattr(tb, "montar", montar)
    with pytest.raises(RuntimeError):
        tb.promover(tr, 0, cfg)
    assert len(json.loads((tr.pasta / "quase.json").read_text(encoding="utf-8"))) == 1
    assert len(json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))) == 2


def test_zero_momentos_nao_paga_a_ia_de_novo(cfg, etapas, monkeypatch):
    etapas["escolha"]["r"] = ([], [])
    vezes = []
    monkeypatch.setattr(tb, "escolher", lambda *a, **k: vezes.append(1) or ([], []))
    _rodar(cfg)
    tr, _ = _rodar(cfg)
    assert tr.estado == "pronto" and "nenhum momento passou de 60" in tr.mensagem
    assert len(vezes) == 1


def test_estilo_global_com_ajuste_do_video(cfg, etapas, monkeypatch, casa):
    vistos = []

    def montar(trecho, t0, dur, planos, blocos, momento, estilo, saida, folha):
        vistos.append(estilo)
        Path(saida).write_bytes(b"mp4")
        Path(folha).write_bytes(b"jpg")

    palavras = []

    def blocos_do_corte(m, t, lingua_saida, cfg_, palavras_por_bloco=3, cliente=None):
        palavras.append(palavras_por_bloco)
        return [Bloco("oi", 0.0, 1.0, [Palavra("oi", 0.0, 1.0)])]

    monkeypatch.setattr(tb, "montar", montar)
    monkeypatch.setattr(tb, "blocos_do_corte", blocos_do_corte)
    casa.mkdir(parents=True)
    (casa / "estilo.json").write_text(json.dumps({"cor_destaque": "#FF0000", "tamanho_legenda": 80,
                                                  "palavras_por_bloco": 2, "maiusculas": False}), encoding="utf-8")
    _rodar(cfg)
    assert vistos[0].cor_destaque == "#FF0000" and vistos[0].tamanho_legenda == 80 and vistos[0].maiusculas is False
    assert palavras[0] == 2
    pasta = cfg.pasta_saida / "abc123"
    (pasta / "estilo.json").write_text(json.dumps({"tamanho_legenda": 110}), encoding="utf-8")
    tb.regerar(tb.Trabalho.carregar(pasta), 1, {"gancho": "OUTRO GANCHO"}, cfg)
    assert vistos[-1].tamanho_legenda == 110 and vistos[-1].cor_destaque == "#FF0000"


def test_regerar_recalcula_legenda_traduzida_antiga(cfg, etapas):
    tr, _ = _rodar(cfg, lingua_saida="en")  # a transcrição falsa é "pt": vídeo estrangeiro
    caminho = tr.pasta / "legendas" / "01.json"
    caminho.write_text(json.dumps([{"texto": "frase inteira", "ini": 0.0, "fim": 1.0, "palavras": None}]),
                       encoding="utf-8")
    antes = etapas["blocos"]
    tb.regerar(tr, 1, {"gancho": "OUTRO"}, cfg)
    assert etapas["blocos"] == antes + 1  # legenda antiga, frase inteira: refeita em pedaços
    assert json.loads(caminho.read_text(encoding="utf-8"))[0]["palavras"] is not None
    tb.regerar(tr, 1, {"gancho": "MAIS UM"}, cfg)
    assert etapas["blocos"] == antes + 1  # agora o cache serve


def test_regerar_mesma_lingua_usa_cache_sem_palavras(cfg, etapas):
    tr, _ = _rodar(cfg)
    caminho = tr.pasta / "legendas" / "01.json"
    caminho.write_text(json.dumps([{"texto": "oi", "ini": 0.0, "fim": 1.0, "palavras": None}]), encoding="utf-8")
    antes = etapas["blocos"]
    tb.regerar(tr, 1, {"gancho": "OUTRO"}, cfg)
    assert etapas["blocos"] == antes


# ---------------------------------------------------------------- onda F

def test_rodar_de_novo_sem_gancho_mantem_gancho_editado(cfg, etapas):
    tr, _ = _rodar(cfg, gancho=False)
    tb.regerar(tr, 1, {"gancho": "MEU GANCHO"}, cfg)
    antes = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert antes[0]["editado"] is True and antes[0]["arquivo"] == "cortes/01-x-v2.mp4"
    feitos = len(etapas["montar"])
    tr2, _ = _rodar(cfg, gancho=False)
    assert tr2.estado == "pronto" and len(etapas["montar"]) == feitos
    depois = json.loads((tr2.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert depois[0]["gancho"] == "MEU GANCHO"
    assert depois == antes  # a entrada de um corte já entregue não muda


def test_rodar_de_novo_sem_gancho_refaz_corte_apagado_com_gancho_editado(cfg, etapas):
    tr, _ = _rodar(cfg, gancho=False)
    v2 = tb.regerar(tr, 1, {"gancho": "MEU GANCHO"}, cfg)
    v2.unlink()
    (tr.pasta / "cortes" / "01-x.mp4").unlink()
    _rodar(cfg, gancho=False)
    m, *_ = etapas["montar"][-1]
    assert m.n == 1 and m.gancho == "MEU GANCHO"
    momentos = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert momentos[0]["gancho"] == "MEU GANCHO" and momentos[0]["editado"] is True


def test_regerar_recalcula_legenda_quando_muda_palavras_por_vez(cfg, etapas, monkeypatch, casa):
    palavras = []

    def blocos_do_corte(m, t, lingua_saida, cfg_, palavras_por_bloco=3, cliente=None):
        palavras.append((palavras_por_bloco, lingua_saida))
        return [Bloco("oi", 0.0, 1.0, [Palavra("oi", 0.0, 1.0)])]
    monkeypatch.setattr(tb, "blocos_do_corte", blocos_do_corte)
    tr, _ = _rodar(cfg)
    assert palavras == [(3, "pt"), (3, "pt")]
    casa.mkdir(parents=True)
    (casa / "estilo.json").write_text(json.dumps({"palavras_por_bloco": 2}), encoding="utf-8")
    tb.regerar(tr, 1, {"gancho": "OUTRO"}, cfg)
    assert palavras[-1] == (2, "pt") and len(palavras) == 3
    tb.regerar(tr, 1, {"gancho": "MAIS UM"}, cfg)
    assert len(palavras) == 3  # mesmo palavras por vez: o cache serve
    tr.lingua_saida = "en"
    tb.regerar(tr, 1, {"gancho": "E OUTRO"}, cfg)
    assert palavras[-1] == (2, "en") and len(palavras) == 4


def test_trecho_apagado_com_faixa_valida_atualiza_a_faixa(cfg, etapas):
    tr, _ = _rodar(cfg)
    tb.regerar(tr, 1, {"ini_delta": -5.0}, cfg)  # baixa [93, 132]
    tb.regerar(tr, 1, {"ini_delta": 4.0}, cfg)  # 99..130: ainda dentro, reaproveita
    assert json.loads((tr.pasta / "trechos" / "01.json").read_text()) == [93.0, 132.0]
    (tr.pasta / "trechos" / "01.mp4").unlink()
    tb.regerar(tr, 1, {"titulo": "X"}, cfg)  # baixa de novo em volta de 99..130
    assert etapas["trecho"][-1] == (1, 99.0, 130.0)
    assert json.loads((tr.pasta / "trechos" / "01.json").read_text()) == [97.0, 132.0]
    momentos = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert momentos[0]["trecho"] == [97.0, 132.0]
    assert etapas["margem"][-1] == pytest.approx(2.0)


def test_escolha_nova_que_cai_no_meio_do_arquivamento_nao_perde_nada(cfg, etapas, monkeypatch):
    tr, _ = _rodar(cfg)
    cortes = tr.pasta / "cortes"
    entregues = {a.name: a.read_bytes() for a in cortes.iterdir() if a.is_file()}
    antigos = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    etapas["escolha"]["r"] = ([_momento(1, 700.0, "X")], [])
    real = tb.os.replace
    movidos = []

    def replace(src, dst):
        if Path(src).parent == cortes and Path(src).suffix == ".mp4":
            if movidos:
                raise OSError("queda")
            movidos.append(src)
        return real(src, dst)
    monkeypatch.setattr(tb.os, "replace", replace)
    tr2, _ = _rodar(cfg, quantos=1)
    assert tr2.estado == "erro"
    # o novo momentos.json já está gravado; o antigo foi junto com os cortes arquivados
    novos = json.loads((tr2.pasta / "momentos.json").read_text(encoding="utf-8"))
    assert [(e["n"], e["ini"]) for e in novos] == [(1, 700.0)]
    copias = list(cortes.glob("anteriores-*/momentos.json"))
    assert len(copias) == 1 and json.loads(copias[0].read_text(encoding="utf-8")) == antigos
    assert not (tr2.pasta / "escolha.json").exists()  # a escolha só vale depois de arquivar tudo
    monkeypatch.setattr(tb.os, "replace", real)
    tr3, _ = _rodar(cfg, quantos=1)
    assert tr3.estado == "pronto"
    m, *_ = etapas["montar"][-1]
    assert m.ini == 700.0  # o corte antigo 01-x.mp4 não foi tomado pelo novo
    for nome, dado in entregues.items():
        achados = list(cortes.glob("anteriores-*/" + nome))
        assert len(achados) == 1 and achados[0].read_bytes() == dado, nome
    assert (cortes / "01-x.mp4").exists()
    # a segunda rodada terminou de mover para a MESMA pasta, que descreve os cortes que tem
    pastas = [d for d in cortes.iterdir() if d.is_dir()]
    assert len(pastas) == 1
    assert json.loads((pastas[0] / "momentos.json").read_text(encoding="utf-8")) == antigos
    assert sorted(a.name for a in pastas[0].iterdir()) == sorted(list(entregues) + ["momentos.json"])


def test_escolha_nova_que_cai_antes_de_gravar_momentos_conclui_na_mesma_pasta(cfg, etapas, monkeypatch):
    tr, _ = _rodar(cfg)
    cortes = tr.pasta / "cortes"
    entregues = sorted(a.name for a in cortes.iterdir() if a.is_file())
    antigos = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    etapas["escolha"]["r"] = ([_momento(1, 700.0, "X")], [])
    real = tb.os.replace

    def replace(src, dst):
        if Path(dst) == tr.pasta / "momentos.json":
            raise OSError("queda")
        return real(src, dst)
    monkeypatch.setattr(tb.os, "replace", replace)
    assert _rodar(cfg, quantos=1)[0].estado == "erro"
    monkeypatch.setattr(tb.os, "replace", real)
    assert _rodar(cfg, quantos=1)[0].estado == "pronto"
    pastas = [d for d in cortes.iterdir() if d.is_dir()]
    assert len(pastas) == 1
    assert json.loads((pastas[0] / "momentos.json").read_text(encoding="utf-8")) == antigos
    assert sorted(a.name for a in pastas[0].iterdir()) == sorted(entregues + ["momentos.json"])


def test_entrada_entregue_sem_campo_erro(cfg, etapas):
    tr, _ = _rodar(cfg)
    caminho = tr.pasta / "momentos.json"
    entradas = json.loads(caminho.read_text(encoding="utf-8"))
    for e in entradas:
        del e["erro"]
    caminho.write_text(json.dumps(entradas), encoding="utf-8")
    tr2, _ = _rodar(cfg)
    assert tr2.estado == "pronto"


def test_txt_de_corte_entregue_nao_e_reescrito(cfg, etapas, monkeypatch):
    tr, _ = _rodar(cfg)
    txt = tr.pasta / "cortes" / "01-x.txt"
    txt.write_text("meu texto", encoding="utf-8")
    antes = json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8"))
    _rodar(cfg)
    assert txt.read_text(encoding="utf-8") == "meu texto"

    def falha(*a, **k):
        raise OSError("disco cheio")
    (tr.pasta / "cortes" / "02-otimo-demais.txt").unlink()
    monkeypatch.setattr(tb, "_escrever_txt", falha)
    tr3, _ = _rodar(cfg)
    assert tr3.estado == "pronto"
    assert json.loads((tr.pasta / "momentos.json").read_text(encoding="utf-8")) == antes


def test_arquivar_nunca_sobrescreve_corte_ja_arquivado(cfg, etapas):
    tr, _ = _rodar(cfg)
    cortes = tr.pasta / "cortes"
    pendente = cortes / "anteriores-20260101-000000"
    pendente.mkdir()
    (pendente / tb.MARCADOR_INCOMPLETO).write_text("", encoding="utf-8")
    (pendente / "momentos.json").write_text("[]", encoding="utf-8")
    (pendente / "01-x.mp4").write_bytes(b"arquivado")
    atual = (cortes / "01-x.mp4").read_bytes()
    etapas["escolha"]["r"] = ([_momento(1, 700.0, "X")], [])
    assert _rodar(cfg, quantos=1)[0].estado == "pronto"
    assert (pendente / "01-x.mp4").read_bytes() == b"arquivado"
    assert (pendente / "01-x~2.mp4").read_bytes() == atual
    assert not (pendente / tb.MARCADOR_INCOMPLETO).exists()


def test_regerar_e_promover_recusam_com_arquivamento_pendente(cfg, etapas, monkeypatch):
    tr, _ = _rodar(cfg)
    cortes = tr.pasta / "cortes"
    etapas["escolha"]["r"] = ([_momento(1, 700.0, "X")], [_momento(4, 900.0, "Quase")])
    real = tb.os.replace
    movidos = []

    def replace(src, dst):
        if Path(src).parent == cortes and Path(src).suffix == ".mp4":
            if movidos:
                raise OSError("queda")
            movidos.append(src)
        return real(src, dst)
    monkeypatch.setattr(tb.os, "replace", replace)
    assert _rodar(cfg, quantos=1)[0].estado == "erro"
    monkeypatch.setattr(tb.os, "replace", real)
    tr = tb.Trabalho.carregar(tr.pasta)
    renders = len(etapas["montar"])
    with pytest.raises(tb.ErroTrabalho, match="não terminou de ser processado; rode de novo antes de mexer nos cortes"):
        tb.regerar(tr, 1, {"titulo": "X"}, cfg)
    with pytest.raises(tb.ErroTrabalho, match="não terminou de ser processado"):
        tb.promover(tr, 0, cfg)
    assert len(etapas["montar"]) == renders


def test_regerar_e_promover_recusam_sem_escolha(cfg, etapas):
    tr, _ = _rodar(cfg)
    (tr.pasta / "escolha.json").unlink()
    with pytest.raises(tb.ErroTrabalho, match="rode de novo antes de mexer nos cortes"):
        tb.regerar(tr, 1, {"titulo": "X"}, cfg)
    with pytest.raises(tb.ErroTrabalho, match="rode de novo"):
        tb.promover(tr, 0, cfg)
    assert issubclass(tb.ErroTrabalho, ValueError)  # a página responde 400 com a mensagem


def test_trecho_sem_video_e_apagado_para_baixar_de_novo(tmp_path, monkeypatch):
    """Trecho sem nenhum quadro: o erro sobe e o trecho some, para a próxima tentativa baixar outro."""
    import cortes.trabalho as tb
    from cortes.render.montar import TrechoSemVideo
    from cortes.tipos import Momento
    trechos = tmp_path / "trechos"
    trechos.mkdir()
    arq, meta = trechos / "01.mp4", trechos / "01.json"
    arq.write_bytes(b"x")
    meta.write_text("[0, 30]", encoding="utf-8")
    monkeypatch.setattr(tb, "_trecho", lambda *a: (arq, [0.0, 30.0]))
    monkeypatch.setattr(tb, "achar_t0", lambda *a, **k: 0.0)
    monkeypatch.setattr(tb, "_salvar_quadro", lambda *a: None)
    monkeypatch.setattr(tb, "planos", lambda *a: [])
    monkeypatch.setattr(tb, "estilo_do_video", lambda p: None)

    def falha(*a, **k):
        raise TrechoSemVideo("Nenhum quadro")
    monkeypatch.setattr(tb, "montar", falha)
    m = _momento(1, 2.0, "t")
    with pytest.raises(TrechoSemVideo):
        tb._renderizar(m, "01-t", tmp_path, {}, tmp_path / "a.m4a", [], None)
    assert not arq.exists() and not meta.exists()
