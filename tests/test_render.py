import json
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from cortes.legendas import Bloco
from cortes.render import layout, montar as mt, recursos, textos
from cortes.tipos import Momento, Palavra

FONTE_TESTE = Path(__file__).resolve().parents[1] / ".superpowers" / "probe" / "Anton-Regular.ttf"
L, A = 1080, 1920


@pytest.fixture(autouse=True)
def assets(tmp_path, monkeypatch):
    """Recursos numa pasta temporária (nunca na pasta do usuário), começando vazia."""
    pasta = tmp_path / "assets"
    pasta.mkdir()
    monkeypatch.setenv("CORTES_ASSETS", str(pasta))
    return pasta


@pytest.fixture
def anton(assets):
    """A fonte Anton na pasta de recursos; sem a cópia local, os testes que desenham texto são pulados."""
    if not FONTE_TESTE.exists():
        pytest.skip("fonte Anton ausente em %s" % FONTE_TESTE)
    shutil.copy(FONTE_TESTE, assets / recursos.FONTE)
    return assets / recursos.FONTE


@pytest.fixture(scope="module")
def trecho(tmp_path_factory):
    arq = tmp_path_factory.mktemp("video") / "trecho.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=1920x1080:duration=8:rate=30",
                    "-f", "lavfi", "-i", "aevalsrc=0.5*sin(2*PI*440*t)*(0.55+0.45*sin(2*PI*1.3*t)*sin(2*PI*0.37*t)):s=48000:d=8", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(arq)], check=True)
    return arq


def _momento(gancho="UAU QUE JOGADA", titulo="Ele não acreditou"):
    return Momento(n=1, ini=10.0, fim=15.0, nota=80, motivo="", titulo=titulo, gancho=gancho, post="p", hashtags=[])


def _blocos():
    pal = [Palavra("ELE", 0.2, 0.5), Palavra("NÃO", 0.5, 0.9), Palavra("ACREDITOU", 0.9, 1.6)]
    return [Bloco("ELE NÃO ACREDITOU", 0.2, 2.0, pal), Bloco("isso foi\nmuito doido", 2.5, 4.5, None)]


def _probe(arq):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(arq)],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def _envelope(x, bloco=1600):
    """Volume a cada 0,1 s."""
    x = np.abs(x.astype(np.float64))
    n = len(x) // bloco * bloco
    return x[:n].reshape(-1, bloco).mean(axis=1)


def _montar(trecho, tmp_path, momento, layout_="centro"):
    pls = layout.planos(trecho, 1.0, 5.0, layout_, None)
    saida, folha = tmp_path / "corte.mp4", tmp_path / "corte-conferir.jpg"
    mt.montar(trecho, 1.0, 5.0, pls, _blocos(), momento, textos.Estilo(), saida, folha)
    return saida, folha


# ---------- saída ----------

def test_saida_vertical(anton, trecho, tmp_path):
    saida, folha = _montar(trecho, tmp_path, _momento())
    d = _probe(saida)
    video = [s for s in d["streams"] if s["codec_type"] == "video"]
    audio = [s for s in d["streams"] if s["codec_type"] == "audio"]
    assert (video[0]["width"], video[0]["height"]) == (1080, 1920)
    assert video[0]["codec_name"] == "h264"
    assert abs(float(d["format"]["duration"]) - 5.0) <= 0.15
    assert len(audio) == 1 and audio[0]["codec_name"] == "aac"
    with Image.open(folha) as im:
        assert im.size == (6 * 360, 640)


def test_audio_original(anton, trecho, tmp_path):
    saida, _ = _montar(trecho, tmp_path, _momento(gancho=""))
    assert len([s for s in _probe(saida)["streams"] if s["codec_type"] == "audio"]) == 1
    a, b = _envelope(mt.audio(saida)), _envelope(mt.audio(trecho, 1.0, 5.0))
    n = min(len(a), len(b))
    assert n >= 45
    assert np.corrcoef(a[:n], b[:n])[0, 1] >= 0.9


