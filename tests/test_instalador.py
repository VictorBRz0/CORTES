"""Comportamento dos scripts .command (rodam com bash, com programas falsos no PATH)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="precisa de bash")


def _executavel(caminho: Path, texto: str) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text("#!/bin/bash\n" + texto + "\n", encoding="utf-8")
    caminho.chmod(0o755)


def test_abrir_ctrl_c_nao_mostra_erro(tmp_path):
    casa = tmp_path / "casa"
    venv = casa / ".cortes-virais" / "venv" / "bin"
    _executavel(venv / "python", "exit 130")  # como se a pessoa apertasse Ctrl+C
    (venv / "activate").write_text('export PATH="%s:$PATH"\n' % venv, encoding="utf-8")
    (casa / ".cortes-virais" / "config.toml").write_text('groq = "x"\n', encoding="utf-8")
    r = subprocess.run(["bash", str(RAIZ / "Abrir Cortes Virais.command")], input="\n", capture_output=True,
                       text=True, env=dict(os.environ, HOME=str(casa)), timeout=30)
    assert "Cortes Virais encerrado." in r.stdout
    assert "não conseguiu abrir" not in r.stdout


def _falsos(tmp_path, versao: str) -> Path:
    falsos = tmp_path / "bin"
    _executavel(falsos / "sw_vers", 'echo "%s"' % versao)
    _executavel(falsos / "brew", 'echo "BREW-CHAMADO"; exit 1')
    _executavel(falsos / "curl", 'echo "CURL-CHAMADO $*"; exit 1')
    _executavel(falsos / "open", "exit 0")
    return falsos


def _rodar_instalador(tmp_path, falsos: Path, entrada: str):
    return subprocess.run(["bash", str(RAIZ / "instalar.command")], input=entrada, capture_output=True, text=True,
                          env=dict(os.environ, HOME=str(tmp_path), PATH="%s:%s" % (falsos, os.environ["PATH"])),
                          timeout=60)


def test_instalar_avisa_macos_11_e_pode_cancelar(tmp_path):
    r = _rodar_instalador(tmp_path, _falsos(tmp_path, "11.7.10"), "n\n\n")
    assert r.returncode == 0
    assert "macOS 11.7.10" in r.stdout and "macOS 12" in r.stdout and "cancelada" in r.stdout
    assert "CURL-CHAMADO" not in r.stdout and "parou por causa de um erro" not in r.stdout


def test_instalar_no_macos_12_sem_homebrew_e_reaproveita_o_que_ja_tem(tmp_path):
    """macOS 12.7.6 (o Mac do dono): sem aviso, sem Homebrew, e nada é baixado de novo se já está lá."""
    casa = tmp_path / ".cortes-virais"
    for prog in ("ffmpeg", "ffprobe", "deno"):
        _executavel(casa / "bin" / prog, "exit 0")
    _executavel(casa / "bin" / "uv", 'echo "UV $*" >> "%s"' % (tmp_path / "uv.log"))
    _executavel(casa / "venv" / "bin" / "python", "exit 0")
    r = _rodar_instalador(tmp_path, _falsos(tmp_path, "12.7.6"), "\n")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Atenção" not in r.stdout and "Tudo pronto" in r.stdout
    assert "BREW-CHAMADO" not in r.stdout and "CURL-CHAMADO" not in r.stdout
    log = (tmp_path / "uv.log").read_text(encoding="utf-8")
    assert "pip install --python" in log and "python install" not in log
    assert (casa / "config.toml").exists()


def test_instalar_nao_usa_homebrew_e_fixa_opencv_para_macos_12():
    texto = (RAIZ / "instalar.command").read_text(encoding="utf-8")
    assert "brew install" not in texto
    for url in ("astral-sh/uv/releases", "evermeet.cx/ffmpeg/getrelease", "denoland/deno/releases"):
        assert url in texto
    assert '"opencv-python-headless>=4.10,<4.11"' in (RAIZ / "pyproject.toml").read_text(encoding="utf-8")


def test_abrir_poe_os_programas_baixados_no_path():
    texto = (RAIZ / "Abrir Cortes Virais.command").read_text(encoding="utf-8")
    assert 'export PATH="$CASA/bin:' in texto


def test_instalar_download_que_falha_para_com_mensagem_amigavel(tmp_path):
    """Sem internet no macOS 12: o instalador para no primeiro download e explica, sem seguir adiante."""
    falsos = _falsos(tmp_path, "12.7.6")
    _executavel(falsos / "sleep", "exit 0")  # não espera entre as tentativas
    r = _rodar_instalador(tmp_path, falsos, "\n")
    assert "Não consegui baixar" in r.stdout and "parou por causa de um erro" in r.stdout
    assert r.stdout.count("CURL-CHAMADO") == 3  # três tentativas e desiste
    assert "Tudo pronto" not in r.stdout


def test_instalar_fixa_versoes_conferidas_para_macos_12():
    texto = (RAIZ / "instalar.command").read_text(encoding="utf-8")
    assert 'VERSAO_UV="0.14.0"' in texto and 'VERSAO_DENO="v2.9.10"' in texto
    assert "releases/latest" not in texto
    assert '"$BIN/ffprobe" -version' in texto
    assert "--reinstall-package cortes-virais" in texto


def test_deno_que_nao_abre_nao_para_a_instalacao():
    texto = (RAIZ / "instalar.command").read_text(encoding="utf-8")
    assert "Pulando o deno" in texto and "o YouTube não vai baixar" in texto
    assert 'O deno baixado não abriu neste Mac."; false; }' not in texto
