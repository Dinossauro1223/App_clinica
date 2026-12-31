import json
import unittest

from evolucao_nutricional import gerar_evolucao_mapa, _referencia_para_vancouver


class TestReferenciasEvolucao(unittest.TestCase):
    def base(self, **extra):
        registro = {
            "data": "2026-12-09", "nome_paciente": "Paciente Teste",
            "peso_kg": 60, "peso_origem": "A",
            "altura_cm": 165, "altura_origem": "A", "via": "Oral",
        }
        registro.update(extra)
        return registro

    def test_dri_2023_cita_a_publicacao_eer_utilizada(self):
        texto = gerar_evolucao_mapa(
            self.base(meta_kcal=1800, meta_proteina_g=75, idade_anos=35),
            data_iso="2026-12-09", metodo_energetico="DRI 2023 (EER)",
            descricao_metodo="EER: equação de adulto, PAL informado.",
        )
        self.assertIn("DRI 2023 (EER) [1]", texto)
        self.assertIn("Referências utilizadas:", texto)
        self.assertIn("10.17226/26818", texto)

    def test_nrs_e_oms_pediatrica_adicionam_somente_fontes_utilizadas(self):
        texto = gerar_evolucao_mapa(
            self.base(
                idade_anos=2, idade_meses=0,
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
                idade_anos=10, idade_meses=0,
                pediatria_oms_json={"resultados": {"imc_idade": {"status": "calculado"}}},
            ),
            data_iso="2026-12-09",
        )
        self.assertIn("referência OMS 2007 [1]", texto)
        self.assertIn("10.2471/BLT.07.043497", texto)
        self.assertNotIn("WHO child growth standards:", texto)

    def test_imc_adulto_cita_who_2000(self):
        texto = gerar_evolucao_mapa(
            self.base(idade_anos=35, avaliacao_json={"classe": "Eutrofia"}),
            data_iso="2026-12-09",
        )
        self.assertIn("Avaliação antropométrica: Eutrofia [1]", texto)
        self.assertIn("WHO Technical Report Series 894", texto)

    def test_imc_com_18_anos_usa_referencia_oms_2007(self):
        texto = gerar_evolucao_mapa(
            self.base(idade_anos=18, avaliacao_json={"classe": "Eutrofia"}),
            data_iso="2026-12-09",
        )
        self.assertIn("Avaliação antropométrica: Eutrofia [1]", texto)
        self.assertIn("10.2471/BLT.07.043497", texto)
        self.assertNotIn("WHO Technical Report Series 894", texto)

    def test_imc_a_partir_de_19_anos_usa_referencia_adulta(self):
        texto = gerar_evolucao_mapa(
            self.base(idade_anos=19, avaliacao_json={"classe": "Eutrofia"}),
            data_iso="2026-12-09",
        )
        self.assertIn("WHO Technical Report Series 894", texto)
        self.assertNotIn("10.2471/BLT.07.043497", texto)

    def test_formula_de_bolso_cita_espen_hospitalar(self):
        texto = gerar_evolucao_mapa(
            self.base(meta_kcal=1800, meta_proteina_g=75),
            data_iso="2026-12-09", metodo_energetico="Fórmula de bolso",
        )
        self.assertIn("Fórmula de bolso [1]", texto)
        self.assertIn("Referências utilizadas:", texto)
        self.assertIn("10.1016/j.clnu.2021.09.039", texto)

    def test_equacoes_adultas_citam_a_referencia_correspondente(self):
        casos = (
            ("Harris-Benedict (1919)", "A biometric study of basal metabolism in man"),
            ("Mifflin-St Jeor (1990)", "10.1093/ajcn/51.2.241"),
            ("Cunningham (1980)", "10.1093/ajcn/33.11.2372"),
        )
        for metodo, referencia in casos:
            with self.subTest(metodo=metodo):
                texto = gerar_evolucao_mapa(
                    self.base(meta_kcal=1800, meta_proteina_g=75),
                    data_iso="2026-12-09", metodo_energetico=metodo,
                    descricao_metodo=f"{metodo}: equação aplicada.",
                )
                self.assertIn(metodo + " [1]", texto)
                self.assertIn(referencia, texto)
                self.assertIn("Referências utilizadas:", texto)

    def test_referencia_legada_abnt_e_normalizada_para_vancouver(self):
        legado = (
            "VOLKERT, Dorothee et al. ESPEN practical guideline: Clinical nutrition and "
            "hydration in geriatrics. Clinical Nutrition, v. 41, p. 958-989, 2022. "
            "DOI: 10.1016/j.clnu.2022.01.024."
        )
        referencia = _referencia_para_vancouver(legado)
        self.assertIn("Volkert D, et al.", referencia)
        self.assertIn("Clinical Nutrition. 2022;41:958-989.", referencia)
        self.assertIn("doi: 10.1016/j.clnu.2022.01.024", referencia)
        self.assertNotIn(", v.", referencia)
        self.assertNotIn(", p.", referencia)

    def test_fontes_nao_utilizadas_nao_aparecem(self):
        texto = gerar_evolucao_mapa(self.base(idade_anos=40), data_iso="2026-12-09")
        self.assertNotIn("Referências utilizadas:", texto)
        self.assertNotIn("10.17226/26818", texto)


if __name__ == "__main__":
    unittest.main(verbosity=2)
