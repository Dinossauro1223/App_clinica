import unittest

import ambulatorial as amb


class TestMemoriaCalculoDRI2023(unittest.TestCase):
    def test_memoria_adulta_mostra_equacao_e_substituicao_real(self):
        memoria = amb.detalhar_dri_2023_ciclo_vida(
            30, "H", 65, 165, "inativo", "nao_se_aplica"
        )
        esperado = amb.calcular_dri_2023_adulto(30, "H", 65, 165, "inativo")
        self.assertAlmostEqual(memoria["resultado_kcal_dia"], esperado)
        self.assertIn("EER = a + b", memoria["formula"])
        self.assertIn("753.07", memoria["substituicao"])
        self.assertIn("165", memoria["substituicao"])
        self.assertIn("65", memoria["substituicao"])
        self.assertEqual(memoria["resultado_arredondado_kcal_dia"], round(esperado))

    def test_memoria_gestacional_explica_deposicao_por_imc(self):
        memoria = amb.detalhar_dri_2023_ciclo_vida(
            30, "M", 65, 165, "pouco_ativo", "gestante",
            semanas_gestacao=20, imc_pre_gestacional="eutrofia",
        )
        esperado = amb.calcular_dri_2023_ciclo_vida(
            30, "M", 65, 165, "pouco_ativo", "gestante",
            semanas_gestacao=20, imc_pre_gestacional="eutrofia",
        )
        self.assertAlmostEqual(memoria["resultado_kcal_dia"], esperado)
        self.assertIn("9,16", memoria["formula"])
        self.assertIn("+ (200)", memoria["substituicao"])
        self.assertIn("deposição energética", memoria["complemento"].lower())

    def test_memoria_lactacao_separa_base_e_adicional(self):
        memoria = amb.detalhar_dri_2023_ciclo_vida(
            30, "M", 65, 165, "inativo", "lactante",
            meses_posparto=4, tipo_amamentacao="exclusiva",
        )
        base = amb.calcular_dri_2023_adulto(30, "M", 65, 165, "inativo")
        self.assertAlmostEqual(memoria["resultado_kcal_dia"], base + 400)
        self.assertIn("+ 400", memoria["substituicao"])
        self.assertIn("adicional de lactação: 400", memoria["complemento"])

    def test_memoria_nao_contorna_entrada_invalida(self):
        with self.assertRaises(amb.ErroAmbulatorial):
            amb.detalhar_dri_2023_ciclo_vida(
                18, "H", 65, 165, "inativo", "nao_se_aplica"
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
