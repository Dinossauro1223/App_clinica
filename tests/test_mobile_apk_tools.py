"""Contratos para o utilitário de distribuição APK reorganizado."""
from pathlib import Path
import unittest

RAIZ = Path(__file__).resolve().parents[1]


class TestUtilitarioApk(unittest.TestCase):
    def test_versao_android_canonica_e_compatibilidade_legada(self):
        canonica = (RAIZ / "mobile" / "android" / "version.properties").read_text(encoding="utf-8")
        legada = (RAIZ / "mobile" / "version.properties").read_text(encoding="utf-8")
        self.assertEqual(canonica, legada)
        propriedades = dict(
            linha.split("=", 1) for linha in canonica.splitlines()
            if linha.strip() and "=" in linha
        )
        self.assertEqual(propriedades["versionName"], "1.0.6")
        self.assertEqual(int(propriedades["versionCode"]), 30000005)

    def test_escalas_e_imagens_de_orientacao_sao_embutidas_no_apk(self):
        java = (RAIZ / "mobile" / "android" / "app" / "src" / "br" / "nutrilab" / "mobile" / "MainActivity.java").read_text(encoding="utf-8")
        bat = (RAIZ / "scripts" / "build" / "mobile" / "Gerar_APK.bat").read_text(encoding="utf-8")
        builder = (RAIZ / "tools" / "mobile" / "build_apk_ci.py").read_text(encoding="utf-8")
        arquivos = (
            "diluicao.svg",
            "frutas.svg",
            "etapa-1-agua.png",
            "etapa-2-adicionar-suplemento.png",
            "etapa-3-misturar.png",
        )
        for nome in arquivos:
            self.assertIn(nome, java)
            self.assertIn(nome, bat)
            self.assertIn(nome, builder)
        self.assertIn("if (caminho != null)", java)
        self.assertNotIn("if (offlineMode && caminho != null)", java)
        self.assertIn("ORIENTACOES =", builder)
        self.assertIn("validar_apk", builder)
        self.assertIn('if defined JAVA_HOME (', bat)
        self.assertIn('findstr /r /c:"^javac 17\\."', bat)
        self.assertIn('if not errorlevel 1 exit /b 0', bat)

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




class TestIpLanOrganizado(unittest.TestCase):
    def test_implementacao_fica_em_tools_mobile(self):
        implementacao = RAIZ / "tools" / "mobile" / "ip_lan.py"
        self.assertTrue(implementacao.is_file())
        texto = implementacao.read_text(encoding="utf-8")
        self.assertIn("def obter_ip_lan", texto)

    def test_caminho_antigo_continua_compativel_com_bat(self):
        wrapper = RAIZ / "mobile" / "apk" / "ip_lan.py"
        texto = wrapper.read_text(encoding="utf-8")
        self.assertIn('"tools" / "mobile" / "ip_lan.py"', texto)
        self.assertIn("runpy.run_path", texto)


if __name__ == "__main__":
    unittest.main()
