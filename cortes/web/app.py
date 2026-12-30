"""A página local: API (FastAPI) + arquivos estáticos, e uma fila que roda um trabalho por vez numa thread.

Os trabalhos da sessão ficam num registro em memória (id → Trabalho), gravado em
`<casa>/trabalhos.json` para a lista sobreviver a um reinício. A casa é `~/.cortes-virais`
(ou `CORTES_HOME`, usado nos testes). Dois trabalhos do mesmo vídeo dividem a pasta e o trabalho.json,
por isso a lista nunca é montada varrendo trabalho.json.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import tempfile
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from cortes import config as config_mod
from cortes.baixar import ErroDownload, baixar_info
from cortes.config import Config, ErroConfig, carregar_config, pasta_casa
from cortes.render.textos import Estilo, carregar_estilo, validar_estilo
from cortes.trabalho import ERROS_CONHECIDOS, Trabalho, promover, regerar, rodar
from cortes.transcrever import estimar_custo

log = logging.getLogger(__name__)

ESTATICOS = Path(__file__).parent / "static"
RODANDO = ("baixando", "transcrevendo", "escolhendo", "cortando")
INTERROMPIDO = "Interrompido — clique em tentar de novo."
NAVEGADORES = ("chrome", "safari", "firefox", "edge", "brave", "opera", "chromium")
ESPERA_PASTA = 0.1  # s entre uma olhada e outra, quando a pasta de um trabalho da fila está sendo editada
TOLERANCIA_INI = 0.01  # s: o ini que a página manda ao promover um "quase" pode vir arredondado
HOSTS = ["127.0.0.1", "localhost"]  # outro Host = página de outro site tentando falar com o programa
CAMPOS_ESTILO = ("cor_destaque", "tamanho_legenda", "palavras_por_bloco", "maiusculas")


class Erro(Exception):
    """Erro que vira resposta JSON {"erro": mensagem} com o status dado."""

    def __init__(self, status: int, mensagem: str):
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem


class NovoTrabalho(BaseModel):
    link: str = ""
    quantos: int = Field(3, ge=1, le=10)
    lingua_saida: str = "pt"
    gancho: bool = True
    cookies: str | None = None


class Regerar(BaseModel):
    mudancas: dict = Field(default_factory=dict)


def _gravar_json(caminho: Path, dado) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_name(caminho.name + ".tmp")
    tmp.write_text(json.dumps(dado, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, caminho)


def _ler_json(caminho: Path, padrao):
    try:
        return json.loads(Path(caminho).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return padrao


def _arrumar_link(link: str) -> str:
    link = (link or "").strip()
    if not link:
        raise Erro(422, "Cole o link de um vídeo para começar.")
    if not re.match(r"^https?://", link, re.I):
        if re.match(r"^[\w-]+(\.[\w-]+)+/", link):
            link = "https://" + link
        else:
            raise Erro(422, "Esse link não parece o endereço de um vídeo. Copie o link completo, começando com https://")
    if re.search(r"\s", link):
        raise Erro(422, "O link não pode ter espaços. Cole só o endereço do vídeo.")
    return link


YOUTUBE = ("youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com")
ID_YOUTUBE = re.compile(r"^[\w-]{6,}$")
CAMINHO_YOUTUBE = re.compile(r"^/(?:live|shorts|embed|v)/([\w-]+)")
VOD_TWITCH = re.compile(r"^/videos/(\d+)")


def _chave_do_video(link: str) -> str:
    """Chave que é a mesma para todos os links de um vídeo: "youtube:<id>" (youtu.be/ID, watch?v=ID, /live/ID,
    /shorts/ID, com &t= e outros parâmetros ignorados), "twitch:<id>" (twitch.tv/videos/ID) ou, nos outros
    casos, o link sem esquema, "www." nem fragmento (da query só ficam v/id/video_id, que mudam de um vídeo para outro, ex. Facebook ?v=)."""
    texto = (link or "").strip()
    try:
        partes = urlsplit(texto)
        host = (partes.hostname or "").lower()
    except ValueError:  # link malformado (ex.: "[" no endereço): nunca pode derrubar a fila
        return texto
    host = host[4:] if host.startswith("www.") else host
    caminho = partes.path.rstrip("/")
    if host == "youtu.be":
        vid = caminho.lstrip("/").split("/")[0]
        if ID_YOUTUBE.match(vid):
            return "youtube:" + vid
    elif host in YOUTUBE:
        vid = (parse_qs(partes.query).get("v") or [""])[0] if caminho == "/watch" else ""
        m = CAMINHO_YOUTUBE.match(caminho)
        vid = vid or (m.group(1) if m else "")
        if ID_YOUTUBE.match(vid):
            return "youtube:" + vid
    elif host in ("twitch.tv", "m.twitch.tv"):
        m = VOD_TWITCH.match(caminho)
        if m:
            return "twitch:" + m.group(1)
    ident = [(k, v) for k, v in parse_qsl(partes.query) if k in ("v", "id", "video_id")]
    return host + caminho + ("?" + urlencode(ident) if ident else "")


class Central:
    """Registro de trabalhos + fila + canais já vistos. Thread-safe."""

    def __init__(self, obter_config: Callable[[], Config], casa: Path):
        self.obter_config = obter_config
        self.casa = casa
        self.trava = threading.RLock()
        self.trabalhos: dict[str, Trabalho] = {}
        self.criados: dict[str, float] = {}
        self.fila: queue.Queue[str | None] = queue.Queue()
        self.ocupados: set[str] = set()  # trabalhos com um regerar/promover em andamento
        self.inicios: dict[str, float] = {}  # quando a rodada atual (ou a última) de cada trabalho começou
        self.info_do_link: dict[str, dict] = {}  # o que /api/estimar leu de cada link (canal, título)
        self.worker: threading.Thread | None = None
        self._carregar()

    # ---- persistência
    def _carregar(self) -> None:
        for d in _ler_json(self.casa / "trabalhos.json", []):
            try:
                tr = Trabalho(id=d["id"], link=d["link"], quantos=int(d.get("quantos", 3)),
                              lingua_saida=d.get("lingua_saida", "pt"), gancho=bool(d.get("gancho", True)),
                              estado=d.get("estado", "erro"), progresso=float(d.get("progresso", 0.0)),
                              mensagem=d.get("mensagem", ""), pasta=Path(d["pasta"]) if d.get("pasta") else None,
                              cookies=d.get("cookies"))
            except (KeyError, TypeError, ValueError):
                continue
            if tr.estado in RODANDO:
                tr.estado, tr.mensagem = "erro", INTERROMPIDO
            self.trabalhos[tr.id] = tr
            self.criados[tr.id] = float(d.get("criado", 0.0))
            self.inicios[tr.id] = float(d.get("inicio", 0.0))
            if tr.estado == "fila":
                self.fila.put(tr.id)

    def salvar(self) -> None:
        with self.trava:
            dado = [{"id": t.id, "link": t.link, "pasta": str(t.pasta) if t.pasta else None,
                     "quantos": t.quantos, "lingua_saida": t.lingua_saida, "gancho": t.gancho,
                     "cookies": t.cookies, "estado": t.estado, "progresso": t.progresso,
                     "mensagem": t.mensagem, "criado": self.criados.get(t.id, 0.0),
                     "inicio": self.inicios.get(t.id, 0.0)}
                    for t in self.trabalhos.values()]
            try:
                _gravar_json(self.casa / "trabalhos.json", dado)
            except OSError:
                log.warning("Não consegui gravar a lista de trabalhos em %s", self.casa)

    # ---- canais
    def canais(self) -> list[str]:
        return [c for c in _ler_json(self.casa / "canais.json", []) if isinstance(c, str)]

    def marcar_canal(self, canal: str | None) -> None:
        if not canal:
            return
        with self.trava:
            vistos = self.canais()
            if canal not in vistos:
                try:
                    _gravar_json(self.casa / "canais.json", vistos + [canal])
                except OSError:
                    log.warning("Não consegui gravar os canais vistos em %s", self.casa)

    # ---- fila
    def iniciar(self) -> None:
        with self.trava:
            if self.worker is None or not self.worker.is_alive():
                self.worker = threading.Thread(target=self._trabalhar, name="cortes-fila", daemon=True)
                self.worker.start()

    def parar(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            self.fila.put(None)

    def enfileirar(self, tr: Trabalho) -> None:
        with self.trava:
            tr.estado, tr.progresso, tr.mensagem = "fila", 0.0, "Na fila."
            self.trabalhos[tr.id] = tr
            self.criados.setdefault(tr.id, time.time())
        self.salvar()
        self.fila.put(tr.id)

    def _trabalhar(self) -> None:
        while True:
            id_ = self.fila.get()
            if id_ is None:
                return
            with self.trava:
                tr = self.trabalhos.get(id_)
                if tr is None or tr.estado != "fila":
                    continue
                if self.sendo_editado(tr):
                    # Rodar agora mexeria na pasta que um regerar/promover está usando: volta para o fim da
                    # fila (os outros trabalhos passam na frente) e olha de novo daqui a pouco.
                    self.fila.put(id_)
                    esperar = True
                else:
                    esperar = False
                    # Já sai da fila aqui dentro da trava: um regerar que chegue agora vê a pasta em uso.
                    tr.estado, tr.progresso, tr.mensagem = "baixando", 0.0, "Começando…"
                    self.inicios[tr.id] = time.time()
            if esperar:
                time.sleep(ESPERA_PASTA)
                continue
            try:
                cfg = self.obter_config()
            except ErroConfig as e:
                tr.estado, tr.mensagem = "erro", str(e)
                self.salvar()
                continue
            except Exception as e:  # noqa: BLE001 — a fila nunca pode morrer
                log.error("Erro ao ler a configuração (%s)", type(e).__name__, exc_info=e)
                tr.estado = "erro"
                tr.mensagem = ("Não consegui ler o arquivo de configuração (%s). Confira o arquivo "
                               "e clique em tentar de novo." % type(e).__name__)
                self.salvar()
                continue
            rodar(tr, cfg, lambda _t: self.salvar())
            self.salvar()
            if tr.pasta is not None:
                self.marcar_canal(_ler_json(Path(tr.pasta) / "info.json", {}).get("canal"))

    def pegar(self, id_: str) -> Trabalho:
        tr = self.trabalhos.get(id_)
        if tr is None:
            raise Erro(404, "Esse trabalho não existe (talvez a lista tenha sido apagada).")
        return tr

    @staticmethod
    def _mesma_pasta(a: Trabalho, b: Trabalho) -> bool:
        """Mesma pasta, ou o mesmo vídeo (por qualquer link): um trabalho novo, sem pasta ou ainda na pasta
        provisória, vai cair na pasta do vídeo assim que o rodar ler o link."""
        return (a.id == b.id or (a.pasta is not None and a.pasta == b.pasta)
                or _chave_do_video(a.link) == _chave_do_video(b.link))

    def pasta_em_uso(self, tr: Trabalho) -> bool:
        """Algum trabalho rodando agora mexe (ou vai mexer) na pasta deste."""
        with self.trava:
            return any(t.estado in RODANDO and self._mesma_pasta(tr, t) for t in self.trabalhos.values())

    def sendo_editado(self, tr: Trabalho) -> bool:
        """Este trabalho, ou outro da mesma pasta, está com um regerar/promover em andamento."""
        with self.trava:
            return any(o in self.trabalhos and self._mesma_pasta(tr, self.trabalhos[o]) for o in self.ocupados)


# ---------------------------------------------------------------- respostas

def _url(cfg: Config | None, caminho: Path) -> str | None:
    if cfg is None:
        return None
    try:
        rel = Path(caminho).resolve().relative_to(Path(cfg.pasta_saida).resolve())
    except ValueError:
        return None
    return "/arquivos/" + rel.as_posix()


def _com_versao(cfg: Config | None, caminho: Path) -> str | None:
    url = _url(cfg, caminho)
    if url is None or not caminho.exists():
        return None
    return "%s?v=%d" % (url, caminho.stat().st_mtime_ns // 1_000_000)


def _corte(cfg: Config | None, pasta: Path, e: dict) -> dict:
    d = {k: e.get(k) for k in ("n", "ini", "fim", "nota", "motivo", "titulo", "gancho", "post", "hashtags",
                               "layout", "camera", "erro")}
    d.update(video=None, conferir=None, texto_post="", arquivo=e.get("arquivo"))
    quadro = pasta / "trechos" / ("%02d-quadro.jpg" % int(e.get("n") or 0))
    d["quadro"] = _com_versao(cfg, quadro)
    if e.get("arquivo"):
        mp4 = pasta / e["arquivo"]
        if mp4.exists():
            d["video"] = _url(cfg, mp4)
        d["conferir"] = _com_versao(cfg, mp4.with_name(mp4.stem + "-conferir.jpg"))
        txt = mp4.with_suffix(".txt")
        try:
            d["texto_post"] = txt.read_text(encoding="utf-8").strip()
        except OSError:
            pass
        d["nome"] = mp4.name
    return d


def _resumo(tr: Trabalho, criado: float, lido: dict | None = None) -> dict:
    """`lido`: o que a estimativa leu do link, para mostrar o nome antes de info.json existir."""
    info = _ler_json(Path(tr.pasta) / "info.json", {}) if tr.pasta else {}
    info = info or lido or {}
    return {"id": tr.id, "link": tr.link, "quantos": tr.quantos, "lingua_saida": tr.lingua_saida,
            "gancho": tr.gancho, "estado": tr.estado, "progresso": tr.progresso, "mensagem": tr.mensagem,
            "titulo": info.get("titulo"), "canal": info.get("canal"), "duracao_s": info.get("duracao"),
            "criado": criado}


def _desta_rodada(caminho: Path, inicio: float) -> bool:
    """O arquivo foi gravado depois que a rodada começou (inicio=0: rodada de antes desse registro existir).
    Folga de 2 s: o relógio de alguns discos (HFS+, FAT) grava o horário em passos de 1–2 s."""
    try:
        return caminho.stat().st_mtime >= inicio - 2.0
    except OSError:
        return False


def _detalhe(tr: Trabalho, criado: float, cfg: Config | None, lido: dict | None = None,
             inicio: float = 0.0) -> dict:
    """`inicio`: quando a rodada atual começou. Num trabalho que ainda está cortando ou parou com erro,
    momentos.json e quase.json só valem se foram gravados nesta rodada: a pasta do vídeo pode ter os de uma
    rodada anterior (de outro trabalho do mesmo vídeo, ou deste mesmo antes de tentar de novo)."""
    d = _resumo(tr, criado, lido)
    d["momentos"], d["quase"], d["pasta"] = [], [], str(tr.pasta) if tr.pasta else None
    if tr.pasta and tr.estado in ("cortando", "pronto", "erro"):
        pasta = Path(tr.pasta)

        def vale(nome: str) -> bool:
            return tr.estado == "pronto" or _desta_rodada(pasta / nome, inicio)

        if vale("momentos.json"):
            d["momentos"] = [_corte(cfg, pasta, e) for e in _ler_json(pasta / "momentos.json", [])
                             if isinstance(e, dict)]
        if vale("quase.json"):
            d["quase"] = [{k: q.get(k) for k in ("n", "ini", "fim", "nota", "motivo", "titulo", "gancho")}
                          for q in _ler_json(pasta / "quase.json", []) if isinstance(q, dict)]
    return d


# ---------------------------------------------------------------- o app

def criar_app(obter_config: Callable[[], Config] = carregar_config, casa: Path | None = None) -> FastAPI:
    central = Central(obter_config, Path(casa) if casa else pasta_casa())

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        central.iniciar()
        yield
        central.parar()

    app = FastAPI(title="Cortes Virais", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.central = central
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)

    def cfg_ou_erro() -> Config:
        try:
            return obter_config()
        except ErroConfig as e:
            raise Erro(400, str(e)) from None

    def cfg_ou_nada() -> Config | None:
        try:
            return obter_config()
        except ErroConfig:
            return None

    @app.exception_handler(Erro)
    async def _erro(_req: Request, e: Erro):
        return JSONResponse({"erro": e.mensagem}, status_code=e.status)

    @app.exception_handler(RequestValidationError)
    async def _invalido(_req: Request, e: RequestValidationError):
        campos = sorted({str(err.get("loc", ["?"])[-1]) for err in e.errors()})
        return JSONResponse({"erro": "Dados inválidos no pedido (%s). Confira os campos e tente de novo."
                                     % ", ".join(campos)}, status_code=422)

    # ---- página
    @app.get("/", include_in_schema=False)
    def pagina():
        return FileResponse(ESTATICOS / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=ESTATICOS), name="static")

    # ---- config
    @app.get("/api/config")
    def ver_config():
        try:
            cfg = obter_config()
        except ErroConfig as e:
            return {"ok": False, "erro": str(e), "caminho": str(config_mod.CAMINHO_PADRAO)}
        return {"ok": True, "erro": None, "caminho": str(config_mod.CAMINHO_PADRAO),
                "pasta_saida": str(cfg.pasta_saida)}

    # ---- estilo da legenda (global; o estilo.json da pasta de um vídeo, se existir, vale por cima)
    def _estilo_publico(e: Estilo) -> dict:
        return {k: getattr(e, k) for k in CAMPOS_ESTILO}

    @app.get("/api/estilo")
    def ver_estilo():
        return _estilo_publico(carregar_estilo(central.casa / "estilo.json"))

    @app.put("/api/estilo")
    def mudar_estilo(dado: dict):
        estranhos = sorted(set(dado) - set(CAMPOS_ESTILO))
        if estranhos:
            raise Erro(422, "Campo de estilo desconhecido: %s." % ", ".join(estranhos))
        atual = carregar_estilo(central.casa / "estilo.json")
        try:
            novo = validar_estilo(dado, atual)
        except ValueError as e:
            raise Erro(422, str(e)) from None
        try:
            _gravar_json(central.casa / "estilo.json", _estilo_publico(novo))
        except OSError:
            raise Erro(500, "Não consegui salvar o estilo em %s." % central.casa) from None
        return _estilo_publico(novo)

    # ---- trabalhos
    @app.post("/api/trabalhos")
    def criar(pedido: NovoTrabalho):
        link = _arrumar_link(pedido.link)
        if pedido.lingua_saida not in ("pt", "en"):
            raise Erro(422, "Língua de saída inválida: use pt ou en.")
        cookies = (pedido.cookies or "").strip().lower() or None
        if cookies and cookies not in NAVEGADORES:
            raise Erro(422, "Navegador desconhecido para o login: use %s." % ", ".join(NAVEGADORES))
        cfg_ou_erro()
        tr = Trabalho(id=uuid.uuid4().hex[:10], link=link, quantos=pedido.quantos,
                      lingua_saida=pedido.lingua_saida, gancho=pedido.gancho, cookies=cookies)
        central.marcar_canal(central.info_do_link.get(link, {}).get("canal"))
        central.enfileirar(tr)
        central.iniciar()
        return {"id": tr.id}

    @app.get("/api/trabalhos")
    def listar():
        with central.trava:
            itens = list(central.trabalhos.values())
        itens.sort(key=lambda t: central.criados.get(t.id, 0.0), reverse=True)
        return [_resumo(t, central.criados.get(t.id, 0.0), central.info_do_link.get(t.link)) for t in itens]

    def detalhe(tr: Trabalho, cfg: Config | None) -> dict:
        return _detalhe(tr, central.criados.get(tr.id, 0.0), cfg, central.info_do_link.get(tr.link),
                        central.inicios.get(tr.id, 0.0))

    @app.get("/api/trabalhos/{id_}")
    def ver(id_: str):
        return detalhe(central.pegar(id_), cfg_ou_nada())

    @app.post("/api/trabalhos/{id_}/tentar")
    def tentar(id_: str):
        tr = central.pegar(id_)
        with central.trava:  # conferir e enfileirar juntos: um regerar não pode entrar no meio
            if tr.estado != "erro":
                raise Erro(409, "Só dá para tentar de novo um trabalho que parou com erro.")
            if central.sendo_editado(tr):
                raise Erro(409, "Estou gerando um corte desse vídeo agora. Espere terminar para tentar de novo.")
            cfg_ou_erro()
            central.enfileirar(tr)
        central.iniciar()
        return {"id": tr.id}

    @app.delete("/api/trabalhos/{id_}")
    def tirar(id_: str):
        tr = central.pegar(id_)
        with central.trava:  # o worker tira da fila com a trava: conferir e tirar juntos
            if tr.estado in RODANDO:
                raise Erro(409, "Esse trabalho está rodando. Espere terminar para tirar da lista.")
            tr.estado = "erro"  # se ainda estiver na fila, o worker pula
            central.trabalhos.pop(id_, None)
            central.inicios.pop(id_, None)
        central.salvar()
        return {"ok": True}

    def editar(id_: str, acao: Callable[[Trabalho, Config], Path]) -> dict:
        tr = central.pegar(id_)
        cfg = cfg_ou_erro()
        with central.trava:  # conferir e marcar juntos: o worker e o tentar olham `ocupados` com a trava
            if tr.estado != "pronto" and tr.estado != "erro":
                raise Erro(409, "Espere o trabalho terminar para mexer nos cortes.")
            if central.pasta_em_uso(tr):
                raise Erro(409, "Outro trabalho do mesmo vídeo está rodando agora. Espere ele terminar.")
            if id_ in central.ocupados:
                raise Erro(409, "Já estou gerando um corte desse trabalho. Espere ele terminar.")
            if central.sendo_editado(tr):
                raise Erro(409, "Já estou gerando um corte desse vídeo em outro trabalho. Espere ele terminar.")
            central.ocupados.add(id_)
        try:
            saida = acao(tr, cfg)
        except Erro:
            raise
        except ValueError as e:
            raise Erro(400, str(e)) from None
        except ERROS_CONHECIDOS as e:
            raise Erro(500, str(e)) from None
        except Exception as e:  # noqa: BLE001 — a página sempre recebe uma mensagem
            log.error("Erro inesperado ao gerar corte (%s)", type(e).__name__, exc_info=e)
            raise Erro(500, "Erro inesperado: %s" % type(e).__name__) from None
        finally:
            with central.trava:
                central.ocupados.discard(id_)
        return {"arquivo": _url(cfg, saida), "trabalho": detalhe(tr, cfg)}

    @app.post("/api/trabalhos/{id_}/cortes/{n}")
    def regerar_corte(id_: str, n: int, pedido: Regerar):
        return editar(id_, lambda tr, cfg: regerar(tr, n, pedido.mudancas, cfg))

    @app.post("/api/trabalhos/{id_}/quase/{k}")
    def promover_quase(id_: str, k: int, ini: float | None = None):
        """`ini` (opcional): o início, em segundos, do momento que a página mostrava na posição k. Se a lista
        mudou desde então (outra aba promoveu um), k aponta para outro momento: recusa em vez de promover."""
        def conferir_e_promover(tr: Trabalho, cfg: Config) -> Path:
            if ini is not None:  # já com o trabalho marcado em `ocupados`: ninguém muda quase.json agora
                quase = _ler_json(Path(tr.pasta) / "quase.json", []) if tr.pasta else []
                q = quase[k] if isinstance(quase, list) and 0 <= k < len(quase) else None
                try:
                    bate = isinstance(q, dict) and abs(float(q.get("ini")) - ini) <= TOLERANCIA_INI
                except (TypeError, ValueError):
                    bate = False
                if not bate:
                    raise Erro(409, "A lista mudou; recarregue a página.")
            return promover(tr, k, cfg)

        return editar(id_, conferir_e_promover)

    # ---- estimativa
    @app.get("/api/estimar")
    def estimar(link: str = "", cookies: str | None = None):
        link = _arrumar_link(link)
        cfg = cfg_ou_erro()
        cookies = (cookies or "").strip().lower() or None
        if cookies and cookies not in NAVEGADORES:
            cookies = None
        with tempfile.TemporaryDirectory(prefix="cortes-estimar-") as tmp:
            try:
                info = baixar_info(link, Path(tmp), cookies)
            except ErroDownload as e:
                raise Erro(400, str(e)) from None
        duracao = float(info.get("duracao") or 0.0)
        canal = info.get("canal")
        central.info_do_link[link] = {"canal": canal, "titulo": info.get("titulo")}
        return {"duracao_s": duracao, "custo_usd": round(estimar_custo(duracao, cfg), 4), "canal": canal,
                "titulo": info.get("titulo"), "primeira_vez_do_canal": bool(canal) and canal not in central.canais()}

    # ---- arquivos
    @app.get("/arquivos/{caminho:path}")
    def arquivo(caminho: str):
        cfg = cfg_ou_nada()
        if cfg is None:
            raise Erro(404, "Arquivo não encontrado.")
        base = Path(cfg.pasta_saida).resolve()
        alvo = (base / caminho).resolve()
        if not alvo.is_relative_to(base) or not alvo.is_file():
            raise Erro(404, "Arquivo não encontrado.")
        return FileResponse(alvo)

    return app
