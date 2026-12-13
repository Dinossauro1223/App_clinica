"""Contratos de compatibilidade do build Android em tools/mobile."""
from pathlib import Path
import unittest

RAIZ = Path(__file__).resolve().parents[1]


class TestBuildAndroidOrganizado(unittest.TestCase):
    def test_implementacao_resolve_raiz_do_repositorio(self):
        caminho = RAIZ / "tools" / "mobile" / "build_apk_ci.py"
        texto = caminho.read_text(encoding="utf-8")
        self.assertIn('ROOT = Path(__file__).resolve().parents[2]', texto)
        self.assertIn('from tools.sync_mobile_assets import sincronizar', texto)
        self.assertIn('"mobile" / "android" / "app"', texto)

    def test_fontes_android_ficam_no_diretorio_canonico(self):
        app = RAIZ / "mobile" / "android" / "app"
        self.assertTrue((app / "AndroidManifest.xml").is_file())
        self.assertTrue((app / "src" / "br" / "nutrilab" / "mobile" / "MainActivity.java").is_file())
        self.assertFalse((RAIZ / "mobile" / "apk" / "app").exists())

    def test_caminho_historico_continua_ativo(self):
        wrapper = RAIZ / "tools" / "build_apk_ci.py"
        texto = wrapper.read_text(encoding="utf-8")
        self.assertIn('"mobile" / "build_apk_ci.py"', texto)
        self.assertIn('runpy.run_path', texto)


if __name__ == "__main__":
    unittest.main()