def test_trecho_sem_audio_da_erro(tmp_path):
    mudo = tmp_path / "mudo.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:duration=3:rate=30",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(mudo)], check=True)
    with pytest.raises(RuntimeError, match="O trecho baixado não tem áudio."):
        mt.montar(mudo, 0.5, 2.0, [layout.Plano(0.0, 0.0, "centro")], [], _momento(), textos.Estilo(),
                  tmp_path / "s.mp4", tmp_path / "s.jpg")
    assert not (tmp_path / "s.mp4").exists()


def test_layout_cheia_e_camera_montam(anton, trecho, tmp_path):
    for lay in ("cheia", "camera"):
        pls = layout.planos(trecho, 1.0, 2.0, lay, (1500, 700, 400, 300) if lay == "camera" else None)
        saida = tmp_path / f"{lay}.mp4"
        mt.montar(trecho, 1.0, 2.0, pls, [], _momento(), textos.Estilo(), saida, tmp_path / f"{lay}.jpg")
        v = [s for s in _probe(saida)["streams"] if s["codec_type"] == "video"][0]
        assert (v["width"], v["height"]) == (1080, 1920)


def test_codificador_prefere_videotoolbox(monkeypatch):
    mt.codificador.cache_clear()
    monkeypatch.setattr(mt, "_encoders", lambda: " V....D h264_videotoolbox  VideoToolbox\n V....D libx264 x")
    assert mt.codificador()[:2] == ["-c:v", "h264_videotoolbox"]
    mt.codificador.cache_clear()
    monkeypatch.setattr(mt, "_encoders", lambda: " V....D libx264 x")
    assert mt.codificador()[:4] == ["-c:v", "libx264", "-preset", "veryfast"]
    mt.codificador.cache_clear()


def test_videotoolbox_falha_cai_para_libx264(anton, trecho, tmp_path, monkeypatch):
    """O ffmpeg deste computador não tem VideoToolbox: ele falha de verdade, como num Mac Intel antigo."""
    mt.codificador.cache_clear()
    monkeypatch.setattr(mt, "_encoders", lambda: " V....D h264_videotoolbox  VideoToolbox\n V....D libx264 x")
    monkeypatch.setattr(mt, "_so_software", False)
    usados = []
    original = mt._gravar

    def espia(*a):
        usados.append(a[-1][1])
        return original(*a)

    monkeypatch.setattr(mt, "_gravar", espia)
    saida, _ = _montar(trecho, tmp_path, _momento())
    v = [s for s in _probe(saida)["streams"] if s["codec_type"] == "video"][0]
    assert v["codec_name"] == "h264" and (v["width"], v["height"]) == (1080, 1920)
    assert usados == ["h264_videotoolbox", "libx264"]
    _montar(trecho, tmp_path, _momento())  # a escolha fica guardada: não tenta o VideoToolbox de novo
    assert usados == ["h264_videotoolbox", "libx264", "libx264"]
    mt.codificador.cache_clear()


def test_falha_de_libx264_continua_sendo_erro(anton, trecho, tmp_path, monkeypatch):
    monkeypatch.setattr(mt, "_so_software", False)
    monkeypatch.setattr(mt, "codificador", lambda: ["-c:v", "codificador_que_nao_existe"])
    with pytest.raises(RuntimeError, match="O ffmpeg não conseguiu montar o corte"):
        _montar(trecho, tmp_path, _momento())


# ---------- gancho e título ----------

def test_gancho_depois_titulo():
    assert mt.qual_texto(0.0, "UAU", "Título") == "gancho"
    assert mt.qual_texto(2.99, "UAU", "Título") == "gancho"
    assert mt.qual_texto(3.0, "UAU", "Título") == "titulo"


def test_gancho_desligado_titulo_desde_zero():
    assert mt.qual_texto(0.0, "", "Título") == "titulo"
    assert mt.qual_texto(0.0, "", "") is None


def test_escala_do_gancho():
    assert mt.escala_do_gancho(0.0) == pytest.approx(0.8)
    assert mt.escala_do_gancho(0.1) == pytest.approx(0.9)
    assert mt.escala_do_gancho(0.2) == pytest.approx(1.0)
    assert mt.escala_do_gancho(2.0) == pytest.approx(1.0)


# ---------- textos ----------

def _caixa_visivel(tela_rgba):
    ys, xs = np.nonzero(tela_rgba[:, :, 3])
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


