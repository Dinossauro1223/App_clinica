"""Regressões dos fluxos clínicos e da integração de classificações no Mapa."""
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TestFluxoClinicoUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = (ROOT / "main.py").read_text(encoding="utf-8")
        cls.mapa = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")

    def test_consulta_nao_e_item_independente_do_menu_lateral(self):
        menu = self.main.split("secoes_menu = [", 1)[1].split("self.menu_lateral =", 1)[0]
        self.assertNotIn('"Nova consulta"', menu)
        self.assertNotIn('"Consultas"', menu)

    def test_nova_consulta_abre_o_atendimento_ambulatorial_unificado(self):
        metodo = self.main.split("    def iniciar_consulta_paciente(self):", 1)[1].split(
            "    def salvar_paciente", 1
        )[0]
        self.assertIn("self.tela_ficha_dieta_clinica", metodo)
        self.assertIn('"Atendimento ambulatorial"', metodo)
        self.assertNotIn("abrir_painel_lateral", metodo)
        ui = (ROOT / "ficha_dieta_clinica_ui.py").read_text(encoding="utf-8")
        self.assertIn('text="＋ Novo atendimento"', ui)
        self.assertIn('text="Nova consulta do paciente selecionado"', ui)
        self.assertIn('text="Histórico de atendimentos"', ui)
        self.assertIn("def _novo_atendimento_sem_paciente", ui)


    def test_nrs_e_avaliacao_estao_no_formulario_do_mapa(self):
        self.assertIn('self._secao("Triagem nutricional — NRS-2002")', self.mapa)
        antropometria = self.mapa.split('q = self._secao("Antropometria")', 1)[1].split('q = self._secao("Dieta")', 1)[0]
        self.assertIn('text="Edema:"', antropometria)
        self.assertIn('text="Ascite:"', antropometria)
        self.assertIn('text="Amputação de membros:"', antropometria)
        self.assertIn('text="Classificação antropométrica:', self.mapa)
        self.assertIn('text=f"Classificação NRS-2002:', self.mapa)
        coletar = self.mapa.split("    def _coletar(self):", 1)[1].split(
            "    def _recalcular(self):", 1
        )[0]
        self.assertIn('"nrs2002_json"', coletar)
        self.assertIn('"avaliacao_json"', coletar)

    def test_tela_de_consulta_nao_informa_integracao_nrs_pendente(self):
        self.assertNotIn("integração funcional depende da incorporação da outra branch", self.main)


if __name__ == "__main__":
    unittest.main()
