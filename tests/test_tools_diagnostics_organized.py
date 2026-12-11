"""Contratos de compatibilidade dos utilitários movidos para tools.diagnostics."""
import importlib
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
MODULOS = (
    "diagnostico_banco",
    "capturar_graficos_tk",
    "medir_desempenho_graficos",
    "prever_graficos",
)


class TestFerramentasDiagnosticsOrganizadas(unittest.TestCase):
    def test_implementacoes_estao_no_pacote_diagnostics(self):
        pasta = RAIZ / "tools" / "diagnostics"
        self.assertTrue((pasta / "__init__.py").is_file())
        for nome in MODULOS:
            with self.subTest(modulo=nome):
                self.assertTrue((pasta / f"{nome}.py").is_file())

    def test_caminhos_historicos_reexportam_a_implementacao(self):
        for nome in MODULOS:
            with self.subTest(modulo=nome):
                novo = importlib.import_module(f"tools.diagnostics.{nome}")
                antigo = importlib.import_module(f"tools.{nome}")
                self.assertIs(antigo.main, novo.main)
                self.assertEqual(antigo.__doc__, novo.__doc__)

    def test_api_publica_do_diagnostico_sqlite_permanece_identica(self):
        novo = importlib.import_module("tools.diagnostics.diagnostico_banco")
        antigo = importlib.import_module("tools.diagnostico_banco")
        for nome in ("procurar_bancos", "inspecionar", "detectar_divisao", "formatar"):
            with self.subTest(funcao=nome):
                self.assertIs(getattr(antigo, nome), getattr(novo, nome))


if __name__ == "__main__":
    unittest.main()
