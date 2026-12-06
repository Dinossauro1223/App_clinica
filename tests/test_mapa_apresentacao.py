# -*- coding: utf-8 -*-
"""Contratos do resumo clínico compartilhado por mapa, PDF e XLSX."""
import unittest
from unittest.mock import patch

import mapa_apresentacao as mpa


class TestApresentacaoAntropometrica(unittest.TestCase):
    def test_origens_individuais_e_todas_as_medidas(self):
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

    def test_real_legado_nao_e_reclassificado_como_aferido(self):
        self.assertIn("não diferenciada", mpa.origem_medida("R"))
        self.assertEqual(mpa.origem_medida("A"), "Aferida")
        self.assertEqual(mpa.origem_medida("F"), "Referida")

    def test_meta_proteica_usa_peso_ajustado_salvo(self):
        texto = " ".join(mpa.texto_metas({
            "peso_kg": 80, "meta_proteina_g": 96,
            "avaliacao_json": {"resultado": {"ajustado": 64}},
        }))
        self.assertIn("96 g/dia", texto)
        self.assertIn("1,5 g/kg/dia", texto)

    def test_nao_calcula_gkg_quando_peso_e_invalido_por_amputacao(self):
        texto = " ".join(mpa.texto_metas({
            "peso_kg": 64, "meta_proteina_g": 96,
            "avaliacao_json": {"resultado": {"amputacao_valida": False}},
        }))
        self.assertIn("não calculável", texto)

    def test_funcao_intestinal_e_preferencias_sao_explicitas(self):
        self.assertEqual(
            mpa.texto_funcao_intestinal({"fi_estado": "A", "fi_dias_ausente": 2}),
            "Ausente · 2 dia(s)",
        )
        self.assertEqual(mpa.texto_funcao_intestinal({}), "Não informado")
        preferencias = mpa.texto_preferencias({"obs_sim": "Mamão", "obs_nao": "Beterraba"})
        self.assertIn("Prefere consumir: Mamão", preferencias)
        self.assertIn("Não gosta de consumir: Beterraba", preferencias)


class TestCalculoAdequacao(unittest.TestCase):
    def test_via_zero_nao_apresenta_adequacao_ficticia(self):
        resultado = mpa.calcular_adequacao({
            "via": "Zero", "meta_kcal": 1800, "meta_proteina_g": 90
        })
        self.assertEqual(resultado["status"], "nao_aplicavel")

    def test_oral_com_consistencia_nao_livre_fica_pendente(self):
        resultado = mpa.calcular_adequacao({
            "via": "Oral", "consistencia": "Pastosa",
            "meta_kcal": 1800, "meta_proteina_g": 90,
        }, db_path="nao_usar_banco.db")
        self.assertEqual(resultado["status"], "pendente")

    def test_enteral_prescrita_sem_composicao_nao_inventa_aporte(self):
        with patch("suplementos_calculos.calcular_oferta", return_value={
            "totais": {"kcal_100": None, "ptn_100": None},
            "percentual_meta_kcal": None, "percentual_meta_proteina": None,
            "pendencias": ["composição técnica ausente"],
        }):
            resultado = mpa.calcular_adequacao({
                "via": "Enteral", "meta_kcal": 1800, "meta_proteina_g": 90,
                "peso_kg": 60, "suplementos": [{"nome": "Fórmula", "qtd_dia": 100}],
            })
        self.assertEqual(resultado["status"], "incompleto")
        self.assertIsNone(resultado["kcal_dia"])
        self.assertTrue(any("pendente" in linha for linha in resultado["linhas"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
