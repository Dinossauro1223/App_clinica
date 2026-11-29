"""Regressões do salvamento contínuo e responsividade do formulário do mapa."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TestFormularioMapaTempoReal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        cls.form = cls.source.split("class FormRegistro", 1)[1].split("class DialogCurvasOMS", 1)[0]

    def test_formulario_agenda_salvamento_automatico(self):
        self.assertIn("def _agendar_salvamento_automatico", self.form)
        self.assertIn("self.after(500, self._salvar_automaticamente)", self.form)
        self.assertIn('w.bind("<FocusOut>"', self.form)
        self.assertIn('w.bind("<ButtonRelease-1>"', self.form)

    def test_escala_salva_antes_de_abrir_imagem(self):
        bloco = self.form.split("def _mostrar_escala", 1)[1].split("def _fi_mudou", 1)[0]
        self.assertIn("self._cancelar_salvamento_automatico()", bloco)
        self.assertIn("self._salvar_automaticamente()", bloco)

    def test_linhas_do_formulario_tornam_se_responsivas(self):
        self.assertIn("def _ajustar_linha_responsiva", self.form)
        self.assertIn("winfo_reqwidth", self.form)
        self.assertIn("widget.pack(side="top"", self.form)
        self.assertIn("wraplength=210", self.form)


if __name__ == "__main__":
    unittest.main(verbosity=2)
