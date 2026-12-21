"""Contratos do resolvedor de caminhos: fonte, PyInstaller, logs e CWD."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import caminhos_app


class TestCaminhosApp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base / "Projeto NutriLab com acentuação"
        self.repo.mkdir()
        (self.repo / "main.py").write_text("# entrada sintética", encoding="utf-8")
        (self.repo / "requirements.txt").write_text("# requirements sintético", encoding="utf-8")
        pacote = self.repo / "src" / "nutrilab" / "shared"
        pacote.mkdir(parents=True)
        self.modulo = pacote / "caminhos_app.py"
        self.modulo.write_text("# módulo sintético", encoding="utf-8")
        self.patch_file = mock.patch.object(caminhos_app, "__file__", str(self.modulo))
        self.patch_file.start()
        self.addCleanup(self.patch_file.stop)

    def test_raiz_codigo_sobe_ate_o_projeto_sem_depender_do_cwd(self):
        outra = self.base / "outra pasta"
        outra.mkdir()
        anterior = Path.cwd()
        try:
            os.chdir(outra)
            with mock.patch.object(caminhos_app.sys, "frozen", False, create=True):
                self.assertEqual(caminhos_app.raiz_codigo(), self.repo.resolve())
                self.assertEqual(caminhos_app.raiz_recursos(), self.repo.resolve())
        finally:
            os.chdir(anterior)

    def test_recursos_empacotados_usam_meipass(self):
        interna = self.base / "Instalação" / "_internal"
        interna.mkdir(parents=True)
        with mock.patch.object(caminhos_app.sys, "frozen", True, create=True), \
             mock.patch.object(caminhos_app.sys, "_MEIPASS", str(interna), create=True):
            self.assertEqual(caminhos_app.raiz_recursos(), interna)
            self.assertEqual(caminhos_app.caminho_recurso("assets", "imagem.png"),
                             interna / "assets" / "imagem.png")

    def test_recursos_empacotados_sem_meipass_usam_pasta_do_executavel(self):
        exe_dir = self.base / "Programas" / "NutriLab"
        exe_dir.mkdir(parents=True)
        with mock.patch.object(caminhos_app.sys, "frozen", True, create=True), \
             mock.patch.object(caminhos_app.sys, "_MEIPASS", None, create=True), \
             mock.patch.object(caminhos_app.sys, "executable", str(exe_dir / "NutriLab.exe")):
            self.assertEqual(caminhos_app.raiz_recursos(), exe_dir.resolve())

    def test_instalacao_empacotada_usa_pasta_do_executavel_nao_meipass(self):
        exe_dir = self.base / "Programas" / "NutriLab"
        exe_dir.mkdir(parents=True)
        interna = exe_dir / "_internal"
        interna.mkdir()
        executavel = exe_dir / "NutriLab.exe"
        with mock.patch.object(caminhos_app.sys, "frozen", True, create=True), \
             mock.patch.object(caminhos_app.sys, "executable", str(executavel)), \
             mock.patch.object(caminhos_app.sys, "_MEIPASS", str(interna), create=True):
            self.assertEqual(caminhos_app.raiz_instalacao(), exe_dir.resolve())
            self.assertEqual(caminhos_app.caminho_instalacao("Atualizar_NutriLab.bat"),
                             (exe_dir / "Atualizar_NutriLab.bat").resolve())
            self.assertNotEqual(caminhos_app.raiz_instalacao(), caminhos_app.raiz_recursos())

    def test_rejeita_caminhos_absolutos_e_travessia_de_diretorio(self):
        with self.assertRaises(ValueError):
            caminhos_app.caminho_recurso("..", "fora.txt")
        with self.assertRaises(ValueError):
            caminhos_app.caminho_instalacao(self.base)

    def test_logs_caem_na_pasta_de_instalacao(self):
        install = self.base / "Instalação"
        install.mkdir()
        with mock.patch.object(caminhos_app, "raiz_instalacao", return_value=install):
            logs = caminhos_app.diretorio_logs()
        self.assertEqual(logs, install / "logs")
        self.assertTrue(logs.is_dir())

    def test_logs_usam_fallback_quando_instalacao_nao_e_gravavel(self):
        install = self.base / "Instalação"
        install.mkdir()
        temporario = self.base / "temporario"
        temporario.mkdir()
        criar = Path.mkdir

        def mkdir_controlado(caminho, *args, **kwargs):
            if caminho == install / "logs":
                raise PermissionError("pasta de instalação sem permissão")
            return criar(caminho, *args, **kwargs)

        with mock.patch.object(caminhos_app, "raiz_instalacao", return_value=install), \
             mock.patch.object(caminhos_app.tempfile, "gettempdir", return_value=str(temporario)), \
             mock.patch.object(Path, "mkdir", new=mkdir_controlado):
            logs = caminhos_app.diretorio_logs()
        self.assertEqual(logs, temporario / "NutriLab" / "logs")
        self.assertTrue(logs.is_dir())

    def test_exportacoes_ficam_ao_lado_da_instalacao_e_sao_criadas(self):
        install = self.base / "Programas" / "NutriLab"
        install.mkdir(parents=True)
        with mock.patch.object(caminhos_app, "raiz_instalacao", return_value=install):
            destino = caminhos_app.diretorio_exportacoes()
        self.assertEqual(destino, install / "Exportações")
        self.assertTrue(destino.is_dir())
        self.assertFalse((destino / ".nutrilab_write_test").exists())

    def test_exportacoes_usam_fallback_de_usuario_quando_instalacao_e_somente_leitura(self):
        install = self.base / "Programas" / "NutriLab"
        install.mkdir(parents=True)
        local_app = self.base / "LocalAppData"
        criar = Path.mkdir

        def mkdir_controlado(caminho, *args, **kwargs):
            if caminho == install / "Exportações":
                raise PermissionError("pasta do executável sem permissão")
            return criar(caminho, *args, **kwargs)

        ambiente = {"LOCALAPPDATA": str(local_app)}
        with mock.patch.object(caminhos_app, "raiz_instalacao", return_value=install), \
             mock.patch.dict(caminhos_app.os.environ, ambiente, clear=True), \
             mock.patch.object(Path, "mkdir", new=mkdir_controlado):
            destino = caminhos_app.diretorio_exportacoes()
        self.assertEqual(destino, local_app / "NutriLab" / "Exportações")
        self.assertTrue(destino.is_dir())

    def test_catalogos_migrados_priorizam_caminho_canonico_e_preservam_fallback(self):
        nomes = {
            "condutas_internas": "data/catalogs/condutas_internas",
            "prescricoes_internas": "data/catalogs/prescricoes",
            "sintomas_internos": "data/catalogs/sintomas",
        }
        for nome, relativo in nomes.items():
            with self.subTest(nome=nome):
                legado = self.repo / nome
                legado.mkdir(parents=True)
                self.assertEqual(caminhos_app.caminho_catalogo(nome, self.repo), legado)
                canonico = self.repo / relativo
                canonico.mkdir(parents=True)
                self.assertEqual(caminhos_app.caminho_catalogo(nome, self.repo), canonico)

    def test_catalogo_desconhecido_e_rejeitado(self):
        with self.assertRaises(ValueError):
            caminhos_app.caminho_catalogo("catalogo_inexistente", self.repo)

    def test_catalogo_exames_prioriza_novo_diretorio_e_preserva_fallback(self):
        legado = self.repo / "exames_internos"
        legado.mkdir()
        self.assertEqual(caminhos_app.caminho_catalogo("exames_internos", self.repo), legado)
        canonico = self.repo / "data" / "catalogs" / "exames"
        canonico.mkdir(parents=True)
        self.assertEqual(caminhos_app.caminho_catalogo("exames_internos", self.repo), canonico)

    def test_regras_exames_priorizam_novo_caminho_e_preservam_fallback(self):
        legado = self.repo / "regras_exames_complementares.json"
        legado.write_text("{}", encoding="utf-8")
        self.assertEqual(caminhos_app.caminho_regra_catalogo("regras_exames_complementares.json", self.repo), legado)
        canonico = self.repo / "data" / "rules" / "regras_exames_complementares.json"
        canonico.parent.mkdir(parents=True)
        canonico.write_text("{}", encoding="utf-8")
        self.assertEqual(caminhos_app.caminho_regra_catalogo("regras_exames_complementares.json", self.repo), canonico)


if __name__ == "__main__":
    unittest.main()
