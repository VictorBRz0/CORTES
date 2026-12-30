#!/bin/bash
# Instalador do Cortes Virais para Mac. Pode rodar de novo sem medo: ele só completa o que falta.
# Não usa Homebrew e não pede senha (só no Apple Silicon sem Rosetta): baixa versões prontas a partir do macOS 12.
cd "$(dirname "$0")" || exit 1
PASTA_REPO="$(pwd)"
set -e
TEMP=""
trap 'rm -rf "${TEMP:-/nonexistent}"; echo; echo "============================================================"; echo "A instalação parou por causa de um erro (veja as últimas linhas acima)."; echo "Você pode dar duplo clique em instalar.command de novo: ele continua de onde parou."; echo "Se o erro se repetir, mande uma foto desta janela para quem te ajuda."; echo "============================================================"; read -r -p "Aperte Enter para fechar." _' ERR

CASA="$HOME/.cortes-virais"
BIN="$CASA/bin"
VENV="$CASA/venv"
CONFIG="$CASA/config.toml"
mkdir -p "$BIN"
# Versões fixas, conferidas para rodar no macOS 12 (Intel): uv precisa do 10.12+, deno do 12.0+
VERSAO_UV="0.14.0"
VERSAO_DENO="v2.9.10"

echo "=== Instalando o Cortes Virais ==="
echo

# 0. Versão do macOS: o deno (motor de JavaScript que o YouTube exige) precisa do macOS 12 ou mais novo
VERSAO_MAC="$(sw_vers -productVersion 2>/dev/null || echo 0)"
MAIOR_MAC="${VERSAO_MAC%%.*}"
if [ "${MAIOR_MAC:-0}" -lt 12 ] 2>/dev/null; then
  echo "Atenção: este Mac está com o macOS $VERSAO_MAC. O Cortes Virais precisa do macOS 12 (Monterey) ou mais novo."
  echo "Nesta versão, baixar vídeos do YouTube não vai funcionar."
  read -r -p "Quer continuar mesmo assim? (s/N) " RESPOSTA
  case "$RESPOSTA" in
    [sSyY]*) echo "Ok, continuando." ;;
    *) trap - ERR
       echo "Instalação cancelada. Veja no LEIA-ME.md o que fazer em Macs mais antigos."
       read -r -p "Aperte Enter para fechar." _
       exit 0 ;;
  esac
fi

case "$(uname -m)" in
  arm64) ARQ="aarch64" ;;
  *)     ARQ="x86_64" ;;
esac

baixar() {  # baixar <url> <arquivo>: tenta 3 vezes antes de desistir
  for _ in 1 2 3; do
    if curl -fsSL --retry 2 -o "$2" "$1"; then return 0; fi
    sleep 3
  done
  echo "Não consegui baixar $1. Confira a internet e rode o instalador de novo."
  return 1
}

TEMP="$(mktemp -d)"

# 1. uv: instala o Python 3.12 só para o Cortes Virais, sem mexer no resto do Mac
if [ -x "$BIN/uv" ] && "$BIN/uv" --version >/dev/null 2>&1; then
  echo "[1/6] O instalador de Python (uv) já está aqui."
else
  echo "[1/6] Baixando o instalador de Python (uv)…"
  baixar "https://github.com/astral-sh/uv/releases/download/$VERSAO_UV/uv-$ARQ-apple-darwin.tar.gz" "$TEMP/uv.tar.gz"
  tar -xzf "$TEMP/uv.tar.gz" -C "$TEMP"
  cp "$TEMP/uv-$ARQ-apple-darwin/uv" "$BIN/uv"
  chmod +x "$BIN/uv"
  "$BIN/uv" --version >/dev/null
fi

# 2. ffmpeg e ffprobe (montam e conferem os vídeos)
if [ -x "$BIN/ffmpeg" ] && [ -x "$BIN/ffprobe" ] && "$BIN/ffmpeg" -version >/dev/null 2>&1 \
   && "$BIN/ffprobe" -version >/dev/null 2>&1; then
  echo "[2/6] O ffmpeg já está aqui."
