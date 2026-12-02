"""Regression tests for the nutrition-map editor and supplement contribution display."""
from pathlib import Path
import unittest

import suplementos_calculos as sc

ROOT = Path(__file__).resolve().parents[1]


class TestMapaNutricionalEditor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")

    def test_editor_uses_wide_panel_and_keeps_patient_identification_direct(self):
        self.assertIn("def __init__(self, ui, titulo, geometria, largura=520, painel_ja_aberto=False):", self.source)
        self.assertIn("super().__init__(ui, titulo, \"860x780\", largura=760, painel_ja_aberto=painel_ja_aberto)", self.source)
        self.assertIn('placeholder_text="Nome completo do paciente"', self.source)
        self.assertIn('_btn(l, "Buscar cadastrado"', self.source)
        self.assertNotIn("Confirmar nome", self.source)
        self.assertNotIn("def _confirmar_nome(self):", self.source)
        self.assertIn("def _salvar(self, manter_aberto=False):", self.source)

    def test_supplement_table_shows_individual_energy_and_protein_contributions(self):
        self.assertIn('columns=("mod", "nome", "qtd", "kcal", "meta_kcal", "ptn", "meta_ptn")', self.source)
        self.assertIn('"kcal/dia"', self.source)
        self.assertIn('"% meta kcal"', self.source)
        self.assertIn('"PTN g/dia"', self.source)
        self.assertIn('"% meta PTN"', self.source)
        self.assertIn("aporte = sc.calcular_oferta([s]", self.source)
        self.assertIn("self._atualizar_sup()", self.source)

    def test_add_supplement_requires_a_valid_daily_dose_and_unit(self):
        self.assertIn("Informe a quantidade diária para calcular o aporte nutricional.", self.source)
        self.assertIn("if qtd is None or qtd <= 0:", self.source)
        self.assertIn('if unidade not in ("ml", "g"):', self.source)


    def test_mapa_ui_desconta_cardapio_sem_sal_antes_de_calcular_suplementos(self):
        self.assertIn("def _metas_para_suplementacao", self.source)
        self.assertIn('consistencia != "Livre"', self.source)
        self.assertIn('publico_ficha == "paciente_sem_sal"', self.source)
        self.assertIn('if pendencias_fichas:', self.source)
        self.assertIn("ga.calcular_adequacao_oral", self.source)
        self.assertIn("meta_kcal=meta_kcal_suplementar", self.source)
        self.assertIn("meta_proteina_g=meta_ptn_suplementar", self.source)
        self.assertIn("Total alimentação + suplementação", self.source)

    def test_individual_supplement_contribution_is_calculated_against_both_goals(self):
        result = sc.calcular_oferta(
            [{"nome": "Fórmula", "qtd_dia": 200, "unidade": "ml",
              "kcal_100": 150, "ptn_100": 6, "lip_100": 5,
              "carb_100": 20, "sod_100": 90}],
            peso_kg=60, meta_kcal=1800, meta_proteina_g=90,
        )
        self.assertEqual(result["totais"]["kcal_100"], 300)
        self.assertEqual(result["totais"]["ptn_100"], 12)
        self.assertEqual(result["percentual_meta_kcal"], 16.67)
        self.assertEqual(result["percentual_meta_proteina"], 13.33)


class TestMapaFormularioCompleto(unittest.TestCase):
    def test_editor_expoe_navegacao_para_todas_as_secoes(self):
        codigo = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        for secao in ("Antropometria", "Dieta", "Suplementação oral / dieta enteral",
                      "Observações", "Função intestinal", "Triagem nutricional — NRS-2002",
                      "Avaliação nutricional"):
            self.assertIn(f'self._secao("{secao}")', codigo)
        self.assertIn('text="Ir para seção:"', codigo)
        self.assertIn('command=self._ir_para_secao', codigo)
        self.assertIn("self._canvas_form.bbox(self._janela_corpo_form)", codigo)
        self.assertIn("self._canvas_form.yview_moveto(destino)", codigo)
        self.assertIn('self._canvas_form.yview_scroll(unidades, "units")', codigo)
        self.assertIn("ttk.Scrollbar(", codigo)
        self.assertIn("self._barra_rolagem_form.set", codigo)


class TestVinculoRolagemFormulario(unittest.TestCase):
    def test_widget_sem_bind_nao_interrompe_e_filhos_continuam_recebendo_scroll(self):
        from mapa_ui import _vincular_rolagem_arvore

        class WidgetFalso:
            def __init__(self, filhos=(), bind_indisponivel=False):
                self.filhos = list(filhos)
                self.bind_indisponivel = bind_indisponivel
                self.eventos = []

            def bind(self, sequencia, callback, add=None):
                if self.bind_indisponivel:
                    raise NotImplementedError("bind não implementado por este controle")
                self.eventos.append((sequencia, callback, add))

            def winfo_children(self):
                return list(self.filhos)

        callback = object()
        filho_interno = WidgetFalso()
        segmented = WidgetFalso([filho_interno], bind_indisponivel=True)
        raiz = WidgetFalso([segmented])

        _vincular_rolagem_arvore((raiz,), callback)

        eventos = ("<MouseWheel>", "<Button-4>", "<Button-5>")
        self.assertEqual([x[0] for x in raiz.eventos], list(eventos))
        self.assertEqual(segmented.eventos, [])
        self.assertEqual([x[0] for x in filho_interno.eventos], list(eventos))
        self.assertTrue(all(x[1] is callback and x[2] == "+" for x in filho_interno.eventos))

    def test_raizes_sobrepostas_nao_instalam_bindings_duplicados(self):
        from mapa_ui import _vincular_rolagem_arvore

        class WidgetFalso:
            def __init__(self, filhos=()):
                self.filhos = list(filhos)
                self.eventos = []

            def bind(self, sequencia, callback, add=None):
                self.eventos.append(sequencia)

            def winfo_children(self):
                return list(self.filhos)

        filho = WidgetFalso()
        raiz = WidgetFalso([filho])

        _vincular_rolagem_arvore((raiz, filho), lambda _e: None)

        self.assertEqual(len(filho.eventos), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
