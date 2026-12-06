"""Regressões do guia visual do atendimento ambulatorial."""
import unittest
from pathlib import Path


class TestGuiaAmbulatorialUI(unittest.TestCase):
    def test_guia_exibe_as_cinco_areas_do_atendimento(self):
        fonte = (Path(__file__).resolve().parents[1] / "ambulatorial_ui.py").read_text(encoding="utf-8")
        for rotulo in ("Anamnese", "Medicamentos", "Metas", "Recordatório 24 h", "Recomendações DOCX"):
            self.assertIn(rotulo, fonte)
        self.assertIn("ORDEM SUGERIDA", fonte)
        self.assertIn("use as abas para organizar o atendimento", fonte)


if __name__ == "__main__":
    unittest.main()