else
  echo "[2/6] Baixando o ffmpeg (programa que monta os vídeos)…"
  if [ "$ARQ" = "aarch64" ] && ! /usr/bin/arch -x86_64 /usr/bin/true >/dev/null 2>&1; then
    echo "      Este Mac é Apple Silicon e o ffmpeg pronto é feito para Intel: ele precisa do Rosetta."
    echo "      Vou instalar o Rosetta (a Apple pode pedir a senha do Mac; ao digitar, nada aparece na tela)."
    /usr/sbin/softwareupdate --install-rosetta --agree-to-license
  fi
  for PROG in ffmpeg ffprobe; do
    baixar "https://evermeet.cx/ffmpeg/getrelease/$PROG/zip" "$TEMP/$PROG.zip"
    unzip -o -q "$TEMP/$PROG.zip" -d "$TEMP"
    cp "$TEMP/$PROG" "$BIN/$PROG"
    chmod +x "$BIN/$PROG"
  done
  "$BIN/ffmpeg" -version >/dev/null && "$BIN/ffprobe" -version >/dev/null \
    || { echo "O ffmpeg baixado não abriu neste Mac."; false; }
fi

# 3. deno (o YouTube exige um motor de JavaScript para liberar o download)
if [ -x "$BIN/deno" ] && "$BIN/deno" --version >/dev/null 2>&1; then
  echo "[3/6] O deno já está aqui."
elif [ "${MAIOR_MAC:-0}" -lt 12 ] 2>/dev/null; then
  echo "[3/6] Pulando o deno: ele não abre nesta versão do macOS (o YouTube não vai baixar)."
else
  echo "[3/6] Baixando o deno (necessário para baixar do YouTube)…"
  baixar "https://github.com/denoland/deno/releases/download/$VERSAO_DENO/deno-$ARQ-apple-darwin.zip" "$TEMP/deno.zip"
  unzip -o -q "$TEMP/deno.zip" -d "$TEMP"
  cp "$TEMP/deno" "$BIN/deno"
  chmod +x "$BIN/deno"
  if ! "$BIN/deno" --version >/dev/null 2>&1; then
    rm -f "$BIN/deno"
    echo "      Atenção: o deno baixado não abriu neste Mac. O resto funciona, mas o YouTube não vai baixar."
  fi
fi
rm -rf "$TEMP"

# 4. Python 3.12 e o programa
echo "[4/6] Preparando o programa (pode levar alguns minutos na primeira vez)…"
export UV_PYTHON_INSTALL_DIR="$CASA/python"
# Refaz o ambiente se ele não roda, não é Python 3.12 ou veio do instalador antigo (Python do Homebrew)
if ! { [ -x "$VENV/bin/python" ] && "$VENV/bin/python" -c "import sys; assert sys.version_info[:2] == (3, 12); assert sys.base_prefix.startswith(sys.argv[1])" "$CASA/python" >/dev/null 2>&1; }; then
  rm -rf "$VENV"
  "$BIN/uv" python install 3.12
  "$BIN/uv" venv --python 3.12 "$VENV"
fi
"$BIN/uv" pip install --python "$VENV/bin/python" --quiet --upgrade --reinstall-package cortes-virais "$PASTA_REPO"

# 5. Fonte e modelo de rosto
echo "[5/6] Baixando a fonte dos títulos e o modelo que acha o rosto do streamer…"
"$VENV/bin/python" -c "from cortes.render.recursos import garantir_recursos; garantir_recursos()"

# 6. Arquivo de chaves
echo "[6/6] Arquivo de chaves…"
if [ ! -f "$CONFIG" ]; then
  cp "$PASTA_REPO/config.exemplo.toml" "$CONFIG"
  echo
  echo "Vou abrir o arquivo de chaves. Cole sua chave do Groq e sua chave da Anthropic"
  echo "entre as aspas, salve (Cmd+S) e feche. O LEIA-ME.md explica onde pegar as chaves."
  open -e "$CONFIG" || true
else
  echo "      Você já tem o arquivo de chaves: $CONFIG (não mexi nele)."
fi

trap - ERR
echo
echo "============================================================"
echo "Tudo pronto! Agora é só dar duplo clique em \"Abrir Cortes Virais.command\"."
echo "============================================================"
read -r -p "Aperte Enter para fechar." _
