"""Testes isolados do inventário estático de imports."""
import tempfile
import unittest
from pathlib import Path

from tools.quality import auditar_imports as ai


class TestAuditoriaImports(unittest.TestCase):
    def test_detecta_ciclo_import_local_e_import_externo(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "pkg").mkdir()
            (raiz / "pkg" / "__init__.py").write_text("", encoding="utf-8")
            (raiz / "pkg" / "a.py").write_text(
                "from . import b\nimport json\nimport customtkinter\n", encoding="utf-8")
            (raiz / "pkg" / "b.py").write_text("from pkg import a\n", encoding="utf-8")
            (raiz / "tests").mkdir()
            (raiz / "tests" / "test_extra.py").write_text("import pytest\nimport customtkinter\n", encoding="utf-8")
            (raiz / "requirements.txt").write_text("customtkinter==5.2.2\n", encoding="utf-8")
            (raiz / "app_clinica.spec").write_text(
                "a = Analysis(['main.py'], hiddenimports=['pkg.extra', 'json'])\n", encoding="utf-8")
            rel = ai.construir_relatorio(raiz)
            self.assertEqual(rel["arquivos_python"], 4)
            self.assertTrue(any(set(c) == {"pkg.a", "pkg.b"} for c in rel["ciclos_import_local"]))
            self.assertIn("customtkinter", rel["imports_externos_modulos"])
            self.assertIn("customtkinter", rel["imports_externos_producao"])
            self.assertIn("pytest", rel["imports_externos_testes"])
            self.assertEqual(rel["arquivos_python_testes"], 1)
            self.assertEqual(rel["arquivos_python_producao"], 3)
            self.assertIn("customtkinter", rel["dependencias_declaradas"])
            self.assertEqual(rel["hiddenimports_pyinstaller"], ["json", "pkg.extra"])

    def test_prioriza_spec_canonico_e_mantem_fallback_legado(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            destino = raiz / "packaging" / "desktop"
            destino.mkdir(parents=True)
            (destino / "app_clinica.spec").write_text(
                "a = Analysis(['main.py'], hiddenimports=['canonical_mod'])\n", encoding="utf-8")
            (raiz / "app_clinica.spec").write_text(
                "a = Analysis(['main.py'], hiddenimports=['legacy_mod'])\n", encoding="utf-8")
            rel = ai.construir_relatorio(raiz)
            self.assertEqual(rel["hiddenimports_pyinstaller"], ["canonical_mod"])

    def test_resolve_import_local_por_nome_curto(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "tools" / "quality").mkdir(parents=True)
            (raiz / "tools" / "quality" / "verificar_interface_tk.py").write_text(
                "valor = 1\n", encoding="utf-8")
            (raiz / "app.py").write_text("import verificar_interface_tk\n", encoding="utf-8")
            rel = ai.construir_relatorio(raiz)
            self.assertNotIn("verificar_interface_tk", rel["imports_externos_producao"])
            self.assertEqual(rel["arestas_import_local"], 1)

    def test_import_local_ambiguo_nao_e_classificado_como_externo(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "tools" / "quality").mkdir(parents=True)
            (raiz / "tools" / "diagnostics").mkdir(parents=True)
            (raiz / "tools" / "quality" / "verificar_interface_tk.py").write_text(
                "valor = 1\n", encoding="utf-8")
            (raiz / "tools" / "diagnostics" / "verificar_interface_tk.py").write_text(
                "valor = 2\n", encoding="utf-8")
            (raiz / "app.py").write_text(
                "import verificar_interface_tk\n", encoding="utf-8")
            rel = ai.construir_relatorio(raiz)
            self.assertNotIn("verificar_interface_tk", rel["imports_externos_producao"])
            self.assertEqual(len(rel["imports_locais_ambiguos"]), 1)
            self.assertEqual(
                rel["imports_locais_ambiguos"][0]["candidatos"],
                ["tools.diagnostics.verificar_interface_tk",
                 "tools.quality.verificar_interface_tk"],
            )
            self.assertEqual(rel["imports_locais_ambiguos"][0]["linha"], 1)

    def test_le_requirements_recursivos_e_normaliza_pep503(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "requirements.txt").write_text(
                "Pillow==12.3.0\nFoo_Bar>=1.0\n", encoding="utf-8")
            (raiz / "requirements-build.txt").write_text(
                "-r requirements.txt\nresvg_py==0.5.0\n", encoding="utf-8")
            pins = ai.ler_pins(raiz)
            self.assertEqual(pins["pillow"], ["requirements.txt"])
            self.assertIn("foo-bar", pins)
            self.assertIn("resvg-py", pins)
            self.assertEqual(pins["resvg-py"], ["requirements-build.txt"])


    def test_resolve_imports_no_layout_src_sem_classificar_pacote_como_externo(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pacote = raiz / "src" / "nutrilab" / "shared"
            pacote.mkdir(parents=True)
            (raiz / "src" / "nutrilab" / "__init__.py").write_text("", encoding="utf-8")
            (pacote / "__init__.py").write_text("", encoding="utf-8")
            (pacote / "backup_manager.py").write_text(
                "def criar_backup():\\n    return True\\n", encoding="utf-8"
            )
            (raiz / "app.py").write_text(
                "from nutrilab.shared.backup_manager import criar_backup\\n",
                encoding="utf-8",
            )

            rel = ai.construir_relatorio(raiz)

            self.assertNotIn("nutrilab", rel["imports_externos_modulos"])
            self.assertNotIn("nutrilab", rel["imports_externos_producao"])
            self.assertGreater(rel["arestas_import_local"], 0)
            self.assertEqual(rel["erros_leitura"], [])

    def test_identifica_carregamento_dinamico_sem_executar_modulo(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "modulo.py").write_text(
                "import importlib\nimportlib.import_module('plugin_x')\n__import__('plugin_y')\n",
                encoding="utf-8")
            rel = ai.construir_relatorio(raiz)
            chamadas = {x["chamada"] for x in rel["carregamentos_dinamicos"]}
            self.assertEqual(chamadas, {"import_module", "__import__"})
            self.assertEqual(rel["erros_leitura"], [])

    def test_sinaliza_sintaxe_invalida_sem_interromper_inventario(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "quebrado.py").write_text("def incompleto(:\n", encoding="utf-8")
            rel = ai.construir_relatorio(raiz)
            self.assertEqual(len(rel["erros_leitura"]), 1)
            self.assertIn("SyntaxError", rel["erros_leitura"][0]["erro"])


    def test_cli_cria_pasta_de_saida_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            destino = raiz / "relatorios" / "subpasta" / "auditoria.json"
            codigo = ai.main(["--raiz", str(raiz), "--json", str(destino)])
            self.assertEqual(codigo, 0)
            self.assertTrue(destino.is_file())
            self.assertIn("arquivos_python", destino.read_text(encoding="utf-8"))


    def test_separa_ciclos_adiados_de_ciclos_no_import_do_modulo(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / 'pkg').mkdir()
            (raiz / 'pkg' / '__init__.py').write_text('', encoding='utf-8')
            (raiz / 'pkg' / 'a.py').write_text(
                'def executar():\n    from pkg import b\n', encoding='utf-8')
            (raiz / 'pkg' / 'b.py').write_text(
                'def executar():\n    from pkg import a\n', encoding='utf-8')
            rel = ai.construir_relatorio(raiz)
            self.assertTrue(any(set(c) == {'pkg.a', 'pkg.b'} for c in rel['ciclos_import_local']))
            self.assertEqual(rel['ciclos_importacao_topo'], [])

if __name__ == "__main__":
    unittest.main()
