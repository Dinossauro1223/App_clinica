"""Contratos do movimento do conferidor de equações para tools.data."""
import subprocess
import sys
import unittest
from importlib import import_module
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


class TestConferidorEquacoesOrganizado(unittest.TestCase):
    def test_implementacao_canonica_e_wrapper_historico_existem(self):
        self.assertTrue((RAIZ / "tools" / "data" / "__init__.py").is_file())
        self.assertTrue((RAIZ / "tools" / "data" / "conferir_equacoes_planilha.py").is_file())
        self.assertTrue((RAIZ / "tools" / "conferir_equacoes_planilha.py").is_file())

    def test_wrapper_reexporta_api_publica_e_delega_atributos_privados(self):
        antigo = import_module("tools.conferir_equacoes_planilha")
        novo = import_module("tools.data.conferir_equacoes_planilha")
        for nome in (
            "ABA_PADRAO", "PESO_REFERENCIA", "ESTATURA_REFERENCIA", "AMPUTADO_REFERENCIA",
            "LINHAS", "Item", "ErroConferencia", "conferir", "carregar_aba", "formatar",
            "formatar_markdown", "main",
        ):
            with self.subTest(nome=nome):
                self.assertIs(getattr(antigo, nome), getattr(novo, nome))
        self.assertIs(antigo._iguais, novo._iguais)
        self.assertEqual(antigo.__doc__, novo.__doc__)

    def test_comando_historico_e_comando_canonico_exibem_ajuda(self):
        comandos = (
            RAIZ / "tools" / "conferir_equacoes_planilha.py",
            RAIZ / "tools" / "data" / "conferir_equacoes_planilha.py",
        )
        for script in comandos:
            with self.subTest(script=script):
                resultado = subprocess.run(
                    [sys.executable, str(script), "--help"],
                    cwd=RAIZ,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                self.assertEqual(resultado.returncode, 0, resultado.stderr)
                self.assertIn("planilha", resultado.stdout.lower())


if __name__ == "__main__":
    unittest.main()
