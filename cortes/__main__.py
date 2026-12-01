"""`python -m cortes`: sobe a página local em http://127.0.0.1:8765 e abre o navegador."""
from __future__ import annotations

import os
import threading
import webbrowser

import uvicorn

from cortes.web.app import criar_app

HOST, PORTA = "127.0.0.1", 8765


def main() -> None:
    endereco = "http://%s:%d" % (HOST, PORTA)
    print("Cortes Virais aberto em %s  (feche esta janela ou aperte Ctrl+C para parar)" % endereco)
    if os.environ.get("CORTES_NO_BROWSER") != "1":
        threading.Timer(1.0, webbrowser.open, args=(endereco,)).start()
    uvicorn.run(criar_app(), host=HOST, port=PORTA, log_level="warning")


if __name__ == "__main__":
    main()
