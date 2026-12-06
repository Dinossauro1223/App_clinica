"""Testes de contrato da visão geral orientada a tarefas do desktop."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestVisaoGeralDesktop(unittest.TestCase):
    def test_pagina_oferece_atalhos_reais_para_as_tres_areas(self):
        fonte = (ROOT / "inicio_ui.py").read_text(encoding="utf-8")
        for metodo in (
            "tela_pacientes", "tela_exames", "tela_mapa", "tela_mapa_graficos",
            "tela_suplementos", "tela_almoxarifado", "tela_gestao_alimentar_fichas",
            "tela_mobile", "tela_configuracoes",
        ):
            self.assertIn(metodo, fonte)
        for titulo in ("Gestão clínica", "Acompanhamento nutricional", "Gestão alimentar"):
            self.assertIn(titulo, fonte)

    def test_navegacao_principal_expoe_visao_geral(self):
        fonte = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('"Visão geral"', fonte)
        self.assertIn("def tela_inicio_painel(self):", fonte)
        self.assertIn("from inicio_ui import InicioUI", fonte)

    def test_dashboard_explica_o_limite_do_consumo_observado(self):
        fonte = (ROOT / "inicio_ui.py").read_text(encoding="utf-8")
        self.assertIn("retirada e devolução registrados", fonte)
        self.assertIn("não deve ser interpretado", fonte)


if __name__ == "__main__":
    unittest.main()