@pytest.mark.parametrize("altura", [0.68, 0.95])
def test_area_segura(anton, altura):
    est = textos.Estilo(altura_legenda=altura)
    longo = [Palavra("INACREDITAVELMENTE", 0, 1), Palavra("ESPETACULAR", 1, 2), Palavra("DEMAIS", 2, 3)]
    for bloco, ativo in [(Bloco("INACREDITAVELMENTE ESPETACULAR DEMAIS", 0, 3, longo), 1),
                         (Bloco("uma frase traduzida bem comprida\nque ocupa duas linhas inteiras", 0, 3, None), None)]:
        img = textos.imagem_da_legenda(bloco, ativo, est)
        tela = np.zeros((A, L, 4), np.uint8)
        x0, y0 = textos.posicao_da_legenda(img, est)
        tela[y0:y0 + img.shape[0], x0:x0 + img.shape[1]] = img
        _, _, x_max, y_max = _caixa_visivel(tela)
        assert y_max <= 0.88 * A
        assert x_max <= 0.90 * L


def test_area_segura_titulo_e_gancho(anton):
    est = textos.Estilo()
    for img, (x0, y0) in [
        (im := textos.imagem_do_titulo("Um título bem comprido que tem quarenta e cinco", est), textos.posicao_do_titulo(im, A - 100)),
        (im2 := textos.imagem_do_gancho("ELE GRITOU TÃO ALTO QUE CAIU DA CADEIRA", est), textos.posicao_do_gancho(im2)),
    ]:
        assert x0 >= 0 and y0 >= 0
        assert x0 + img.shape[1] <= 0.90 * L
        assert y0 + img.shape[0] <= 0.88 * A


def test_legenda_destaca_palavra_ativa(anton):
    est = textos.Estilo()
    b = _blocos()[0]
    a0 = textos.imagem_da_legenda(b, 0, est)
    a2 = textos.imagem_da_legenda(b, 2, est)
    assert a0.shape == a2.shape and not np.array_equal(a0, a2)
    amarelo = np.all(a0[:, :, :3] == (255, 214, 10), axis=2)
    assert amarelo.any()


def test_emoji_sem_fonte(anton, monkeypatch, tmp_path):
    monkeypatch.setattr(textos, "FONTE_EMOJI", tmp_path / "nao-existe.ttc")
    assert textos.texto_visivel("UAU 😳") == "UAU"
    est = textos.Estilo()
    img = textos.imagem_do_gancho("UAU 😳", est)
    assert np.array_equal(img, textos.imagem_do_gancho("UAU", est))


def test_maiusculas_desligadas(anton):
    est = textos.Estilo(maiusculas=False)
    assert not np.array_equal(textos.imagem_do_titulo("Oi", est), textos.imagem_do_titulo("OI", est))


def test_estilo_json(tmp_path):
    arq = tmp_path / "estilo.json"
    arq.write_text(json.dumps({"cor_destaque": "#00FF00", "tamanho_legenda": 80, "maiusculas": False,
                               "desconhecida": 1, "altura_legenda": "alto"}), encoding="utf-8")
    e = textos.carregar_estilo(arq)
    assert e == textos.Estilo(cor_destaque="#00FF00", tamanho_legenda=80, maiusculas=False)
    assert textos.carregar_estilo(tmp_path / "nao-tem.json") == textos.Estilo()


# ---------- layout ----------

def test_layout_forcado(trecho):
    pls = layout.planos(trecho, 1.0, 5.0, "centro", None)
    assert len(pls) == 1 and pls[0].modo == "centro" and pls[0].de == 0.0


def test_camera_informada(trecho):
    pls = layout.planos(trecho, 1.0, 5.0, "auto", (1500, 700, 400, 300))
    assert len(pls) == 1 and pls[0].modo == "camera" and pls[0].camera == (1500, 700, 400, 300)


def test_auto_sem_modelo_vira_centro(trecho):
    assert not (recursos.pasta_de_recursos() / recursos.MODELO_ROSTO).exists()
    pls = layout.planos(trecho, 1.0, 5.0, "auto", None)
    assert [p.modo for p in pls] == ["centro"]


