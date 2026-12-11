"""Compatibilidade: implementação organizada em tools.diagnostics."""
from pathlib import Path
import sys

RAIZ_REPOSITORIO = Path(__file__).resolve().parents[1]
if str(RAIZ_REPOSITORIO) not in sys.path:
    sys.path.insert(0, str(RAIZ_REPOSITORIO))

from tools.diagnostics import prever_graficos as _impl  # noqa: E402
from tools.diagnostics.prever_graficos import *  # noqa: F401,F403,E402
from tools.diagnostics.prever_graficos import main as _main  # noqa: E402

__doc__ = _impl.__doc__

if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
