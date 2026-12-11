"""Compatibilidade: sincronizador de assets mobile no caminho histórico."""
from pathlib import Path
import sys

# Ao executar este arquivo diretamente, Python coloca tools/ em sys.path,
# não a raiz do repositório. Incluí-la permite importar o pacote tools.
RAIZ_REPOSITORIO = Path(__file__).resolve().parents[1]
if str(RAIZ_REPOSITORIO) not in sys.path:
    sys.path.insert(0, str(RAIZ_REPOSITORIO))

from tools.mobile.sync_mobile_assets import *  # noqa: F401,F403,E402
from tools.mobile.sync_mobile_assets import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
