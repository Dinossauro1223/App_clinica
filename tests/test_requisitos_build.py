"""Contrato: dependências de build complementam, sem redefinir, as de execução."""
from pathlib import Path
import unittest

from tools.verificar_ambiente import ler_requirements


ROOT = Path(__file__).resolve().parents[1]


class TestRequisitosBuild(unittest.TestCase):
    def test_build_herda_requirements_de_execucao(self):
        conteudo = (ROOT / "requirements-build.txt").read_text(encoding="utf-8")
        self.assertIn("-r requirements.txt", conteudo.splitlines())

    def test_build_nao_redeclara_dependencias_de_execucao(self):
        runtime = ler_requirements(ROOT / "requirements.txt")
        build = ler_requirements(ROOT / "requirements-build.txt")
        duplicadas = sorted(set(runtime) & set(build))
        self.assertEqual(duplicadas, [], f"Dependências redefinidas no build: {duplicadas}")

    def test_pillow_permanece_fixado_no_ambiente_base(self):
        runtime = ler_requirements(ROOT / "requirements.txt")
        build = ler_requirements(ROOT / "requirements-build.txt")
        self.assertEqual(runtime.get("pillow"), "12.3.0")
        self.assertNotIn("pillow", build)

    def test_ferramentas_especificas_de_build_continuam_declaradas(self):
        build = ler_requirements(ROOT / "requirements-build.txt")
        self.assertIn("pyinstaller", build)
        self.assertIn("resvg-py", build)


if __name__ == "__main__":
    unittest.main()
