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
        janela_base = self.source.split("class _Janela(ctk.CTkFrame):", 1)[1].split("class DialogConfig", 1)[0]
        self.assertIn("def __init__(self, ui, titulo, geometria, largura=520, painel_ja_aberto=False,", janela_base)
        self.assertIn("painel_modal=False):", janela_base)
        self.assertIn('super().__init__(pai, fg_color="transparent")', janela_base)
        formulario = self.source.split("class FormRegistro(_Janela):", 1)[1].split("# ==================================================================", 1)[0]
        self.assertIn('super().__init__(ui, titulo, "860x780", largura=760, painel_ja_aberto=painel_ja_aberto)', formulario)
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

    def test_add_supplement_requires_per_meal_dose_and_valid_unit(self):
        self.assertIn("DialogPreparacoesSuplemento", self.source)
        self.assertIn("Informe uma dose positiva para {refeicao}.", self.source)
        self.assertIn('if unidade not in ("ml", "g"):', self.source)
        self.assertIn("self._adicionar_sup_configurado", self.source)

    def test_preparacao_distingue_agua_nao_informada_de_zero_explicito(self):
        self.assertIn('agua = nc.parse_num(agua_txt) if agua_txt else None', self.source)
        self.assertIn('separada = nc.parse_num(separada_txt) if separada_txt else None', self.source)
        self.assertIn('digite 0 quando confirmar que não houve adição/oferta', self.source)
        self.assertIn('sc.somar_agua_preparacoes(preparacoes, "agua_adicionada_ml")', self.source)
        self.assertIn('sc.somar_agua_preparacoes(preparacoes, "agua_separada_ml")', self.source)
        self.assertIn('texto_agua = _fmt(agua) if agua is not None else "não informada"', self.source)
        self.assertIn('novo["agua_ml"] = sc.somar_agua_preparacoes', self.source)
        self.assertIn('novo["agua_separada_ml"] = sc.somar_agua_preparacoes', self.source)
        self.assertIn('"Água por preparo: "', self.source)
        self.assertIn('agua_misturada not in (None, "")', self.source)
        self.assertIn('agua_separada not in (None, "")', self.source)

    def test_comparacao_de_agua_nao_formata_valores_ausentes_como_numeros(self):
        self.assertIn('if atual_agua is None or nova_agua is None or diferenca_agua is None:', self.source)
        self.assertIn('comparação indisponível — volume não informado', self.source)
        self.assertIn('agua = sc.somar_agua_preparacoes(preparacoes, "agua_adicionada_ml")', self.source)
        self.assertIn('separada = sc.somar_agua_preparacoes(preparacoes, "agua_separada_ml")', self.source)

    def test_catalog_exposes_review_flow_for_spreadsheet_candidates(self):
        self.assertIn('"Revisar candidatos das planilhas"', self.source)
        self.assertIn("DialogCandidatosSuplementos", self.source)
        self.assertIn('"Criar ficha pendente"', self.source)
        self.assertIn('"Vincular como alias"', self.source)
        self.assertIn("vincular_candidato_suplemento", self.source)
        self.assertIn("somente após", self.source)
        self.assertIn("self.ui.var_inativos.set(1)", self.source)


    def test_metas_energetica_e_proteica_permitem_fluxo_personalizado(self):
        self.assertIn('Meta energética calculada / prescrita:', self.source)
        self.assertIn('self.e_meta_kcal = self._entrada(linha_meta_kcal_total', self.source)
        self.assertIn('width=100, state="normal"', self.source)
        self.assertIn('self.cb_meta_ptn_kg.bind(', self.source)
        self.assertIn('"<KeyRelease>"', self.source)
        self.assertIn('fator = nc.parse_num(fator_txt)', self.source)
        self.assertIn('total = peso * fator', self.source)

    def test_mapa_ui_desconta_cardapio_sem_sal_antes_de_calcular_suplementos(self):
        self.assertIn("def _metas_para_suplementacao", self.source)
        self.assertIn('consistencia != "Livre"', self.source)
        self.assertIn('publico_ficha == "paciente_sem_sal"', self.source)
        self.assertIn('if pendencias_fichas:', self.source)
        self.assertIn("ga.calcular_adequacao_oral", self.source)
        self.assertIn("meta_kcal=meta_kcal_suplementar", self.source)
        self.assertIn("meta_proteina_g=meta_ptn_suplementar", self.source)
        self.assertIn("Total alimentação + suplementação", self.source)

    def test_textboxes_expand_with_wrapped_content_without_shrinking_initial_size(self):
        self.assertIn("from ui_textbox import AutoGrowTextbox", self.source)
        self.assertIn("AutoGrowTextbox(", self.source)
        textbox = (ROOT / "ui_textbox.py").read_text(encoding="utf-8")
        self.assertIn("class AutoGrowTextbox(ctk.CTkTextbox)", textbox)
        self.assertIn('self._textbox.count("1.0", "end-1c", "displaylines")', textbox)
        self.assertIn("self.configure(height=desired)", textbox)
        self.assertIn("Sugestão de medidas:", self.source)
        self.assertIn("ml_equivalente_faltante(", self.source)
        self.assertIn("Volume final equivalente que falta:", self.source)
        self.assertIn("Não representa água adicional.", self.source)
        planejamento = (ROOT / "suplementos_planejamento.py").read_text(encoding="utf-8")
        self.assertIn("ml_equivalente_faltante(", planejamento)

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
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")

    def test_editor_expoe_navegacao_para_todas_as_secoes(self):
        codigo = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        for secao in ("Antropometria", "Dieta", "Suplementação oral / dieta enteral",
                      "Observações", "Função intestinal", "Triagem nutricional — NRS-2002",
                      ):
            self.assertIn(f'self._secao("{secao}")', codigo)
        self.assertIn('text="Ir para etapa:"', codigo)
        self.assertIn('command=self._ir_para_secao', codigo)
        self.assertIn("self._nomes_etapas = [", codigo)
        self.assertIn('text="O que fazer nesta etapa"', codigo)
        self.assertIn("self.progresso_etapas.set(", codigo)
        antropometria = codigo.split('q = self._secao("Antropometria")', 1)[1].split('q = self._secao("Dieta")', 1)[0]
        self.assertIn('text="Edema:"', antropometria)
        self.assertIn('text="Ascite:"', antropometria)
        self.assertIn('text="Amputação de membros:"', antropometria)
        self.assertIn("self._canvas_form.bbox(self._janela_corpo_form)", codigo)
        self.assertIn('return "break" if rolar_canvas_em_pixels(', codigo)
        self.assertIn('self._canvas_form, pixels, eixo="y"', codigo)
        self.assertIn("else None", codigo)
        self.assertIn("pixels_rolagem_mouse(", codigo)
        scroll = (ROOT / "ui_scroll.py").read_text(encoding="utf-8")
        self.assertIn("canvas.yview_moveto(destino)", scroll)
        self.assertNotIn('yview_scroll(unidades, "units")', codigo)
        self.assertIn("ttk.Scrollbar(", codigo)
        self.assertIn("self._barra_rolagem_form.set", codigo)


    def test_plano_enteral_exige_incremento_escolhido_e_nao_grava_padrao(self):
        self.assertIn('values=["Selecione", "30", "40"]', self.source)
        self.assertIn('else "Selecione")', self.source)
        self.assertIn('meta_ml_oferta=atual, incremento_diario_ml=None', self.source)
        self.assertIn('Selecione explicitamente o acréscimo de 30 ou 40 mL', self.source)

    def test_formulario_de_preparacao_persiste_batido_com_fruta_por_suplemento(self):
        self.assertIn('self.var_batido_fruta = tk.IntVar(value=int(bool(item.get("batido_fruta"))))', self.source)
        self.assertIn('text="Bater com fruta"', self.source)
        self.assertIn('novo["batido_fruta"] = bool(self.var_batido_fruta.get())', self.source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
