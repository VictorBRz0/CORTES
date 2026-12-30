"""Enquadramento do corte: câmera do streamer em cima + conteúdo embaixo, tela cheia seguindo o rosto, ou centralizado."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from cortes.render import recursos

try:
    cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
except Exception:
    pass

L, A = 1080, 1920
GRANDE = 0.16  # um rosto dessa largura (fração da tela) quer dizer que a câmera é a tela inteira

Caixa = tuple[int, int, int, int]

log = logging.getLogger(__name__)
_avisou_modelo = False  # o aviso do modelo de rosto sai uma vez por processo


@dataclass
class Plano:
    de: float      # segundos do corte em que este enquadramento começa
    entre: float   # segundos da olhada anterior (a troca de tela aconteceu entre `entre` e `de`)
    modo: Literal["camera", "cheia", "centro"]
    camera: Caixa | None = None
    rosto: Caixa | None = None


def _avisar_modelo(modelo: Path, erro: Exception) -> None:
    global _avisou_modelo
    if not _avisou_modelo:
        _avisou_modelo = True
        log.warning("Não consegui carregar o modelo de rosto %s; os cortes vão sair sem acompanhar o rosto. Motivo: %s",
                    modelo, erro)


class Rostos:
    """Detector YuNet. Sem o modelo, não acha rosto nenhum (o corte sai centralizado)."""

    def __init__(self, modelo: Path):
        self.yunet = None
        if Path(modelo).exists() and hasattr(cv2, "FaceDetectorYN"):
            try:
                self.yunet = cv2.FaceDetectorYN.create(str(modelo), "", (320, 320), 0.7, 0.3, 50)
            except Exception:
                try:  # caminho que o OpenCV não abre (acentos): entrega os bytes do arquivo
                    dado = np.frombuffer(Path(modelo).read_bytes(), np.uint8)
                    self.yunet = cv2.FaceDetectorYN.create("onnx", dado, np.zeros(0, np.uint8), (320, 320), 0.7, 0.3, 50)
                except Exception as e:
                    self.yunet = None
                    _avisar_modelo(modelo, e)

    def em(self, quadro) -> list[tuple[float, float, float, float]]:
        if self.yunet is None:
            return []
        h, w = quadro.shape[:2]
        self.yunet.setInputSize((w, h))
        _, achados = self.yunet.detect(quadro)
        return [tuple(float(v) for v in f[:4]) for f in (achados if achados is not None else [])]


@lru_cache(maxsize=4)
def _rostos_do_arquivo(modelo: Path, mudou: float) -> Rostos:
    return Rostos(modelo)


def _rostos(modelo: Path) -> Rostos:
    """Um detector por versão do arquivo. Sem o modelo não guarda nada: quando ele for baixado, passa a valer."""
    try:
        mudou = Path(modelo).stat().st_mtime
    except OSError:
        return Rostos(modelo)
    return _rostos_do_arquivo(Path(modelo), mudou)


def _tamanho(trecho: Path) -> tuple[int, int]:
    cap = cv2.VideoCapture(str(trecho))
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    if not W or not H:
        raise RuntimeError("Não consegui ler o vídeo do trecho: %s" % Path(trecho).name)
    return W, H


def amostrar(trecho: Path, t0: float, dur: float, rostos: Rostos, cada: float = 0.5):
    """Olha o corte a cada `cada` s. Devolve os quadros (em cinza, para caber na memória) e os rostos de cada um
    (procurados no quadro colorido inteiro)."""
    cap = cv2.VideoCapture(str(trecho))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    alvos = [int(round((t0 + i * cada) * fps)) for i in range(int(dur / cada) + 1)]
    quadros, achados, i = [], [], 0
    while alvos:
        if not cap.grab():
            break
        if i == alvos[0]:
            ok, q = cap.retrieve()
            if ok:
                achados.append(rostos.em(q))
                quadros.append(cv2.cvtColor(q, cv2.COLOR_BGR2GRAY))
            alvos.pop(0)
        i += 1
    cap.release()
    return quadros, achados


def rosto_parado(quadros, achados):
    """A câmera do streamer: um rosto que fica no mesmo lugar na maioria dos quadros e está vivo (os pixels mudam;
    um rosto pintado no cenário também fica parado, mas não muda). Devolve (x, y, w, h) ou None."""
    if not quadros:
        return None
    H, W = quadros[0].shape[:2]
    grupos = []
    for qi in range(len(quadros)):
        vistos = set()
        for (x, y, w, h) in achados[qi]:
            cx, cy = x + w / 2, y + h / 2
            for gi, g in enumerate(grupos):
                if abs(cx - g["cx"]) < 0.06 * W and abs(cy - g["cy"]) < 0.06 * W and 0.5 < w / g["w"] < 2.0:
                    if gi not in vistos:
                        g["caixas"].append((x, y, w, h))
                        g["cx"], g["cy"], g["w"] = np.median([[b[0] + b[2] / 2, b[1] + b[3] / 2, b[2]] for b in g["caixas"]], axis=0)
                        vistos.add(gi)
                    break
            else:
                grupos.append({"cx": cx, "cy": cy, "w": w, "caixas": [(x, y, w, h)]})
    grupos = [g for g in grupos if len(g["caixas"]) >= max(3, 0.35 * len(quadros))]
    if not grupos:
        return None
    for g in grupos:
        x, y, w, h = [int(v) for v in np.median(np.array(g["caixas"]), axis=0)]
        x, y = max(0, x), max(0, y)
        w, h = max(8, min(w, W - x)), max(8, min(h, H - y))
        minis = [cv2.resize(q[y:y + h, x:x + w], (48, 48), interpolation=cv2.INTER_AREA).astype(np.float32) for q in quadros]
        g["vida"] = float(np.median([np.abs(minis[i + 1] - minis[i]).mean() for i in range(len(minis) - 1)])) if len(minis) > 1 else 0.0
    vivos = [g for g in grupos if g["vida"] >= 1.5]
    melhor = max(vivos or grupos, key=lambda g: (len(g["caixas"]), g["w"]))
    return tuple(float(v) for v in np.median(np.array(melhor["caixas"]), axis=0))


def linhas_paradas(quadros):
    """Bordas que estão no mesmo lugar em todos os quadros: as bordas do que o streamer pôs sobre o jogo."""
    soma_v = soma_h = None
    for q in quadros:
        c = q.astype(np.float32)
        gv, gh = np.abs(cv2.Sobel(c, cv2.CV_32F, 1, 0, ksize=3)), np.abs(cv2.Sobel(c, cv2.CV_32F, 0, 1, ksize=3))
        soma_v = gv if soma_v is None else np.minimum(soma_v, gv)  # o mínimo no tempo guarda só o que nunca mexe
        soma_h = gh if soma_h is None else np.minimum(soma_h, gh)
    return soma_v, soma_h


def caixa_da_camera(quadros, rosto) -> Caixa:
    """Do rosto à caixa inteira da câmera: um palpite pelo tamanho do rosto, ajustado às bordas que nunca mexem."""
    H, W = quadros[0].shape[:2]
    fx, fy, fw, fh = rosto
    cx, cy = fx + fw / 2, fy + fh / 2
    esq, dir_ = cx - 1.7 * fw, cx + 1.7 * fw
    topo, base = cy - 1.0 * fh, cy + 1.5 * fh
    if len(quadros) >= 4:
        bv, bh = linhas_paradas(quadros)
        y0, y1 = int(max(0, cy - 0.8 * fh)), int(min(H, cy + 0.8 * fh))
        x0, x1 = int(max(0, cx - 0.8 * fw)), int(min(W, cx + 0.8 * fw))
        col, lin = bv[y0:y1].mean(axis=0), bh[:, x0:x1].mean(axis=1)

        def procura(serie, de, ate, piso):
            de, ate = int(max(0, min(de, ate))), int(min(len(serie), max(de, ate)))
            if ate - de < 4:
                return None
            k = de + int(np.argmax(serie[de:ate]))
            return k if serie[k] >= piso else None

        piso_c, piso_l = max(12.0, 6 * float(np.median(col))), max(12.0, 6 * float(np.median(lin)))
        achou = {"esq": procura(col, cx - 4.0 * fw, cx - 0.8 * fw, piso_c), "dir": procura(col, cx + 0.8 * fw, cx + 4.0 * fw, piso_c),
                 "topo": procura(lin, cy - 3.0 * fh, cy - 0.7 * fh, piso_l), "base": procura(lin, cy + 0.9 * fh, cy + 4.5 * fh, piso_l)}
        # uma câmera encostada na beira da tela não tem linha ali: a beira é a borda
        if achou["esq"] is None and cx - 2.4 * fw <= 0:
            achou["esq"] = 0
        if achou["dir"] is None and cx + 2.4 * fw >= W:
            achou["dir"] = W
        if achou["topo"] is None and cy - 1.6 * fh <= 0:
            achou["topo"] = 0
        if achou["base"] is None and cy + 2.6 * fh >= H:
            achou["base"] = H
        if achou["esq"] is not None and achou["dir"] is not None and 2.0 * fw <= achou["dir"] - achou["esq"] <= 8 * fw:
            esq, dir_ = achou["esq"] + 2, achou["dir"] - 2
        if achou["topo"] is not None and achou["base"] is not None and 1.6 * fh <= achou["base"] - achou["topo"] <= 7 * fh:
            topo, base = achou["topo"] + 2, achou["base"] - 2
    esq, dir_, topo, base = max(0.0, esq), min(float(W), dir_), max(0.0, topo), min(float(H), base)
    return (int(esq), int(topo), int(dir_ - esq), int(base - topo))


def _inteiros(c) -> Caixa:
    return tuple(int(v) for v in c)


def _planos_vistos(quadros, achados, layout: str, W: int, H: int, cada: float) -> list[Plano]:
    """Enquadramento trecho a trecho, porque o streamer troca a tela no meio do momento."""
    n = len(quadros)
    grandes = []
    for fs in achados:
        g = [f for f in fs if f[2] >= GRANDE * W]
        grandes.append(max(g, key=lambda f: f[2]) if g else None)
    marca = {"cheia": ["cheia"] * n, "camera": ["cam"] * n}.get(layout) or ["cheia" if g else "cam" for g in grandes]
    # uma olhada que discorda das duas vizinhas é detecção errada, não troca de tela
    for _ in range(2):
        for i in range(n):
            antes, depois = marca[i - 1] if i else None, marca[i + 1] if i + 1 < n else None
            if marca[i] != antes and marca[i] != depois and (antes or depois):
                marca[i] = antes or depois
    # a câmera pequena, medida só nas olhadas em que a tela é o jogo
    idx = [i for i in range(n) if marca[i] == "cam"]
    pl_cam = ("centro", None, None)
    if idx:
        qs = [quadros[i] for i in idx]
        rosto = rosto_parado(qs, [[f for f in achados[i] if f[2] < GRANDE * W] for i in idx])
        if rosto is not None:
            caixa = caixa_da_camera(qs[::2] if len(qs) > 8 else qs, rosto)
            if rosto[2] >= 0.085 * W or caixa[2] >= 0.45 * W:  # só o streamer falando, sem jogo: a câmera é a tela
                pl_cam = ("cheia", None, _inteiros(rosto))
            else:
                pl_cam = ("camera", caixa, _inteiros(rosto))
    saida, i = [], 0
    while i < n:
        j = i
        while j + 1 < n and marca[j + 1] == marca[i]:
            j += 1
        if marca[i] == "cheia":
            caixas = [grandes[k] for k in range(i, j + 1) if grandes[k] is not None]
            rosto = _inteiros(np.median(np.array(caixas), axis=0)) if caixas else (W // 2 - 100, H // 3, 200, 240)
            modo, camera = "cheia", None
        else:
            modo, camera, rosto = pl_cam
        saida.append(Plano(i * cada if i else 0.0, max(0.0, (i - 1) * cada), modo, camera, rosto))
        i = j + 1
    return saida


def planos(trecho: Path, t0: float, dur: float, layout: str, camera: Caixa | None) -> list[Plano]:
    """layout: "auto" | "camera" | "cheia" | "centro". `camera` (x, y, w, h) força a câmera em cima."""
    if layout == "centro":
        return [Plano(0.0, 0.0, "centro")]
    if camera and layout != "cheia":
        return [Plano(0.0, 0.0, "camera", _inteiros(camera))]
    W, H = _tamanho(trecho)
    rostos = _rostos(recursos.pasta_de_recursos() / recursos.MODELO_ROSTO)
    if rostos.yunet is None:  # sem o modelo de rosto: não há o que acompanhar
        return [Plano(0.0, 0.0, "cheia", None, (W // 2 - 100, H // 3, 200, 240))] if layout == "cheia" else [Plano(0.0, 0.0, "centro")]
    cada = 0.5 if dur <= 75 else 1.0
    quadros, achados = amostrar(trecho, t0, dur, rostos, cada)
    if not quadros:
        raise RuntimeError("Não consegui ler o vídeo do trecho: %s" % Path(trecho).name)
    return _planos_vistos(quadros, achados, layout, W, H, cada)


def recortes(pl: Plano, W: int, H: int) -> dict:
    """Os retângulos da fonte e onde cada um vai na tela 1080x1920: (sx, sy, sw, sh, dx, dy, dw, dh).
    "emenda" é a altura onde o título fica."""
    if pl.modo == "camera":
        x, y, w, h = pl.camera
        x, y = max(0, min(x, W - 8)), max(0, min(y, H - 8))
        w, h = max(8, min(w, W - x)), max(8, min(h, H - y))
        prop = min(1.9, max(1.3, w / float(h)))
        if w / float(h) > prop:  # apara a caixa para essa proporção, em volta do rosto quando se sabe onde está
            nw = int(h * prop)
            centro = (pl.rosto[0] + pl.rosto[2] / 2) if pl.rosto else x + w / 2
            x, w = int(min(max(x, centro - nw / 2), x + w - nw)), nw
        else:
            nh = int(w / prop)
            centro = (pl.rosto[1] + pl.rosto[3] * 0.55) if pl.rosto else y + h / 2
            y, h = int(min(max(y, centro - nh * 0.45), y + h - nh)), nh
        alt_topo = int(round(L / prop / 2) * 2)
        alt_jogo = A - alt_topo
        jw = min(W, int(H * L / float(alt_jogo)))
        jx = (W - jw) // 2
        if x < jx + jw and x + w > jx:  # a câmera está no meio do jogo: o recorte do jogo foge dela
            jx = min(W - jw, x + w) if x + w / 2 < W / 2 else max(0, x - jw)
        return {"topo": (x, y, w, h, 0, 0, L, alt_topo), "jogo": (jx, 0, jw, H, 0, alt_topo, L, alt_jogo), "emenda": alt_topo}
    if pl.modo == "cheia":
        cw = min(W, int(H * L / float(A)))
        cx = pl.rosto[0] + pl.rosto[2] / 2
        x = int(min(max(0, cx - cw / 2), W - cw))
        return {"jogo": (x, 0, cw, H, 0, 0, L, A), "emenda": int(A * 0.16)}
    alt = min(A, int(L * H / float(W) / 2) * 2)
    return {"fundo": True, "jogo": (0, 0, W, H, 0, (A - alt) // 2, L, alt), "emenda": (A - alt) // 2 - 70}
