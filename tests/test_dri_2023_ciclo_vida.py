"""Testes das equações EER DRI 2023 por fase reprodutiva."""
import unittest

import ambulatorial as amb


class TestDRI2023CicloVida(unittest.TestCase):
    def setUp(self):
        self.base = amb.calcular_dri_2023_adulto(30, "M", 65, 165, "pouco_ativo")

    def test_mulher_deve_informar_condicao_reprodutiva(self):
        with self.assertRaisesRegex(amb.ErroAmbulatorial, "gestante, lactante"):
            amb.calcular_dri_2023_ciclo_vida(30, "M", 65, 165, "inativo", "")


    def test_mulher_nao_recebe_padrao_nao_se_aplica_sem_escolha_explicita(self):
        with self.assertRaisesRegex(amb.ErroAmbulatorial, "gestante, lactante"):
            amb.calcular_dri_2023_ciclo_vida(30, "M", 65, 165, "inativo")

    def test_nao_se_aplica_usa_eer_adulta_feminina(self):
        resultado = amb.calcular_dri_2023_ciclo_vida(
            30, "M", 65, 165, "pouco_ativo", "não se aplica"
        )
        self.assertAlmostEqual(resultado, self.base)

    def test_primeiro_trimestre_usa_equacao_nao_gestante(self):
        resultado = amb.calcular_dri_2023_ciclo_vida(
            30, "M", 65, 165, "pouco_ativo",
            "gestante", semanas_gestacao=13,
        )
        self.assertAlmostEqual(resultado, self.base)

    def test_segundo_trimestre_exige_imc_pre_gestacional_e_aplica_deposicao(self):
        with self.assertRaisesRegex(amb.ErroAmbulatorial, "IMC pré-gestacional"):
            amb.calcular_dri_2023_ciclo_vida(
                30, "M", 65, 165, "pouco_ativo",
                "gestante", semanas_gestacao=20,
            )
        resultado = amb.calcular_dri_2023_ciclo_vida(
            30, "M", 65, 165, "pouco_ativo",
            "gestante", semanas_gestacao=20, imc_pre_gestacional="eutrofia",
        )
        esperado = 693.35 - (2.04 * 30) + (5.73 * 165) + (10.20 * 65) + (9.16 * 20) + 200
        self.assertAlmostEqual(resultado, esperado)

    def test_deposicao_gestacional_muda_conforme_imc_pre_gestacional(self):
        valores = {
            categoria: amb.calcular_dri_2023_ciclo_vida(
                30, "M", 65, 165, "ativo", "gestante",
                semanas_gestacao=30, imc_pre_gestacional=categoria,
            )
            for categoria in ("baixo_peso", "eutrofia", "sobrepeso", "obesidade")
        }
        self.assertAlmostEqual(valores["baixo_peso"] - valores["eutrofia"], 100)
        self.assertAlmostEqual(valores["eutrofia"] - valores["sobrepeso"], 50)
        self.assertAlmostEqual(valores["sobrepeso"] - valores["obesidade"], 200)

    def test_lactacao_exclusiva_zero_a_seis_meses_acrescenta_400(self):
        resultado = amb.calcular_dri_2023_ciclo_vida(
            30, "M", 65, 165, "inativo", "lactante",
            meses_posparto=6, tipo_amamentacao="exclusiva",
        )
        base = amb.calcular_dri_2023_adulto(30, "M", 65, 165, "inativo")
        self.assertAlmostEqual(resultado, base + 400)

    def test_lactacao_parcial_sete_a_doze_meses_acrescenta_380(self):
        base = amb.calcular_dri_2023_adulto(30, "M", 65, 165, "ativo")
        resultado = amb.calcular_dri_2023_ciclo_vida(
            30, "M", 65, 165, "ativo", "lactante",
            meses_posparto=8, tipo_amamentacao="parcial",
        )
        self.assertAlmostEqual(resultado, base + 380)

    def test_nao_extrapola_combinacoes_de_lactacao_fora_da_tabela(self):
        with self.assertRaisesRegex(amb.ErroAmbulatorial, "não cobre"):
            amb.calcular_dri_2023_ciclo_vida(
                30, "M", 65, 165, "inativo", "lactante",
                meses_posparto=8, tipo_amamentacao="exclusiva",
            )

    def test_equacao_nao_aceita_gestacao_em_homem(self):
        with self.assertRaisesRegex(amb.ErroAmbulatorial, "sexo feminino"):
            amb.calcular_dri_2023_ciclo_vida(
                30, "H", 65, 165, "inativo", "gestante", semanas_gestacao=22
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
