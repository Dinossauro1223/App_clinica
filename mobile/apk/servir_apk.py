"""Compatibilidade: mantém o comando antigo mobile/apk/servir_apk.py.

A implementação foi centralizada em tools/mobile/servir_apk.py.
"""
from pathlib import Path
import runpy

IMPLEMENTACAO = Path(__file__).resolve().parents[2] / "tools" / "mobile" / "servir_apk.py"
runpy.run_path(str(IMPLEMENTACAO), run_name="__main__")
