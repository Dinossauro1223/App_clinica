"""Contratos para o utilitário de distribuição APK reorganizado."""
from pathlib import Path
import unittest

RAIZ = Path(__file__).resolve().parents[1]


class TestUtilitarioApk(unittest.TestCase):
    def test_implementacao_fica_em_tools_mobile(self):
        implementacao = RAIZ / "tools" / "mobile" / "servir_apk.py"
        self.assertTrue(implementacao.is_file())
        texto = implementacao.read_text(encoding="utf-8")
        self.assertIn('"mobile", "apk", "saida"', texto)

    def test_caminho_antigo_encaminha_para_implementacao(self):
        wrapper = RAIZ / "mobile" / "apk" / "servir_apk.py"
        texto = wrapper.read_text(encoding="utf-8")
        self.assertIn('"tools" / "mobile" / "servir_apk.py"', texto)
        self.assertIn('runpy.run_path', texto)


if __name__ == "__main__":
    unittest.main()