def test_rostos_sem_modelo_nao_fica_em_cache(tmp_path, monkeypatch):
    criados = []
    monkeypatch.setattr(layout, "Rostos", lambda m: criados.append(m) or object())
    modelo = tmp_path / recursos.MODELO_ROSTO
    try:
        layout._rostos(modelo)
        layout._rostos(modelo)
        assert len(criados) == 2  # sem o modelo: tenta de novo a cada vez
        modelo.write_bytes(b"x")
        a, b = layout._rostos(modelo), layout._rostos(modelo)
        assert a is b and len(criados) == 3  # com o modelo: um detector só
    finally:
        layout._rostos_do_arquivo.cache_clear()


def test_rostos_com_modelo():
    modelo = recursos.pasta_padrao() / recursos.MODELO_ROSTO
    if not modelo.exists():
        pytest.skip("modelo de rosto (YuNet) ausente neste computador")
    assert layout.Rostos(modelo).yunet is not None


@pytest.mark.parametrize("pl", [layout.Plano(0, 0, "camera", (1500, 700, 400, 300), None),
                                layout.Plano(0, 0, "cheia", None, (900, 300, 200, 240)),
                                layout.Plano(0, 0, "centro", None, None)])
def test_recortes_cabem_na_tela(pl):
    rc = layout.recortes(pl, 1920, 1080)
    for chave in ("topo", "jogo"):
        if chave in rc:
            sx, sy, sw, sh, dx, dy, dw, dh = rc[chave]
            assert 0 <= sx and sx + sw <= 1920 and 0 <= sy and sy + sh <= 1080
            assert 0 <= dx and dx + dw <= L and 0 <= dy and dy + dh <= A


# ---------- alinhamento ----------

def _wav(arq, x):
    with wave.open(str(arq), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(x.astype(np.int16).tobytes())


def test_achar_t0_pelo_audio(tmp_path):
    rng = np.random.default_rng(1)
    env = np.repeat(rng.uniform(0.05, 1.0, 6000), 160)  # volume que muda a cada 10 ms, 60 s
    live = rng.normal(0, 6000, len(env)) * env
    _wav(tmp_path / "live.wav", live)
    ini, comeco = 30.0, 27.3  # o trecho começou 2,7 s antes do momento (corte no keyframe)
    _wav(tmp_path / "trecho.wav", live[int(comeco * 16000):int((ini + 12) * 16000)])
    assert mt.achar_t0(tmp_path / "trecho.wav", tmp_path / "live.wav", ini) == pytest.approx(2.7, abs=0.02)


def test_achar_t0_sem_casar_usa_margem(tmp_path):
    rng = np.random.default_rng(2)
    _wav(tmp_path / "live.wav", rng.normal(0, 6000, 16000 * 60))
    _wav(tmp_path / "trecho.wav", np.zeros(16000 * 12))
    assert mt.achar_t0(tmp_path / "trecho.wav", tmp_path / "live.wav", 30.0) == 2.0
    assert mt.achar_t0(tmp_path / "trecho.wav", tmp_path / "live.wav", 1.0) == 1.0


# ---------- recursos ----------

def test_recursos_pula_o_que_ja_existe(assets, monkeypatch):
    (assets / recursos.FONTE).write_bytes(b"x")
    (assets / recursos.MODELO_ROSTO).write_bytes(b"x")
    monkeypatch.setattr(recursos, "_baixar", lambda urls, destino: pytest.fail("não devia baixar"))
    assert recursos.garantir_recursos() == assets


def test_recursos_falha_no_modelo_nao_quebra(assets, monkeypatch):
    pedidos = []

    def falso(urls, destino):
        pedidos.append(destino.name)
        if destino.name == recursos.FONTE:
            destino.write_bytes(b"fonte")
            return True
        return False

    monkeypatch.setattr(recursos, "_baixar", falso)
    assert recursos.garantir_recursos() == assets
    assert sorted(pedidos) == sorted([recursos.FONTE, recursos.MODELO_ROSTO])
    assert (assets / recursos.FONTE).exists() and not (assets / recursos.MODELO_ROSTO).exists()


def test_pasta_padrao(monkeypatch):
    monkeypatch.delenv("CORTES_ASSETS")
    assert recursos.pasta_de_recursos() == Path.home() / ".cortes-virais" / "assets"


def test_estilo_cor_ou_tamanho_fora_do_limite_e_ignorado(tmp_path):
    arq = tmp_path / "estilo.json"
    arq.write_text(json.dumps({"cor_destaque": "amarelo", "tamanho_legenda": 900, "palavras_por_bloco": 2}),
                   encoding="utf-8")
    e = textos.carregar_estilo(arq)
    assert (e.cor_destaque, e.tamanho_legenda, e.palavras_por_bloco) == ("#FFD60A", 92, 2)


def test_estilo_por_cima_de_outro(tmp_path):
    arq = tmp_path / "estilo.json"
    arq.write_text(json.dumps({"tamanho_legenda": 120}), encoding="utf-8")
    base = textos.Estilo(cor_destaque="#00FF00", maiusculas=False)
    e = textos.carregar_estilo(arq, base)
    assert (e.cor_destaque, e.tamanho_legenda, e.maiusculas) == ("#00FF00", 120, False)
    assert textos.carregar_estilo(tmp_path / "nao-existe.json", base) == base


def test_validar_estilo():
    e = textos.validar_estilo({"cor_destaque": "#abcdef", "palavras_por_bloco": 4})
    assert e.cor_destaque == "#ABCDEF" and e.palavras_por_bloco == 4
    with pytest.raises(ValueError, match="Cor de destaque"):
        textos.validar_estilo({"cor_destaque": "#abc"})


# ---------- avisos e casos de erro ----------

def _trecho_curto(tmp_path, video=2.0, audio=6.0, nome="curto.mp4"):
    """Vídeo de `video` s e áudio de `audio` s no mesmo arquivo."""
    arq = tmp_path / nome
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:duration=%s:rate=30" % video,
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=%s" % audio, "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(arq)], check=True)
    return arq


