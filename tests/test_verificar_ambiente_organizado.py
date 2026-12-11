"""Contratos da organização do verificador de ambiente."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import verificar_ambiente as compat
from tools.quality import verificar_ambiente as canonico


RAIZ = Path(__file__).resolve().parents[1]


class TestVerificadorAmbienteOrganizado(unittest.TestCase):
    def test_caminho_antigo_reexporta_api_canonica(self):
        self.assertIs(compat.verificar, canonico.verificar)
        self.assertIs(compat.formatar, canonico.formatar)
        self.assertIs(compat.Relatorio, canonico.Relatorio)
        self.assertIs(compat._saida_tolerante, canonico._saida_tolerante)
        self.assertEqual(compat.__doc__, canonico.__doc__)

    def test_requirements_padrao_continua_na_raiz_do_repositorio(self):
        caminhos = []
        instalado = lambda nome: "2.8.9" if nome == "fpdf2" else None
        with mock.patch.object(
            canonico, "ler_requirements",
            side_effect=lambda caminho: caminhos.append(Path(caminho)) or {"fpdf2": "2.8.9"},
        ):
            relatorio = canonico.verificar(
                versao_python=(3, 12, 3),
                instalada=instalado,
                fuso=lambda: (True, "fuso de teste disponível"),
                tkinter_ok=lambda: True,
            )
        self.assertTrue(relatorio.ok, relatorio.erros)
        self.assertEqual(len(caminhos), 1)
        self.assertEqual(caminhos[0].resolve(), RAIZ / "requirements.txt")

    def test_ambos_os_pontos_de_entrada_cli_funcionam_fora_da_raiz(self):
        entradas = (
            RAIZ / "tools" / "verificar_ambiente.py",
            RAIZ / "tools" / "quality" / "verificar_ambiente.py",
        )
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            for entrada in entradas:
                with self.subTest(entrada=entrada):
                    resultado = subprocess.run(
                        [sys.executable, str(entrada), "--help"],
                        cwd=pasta,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=20,
                        check=False,
                    )
                    self.assertEqual(resultado.returncode, 0, resultado.stderr)
                    self.assertIn("--requirements", resultado.stdout)
                    self.assertIn("--estrito", resultado.stdout)


if __name__ == "__main__":
    unittest.main()
