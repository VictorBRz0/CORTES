#!/bin/bash
# Abre o Cortes Virais: sobe o programa e abre a página no navegador.
cd "$(dirname "$0")" || exit 1
set -e
trap 'echo; echo "O Cortes Virais não conseguiu abrir (veja a mensagem acima)."; echo "Se for a primeira vez, dê duplo clique em instalar.command antes."; read -r -p "Aperte Enter para fechar." _' ERR

CASA="$HOME/.cortes-virais"
VENV="$CASA/venv"
CONFIG="$CASA/config.toml"

if [ ! -x "$VENV/bin/python" ]; then
  echo "O programa ainda não foi instalado. Dê duplo clique em instalar.command primeiro."
  false
fi

if [ ! -f "$CONFIG" ] || grep -q "COLE_AQUI" "$CONFIG"; then
  [ -f "$CONFIG" ] || cp "$(pwd)/config.exemplo.toml" "$CONFIG"
  echo "Falta colar suas chaves no arquivo de configuração."
  echo "Vou abrir o arquivo: cole a chave do Groq e a da Anthropic entre as aspas,"
  echo "salve (Cmd+S), feche, e depois dê duplo clique aqui de novo."
  open -e "$CONFIG" || true
  trap - ERR
  read -r -p "Aperte Enter para fechar." _
  exit 0
fi

# shellcheck disable=SC1091
source "$VENV/bin/activate"
# Garante que o ffmpeg do Homebrew seja encontrado (Mac Intel: /usr/local; Apple Silicon: /opt/homebrew)
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
# Daqui em diante, parar com Ctrl+C ou fechar a janela é o jeito normal de sair: não é erro.
trap - ERR
set +e
trap 'echo; echo "Cortes Virais encerrado."' EXIT
python -m cortes
