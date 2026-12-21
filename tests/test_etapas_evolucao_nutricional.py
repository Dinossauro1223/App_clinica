import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestEtapasObservacoesEvolucao(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.codigo = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")

    def test_observacoes_e_evolucao_continuam_em_etapas_separadas(self):
        codigo = self.codigo
        self.assertIn('"Observações da Nutrição",', codigo)
        self.assertIn('"Evolução Nutricional",', codigo)
        self.assertIn("self._etapa_montagem = 6", codigo)
        self.assertIn("self._etapa_montagem = 7", codigo)
        self.assertIn('q = self._secao("Observações da Nutrição")', codigo)
        self.assertIn('q = self._secao("Evolução Nutricional — revisar e copiar")', codigo)

    def test_etapa_7_nao_monta_uma_segunda_evolucao_ou_editor_pep(self):
        codigo = self.codigo
        inicio = codigo.index('q = self._secao("Observações da Nutrição")')
        fim = codigo.index("# Etapa 8:", inicio)
        etapa_7 = codigo[inicio:fim]
        self.assertIn("uma única evolução", etapa_7)
        self.assertNotIn("frame_editor_evolucao", etapa_7)
        self.assertNotIn("lbl_editor_evolucao_status", etapa_7)
        self.assertNotIn("FormEvolucaoUI", codigo)
        self.assertNotIn("_garantir_editor_evolucao_embutida", codigo)
        self.assertNotIn("_editor_evolucao_embutido", codigo)

    def test_etapa_8_mantem_a_evolucao_completa_para_revisao_e_copia(self):
        codigo = self.codigo
        inicio = codigo.index('q = self._secao("Evolução Nutricional — revisar e copiar")')
        fim = codigo.index("def _copiar_evolucao_automatica", inicio)
        etapa_8 = codigo[inicio:fim]
        self.assertIn("self.txt_evolucao_auto", etapa_8)
        self.assertIn("self._atualizar_evolucao_automatica()", codigo)
        self.assertIn("self._copiar_evolucao_automatica", codigo)
        self.assertIn("revisar e copiar", etapa_8)


if __name__ == "__main__":
    unittest.main(verbosity=2)
