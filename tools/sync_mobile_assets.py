"""Compatibilidade: sincronizador de assets mobile no caminho histórico."""
from tools.mobile.sync_mobile_assets import *  # noqa: F401,F403
from tools.mobile.sync_mobile_assets import main

if __name__ == "__main__":
    raise SystemExit(main())
