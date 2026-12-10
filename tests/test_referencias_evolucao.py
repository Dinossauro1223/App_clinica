# -*- coding: utf-8 -*-
import unittest

from evolucao_nutricional import gerar_evolucao_mapa


class TestReferenciasEvolucao(unittest.TestCase):
    def base(self, **extra):
        registro = {
            "data": "2026-12-09",
            "nome_paciente": "Paciente Teste",
            "peso_kg": 60,
            "peso_origem": "A",
            "altura_cm": 165,
            "altura_origem": "A",
            "via": "Oral",
        }
        registro.update(extra)
        return registro

    def test_dri_2023_cita_a_publicacao_eer_utilizada(self):
        texto = gerar_evolucao_mapa(
            self.base(meta_kcal=1800, meta_proteina_g=75, idade_anos=35),
            data_iso="2026-12-09",
            metodo_energetico="DRI 2023 (EER)",
            descricao_metodo="EER: equação de adulto, PAL informado.",
        )
        self.assertIn("DRI 2023 (EER) [1]", texto)
        self.assertIn("Referências utilizadas:", texto)
        self.assertIn("10.17226/26818", texto)

    def test_nrs_e_oms_pediatrica_adicionam_somente_fontes_utilizadas(self):
        texto = gerar_evolucao_mapa(
            self.base(
                idade_anos=2,
                idade_meses=0,
                nrs2002_json={"rotulo": "Risco nutricional"},
                pediatria_oms_json={"resultados": {"imc_idade": {"status": "calculado"}}},
            ),
            data_iso="2026-12-09",
        )
        self.assertIn("Triagem NRS-2002: Risco nutricional [1]", texto)
        self.assertIn("referência OMS 2006 [2]", texto)
        self.assertIn("10.1016/S0261-5614(02)00214-5", texto)
        self.assertIn("WHO Child Growth Standards", texto)
        self.assertNotIn("Growth reference for school-aged", texto)

    def test_oms_2007_e_selecionada_a_partir_de_61_meses(self):
        texto = gerar_evolucao_mapa(
            self.base(
                idade_anos=10,
                idade_meses=0,
                pediatria_oms_json={"resultados": {"imc_idade": {"status": "calculado"}}},
            ),
            data_iso="2026-12-09",
        )
        self.assertIn("referência OMS 2007 [1]", texto)
        self.assertIn("10.2471/BLT.07.043497", texto)
        self.assertNotIn("WHO Child Growth Standards", texto)

    def test_imc_adulto_cita_who_2000(self):
        texto = gerar_evolucao_mapa(
            self.base(idade_anos=35, imc_class="Eutrofia"),
            data_iso="2026-12-09",
        )
        self.assertIn("Eutrofia [1]", texto)
        self.assertIn("WHO Technical Report Series 894", texto)

    def test_avaliacao_antropometrica_adulta_cita_who_1995(self):
        texto = gerar_evolucao_mapa(
            self.base(idade_anos=35, avaliacao_json={"classe": "Adequado"}),
            data_iso="2026-12-09",
        )
        self.assertIn("Avaliação antropométrica: Adequado [1]", texto)
        self.assertIn("WHO Technical Report Series, 854", texto)

    def test_imc_idoso_respeita_criterio_lipschitz_ou_opas(self):
        lipschitz = gerar_evolucao_mapa(
            self.base(idade_anos=70, criterio_idoso="lipschitz", avaliacao_json={"classe": "Adequado"}),
            data_iso="2026-12-09",
        )
        opas = gerar_evolucao_mapa(
            self.base(idade_anos=70, criterio_idoso="opas", avaliacao_json={"classe": "Adequado"}),
            data_iso="2026-12-09",
        )
        self.assertIn("LIPSCHITZ, David A.", lipschitz)
        self.assertIn("ORGANIZAÇÃO PAN-AMERICANA", opas)

    def test_glim_cita_consenso_original_e_atualizacao(self):
        texto = gerar_evolucao_mapa(
            self.base(idade_anos=40, avaliacao_json={"classe": "GLIM — desnutrição moderada"}),
            data_iso="2026-12-09",
        )
        self.assertIn("10.1016/j.clnu.2018.08.002", texto)
        self.assertIn("10.1002/jpen.2756", texto)
        self.assertNotIn("WHO Technical Report Series 894", texto)

    def test_formula_de_bolso_sem_fonte_cadastrada_sinaliza_revisao(self):
        texto = gerar_evolucao_mapa(
            self.base(meta_kcal=1800, meta_proteina_g=75),
            data_iso="2026-12-09",
            metodo_energetico="Fórmula de bolso",
        )
        self.assertIn("Fundamentação bibliográfica pendente", texto)
        self.assertNotIn("Referências utilizadas:", texto)

    def test_fontes_nao_utilizadas_nao_aparecem(self):
        texto = gerar_evolucao_mapa(self.base(idade_anos=40), data_iso="2026-12-09")
        self.assertNotIn("Referências utilizadas:", texto)
        self.assertNotIn("10.17226/26818", texto)


if __name__ == "__main__":
    unittest.main(verbosity=2)
