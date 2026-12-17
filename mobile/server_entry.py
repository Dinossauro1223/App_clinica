"""Ponto de entrada do executável independente do servidor NutriLab."""
import json
import os
from pathlib import Path
import sys


def _carregar_identidade_do_pacote():
    """Usa o manifesto ao lado do EXE quando o servidor roda sem o desktop."""
    manifesto = Path(sys.executable).resolve().parent / "manifest.json"
    if not manifesto.is_file():
        return
    try:
        dados = json.loads(manifesto.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return
    if dados.get("service") != "nutrilab.operational":
        return
    versao = dados.get("server_version")
    build = dados.get("server_build")
    if isinstance(versao, str) and versao:
        os.environ.setdefault("NUTRILAB_SERVER_VERSION", versao)
    if isinstance(build, str) and build:
        os.environ.setdefault("NUTRILAB_SERVER_BUILD", build)


_carregar_identidade_do_pacote()

from mobile.servidor import main


if __name__ == "__main__":
    main()
