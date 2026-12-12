"""Contratos da organização do verificador de pacote Windows."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools import verificar_pacote_windows as compat
from tools.quality import verificar_pacote_windows as canonico


RAIZ = Path(__file__).resolve().parents[1]


class TestVerificadorPacoteOrganizado(unittest.TestCase):
    def test_wrapper_reexporta_a_mesma_api(self):
        self.assertIs(compat.verificar_pacote, canonico.verificar_pacote)
        self.assertIs(compat.main, canonico.main)
        self.assertIs(compat.zipfile, canonico.zipfile)
        self.assertEqual(compat.__doc__, canonico.__doc__)

    def test_ambos_os_clis_validam_pacote_fora_da_raiz(self):
        entradas = (
            RAIZ / "tools" / "verificar_pacote_windows.py",
            RAIZ / "tools" / "quality" / "verificar_pacote_windows.py",
        )
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            diretorio = Path(pasta)
            pacote = diretorio / "nutrilab.zip"
            with zipfile.ZipFile(pacote, "w") as arquivo:
                arquivo.writestr("NutriLab.exe", b"exe")
                arquivo.writestr("_internal/modelo_banco/clinica.db", b"modelo")
                arquivo.writestr("_internal/mobile/static/index.html", b"html")
                arquivo.writestr("_internal/data/references/oms/oms_lms_pediatricos.csv", b"lms")
                arquivo.writestr("_internal/data/references/oms/oms_classificacoes_pediatricas.json", b"json")

            for entrada in entradas:
                with self.subTest(entrada=entrada):
                    resultado = subprocess.run(
                        [sys.executable, str(entrada), str(pacote)],
                        cwd=diretorio,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=20,
                        check=False,
                    )
                    self.assertEqual(resultado.returncode, 0, resultado.stderr)
                    self.assertIn("OK: ZIP", resultado.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
