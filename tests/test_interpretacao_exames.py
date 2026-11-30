"""Testes da interpretação de exames, sem dados de pacientes."""
import json
import tempfile
import unittest
from pathlib import Path

import interpretacao_exames as ie


class TestInterpretacaoExames(unittest.TestCase):
    def test_referencia_personalizada_prevalece_sobre_bandas(self):
        bandas = [{"valor_max": 5.7, "rotulo": "Normal"}, {"valor_max": None, "rotulo": "Elevado"}]
        self.assertEqual(ie.classificar_resultado(5.8, ref_min=4.0, ref_max=6.0,
                         bandas=bandas, referencia_personalizada=True), "Dentro da referência")
        self.assertEqual(ie.classificar_resultado(3.9, ref_min=4.0, ref_max=6.0,
                         bandas=bandas, referencia_personalizada=True), "Baixo")
        self.assertEqual(ie.classificar_resultado(6.1, ref_min=4.0, ref_max=6.0,
                         bandas=bandas, referencia_personalizada=True), "Elevado")

    def test_bandas_catalogo_preservam_classificacao(self):
        bandas = [{"valor_max": 5.7, "inclusivo": False, "rotulo": "Normal"},
                  {"valor_max": 6.5, "inclusivo": False, "rotulo": "Pré-diabetes"},
                  {"valor_max": None, "rotulo": "Sugestivo de diabetes"}]
        self.assertEqual(ie.classificar_resultado(5.6, bandas=bandas), "Normal")
        self.assertEqual(ie.classificar_resultado(6.0, bandas=bandas), "Pré-diabetes")
        self.assertEqual(ie.classificar_resultado(6.5, bandas=bandas), "Sugestivo de diabetes")

    def test_rejeita_intervalo_invertido(self):
        with self.assertRaises(ValueError):
            ie.classificar_resultado(5, ref_min=8, ref_max=3, referencia_personalizada=True)

    def test_recomendacoes_legado_e_catalogo(self):
        resultado = ie.recomendacoes_legado("EXM-GLICEMIA-DE-JEJUM", "Elevado")
        self.assertIn("Hemoglobina Glicada (HbA1c)", resultado[1])
        with tempfile.TemporaryDirectory() as tmp:
            arquivo = Path(tmp) / "regras.json"
            arquivo.write_text(json.dumps({"exames": [{"exame": "TSH",
                "complementares_na_lista": ["T4 Livre"], "regras": ["Investigar tireoide"]}]}), encoding="utf-8")
            cat = ie.recomendacoes_catalogo("TSH", arquivo)
            self.assertEqual(cat["exames"], ["T4 Livre"])
            self.assertEqual(cat["justificativas"], ["Investigar tireoide"])

    def test_referencias_historicas(self):
        refs = ie.referencias_legado()
        self.assertEqual(len(refs), 7)
        self.assertTrue(any("ADA 2024" == x[0] for x in refs))

    def test_faixas_historicas_do_prototipo_estao_disponiveis(self):
        texto = ie.referencia_historica_prototipo("EXM-GLICEMIA-DE-JEJUM")
        self.assertIn("100–125", texto)
        self.assertIn("≥ 126", texto)
        self.assertIn("EXM-HBA1C", ie.REFERENCIAS_HISTORICAS_PROTOTIPO)


if __name__ == "__main__":
    unittest.main()
