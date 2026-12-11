"""Compatibilidade para workflows e comandos que usam tools/build_apk_ci.py."""
from pathlib import Path
import runpy

IMPLEMENTACAO = Path(__file__).resolve().parent / "mobile" / "build_apk_ci.py"
runpy.run_path(str(IMPLEMENTACAO), run_name="__main__")
