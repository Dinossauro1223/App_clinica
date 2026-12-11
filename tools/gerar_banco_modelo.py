"""Compatibilidade: gerador do banco-modelo no caminho histórico."""
from pathlib import Path
import runpy
import sys

RAIZ_REPOSITORIO = Path(__file__).resolve().parent.parent
if str(RAIZ_REPOSITORIO) not in sys.path:
    sys.path.insert(0, str(RAIZ_REPOSITORIO))

IMPLEMENTACAO = RAIZ_REPOSITORIO / "tools" / "build" / "gerar_banco_modelo.py"

# Preserva a API importável pelo caminho antigo.
from tools.build.gerar_banco_modelo import *  # noqa: F401,F403,E402
from tools.build.gerar_banco_modelo import main_cli  # noqa: E402


if __name__ == "__main__":
    runpy.run_path(str(IMPLEMENTACAO), run_name="__main__")
