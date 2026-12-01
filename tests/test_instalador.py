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


def test_instalar_avisa_macos_antigo_e_pode_cancelar(tmp_path):
    falsos = tmp_path / "bin"
    _executavel(falsos / "sw_vers", 'echo "12.7.4"')
    _executavel(falsos / "brew", 'echo "BREW-CHAMADO"; exit 1')
    r = subprocess.run(["bash", str(RAIZ / "instalar.command")], input="n\n\n", capture_output=True, text=True,
                       env=dict(os.environ, HOME=str(tmp_path), PATH="%s:%s" % (falsos, os.environ["PATH"])),
                       timeout=30)
    assert r.returncode == 0
    assert "macOS 12.7.4" in r.stdout and "macOS 13" in r.stdout and "cancelada" in r.stdout
    assert "BREW-CHAMADO" not in r.stdout and "parou por causa de um erro" not in r.stdout


def test_instalar_instala_deno():
    texto = (RAIZ / "instalar.command").read_text(encoding="utf-8")
    assert "brew install ffmpeg deno python@3.12" in texto
