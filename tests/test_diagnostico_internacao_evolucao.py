# -*- coding: utf-8 -*-
"""Garante que a etapa de evolução não solicite diagnóstico médico de internação."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestDiagnosticoInternacaoEvolucao(unittest.TestCase):
    def test_quadro_de_diagnostico_da_internacao_foi_removido(self):
        fonte = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        self.assertNotIn('self._secao(raiz, "Diagnóstico da internação")', fonte)
        self.assertNotIn("self.t_diagnostico_internacao", fonte)
        self.assertNotIn('dados.get("diagnostico_internacao")', fonte)
        self.assertNotIn('"diagnostico_internacao": self.t_diagnostico_internacao.get(', fonte)

    def test_diagnostico_legado_nao_aparece_na_evolucao_gerada(self):
        import evolucao_nutricional as ev
        texto = ev.gerar_evolucao({
            "diagnostico_internacao": "Pneumonia adquirida na comunidade",
            "antropometria": {"data": "15/10/2026", "idade_anos": 50, "nao_realizada": True},
        })
        self.assertNotIn("Diagnóstico da internação", texto)
        self.assertNotIn("Pneumonia adquirida na comunidade", texto)


if __name__ == "__main__":
    unittest.main(verbosity=2)
