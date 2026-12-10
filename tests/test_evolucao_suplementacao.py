import unittest
from evolucao_nutricional import gerar_evolucao_mapa

class TestEvolucaoSuplementacao(unittest.TestCase):
    def test_suplemento_mostra_medidas_frutas_refeicoes_e_adequacao(self):
        registro={
            "data":"2026-12-09","nome_paciente":"Paciente Teste","idade_anos":60,"via":"Oral",
            "consistencia":"Branda","peso_kg":60,"peso_origem":"A","altura_cm":160,
            "altura_origem":"A","imc_class":"Eutrofia","meta_kcal":1000,"meta_proteina_g":50,
            "obs_sim":"banana","obs_nao":"leite",
            "suplementos":[{
                "nome":"Tropic Soya pó","unidade":"g","qtd_dia":30,
                "gramas_por_medida":5,"rotulo_medida":"medida",
                "preparacoes":[{"dose":15,"refeicao":"Colação"},{"dose":15,"refeicao":"Lanche da tarde"}],
                "kcal_100":400,"ptn_100":20,"batido_fruta":True,
            }],
        }
        texto=gerar_evolucao_mapa(registro,data_iso="2026-12-09")
        self.assertIn("Preferências: banana",texto)
        self.assertIn("Aversões: leite",texto)
        self.assertIn("3 medidas (15 g) de Tropic Soya pó",texto)
        self.assertIn("batido com frutas",texto)
        self.assertIn("na colação e no lanche da tarde",texto)
        self.assertIn("12% das necessidades energéticas",texto)
        self.assertIn("12% das necessidades proteicas",texto)

    def test_indicacao_batido_com_fruta_nao_aparece_em_dieta_enteral(self):
        registro = {
            "data": "2026-12-09", "nome_paciente": "Paciente Teste", "via": "Enteral",
            "idade_anos": 60, "peso_kg": 60, "peso_origem": "A",
            "altura_cm": 160, "altura_origem": "A",
            "suplementos": [{
                "nome": "Fórmula enteral", "unidade": "ml", "qtd_dia": 100,
                "preparacoes": [{"dose": 100, "refeicao": "Colação"}],
                "batido_fruta": True,
            }],
        }
        texto = gerar_evolucao_mapa(registro, data_iso="2026-12-09")
        self.assertNotIn("batido com frutas", texto)


    def test_evolucao_mostra_volume_final_equivalente_que_falta_para_dose_tecnica(self):
        registro = {
            "data": "2026-12-09", "nome_paciente": "Paciente Teste",
            "idade_anos": 60, "via": "Oral",
            "peso_kg": 60, "peso_origem": "A",
            "altura_cm": 160, "altura_origem": "A",
            "suplementos": [{
                "nome": "Módulo proteico", "unidade": "g", "qtd_dia": 10,
                "gramas_por_medida": 5, "rotulo_medida": "medida dosadora",
                "dose_ref": 15, "unidade_dose_ref": "g", "volume_final_ref_ml": 200,
                "preparacoes": [{"dose": 10, "refeicao": "Colação"}],
            }],
        }
        texto = gerar_evolucao_mapa(registro, data_iso="2026-12-09")
        self.assertIn("2 medidas (10 g) de Módulo proteico", texto)
        self.assertIn("66,7 mL de volume final equivalente", texto)
        self.assertIn("dose técnica de 15 g", texto)
        self.assertIn("não a água adicional", texto)

    def test_previsao_e_regressao_somente_na_via_enteral(self):
        registro={
            "data":"2026-12-09","nome_paciente":"Paciente Teste","idade_anos":60,"via":"Enteral",
            "peso_kg":60,"peso_origem":"A","altura_cm":160,"altura_origem":"A","imc_class":"Eutrofia","meta_kcal":160,"meta_proteina_g":19,
            "suplementos":[{
                "nome":"Fórmula enteral","unidade":"ml","qtd_dia":100,
                "ml_oferta":100,"volume_inicial_ml":100,"meta_ml_oferta":190,
                "incremento_diario_ml":30,"data_inicio_evolucao":"2026-12-09",
                "progressao_autorizada":True,"refeicoes":["Colação"],
                "kcal_100":100,"ptn_100":10,"volume_anterior_ml":170,
                "motivo_regressao":"intolerância gastrointestinal",
            }],
        }
        texto=gerar_evolucao_mapa(registro,data_iso="2026-12-09")
        self.assertIn("Dieta enteral registrada:",texto)
        self.assertIn("Houve regressão da dieta enteral ofertada de 170 mL para 100 mL",texto)
        self.assertIn("devido ao seguinte motivo: intolerância gastrointestinal",texto)
        self.assertIn("130 mL no dia seguinte",texto)
        self.assertIn("160 mL no segundo dia seguinte",texto)
        self.assertIn("metas energéticas em 2 dias",texto)
        self.assertIn("metas proteicas em 3 dias",texto)

    def test_substituicao_mostra_formula_anterior_e_motivo(self):
        registro={
            "data":"2026-12-09","nome_paciente":"Paciente Teste","idade_anos":60,"via":"Enteral",
            "peso_kg":60,"peso_origem":"A","altura_cm":160,"altura_origem":"A","imc_class":"Eutrofia","suplementos":[{
                "nome":"Fórmula nova","unidade":"ml","qtd_dia":100,
                "preparacoes":[{"dose":100,"refeicao":"Colação"}],
                "suplemento_anterior":"Fórmula anterior",
                "motivo_substituicao":"baixa tolerância à fórmula anterior",
            }],
        }
        texto=gerar_evolucao_mapa(registro,data_iso="2026-12-09")
        self.assertIn("substituição da dieta enteral Fórmula anterior por Fórmula nova",texto)
        self.assertIn("baixa tolerância à fórmula anterior",texto)

if __name__=="__main__":
    unittest.main(verbosity=2)
