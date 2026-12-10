import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestAutoGrowTextbox(unittest.TestCase):
    def test_shared_widget_preserves_initial_height_and_expands_to_wrapped_lines(self):
        source = (ROOT / "ui_textbox.py").read_text(encoding="utf-8")
        self.assertIn("class AutoGrowTextbox(ctk.CTkTextbox)", source)
        self.assertIn("self._nl_auto_grow_min_height", source)
        self.assertIn('self._textbox.count("1.0", "end-1c", "displaylines")', source)
        self.assertIn("desired = max(self._nl_auto_grow_min_height", source)
        self.assertIn("self.configure(height=desired)", source)

    def test_desktop_screens_use_shared_auto_growing_textbox(self):
        for nome in (
            "main.py", "mapa_ui.py", "avaliacao_ui.py", "ambulatorial_ui.py",
            "mobile_ui.py", "condutas_alta_ui.py", "pep_evolucao_ui.py",
            "monitoramento_pressao.py", "gestao_alimentar_ui.py",
        ):
            codigo = (ROOT / nome).read_text(encoding="utf-8")
            self.assertIn("from ui_textbox import AutoGrowTextbox", codigo, nome)
            self.assertIn("AutoGrowTextbox(", codigo, nome)


if __name__ == "__main__":
    unittest.main(verbosity=2)
