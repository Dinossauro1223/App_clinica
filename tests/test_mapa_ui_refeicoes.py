import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestInterfaceDesktopRefeicoesPaciente(unittest.TestCase):
    def test_registro_e_limitado_a_via_oral_e_exige_salvamento_do_paciente(self):
        codigo = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn('self.seg_via.get() == "Oral"', codigo)
        self.assertIn('if not self._salvar(manter_aberto=True):', codigo)
        self.assertIn('if not self._id_paciente:', codigo)
        self.assertIn('DialogRefeicoesPacienteDia(self)', codigo)
        self.assertIn("painel_modal=True", codigo)
        self.assertIn("self.app.abrir_painel_modal(", codigo)

    def test_dialogo_diferencia_oferta_consumo_e_fora_do_periodo(self):
        codigo = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn('"ofertada": "Ofertada — consumo não informado"', codigo)
        self.assertIn('"consumida": "Consumida"', codigo)
        self.assertIn('"nao_realizada": "Não realizada — ofertada, sem consumo"', codigo)
        self.assertIn('"nao_ofertada": "Não ofertada/não aplicável"', codigo)
        self.assertIn('"pendente": "Pendente/não informado"', codigo)
        self.assertIn('"fora_periodo": "Fora do período de internação"', codigo)

    def test_dialogo_salva_as_seis_refeicoes_por_paciente_e_data(self):
        codigo = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn("for refeicao in refeicoes_status_db.REFEICOES:", codigo)
        self.assertIn("salvar_status_refeicao_paciente(", codigo)
        self.assertIn("salvar_permanencia_paciente(", codigo)
        self.assertIn('self.id_episodio = f"patient:{self.id_paciente}:{self.data}"', codigo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
