import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestEtapasObservacoesEvolucao(unittest.TestCase):
    def test_observacoes_e_evolucao_sao_etapas_separadas(self):
        codigo = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn('"Observações da Nutrição",', codigo)
        self.assertIn('"Evolução Nutricional",', codigo)
        self.assertIn('self._etapa_montagem = 6', codigo)
        self.assertIn('self._etapa_montagem = 7', codigo)
        self.assertIn('q = self._secao("Observações da Nutrição")', codigo)
        self.assertIn('q = self._secao("Evolução Nutricional — revisar e copiar")', codigo)

    def test_editor_de_conduta_fica_embutido_na_etapa_7(self):
        codigo = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        bloco = codigo[codigo.index('q = self._secao("Observações da Nutrição")'):
                       codigo.index('# Etapa 8: texto automático')]
        self.assertIn("self.frame_editor_evolucao", bloco)
        self.assertIn("self.lbl_editor_evolucao_status", bloco)
        self.assertNotIn("self.b_evolucao = _btn", bloco)
        self.assertIn("def _garantir_editor_evolucao_embutida(self):", codigo)
        self.assertIn("container=self.frame_editor_evolucao", codigo)

    def test_texto_automatico_permanece_separado_na_etapa_8(self):
        codigo = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        inicio = codigo.index('q = self._secao("Evolução Nutricional — revisar e copiar")')
        fim = codigo.index('self.lbl_evolucao_status', inicio)
        self.assertIn("self.txt_evolucao_auto", codigo[inicio:])
        self.assertNotIn("self.b_evolucao = _btn", codigo[inicio:fim])


if __name__ == "__main__":
    unittest.main(verbosity=2)
