"""Reinstala FontTools sem extensões Cython para evitar falha de DLL no Windows.

O pacote wheel padrão inclui módulos .pyd opcionais. Em instalações PyInstaller
sob caminhos longos, o Windows pode rejeitar a carga de bezierTools com
ERROR_FILENAME_EXCED_RANGE mesmo quando o restante do pacote está acessível.
FontTools oferece implementação Python equivalente; somente operações de curvas
tipográficas podem ficar um pouco mais lentas.
"""
from __future__ import annotations

import importlib
import importlib.metadata
from importlib.machinery import EXTENSION_SUFFIXES
import os
from pathlib import Path
import subprocess
import sys

VERSAO_FONTTOOLS = "4.68.0"


def _fonttools_puro_instalado() -> bool:
    """Evita reinstalações quando o ambiente já está corrigido."""
    try:
        versao = importlib.metadata.version("fonttools")
        pacote = importlib.import_module("fontTools")
        pasta_misc = Path(pacote.__file__).resolve().parent / "misc"
        modulo_python = pasta_misc / "bezierTools.py"
    except (importlib.metadata.PackageNotFoundError, ImportError, AttributeError, OSError):
        return False
    extensoes_nativas = [pasta_misc / ("bezierTools" + sufixo) for sufixo in EXTENSION_SUFFIXES]
    return versao == VERSAO_FONTTOOLS and modulo_python.is_file() and not any(p.is_file() for p in extensoes_nativas)


def configurar() -> Path:
    """Instala o sdist sem extensões nativas e valida FPDF + bezierTools."""
    if not _fonttools_puro_instalado():
        ambiente = os.environ.copy()
        ambiente["FONTTOOLS_WITH_CYTHON"] = "0"
        comando = [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--force-reinstall",
            "--no-binary=fonttools",
            f"fonttools=={VERSAO_FONTTOOLS}",
        ]
        subprocess.run(comando, check=True, env=ambiente)

    importlib.invalidate_caches()
    modulo = importlib.import_module("fontTools.misc.bezierTools")
    caminho = Path(modulo.__file__).resolve()
    if any(str(caminho).lower().endswith(sufixo.lower()) for sufixo in EXTENSION_SUFFIXES):
        raise RuntimeError(
            "FontTools ainda está usando bezierTools compilado (.pyd). "
            "O build do NutriLab foi interrompido para evitar a falha de DLL no Windows."
        )
    if caminho.suffix.lower() != ".py":
        raise RuntimeError(f"Implementação Python de bezierTools não encontrada: {caminho}")

    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.add_page()
    pdf.set_font("Helvetica", size=10)
    pdf.cell(30, 8, "NutriLab")
    print(f"[OK] FontTools {VERSAO_FONTTOOLS} em Python puro: {caminho}")
    print("[OK] fpdf2 importado e PDF de teste criado.")
    return caminho


if __name__ == "__main__":
    configurar()
