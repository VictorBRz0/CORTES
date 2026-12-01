#!/bin/bash
# Instalador do Cortes Virais para Mac. Pode rodar de novo sem medo: ele só completa o que falta.
cd "$(dirname "$0")" || exit 1
PASTA_REPO="$(pwd)"
set -e
trap 'echo; echo "============================================================"; echo "A instalação parou por causa de um erro (veja as últimas linhas acima)."; echo "Você pode dar duplo clique em instalar.command de novo: ele continua de onde parou."; echo "Se o erro se repetir, mande uma foto desta janela para quem te ajuda."; echo "============================================================"; read -r -p "Aperte Enter para fechar." _' ERR

CASA="$HOME/.cortes-virais"
VENV="$CASA/venv"
CONFIG="$CASA/config.toml"

echo "=== Instalando o Cortes Virais ==="
echo

# 0. Versão do macOS: abaixo do 13 o Homebrew não tem pacotes prontos e precisa compilar
VERSAO_MAC="$(sw_vers -productVersion 2>/dev/null || echo 0)"
MAIOR_MAC="${VERSAO_MAC%%.*}"
if [ "${MAIOR_MAC:-0}" -lt 13 ] 2>/dev/null; then
  echo "Atenção: este Mac está com o macOS $VERSAO_MAC. O recomendado é o macOS 13 (Ventura) ou mais novo."
  echo "Em versões mais antigas, o Homebrew e o opencv podem precisar ser compilados no seu Mac:"
  echo "isso pode levar horas ou até falhar."
  read -r -p "Quer continuar mesmo assim? (s/N) " RESPOSTA
  case "$RESPOSTA" in
    [sSyY]*) echo "Ok, continuando." ;;
    *) trap - ERR
       echo "Instalação cancelada. Veja no LEIA-ME.md o que fazer em Macs mais antigos."
       read -r -p "Aperte Enter para fechar." _
       exit 0 ;;
  esac
fi

# 1. Homebrew (gerenciador de programas do Mac; funciona em Mac Intel e Apple Silicon)
if ! command -v brew >/dev/null 2>&1; then
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
    if [ -x "$b" ]; then eval "$("$b" shellenv)"; break; fi
  done
fi
if ! command -v brew >/dev/null 2>&1; then
  echo "[1/5] Vou instalar o Homebrew, um instalador de programas para o Mac."
  echo "      Ele pode pedir a senha do seu Mac (ao digitar, nada aparece na tela; é normal)"
  echo "      e pode demorar vários minutos. Aguarde."
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
    if [ -x "$b" ]; then eval "$("$b" shellenv)"; break; fi
  done
else
  echo "[1/5] Homebrew já está instalado."
fi
eval "$(brew shellenv)"

# 2. ffmpeg, deno (o YouTube exige um motor de JavaScript para baixar) e Python 3.12
echo "[2/5] Instalando ffmpeg, deno e Python 3.12 (se já estiverem instalados, é rápido)…"
brew install ffmpeg deno python@3.12
PYTHON="$(brew --prefix python@3.12)/bin/python3.12"
[ -x "$PYTHON" ] || { echo "Não achei o Python 3.12 em $PYTHON"; false; }

# 3. Ambiente do programa
echo "[3/5] Preparando o programa (pode levar alguns minutos na primeira vez)…"
mkdir -p "$CASA"
if [ ! -x "$VENV/bin/python" ]; then
  "$PYTHON" -m venv "$VENV"
fi
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet --upgrade "$PASTA_REPO"

# 4. Fonte e modelo de rosto
echo "[4/5] Baixando a fonte dos títulos e o modelo que acha o rosto do streamer…"
"$VENV/bin/python" -c "from cortes.render.recursos import garantir_recursos; garantir_recursos()"

# 5. Arquivo de chaves
echo "[5/5] Arquivo de chaves…"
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
