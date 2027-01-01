"""Regressões do salvamento contínuo e responsividade do formulário do mapa."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TestFormularioMapaTempoReal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        cls.form = cls.source.split("class FormRegistro", 1)[1].split("class DialogCurvasOMS", 1)[0]

    def test_campo_legado_tipo_dieta_e_preservado_sem_widget(self):
        self.assertNotIn("Tipo de dieta", self.form)
        self.assertIn('"tipo_dieta": self.reg.get("tipo_dieta")', self.form)

    def test_formulario_agenda_salvamento_automatico(self):
        self.assertIn("def _agendar_salvamento_automatico", self.form)
        self.assertIn('agendar = getattr(self, "after", None)', self.form)
        self.assertIn("self._autosave_timer = agendar(500, self._salvar_automaticamente)", self.form)
        self.assertIn("if not callable(agendar):", self.form)
        # O registro é feito em loop porque alguns widgets do CustomTkinter,
        # como CTkSegmentedButton, não implementam bind() e lançam NotImplementedError.
        self.assertIn(
            'for sequencia in ("<FocusOut>", "<ButtonRelease-1>", "<KeyRelease>"):',
            self.form,
        )
        self.assertIn("w.bind(", self.form)
        self.assertIn("sequencia,", self.form)
        self.assertIn("self._agendar_atualizacao_resumo()", self.form)
        self.assertIn("NotImplementedError", self.form)

    def test_escala_nao_persiste_automaticamente_durante_edicao_transacional(self):
        bloco = self.form.split("def _mostrar_escala", 1)[1].split("def _fi_mudou", 1)[0]
        self.assertIn("self._cancelar_salvamento_automatico()", bloco)
        self.assertNotIn("self._salvar_automaticamente()", bloco)
        self.assertIn("self._autosave_ativo = False", self.form)


    def test_abertura_do_editor_de_leito_ativa_divisao_50_50(self):
        editar = self.source.split("def _editar(self, id_leito=None):", 1)[1].split(
            "def _atalho_editar", 1
        )[0]
        chamada = 'entrar_modo_editor = getattr(self.app, "_entrar_modo_editor_mapa", None)'
        self.assertIn(chamada, editar)
        self.assertIn("if callable(entrar_modo_editor):", editar)
        self.assertIn("entrar_modo_editor()", editar)
        self.assertLess(editar.index("entrar_modo_editor()"), editar.index("FormRegistro(self, it)"))
        principal = (ROOT / "main.py").read_text(encoding="utf-8")
        divisao = principal.split("def _fixar_divisao_editor_mapa", 1)[1].split(
            "def _agendar_ajuste_editor_mapa", 1
        )[0]
        self.assertIn("metade = max(1, (total - largura_sash) // 2)", divisao)
        self.assertIn("self._painel_edicao_host, width=largura_direita", divisao)
        self.assertIn("self._pagina_host, width=metade", divisao)

    def test_seletores_segmentados_do_leito_nao_exibem_faixa_cinza_padrao(self):
        seletor = self.source.split("def _seg(self, pai, rotulo, valores", 1)[1].split(
            "def _montar(self):", 1
        )[0]
        self.assertIn("fg_color=tema.BRANCO", seletor)
        self.assertIn("selected_color=tema.VERDE_CLARO", seletor)
        self.assertIn("unselected_color=tema.BRANCO", seletor)
        self.assertIn("corner_radius=tema.RAIO_CONTROLE", seletor)
        self.assertIn("height=32", seletor)

    def test_formulario_rolavel_usa_largura_fixa_e_nao_recalcula_painel(self):
        self.assertIn("self._canvas_form = tk.Canvas(", self.form)
        self.assertIn("self._barra_rolagem_form = ttk.Scrollbar(", self.form)
        self.assertIn("self._janela_corpo_form = self._canvas_form.create_window(", self.form)
        self.assertIn("width=self._largura_conteudo_fixa", self.form)
        self.assertNotIn("def _ajustar_largura_canvas_form", self.form)
        self.assertNotIn('self._canvas_form.bind("<Configure>"', self.form)
        self.assertIn("def _rolar_canvas_formulario", self.form)
        self.assertIn("self._canvas_form.configure(scrollregion=caixa)", self.form)
        self.assertNotIn("itemconfigure(self._janela_corpo_form, width=largura)", self.form)
        self.assertNotIn("_parent_canvas", self.form)
        self.assertNotIn("_parent_frame", self.form)

    def test_imagens_das_tres_escalas_aparecem_no_formulario_lateral(self):
        bloco = self.form.split('self._secao("Escalas de apoio à visita")', 1)[1]
        for tipo, campo in (("bristol", "self.cb_bristol"),
                            ("urina", "self.cb_urina"),
                            ("aceitacao", "self.cb_aceitacao")):
            chamada = f'self._adicionar_previa_escala(q, "{tipo}")'
            self.assertIn(chamada, bloco)
            self.assertLess(bloco.index(chamada), bloco.index(campo))
        self.assertIn("def _caminho_imagem_escala", self.form)
        self.assertIn("def _adicionar_previa_escala", self.form)
        self.assertIn("Image.Resampling.LANCZOS", self.form)
        self.assertIn("image_cache.carregar_imagem_rgb(caminho)", self.form)
        self.assertNotIn('"Mostrar escala"', self.form)
        self.assertIn("altura_disponivel = 210", self.form)
        self.assertIn("self._largura_conteudo_fixa - 48", self.form)
        self.assertIn("self.tree.bind(\"<Button-3>\", self._menu_contextual_leito", self.source)
        self.assertIn("Excluir leito (somente quando estiver vazio)", self.source)
        self.assertIn("alergias_intolerancias", self.form)
        self.assertIn("self._garantir_editor_evolucao_embutida()", self.form)
        self.assertIn("container=self.frame_editor_evolucao", self.form)
        self.assertIn("exibir_previa_evolucao=False", self.form)
        self.assertIn("uma única vez", self.source)
        pep = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        self.assertIn("if self.exibir_previa_evolucao:", pep)
        self.assertIn("self.t_observacoes", pep)
        self.assertIn("self.t_conduta", pep)
        self.assertIn("Equipe responsável", pep)
        self.assertIn("Adicionar fórmula nutricional", self.source)
        self.assertIn('"modulo": "Fórmula enteral"', self.source)
        config = self.source.split("class DialogConfig", 1)[1].split("class DialogSuplemento", 1)[0]
        self.assertIn("self.app.abrir_painel_modal(", config)
        self.assertIn("painel_ja_aberto=True", config)
        self.assertIn("pelo peso nutricional e pelas metas de energia e proteína", self.source)
        pep = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        self.assertIn('self.db, modulo="Fórmula enteral"', pep)
        self.assertIn("self.formula_por_nome = {s[\"nome\"]: s for s in self.formulas}", pep)
        self.assertNotIn('placeholder.bind("<Configure>"', self.form)
        self.assertIn("Evacuação nas últimas 24 horas:", self.form)
        self.assertIn("Frequência de evacuações:", self.form)
        self.assertIn("Dias consecutivos sem evacuar:", self.form)
        self.assertIn("altura_disponivel = 210", self.form)
        self.assertNotIn("placeholder.winfo_width()", self.form)
        self.assertNotIn('placeholder.bind("<Configure>"', self.form)
        self.assertIn("a proporção original é preservada", self.form)

    def test_edicao_do_mapa_abre_no_painel_lateral_sem_janela_secundaria(self):
        editar = self.source.split("def _editar(self, id_leito=None):", 1)[1].split(
            "def _atalho_editar", 1
        )[0]
        self.assertNotIn("ctk.CTkToplevel", editar)
        self.assertIn("FormRegistro(self, it)", editar)
        self.assertIn('getattr(self.app, "_painel_edicao_botao_fechar", None)', editar)
        self.assertIn("command=formulario._fechar_com_salvamento", editar)
        self.assertIn("self.ui.ativar_resumo_edicao(self)", self.source)
        self.assertIn("if janela_modal is not None:", self.source)
        self.assertIn("janela_modal=janela_modal", self.source)

    def test_formulario_mantem_todas_as_secoes_e_rodape_de_acoes(self):
        secoes = (
            "Identificação  -  Leito",
            "Antropometria",
            "Dieta",
            "Suplementação oral / dieta enteral",
            "Observações",
            "Função intestinal",
            "Triagem nutricional — NRS-2002",
            "Escalas de apoio à visita",
        )
        for secao in secoes:
            self.assertIn(f'self._secao("{secao}")' if secao != "Identificação  -  Leito" else 'self._secao(f"Identificação  -  Leito', self.form)
        self.assertIn('self.b_salvar = _btn(rodape, "Salvar"', self.form)

    def test_linhas_do_formulario_sao_definidas_uma_vez_na_montagem(self):
        self.assertIn("def _aplicar_layout_fixo_linhas", self.form)
        self.assertIn("self._linhas_layout_fixo.append(f)", self.form)
        self.assertIn("winfo_reqwidth", self.form)
        self.assertIn('widget.pack(side="top"', self.form)
        self.assertIn("wraplength=self._wraplength_controles", self.form)
        self.assertNotIn("def _agendar_ajuste_linha_responsiva", self.form)
        self.assertNotIn('f.bind("<Configure>"', self.form)
        self.assertIn("width=max(220, self._largura_conteudo_fixa - 280)", self.form)
        self.assertIn('height=54 if attr == "t_alergias" else 44, wrap="word"', self.form)

    def test_meta_energetica_depende_de_faixa_kcal_por_kg(self):
        self.assertIn('values=["25", "30", "35"]', self.form)
        for metodo in ("Manual", "Fórmula de bolso", "Harris-Benedict (1919)",
                       "Mifflin-St Jeor (1990)", "Cunningham (1980)", "DRI 2023 (EER)"):
            self.assertIn(metodo, self.form)
        self.assertIn('self.cb_meta_kcal_kg.set("30")', self.form)
        self.assertIn("adulto = idade is not None and idade >= 19", self.form)
        self.assertIn('opcoes = ["Manual", "Fórmula de bolso"]', self.form)
        self.assertIn("massa_livre_gordura = peso_calculo * (1.0 - percentual / 100.0)", self.form)
        self.assertIn("self.e_fator_tmb", self.form)
        self.assertIn("self.e_gordura_tmb", self.form)
        self.assertIn("def _atualizar_meta_energetica", self.form)
        self.assertIn('peso = getattr(self, "_peso_ajustado_calculo", None)', self.form)
        self.assertIn("amb.calcular_formula_bolso(peso, fator)", self.form)
        self.assertIn("Método energético:", self.form)
        self.assertIn("NAF (Nível de Atividade Física):", self.form)
        self.assertNotIn("atividade (PAL)", self.form)

    def test_nrs_preenche_imc_e_perda_com_dados_disponiveis(self):
        self.assertIn("def _preencher_nrs_automaticamente", self.form)
        self.assertIn('sugestoes["imc"] = imc < 20.5', self.form)
        # A NRS usa somente data/peso dos últimos 90 dias e reutiliza o
        # resultado durante os recálculos do mesmo paciente.
        self.assertIn("mdb.historico_pesos_recentes", self.form)
        self.assertIn("self._historico_pesos_nrs_chave != chave", self.form)
        self.assertIn("dias=90", self.form)
        self.assertIn('sugestoes["perda"] = peso_atual < peso_anterior - 0.05', self.form)

    def test_consulta_resumida_da_nrs_nao_carrega_historico_clinico_completo(self):
        banco = (ROOT / "mapa_db.py").read_text(encoding="utf-8")
        inicio = banco.index("def historico_pesos_recentes")
        fim = banco.index("\ndef registros_do_mes", inicio)
        consulta = banco[inicio:fim]
        self.assertIn("SELECT R.data, R.peso_kg FROM Mapa_Registros R", consulta)
        self.assertIn("R.data>=? AND R.data<?", consulta)
        self.assertNotIn("_anexar_suplementos", consulta)
        self.assertNotIn("_anexar_evolucao", consulta)

    def test_reavaliacao_fica_apos_nrs_e_e_calculada_pelo_escore(self):
        self.assertLess(self.form.index('self._secao("Triagem nutricional — NRS-2002")'),
                        self.form.index('self.e_reav = self._entrada'))
        self.assertIn("def _atualizar_data_reavaliacao", self.form)
        self.assertIn("nrs.proxima_reavaliacao", self.form)

    def test_peso_origem_e_sugerida_pelas_medidas_auxiliares(self):
        self.assertIn('self.seg_peso.set("Estimado")', self.form)
        self.assertIn('self.seg_peso.set("Aferido")', self.form)
        self.assertIn('self._peso_metodo = getattr(self, "_peso_metodo", None) or "Estimativa automática por AJ + PB"', self.form)

    def test_painel_impressao_expoe_preview_salvar_papel_e_filtros(self):
        for trecho in ("Pré-visualizar PDF", "Salvar PDF", "A3 paisagem",
                       "A4 paisagem", "Setor atual", "Outros", "Somente ocupados",
                       "Somente vazios", "formato_papel=self._papel_impressao.get()"):
            self.assertIn(trecho, self.source)

    def test_impressao_chama_verbo_do_windows(self):
        self.assertIn('abrir(caminho, "print")', self.source)
        self.assertIn('"Imprimir no Windows"', self.source)



class TestIntegracaoEtapaDietaEnteral(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapa = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        cls.pep = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")

    def test_diurese_drc_fica_antes_das_metas_e_apos_dados_renais(self):
        classe = self.mapa.split("class FormRegistro", 1)[1]
        formulario = classe.split("def _montar(self):", 1)[1].split("def _preencher(", 1)[0]
        self.assertLess(formulario.index("self.linha_modalidade_drc"), formulario.index("self.linha_diurese"))
        self.assertLess(formulario.index("self.linha_diurese"), formulario.index("self.frame_outras_condicoes"))
        self.assertLess(formulario.index("self.frame_outras_condicoes"), formulario.index('text="1. Meta energética"'))
        atualizacao_hidrica = classe.split("def _atualizar_meta_hidrica", 1)[1].split(
            "def _atualizar_", 1
        )[0]
        self.assertIn("before=self.frame_outras_condicoes", atualizacao_hidrica)

    def test_sintomas_tne_aparecem_logo_abaixo_da_consistencia(self):
        formulario = self.mapa.split("class FormRegistro", 1)[1]
        self.assertLess(formulario.index("self.seg_cons ="), formulario.index("self.frame_tne_motivos"))
        self.assertLess(formulario.index("self.frame_tne_motivos"), formulario.index("self.seg_dva ="))
        self.assertIn('("retrolimentação", "Retroalimentação")', formulario)
        self.assertIn("self._atualizar_visibilidade_tne()", formulario)
        self.assertNotIn("self.frame_tne_motivos.winfo_manager()", self.mapa)
        self.assertNotIn("self.frame_admin_enteral.winfo_manager()", self.mapa)
        self.assertIn("elif motivos_selecionados or editor is not None:", self.mapa)
        self.assertIn('dados["tne_motivos"] = dados.get("tne_motivos") or []', self.mapa)
        persistencia = self.mapa.split("def _persistir_motivos_tne", 1)[1].split(
            "def _dados_adicionais_evolucao_pep", 1
        )[0]
        self.assertIn("mdb.salvar_dados_evolucao", persistencia)
        self.assertIn("via_enteral and not motivos and editor is None", persistencia)
        self.assertIn("self._persistir_motivos_tne()", self.mapa)

    def test_formula_enteral_e_bomba_estao_na_etapa_5(self):
        self.assertIn("container_enteral=self.frame_sup_enteral", self.mapa)
        self.assertIn("raiz_enteral = self.container_enteral or raiz_dieta", self.pep)
        self.assertIn('self._secao(raiz_enteral, "Via enteral — fórmula, infusão e progressão")', self.pep)
        self.assertIn('if tipo_formula == "fechada" or usa_bomba:', self.pep)

    def test_administracao_real_fica_embutida_no_editor_existente(self):
        self.assertIn("class DialogAdministracaoEnteral(ctk.CTkFrame):", self.mapa)
        self.assertIn('self.pack(fill="x", expand=True)', self.mapa)
        self.assertIn('self.frame_admin_enteral.pack(fill="x"', self.mapa)
        self.assertIn("ao_salvar=self._administracao_enteral_salva", self.mapa)
        self.assertNotIn('DialogAdministracaoEnteral(self, self.ui.db', self.mapa)

    def test_administracao_real_e_vinculada_ao_id_do_registro_atual(self):
        self.assertIn('id_registro_mapa=registro_atual_salvo["id_registro"]', self.mapa)
        self.assertIn('id_registro_mapa=self.reg.get("id_registro")', self.pep)

    def test_dri_grava_o_valor_calculado_e_define_condicao_reprodutiva(self):
        self.assertIn('_set_entry(self.e_meta_kcal, str(round(total)))', self.mapa)
        self.assertIn('self.cb_dri_condicao.set("Não se aplica")', self.mapa)


if __name__ == "__main__":
    unittest.main(verbosity=2)
