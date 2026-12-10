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
import unittest
from pathlib import Path

import evolucao_nutricional as ev


ROOT = Path(__file__).resolve().parents[1]


class TestComparacaoDietaOral(unittest.TestCase):
    def comparar(self, anterior, atual):
        return ev.comparar_dieta_oral(atual, anterior)

    def gerar_mapa(self, registro, **kwargs):
        registro = dict(registro)
        registro.setdefault("idade_anos", 50)
        registro.setdefault("altura_cm", 170)
        registro.setdefault("altura_origem", "A")
        registro.setdefault("peso_kg", 70)
        registro.setdefault("peso_origem", "A")
        return ev.gerar_evolucao_mapa(registro, **kwargs)

    def test_evolucao_de_consistencia(self):
        texto = self.comparar(
            {"via": "Oral", "consistencia": "Pastosa"},
            {"via": "Oral", "consistencia": "Branda"},
        )
        self.assertEqual(texto, "Dieta oral: Pastosa → Branda (evolução da consistência).")

    def test_regressao_de_consistencia(self):
        texto = self.comparar(
            {"via": "Oral", "consistencia": "Branda"},
            {"via": "Oral", "consistencia": "Pastosa"},
        )
        self.assertEqual(texto, "Dieta oral: Branda → Pastosa (regressão da consistência).")

    def test_consistencia_mantida(self):
        texto = self.comparar(
            {"via": "Oral", "consistencia": "Líquida"},
            {"via": "Oral", "consistencia": "Líquida"},
        )
        self.assertEqual(texto, "Dieta oral mantida: Líquida.")

    def test_direcao_desconhecida_nao_e_inventada(self):
        texto = self.comparar(
            {"via": "Oral", "consistencia": "Texturizada especial"},
            {"via": "Oral", "consistencia": "Branda"},
        )
        self.assertIn("direção não classificada", texto)

    def test_mudanca_de_via_nao_e_rotulada_como_regressao_de_consistencia(self):
        texto = self.comparar(
            {"via": "Oral", "consistencia": "Branda"},
            {"via": "Enteral", "consistencia": None},
        )
        self.assertEqual(texto, "Dieta oral suspensa; mudança registrada para dieta enteral.")

    def test_retorno_a_via_oral(self):
        texto = self.comparar(
            {"via": "Enteral", "consistencia": None},
            {"via": "Oral", "consistencia": "Pastosa"},
        )
        self.assertEqual(texto, "Retorno à via oral; consistência atual: Pastosa.")

    def test_volume_enteral_real_maior_menor_igual(self):
        anterior = {"volume_administrado_ml": 600, "volume_calculavel": True}
        atual_maior = {"volume_administrado_ml": 800, "volume_calculavel": True}
        atual_menor = {"volume_administrado_ml": 400, "volume_calculavel": True}
        atual_igual = {"volume_administrado_ml": 600, "volume_calculavel": True}
        self.assertIn("progressão da dieta enteral",
                      ev.comparar_volume_enteral_real(atual_maior, anterior, 10, 10))
        self.assertIn("regressão da dieta enteral",
                      ev.comparar_volume_enteral_real(atual_menor, anterior, 10, 10))
        self.assertIn("manutenção do volume administrado",
                      ev.comparar_volume_enteral_real(atual_igual, anterior, 10, 10))

    def test_volume_enteral_nao_compara_ausencia_zero_pendente_ou_formula_diferente(self):
        valido = {"volume_administrado_ml": 600, "volume_calculavel": True}
        self.assertIsNone(ev.comparar_volume_enteral_real(None, valido, 10, 10))
        self.assertIsNone(ev.comparar_volume_enteral_real(
            {"volume_administrado_ml": 0, "volume_calculavel": True}, valido, 10, 10
        ))
        self.assertIsNone(ev.comparar_volume_enteral_real(
            {"volume_administrado_ml": 700, "volume_calculavel": False}, valido, 10, 10
        ))
        self.assertIn("não são comparáveis",
                      ev.comparar_volume_enteral_real(valido, valido, 11, 10))

    def test_evolucao_mostra_prescricao_e_volume_real_sem_prever_incremento(self):
        registro = {
            "nome_paciente": "Paciente Enteral", "via": "Enteral",
            "peso_kg": 60, "meta_kcal": 1800, "meta_proteina_g": 75,
            "suplementos": [{
                "id_suplemento": 10, "nome": "Fórmula X", "unidade": "ml",
                "qtd_dia": 800, "refeicoes": ["desjejum", "almoco"],
                "kcal_100": 100, "ptn_100": 4,
            }],
        }
        anterior = {
            "via": "Enteral",
            "suplementos": [{
                "id_suplemento": 10, "nome": "Fórmula X", "unidade": "ml",
                "qtd_dia": 700, "refeicoes": ["desjejum", "almoco"],
            }],
        }
        texto = self.gerar_mapa(
            registro, data_iso="2026-12-09", registro_anterior=anterior,
            administracao_real={"volume_administrado_ml": 800, "volume_calculavel": True,
                                "administracoes_pendentes": []},
            administracao_anterior_real={"volume_administrado_ml": 600, "volume_calculavel": True,
                                         "administracoes_pendentes": []},
        )
        self.assertIn("800 mL", texto)
        self.assertIn("600 mL no dia anterior", texto)
        self.assertIn("progressão da dieta enteral", texto)
        self.assertNotIn("30–40 mL/dia", texto)
        self.assertNotIn("30 a 40 mL/dia", texto)

    def test_citacao_dri_na_meta_energetica_sem_meta_proteica(self):
        texto = self.gerar_mapa({
            "nome_paciente": "Paciente Teste", "via": "Oral",
            "peso_kg": 70, "meta_kcal": 1900,
        }, data_iso="2026-12-09", metodo_energetico="DRI 2023 (EER)",
           descricao_metodo="EER calculada conforme DRI 2023.")
        self.assertIn("EER calculada conforme DRI 2023. [1]", texto)
        self.assertIn("[1] NATIONAL ACADEMIES OF SCIENCES", texto)

    def test_nrs_e_glim_recebem_citacoes_e_referencias_no_texto(self):
        texto = self.gerar_mapa({
            "nome_paciente": "Paciente Teste", "via": "Oral",
            "nrs2002_json": {"rotulo": "Risco nutricional"},
            "avaliacao_json": {"classe": "Desnutrição pelo GLIM", "dados": {}},
        }, data_iso="2026-12-09")
        self.assertIn("Triagem NRS-2002: Risco nutricional [1]", texto)
        self.assertIn("Avaliação antropométrica: Desnutrição pelo GLIM [2] [3]", texto)
        self.assertIn("[1] KONDRUP, Jens", texto)
        self.assertIn("[2] CEDERHOLM, Tommy", texto)
        self.assertIn("[3] JENSEN, Gordon L.", texto)

    def test_preferencias_e_aversoes_sao_rotulos_separados(self):
        texto = self.gerar_mapa({
            "nome_paciente": "Paciente Teste", "via": "Oral",
            "obs_sim": "gosta de frutas", "obs_nao": "recusa leite",
        }, data_iso="2026-12-09")
        self.assertIn("Preferências: gosta de frutas", texto)
        self.assertIn("Aversões: recusa leite", texto)
        self.assertNotIn("Aceita:", texto)
        self.assertNotIn("Não aceita:", texto)

    def test_preferencias_e_aversoes_independentes_com_campos_vazios(self):
        casos = [
            ({"obs_sim": "Prefere frutas", "obs_nao": ""}, "Preferências: Prefere frutas", ("Aversões:",)),
            ({"obs_sim": "", "obs_nao": "Evita leite"}, "Aversões: Evita leite", ("Preferências:",)),
            ({"obs_sim": "", "obs_nao": ""}, None, ("Preferências:", "Aversões:")),
        ]
        for campos, esperado, ausentes in casos:
            with self.subTest(campos=campos):
                texto = self.gerar_mapa({
                    "nome_paciente": "Paciente Teste", "via": "Oral", **campos,
                }, data_iso="2026-12-09")
                if esperado:
                    self.assertIn(esperado, texto)
                for ausente in ausentes:
                    self.assertNotIn(ausente, texto)

    def test_consistencia_legada_nao_aparece_em_enteral_ou_zero(self):
        for via in ("Enteral", "Zero"):
            texto = self.gerar_mapa({
                "nome_paciente": "Paciente Teste", "via": via,
                "consistencia": "Pastosa",
            }, data_iso="2026-12-09")
            self.assertNotIn("Dieta oral ofertada", texto)
            self.assertNotIn("Pastosa", texto)

    def test_evolucao_automatica_nao_usa_leito_para_comparar_dias(self):
        fonte = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn("mdb.registro_paciente_em_data(", fonte)
        self.assertIn("registro_anterior=registro_anterior", fonte)
        self.assertIn("monitoramento_enteral.resumir_administracoes_dia(", fonte)
        self.assertIn('id_registro_mapa=registro_atual_salvo["id_registro"]', fonte)
        self.assertIn('id_registro_mapa=registro_anterior["id_registro"]', fonte)
        db = (ROOT / "mapa_db.py").read_text(encoding="utf-8")
        self.assertIn("WHERE id_paciente=? AND data=?", db)
        self.assertIn("ORDER BY COALESCE(atualizado_em, criado_em, '') DESC, id_registro DESC", db)

    def test_mudar_para_via_nao_oral_limpa_e_desabilita_consistencia(self):
        fonte = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn('self.seg_cons.set("")', fonte)
        self.assertIn('self.seg_cons.configure(state="disabled")', fonte)
        self.assertIn('"consistencia": (self.seg_cons.get() or None) if self.seg_via.get() == "Oral" else None', fonte)
        self.assertIn('"consistencia": (self.seg_cons.get() or None) if self.seg_via.get() == "Oral" else None', fonte)


if __name__ == "__main__":
    unittest.main(verbosity=2)