def _montar_centro(arq, t0, dur, tmp_path):
    saida = tmp_path / "s.mp4"
    mt.montar(arq, t0, dur, [layout.Plano(0.0, 0.0, "centro")], [], _momento(), textos.Estilo(), saida, tmp_path / "s.jpg")
    return saida


def _avisos(caplog):
    return [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]


def test_audio_avisa_quando_o_ffmpeg_falha(tmp_path, caplog):
    arq = tmp_path / "quebrado.mp4"
    arq.write_bytes(b"isto nao e um video")
    assert len(mt.audio(arq)) == 0
    assert any("áudio" in a and "quebrado.mp4" in a for a in _avisos(caplog))


def test_audio_sem_falha_nao_avisa(trecho, caplog):
    assert len(mt.audio(trecho, 1.0, 1.0)) > 0
    assert _avisos(caplog) == []


@pytest.mark.parametrize("audio", [6.0, 2.0])
def test_video_curto_avisa(anton, tmp_path, caplog, audio):
    _montar_centro(_trecho_curto(tmp_path, video=2.0, audio=audio), 0.0, 4.0, tmp_path)
    assert any("Faltam 2,0 s de vídeo" in a for a in _avisos(caplog))


def test_video_quase_inteiro_nao_avisa(anton, tmp_path, caplog):
    _montar_centro(_trecho_curto(tmp_path, video=3.7), 0.0, 4.0, tmp_path)
    assert _avisos(caplog) == []


def test_comeco_depois_do_fim_do_video_da_erro(anton, tmp_path):
    with pytest.raises(RuntimeError, match="Nenhum quadro de vídeo"):
        _montar_centro(_trecho_curto(tmp_path, video=2.0), 3.0, 2.0, tmp_path)
    assert not (tmp_path / "s.mp4").exists()


def test_sem_quadro_nenhum_da_erro(anton, tmp_path, monkeypatch):
    class SemQuadros:
        def __init__(self, *a):
            pass

        def get(self, prop):
            return {mt.cv2.CAP_PROP_FPS: 30.0, mt.cv2.CAP_PROP_FRAME_WIDTH: 640, mt.cv2.CAP_PROP_FRAME_HEIGHT: 360}[prop]

        def read(self):
            return False, None

        def grab(self):
            return False

        def release(self):
            pass

    arq = _trecho_curto(tmp_path)
    monkeypatch.setattr(mt.cv2, "VideoCapture", SemQuadros)
    with pytest.raises(RuntimeError, match="Nenhum quadro de vídeo"):
        _montar_centro(arq, 0.0, 2.0, tmp_path)
    assert not (tmp_path / "s.mp4").exists()


