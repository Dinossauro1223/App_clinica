# -*- coding: utf-8 -*-
"""Editor de evolução nutricional individual integrado ao registro do Mapa.

O rascunho pode ser preparado pela equipe. O fechamento exige autenticação de
nutricionista com CRN conferido e confirmação explícita.
"""
from __future__ import annotations

import json
import sqlite3
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk
from ui_textbox import AutoGrowTextbox

import avaliacao_nutri as avaliacao
import evolucao_nutricional as regras
import mapa_db as mdb
import pep_db
import pep_evolucao_db as evdb
import tema
import progressao_nutricional as progressao
import monitoramento_enteral


class FormEvolucaoUI(ctk.CTkFrame):
    def __init__(
        self, ui, registro, form_registro, container=None,
        exibir_previa_evolucao=True, container_dieta=None,
    ):
        self.ui, self.reg, self.form_registro = ui, registro, form_registro
        self.app = ui.app
        self.embutido = container is not None
        self.container_dieta = container_dieta
        self.exibir_previa_evolucao = bool(exibir_previa_evolucao)
        self.painel = None
        if container is None:
            self.painel = self.app.abrir_painel_modal(
                "Evolução nutricional", lambda: None, largura=620)
            pai = self.painel
        else:
            pai = container
        super().__init__(pai, fg_color="transparent")
        self.pack(fill="both", expand=True)
        self.db = ui.db
        self.paciente = mdb.obter_paciente(self.db, registro.get("id_paciente")) or {}
        self.equipe = evdb.listar_equipe(self.db)
        self.estagiarios = [m for m in self.equipe if m["funcao"] == "estagiario"]
        self.nutricionistas = [m for m in self.equipe if m["funcao"] == "nutricionista" and m["id_usuario"]]
        self.copeiras = [m for m in self.equipe if m["funcao"] == "copeira"]
        self.dados_existentes = registro.get("evolucao") or {}
        self.id_rascunho = self.dados_existentes.get("id_rascunho")
        self.colaboradores_existentes = []
        self.elaborador_existente_id = None
        self._rascunho_fechado = False
        if self.id_rascunho:
            atual = evdb.obter_rascunho(self.db, self.id_rascunho)
            self._rascunho_fechado = bool(atual and atual["status"] == "fechada")
            if atual:
                self.dados_existentes = atual["dados"]
                self.colaboradores_existentes = [
                    int(m["id_membro"]) for m in (atual.get("colaboradores") or [])
                    if m.get("id_membro") is not None
                ]
                self.elaborador_existente_id = atual.get("id_elaborador")
                if (
                    self.elaborador_existente_id is not None
                    and int(self.elaborador_existente_id) not in self.colaboradores_existentes
                ):
                    self.colaboradores_existentes.append(int(self.elaborador_existente_id))
        self._montar()
        self._preencher()
        self._atualizar_correcao()
        self._atualizar_progressao_antropometrica()
        self._atualizar_previa_evolucao()

    def _secao(self, pai, titulo, *, ocultar_embutido=False):
        card = tema.cartao(pai, corner_radius=14)
        card.pack(fill="x", padx=12, pady=(0, 8))
        if ocultar_embutido and self.embutido:
            card.pack_forget()
        ctk.CTkLabel(card, text=titulo, font=tema.fonte(14, "bold"),
                     text_color=tema.VERDE).pack(anchor="w", padx=12, pady=(10, 6))
        return card

    def _entry(self, pai, texto, valor="", largura=140):
        """Entrada com rótulo permanente, visível mesmo depois de receber foco."""
        bloco = ctk.CTkFrame(pai, fg_color="transparent")
        bloco.pack(side="left", padx=(0, 8), pady=(0, 8), anchor="n")
        ctk.CTkLabel(bloco, text=texto, anchor="w", justify="left",
                     font=tema.fonte(10), text_color=tema.SUAVE).pack(anchor="w", pady=(0, 3))
        entrada = ctk.CTkEntry(bloco, width=largura, placeholder_text="", border_color=tema.BORDA)
        if valor not in (None, ""):
            entrada.insert(0, str(valor))
        entrada.pack(fill="x")
        return entrada

    def _montar(self):
        raiz = (
            ctk.CTkFrame(self, fg_color="transparent")
            if self.embutido else ctk.CTkScrollableFrame(self, fg_color="transparent")
        )
        raiz.pack(fill="both", expand=True)
        raiz_dieta = self.container_dieta or raiz
        ctk.CTkLabel(
            raiz,
            text=(
                "EVOLUÇÃO NUTRICIONAL"
                if self.exibir_previa_evolucao
                else "OBSERVAÇÕES, CONDUTA E EQUIPE RESPONSÁVEL"
            ),
            font=tema.fonte(22, "bold"), text_color=tema.VERDE_ESC,
        ).pack(anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(raiz,
                     text=f"{self.reg.get('nome_paciente', 'Paciente')} · {mdb.iso_para_br(self.reg.get('data', ''))}",
                     font=tema.fonte(12), text_color=tema.SUAVE).pack(anchor="w", padx=18, pady=(0, 12))

        q = self._secao(raiz, "Dados clínicos e metas", ocultar_embutido=True)
        self.lbl_antropometria = ctk.CTkLabel(q, text="", justify="left", anchor="w",
                                               font=tema.fonte(12), text_color=tema.TEXTO)
        self.lbl_antropometria.pack(fill="x", padx=12, pady=(0, 4))
        self.lbl_progressao = ctk.CTkLabel(
            q, text="", justify="left", anchor="w", font=tema.fonte(11),
            text_color=tema.TEXTO, wraplength=780)
        self.lbl_progressao.pack(fill="x", padx=12, pady=(0, 8))
        self.lbl_correcao = ctk.CTkLabel(q, text="", justify="left", anchor="w",
                                         font=tema.fonte(11), text_color=tema.LARANJA_TEXTO,
                                         wraplength=760)
        self.lbl_correcao.pack(fill="x", padx=12, pady=(0, 8))
        linha = ctk.CTkFrame(q, fg_color="transparent")
        linha.pack(fill="x", padx=12)
        self.e_kcal_kg = self._entry(linha, "kcal/kg/dia", largura=120)
        self.e_ptn_kg = self._entry(linha, "g proteína/kg/dia", largura=140)
        self.lbl_metas = ctk.CTkLabel(q, text="", font=tema.fonte(12, "bold"),
                                      text_color=tema.VERDE_ESC)
        self.lbl_metas.pack(anchor="w", padx=12, pady=(0, 10))
        self.e_kcal_kg.bind("<KeyRelease>", lambda _e: self._atualizar_metas())
        self.e_ptn_kg.bind("<KeyRelease>", lambda _e: self._atualizar_metas())

        q = self._secao(raiz, "DVA e via de alimentação", ocultar_embutido=True)
        linha = ctk.CTkFrame(q, fg_color="transparent")
        linha.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(linha, text="DVA (Drogas vasoativas):", width=170, anchor="w").pack(side="left")
        self.seg_dva = tema.segmentado(linha, values=["Sim", "Não"], width=130)
        self.seg_dva.set("Não")
        self.seg_dva.pack(side="left")
        ctk.CTkLabel(linha, text=f"Via: {self.reg.get('via') or 'não informada'}",
                     font=tema.fonte(12, "bold"), text_color=tema.TEXTO).pack(side="left", padx=18)
        reav = mdb.iso_para_br(self.reg.get("data_reavaliacao"))
        nrs_class = self.reg.get("nrs2002_classificacao") or "não classificado"
        self.lbl_via = ctk.CTkLabel(q, text=f"NRS-2002: {nrs_class} · Próxima reavaliação: {reav or 'não definida'}",
                                    font=tema.fonte(11), text_color=tema.SUAVE)
        self.lbl_via.pack(anchor="w", padx=12, pady=(0, 8))

        cfg_porcoes = mdb.obter_config(self.db, "porcoes_orais_ml", "70,100,130,160,200")
        try:
            self.porcoes_orais = sorted({int(x.strip()) for x in str(cfg_porcoes).split(",") if int(x.strip()) > 0})
        except (TypeError, ValueError):
            self.porcoes_orais = [70, 100, 130, 160, 200]
        if not self.porcoes_orais:
            self.porcoes_orais = [70, 100, 130, 160, 200]
        self.q_oral = self._secao(raiz_dieta, "Via oral — TNO e porção autorizada")
        linha = ctk.CTkFrame(self.q_oral, fg_color="transparent")
        linha.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(linha, text="TNO:", width=55, anchor="w").pack(side="left")
        self.cb_tno = ctk.CTkComboBox(linha, values=["—"] + list(regras.TNO_PERCENTUAIS), width=150, state="readonly")
        self.cb_tno.set("—")
        self.cb_tno.pack(side="left", padx=(0, 12))
        ctk.CTkLabel(linha, text="Porção (mL):", anchor="w").pack(side="left")
        self.cb_porcao = ctk.CTkComboBox(linha, values=[str(x) for x in self.porcoes_orais], width=100, state="readonly")
        self.cb_porcao.set(str(self.porcoes_orais[0]))
        self.cb_porcao.pack(side="left", padx=8)
        self.var_solicitar_porcao = tk.IntVar(value=0)
        ctk.CTkCheckBox(self.q_oral, text="Solicitar atualização da porção no mapa das copeiras",
                        variable=self.var_solicitar_porcao).pack(anchor="w", padx=12, pady=(0, 10))

        self.q_enteral = self._secao(raiz_dieta, "Via enteral — TNE, fórmula e progressão")
        self.tne_vars = {}
        linha = ctk.CTkFrame(self.q_enteral, fg_color="transparent")
        linha.pack(fill="x", padx=12, pady=(0, 6))
        for motivo in ("retrolimentação", "vômitos", "diarreia"):
            var = tk.IntVar(value=0)
            ctk.CTkCheckBox(linha, text=motivo.capitalize(), variable=var).pack(side="left", padx=(0, 12))
            self.tne_vars[motivo] = var
        # O catálogo global cadastrado em Configurações é a fonte principal;
        # fórmulas antigas já vinculadas ao leito continuam disponíveis por compatibilidade.
        catalogo_formulas = mdb.listar_suplementos(
            self.db, modulo="Fórmula enteral"
        )
        formulas_por_nome = {}
        for item_formula in catalogo_formulas + list(self.reg.get("suplementos", [])):
            if (
                item_formula.get("nome")
                and item_formula.get("kcal_100") not in (None, "")
                and item_formula.get("ptn_100") not in (None, "")
            ):
                formulas_por_nome[str(item_formula["nome"])] = item_formula
        self.formulas = list(formulas_por_nome.values())
        self.formula_por_nome = {s["nome"]: s for s in self.formulas}
        nomes = list(self.formula_por_nome) or ["Sem ficha completa"]
        linha = ctk.CTkFrame(self.q_enteral, fg_color="transparent")
        linha.pack(fill="x", padx=12, pady=(0, 6))
        ctk.CTkLabel(linha, text="Fórmula:", width=65, anchor="w").pack(side="left")
        self.cb_formula = ctk.CTkComboBox(linha, values=nomes, width=260, state="readonly")
        self.cb_formula.set(nomes[0])
        self.cb_formula.pack(side="left", padx=(0, 10))
        formula_inicial = self.formulas[0] if self.formulas else {}
        etapas_iniciais = len(formula_inicial.get("refeicoes") or []) or 1
        qtd_dia_inicial = float(formula_inicial.get("qtd_dia") or 0)
        volume_inicial_etapa = qtd_dia_inicial / etapas_iniciais if qtd_dia_inicial else ""
        self.e_volume_etapa = self._entry(linha, "mL/etapa", volume_inicial_etapa, largura=95)
        self.e_etapas = self._entry(linha, "etapas/dia", str(etapas_iniciais), largura=90)
        self.cb_formula.bind("<<ComboboxSelected>>", self._atualizar_formula)
        linha = ctk.CTkFrame(self.q_enteral, fg_color="transparent")
        linha.pack(fill="x", padx=12, pady=(0, 6))
        self.var_bomba = tk.IntVar(value=0)
        ctk.CTkCheckBox(linha, text="Utiliza bomba de infusão", variable=self.var_bomba).pack(side="left", padx=(0, 16))
        self.e_horas_adm = self._entry(linha, "tempo de administração (h)", "", largura=175)
        self.e_fator_gotas = self._entry(linha, "fator do equipo (gotas/mL)", "", largura=190)
        self.var_progressao = tk.IntVar(value=0)
        ctk.CTkCheckBox(linha, text="Solicitar progressão enteral automática", variable=self.var_progressao).pack(side="left")
        linha = ctk.CTkFrame(self.q_enteral, fg_color="transparent")
        linha.pack(fill="x", padx=12, pady=(0, 8))
        self.e_incremento = self._entry(linha, "incremento (mL/dia ou por refeição)", "", largura=150)
        self.e_dias = self._entry(linha, "prazo (dias, modo volume)", "4", largura=100)
        self.e_volume_maximo = self._entry(linha, "volume máximo/dia (mL)", "", largura=170)
        self.var_tolerancia = tk.IntVar(value=1)
        ctk.CTkCheckBox(linha, text="Boa tolerância", variable=self.var_tolerancia).pack(side="left", padx=(0, 12))
        self.var_restricao = tk.IntVar(value=0)
        ctk.CTkCheckBox(linha, text="Restrição clínica", variable=self.var_restricao).pack(side="left")
        ctk.CTkLabel(self.q_enteral,
                     text="O modo de evolução é definido em Configurações. No modo por volume, informe o incremento diário. No modo percentual, informe o incremento em mL por refeição; o sistema compara a oferta com as metas energética e proteica e aplica esse incremento nesta ordem: almoço, jantar, desjejum, colação, lanche da tarde e ceia, interrompendo ao atingir a meta ou o volume máximo. A execução exige boa tolerância e ausência de restrição clínica.",
                     font=tema.fonte(10), text_color=tema.SUAVE, wraplength=760,
                     justify="left").pack(anchor="w", padx=12, pady=(0, 8))

        q = self._secao(raiz, "Suplementação por etapa", ocultar_embutido=True)
        self.sup_fields = []
        for s in self.reg.get("suplementos", []):
            linha = ctk.CTkFrame(q, fg_color="transparent")
            linha.pack(fill="x", padx=12, pady=2)
            ctk.CTkLabel(linha, text=s.get("nome", "Suplemento"), width=220,
                         anchor="w", text_color=tema.TEXTO).pack(side="left")
            etapas_padrao = len(s.get("refeicoes") or []) or 1
            total_padrao = float(s.get("qtd_dia") or 0)
            qtd_padrao = total_padrao / etapas_padrao if total_padrao else ""
            qtd = self._entry(linha, "quantidade/etapa", qtd_padrao, 105)
            ctk.CTkLabel(linha, text=s.get("unidade") or "", width=35).pack(side="left")
            etapas = self._entry(linha, "etapas/dia", str(etapas_padrao), 85)
            self.sup_fields.append((s, qtd, etapas))


        q_caracteristicas = self._secao(raiz, "Características nutricionais e recomendações por idade", ocultar_embutido=True)
        recomendacoes_caracteristicas = mdb.recomendacoes_caracteristicas(self.db, self.reg)
        recomendacoes_visiveis = [
            item for item in recomendacoes_caracteristicas
            if not (item.get("sigla") == "DRC" and self.reg.get("drc"))
        ]
        self._labels_recomendacoes = []

        def _adicionar_rotulo_recomendacao(texto, *, fonte=False, destaque=False, pady=(0, 2)):
            label = ctk.CTkLabel(
                q_caracteristicas, text=texto, anchor="w", justify="left",
                font=tema.fonte(10 if fonte else 12, "bold" if destaque else "normal"),
                text_color=tema.SUAVE if fonte else tema.VERDE_ESC if destaque else tema.TEXTO,
                wraplength=520,
            )
            label.pack(fill="x", anchor="w", padx=12, pady=pady)
            self._labels_recomendacoes.append(label)

        if not recomendacoes_visiveis:
            _adicionar_rotulo_recomendacao(
                "Nenhuma característica nutricional marcada no Mapa.",
                pady=(0, 8),
            )
        for item in recomendacoes_visiveis:
            faixa = f' · {item["faixa_etaria"]}' if item.get("faixa_etaria") else ""
            titulo_carac = f'{item.get("sigla") or ""} — {item.get("nome") or ""}{faixa}'.strip(" —")
            _adicionar_rotulo_recomendacao(titulo_carac, destaque=True)
            valores = item.get("valores") or {}
            if valores:
                _adicionar_rotulo_recomendacao(
                    " · ".join(f"{chave}: {valor}" for chave, valor in valores.items())
                )
            texto_recomendacao = item.get("mensagem") or item.get("legenda") or ""
            if texto_recomendacao:
                _adicionar_rotulo_recomendacao(str(texto_recomendacao))
            if item.get("citacao"):
                _adicionar_rotulo_recomendacao(
                    "Fonte: " + str(item["citacao"]), fonte=True, pady=(0, 8)
                )

        def _ajustar_largura_recomendacoes(_evento=None):
            try:
                largura = max(280, int(q_caracteristicas.winfo_width()) - 48)
            except (AttributeError, tk.TclError, TypeError, ValueError):
                largura = 520
            for label in self._labels_recomendacoes:
                try:
                    label.configure(wraplength=largura)
                except tk.TclError:
                    pass

        q_caracteristicas.bind("<Configure>", _ajustar_largura_recomendacoes, add="+")
        q_caracteristicas.after_idle(_ajustar_largura_recomendacoes)

        # O Mapa já registra DRC; esta seção existe somente para complementar a classificação renal.
        if self.reg.get("drc"):
            q_renal = self._secao(raiz, "Avaliação renal — KDIGO 2024 / KDOQI 2020")
            linha = ctk.CTkFrame(q_renal, fg_color="transparent")
            linha.pack(fill="x", padx=12, pady=(0, 5))
            ctk.CTkLabel(linha, text="Referência:", width=85, anchor="w").pack(side="left")
            self.cb_renal_ref = ctk.CTkComboBox(linha, values=["KDIGO 2024", "KDOQI 2020"],
                                                width=150, state="readonly")
            self.cb_renal_ref.set("KDIGO 2024")
            self.cb_renal_ref.pack(side="left", padx=(0, 12))
            ctk.CTkLabel(
                linha, text="DRC: marcada no Mapa",
                text_color=tema.VERDE_ESC, font=tema.fonte(11, "bold"),
            ).pack(side="left", padx=(0, 12))
            ctk.CTkLabel(linha, text="Lesão renal aguda (LRA) associada?").pack(side="left", padx=(0, 5))
            self.cb_lra_associada = ctk.CTkComboBox(
                linha, values=["Não", "Sim"], width=90, state="readonly")
            self.cb_lra_associada.set("Não")
            self.cb_lra_associada.pack(side="left", padx=(0, 8))
            linha = ctk.CTkFrame(q_renal, fg_color="transparent")
            linha.pack(fill="x", padx=12, pady=(0, 5))
            ctk.CTkLabel(linha, text="Estágio G (TFGe):", width=115, anchor="w").pack(side="left")
            self.cb_estagio_renal = ctk.CTkComboBox(linha, values=["—", "G1", "G2", "G3a", "G3b", "G4", "G5"],
                                                    width=90, state="readonly")
            self.cb_estagio_renal.set("—")
            self._estagio_renal_derivado_da_tfge = False
            self.cb_estagio_renal.pack(side="left", padx=(0, 8))
            ctk.CTkLabel(
                q_renal,
                text=("Categorias de TFGe (mL/min/1,73 m²): G1 ≥ 90; G2 60–89; "
                      "G3a 45–59; G3b 30–44; G4 15–29; G5 < 15. "
                      "A classificação G é definida pela TFGe, não por uma porcentagem de função renal."),
                wraplength=900, justify="left", anchor="w",
                text_color=tema.SUAVE, font=tema.fonte(10)
            ).pack(fill="x", padx=12, pady=(0, 6))
            self.e_tfge = self._entry(linha, "TFGe (mL/min/1,73 m²)", "", 170)
            self.e_tfge.bind("<KeyRelease>", lambda _e: self._atualizar_estagio_tfge())
            self.e_albuminuria = self._entry(linha, "Albuminúria (mg/g)", "", 145)
            linha = ctk.CTkFrame(q_renal, fg_color="transparent")
            linha.pack(fill="x", padx=12, pady=(0, 5))
            self.e_frequencia_dialise = self._entry(linha, "sessões/semana", "", 120)
            self.e_duracao_dialise = self._entry(linha, "horas/sessão", "", 115)
            self.e_inicio_dialise = self._entry(linha, "início da diálise", "", 145)
            self.cb_estabilidade_renal = ctk.CTkComboBox(
                linha, values=["Não informada", "Estável", "Instável"], width=145, state="readonly")
            self.cb_estabilidade_renal.set("Não informada")
            self.cb_estabilidade_renal.pack(side="left", padx=(0, 8), pady=(0, 8))
            linha = ctk.CTkFrame(q_renal, fg_color="transparent")
            linha.pack(fill="x", padx=12, pady=(0, 5))
            ctk.CTkLabel(q_renal, text="Exames complementares para estimar a função renal",
                         font=tema.fonte(11, "bold"), text_color=tema.TEXTO
                         ).pack(anchor="w", padx=12, pady=(4, 3))
            linha = ctk.CTkFrame(q_renal, fg_color="transparent")
            linha.pack(fill="x", padx=12, pady=(0, 5))
            self.e_creatinina = self._entry(linha, "Creatinina (mg/dL)", "", 135)
            self.e_ureia = self._entry(linha, "Ureia (mg/dL)", "", 115)
            self.e_albumina_serica = self._entry(linha, "Albumina sérica (g/dL)", "", 150)
            ctk.CTkButton(linha, text="Avaliar referência proteica", command=self._avaliar_renal,
                          width=190, fg_color=tema.VERDE).pack(side="left", padx=(0, 8), pady=(0, 8))
            self.lbl_renal = ctk.CTkLabel(
                q_renal, text="A avaliação renal não altera automaticamente a meta proteica.",
                text_color=tema.SUAVE, wraplength=900, justify="left", anchor="w"
            )
            self.lbl_renal.pack(fill="x", padx=12, pady=(0, 8))
            self.lbl_renal_apoio = ctk.CTkLabel(
                q_renal, text="A TFGe deve vir do laudo. Creatinina, ureia e albumina sérica são dados complementares.",
                text_color=tema.SUAVE, wraplength=900, justify="left",
                font=tema.fonte(10), anchor="w"
            )
            self.lbl_renal_apoio.pack(fill="x", padx=12, pady=(0, 8))
            def _ajustar_largura_renal(_evento=None):
                try:
                    largura_util = max(320, q_renal.winfo_width() - 44)
                    self.lbl_renal.configure(wraplength=largura_util)
                    self.lbl_renal_apoio.configure(wraplength=largura_util)
                except tk.TclError:
                    pass
            q_renal.bind("<Configure>", _ajustar_largura_renal, add="+")
            q_renal.after_idle(_ajustar_largura_renal)

        q = self._secao(raiz, "Etapa 7 — Observações da Nutrição")
        ctk.CTkLabel(
            q, text="Observações clínicas", font=tema.fonte(11, "bold"),
            text_color=tema.SUAVE,
        ).pack(anchor="w", padx=12, pady=(0, 4))
        self.t_observacoes = AutoGrowTextbox(q, height=75, border_width=1, border_color=tema.BORDA)
        self.t_observacoes.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(
            q, text="Conduta nutricional", font=tema.fonte(11, "bold"),
            text_color=tema.SUAVE,
        ).pack(anchor="w", padx=12, pady=(0, 4))
        self.t_conduta = AutoGrowTextbox(q, height=75, border_width=1, border_color=tema.BORDA)
        self.t_conduta.pack(fill="x", padx=12, pady=(0, 6))
        ctk.CTkButton(
            q, text="Copiar conduta", command=self._copiar_conduta,
            width=160, height=38, corner_radius=9, fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
        ).pack(anchor="e", padx=12, pady=(0, 10))

        q = self._secao(raiz, "Equipe responsável")
        ctk.CTkLabel(q, text="Elaborador principal (estagiário ou nutricionista):",
                     font=tema.fonte(11), text_color=tema.TEXTO).pack(anchor="w", padx=12)
        self.cb_elaborador = ctk.CTkComboBox(
            q, values=["Cadastre um integrante"], width=360, state="readonly")
        self.cb_elaborador.set("Cadastre um integrante")
        self.cb_elaborador.pack(anchor="w", padx=12, pady=(4, 8))
        self.frame_colaboradores = ctk.CTkFrame(q, fg_color="transparent")
        self.frame_colaboradores.pack(fill="x", padx=12, pady=(0, 4))
        self.colab_vars = {}
        self.b_adicionar_equipe = ctk.CTkButton(
            q, text="Adicionar integrante à equipe", command=self._adicionar_membro_equipe,
            width=220, height=32, fg_color=tema.SUAVE, hover_color=tema.VERDE_ESC)
        self.b_adicionar_equipe.pack(anchor="w", padx=12, pady=(2, 8))
        ctk.CTkLabel(q, text="Nutricionista que revisará e fechará:", font=tema.fonte(11),
                     text_color=tema.TEXTO).pack(anchor="w", padx=12, pady=(8, 2))
        self.cb_revisor = ctk.CTkComboBox(
            q, values=["Cadastre um nutricionista"], width=360, state="readonly")
        self.cb_revisor.set("Cadastre um nutricionista")
        self.cb_revisor.pack(anchor="w", padx=12, pady=(0, 6))
        self.e_senha = ctk.CTkEntry(q, width=250, placeholder_text="Senha do nutricionista", show="*")
        self.e_senha.pack(anchor="w", padx=12, pady=(0, 8))
        self.var_autorizar_progressao = tk.IntVar(value=0)
        ctk.CTkCheckBox(q, text="Na revisão, autorizar progressão enteral solicitada",
                        variable=self.var_autorizar_progressao).pack(anchor="w", padx=12, pady=2)
        self.var_autorizar_porcao = tk.IntVar(value=0)
        ctk.CTkCheckBox(q, text="Na revisão, autorizar porção oral solicitada",
                        variable=self.var_autorizar_porcao).pack(anchor="w", padx=12, pady=(2, 10))
        self._atualizar_equipe(
            preservar=False, selecionar_ids=self.colaboradores_existentes
        )
        if self.elaborador_existente_id is not None:
            principal = next(
                (m for m in self.equipe if m["id_membro"] == int(self.elaborador_existente_id)),
                None,
            )
            if principal:
                self.cb_elaborador.set(
                    f"{principal['id_membro']} — {principal['nome']}"
                )

        if self.exibir_previa_evolucao:
            q_evolucao = self._secao(raiz, "Etapa 8 — Evolução Nutricional")
            ctk.CTkLabel(
                q_evolucao,
                text="Prévia gerada a partir dos dados estruturados, observações e conduta. Revise antes de copiar ou fechar.",
                font=tema.fonte(10), text_color=tema.SUAVE, wraplength=760, justify="left",
            ).pack(anchor="w", padx=12, pady=(0, 6))
            self.t_evolucao = AutoGrowTextbox(
                q_evolucao, height=190, border_width=1, border_color=tema.BORDA,
            )
            self.t_evolucao.pack(fill="x", padx=12, pady=(0, 8))
            botoes_evolucao = ctk.CTkFrame(q_evolucao, fg_color="transparent")
            botoes_evolucao.pack(fill="x", padx=12, pady=(0, 10))
            ctk.CTkButton(
                botoes_evolucao, text="Gerar/atualizar evolução",
                command=self._atualizar_previa_evolucao, width=190,
                fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
            ).pack(side="left")
            ctk.CTkButton(
                botoes_evolucao, text="Copiar evolução",
                command=self._copiar_evolucao, width=150,
                fg_color=tema.SUAVE, hover_color=tema.VERDE_ESC,
            ).pack(side="right")
        else:
            # O editor de observações/conduta continua funcional na etapa 7,
            # mas a prévia completa é exibida somente na etapa 8 do formulário
            # principal do Mapa. Este Textbox não é gerenciado por geometria:
            # os métodos internos do PEP podem atualizá-lo sem mostrá-lo.
            self.t_evolucao = AutoGrowTextbox(
                self, height=1, width=1,
                border_width=0, fg_color="transparent",
            )

        self.lbl_status = ctk.CTkLabel(raiz, text="", font=tema.fonte(11), text_color=tema.SUAVE,
                                       wraplength=760, justify="left")
        self.lbl_status.pack(anchor="w", padx=16, pady=(0, 8))
        rodape = ctk.CTkFrame(raiz, fg_color="transparent")
        rodape.pack(fill="x", padx=12, pady=(0, 14))
        self.b_salvar = ctk.CTkButton(rodape, text="Salvar rascunho", command=self._salvar_rascunho,
                                      fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER)
        self.b_salvar.pack(side="left", padx=(0, 8))
        self.b_fechar = ctk.CTkButton(rodape, text="Revisar e fechar", command=self._fechar,
                                      fg_color=tema.LARANJA, hover_color=tema.LARANJA_TEXTO)
        self.b_fechar.pack(side="left", padx=8)
        if not self.embutido:
            ctk.CTkButton(rodape, text="Voltar ao registro", command=self._fechar_painel,
                          fg_color=tema.SUAVE, hover_color=tema.VERDE_ESC).pack(side="right")
        if self._rascunho_fechado:
            self._somente_leitura()

    def _atualizar_formula(self, _evento=None):
        ficha = self.formula_por_nome.get(self.cb_formula.get())
        if not ficha:
            return
        etapas = len(ficha.get("refeicoes") or []) or 1
        total = float(ficha.get("qtd_dia") or 0)
        volume = total / etapas if total else ""
        self.e_volume_etapa.delete(0, "end")
        if volume != "":
            self.e_volume_etapa.insert(0, str(round(volume, 2)))
        self.e_etapas.delete(0, "end")
        self.e_etapas.insert(0, str(etapas))

    def _preencher(self):
        dados = self.dados_existentes if isinstance(self.dados_existentes, dict) else {}
        self.seg_dva.set("Sim" if dados.get("dva") is True else "Não")
        if dados.get("tno") in regras.TNO_PERCENTUAIS:
            self.cb_tno.set(dados["tno"])
        if dados.get("porcao_oral_ml") is not None:
            self.cb_porcao.set(str(dados["porcao_oral_ml"]))
        self.var_solicitar_porcao.set(int(bool(dados.get("porcao_oral_solicitada"))))
        for motivo, var in self.tne_vars.items():
            var.set(int(motivo in (dados.get("tne_motivos") or [])))
        dieta = dados.get("dieta_enteral") or {}
        if dieta.get("nome") in self.formula_por_nome:
            self.cb_formula.set(dieta["nome"])
        _set = lambda e, v: (e.delete(0, "end"), e.insert(0, str(v)) if v not in (None, "") else None)
        if self.reg.get("drc"):
            renal = dados.get("avaliacao_renal") or {}
            self.cb_renal_ref.set(renal.get("referencia") or "KDIGO 2024")
            condicao_salva = str(renal.get("condicao_renal") or "DRC").upper()
            self.cb_lra_associada.set(
                "Sim" if condicao_salva in ("LRA", "DRC + LRA") else "Não"
            )
            self.cb_estagio_renal.set(renal.get("estagio") or renal.get("estagio_informado") or "—")
            tfge_salva = renal.get("tfge_ml_min_173")
            _set(self.e_tfge, tfge_salva)
            if tfge_salva not in (None, ""):
                self._atualizar_estagio_tfge()
            _set(self.e_albuminuria, renal.get("albuminuria_mg_g"))
            modalidade_salva = renal.get("modalidade_tratamento") or self.reg.get("modalidade_drc")
            modalidade = str(modalidade_salva or "nao_informada").strip().casefold()
            if modalidade in ("hemodiálise", "hemodialise"):
                modalidade = "hemodialise"
            elif modalidade in ("diálise peritoneal", "dialise peritoneal", "peritoneal"):
                modalidade = "peritoneal"
            elif modalidade in ("tratamento conservador", "conservador"):
                modalidade = "conservador"
            self.modalidade_renal = modalidade
            _set(self.e_frequencia_dialise, renal.get("frequencia_dialise_semana"))
            _set(self.e_duracao_dialise, renal.get("duracao_dialise_horas"))
            _set(self.e_inicio_dialise, renal.get("inicio_dialise"))
            self.cb_estabilidade_renal.set({"estavel": "Estável", "instavel": "Instável",
                                            "nao_informada": "Não informada"}.get(
                                                renal.get("estabilidade_metabolica"), "Não informada"))
            _set(self.e_creatinina, (renal.get("exames_apoio") or {}).get("creatinina"))
            _set(self.e_ureia, (renal.get("exames_apoio") or {}).get("ureia"))
            _set(self.e_albumina_serica, (renal.get("exames_apoio") or {}).get("albumina_serica"))
            self._avaliar_renal()
        _set(self.e_volume_etapa, dieta.get("volume_por_etapa_ml"))
        _set(self.e_etapas, dieta.get("etapas", 1))
        progressao = dados.get("progressao_enteral") or {}
        self.var_progressao.set(int(bool(progressao.get("solicitada"))))
        _set(self.e_incremento, progressao.get("incremento_diario_ml") if progressao.get("incremento_diario_informado") else None)
        _set(self.e_dias, progressao.get("dias_alvo", 4))
        bomba_salva = dados.get("bomba") or {}
        self.var_bomba.set(int(bool(bomba_salva.get("usa_bomba"))))
        _set(self.e_horas_adm, bomba_salva.get("duracao_horas"))
        _set(self.e_fator_gotas, bomba_salva.get("fator_gotas_ml"))
        self.var_tolerancia.set(int(bool(progressao.get("tolerancia", True))))
        self.var_restricao.set(int(bool(progressao.get("restricao", False))))
        metas = dados.get("metas") or {}
        _set(self.e_kcal_kg, metas.get("kcal_kg"))
        _set(self.e_ptn_kg, metas.get("proteina_g_kg"))
        self.t_observacoes.insert("1.0", dados.get("observacoes") or "")
        self.t_conduta.insert("1.0", dados.get("conduta") or "")
        for s, qtd, etapas in self.sup_fields:
            salvo = (
                None if self.embutido
                else next((x for x in dados.get("suplementacao", []) if x.get("nome") == s.get("nome")), None)
            )
            if salvo:
                _set(qtd, salvo.get("quantidade"))
                _set(etapas, salvo.get("etapas", 1))
        if self.embutido:
            peso_mapa = self._peso_nutricional()
            for chave, campo in (
                ("meta_kcal", self.e_kcal_kg),
                ("meta_proteina_g", self.e_ptn_kg),
            ):
                total = self.reg.get(chave)
                valor = (
                    round(float(total) / peso_mapa, 2)
                    if total not in (None, "") and peso_mapa and peso_mapa > 0
                    else ""
                )
                _set(campo, valor)
        elif not metas and self._peso_nutricional():
            peso = self._peso_nutricional()
            if self.reg.get("meta_kcal"):
                _set(self.e_kcal_kg, round(float(self.reg["meta_kcal"]) / peso, 2))
            if self.reg.get("meta_proteina_g"):
                _set(self.e_ptn_kg, round(float(self.reg["meta_proteina_g"]) / peso, 2))
        self._atualizar_metas()

    def _atualizar_correcao(self):
        if self.reg.get("antropometria_nao_realizada"):
            self.lbl_correcao.configure(text="")
            return
        try:
            av = json.loads(self.reg.get("avaliacao_json") or "{}")
        except (TypeError, ValueError):
            av = {}
        resultado = av.get("resultado") or av
        if not resultado.get("ajustou"):
            self.lbl_correcao.configure(text="")
            return
        original = resultado.get("peso")
        final = resultado.get("ajustado", av.get("peso_ajustado"))
        if original in (None, "") or final in (None, ""):
            avisos = resultado.get("avisos") or av.get("avisos") or []
            self.lbl_correcao.configure(
                text="Correção antropométrica não calculável. " + " ".join(str(x) for x in avisos),
                text_color=tema.ERRO)
            return
        dados_av = resultado.get("dados") or av.get("dados") or {}
        edema = avaliacao.EDEMA.get(dados_av.get("edema"), 0)
        ascite = avaliacao.ASCITE.get(dados_av.get("ascite"), 0)
        amputacao = resultado.get("amput_pct", 0)
        self.lbl_correcao.configure(
            text=("Correção antropométrica — " +
                  f"peso original: {regras.formatar_numero_pt(original, 1)} kg; " +
                  f"edema: {regras.formatar_numero_pt(edema, 1)} kg; " +
                  f"ascite: {regras.formatar_numero_pt(ascite, 1)} kg; " +
                  f"amputação: {regras.formatar_numero_pt(amputacao, 1)}%; " +
                  f"peso nutricional final: {regras.formatar_numero_pt(final, 1)} kg."))


    @staticmethod
    def _tri_bool(texto):
        return True if texto == "Sim" else False if texto == "Não" else None

    def _dados_renal(self):
        modalidade = str(self.reg.get("modalidade_drc") or getattr(self, "modalidade_renal", "nao_informada")).strip().casefold()
        if modalidade in ("hemodiálise", "hemodialise"):
            modalidade = "hemodialise"
        elif modalidade in ("diálise peritoneal", "dialise peritoneal", "peritoneal"):
            modalidade = "peritoneal"
        elif modalidade in ("tratamento conservador", "conservador"):
            modalidade = "conservador"
        else:
            modalidade = "nao_informada"
        dialise = "hemodialise" if modalidade == "hemodialise" else ("peritoneal" if modalidade == "peritoneal" else "nao")
        estabilidade = {"Estável": "estavel", "Instável": "instavel",
                        "Não informada": "nao_informada"}.get(self.cb_estabilidade_renal.get(), "nao_informada")
        nrs_salvo = self.reg.get("nrs2002_json") or {}
        if isinstance(nrs_salvo, str):
            try:
                nrs_salvo = json.loads(nrs_salvo or "{}")
            except (TypeError, ValueError):
                nrs_salvo = {}
        escore_nrs = nrs_salvo.get("escore") if isinstance(nrs_salvo, dict) else None
        try:
            risco_nrs = bool(
                isinstance(nrs_salvo, dict) and nrs_salvo.get("completo") is True
                and escore_nrs not in (None, "") and float(escore_nrs) >= 3
            )
        except (TypeError, ValueError):
            risco_nrs = False
        try:
            idade_indicador = float(str(self.reg.get("idade_anos") or "").replace(",", "."))
            pp_indicador = float(str(self.reg.get("pp_cm") or "").replace(",", "."))
        except (TypeError, ValueError):
            idade_indicador = pp_indicador = None
        avaliacao_salva = self.reg.get("avaliacao_json") or {}
        if isinstance(avaliacao_salva, str):
            try:
                avaliacao_salva = json.loads(avaliacao_salva or "{}")
            except (TypeError, ValueError):
                avaliacao_salva = {}
        dados_antropometricos_salvos = (
            avaliacao_salva.get("dados") or {}
            if isinstance(avaliacao_salva, dict) else {}
        )
        edema_indicador = str(dados_antropometricos_salvos.get("edema") or "").strip().casefold()
        edema_presente = bool(
            edema_indicador and edema_indicador not in ("ausente", "não", "nao", "none", "0")
        )
        indicador_muscular = bool(
            not self.reg.get("antropometria_nao_realizada")
            and idade_indicador is not None and idade_indicador >= 65
            and pp_indicador is not None and pp_indicador < 31
            and not edema_presente
        )
        dados = {
            "referencia": self.cb_renal_ref.get(),
            "risco_desnutricao": risco_nrs,
            "indicador_baixa_massa_muscular": indicador_muscular,
            "condicao_renal": "DRC + LRA" if self.cb_lra_associada.get() == "Sim" else "DRC",
            "drc_confirmada": True,
            "modalidade_tratamento": modalidade,
            "estagio": None if self.cb_estagio_renal.get() == "—" else self.cb_estagio_renal.get(),
            "tfge": self.e_tfge.get().strip() or None,
            "albuminuria_mg_g": self.e_albuminuria.get().strip() or None,
            "dialise": dialise,
            "frequencia_dialise_semana": self.e_frequencia_dialise.get().strip() or None,
            "duracao_dialise_horas": self.e_duracao_dialise.get().strip() or None,
            "inicio_dialise": self.e_inicio_dialise.get().strip() or None,
            "estabilidade_metabolica": estabilidade,
            "creatinina": self.e_creatinina.get().strip() or None,
            "ureia": self.e_ureia.get().strip() or None,
            "albumina_serica": self.e_albumina_serica.get().strip() or None,
        }
        preenchido = (dados["condicao_renal"] != "NAO_DEFINIDA" or
                      dados["drc_confirmada"] is not None or dados["estagio"] or dados["tfge"] or
                      dados["albuminuria_mg_g"] or dados["dialise"] != "nao" or
                      dados["estabilidade_metabolica"] != "nao_informada" or
                      any(dados[k] for k in ("creatinina", "ureia", "albumina_serica")))
        if not preenchido:
            return None
        resultado = regras.avaliar_contexto_renal(
            dados, peso_kg=self._peso_nutricional(), idade_anos=self.reg.get("idade_anos"),
            diabetes=bool(self.reg.get("dm")), idade_meses=self.reg.get("idade_meses"))
        resultado["modalidade_tratamento"] = dados["modalidade_tratamento"]
        return resultado

    def _atualizar_estagio_tfge(self):
        valor_tfge = self.e_tfge.get().strip()
        # TFGe informada deriva a categoria G automaticamente. Sem TFGe, preserva
        # o estágio manual; limpa apenas o valor que o próprio campo havia derivado.
        if not valor_tfge:
            if getattr(self, "_estagio_renal_derivado_da_tfge", False):
                self.cb_estagio_renal.set("—")
                self._estagio_renal_derivado_da_tfge = False
            return
        try:
            faixa = regras.classificar_categoria_tfge(valor_tfge)
            self.cb_estagio_renal.set(faixa or "—")
            self._estagio_renal_derivado_da_tfge = bool(faixa)
        except ValueError:
            self.cb_estagio_renal.set("—")
            self._estagio_renal_derivado_da_tfge = False

    def _avaliar_renal(self):
        try:
            renal = self._dados_renal()
            if not renal:
                self.lbl_renal.configure(text="Informe dados renais para avaliar a referência.")
                return
            rec = renal["recomendacao_proteica"]
            gkg = rec.get("g_kg_dia")
            gdia = rec.get("g_dia")
            texto = rec["texto"]
            if gkg is not None:
                texto += f" Referência: {gkg} g/kg/dia"
                if gdia is not None:
                    gdia_txt = regras.formatar_numero_pt(gdia, 1) if isinstance(gdia, (int, float)) else str(gdia)
                    texto += f" ({gdia_txt} g/dia)"
                texto += "."
            if renal["faixa_tfge"]:
                texto += f" Faixa TFGe: {renal['faixa_tfge']}."
            if renal["categoria_albuminuria"]:
                texto += f" Albuminúria: {renal['categoria_albuminuria']}."
            if renal["avisos"]:
                texto += " " + " ".join(renal["avisos"])
            self.lbl_renal.configure(text=texto)
        except (ValueError, TypeError) as exc:
            self.lbl_renal.configure(text=str(exc), text_color=tema.ERRO)

    def _atualizar_metas(self):
        partes = []
        try:
            peso = self._peso_nutricional()
            kcalkg = float(self.e_kcal_kg.get().replace(",", "."))
            ptnkg = float(self.e_ptn_kg.get().replace(",", "."))
            partes.append(
                f"Meta energética: {peso * kcalkg:.0f} kcal/dia · "
                f"Meta proteica: {peso * ptnkg:.1f} g PTN/dia"
            )
        except (TypeError, ValueError):
            partes.append("Informe kcal/kg e g proteína/kg para calcular as metas energéticas e proteicas.")

        meta_hidrica = FormEvolucaoUI._dados_meta_hidrica_registro(self)
        volume_hidrico = meta_hidrica.get("meta_ml_dia")
        if volume_hidrico is not None and volume_hidrico > 0:
            texto_hidrico = f"Meta hídrica: {volume_hidrico:.0f} mL/dia"
            fator_hidrico = meta_hidrica.get("fator_ml_kg")
            peso_hidrico = meta_hidrica.get("peso_considerado_kg")
            if fator_hidrico is not None and peso_hidrico is not None:
                texto_hidrico += f" ({fator_hidrico:g} mL/kg/dia × {peso_hidrico:.1f} kg; peso corrigido)"
            elif meta_hidrica.get("metodo"):
                texto_hidrico += f" ({meta_hidrica['metodo']})"
            partes.append(texto_hidrico)

        self.lbl_metas.configure(text=" · ".join(partes))

    def _peso_nutricional(self):
        if self.reg.get("antropometria_nao_realizada"):
            return None
        try:
            av = json.loads(self.reg.get("avaliacao_json") or "{}")
        except (TypeError, ValueError):
            av = {}
        resultado = av.get("resultado") or av
        peso = resultado.get("ajustado", av.get("peso_ajustado"))
        if peso in (None, "") and resultado.get("ajustou"):
            return None
        if peso in (None, ""):
            peso = self.reg.get("peso_kg")
        return float(peso) if peso not in (None, "") else None

    def _dados_meta_hidrica_registro(self):
        """Recupera fator selecionado, método e volume hídrico salvos no Mapa/mobile."""
        avaliacao = self.reg.get("avaliacao_json") or {}
        if isinstance(avaliacao, str):
            try:
                avaliacao = json.loads(avaliacao or "{}")
            except (TypeError, ValueError):
                avaliacao = {}
        if not isinstance(avaliacao, dict):
            avaliacao = {}
        salvo = avaliacao.get("meta_hidrica") or {}
        if not isinstance(salvo, dict):
            salvo = {}
        if not salvo:
            salvo = (self.dados_existentes or {}).get("meta_hidrica") or {}
        if not isinstance(salvo, dict):
            salvo = {}
        meta_ml = self.reg.get("meta_hidrica_ml")
        if meta_ml in (None, ""):
            meta_ml = salvo.get("meta_ml_dia")
        if meta_ml in (None, ""):
            dados_existentes = self.dados_existentes or {}
            meta_ml = dados_existentes.get("meta_hidrica_ml_dia")
            if meta_ml in (None, ""):
                metas_salvas = dados_existentes.get("metas") or {}
                meta_ml = metas_salvas.get("hidrica_ml_dia")
        try:
            meta_ml = float(str(meta_ml).replace(",", ".")) if meta_ml not in (None, "") else None
        except (TypeError, ValueError):
            meta_ml = None
        try:
            fator = float(str(salvo.get("fator_ml_kg")).replace(",", ".")) if salvo.get("fator_ml_kg") not in (None, "") else None
        except (TypeError, ValueError):
            fator = None
        try:
            peso_considerado = float(str(salvo.get("peso_considerado_kg")).replace(",", ".")) if salvo.get("peso_considerado_kg") not in (None, "") else self._peso_nutricional()
        except (TypeError, ValueError):
            peso_considerado = self._peso_nutricional()
        return {
            **salvo,
            "meta_ml_dia": meta_ml,
            "fator_ml_kg": fator,
            "peso_considerado_kg": peso_considerado,
            "metodo": salvo.get("metodo") or ("DRC — 500 mL + diurese de 24 h" if self.reg.get("drc") else None),
            "drc": bool(salvo.get("drc") or self.reg.get("drc")),
        }

    def _atualizar_progressao_antropometrica(self):
        """Exibe tendência do peso e faixas documentadas, sem fechar diagnóstico."""
        id_paciente = self.reg.get("id_paciente")
        if not id_paciente:
            self.lbl_progressao.configure(
                text="Progressão antropométrica: vincule o paciente para consultar o histórico.")
            return
        try:
            historico = progressao.listar_pesos_historicos(self.db, id_paciente)
            idade = self.reg.get("idade_anos")
            if idade is None:
                nascimento = self.paciente.get("data_nascimento") or self.reg.get("data_nascimento")
                if nascimento:
                    idade = regras.idade_em_anos(nascimento, self.reg.get("data"))
            resultado = progressao.analisar_progressao_peso(historico, idade)
            self.lbl_progressao.configure(text=progressao.formatar_progressao(resultado))
        except (sqlite3.Error, ValueError, TypeError) as erro:
            self.lbl_progressao.configure(
                text=f"Progressão antropométrica indisponível: {erro}")

    def _antropometria(self):
        try:
            av = json.loads(self.reg.get("avaliacao_json") or "{}")
        except (TypeError, ValueError):
            av = {}
        try:
            oms = json.loads(self.reg.get("pediatria_oms_json") or "{}")
        except (TypeError, ValueError):
            oms = {}
        resultados = oms.get("resultados") or {}
        imc_oms = resultados.get("imc_idade") or {}
        idade_reg = self.reg.get("idade_anos")
        nascimento = self.paciente.get("data_nascimento") or self.reg.get("data_nascimento")
        data_ref = mdb.iso_para_br(self.reg.get("data"))
        if self.reg.get("antropometria_nao_realizada"):
            idade = idade_reg
            if idade is None and nascimento:
                idade = regras.idade_em_anos(nascimento, data_ref)
            return {
                "data": data_ref,
                "idade_anos": idade,
                "data_nascimento": nascimento,
                "nao_realizada": True,
                "motivo_nao_realizada": self.reg.get("motivo_antropometria_nao_realizada"),
            }
        if idade_reg is None and nascimento:
            idade_reg = regras.idade_em_anos(nascimento, data_ref)
        if idade_reg is not None and int(idade_reg) < 20:
            classificacao_oms = imc_oms.get("classificacao") if imc_oms.get("status") in ("calculado", "ok") else None
            classificacao_avaliacao = (
                av.get("classe") or (av.get("resultado") or {}).get("classe")
                or self.reg.get("imc_class")
            )
            classificacao = classificacao_oms or classificacao_avaliacao or "OMS pendente"
        else:
            classificacao = av.get("classe") or (av.get("resultado") or {}).get("classe") or self.reg.get("imc_class")
        resultado = av.get("resultado") or av
        peso = resultado.get("ajustado", av.get("peso_ajustado"))
        if peso in (None, "") and not resultado.get("ajustou"):
            peso = self.reg.get("peso_kg")
        idade = self.reg.get("idade_anos")
        if idade is None and nascimento:
            idade = regras.idade_em_anos(nascimento, data_ref)
        return {
            "data": data_ref,
            "idade_anos": idade,
            "data_nascimento": nascimento,
            "altura_cm": self.reg.get("altura_cm"),
            "altura_origem": self.reg.get("altura_origem") or "R",
            "peso_kg": peso,
            "peso_origem": self.reg.get("peso_origem") or "R",
            "peso_medido_em": self.reg.get("peso_medido_em"),
            "peso_corrigido": bool(resultado.get("ajustou") or av.get("ajustou") or (
                peso not in (None, "") and self.reg.get("peso_kg") not in (None, "") and
                abs(float(peso) - float(self.reg["peso_kg"])) > 0.0001)),
            "imc_class": classificacao,
            "aj_cm": self.reg.get("aj_cm"), "pp_cm": self.reg.get("pp_cm"),
            "pb_cm": self.reg.get("pb_cm"),
        }

    def _dados(self, para_fechamento=False):
        antropometria = self._antropometria()
        peso = self._peso_nutricional()
        txt_kcal, txt_ptn = self.e_kcal_kg.get().strip(), self.e_ptn_kg.get().strip()
        if bool(txt_kcal) != bool(txt_ptn):
            raise ValueError("Informe os dois parâmetros: kcal/kg e g proteína/kg.")
        metas = None
        if txt_kcal and txt_ptn:
            if peso is None:
                if not antropometria.get("nao_realizada"):
                    raise ValueError("Peso nutricional ausente para calcular as metas.")
                if para_fechamento:
                    raise ValueError(
                        "Não é possível fechar metas por kg sem peso nutricional nesta avaliação. "
                        "Salve o rascunho e registre a antropometria quando for possível."
                    )
            else:
                metas = regras.calcular_metas(peso, txt_kcal, txt_ptn)
        elif para_fechamento:
            raise ValueError("Informe os parâmetros energéticos e proteicos antes do fechamento.")
        meta_hidrica = self._dados_meta_hidrica_registro()
        volume_hidrico = meta_hidrica.get("meta_ml_dia")
        if metas is not None and volume_hidrico is not None:
            metas["hidrica_ml_dia"] = volume_hidrico
            if meta_hidrica.get("fator_ml_kg") is not None:
                metas["hidrica_ml_kg"] = meta_hidrica["fator_ml_kg"]
            if meta_hidrica.get("metodo"):
                metas["hidrica_metodo"] = meta_hidrica["metodo"]
        via = str(self.reg.get("via") or "").casefold()
        dados = {
            "data_evolucao": self.reg.get("data"),
            "antropometria": antropometria,
            "metas": metas,
            "meta_hidrica": meta_hidrica,
            "meta_hidrica_ml_dia": volume_hidrico,
            "via": self.reg.get("via"),
            "tipo_diabetes": self.reg.get("tipo_dm"),
            "nrs2002_classificacao": self.reg.get("nrs2002_classificacao"),
            "avaliacao_json": self.reg.get("avaliacao_json"),
            "dva": (
                bool(int(self.reg["dva"])) if self.embutido and self.reg.get("dva") not in (None, "")
                else True if self.seg_dva.get() == "Sim"
                else False if self.seg_dva.get() == "Não"
                else None
            ),
            "tno": self.cb_tno.get() if via == "oral" and self.cb_tno.get() != "—" else None,
            "tne_motivos": [m for m, v in self.tne_vars.items() if v.get()] if via == "enteral" else [],
            "dieta_oral": {
                "consistencia": self.reg.get("consistencia"),
                "caracteristicas": [
                    item["sigla"] for item in mdb.caracteristicas_selecionadas(self.db, self.reg)
                ],
            } if via == "oral" else None,
            "caracteristicas_nutricionais": mdb.recomendacoes_caracteristicas(self.db, self.reg),
            "porcao_oral_ml": int(self.cb_porcao.get()) if via == "oral" and self.cb_porcao.get() else None,
            "porcao_oral_solicitada": bool(self.var_solicitar_porcao.get()) if via == "oral" else False,
            "observacoes": self.t_observacoes.get("1.0", "end-1c").strip(),
            "conduta": self.t_conduta.get("1.0", "end-1c").strip(),
            "alergias_intolerancias": self.reg.get("alergias_intolerancias"),
        }
        ids_selecionados = {mid for mid, var in self.colab_vars.items() if var.get()}
        membro_principal = self.membro_por_op.get(self.cb_elaborador.get())
        if membro_principal:
            ids_selecionados.add(membro_principal["id_membro"])
        dados["estagiarios"] = [
            m["nome"] for m in self.equipe
            if m["id_membro"] in ids_selecionados and m["funcao"] == "estagiario"
        ]
        dados["nutricionistas"] = [
            m["nome"] for m in self.equipe
            if m["id_membro"] in ids_selecionados and m["funcao"] == "nutricionista"
        ]
        dados["copeiras"] = [
            m["nome"] for m in self.equipe
            if m["id_membro"] in ids_selecionados and m["funcao"] == "copeira"
        ]
        dados["avaliacao_renal"] = self._dados_renal() if self.reg.get("drc") else None
        suplementacao = []
        for s, qtd, etapas in ([] if self.embutido else self.sup_fields):
            quantidade_txt = qtd.get().strip()
            etapas_txt = etapas.get().strip() or "1"
            quantidade = float(quantidade_txt.replace(",", ".")) if quantidade_txt else 0
            n_etapas_num = float(etapas_txt.replace(",", "."))
            if not n_etapas_num.is_integer():
                raise ValueError(f"Número de etapas de {s.get('nome', 'suplemento')} deve ser inteiro.")
            n_etapas = int(n_etapas_num)
            if n_etapas < 1 or n_etapas > 6:
                raise ValueError(f"Etapas de {s.get('nome', 'suplemento')} devem ficar entre 1 e 6.")
            if quantidade > 0:
                refeicoes_configuradas = len(s.get("preparacoes") or s.get("refeicoes") or []) or 1
                if n_etapas > refeicoes_configuradas:
                    raise ValueError(
                        f"'{s.get('nome', 'Suplemento')}' tem {refeicoes_configuradas} refeição(ões) configurada(s). "
                        "Ajuste as refeições no editor do Mapa antes de aumentar as etapas."
                    )
                suplementacao.append({"nome": s["nome"], "quantidade": quantidade,
                                      "unidade": s.get("unidade") or "mL", "etapas": n_etapas})
        dados["suplementacao"] = [] if self.embutido else suplementacao
        if via == "enteral":
            nome = self.cb_formula.get()
            ficha = self.formula_por_nome.get(nome)
            volume_txt = self.e_volume_etapa.get().strip()
            etapas_txt = self.e_etapas.get().strip() or "1"
            volume_etapa = float(volume_txt.replace(",", ".")) if volume_txt else 0
            etapas_num = float(etapas_txt.replace(",", "."))
            if not etapas_num.is_integer():
                raise ValueError("Número de etapas da dieta enteral deve ser inteiro.")
            etapas = int(etapas_num)
            if ficha and volume_etapa > 0 and etapas > 0 and metas:
                dias_num = float((self.e_dias.get().strip() or "4").replace(",", "."))
                if not dias_num.is_integer():
                    raise ValueError("Prazo da progressão deve ser inteiro (3 ou 4 dias).")
                kcal_100 = float(ficha.get("kcal_100") or 0)
                ptn_100 = float(ficha.get("ptn_100") or 0)
                if kcal_100 <= 0 or ptn_100 <= 0:
                    raise ValueError("A ficha técnica da fórmula precisa informar energia e proteína por 100 mL maiores que zero.")
                oferta = regras.calcular_oferta_enteral(
                    volume_etapa, etapas, kcal_100, ptn_100)
                volume_meta_energetico = metas["kcal_dia"] / (kcal_100 / 100)
                volume_meta_proteico = metas["proteina_g_dia"] / (ptn_100 / 100)
                # O volume-alvo precisa atender simultaneamente energia e proteína;
                # prevalece a meta que exigir maior volume da fórmula selecionada.
                volume_meta = max(volume_meta_energetico, volume_meta_proteico)
                oferta["volume_meta_ml"] = volume_meta
                oferta["volume_meta_energetico_ml"] = volume_meta_energetico
                oferta["volume_meta_proteico_ml"] = volume_meta_proteico
                dados["oferta"] = oferta
                dados["dieta_enteral"] = {
                    "nome": nome, "volume_por_etapa_ml": volume_etapa, "etapas": etapas,
                    "kcal_100": ficha["kcal_100"], "ptn_100": ficha["ptn_100"],
                }
                dados["bomba"] = {"usa_bomba": bool(self.var_bomba.get()), "taxa_estimativa_ml_h": 10}
                tipo_formula = str(ficha.get("tipo_formula") or "").strip().casefold()
                dados["dieta_enteral"]["tipo_formula"] = tipo_formula or "nao_informado"
                if tipo_formula == "fechada":
                    horas_txt = self.e_horas_adm.get().strip()
                    if not horas_txt:
                        raise ValueError("Informe em quantas horas a dieta fechada será administrada.")
                    fator_txt = self.e_fator_gotas.get().strip()
                    if not self.var_bomba.get() and not fator_txt:
                        raise ValueError("Informe o fator de gotas/mL indicado no equipo utilizado.")
                    if self.var_bomba.get() and not fator_txt:
                        fator_txt = "20"  # ignorado no cálculo da bomba
                    # Dimensiona a administração pelo volume necessário para atingir a meta
                    # energética, não apenas pelo volume parcial atualmente selecionado.
                    administracao = regras.planejar_administracao_enteral(
                        volume_meta, ficha["kcal_100"], horas_txt,
                        usa_bomba=bool(self.var_bomba.get()), fator_gotas_ml=fator_txt)
                    administracao["volume_etapas_atual_ml"] = oferta["volume_total_ml"]
                    administracao["meta_kcal_dia"] = metas["kcal_dia"]
                    dados["bomba"].update({"duracao_horas": float(horas_txt.replace(",", "."))})
                    if not self.var_bomba.get():
                        dados["bomba"]["fator_gotas_ml"] = float(fator_txt.replace(",", "."))
                    dados["administracao_enteral"] = administracao
                try:
                    dados["administracao_real"] = monitoramento_enteral.resumir_administracoes_dia(
                        self.db, self.reg["id_paciente"], self.reg["data"]
                    )
                except (AttributeError, ValueError, sqlite3.Error):
                    dados["administracao_real"] = None
                modo_progressao = str(mdb.obter_config(
                    self.db, "pep_progressao_enteral_modo", "volume") or "volume").strip().casefold()
                volumes_refeicoes = (regras.distribuir_volume_inicial_enteral(
                    volume_etapa, etapas, ficha.get("refeicoes"))
                    if modo_progressao == "percentual" else {})
                incremento_txt = self.e_incremento.get().strip()
                incremento_diario = (
                    float(incremento_txt.replace(",", ".")) if incremento_txt else None
                )
                dados["progressao_enteral"] = {
                    "solicitada": bool(self.var_progressao.get()), "autorizada": False,
                    "modo": modo_progressao,
                    "volumes_refeicoes_ml": volumes_refeicoes,
                    "volume_atual_ml": oferta["volume_total_ml"], "volume_meta_ml": volume_meta,
                    "volume_etapa_atual_ml": volume_etapa, "etapas": etapas,
                    "incremento_diario_ml": incremento_diario,
                    "incremento_diario_informado": bool(incremento_txt),
                    "dias_alvo": int(dias_num),
                    "volume_maximo_ml": (float(self.e_volume_maximo.get().strip().replace(",", "."))
                                         if self.e_volume_maximo.get().strip() else None),
                    "tolerancia": bool(self.var_tolerancia.get()), "restricao": bool(self.var_restricao.get()),
                }
            else:
                dados["dieta_enteral"] = {"nome": nome}
                dados["progressao_enteral"] = {"solicitada": False, "autorizada": False}
        return dados

    def _atualizar_equipe(self, preservar=True, selecionar_ids=None):
        """Atualiza os controles a partir do cadastro persistente da equipe."""
        ids_atuais = {
            mid for mid, var in getattr(self, "colab_vars", {}).items()
            if preservar and var.get()
        }
        if selecionar_ids:
            ids_atuais.update(selecionar_ids)
        elaborador_atual = self.cb_elaborador.get() if preservar else ""
        revisor_atual = self.cb_revisor.get() if preservar else ""
        self.equipe = evdb.listar_equipe(self.db)
        self.estagiarios = [m for m in self.equipe if m["funcao"] == "estagiario"]
        self.nutricionistas = [
            m for m in self.equipe if m["funcao"] == "nutricionista" and m["id_usuario"]
        ]
        self.copeiras = [m for m in self.equipe if m["funcao"] == "copeira"]
        membros_elegiveis = [
            m for m in self.equipe if m["funcao"] in {"estagiario", "nutricionista"}
        ]
        self.membro_por_op = {
            f"{m['id_membro']} — {m['nome']}": m for m in membros_elegiveis
        }
        opcoes_elaborador = list(self.membro_por_op) or ["Cadastre um estagiário ou nutricionista"]
        self.cb_elaborador.configure(values=opcoes_elaborador)
        if elaborador_atual in self.membro_por_op:
            self.cb_elaborador.set(elaborador_atual)
        else:
            self.cb_elaborador.set(opcoes_elaborador[0])
        for filho in self.frame_colaboradores.winfo_children():
            filho.destroy()
        self.colab_vars = {}
        for membro in self.equipe:
            selecionado = membro["id_membro"] in ids_atuais
            var = tk.IntVar(master=self, value=1 if selecionado else 0)
            ctk.CTkCheckBox(
                self.frame_colaboradores,
                text=f"{membro['nome']} ({membro['funcao']})",
                variable=var,
            ).pack(anchor="w", pady=1)
            self.colab_vars[membro["id_membro"]] = var
        self.revisor_por_op = {
            f"{m['id_usuario']} — {m['nome']} ({m['crn']})": m
            for m in self.nutricionistas
        }
        opcoes_revisor = list(self.revisor_por_op) or ["Cadastre um nutricionista"]
        self.cb_revisor.configure(values=opcoes_revisor)
        self.cb_revisor.set(
            revisor_atual if revisor_atual in self.revisor_por_op else opcoes_revisor[0]
        )

    def _adicionar_membro_equipe(self):
        """Cadastra estagiário, nutricionista vinculado a conta ou copeira sem sair do leito."""
        janela = ctk.CTkToplevel(self)
        janela.title("Adicionar integrante à equipe")
        janela.geometry("480x400")
        janela.transient(self.winfo_toplevel())
        janela.grab_set()
        janela.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            janela, text="Novo integrante da equipe", font=tema.fonte(17, "bold"),
            text_color=tema.VERDE_ESC,
        ).pack(anchor="w", padx=18, pady=(18, 8))
        e_nome = ctk.CTkEntry(janela, width=420, placeholder_text="Nome do integrante")
        e_nome.pack(fill="x", padx=18, pady=6)
        cb_funcao = ctk.CTkComboBox(
            janela, values=["Estagiário", "Nutricionista", "Copeira"],
            state="readonly", width=420,
        )
        cb_funcao.set("Estagiário")
        cb_funcao.pack(fill="x", padx=18, pady=6)
        frame_conta = ctk.CTkFrame(janela, fg_color="transparent")
        usuarios = evdb.listar_usuarios_pep(self.db)
        contas_por_op = {
            f"{u['id_usuario']} — {u['nome_completo']} — CRN {u['crn']}": u
            for u in usuarios
        }
        cb_conta = ctk.CTkComboBox(
            frame_conta, values=list(contas_por_op) or ["Nenhuma conta PEP ativa"],
            state="readonly", width=420,
        )
        cb_conta.pack(fill="x", pady=(4, 6))
        var_crn = tk.IntVar(master=janela, value=0)
        chk_crn = ctk.CTkCheckBox(
            frame_conta, text="Confirmei que o CRN da conta foi conferido",
            variable=var_crn,
        )
        chk_crn.pack(anchor="w", pady=(2, 6))
        ctk.CTkLabel(
            frame_conta,
            text="O nutricionista precisa estar vinculado a uma conta PEP ativa e com CRN correspondente.",
            text_color=tema.SUAVE, wraplength=410, justify="left",
        ).pack(anchor="w")

        def atualizar_campos(_valor=None):
            if cb_funcao.get() == "Nutricionista":
                frame_conta.pack(fill="x", padx=18, pady=6)
                if not e_nome.get().strip() and contas_por_op:
                    conta = contas_por_op.get(cb_conta.get())
                    if conta:
                        e_nome.insert(0, conta["nome_completo"])
            else:
                frame_conta.pack_forget()
                chk_crn.deselect()

        cb_funcao.configure(command=atualizar_campos)
        atualizar_campos()

        def salvar():
            funcao = {
                "Estagiário": "estagiario",
                "Nutricionista": "nutricionista",
                "Copeira": "copeira",
            }.get(cb_funcao.get())
            nome = e_nome.get().strip()
            if not nome:
                messagebox.showwarning("Equipe", "Informe o nome do integrante.", parent=janela)
                return
            try:
                if funcao == "nutricionista":
                    conta = contas_por_op.get(cb_conta.get())
                    if not conta:
                        raise ValueError("Selecione uma conta PEP ativa para o nutricionista.")
                    if not var_crn.get():
                        raise ValueError("Confirme que o CRN da conta foi conferido.")
                    id_membro = evdb.cadastrar_membro(
                        self.db, nome, funcao, crn=conta.get("crn"),
                        crn_conferido=True, id_usuario=int(conta["id_usuario"]),
                    )
                else:
                    id_membro = evdb.cadastrar_membro(self.db, nome, funcao)
                janela.destroy()
                self._atualizar_equipe(preservar=True, selecionar_ids=[id_membro])
            except (ValueError, sqlite3.Error) as exc:
                messagebox.showerror("Não foi possível cadastrar integrante", str(exc), parent=janela)

        botoes = ctk.CTkFrame(janela, fg_color="transparent")
        botoes.pack(fill="x", padx=18, pady=(12, 18))
        ctk.CTkButton(
            botoes, text="Salvar integrante", command=salvar,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
        ).pack(side="left")
        ctk.CTkButton(
            botoes, text="Cancelar", command=janela.destroy,
            fg_color=tema.SUAVE, hover_color=tema.VERDE_ESC,
        ).pack(side="right")

    def _colaboradores(self):
        ids = [mid for mid, var in self.colab_vars.items() if var.get()]
        op = self.cb_elaborador.get()
        membro = self.membro_por_op.get(op)
        if not membro:
            raise ValueError("Selecione um elaborador principal cadastrado.")
        if membro["id_membro"] not in ids:
            ids.append(membro["id_membro"])
        return membro["id_membro"], ids

    def _atualizar_previa_evolucao(self, dados=None):
        """Gera a evolução estruturada e a apresenta na etapa 8."""
        try:
            dados = dados if dados is not None else self._dados()
            texto = regras.gerar_evolucao(dados)
            self.t_evolucao.configure(state="normal")
            self.t_evolucao.delete("1.0", "end")
            self.t_evolucao.insert("1.0", texto)
            self.t_evolucao.configure(state="disabled")
            return texto
        except (ValueError, TypeError, KeyError) as exc:
            if hasattr(self, "t_evolucao"):
                self.t_evolucao.configure(state="normal")
                self.t_evolucao.delete("1.0", "end")
                self.t_evolucao.insert("1.0", "Não foi possível gerar a evolução: " + str(exc))
                self.t_evolucao.configure(state="disabled")
            return None

    def _copiar_evolucao(self):
        texto = self._atualizar_previa_evolucao()
        if not texto:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(texto)
            self.update_idletasks()
            self.lbl_status.configure(
                text="Evolução nutricional copiada para a área de transferência.",
                text_color=tema.VERDE,
            )
        except tk.TclError as exc:
            messagebox.showerror(
                "Copiar evolução", f"Não foi possível copiar a evolução: {exc}",
                parent=self.app,
            )

    def _copiar_conduta(self):
        """Copia condutas manuais e os demais dados clínicos estruturados da evolução."""
        try:
            dados = self._dados()
            texto = self._atualizar_previa_evolucao(dados)
            if not texto:
                raise ValueError("Não foi possível montar o texto completo da evolução.")
            self.clipboard_clear()
            self.clipboard_append(texto)
            self.update_idletasks()
            self.lbl_status.configure(
                text="Condutas e dados clínicos da evolução copiados. Revise antes de inserir no prontuário.",
                text_color=tema.VERDE,
            )
        except (ValueError, TypeError, KeyError) as exc:
            messagebox.showwarning(
                "Copiar conduta", str(exc), parent=self.app,
            )
        except tk.TclError as exc:
            messagebox.showerror(
                "Copiar conduta", f"Não foi possível copiar a conduta: {exc}",
                parent=self.app,
            )

    def _salvar_rascunho(self):
        try:
            if not self.reg.get("id_paciente"):
                raise ValueError("Vincule o paciente ao cadastro clínico antes de salvar a evolução.")
            dados = self._dados()
            texto_evolucao = self._atualizar_previa_evolucao(dados)
            if texto_evolucao:
                dados["texto_evolucao_gerada"] = texto_evolucao
            if dados.get("metas"):
                self.form_registro.e_meta_kcal.delete(0, "end")
                self.form_registro.e_meta_kcal.insert(0, str(round(dados["metas"]["kcal_dia"], 1)))
                self.form_registro.e_meta_ptn.delete(0, "end")
                self.form_registro.e_meta_ptn.insert(0, str(round(dados["metas"]["proteina_g_dia"], 1)))
                if not self.form_registro._salvar(manter_aberto=True):
                    raise ValueError("Não foi possível sincronizar as metas com o registro do Mapa.")
                self.reg = mdb.obter_registro(self.db, self.reg["data"], self.reg["id_leito"]) or self.reg
                self.form_registro.reg = self.reg
            id_elaborador, colaboradores = self._colaboradores()
            self.id_rascunho = evdb.salvar_rascunho(
                self.db, self.reg["id_paciente"], self.reg["data"], dados, id_elaborador,
                self.id_rascunho, colaboradores_ids=colaboradores)
            dados["id_rascunho"] = self.id_rascunho
            dados["status_evolucao"] = "rascunho"
            mdb.salvar_dados_evolucao(self.db, self.reg["id_registro"], dados)
            self.dados_existentes = dict(dados)
            self.reg = mdb.obter_registro(self.db, self.reg["data"], self.reg["id_leito"]) or self.reg
            self.form_registro.reg = self.reg
            self.ui._recarregar()
            self.lbl_status.configure(text=f"Rascunho #{self.id_rascunho} salvo. Ainda não é uma evolução fechada.",
                                       text_color=tema.VERDE)
            return True
        except (ValueError, TypeError, evdb.EvolucaoPEPError) as exc:
            self.lbl_status.configure(text=str(exc), text_color=tema.ERRO)
            return False

    def _fechar(self):
        if not self._salvar_rascunho():
            return
        op = self.cb_revisor.get()
        revisor = self.revisor_por_op.get(op)
        if not revisor:
            self.lbl_status.configure(text="Selecione um nutricionista com conta PEP e CRN conferido.",
                                       text_color=tema.ERRO)
            return
        senha = self.e_senha.get()
        if not senha:
            self.lbl_status.configure(text="Informe a senha do nutricionista para autenticar o fechamento.",
                                       text_color=tema.ERRO)
            return
        try:
            dados = self._dados(para_fechamento=True)
            texto_evolucao = self._atualizar_previa_evolucao(dados)
            if texto_evolucao:
                dados["texto_evolucao_gerada"] = texto_evolucao
            progressao = dados.get("progressao_enteral") or {}
            progressao["autorizada"] = False
            progressao.pop("plano", None)
            dados["progressao_enteral"] = progressao
            dados["porcao_oral_autorizada"] = False
            id_elaborador, colaboradores = self._colaboradores()
            self.id_rascunho = evdb.salvar_rascunho(
                self.db, self.reg["id_paciente"], self.reg["data"], dados, id_elaborador,
                self.id_rascunho, colaboradores_ids=colaboradores)
            dados["id_rascunho"] = self.id_rascunho
            dados["status_evolucao"] = "rascunho"
            mdb.salvar_dados_evolucao(self.db, self.reg["id_registro"], dados)
            if not messagebox.askyesno(
                "Confirmar fechamento",
                "O nutricionista revisou os dados, conferiu metas e conduta e confirma o fechamento definitivo desta evolução?",
                parent=self.app):
                return
            id_evolucao = evdb.fechar_rascunho(
                self.db, self.id_rascunho, revisor["id_usuario"], senha, confirmado=True,
                autorizar_progressao=bool(self.var_autorizar_progressao.get()),
                autorizar_porcao_oral=bool(self.var_autorizar_porcao.get()))
            finalizado = evdb.obter_rascunho(self.db, self.id_rascunho)
            dados = finalizado["dados"]
            dados["id_rascunho"] = self.id_rascunho
            dados["id_evolucao"] = id_evolucao
            dados["status_evolucao"] = "fechada"
            dados["fechada"] = True
            mdb.salvar_dados_evolucao(self.db, self.reg["id_registro"], dados)
            self.dados_existentes = dict(dados)
            self.reg = mdb.obter_registro(self.db, self.reg["data"], self.reg["id_leito"]) or self.reg
            self.form_registro.reg = self.reg
            self.ui._recarregar()
            self.lbl_status.configure(
                text=f"Evolução #{id_evolucao} fechada e assinada por {revisor['nome']} — {revisor['crn']}.",
                text_color=tema.VERDE)
            self._somente_leitura()
        except (ValueError, TypeError, evdb.EvolucaoPEPError, sqlite3.Error) as exc:
            self.lbl_status.configure(text=str(exc), text_color=tema.ERRO)

    def _somente_leitura(self):
        for widget in self.winfo_children():
            try:
                widget.configure(state="disabled")
            except (AttributeError, tk.TclError):
                pass
        def desabilitar(pai):
            for filho in pai.winfo_children():
                try:
                    filho.configure(state="disabled")
                except (AttributeError, tk.TclError):
                    pass
                desabilitar(filho)
        desabilitar(self)
        self.b_salvar.configure(state="disabled")
        self.b_fechar.configure(state="disabled")

    def _fechar_painel(self):
        if self.embutido:
            return
        if self.painel is not None:
            self.app.fechar_painel_lateral(self.painel)
