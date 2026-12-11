"""Compatibilidade: gerador da identidade visual no caminho histórico."""
from pathlib import Path
import sys

RAIZ_REPOSITORIO = Path(__file__).resolve().parents[1]
if str(RAIZ_REPOSITORIO) not in sys.path:
    sys.path.insert(0, str(RAIZ_REPOSITORIO))

# Reexporta a API pública para manter compatibilidade com imports existentes.
from tools.build.gerar_identidade_visual import *  # noqa: F401,F403,E402
from tools.build.gerar_identidade_visual import main  # noqa: E402


if __name__ == "__main__":
    main()
