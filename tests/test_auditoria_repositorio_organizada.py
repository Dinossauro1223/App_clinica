"""Contratos de compatibilidade da auditoria após sua organização."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import auditar_repositorio as legado
from tools.quality import auditar_repositorio as canonico


class TestAuditoriaRepositorioOrganizada(unittest.TestCase):
    def test_wrapper_preserva_referencias_da_api(self):
        for nome in ("main", "auditar", "auditar_arquivos", "auditar_historico",
                     "auditar_gitignore", "classificar_caminho", "escanear_texto",
                     "formatar_relatorio", "Achado", "BLOQUEIO", "REVISAR"):
            with self.subTest(nome=nome):
                self.assertIs(getattr(legado, nome), getattr(canonico, nome))

    def test_raiz_do_repositorio_e_resolvida_no_caminho_canonico(self):
        self.assertEqual(Path(canonico.__file__).resolve().parents[2], Path(__file__).resolve().parents[1])

    def test_cli_dos_dois_caminhos_funciona_fora_da_raiz(self):
        raiz = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as cwd:
            for script in ("tools/auditar_repositorio.py", "tools/quality/auditar_repositorio.py"):
                with self.subTest(script=script):
                    r = subprocess.run([sys.executable, str(raiz / script), "--raiz", str(raiz), "--sem-historico"],
                                       cwd=cwd, capture_output=True, text=True, encoding="utf-8")
                    self.assertIn(r.returncode, (0, 1))
                    self.assertIn("auditoria de dados sensíveis", r.stdout.lower())
                    self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
