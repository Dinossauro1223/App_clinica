"""Testes específicos do contrato de bootstrap do launcher."""
from pathlib import Path
import unittest

RAIZ = Path(__file__).resolve().parent.parent


class TestLauncherBootstrap(unittest.TestCase):
    def setUp(self):
        self.launcher = (RAIZ / "Gerar_e_Abrir_NutriLab.bat").read_text(encoding="utf-8")

    def test_fluxo_python_existente_precede_download(self):
        texto = self.launcher.lower()
        self.assertLess(texto.index("where py"), texto.index("python.org"))
        self.assertIn("py -3.12", texto)
        self.assertIn("python -c", texto)

    def test_instalador_python_tem_hash_fixado(self):
        texto = self.launcher
        self.assertIn("PYTHON_VERSION=3.12.10", texto)
        self.assertIn("python-%PYTHON_VERSION%-amd64.exe", texto)
        self.assertIn("PYTHON_SHA256=", texto)
        self.assertIn("Get-FileHash", texto)
        self.assertIn("TargetDir=\"%PYTHON_USER_DIR%\" ", texto)
        self.assertIn("%LOCALAPPDATA%\\Programs\\Python\\Python312", texto)

    def test_launcher_valida_python_recem_instalado_sem_depender_do_path_atual(self):
        texto = self.launcher
        self.assertIn('if exist "%PYTHON_USER_DIR%\\python.exe"', texto)
        self.assertIn('set "PY_CMD=\"%PYTHON_USER_DIR%\\python.exe\""', texto)
        self.assertIn('if not exist "%PYTHON_USER_DIR%\\python.exe" goto ERRO_PYTHON_INSTALL', texto)
        self.assertIn('call %PY_CMD% --version', texto)
        self.assertLess(texto.index('if exist "%PYTHON_USER_DIR%\\python.exe"'), texto.index("where py"))

    def test_saida_e_exatamente_a_pasta_solicitada(self):
        self.assertIn('set "SAIDA=%~dp0Executavel do programa"', self.launcher)
        chamada_instalador = 'call %PY_CMD% tools\\instalar_pacote_desktop.py --origem "dist\\NutriLab" --destino "%SAIDA%"'
        self.assertIn(chamada_instalador, self.launcher)
        self.assertNotIn('move /Y "dist\\NutriLab" "%SAIDA%"', self.launcher)
        self.assertIn('if not exist "%SAIDA%\\_internal\\python312.dll" goto ERRO_DLL_AUSENTE', self.launcher)

    def test_launcher_executa_testes_da_instalacao_segura(self):
        self.assertIn('if not exist "tools\\instalar_pacote_desktop.py" goto ERRO_FONTE', self.launcher)
        chamada_teste = 'call %PY_CMD% -m unittest discover -s tests -p "test_instalar_pacote_desktop.py" -v'
        self.assertIn(chamada_teste, self.launcher)
        self.assertIn('if errorlevel 1 goto ERRO_TESTES', self.launcher)


    def test_identidade_visual_e_gerada_antes_dos_testes_e_do_pyinstaller(self):
        texto = self.launcher
        normalizado = texto.replace(chr(92), "/")
        gerador = 'call %PY_CMD% tools/gerar_identidade_visual.py'
        self.assertIn(gerador, normalizado)
        self.assertIn('if not exist "tools/gerar_identidade_visual.py" goto ERRO_FONTE', normalizado)
        self.assertIn('if not exist "assets/branding/identidade/renderizados/folhas.json" goto ERRO_IDENTIDADE', normalizado)
        self.assertIn('if not exist "assets/branding/identidade/nutrilab_identidade.png" goto ERRO_IDENTIDADE', normalizado)
        self.assertIn('if not exist "assets/branding/identidade/nutrilab_icone.png" goto ERRO_IDENTIDADE', normalizado)
        self.assertIn('if not exist "assets/branding/identidade/nutrilab.ico" goto ERRO_IDENTIDADE', normalizado)
        sincronizador = 'call %PY_CMD% tools/sync_mobile_assets.py --write'
        self.assertIn(sincronizador, normalizado)
        self.assertLess(normalizado.index(sincronizador), normalizado.index(gerador))
        self.assertLess(normalizado.index(gerador), normalizado.index("call %PY_CMD% -m PyInstaller"))
        self.assertLess(normalizado.index(gerador), normalizado.index("test_svg_pipeline.py"))
        self.assertLess(normalizado.index("pip install -r requirements-build.txt"), normalizado.index(gerador))

    def test_compilacao_conjunta_gera_apk_antes_do_executavel(self):
        texto = self.launcher
        normalizado = texto.replace(chr(92), "/")
        chamada_apk = 'call "%RAIZ%scripts/build/mobile/Gerar_APK.bat" /integrado'
        self.assertIn(chamada_apk, normalizado)
        self.assertLess(normalizado.index(chamada_apk), normalizado.index("call %PY_CMD% -m PyInstaller"))
        self.assertIn('if errorlevel 1 goto ERRO_APK', texto)
        self.assertIn('"%SAIDA%/_internal/mobile/apk/saida/NutriLab-Mobile.apk"', normalizado)
        self.assertIn('copy /y "%APK%" "%DISTDIR%/NutriLab-Mobile.apk"', normalizado)
        self.assertIn('copy /y "%APK%" "%COMPARTILHAR%/NutriLab-Mobile.apk"', normalizado)
        self.assertIn('copy /y "%SERVER_ZIP%" "%COMPARTILHAR%/NutriLab-Servidor.zip"', normalizado)
        self.assertNotIn("Compress-Archive", texto)
        self.assertNotIn("Preparar_Compartilhamento_NutriLab.bat", texto)
        self.assertIn('if /I "%~1"=="/recompilar-sem-abrir" goto COMPILAR', texto)
        self.assertIn('if /I "%~1"=="/recompilar-sem-abrir" exit /b 0', texto)

    def test_launcher_define_versao_e_build_independentes_do_servidor(self):
        propriedades = (RAIZ / "mobile" / "server_version.properties").read_text(encoding="utf-8")
        valores = dict(
            linha.split("=", 1)
            for linha in propriedades.splitlines()
            if linha.strip() and not linha.lstrip().startswith("#") and "=" in linha
        )
        self.assertRegex(valores.get("version", ""), r"^\d+\.\d+\.\d+$")
        self.assertEqual(valores["version"], "1.3.0")
        self.assertIn("mobile\\server_version.properties", self.launcher)
        self.assertIn('set "NUTRILAB_SERVER_VERSION="', self.launcher)
        self.assertIn("NUTRILAB_SERVER_VERSION", self.launcher)
        self.assertIn("ERRO_VERSAO_SERVIDOR", self.launcher)
        self.assertIn("NUTRILAB_SERVER_BUILD", self.launcher)
        self.assertIn('git -C "%~dp0" rev-parse HEAD', self.launcher)

    def test_spec_desktop_embute_o_zip_do_servidor_na_pasta_compartilhamento(self):
        spec = (RAIZ / "packaging" / "desktop" / "app_clinica.spec").read_text(encoding="utf-8")
        self.assertIn("NutriLab-Servidor.zip", spec)
        self.assertIn('"compartilhamento"', spec)

    def test_compilacao_integrada_gera_servidor_standalone_antes_do_desktop(self):
        texto = self.launcher.replace(chr(92), "/")
        chamada_apk = 'call "%RAIZ%scripts/build/mobile/Gerar_APK.bat" /integrado'
        chamada_server = "call %PY_CMD% -m PyInstaller --noconfirm packaging/mobile_server/servidor_mobile.spec"
        chamada_zip = "call %PY_CMD% tools/package_mobile_server.py --origem"
        chamada_desktop = "call %PY_CMD% -m PyInstaller --noconfirm packaging/desktop/app_clinica.spec"
        self.assertIn(chamada_server, texto)
        self.assertIn(chamada_zip, texto)
        self.assertIn('set "SERVER_ZIP=%DISTDIR%/NutriLab-Servidor.zip"', texto)
        self.assertIn('if not exist "dist/NutriLab/_internal/compartilhamento/NutriLab-Servidor.zip" goto ERRO_PACOTE', texto)
        self.assertNotIn('copy /y "%SERVER_ZIP%" "%COMPARTILHAR%/NutriLab-Servidor.zip"', texto)
        spec = (RAIZ / "packaging" / "desktop" / "app_clinica.spec").read_text(encoding="utf-8")
        self.assertIn('(ARQUIVO_PACOTE_SERVIDOR, "compartilhamento")', spec)
        self.assertLess(texto.index(chamada_apk), texto.index(chamada_server))
        self.assertLess(texto.index(chamada_server), texto.index(chamada_zip))
        self.assertLess(texto.index(chamada_zip), texto.index(chamada_desktop))

    def test_wrapper_antigo_encaminha_para_gerador_canonico(self):
        wrapper = (RAIZ / "mobile" / "apk" / "Gerar_APK.bat").read_text(encoding="utf-8")
        self.assertIn(r"scripts\build\mobile\Gerar_APK.bat", wrapper)
        self.assertIn("call", wrapper.lower())

    def test_gerador_apk_tem_modo_integrado_sem_interacao(self):
        apk = (RAIZ / "scripts" / "build" / "mobile" / "Gerar_APK.bat").read_text(encoding="utf-8")
        self.assertIn('if /I "%~1"=="/integrado"', apk)
        self.assertIn("if defined MODO_INTEGRADO goto :fim_integrado", apk)
        self.assertIn("if defined MODO_INTEGRADO exit /b 1", apk)

    def test_launcher_tem_modo_desktop_rapido_e_reutiliza_pacotes_mobile(self):
        texto = self.launcher
        self.assertIn('if /I "%~1"=="/somente-desktop" set "MODO_SOMENTE_DESKTOP=1"', texto)
        self.assertIn("if defined MODO_SOMENTE_DESKTOP goto COMPILAR", texto)
        self.assertIn("goto REUTILIZAR_PACOTES_MOBILE", texto)
        self.assertIn('if not exist "%APK%" goto ERRO_REUSO_MOBILE', texto)
        self.assertIn('if not exist "%SERVER_ZIP%" goto ERRO_REUSO_MOBILE', texto)
        self.assertIn("if defined MODO_SOMENTE_DESKTOP goto SERVIDOR_MOBILE_PRONTO", texto)
        self.assertIn("Fontes mobile nao foram recompiladas", texto)

    def test_launcher_preserva_cache_e_limpa_saida_temporaria(self):
        texto = self.launcher
        self.assertNotIn("PyInstaller --clean", texto)
        self.assertNotIn('if exist "dist" rmdir /s /q "dist"', texto)
        apagar_zip_anterior = r'if exist "%COMPARTILHAR%\NutriLab-Desktop.zip" del /q "%COMPARTILHAR%\NutriLab-Desktop.zip"'
        self.assertIn(apagar_zip_anterior, texto)
        self.assertNotIn(r'if exist "%COMPARTILHAR%\NutriLab-Mobile.apk" del /q "%COMPARTILHAR%\NutriLab-Mobile.apk"', texto)
        self.assertIn(r'copy /y "%APK%" "%COMPARTILHAR%\NutriLab-Mobile.apk"', texto)
        self.assertIn(r'copy /y "%SERVER_ZIP%" "%COMPARTILHAR%\NutriLab-Servidor.zip"', texto)
        self.assertNotIn("Compress-Archive", texto)
        self.assertIn(r'if exist "dist\NutriLabServidor" rmdir /s /q "dist\NutriLabServidor"', texto)

    def test_fonttools_e_reinstalado_sem_extensoes_cython_no_windows(self):
        requisitos = (RAIZ / "requirements.txt").read_text(encoding="utf-8")
        configurador = (RAIZ / "tools" / "build" / "configurar_fonttools_windows.py").read_text(encoding="utf-8")
        self.assertIn("fonttools==4.68.0", requisitos)
        self.assertIn("FONTTOOLS_WITH_CYTHON", configurador)
        self.assertIn("--no-binary=fonttools", configurador)
        self.assertIn("fontTools.misc.bezierTools", configurador)
        self.assertIn("EXTENSION_SUFFIXES", configurador)
        self.assertIn("configurar_fonttools_windows.py", self.launcher)

    def test_compartilhamento_mobile_e_preparado_sem_zip_desktop(self):
        settings = (RAIZ / "configuracoes_ui.py").read_text(encoding="utf-8")
        self.assertIn('copy /y "%APK%" "%DISTDIR%\\NutriLab-Mobile.apk"', self.launcher)
        self.assertIn('copy /y "%APK%" "%COMPARTILHAR%\\NutriLab-Mobile.apk"', self.launcher)
        self.assertIn('copy /y "%SERVER_ZIP%" "%COMPARTILHAR%\\NutriLab-Servidor.zip"', self.launcher)
        self.assertNotIn("Compress-Archive", self.launcher)
        self.assertIn('pasta_executavel.parent / "Distribuicao"', settings)
        self.assertIn("arquivo = self._caminho_apk()", settings)
        self.assertNotIn("NutriLab-Desktop.zip", settings)
        self.assertNotIn("WhatsApp · programa", settings)
        self.assertNotIn("E-mail · programa", settings)

if __name__ == "__main__":
    unittest.main()
