"""Wrapper legado para manter imports e chamadas antigas a mobile/apk/ip_lan.py."""
from pathlib import Path
import runpy

IMPLEMENTACAO = Path(__file__).resolve().parents[2] / "tools" / "mobile" / "ip_lan.py"
runpy.run_path(str(IMPLEMENTACAO), run_name="__main__")
