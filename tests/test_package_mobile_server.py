"""Testes da criação do ZIP standalone do servidor."""
import hashlib
from pathlib import Path
import tempfile
import unittest
import zipfile
import subprocess
import sys

from tools.package_mobile_server import criar_pacote

ROOT = Path(__file__).resolve().parents[1]


class TestPacoteServidorMobile(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="nutrilab-build-server-")
        self.raiz = Path(self.temp.name)
        self.dist = self.raiz / "NutriLabServidor"
        (self.dist / "_internal").mkdir(parents=True)
        (self.dist / "NutriLabServidor.exe").write_bytes(b"exe servidor")
        (self.dist / "_internal" / "python312.dll").write_bytes(b"runtime")

    def tearDown(self):
        self.temp.cleanup()

    def test_cria_zip_com_manifesto_e_hashes_de_todos_os_arquivos(self):
        saida = self.raiz / "NutriLab-Servidor.zip"
        manifesto = criar_pacote(self.dist, saida)
        self.assertEqual(manifesto["executable"], "NutriLabServidor.exe")
        self.assertIn("NutriLabServidor.exe", manifesto["files"])
        self.assertEqual(
            manifesto["files"]["NutriLabServidor.exe"],
            hashlib.sha256(b"exe servidor").hexdigest(),
        )
        with zipfile.ZipFile(saida) as pacote:
            self.assertIsNone(pacote.testzip())
            self.assertIn("manifest.json", pacote.namelist())
            self.assertIn("_internal/python312.dll", pacote.namelist())

    def test_smoke_test_do_executavel_standalone_tem_contrato_sintatico(self):
        # O teste funcional é executado pelo workflow Windows após compilar o EXE.
        # Aqui verificamos ao menos a sintaxe do ponto de entrada que será chamado.
        import ast
        raiz_repo = Path(__file__).resolve().parents[1]
        smoke = raiz_repo / "tools" / "mobile_server_smoke_test.py"
        ast.parse(smoke.read_text(encoding="utf-8"))
        texto = smoke.read_text(encoding="utf-8")
        self.assertIn('"/health"', texto)
        self.assertIn('"/download/NutriLab-Mobile.apk"', texto)
        self.assertIn("consultar_status_servidor", texto)
        self.assertIn("validar_interface_web_mobile(pagina)", texto)
        self.assertIn("validar_imagens_estaticas_mobile(opener, url)", texto)
        for nome in ("diluicao.svg", "frutas.svg", "escala_aceitacao_alimentar.jpeg",
                     "escala_bristol.jpeg", "escala_urina_armstrong.png",
                     "etapa-1-agua.png", "etapa-2-adicionar-suplemento.png", "etapa-3-misturar.png"):
            self.assertIn(nome, texto)

    def test_smoke_rejeita_html_mobile_embutido_desatualizado(self):
        from tools.mobile_server_smoke_test import validar_interface_web_mobile

        origem = ROOT / "mobile" / "static" / "index.html"
        html_atual = origem.read_bytes()
        validar_interface_web_mobile(html_atual, origem)

        with self.assertRaisesRegex(RuntimeError, "interface diferente"):
            validar_interface_web_mobile(html_atual + b"<!-- stale -->", origem)

    def test_workflow_integrado_valida_zip_e_executa_smoke_test_do_servidor(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github" / "workflows" / "build-integrated-distribution.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("NutriLab-Servidor.zip", workflow)
        self.assertIn("serverManifest.files.PSObject.Properties", workflow)
        self.assertIn("tools/mobile_server_smoke_test.py", workflow)
        self.assertIn("serverZipDesktop", workflow)
        self.assertIn("mobile/server_version.properties", workflow)
        self.assertIn("serverManifest.server_version", workflow)
        self.assertIn("$serverVersionExpected", workflow)

    def test_cli_do_empacotador_importa_mobile_quando_executado_pelo_caminho(self):
        script = ROOT / "tools" / "package_mobile_server.py"
        resultado = subprocess.run(
            [sys.executable, str(script), "--help"],
            cwd=str(ROOT.parent),
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertIn("--origem", resultado.stdout)
        self.assertIn("--saida", resultado.stdout)

    def test_recusa_pasta_sem_executavel(self):
        pasta_vazia = self.raiz / "sem-exe"
        pasta_vazia.mkdir()
        with self.assertRaises(FileNotFoundError):
            criar_pacote(pasta_vazia, self.raiz / "falha.zip")

    def test_falha_ao_gerar_novo_pacote_preserva_o_zip_anterior(self):
        saida = self.raiz / "NutriLab-Servidor.zip"
        criar_pacote(self.dist, saida)
        original = saida.read_bytes()
        (self.dist / "NutriLabServidor.exe").unlink()
        with self.assertRaises(FileNotFoundError):
            criar_pacote(self.dist, saida)
        self.assertEqual(saida.read_bytes(), original)

        (self.dist / "NutriLabServidor.exe").write_bytes(b"nova build")
        criar_pacote(self.dist, saida)
        with zipfile.ZipFile(saida) as pacote:
            self.assertIsNone(pacote.testzip())
            self.assertIn("manifest.json", pacote.namelist())
        self.assertNotEqual(saida.read_bytes(), original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
