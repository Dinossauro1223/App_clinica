import unittest

from evolucao_nutricional import _comparar_dieta_oral_com_dia_anterior


class TestComparacaoDietaOralDiaAnterior(unittest.TestCase):
    def comparar(self, via_atual, via_anterior, atual, anterior, **extra):
        atual_reg = {
            "id_paciente": "paciente-1", "data": "2026-12-09",
            "via": via_atual, "consistencia": atual,
        }
        anterior_reg = {
            "id_paciente": "paciente-1", "data": "2026-12-08",
            "via": via_anterior, "consistencia": anterior,
        }
        return _comparar_dieta_oral_com_dia_anterior(atual_reg, anterior_reg, "2026-12-09")

    def test_livre_para_branda_e_regressao(self):
        texto = self.comparar("Oral", "Oral", "Branda", "Livre")
        self.assertIn("Livre → Branda", texto)
        self.assertIn("regressão da consistência", texto)

    def test_liquida_para_liquida_pastosa_e_evolucao(self):
        texto = self.comparar("Oral", "Oral", "Líq/Past", "Líquida")
        self.assertIn("Líquida → Líquida pastosa", texto)
        self.assertIn("evolução da consistência", texto)

    def test_mesma_consistencia_e_manutencao(self):
        texto = self.comparar("Oral", "Oral", "Pastosa", "Pastosa")
        self.assertEqual(texto, "Dieta oral mantida em relação ao dia anterior: Pastosa.")

    def test_hierarquia_desconhecida_nao_inventa_direcao(self):
        texto = self.comparar("Oral", "Oral", "Consistência X", "Consistência Y")
        self.assertIn("direção não classificada", texto)

    def test_oral_para_enteral_e_suspensao_da_via_oral(self):
        texto = self.comparar("Enteral", "Oral", "", "Branda")
        self.assertIn("dieta oral suspensa", texto)
        self.assertIn("via enteral registrada", texto)

    def test_enteral_para_oral_e_retorno_sem_comparar_consistencia_antiga(self):
        texto = self.comparar("Oral", "Enteral", "Líquida", "")
        self.assertIn("retorno à via oral", texto)
        self.assertNotIn("evolução da consistência", texto)

    def test_nao_compara_outro_paciente_ou_data_nao_consecutiva(self):
        atual = {"id_paciente": "paciente-1", "data": "2026-12-09", "via": "Oral", "consistencia": "Branda"}
        outro = {"id_paciente": "paciente-2", "data": "2026-12-08", "via": "Oral", "consistencia": "Livre"}
        antigo = {"id_paciente": "paciente-1", "data": "2026-12-07", "via": "Oral", "consistencia": "Livre"}
        self.assertIsNone(_comparar_dieta_oral_com_dia_anterior(atual, outro, "2026-12-09"))
        self.assertIsNone(_comparar_dieta_oral_com_dia_anterior(atual, antigo, "2026-12-09"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
