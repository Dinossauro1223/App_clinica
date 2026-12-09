import unittest

from suplementos_planejamento import (
    calcular_previsao_metas_enteral,
    medidas_equivalentes,
    prever_volumes_enteral,
    volume_atual_por_oferta,
)


class TestPlanejamentoSuplementos(unittest.TestCase):
    def test_nao_projeta_sem_autorizacao_explicita(self):
        item = {"volume_inicial_ml": 100, "meta_ml_oferta": 200,
                "incremento_diario_ml": 30, "refeicoes": ["colacao"], "unidade": "ml"}
        self.assertIsNone(prever_volumes_enteral(item, "2026-12-09"))

    def test_projeta_dia_seguinte_segundo_dia_e_volume_faltante(self):
        item = {"volume_inicial_ml": 100, "meta_ml_oferta": 170,
                "incremento_diario_ml": 30, "data_inicio_evolucao": "2026-12-09",
                "refeicoes": ["colacao", "lanche"], "unidade": "ml",
                "progressao_autorizada": True}
        previsao = prever_volumes_enteral(item, "2026-12-09")
        self.assertEqual(previsao["volume_atual_ml_dia"], 200)
        self.assertEqual(previsao["volume_amanha_ml_dia"], 260)
        self.assertEqual(previsao["volume_depois_amanha_ml_dia"], 340)
        self.assertEqual(previsao["faltam_ml_dia"], 140)

    def test_volume_atual_respeita_dias_desde_inicio_e_limite(self):
        item = {"volume_inicial_ml": 100, "meta_ml_oferta": 160,
                "incremento_diario_ml": 30, "data_inicio_evolucao": "2026-12-07",
                "unidade": "ml", "progressao_autorizada": True}
        self.assertEqual(volume_atual_por_oferta(item, "2026-12-09"), 160)

    def test_converte_gramas_em_medidas_somente_com_referencia(self):
        self.assertEqual(medidas_equivalentes(15, 5), 3)
        self.assertIsNone(medidas_equivalentes(15, None))

    def test_calcula_prazos_energetico_e_proteico_separadamente(self):
        item = {"volume_inicial_ml": 100, "meta_ml_oferta": 190,
                "incremento_diario_ml": 30, "data_inicio_evolucao": "2026-12-09",
                "refeicoes": ["colacao"], "unidade": "ml",
                "progressao_autorizada": True, "qtd_dia": 100,
                "kcal_100": 100, "ptn_100": 10}
        resultado = calcular_previsao_metas_enteral([item], 160, 19, "2026-12-09")
        self.assertEqual(resultado["dias_kcal"], 2)
        self.assertEqual(resultado["dias_proteina"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
