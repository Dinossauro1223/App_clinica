"""Contratos de compatibilidade do gerador do banco-modelo organizado."""
import importlib
from pathlib import Path
import unittest

RAIZ = Path(__file__).resolve().parents[1]


class TestGeradorBancoModeloOrganizado(unittest.TestCase):
    def test_implementacao_resolve_raiz_do_repositorio(self):
        caminho = RAIZ / "tools" / "build" / "gerar_banco_modelo.py"
        texto = caminho.read_text(encoding="utf-8")
        self.assertIn('Path(__file__).resolve().parents[2]', texto)
        self.assertIn('def gerar(', texto)
        self.assertIn('def main_cli(', texto)

    def test_wrapper_preserva_import_e_execucao_historica(self):
        caminho = RAIZ / "tools" / "gerar_banco_modelo.py"
        texto = caminho.read_text(encoding="utf-8")
        self.assertIn('"build" / "gerar_banco_modelo.py"', texto)
        self.assertIn('from tools.build.gerar_banco_modelo import', texto)
        self.assertIn('runpy.run_path', texto)

    def test_api_historica_continua_importavel(self):
        legado = importlib.import_module("tools.gerar_banco_modelo")
        novo = importlib.import_module("tools.build.gerar_banco_modelo")
        self.assertIs(legado.gerar, novo.gerar)
        self.assertIs(legado.main_cli, novo.main_cli)
        self.assertIs(legado.ErroModelo, novo.ErroModelo)


if __name__ == "__main__":
    unittest.main()
