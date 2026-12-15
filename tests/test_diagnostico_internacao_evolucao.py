# -*- coding: utf-8 -*-
"""Contrato do campo de diagnóstico da internação na evolução nutricional."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestDiagnosticoInternacaoEvolucao(unittest.TestCase):
    def test_evolucao_tem_campo_proprio_persistido_e_recarregado(self):
        fonte = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        self.assertIn('self._secao(raiz, "Diagnóstico da internação")', fonte)
        self.assertIn("self.t_diagnostico_internacao = AutoGrowTextbox", fonte)
        self.assertIn('dados.get("diagnostico_internacao")', fonte)
        self.assertIn('"diagnostico_internacao": self.t_diagnostico_internacao.get(', fonte)

    def test_diagnostico_aparece_na_evolucao_gerada(self):
        import evolucao_nutricional as ev
        texto = ev.gerar_evolucao({
            "diagnostico_internacao": "Pneumonia adquirida na comunidade",
            "antropometria": {"data": "15/10/2026", "idade_anos": 50, "nao_realizada": True},
        })
        self.assertIn(
            "**Diagnóstico da internação:** Pneumonia adquirida na comunidade", texto
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
