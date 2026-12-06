# -*- coding: utf-8 -*-
import unittest

import mapa_apresentacao as mpa


class TestApresentacaoAntropometrica(unittest.TestCase):
    def test_mostra_fontes_e_todas_as_medidas_informadas(self):
        linhas = mpa.texto_antropometria({
            "altura_cm": 168, "altura_origem": "E",
            "peso_kg": 62.5, "peso_origem": "I",
            "aj_cm": 52, "aj_origem": "A",
            "pp_cm": 31, "pp_origem": "I",
            "pb_cm": 27, "pb_origem": "A",
            "imc": 22.1, "imc_class": "Eutrofia",
        })
        texto = " | ".join(linhas)
        for trecho in ("Altura:", "Estimada", "Peso:", "Referida",
                       "AJ:", "Aferida", "PP:", "PB:", "IMC:", "Eutrofia"):
            self.assertIn(trecho, texto)

    def test_nao_reclassifica_origem_legacy_real_como_aferida(self):
        self.assertIn("não diferenciada", mpa.origem_medida("R"))
        self.assertEqual(mpa.origem_medida("A"), "Aferida")

    def test_meta_proteica_em_g_por_kg_usa_peso_ajustado_salvo(self):
        texto = " ".join(mpa.texto_metas({
            "peso_kg": 80, "meta_proteina_g": 96,
            "avaliacao_json": {"resultado": {"ajustado": 64}},
        }))
        self.assertIn("96 g/dia", texto)
        self.assertIn("1,5 g/kg/dia", texto)

    def test_meta_proteica_nao_calcula_gkg_sem_peso_valido(self):
        texto = " ".join(mpa.texto_metas({
            "peso_kg": 64, "meta_proteina_g": 96,
            "avaliacao_json": {"resultado": {"amputacao_valida": False}},
        }))
        self.assertIn("não calculável", texto)

    def test_funcao_intestinal_e_preferencias_sao_explicitas(self):
        self.assertEqual(mpa.texto_funcao_intestinal({"fi_estado": "A", "fi_dias_ausente": 2}),
                         "Ausente · 2 dia(s)")
        self.assertEqual(mpa.texto_funcao_intestinal({}), "Não informado")
        preferencias = mpa.texto_preferencias({"obs_sim": "Mamão", "obs_nao": "Beterraba"})
        self.assertIn("Prefere consumir: Mamão", preferencias)
        self.assertIn("Não gosta de consumir: Beterraba", preferencias)


if __name__ == "__main__":
    unittest.main(verbosity=2)
