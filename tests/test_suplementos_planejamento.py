import unittest
from suplementos_planejamento import calcular_previsao_metas_enteral, medidas_equivalentes, ml_equivalente_faltante, prever_volumes_enteral, volume_atual_por_oferta

class TestPlanejamentoSuplementos(unittest.TestCase):
    def test_nao_projeta_sem_autorizacao(self):
        item={"volume_inicial_ml":100,"meta_ml_oferta":200,"incremento_diario_ml":30,
              "refeicoes":["colacao"],"unidade":"ml"}
        self.assertIsNone(prever_volumes_enteral(item,"2026-12-09"))

    def test_preve_amanha_depois_e_volume_faltante(self):
        item={"volume_inicial_ml":100,"meta_ml_oferta":170,"incremento_diario_ml":30,
              "data_inicio_evolucao":"2026-12-09","refeicoes":["colacao","lanche"],
              "unidade":"ml","progressao_autorizada":True}
        p=prever_volumes_enteral(item,"2026-12-09")
        self.assertEqual((p["volume_atual_ml_dia"],p["volume_amanha_ml_dia"],p["volume_depois_amanha_ml_dia"],p["faltam_ml_dia"]),(200,260,340,140))

    def test_volume_atual_respeita_data_e_meta(self):
        item={"volume_inicial_ml":100,"meta_ml_oferta":160,"incremento_diario_ml":30,
              "data_inicio_evolucao":"2026-12-07","unidade":"ml","progressao_autorizada":True}
        self.assertEqual(volume_atual_por_oferta(item,"2026-12-09"),160)

    def test_converte_gramas_em_medidas(self):
        self.assertEqual(medidas_equivalentes(15,5),3)
        self.assertIsNone(medidas_equivalentes(15,None))


    def test_converte_gramatura_faltante_em_volume_final_equivalente(self):
        self.assertEqual(ml_equivalente_faltante(10, 15, "g", 200), 66.67)
        self.assertEqual(ml_equivalente_faltante(15, 15, "g", 200), 0)
        self.assertIsNone(ml_equivalente_faltante(10, 15, "ml", 200))
        self.assertIsNone(ml_equivalente_faltante(10, None, "g", 200))

    def test_prazos_energetico_e_proteico_sao_separados(self):
        item={"volume_inicial_ml":100,"meta_ml_oferta":190,"incremento_diario_ml":30,
              "data_inicio_evolucao":"2026-12-09","refeicoes":["colacao"],"unidade":"ml",
              "progressao_autorizada":True,"qtd_dia":100,"kcal_100":100,"ptn_100":10}
        p=calcular_previsao_metas_enteral([item],160,19,"2026-12-09")
        self.assertEqual(p["dias_kcal"],2)
        self.assertEqual(p["dias_proteina"],3)

if __name__=="__main__":
    unittest.main(verbosity=2)
