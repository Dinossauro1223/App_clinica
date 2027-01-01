# -*- coding: utf-8 -*-
"""Contratos estruturais da interface da ficha clínica de dieta."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

from ficha_dieta_clinica_ui import FichaDietaClinicaUI


RAIZ = Path(__file__).resolve().parents[1]
FONTE = (RAIZ / "ficha_dieta_clinica_ui.py").read_text(encoding="utf-8")
ARVORE = ast.parse(FONTE)


def classe(nome):
    return next(no for no in ARVORE.body if isinstance(no, ast.ClassDef) and no.name == nome)


def metodos(no_classe):
    return {
        no.name: no for no in no_classe.body
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


class TestFichaDietaClinicaUI(unittest.TestCase):
    def test_interface_tem_as_oito_etapas_e_monitoramento_apos_contexto(self):
        for rotulo in (
            "1 · Identificação", "2 · Contexto domiciliar", "3 · HGT e pressão",
            "4 · Exames e histórico clínico", "5 · Metas nutricionais",
            "6 · Recordatório 24 h", "7 · Preparações e dieta", "8 · Combinados",
        ):
            self.assertIn(rotulo, FONTE)
        etapas = FONTE.split("paginas = (", 1)[1].split("self.paginas = {}", 1)[0]
        self.assertLess(etapas.index("2 · Contexto domiciliar"), etapas.index("3 · HGT e pressão"))
        self.assertLess(etapas.index("3 · HGT e pressão"), etapas.index("4 · Exames e histórico clínico"))

    def test_identificacao_inicializa_grade_responsiva_sem_interromper_as_oito_etapas(self):
        identificacao = FONTE.split("def _montar_identificacao", 1)[1].split(
            "def _aplicar_grade_responsiva", 1
        )[0]
        self.assertIn("blocos_identificacao = []", identificacao)
        self.assertLess(
            identificacao.index("blocos_identificacao = []"),
            identificacao.index("blocos_identificacao.append(box)"),
        )
        self.assertIn("self._aplicar_grade_responsiva(", identificacao)
        formulario = FONTE.split("def _mostrar_formulario", 1)[1].split(
            "def _mostrar_lista_pacientes", 1
        )[0]
        self.assertIn("for titulo, montar in paginas:", formulario)
        self.assertEqual(formulario.count("self.tabs.add(titulo)"), 1)
        self.assertEqual(formulario.count("montar(scroll)"), 1)
        self.assertIn("self._montar_identificacao", formulario)
        self.assertIn("self._montar_social", formulario)
        self.assertIn("self._montar_monitoramento", formulario)
        self.assertIn("self._montar_exames", formulario)
        self.assertIn("self._montar_metas", formulario)
        self.assertIn("self._montar_recordatorio", formulario)
        self.assertIn("self._montar_dieta", formulario)
        self.assertIn("self._montar_combinados", formulario)

    def test_botao_de_nova_consulta_fica_abaixo_do_historico(self):
        historico = FONTE.split("def _mostrar_historico_paciente", 1)[1].split(
            "def _atualizar_historico_fichas", 1
        )[0]
        self.assertNotIn("Usar última consulta como modelo", historico)
        self.assertIn(
            'text="Iniciar nova consulta a partir da ultima realizada."',
            historico,
        )
        self.assertIn("linha_nova_consulta.pack(fill=\"x\"", historico)
        self.assertLess(
            historico.index('self.tree_historico.bind("<Double-1>"'),
            historico.index("linha_nova_consulta = ctk.CTkFrame"),
        )
        self.assertLess(
            historico.index("linha_nova_consulta = ctk.CTkFrame"),
            historico.index("rodape = ctk.CTkFrame"),
        )
        self.assertIn("command=self._nova_ficha_para_paciente", historico)

    def test_entrada_e_historico_de_pacientes_permitem_abrir_e_exportar_fichas_antigas(self):
        for trecho in (
            "def _mostrar_lista_pacientes", "def _mostrar_historico_paciente",
            "def _atualizar_historico_fichas", "def _abrir_ficha_selecionada",
            "def _exportar_ficha_historica", "fd.listar_fichas_dieta",
            "self.tree_pacientes.bind(\"<Double-1>\"",
            "self.tree_historico.bind(\"<Double-1>\"",
        ):
            self.assertIn(trecho, FONTE)

    def test_anexos_antigos_ficam_na_etapa_de_exames_e_usa_o_cadastro_do_paciente(self):
        inicio = FONTE.index("def _montar_exames")
        fim = FONTE.index("def _novo_medicamento", inicio)
        etapa = FONTE[inicio:fim]
        self.assertIn("self._montar_anexos_paciente(master)", etapa)
        self.assertLess(etapa.index("self._montar_anexos_paciente(master)"),
                        etapa.index('master, "Medicamentos em uso"'))
        for trecho in (
            "def _montar_anexos_paciente", "def _anexar_arquivos_paciente",
            "def _atualizar_anexos_paciente", "def _abrir_anexo_paciente",
            "ap.listar_anexos", "ap.anexar_arquivos", "ap.abrir_anexo",
            "Anexar fotos / arquivos", "Desvincular",
            "def _desvincular_anexo_paciente", "ap.desvincular_anexo",
        ):
            self.assertIn(trecho, FONTE)

    def test_monitoramento_hgt_e_pressao_e_escalas_clinicas_sao_embutidos(self):
        self.assertIn("PainelMonitoramentoClinico(", FONTE)
        self.assertIn("copy.deepcopy(meta[\"snapshot\"])", FONTE)
        monitoramento = (RAIZ / "monitoramento_glicemico.py").read_text(encoding="utf-8")
        self.assertIn("def _desenhar_hgt", monitoramento)
        self.assertIn("def _desenhar_pressao", monitoramento)
        self.assertIn("self.canvas_hgt", monitoramento)
        self.assertIn("self.canvas_pa", monitoramento)
        self.assertIn("self._adicionar_escala_clinica(linha_escalas, \"bristol\"", FONTE)
        self.assertIn("self._adicionar_escala_clinica(linha_escalas, \"urina\"", FONTE)
        self.assertIn("def _novo_medicamento", FONTE)
        self.assertIn('"medicamentos": medicamentos', FONTE)

    def test_monitoramento_clinico_unifica_hgt_e_pressao_na_etapa_de_acompanhamento(self):
        self.assertIn("PainelMonitoramentoClinico(", FONTE)
        monitoramento = (RAIZ / "monitoramento_glicemico.py").read_text(encoding="utf-8")
        self.assertIn("self.canvas_hgt", monitoramento)
        self.assertIn("self.canvas_pa", monitoramento)
        self.assertIn("def _montar_monitoramento", FONTE)
        principal = (RAIZ / "main.py").read_text(encoding="utf-8")
        self.assertIn('"Atendimento ambulatorial"', principal)


    def test_lista_de_pacientes_foi_integrada_ao_atendimento_ambulatorial(self):
        principal = (RAIZ / "main.py").read_text(encoding="utf-8")
        tela = principal.split("    def tela_pacientes(self):", 1)[1].split(
            "    def _tela_pacientes_legada_desativada", 1
        )[0]
        self.assertIn("self.tela_ficha_dieta_clinica()", tela)
        self.assertIn('"Atendimento ambulatorial"', principal)
        self.assertNotIn("self.btn_adicionar_paciente", tela)
        self.assertNotIn("self.btn_excluir_paciente", tela)
        self.assertIn('text="＋ Novo atendimento"', FONTE)
        self.assertIn('text="Histórico de atendimentos"', FONTE)


    def test_reabertura_da_ficha_preserva_snapshot_de_preparacoes_historicas(self):
        self.assertIn('if meta.get("snapshot")', FONTE)
        self.assertIn('copy.deepcopy(meta["snapshot"])', FONTE)
        self.assertIn('"snapshot": copy.deepcopy(receita)', FONTE)
        self.assertIn("[Snapshot]", FONTE)

    def test_edicao_preserva_cartoes_de_refeicoes_padrao_nao_preenchidas(self):
        self.assertIn('padroes = {', FONTE)
        self.assertIn('self.meals = [padroes[nome] for nome in self.REFEICOES_PADRAO]', FONTE)
        self.assertIn('item = padroes.get(nome_refeicao)', FONTE)

    def test_retorno_ao_historico_alerta_sobre_alteracoes_nao_salvas(self):
        self.assertIn("def _assinatura_formulario", FONTE)
        self.assertIn("def _voltar_historico_com_confirmacao", FONTE)
        self.assertIn("Alterações não salvas", FONTE)
        self.assertIn("self._assinatura_salva = self._assinatura_formulario()", FONTE)

    def test_recordatorio_comeca_com_seis_refeicoes_e_permite_adicionais(self):
        self.assertIn(
            '"Desjejum", "Colação", "Almoço", "Lanche da tarde", "Jantar", "Ceia"',
            FONTE,
        )
        self.assertIn("def _adicionar_refeicao_extra", FONTE)
        self.assertIn("＋ Adicionar refeição (ex.: segundo lanche)", FONTE)

    def test_recordatorio_reordena_cartoes_pelo_horario(self):
        class Valor:
            def __init__(self, texto):
                self.texto = texto

            def get(self):
                return self.texto

        class Cartao:
            def __init__(self):
                self.reordenado = False

            def pack_forget(self):
                self.reordenado = True

            def pack(self, **_kwargs):
                self.reordenado = True

        tela = object.__new__(FichaDietaClinicaUI)
        tela.meals = [
            {"nome": "Jantar", "hora": Valor("19:00"), "card": Cartao()},
            {"nome": "Almoço", "hora": Valor("12:00"), "card": Cartao()},
            {"nome": "Lanche extra", "hora": Valor("15:30"), "card": Cartao()},
        ]
        tela.frame_recordatorio = SimpleNamespace()
        tela._ordenar_refeicoes_por_horario()
        self.assertEqual(
            [item["nome"] for item in tela.meals],
            ["Almoço", "Lanche extra", "Jantar"],
        )
        self.assertTrue(all(item["card"].reordenado for item in tela.meals))

    def test_reordenamento_nao_troca_refeicao_ativa_com_cartao_oculto(self):
        class Valor:
            def __init__(self, ligado):
                self.ligado = ligado

            def get(self):
                return self.ligado

        tela = object.__new__(FichaDietaClinicaUI)
        tela.meals = [
            {"nome": "Desjejum", "habilitada": Valor(True)},
            {"nome": "Colação", "habilitada": Valor(False)},
            {"nome": "Almoço", "habilitada": Valor(True)},
        ]
        tela._render_refeicoes_dieta = lambda: None
        tela._mover_refeicao(2, -1)
        self.assertEqual(
            [item["nome"] for item in tela.meals],
            ["Almoço", "Colação", "Desjejum"],
        )

    def test_etapa_6_exibe_somente_refeicoes_marcadas(self):
        self.assertIn("command=self._ao_alterar_refeicao", FONTE)
        self.assertIn('item for item in self.meals if item["habilitada"].get()', FONTE)
        self.assertIn("def _ao_alterar_refeicao", FONTE)
        self.assertIn("self.meals.index(refeicao)", FONTE)

    def test_montagem_tem_preparacao_principal_e_duas_substituicoes(self):
        self.assertIn("Preparação do paciente", FONTE)
        self.assertIn("Substituição 1", FONTE)
        self.assertIn("Substituição 2", FONTE)
        self.assertIn("def _mover_refeicao", FONTE)
        self.assertIn('if not refeicao.get("slot_vars")', FONTE)

    def test_ficha_tecnica_clinica_nao_exige_almoxarifado(self):
        editor = FONTE.split("def _abrir_editor_preparacao", 1)[1]
        self.assertIn("Ingredientes da TBCA", editor)
        self.assertIn("Não há vínculo com produto, preço ou estoque.", editor)
        self.assertIn("fd.salvar_preparacao(", editor)

    def test_antropometria_tem_medidas_detalhadas_classificacoes_e_grafico(self):
        for termo in (
            "dobra_tricipital_mm", "dobra_bicipital_mm",
            "dobra_subescapular_mm", "dobra_suprailiaca_mm",
            "circunferencia_cintura_cm", "circunferencia_quadril_cm",
            "circunferencia_panturrilha_cm", "def _desenhar_grafico_composicao",
            "amb.estimar_composicao_por_dobras", "classificar_imc",
            "Relação cintura/quadril", "AWGS 2019", "Não diagnóstico de sarcopenia",
            "risco = panturrilha < limite_cp",
        ):
            self.assertIn(termo, FONTE)

    def test_dm_e_drc_exibem_detalhamento_e_sao_persistidas(self):
        for termo in (
            "Tipo 1", "Tipo 2", "Gestacional", "Tratamento conservador",
            "Hemodiálise", "Diálise peritoneal", "Transplante renal",
            "Estágio da DRC", "tfge_ml_min_173", "condicoes_especificas",
        ):
            self.assertIn(termo, FONTE)

    def test_metas_nutricionais_tem_calculos_opcionais_e_continuam_editaveis(self):
        for termo in (
            "Calcular energia automaticamente", "Calcular proteína por g/kg",
            "DRI 2023 (adulto)", "Fórmula de bolso", "def _atualizar_metas_automaticas",
            "def _aplicar_distribuicao_macros", "meta_entries",
        ):
            self.assertIn(termo, FONTE)

    def test_editor_de_preparacao_sobrepoe_a_ficha_e_pesquisa_tbca_sob_demanda(self):
        editor = FONTE.split("def _abrir_editor_preparacao", 1)[1]
        self.assertIn("CTkFrame(base", editor)
        self.assertIn("overlay.place(relx=0, rely=0, relwidth=1, relheight=1)", editor)
        self.assertIn('self.app.bind(\n                "<Escape>"', editor)
        self.assertIn("cancelar_preparacao", editor)
        self.assertIn("messagebox.askyesno", editor)
        self.assertIn("Buscar ingrediente", editor)
        self.assertIn("resultados_host", editor)
        self.assertNotIn("CTkToplevel", editor)
        self.assertNotIn("CTkComboBox(card, values=[]", editor)

    def test_etapas_clinicas_usam_fundo_opaco_durante_rolagem(self):
        self.assertIn("CTkScrollableFrame(\n                aba, fg_color=tema.FUNDO", FONTE)

    def test_escape_da_sobreposicao_nao_fecha_o_painel_pai(self):
        principal = (RAIZ / "main.py").read_text(encoding="utf-8")
        metodo = principal.split("def _fechar_ultima_aba_lateral", 1)[1].split(
            "def configurar_banco_dados", 1
        )[0]
        self.assertIn("_editor_preparacao_overlay", metodo)
        self.assertLess(
            metodo.index("_editor_preparacao_overlay"),
            metodo.index("self.fechar_painel_lateral"),
        )

    def test_exportacao_exibe_docx_e_pdf(self):
        self.assertIn("command=self.exportar_docx", FONTE)
        self.assertIn("command=self.exportar_pdf", FONTE)

    def test_comparativo_usa_primeira_ficha_e_nao_uma_ficha_intermediaria(self):
        bloco = FONTE.split("self._ficha_comparacao_base = None", 1)[1].split(
            "self.exam_rows = []", 1
        )[0]
        self.assertIn("historico_completo = fd.listar_fichas_dieta", bloco)
        self.assertIn('primeira_consulta = historico_completo[-1]', bloco)
        self.assertIn('primeira_id = int(primeira_consulta["id_ficha_dieta"])', bloco)
        self.assertIn("if ficha_atual_id != primeira_id:", bloco)
        self.assertIn("self._ficha_comparacao_base = fd.obter_ficha_dieta(", bloco)
        self.assertIn("self.db, primeira_id", bloco)

    def test_implicacoes_laboratoriais_podem_ser_sugeridas_por_referencia(self):
        self.assertIn("fd.sugestao_implicacao_exame", FONTE)
        self.assertIn("def _sugerir_implicacao_linha_exame", FONTE)


if __name__ == "__main__":
    unittest.main()