@pytest.fixture
def emoji_quebrado(tmp_path, monkeypatch):
    """A fonte de emoji existe, mas não abre."""
    arq = tmp_path / "emoji.ttc"
    arq.write_bytes(b"isto nao e uma fonte")
    monkeypatch.setattr(textos, "FONTE_EMOJI", arq)
    monkeypatch.setattr(textos, "_avisou_emoji", False, raising=False)
    getattr(textos._emoji, "cache_clear", lambda: None)()
    try:
        yield arq
    finally:
        getattr(textos._emoji, "cache_clear", lambda: None)()


def test_fonte_de_emoji_quebrada_avisa_uma_vez(emoji_quebrado, caplog):
    assert textos._emoji("😳", 90) is None and textos._emoji("🔥", 90) is None
    assert len([a for a in _avisos(caplog) if "emoji" in a]) == 1


def test_emoji_e_desenhado_uma_vez_por_tamanho(monkeypatch):
    abertas = []
    original = textos.ImageFont.truetype(str(FONTE_TESTE), 160) if FONTE_TESTE.exists() else None
    if original is None:
        pytest.skip("fonte Anton ausente")
    monkeypatch.setattr(textos.ImageFont, "truetype", lambda *a, **k: abertas.append(a) or original)
    getattr(textos._emoji, "cache_clear", lambda: None)()
    try:
        a, b = textos._emoji("x", 80), textos._emoji("x", 80)
        assert a is b and len(abertas) == 1
        textos._emoji("x", 40)
        assert len(abertas) == 2
    finally:
        getattr(textos._emoji, "cache_clear", lambda: None)()


def test_modelo_de_rosto_quebrado_avisa_uma_vez(tmp_path, monkeypatch, caplog):
    modelo = tmp_path / recursos.MODELO_ROSTO
    modelo.write_bytes(b"isto nao e um modelo")
    monkeypatch.setattr(layout, "_avisou_modelo", False, raising=False)
    assert layout.Rostos(modelo).yunet is None and layout.Rostos(modelo).yunet is None
    assert len([a for a in _avisos(caplog) if "rosto" in a]) == 1


def _legenda(textos_das_palavras, ativo):
    pal = [Palavra(t, i, i + 1) for i, t in enumerate(textos_das_palavras)]
    return textos.imagem_da_legenda(Bloco(" ".join(textos_das_palavras), 0, len(pal), pal), ativo, textos.Estilo())


def test_palavra_so_emoji_sem_fonte_nao_deixa_vao(anton, monkeypatch, tmp_path):
    monkeypatch.setattr(textos, "FONTE_EMOJI", tmp_path / "nao-existe.ttc")
    for ativo, sem in [(0, 0), (2, 1)]:  # o destaque continua na mesma palavra
        assert np.array_equal(_legenda(["UAU", "😳", "DEMAIS"], ativo), _legenda(["UAU", "DEMAIS"], sem))
    assert np.array_equal(_legenda(["😳", "UAU"], 1), _legenda(["UAU"], 0))
    assert np.array_equal(_legenda(["UAU", "😳", "DEMAIS"], 1), _legenda(["UAU", "DEMAIS"], None))
    assert not _legenda(["😳"], 0)[:, :, 3].any()


def test_sem_quadro_levanta_trecho_sem_video(anton, tmp_path):
    with pytest.raises(mt.TrechoSemVideo, match="Nenhum quadro de vídeo"):
        _montar_centro(_trecho_curto(tmp_path, video=2.0), 3.0, 2.0, tmp_path)
    assert issubclass(mt.TrechoSemVideo, RuntimeError)


def test_emoji_com_fonte_quebrada_nao_deixa_espaco_duplo(anton, emoji_quebrado):
    est = textos.Estilo()
    com, sem = "UAU 😳 DEMAIS", "UAU DEMAIS"
    assert textos.texto_visivel(com) == sem
    for desenhar in (textos.imagem_do_titulo, textos.imagem_do_gancho,
                     lambda t, e: textos.imagem_da_legenda(Bloco(t, 0, 1, None), None, e)):
        assert np.array_equal(desenhar(com, est), desenhar(sem, est))
