"""Regressões do bootstrap em executáveis Windows sem console."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import runtime_stdio


RAIZ = Path(__file__).resolve().parents[1]


class TestRuntimeStdio(unittest.TestCase):
    def test_substitui_fluxos_none_e_preserva_avisos_no_log(self):
        with tempfile.TemporaryDirectory(prefix="nutrilab-stdio-") as pasta:
            log = Path(pasta) / "logs" / "erros_programa.log"
            with (
                mock.patch.object(sys, "stdout", None),
                mock.patch.object(sys, "stderr", None),
                mock.patch.object(sys, "__stdout__", None),
                mock.patch.object(sys, "__stderr__", None),
            ):
                corrigidos = runtime_stdio.garantir_fluxos_texto(log)
                stdout = sys.stdout
                stderr = sys.stderr
                try:
                    self.assertIn("stdout", corrigidos)
                    self.assertIn("stderr", corrigidos)
                    self.assertIs(sys.__stdout__, stdout)
                    self.assertIs(sys.__stderr__, stderr)
                    stdout.write("saída sem console\n")
                    stderr.write("aviso de fonte do CustomTkinter\n")
                    stderr.flush()
                    self.assertTrue(log.is_file())
                    self.assertIn("aviso de fonte do CustomTkinter", log.read_text(encoding="utf-8"))
                finally:
                    stdout.close()
                    stderr.close()

    def test_nao_substitui_fluxos_ja_configurados(self):
        saida = object()
        erro = object()
        with mock.patch.object(sys, "stdout", saida), mock.patch.object(sys, "stderr", erro):
            corrigidos = runtime_stdio.garantir_fluxos_texto()
            self.assertEqual(corrigidos, ())
            self.assertIs(sys.stdout, saida)
            self.assertIs(sys.stderr, erro)

    def test_main_corrige_fluxos_antes_de_importar_customtkinter(self):
        codigo = (RAIZ / "main.py").read_text(encoding="utf-8")
        chamada = codigo.index("garantir_fluxos_texto(_LOG_ERROS)")
        import_ctk = codigo.index("import customtkinter as ctk")
        self.assertIn("from runtime_stdio import garantir_fluxos_texto", codigo)
        self.assertLess(chamada, import_ctk)


if __name__ == "__main__":
    unittest.main(verbosity=2)
