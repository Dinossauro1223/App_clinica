# -*- coding: utf-8 -*-
"""Lista de pacientes, histórico e ficha clínica de dieta em oito etapas."""
from __future__ import annotations

import copy
import json
from contextlib import closing
import os
import sqlite3
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from datetime import date, datetime

import customtkinter as ctk
import anexos_pacientes as ap
import ficha_dieta_clinica as fd
import ambulatorial as amb
import avaliacao_nutri as avaliacao
import gestao_alimentar_db as ga
import mapa_db as mdb
import nutri_calculos as nc
import tema


class FichaDietaClinicaUI:
    """Anamnese, recordatório, montagem da dieta e exportação para impressão."""

    REFEICOES_PADRAO = (
        "Desjejum", "Colação", "Almoço", "Lanche da tarde", "Jantar", "Ceia"
    )
    HISTORICO = (
        ("DM", "Diabetes mellitus"), ("HAS", "Hipertensão arterial sistêmica"),
        ("DRC", "Doença renal crônica"), ("ITU", "Infecção do trato urinário"),
        ("LAX", "Dieta laxativa"), ("CON", "Dieta constipante"),
    )

    def __init__(self, app, db_path, base_dir):
        self.app, self.db, self.base_dir = app, db_path, base_dir
        self.id_ficha_dieta = None
        self.pacientes = {}
        self.preparacoes = {}
        self.meals = []
        self.exam_rows = []
        self.combinados = []
        self.lms = None
        for pasta in (self.base_dir, os.path.dirname(os.path.abspath(self.db))):
            if pasta:
                self.lms = self.lms or nc.TabelaLMS.carregar_padrao(pasta)
        fd.inicializar(self.db)

    def mostrar(self):
        """A entrada do módulo é a lista de pacientes, não um formulário em branco."""
        self._mostrar_lista_pacientes()

    def _mostrar_lista_pacientes(self):
        """Tela única de atendimento: busca, novo atendimento e histórico."""
        self.app.limpar_area_principal()
        self.id_ficha_dieta = None
        self.id_paciente = None
        self.paciente_atual = None
        self.somente_leitura = False
        area = self.app.area_principal
        tema.cabecalho_pagina(
            area, "Atendimento ambulatorial",
            "Selecione um paciente para iniciar uma consulta a partir do último atendimento ou consultar o histórico."
        ).pack(fill="x", padx=20, pady=(14, 8))
        barra = ctk.CTkFrame(area, fg_color="transparent")
        barra.pack(fill="x", padx=18, pady=(2, 6))
        self.e_busca_paciente = ctk.CTkEntry(
            barra, placeholder_text="Pesquisar por nome ou número do paciente",
            width=420, fg_color=tema.BRANCO, border_color=tema.BORDA,
            text_color=tema.TEXTO
        )
        self.e_busca_paciente.pack(side="left", padx=(0, 8), fill="x", expand=True)
        self.e_busca_paciente.bind("<KeyRelease>", lambda _e: self._atualizar_lista_pacientes())
        ctk.CTkButton(
            barra, text="＋ Novo atendimento", command=self._novo_atendimento_sem_paciente,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=165
        ).pack(side="left", padx=4)
        self.btn_nova_consulta_paciente = ctk.CTkButton(
            barra, text="Nova consulta do paciente selecionado", command=self._nova_ficha_para_paciente,
            fg_color=tema.AZUL, hover_color=tema.AZUL_HOVER, width=255, state="disabled"
        )
        self.btn_nova_consulta_paciente.pack(side="left", padx=4)
        self.btn_abrir_historico = ctk.CTkButton(
            barra, text="Histórico de atendimentos", command=self._abrir_paciente_selecionado,
            fg_color=tema.SUAVE, hover_color=tema.SUAVE, text_color=tema.TEXTO,
            width=190, state="disabled"
        )
        self.btn_abrir_historico.pack(side="left", padx=4)
        quadro = ctk.CTkFrame(area, fg_color=tema.FUNDO, corner_radius=9)
        quadro.pack(fill="both", expand=True, padx=18, pady=(2, 12))
        self.tree_pacientes = ttk.Treeview(
            quadro, columns=("id", "nome", "nascimento", "sexo"), show="headings", style="Treeview"
        )
        for coluna, rotulo, largura, ancora in (
            ("id", "ID", 70, "center"), ("nome", "Paciente", 420, "w"),
            ("nascimento", "Nascimento", 150, "center"), ("sexo", "Sexo", 150, "center")
        ):
            self.tree_pacientes.heading(coluna, text=rotulo)
            self.tree_pacientes.column(coluna, width=largura, anchor=ancora)
        barra_scroll = ttk.Scrollbar(quadro, orient="vertical", command=self.tree_pacientes.yview)
        self.tree_pacientes.configure(yscrollcommand=barra_scroll.set)
        self.tree_pacientes.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        barra_scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        self.tree_pacientes.bind("<<TreeviewSelect>>", self._atualizar_selecao_paciente)
        self.tree_pacientes.bind("<Double-1>", self._duplo_clique_paciente)
        self.tree_pacientes.bind("<Button-3>", self._menu_contextual_paciente)
        self.tree_pacientes.bind("<ButtonPress-1>", self._iniciar_arraste_paciente, add="+")
        self.tree_pacientes.bind("<B1-Motion>", self._arrastar_paciente, add="+")
        self.tree_pacientes.bind("<ButtonRelease-1>", self._finalizar_arraste_paciente, add="+")
        tema.aplicar_tema_ttk(self.app)
        self._atualizar_lista_pacientes()

    def _novo_atendimento_sem_paciente(self):
        """Abre as oito etapas; o cadastro central será criado ao salvar a primeira ficha."""
        self.paciente_atual = None
        self.id_paciente = None
        self.id_ficha_dieta = None
        self._mostrar_formulario(None)

    def _atualizar_lista_pacientes(self):
        termo = self.e_busca_paciente.get().strip() if hasattr(self, "e_busca_paciente") else ""
        try:
            pacientes = fd.listar_pacientes(self.db, termo)
        except Exception as exc:
            messagebox.showerror("Atendimento ambulatorial", f"Não foi possível carregar os pacientes: {exc}", parent=self.app)
            return
        for iid in self.tree_pacientes.get_children():
            self.tree_pacientes.delete(iid)
        self.pacientes_lista = {}
        itens = {str(item["id_paciente"]): item for item in pacientes}
        ordem_anterior = getattr(self, "_ordem_pacientes_manual", [])
        ordem = [iid for iid in ordem_anterior if iid in itens]
        ordem.extend(iid for iid in itens if iid not in ordem)
        self._ordem_pacientes_manual = ordem
        for iid in ordem:
            item = itens[iid]
            self.pacientes_lista[iid] = item
            self.tree_pacientes.insert(
                "", "end", iid=iid,
                values=(item["id_paciente"], item["nome"],
                        self._formatar_data_simples(item.get("data_nascimento")),
                        item.get("sexo") or "—")
            )
        self._atualizar_selecao_paciente()

    def _atualizar_selecao_paciente(self, _evento=None):
        selecionados = self.tree_pacientes.selection()
        estado = "normal" if selecionados else "disabled"
        self.btn_nova_consulta_paciente.configure(state=estado)
        self.btn_abrir_historico.configure(state=estado)

    def _iniciar_arraste_paciente(self, evento):
        self._paciente_em_arraste = self.tree_pacientes.identify_row(evento.y)
        if self._paciente_em_arraste:
            self.tree_pacientes.selection_set(self._paciente_em_arraste)

    def _arrastar_paciente(self, evento):
        origem = getattr(self, "_paciente_em_arraste", None)
        destino = self.tree_pacientes.identify_row(evento.y)
        if not origem or not destino or origem == destino:
            return
        self.tree_pacientes.move(origem, "", self.tree_pacientes.index(destino))
        self._ordem_pacientes_manual = list(self.tree_pacientes.get_children())

    def _finalizar_arraste_paciente(self, _evento=None):
        self._paciente_em_arraste = None
        self._ordem_pacientes_manual = list(self.tree_pacientes.get_children())

    def _menu_contextual_paciente(self, evento):
        iid = self.tree_pacientes.identify_row(evento.y)
        if iid:
            self.tree_pacientes.selection_set(iid)
            self.tree_pacientes.focus(iid)
            self._atualizar_selecao_paciente()
        menu = tk.Menu(self.app, tearoff=0)
        if iid:
            menu.add_command(label="Nova consulta usando a última", command=self._nova_ficha_para_paciente)
            menu.add_command(label="Ver histórico de atendimentos", command=self._abrir_paciente_selecionado)
        else:
            menu.add_command(label="Novo atendimento", command=self._novo_atendimento_sem_paciente)
        try:
            menu.tk_popup(evento.x_root, evento.y_root)
        finally:
            menu.grab_release()

    def _duplo_clique_paciente(self, evento=None):
        item_id = self.tree_pacientes.identify_row(evento.y) if evento else ""
        if item_id:
            self.tree_pacientes.selection_set(item_id)
        self._abrir_paciente_selecionado()

    def _abrir_paciente_selecionado(self):
        selecionados = self.tree_pacientes.selection()
        if not selecionados:
            return
        item = self.pacientes_lista.get(str(selecionados[0]))
        if item:
            self._mostrar_historico_paciente(item)

    def _mostrar_historico_paciente(self, paciente):
        self.app.limpar_area_principal()
        self.paciente_atual = dict(paciente)
        self.id_paciente = int(paciente["id_paciente"])
        area = self.app.area_principal
        topo = ctk.CTkFrame(area, fg_color="transparent")
        topo.pack(fill="x", padx=18, pady=(12, 4))
        ctk.CTkButton(
            topo, text="← Pacientes", command=self._mostrar_lista_pacientes,
            fg_color=tema.SUAVE, hover_color=tema.SUAVE, width=105
        ).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(
            topo, text=f'Histórico de atendimentos — {paciente["nome"]}',
            text_color=tema.TEXTO, font=tema.fonte(20, "bold"), anchor="w"
        ).pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            area,
            text=f'Paciente ID {paciente["id_paciente"]} · Nascimento: {self._formatar_data_simples(paciente.get("data_nascimento"))} · Sexo: {paciente.get("sexo") or "não informado"}',
            text_color=tema.SUAVE, font=tema.fonte(10)
        ).pack(anchor="w", padx=22, pady=(0, 8))

        quadro = ctk.CTkFrame(area, fg_color=tema.FUNDO, corner_radius=9)
        quadro.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        self.tree_historico = ttk.Treeview(
            quadro, columns=("id", "data", "hora", "criada", "atualizada"),
            show="headings", style="Treeview"
        )
        for coluna, rotulo, largura, ancora in (
            ("id", "Ficha", 70, "center"), ("data", "Data do atendimento", 170, "center"),
            ("hora", "Horário", 100, "center"), ("criada", "Registro criado em", 185, "center"),
            ("atualizada", "Última atualização", 185, "center")
        ):
            self.tree_historico.heading(coluna, text=rotulo)
            self.tree_historico.column(coluna, width=largura, anchor=ancora)
        scroll = ttk.Scrollbar(quadro, orient="vertical", command=self.tree_historico.yview)
        self.tree_historico.configure(yscrollcommand=scroll.set)
        self.tree_historico.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        self.tree_historico.bind("<Double-1>", self._duplo_clique_ficha)
        self._atualizar_historico_fichas()

        linha_nova_consulta = ctk.CTkFrame(area, fg_color="transparent")
        linha_nova_consulta.pack(fill="x", padx=18, pady=(0, 8))
        ctk.CTkButton(
            linha_nova_consulta,
            text="Iniciar nova consulta a partir da ultima realizada.",
            command=self._nova_ficha_para_paciente,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=350,
        ).pack(anchor="w", padx=4)

        rodape = ctk.CTkFrame(area, fg_color="transparent")
        rodape.pack(fill="x", padx=18, pady=(0, 12))
        ctk.CTkButton(
            rodape, text="Rever consulta selecionada", command=self._abrir_ficha_selecionada,
            fg_color=tema.AZUL, hover_color=tema.AZUL_HOVER, width=170
        ).pack(side="left", padx=4)
        ctk.CTkButton(
            rodape, text="Exportar DOCX da ficha selecionada",
            command=lambda: self._exportar_ficha_historica("docx"),
            fg_color=tema.AZUL, hover_color=tema.AZUL_HOVER, width=225
        ).pack(side="left", padx=4)
        ctk.CTkButton(
            rodape, text="Exportar PDF da ficha selecionada",
            command=lambda: self._exportar_ficha_historica("pdf"),
            fg_color=tema.AZUL, hover_color=tema.AZUL_HOVER, width=215
        ).pack(side="left", padx=4)
        tema.aplicar_tema_ttk(self.app)

    @staticmethod
    def _formatar_data_simples(valor):
        return tema.data_para_br(valor) or str(valor or "—")

    @staticmethod
    def _formatar_historico_data(valor):
        try:
            return datetime.fromisoformat(str(valor)).strftime("%d/%m/%Y %H:%M")
        except (TypeError, ValueError):
            return str(valor or "—")

    def _atualizar_historico_fichas(self):
        for iid in self.tree_historico.get_children():
            self.tree_historico.delete(iid)
        self.fichas_historico = fd.listar_fichas_dieta(self.db, self.id_paciente)
        for ficha in self.fichas_historico:
            self.tree_historico.insert(
                "", "end", iid=str(ficha["id_ficha_dieta"]),
                values=(ficha["id_ficha_dieta"],
                        self._formatar_data_simples(ficha["data_atendimento"]),
                        ficha["hora_atendimento"],
                        self._formatar_historico_data(ficha.get("criado_em")),
                        self._formatar_historico_data(ficha.get("atualizado_em")))
            )
        if not self.fichas_historico:
            self.tree_historico.insert(
                "", "end", iid="sem-fichas",
                values=("", "Nenhuma ficha registrada", "—", "—", "—")
            )

    def _duplo_clique_ficha(self, evento=None):
        iid = self.tree_historico.identify_row(evento.y) if evento else ""
        if iid and iid != "sem-fichas":
            self.tree_historico.selection_set(iid)
            self._abrir_ficha_selecionada()

    def _id_ficha_historica_selecionada(self):
        selecionados = self.tree_historico.selection()
        if not selecionados or selecionados[0] == "sem-fichas":
            return None
        try:
            return int(selecionados[0])
        except (TypeError, ValueError):
            return None

    def _abrir_ficha_selecionada(self):
        identificador = self._id_ficha_historica_selecionada()
        if identificador is None:
            messagebox.showinfo("Histórico", "Selecione uma ficha para abrir.", parent=self.app)
            return
        ficha = fd.obter_ficha_dieta(self.db, identificador)
        if not ficha:
            messagebox.showerror("Histórico", "A ficha selecionada não foi encontrada.", parent=self.app)
            self._atualizar_historico_fichas()
            return
        self._mostrar_formulario(ficha, somente_leitura=True)

    def _nova_ficha_para_paciente(self):
        """Cria uma consulta nova usando a ficha mais recente como modelo."""
        if not self.paciente_atual and getattr(self, "id_paciente", None):
            self.paciente_atual = next(
                (p for p in fd.listar_pacientes(self.db, str(self.id_paciente))
                 if int(p["id_paciente"]) == int(self.id_paciente)), None
            )
        if not self.paciente_atual:
            tree = getattr(self, "tree_pacientes", None)
            ids = tree.selection() if tree is not None else ()
            if ids:
                self.paciente_atual = self.pacientes_lista.get(str(ids[0]))
        if not self.paciente_atual:
            return
        self.id_paciente = int(self.paciente_atual["id_paciente"])
        self.id_ficha_dieta = None
        historico = fd.listar_fichas_dieta(self.db, self.id_paciente)
        modelo = fd.obter_ficha_dieta(self.db, historico[0]["id_ficha_dieta"]) if historico else None
        self._mostrar_formulario(modelo, como_modelo=bool(modelo))

    def _exportar_ficha_historica(self, formato):
        identificador = self._id_ficha_historica_selecionada()
        if identificador is None:
            messagebox.showinfo("Exportar ficha", "Selecione uma ficha do histórico.", parent=self.app)
            return
        extensao = ".docx" if formato == "docx" else ".pdf"
        filtro = ("Documento Word", "*.docx") if formato == "docx" else ("Documento PDF", "*.pdf")
        destino = filedialog.asksaveasfilename(
            parent=self.app, title=f"Exportar ficha antiga em {formato.upper()}",
            defaultextension=extensao, filetypes=[filtro],
            initialfile=f"Ficha_Dieta_{identificador}{extensao}"
        )
        if not destino:
            return
        try:
            if formato == "docx":
                fd.exportar_docx(self.db, identificador, destino)
            else:
                fd.exportar_pdf(self.db, identificador, destino)
            messagebox.showinfo("Exportação concluída", f"Arquivo criado:\n{destino}", parent=self.app)
        except Exception as exc:
            messagebox.showerror("Exportar ficha", str(exc), parent=self.app)

    def _mostrar_formulario(self, ficha=None, somente_leitura=False, como_modelo=False):
        self.app.limpar_area_principal()
        self.somente_leitura = bool(somente_leitura)
        if ficha:
            self.id_ficha_dieta = None if como_modelo else int(ficha["id_ficha_dieta"])
            self.id_paciente = ficha.get("id_paciente")
        else:
            self.id_ficha_dieta = None
            self.id_paciente = int(self.paciente_atual["id_paciente"]) if self.paciente_atual else None

        area = self.app.area_principal
        topo = ctk.CTkFrame(area, fg_color="transparent")
        topo.pack(fill="x", padx=18, pady=(10, 2))
        self.btn_voltar_historico = ctk.CTkButton(
            topo, text="← Histórico de atendimentos",
            command=self._voltar_historico_com_confirmacao,
            fg_color=tema.SUAVE, hover_color=tema.SUAVE, width=190
        )
        self.btn_voltar_historico.pack(side="left", padx=(0, 10))
        subtitulo = (
            "Consulta em modo de leitura" if somente_leitura
            else "Nova consulta — baseada na última" if como_modelo
            else "Editar atendimento salvo" if ficha else "Novo atendimento"
        )
        ctk.CTkLabel(
            topo, text=subtitulo, text_color=tema.TEXTO, font=tema.fonte(18, "bold")
        ).pack(side="left")
        tema.cabecalho_pagina(
            area, "Atendimento ambulatorial",
            "Preencha as etapas do atendimento. O histórico anterior permanece preservado."
        ).pack(fill="x", padx=20, pady=(2, 5))

        self.tabs = ctk.CTkTabview(
            area, fg_color=tema.FUNDO,
            segmented_button_selected_color=tema.VERDE_CLARO,
            segmented_button_selected_hover_color=tema.SELECAO_HOVER,
            segmented_button_unselected_color=tema.BRANCO,
            segmented_button_unselected_hover_color=tema.VERDE_CLARO,
            text_color=tema.TEXTO, corner_radius=tema.RAIO_CONTROLE
        )
        self.tabs.pack(fill="both", expand=True, padx=14, pady=(2, 8))
        paginas = (
            ("1 · Identificação", self._montar_identificacao),
            ("2 · Contexto domiciliar", self._montar_social),
            ("3 · HGT e pressão", self._montar_monitoramento),
            ("4 · Exames e histórico clínico", self._montar_exames),
            ("5 · Metas nutricionais", self._montar_metas),
            ("6 · Recordatório 24 h", self._montar_recordatorio),
            ("7 · Preparações e dieta", self._montar_dieta),
            ("8 · Combinados", self._montar_combinados),
        )
        self.paginas = {}
        self._ficha_comparacao_base = None
        if self.id_paciente:
            historico_completo = fd.listar_fichas_dieta(self.db, self.id_paciente)
            if historico_completo:
                # A lista vem em ordem decrescente; o último item é a primeira
                # consulta cronológica e deve permanecer como referência longitudinal.
                primeira_consulta = historico_completo[-1]
                primeira_id = int(primeira_consulta["id_ficha_dieta"])
                ficha_atual_id = int(self.id_ficha_dieta or -1)
                # Ao abrir a própria primeira consulta, não existe atendimento anterior.
                # Em novas consultas ou fichas posteriores, comparar sempre com a primeira.
                if ficha_atual_id != primeira_id:
                    self._ficha_comparacao_base = fd.obter_ficha_dieta(
                        self.db, primeira_id
                    )
        if self._ficha_comparacao_base:
            paginas = paginas + (("9 · Comparativo da primeira conduta", self._montar_comparativo),)
        self.exam_rows = []
        self.combinados = []
        self.meals = []
        for titulo, montar in paginas:
            aba = self.tabs.add(titulo)
            # Fundo opaco no canvas de cada etapa evita resíduos visuais ao rolar
            # sobre cartões e campos de diferentes cores.
            scroll = ctk.CTkScrollableFrame(
                aba, fg_color=tema.FUNDO, corner_radius=0,
            )
            scroll.pack(fill="both", expand=True, padx=6, pady=6)
            self.paginas[titulo] = scroll
            montar(scroll)

        rodape = ctk.CTkFrame(area, fg_color="transparent")
        rodape.pack(fill="x", padx=18, pady=(0, 12))
        self.btn_salvar_ficha = ctk.CTkButton(
            rodape, text="Salvar atendimento", command=self.salvar,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=150
        )
        self.btn_salvar_ficha.pack(side="left", padx=(0, 6))
        self.btn_exportar_docx = ctk.CTkButton(
            rodape, text="Exportar DOCX", command=self.exportar_docx,
            fg_color=tema.AZUL, hover_color=tema.AZUL_HOVER, width=130
        )
        self.btn_exportar_docx.pack(side="left", padx=6)
        self.btn_exportar_pdf = ctk.CTkButton(
            rodape, text="Exportar PDF", command=self.exportar_pdf,
            fg_color=tema.AZUL, hover_color=tema.AZUL_HOVER, width=130
        )
        self.btn_exportar_pdf.pack(side="left", padx=6)
        self.lbl_status = ctk.CTkLabel(
            rodape, text=("Ficha salva · edição do registro %s" % self.id_ficha_dieta)
            if ficha else "Nova ficha ainda não salva.",
            text_color=tema.SUAVE, font=tema.fonte(10), anchor="e"
        )
        self.lbl_status.pack(side="right", fill="x", expand=True, padx=8)
        self._carregar_pacientes()
        self._atualizar_catalogo_preparacoes()
        if ficha:
            self._preencher_ficha(ficha)
            if como_modelo:
                # A consulta anterior serve de modelo clínico, mas a nova ficha
                # recebe data/horário atuais e recalcula a idade pela data de nascimento.
                self.id_ficha_dieta = None
                self.e_data.delete(0, "end")
                self.e_data.insert(0, date.today().strftime("%d/%m/%Y"))
                self.e_hora_atendimento.delete(0, "end")
                self.e_hora_atendimento.insert(0, datetime.now().strftime("%H:%M"))
                self._atualizar_idade_pelo_nascimento()
                self.lbl_status.configure(
                    text=f"Nova consulta baseada no atendimento {ficha['id_ficha_dieta']} · data atualizada.",
                    text_color=tema.AZUL,
                )
        elif self.paciente_atual:
            self._preencher_paciente_atual(self.paciente_atual)
        if self._ficha_comparacao_base:
            self._atualizar_comparativo()
        self._assinatura_salva = self._assinatura_formulario()
        if self.somente_leitura:
            self._aplicar_somente_leitura()

    @staticmethod
    def _numero_comparativo(valor):
        try:
            return float(str(valor).strip().replace(",", "."))
        except (TypeError, ValueError):
            return None

    def _montar_comparativo(self, master):
        sec = self._secao(
            master, "Comparativo longitudinal da primeira conduta",
            "Compara a primeira consulta registrada com os dados desta consulta. O histórico anterior não é alterado."
        )
        self._comparativo_container = ctk.CTkFrame(sec, fg_color="transparent")
        self._comparativo_container.pack(fill="x", padx=4, pady=4)
        ctk.CTkButton(
            sec, text="Atualizar comparativo", command=self._atualizar_comparativo,
            fg_color=tema.AZUL, hover_color=tema.AZUL_HOVER, width=170
        ).pack(anchor="w", padx=8, pady=(4, 8))
        self._atualizar_comparativo()

    def _atualizar_comparativo(self):
        container = getattr(self, "_comparativo_container", None)
        base = getattr(self, "_ficha_comparacao_base", None)
        if container is None or base is None:
            return
        try:
            for filho in container.winfo_children():
                filho.destroy()
            ant_base = ((base.get("anamnese") or {}).get("identificacao") or {})
            metas_base = ((base.get("anamnese") or {}).get("metas") or {})
            exames_base = ((base.get("anamnese") or {}).get("exames") or [])
            atual = self._coletar()
            anamnese_atual = atual.get("anamnese") or {}
            ant_atual = anamnese_atual.get("identificacao") or {}
            metas_atual = anamnese_atual.get("metas") or {}
            exames_atual = anamnese_atual.get("exames") or []
            for coluna, titulo in enumerate(("Indicador", "Primeira consulta", "Consulta atual", "Variação")):
                ctk.CTkLabel(
                    container, text=titulo, font=tema.fonte(11, "bold"),
                    text_color=tema.VERDE_ESC, anchor="w"
                ).grid(row=0, column=coluna, sticky="ew", padx=6, pady=5)
            for coluna, peso in enumerate((2, 3, 3, 2)):
                container.grid_columnconfigure(coluna, weight=peso)
            linhas = []
            medidas = (
                ("Peso", "peso_kg", "kg"), ("Altura", "altura_cm", "cm"),
                ("IMC", "imc", "kg/m²"), ("Circunferência da cintura", "circunferencia_cintura_cm", "cm"),
                ("Perímetro do braço", "circunferencia_braco_cm", "cm"),
                ("Perímetro da panturrilha", "circunferencia_panturrilha_cm", "cm"),
            )
            for titulo, chave, unidade in medidas:
                a, b = ant_base.get(chave), ant_atual.get(chave)
                if chave == "imc":
                    if a in (None, ""):
                        p, h = self._numero_comparativo(ant_base.get("peso_kg")), self._numero_comparativo(ant_base.get("altura_cm"))
                        a = p / (h / 100) ** 2 if p and h else None
                    if b in (None, ""):
                        p, h = self._numero_comparativo(ant_atual.get("peso_kg")), self._numero_comparativo(ant_atual.get("altura_cm"))
                        b = p / (h / 100) ** 2 if p and h else None
                linhas.append((titulo, a, b, unidade))
            exames_a = {str(x.get("nome") or "").strip().casefold(): x for x in exames_base if x.get("nome")}
            exames_b = {str(x.get("nome") or "").strip().casefold(): x for x in exames_atual if x.get("nome")}
            for chave in sorted(set(exames_a) | set(exames_b)):
                ex_a, ex_b = exames_a.get(chave), exames_b.get(chave)
                nome = (ex_b or ex_a or {}).get("nome") or chave
                unidade = (ex_b or ex_a or {}).get("unidade") or ""
                linhas.append((f"Exame — {nome}", ex_a.get("valor") if ex_a else None,
                               ex_b.get("valor") if ex_b else None, unidade))

            # Soma apenas as preparações principais de cada refeição. Substituições
            # permanecem alternativas e não entram simultaneamente no total diário.
            dieta_base = fd._resumo_dieta(base)
            dieta_atual = fd._resumo_dieta(atual)
            macros_base = dieta_base.get("macros_dia") or {}
            macros_atual = dieta_atual.get("macros_dia") or {}
            for titulo, chave, unidade in (
                ("Energia fornecida pela dieta", "kcal_dia", "kcal/dia"),
                ("Proteínas fornecidas pela dieta", "proteina", "g/dia"),
                ("Carboidratos fornecidos pela dieta", "carboidrato", "g/dia"),
                ("Lipídios fornecidos pela dieta", "lipidio", "g/dia"),
            ):
                a = dieta_base.get(chave) if chave == "kcal_dia" else macros_base.get(chave)
                b = dieta_atual.get(chave) if chave == "kcal_dia" else macros_atual.get(chave)
                linhas.append((titulo, a, b, unidade))

            # As metas são mostradas separadamente da composição calculada da dieta.
            for titulo, chave, unidade in (
                ("Meta energética", "energia_kcal_dia", "kcal/dia"),
                ("Meta proteica", "proteina_g_dia", "g/dia"),
                ("Meta de carboidratos", "carboidrato_g_dia", "g/dia"),
                ("Meta de lipídios", "lipidios_g_dia", "g/dia"),
            ):
                linhas.append((titulo, metas_base.get(chave), metas_atual.get(chave), unidade))
            for indice, (titulo, a, b, unidade) in enumerate(linhas, 1):
                na, nb = self._numero_comparativo(a), self._numero_comparativo(b)
                def fmt(v):
                    return "—" if v in (None, "") else f"{v} {unidade}".strip()
                variacao = f"{nb - na:+.1f} {unidade}".strip() if na is not None and nb is not None else "—"
                for coluna, texto in enumerate((titulo, fmt(a), fmt(b), variacao)):
                    ctk.CTkLabel(
                        container, text=texto, anchor="w", justify="left",
                        wraplength=280 if coluna == 0 else 180,
                        text_color=tema.TEXTO if coluna < 3 else tema.VERDE_ESC,
                    ).grid(row=indice, column=coluna, sticky="ew", padx=6, pady=4)
        except (tk.TclError, ValueError, TypeError, AttributeError) as exc:
            try:
                ctk.CTkLabel(
                    container, text=f"Não foi possível atualizar o comparativo: {exc}",
                    text_color=tema.ERRO, anchor="w"
                ).pack(fill="x", padx=6, pady=6)
            except tk.TclError:
                pass

    def _aplicar_somente_leitura(self):
        """Bloqueia a alteração de consulta histórica, mantendo navegação e exportação."""
        permitidos = {
            id(getattr(self, "btn_voltar_historico", None)),
            id(getattr(self, "btn_exportar_docx", None)),
            id(getattr(self, "btn_exportar_pdf", None)),
            id(getattr(self.tabs, "_segmented_button", None)),
        }
        def percorrer(widget):
            for filho in widget.winfo_children():
                if id(filho) in permitidos:
                    continue
                nome = filho.__class__.__name__
                try:
                    if nome in {"CTkEntry", "CTkComboBox", "CTkTextbox", "CTkCheckBox",
                                "CTkRadioButton", "CTkSegmentedButton"}:
                        filho.configure(state="disabled")
                    elif nome == "CTkButton":
                        rotulo = str(filho.cget("text") or "").casefold()
                        if not any(p in rotulo for p in ("abrir", "visualizar", "exportar", "voltar", "atualizar comparativo")):
                            filho.configure(state="disabled")
                    percorrer(filho)
                except (tk.TclError, AttributeError):
                    continue
        percorrer(self)
        self.btn_salvar_ficha.configure(state="disabled")

    def _assinatura_formulario(self):
        try:
            return json.dumps(
                self._coletar(), ensure_ascii=False, sort_keys=True, default=str
            )
        except Exception:
            return None

    def _voltar_historico_com_confirmacao(self):
        atual = self._assinatura_formulario()
        salvo = getattr(self, "_assinatura_salva", None)
        if not getattr(self, "somente_leitura", False) and (atual is None or salvo is None or atual != salvo):
            descartar = messagebox.askyesno(
                "Alterações não salvas",
                "Esta ficha tem alterações que ainda não foram salvas ou não puderam ser comparadas. "
                "Deseja descartá-las e retornar ao histórico?",
                parent=self.app
            )
            if not descartar:
                return
        if self.paciente_atual:
            self._mostrar_historico_paciente(self.paciente_atual)
        else:
            self._mostrar_lista_pacientes()

    def _campo(self, master, titulo, placeholder="", largura=250, valor=""):
        bloco = ctk.CTkFrame(master, fg_color="transparent")
        ctk.CTkLabel(
            bloco, text=titulo, text_color=tema.VERDE_ESC,
            font=tema.fonte(11, "bold"), anchor="w"
        ).pack(fill="x", pady=(2, 3))
        tipo_campo = tema.CampoData if "DD/MM/AAAA" in str(placeholder).upper() else ctk.CTkEntry
        campo = tipo_campo(
            bloco, width=largura, placeholder_text=placeholder,
            fg_color=tema.BRANCO, border_color=tema.BORDA,
            text_color=tema.TEXTO
        )
        campo.pack(fill="x")
        if valor:
            campo.insert(0, str(valor))
        return bloco, campo

    def _texto(self, master, titulo, altura=3, largura=480, valor=""):
        bloco = ctk.CTkFrame(master, fg_color="transparent")
        ctk.CTkLabel(
            bloco, text=titulo, text_color=tema.VERDE_ESC,
            font=tema.fonte(11, "bold"), anchor="w"
        ).pack(fill="x", pady=(2, 3))
        campo = ctk.CTkTextbox(
            bloco, height=altura * 25, width=largura,
            fg_color=tema.BRANCO, border_width=1,
            border_color=tema.BORDA, text_color=tema.TEXTO
        )
        campo.pack(fill="x")
        if valor:
            campo.insert("1.0", str(valor))
        return bloco, campo

    def _secao(self, master, titulo, descricao=None):
        bloco = ctk.CTkFrame(master, fg_color=tema.BRANCO, corner_radius=10,
                             border_width=1, border_color=tema.BORDA)
        bloco.pack(fill="x", padx=5, pady=5)
        ctk.CTkLabel(
            bloco, text=titulo, text_color=tema.VERDE_ESC,
            font=tema.fonte(13, "bold"), anchor="w"
        ).pack(fill="x", padx=12, pady=(10, 3))
        if descricao:
            ctk.CTkLabel(
                bloco, text=descricao, text_color=tema.SUAVE,
                font=tema.fonte(10), anchor="w", justify="left",
                wraplength=1050
            ).pack(fill="x", padx=12, pady=(0, 6))
        conteudo = ctk.CTkFrame(bloco, fg_color="transparent")
        conteudo.pack(fill="x", padx=10, pady=(2, 10))
        return conteudo

    def _carregar_pacientes(self):
        try:
            lista = fd.listar_pacientes(self.db)
        except Exception:
            lista = []
        self.pacientes = {
            f'{item["nome"]} · ID {item["id_paciente"]}': item for item in lista
        }
        if getattr(self, "cb_paciente", None) is not None:
            self.cb_paciente.configure(values=list(self.pacientes))
    
    def _selecionar_paciente(self, rotulo):
        item = self.pacientes.get(rotulo)
        if not item:
            return
        self.id_paciente = int(item["id_paciente"])
        self._nome_vinculado = item["nome"]
        self._bloqueia_nome = True
        self.e_nome.configure(state="normal")
        self.e_nome.delete(0, "end")
        self.e_nome.insert(0, item["nome"])
        self.e_nome.configure(state="disabled")
        self._bloqueia_nome = False
        if hasattr(self, "frame_monitoramento_etapa"):
            self._recriar_monitoramento(self.frame_monitoramento_etapa)
        if hasattr(self, "frame_anexos_paciente"):
            self._atualizar_anexos_paciente()
        sexo = str(item.get("sexo") or "").strip().lower()
        if sexo in {"f", "feminino", "mulher"}:
            self.cb_genero.set("Feminino")
        elif sexo in {"m", "masculino", "homem"}:
            self.cb_genero.set("Masculino")
        nascimento = tema.data_para_br(item.get("data_nascimento"))
        if hasattr(self, "e_nascimento"):
            self.e_nascimento.delete(0, "end")
            self.e_nascimento.insert(0, nascimento)
        nascimento_data = None
        for formato in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                nascimento_data = datetime.strptime(nascimento[:10], formato).date()
                break
            except ValueError:
                pass
        if nascimento_data:
            # A idade deve ser calculada na data da consulta, não na data de hoje.
            self._atualizar_idade_pelo_nascimento()
        else:
            # Não reutilizar a idade de outro paciente sem data de nascimento.
            self.e_idade.delete(0, "end")
            if hasattr(self, "lbl_imc_classificacao"):
                self._atualizar_antropometria_automatica()

    def _montar_identificacao(self, master):
        sec = self._secao(
            master, "Paciente e atendimento",
            "Selecione um paciente já cadastrado ou informe o nome completo. A seleção preserva o vínculo pelo ID."
        )
        bloco, self.cb_paciente = self._campo(
            sec, "Buscar paciente cadastrado", "Digite ou selecione um paciente", 520
        )
        self.cb_paciente.destroy()
        self.cb_paciente = ctk.CTkComboBox(
            bloco, values=[], width=520, command=self._selecionar_paciente,
            fg_color=tema.BRANCO, border_color=tema.BORDA,
            text_color=tema.TEXTO, dropdown_fg_color=tema.BRANCO,
        )
        self.cb_paciente.pack(fill="x")
        bloco.pack(fill="x", padx=4, pady=4)
        grade = ctk.CTkFrame(sec, fg_color="transparent")
        grade.pack(fill="x", padx=4, pady=4)
        blocos_identificacao = []
        campos = [
            ("Nome completo", "Nome do paciente", 300),
            ("Nascimento", "DD/MM/AAAA", 130),
            ("Data do atendimento", "DD/MM/AAAA", 145),
            ("Horário do atendimento", "HH:MM", 100),
            ("Idade", "Anos", 75),
        ]
        self.e_nome = self.e_nascimento = self.e_data = self.e_hora_atendimento = self.e_idade = None
        self._nome_vinculado = getattr(self, "_nome_vinculado", "")
        self._bloqueia_nome = False
        for idx, (rotulo, placeholder, width) in enumerate(campos):
            valor_inicial = (
                date.today().strftime("%d/%m/%Y") if rotulo == "Data do atendimento"
                else datetime.now().strftime("%H:%M") if rotulo.startswith("Horário") else ""
            )
            box, entry = self._campo(grade, rotulo, placeholder, width, valor_inicial)
            blocos_identificacao.append(box)
            if rotulo == "Nome completo":
                self.e_nome = entry
            elif rotulo == "Nascimento":
                self.e_nascimento = entry
                self.e_nascimento.bind(
                    "<KeyRelease>", self._atualizar_idade_pelo_nascimento, add="+"
                )
            elif rotulo.startswith("Data"):
                self.e_data = entry
                self.e_data.bind(
                    "<KeyRelease>", self._atualizar_idade_pelo_nascimento, add="+"
                )
            elif rotulo.startswith("Horário"):
                self.e_hora_atendimento = entry
            else:
                self.e_idade = entry
                self.e_idade.bind(
                    "<KeyRelease>", lambda _e: self._atualizar_antropometria_automatica(), add="+"
                )
        self.e_nome.bind(
            "<KeyRelease>", self._desvincular_paciente_se_nome_mudar, add="+"
        )
        self._aplicar_grade_responsiva(
            grade, blocos_identificacao, len(campos), largura_minima=235
        )
        linha = ctk.CTkFrame(sec, fg_color="transparent")
        linha.pack(fill="x", padx=4, pady=4)
        ctk.CTkLabel(
            linha, text="Gênero", font=tema.fonte(11, "bold"),
            text_color=tema.VERDE_ESC,
        ).pack(side="left", padx=(5, 8))
        self.cb_genero = ctk.CTkComboBox(
            linha, values=["Feminino", "Masculino", "Outro", "Prefere não informar"],
            width=210, fg_color=tema.BRANCO, border_color=tema.BORDA,
            command=lambda _valor: self._atualizar_antropometria_automatica(),
        )
        self.cb_genero.set("Prefere não informar")
        self.cb_genero.pack(side="left", padx=4)
        ctk.CTkLabel(
            linha, text="Cor/raça", font=tema.fonte(11, "bold"),
            text_color=tema.VERDE_ESC,
        ).pack(side="left", padx=(18, 8))
        self.cb_cor = ctk.CTkComboBox(
            linha,
            values=["Branca", "Preta", "Parda", "Amarela", "Indígena", "Prefere não informar"],
            width=230, fg_color=tema.BRANCO, border_color=tema.BORDA,
            command=lambda _valor: self._atualizar_antropometria_automatica(),
        )
        self.cb_cor.set("Prefere não informar")
        self.cb_cor.pack(side="left", padx=4)

        sec = self._secao(
            master, "Antropometria",
            "As classificações são calculadas conforme idade, sexo e referências disponíveis. "
            "A equação por dobras estima gordura subcutânea, não gordura visceral; a cintura é avaliada separadamente. "
            "As estimativas dependem da técnica de aferição e não substituem métodos instrumentais."
        )
        self.antropometria = {}

        ctk.CTkLabel(
            sec, text="1ª linha — Peso, altura e IMC automático",
            text_color=tema.VERDE_ESC, font=tema.fonte(11, "bold"),
        ).pack(anchor="w", padx=7, pady=(5, 1))
        grade_peso = ctk.CTkFrame(sec, fg_color="transparent")
        grade_peso.pack(fill="x", padx=2, pady=2)
        blocos_peso = []
        for idx, (key, label, placeholder) in enumerate((
            ("peso_kg", "Peso atual (kg)", "kg"),
            ("altura_cm", "Altura (cm)", "cm"),
            ("imc", "IMC automático (kg/m²)", "Calculado pelo peso e altura"),
        )):
            bloco, entry = self._campo(grade_peso, label, placeholder, 220)
            blocos_peso.append(bloco)
            self.antropometria[key] = entry
            if key == "imc":
                entry.configure(state="readonly")
                self.lbl_imc_classificacao = ctk.CTkLabel(
                    bloco, text="Classificação: aguardando medidas",
                    text_color=tema.SUAVE, font=tema.fonte(9), anchor="w",
                )
                self.lbl_imc_classificacao.pack(fill="x", padx=2, pady=(2, 0))
            else:
                entry.bind(
                    "<KeyRelease>", lambda _e: self._atualizar_antropometria_automatica(), add="+"
                )
        self._aplicar_grade_responsiva(grade_peso, blocos_peso, 3, largura_minima=255)

        # Dados opcionais usados pelas mesmas equações de estimativa/correção
        # da avaliação clínica: AJ + PB, edema, ascite e amputações.
        ajustes = self._secao(
            sec, "Estimativas e correções antropométricas",
            "Quando peso ou estatura não puderem ser aferidos, informe AJ e PB para avaliar as equações de Chumlea aplicáveis. "
            "Edema, ascite e amputações alteram o peso considerado no IMC e nas metas. Valores estimados/ajustados são identificados e devem ser conferidos."
        )
        bloco_aj, self.e_aj = self._campo(
            ajustes, "AJ — altura do joelho (cm)", "Medida em cm", 230
        )
        bloco_aj.pack(fill="x", padx=5, pady=3)
        self.antropometria["aj_cm"] = self.e_aj
        self.e_aj.bind(
            "<KeyRelease>", lambda _e: self._atualizar_antropometria_automatica(), add="+"
        )

        grade_fluidos = ctk.CTkFrame(ajustes, fg_color="transparent")
        grade_fluidos.pack(fill="x", padx=3, pady=3)
        bloco_edema, campo_temp = self._campo(grade_fluidos, "Edema", "", 260)
        campo_temp.destroy()
        self.cb_av_edema = ctk.CTkComboBox(
            bloco_edema, values=list(avaliacao.EDEMA), state="readonly",
            width=260, fg_color=tema.BRANCO, border_color=tema.BORDA,
            command=lambda _v: self._atualizar_antropometria_automatica(),
        )
        self.cb_av_edema.set("Ausente")
        self.cb_av_edema.pack(fill="x")
        bloco_ascite, campo_temp = self._campo(grade_fluidos, "Ascite", "", 260)
        campo_temp.destroy()
        self.cb_av_ascite = ctk.CTkComboBox(
            bloco_ascite, values=list(avaliacao.ASCITE), state="readonly",
            width=260, fg_color=tema.BRANCO, border_color=tema.BORDA,
            command=lambda _v: self._atualizar_antropometria_automatica(),
        )
        self.cb_av_ascite.set("Ausente")
        self.cb_av_ascite.pack(fill="x")
        blocos_fluidos = [bloco_edema, bloco_ascite]
        self._aplicar_grade_responsiva(
            grade_fluidos, blocos_fluidos, 2, largura_minima=270
        )

        ctk.CTkLabel(
            ajustes, text="Amputações (0 = nenhuma, 1 = unilateral, 2 = bilateral)",
            font=tema.fonte(10, "bold"), text_color=tema.VERDE_ESC,
        ).pack(anchor="w", padx=7, pady=(6, 2))
        grade_amputacoes = ctk.CTkFrame(ajustes, fg_color="transparent")
        grade_amputacoes.pack(fill="x", padx=3, pady=2)
        self.av_amputacoes = {}
        blocos_amputacoes = []
        for nivel in avaliacao.AMPUTACOES:
            cartao = ctk.CTkFrame(
                grade_amputacoes, fg_color=tema.BRANCO,
                border_width=1, border_color=tema.BORDA, corner_radius=8,
            )
            ctk.CTkLabel(
                cartao, text=nivel, font=tema.fonte(10, "bold"),
                text_color=tema.TEXTO,
            ).pack(anchor="w", padx=7, pady=(5, 1))
            seletor = tema.segmentado(
                cartao, values=["0", "1", "2"], width=126, height=30,
                command=lambda _v: self._atualizar_antropometria_automatica(),
                fg_color=tema.BRANCO, corner_radius=tema.RAIO_CONTROLE,
            )
            seletor.set("0")
            seletor.pack(anchor="w", padx=6, pady=(1, 5))
            self.av_amputacoes[nivel] = seletor
            blocos_amputacoes.append(cartao)
        self._aplicar_grade_responsiva(
            grade_amputacoes, blocos_amputacoes, 3, largura_minima=175
        )
        self.lbl_resultado_antropometria = ctk.CTkLabel(
            ajustes,
            text="Peso e altura aferidos serão priorizados. As estimativas só entram quando faltarem medidas.",
            text_color=tema.SUAVE, font=tema.fonte(9), anchor="w", justify="left",
            wraplength=900,
        )
        self.lbl_resultado_antropometria.pack(fill="x", padx=8, pady=(4, 7))

        ctk.CTkLabel(
            sec, text="2ª linha — Circunferências e indicadores de risco",
            text_color=tema.VERDE_ESC, font=tema.fonte(11, "bold"),
        ).pack(anchor="w", padx=7, pady=(10, 1))
        self._adicionar_grade_antropometrica(
            sec,
            (
                ("circunferencia_cintura_cm", "Cintura (cm)"),
                ("circunferencia_abdomen_cm", "Abdômen (cm)"),
                ("circunferencia_quadril_cm", "Quadril (cm)"),
                ("circunferencia_braco_cm", "Braço / CB (cm)"),
                ("circunferencia_panturrilha_cm", "Panturrilha / CP (cm)"),
                ("circunferencia_coxa_cm", "Coxa (cm)"),
                ("circunferencia_pescoco_cm", "Pescoço (cm)"),
            ),
            colunas=4,
        )
        indicadores = ctk.CTkFrame(sec, fg_color=tema.FUNDO, corner_radius=8)
        indicadores.pack(fill="x", padx=6, pady=(2, 7))
        self.lbl_risco_cintura = ctk.CTkLabel(
            indicadores, text="Cintura: informe a medida e o gênero.",
            text_color=tema.TEXTO, font=tema.fonte(9), anchor="w",
        )
        self.lbl_risco_cintura.pack(fill="x", padx=9, pady=(6, 2))
        self.lbl_rcq = ctk.CTkLabel(
            indicadores, text="Relação cintura/quadril: aguardando medidas.",
            text_color=tema.TEXTO, font=tema.fonte(9), anchor="w",
        )
        self.lbl_rcq.pack(fill="x", padx=9, pady=2)
        self.lbl_risco_panturrilha = ctk.CTkLabel(
            indicadores, text="Panturrilha: referência de triagem AWGS 2019 para pessoas idosas; abaixo do ponto de corte sugere baixa massa muscular.",
            text_color=tema.TEXTO, font=tema.fonte(9), anchor="w",
        )
        self.lbl_risco_panturrilha.pack(fill="x", padx=9, pady=(2, 6))

        ctk.CTkLabel(
            sec, text="3ª linha — Dobras cutâneas (mm)",
            text_color=tema.VERDE_ESC, font=tema.fonte(11, "bold"),
        ).pack(anchor="w", padx=7, pady=(8, 1))
        self._adicionar_grade_antropometrica(
            sec,
            (
                ("dobra_tricipital_mm", "Tricipital"),
                ("dobra_bicipital_mm", "Bicipital"),
                ("dobra_subescapular_mm", "Subescapular"),
                ("dobra_suprailiaca_mm", "Supra-ilíaca"),
                ("dobra_abdominal_mm", "Abdominal"),
                ("dobra_coxa_mm", "Coxa"),
                ("dobra_panturrilha_mm", "Panturrilha"),
                ("dobra_peitoral_mm", "Peitoral"),
            ),
            colunas=4,
            placeholder="mm",
        )
        self._adicionar_grade_antropometrica(
            sec,
            (
                ("dobras_cutaneas_mm", "Outras dobras / observações"),
                ("outras_medidas", "Outras medidas antropométricas"),
            ),
            colunas=2,
        )

        quadro_grafico = ctk.CTkFrame(
            sec, fg_color=tema.BRANCO, border_width=1,
            border_color=tema.BORDA, corner_radius=9,
        )
        quadro_grafico.pack(fill="x", padx=6, pady=(8, 5))
        ctk.CTkLabel(
            quadro_grafico, text="Distribuição corporal estimada",
            text_color=tema.VERDE_ESC, font=tema.fonte(11, "bold"),
        ).pack(anchor="w", padx=10, pady=(8, 1))
        self.lbl_composicao_corporal = ctk.CTkLabel(
            quadro_grafico,
            text="Informe idade, gênero, peso e as quatro dobras de referência para estimar a composição corporal.",
            text_color=tema.SUAVE, font=tema.fonte(9), anchor="w", justify="left",
        )
        self.lbl_composicao_corporal.pack(fill="x", padx=10, pady=(0, 3))
        self.canvas_composicao_corporal = tk.Canvas(
            quadro_grafico, height=64, bg=tema.cor_atual(tema.BRANCO),
            highlightthickness=0, bd=0,
        )
        self.canvas_composicao_corporal.pack(fill="x", padx=8, pady=(0, 8))
        self.canvas_composicao_corporal.bind(
            "<Configure>", lambda _e: self._desenhar_grafico_composicao(), add="+"
        )
        self._composicao_corporal_atual = None
        self._atualizar_antropometria_automatica()

    def _aplicar_grade_responsiva(self, grade, blocos, colunas_max, largura_minima=235):
        """Reposiciona campos em colunas conforme a largura real do painel."""
        def aplicar(_evento=None):
            try:
                largura = max(1, int(grade.winfo_width()))
                colunas = max(1, min(colunas_max, largura // largura_minima))
                if getattr(grade, "_nutrilab_colunas_ativas", None) == colunas:
                    return
                for indice, bloco in enumerate(blocos):
                    bloco.grid_configure(
                        row=indice // colunas, column=indice % colunas,
                        sticky="ew", padx=5, pady=3,
                    )
                for coluna in range(colunas_max):
                    grade.grid_columnconfigure(
                        coluna, weight=1 if coluna < colunas else 0, minsize=0
                    )
                grade._nutrilab_colunas_ativas = colunas
            except (AttributeError, tk.TclError, TypeError, ValueError):
                return
        grade.bind("<Configure>", aplicar, add="+")
        try:
            grade.after_idle(aplicar)
        except (AttributeError, tk.TclError):
            aplicar()

    def _adicionar_grade_antropometrica(self, master, campos, colunas=4, placeholder=""):
        grade = ctk.CTkFrame(master, fg_color="transparent")
        grade.pack(fill="x", padx=2, pady=1)
        blocos = []
        for key, label in campos:
            box, entry = self._campo(grade, label, placeholder, 205)
            blocos.append(box)
            self.antropometria[key] = entry
            if key not in {"dobras_cutaneas_mm", "outras_medidas"}:
                entry.bind(
                    "<KeyRelease>",
                    lambda _e: self._atualizar_antropometria_automatica(),
                    add="+",
                )
        self._aplicar_grade_responsiva(grade, blocos, colunas)
        return grade

    def _idade_completa_e_meses(self):
        nascimento = None
        referencia = date.today()
        for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
            try:
                nascimento = datetime.strptime(self.e_nascimento.get().strip()[:10], fmt).date()
                break
            except (ValueError, AttributeError):
                continue
        for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
            try:
                referencia = datetime.strptime(self.e_data.get().strip()[:10], fmt).date()
                break
            except (ValueError, AttributeError):
                continue
        if nascimento:
            meses = (referencia.year - nascimento.year) * 12 + referencia.month - nascimento.month
            if referencia.day < nascimento.day:
                meses -= 1
            if meses < 0:
                return None, None
            return divmod(meses, 12)
        idade = nc.parse_num(self.e_idade.get().strip())
        if idade is None or idade < 0:
            return None, None
        anos = int(idade)
        meses = round((idade - anos) * 12)
        if meses >= 12:
            anos += 1
            meses -= 12
        return anos, meses

    def _sexo_antropometrico(self):
        sexo = str(self.cb_genero.get() or "").strip().casefold()
        if sexo in {"masculino", "homem", "h"}:
            return "H"
        if sexo in {"feminino", "mulher", "f"}:
            return "M"
        return None

    @staticmethod
    def _atualizar_entry_calculada(entry, valor):
        estado = entry.cget("state")
        entry.configure(state="normal")
        entry.delete(0, "end")
        if valor not in (None, ""):
            entry.insert(0, str(valor))
        entry.configure(state="disabled")

    def _atualizar_antropometria_automatica(self, _evento=None):
        if not hasattr(self, "antropometria") or not hasattr(self, "lbl_imc_classificacao"):
            return
        medidas = self.antropometria
        peso_aferido = nc.parse_num(medidas["peso_kg"].get())
        altura_aferida = nc.parse_num(medidas["altura_cm"].get())
        idade, meses_extra = self._idade_completa_e_meses()
        sexo = self._sexo_antropometrico()
        idade_decimal = (
            idade + (meses_extra or 0) / 12.0 if idade is not None else None
        )

        # As equações de Chumlea desta base exigem categorias binárias
        # documentadas para sexo/cor. Não converter Parda, Amarela ou Indígena
        # automaticamente em uma categoria que não foi validada para a equação.
        cor_equacao = {
            "Branca": "Branca",
            "Preta": "Preta",
        }.get(str(self.cb_cor.get() or "").strip())
        dados_avaliacao = {
            "sexo": sexo,
            "cor": cor_equacao,
            "idade": idade_decimal,
            "peso": peso_aferido,
            "altura": altura_aferida,
            "aj": self.e_aj.get() if hasattr(self, "e_aj") else None,
            "pb": medidas["circunferencia_braco_cm"].get(),
            "edema": self.cb_av_edema.get() if hasattr(self, "cb_av_edema") else "Ausente",
            "ascite": self.cb_av_ascite.get() if hasattr(self, "cb_av_ascite") else "Ausente",
            "amputacoes": {
                nivel: int(float(controle.get() or 0))
                for nivel, controle in getattr(self, "av_amputacoes", {}).items()
            },
        }
        try:
            criterio_idoso = mdb.obter_config(self.db, "criterio_idoso", "lipschitz")
            resultado_avaliacao = avaliacao.calcular(
                dados_avaliacao, lms=self.lms, criterio_idoso=criterio_idoso
            )
        except (ValueError, TypeError, KeyError):
            resultado_avaliacao = {
                "peso": peso_aferido, "ajustado": peso_aferido,
                "altura_m": altura_aferida / 100 if altura_aferida else None,
                "tipo_peso": "Aferido" if peso_aferido is not None else None,
                "tipo_alt": "Aferida" if altura_aferida is not None else None,
                "amputacao_valida": False, "avisos": [],
            }
        self._resultado_avaliacao_antropometrica = resultado_avaliacao
        self._peso_considerado_calculo = resultado_avaliacao.get("ajustado")
        altura_resultado = resultado_avaliacao.get("altura_m")
        self._altura_considerada_cm = altura_resultado * 100 if altura_resultado else None
        peso_estimado = (
            resultado_avaliacao.get("peso")
            if resultado_avaliacao.get("tipo_peso") == "Estimado" else None
        )
        altura_estimada = resultado_avaliacao.get("altura_m") * 100 if (
            resultado_avaliacao.get("tipo_alt") == "Estimada"
            and resultado_avaliacao.get("altura_m") is not None
        ) else None

        resumo_medidas = []
        if peso_estimado is not None:
            resumo_medidas.append(
                f"Peso estimado por {self._nome_metodo_estimativa(resultado_avaliacao.get('tipo_peso'))}: "
                f"{nc.fmt_num(peso_estimado, 1)} kg"
            )
        if altura_estimada is not None:
            resumo_medidas.append(
                f"Estatura estimada: {nc.fmt_num(altura_estimada, 1)} cm"
            )
        if self._peso_considerado_calculo is not None:
            peso_base = resultado_avaliacao.get("peso")
            diferenca = (
                peso_base is not None
                and abs(self._peso_considerado_calculo - peso_base) >= 0.05
            )
            resumo_medidas.append(
                f"Peso considerado nos cálculos: {nc.fmt_num(self._peso_considerado_calculo, 1)} kg"
                + (" (corrigido por edema/ascite/amputação)" if diferenca else "")
            )
        avisos_estimativa = list(resultado_avaliacao.get("avisos") or [])
        tem_correcao = (
            self.cb_av_edema.get() != "Ausente"
            or self.cb_av_ascite.get() != "Ausente"
            or any(str(controle.get()) != "0" for controle in self.av_amputacoes.values())
        )
        tem_dado_estimativa = bool(
            self.e_aj.get().strip()
            or medidas["circunferencia_braco_cm"].get().strip()
            or tem_correcao
        )
        if not resumo_medidas and not tem_dado_estimativa:
            resumo_medidas.append(
                "Peso e altura aferidos serão priorizados. Para estimar, informe AJ e PB; para corrigir, registre edema, ascite ou amputações."
            )
        if avisos_estimativa and tem_dado_estimativa:
            resumo_medidas.extend(avisos_estimativa)
        self.lbl_resultado_antropometria.configure(text=" ".join(resumo_medidas))

        imc = (
            nc.calcular_imc(self._peso_considerado_calculo, self._altura_considerada_cm)
            if self._peso_considerado_calculo and self._altura_considerada_cm else None
        )
        self._atualizar_entry_calculada(
            medidas["imc"], f"{imc:.2f}".replace(".", ",") if imc is not None else ""
        )
        if imc is None:
            self.lbl_imc_classificacao.configure(
                text="Classificação: aguardando peso e altura válidos; confira os ajustes antropométricos."
            )
        elif idade is None:
            self.lbl_imc_classificacao.configure(
                text="Classificação: informe a idade ou nascimento."
            )
        else:
            classificacao = nc.classificar_imc(
                imc, idade, sexo, idade_meses_extra=meses_extra or 0,
                criterio_idoso=mdb.obter_config(self.db, "criterio_idoso", "lipschitz"),
                lms=self.lms,
            )
            rotulo = nc.texto_classificacao(classificacao) or "Não disponível"
            detalhe = (
                f" · escore-z {classificacao.zscore:.2f}"
                if classificacao.zscore is not None else ""
            )
            self.lbl_imc_classificacao.configure(
                text=f"Classificação: {rotulo}{detalhe}"
            )

        cintura = nc.parse_num(medidas["circunferencia_cintura_cm"].get())
        quadril = nc.parse_num(medidas["circunferencia_quadril_cm"].get())
        panturrilha = nc.parse_num(medidas["circunferencia_panturrilha_cm"].get())
        if cintura is not None and sexo:
            limite = 90 if sexo == "H" else 80
            status = "acima do ponto de corte" if cintura >= limite else "abaixo do ponto de corte"
            self.lbl_risco_cintura.configure(
                text=(
                    f"Cintura: {cintura:.1f} cm — {status} para adiposidade abdominal "
                    f"(IDF 2005: referência étnica sul/central-americana ≥{limite} cm)."
                )
            )
        else:
            self.lbl_risco_cintura.configure(
                text="Cintura: informe a medida e selecione Feminino ou Masculino."
            )
        if cintura is not None and quadril and sexo:
            rcq = cintura / quadril
            limite_rcq = 0.90 if sexo == "H" else 0.85
            self.lbl_rcq.configure(
                text=(
                    f"Relação cintura/quadril: {rcq:.2f} — "
                    f"{'atinge/ultrapassa' if rcq >= limite_rcq else 'abaixo'} o ponto de corte "
                    f"da OMS 2008 ({limite_rcq:.2f})."
                )
            )
        else:
            self.lbl_rcq.configure(
                text="Relação cintura/quadril: informe cintura e quadril."
            )
        if idade is not None and idade >= 60 and panturrilha is not None and sexo:
            limite_cp = 34 if sexo == "H" else 33
            risco = panturrilha < limite_cp
            self.lbl_risco_panturrilha.configure(
                text=(
                    f"Panturrilha: {panturrilha:.1f} cm — "
                    f"{'abaixo do ponto de corte de triagem para baixa massa muscular' if risco else 'não abaixo do ponto de corte de triagem'} "
                    f"(<{limite_cp} cm para {'homens' if sexo == 'H' else 'mulheres'} idosos; AWGS 2019). "
                    "Critério de triagem. Não diagnóstico de sarcopenia; interpretar com o quadro clínico."
                )
            )
        elif idade is None or idade < 60:
            self.lbl_risco_panturrilha.configure(
                text="Panturrilha: ponto de corte AWGS 2019 somente como triagem em pessoas idosas (60 anos ou mais)."
            )
        else:
            self.lbl_risco_panturrilha.configure(
                text="Panturrilha: informe a medida e selecione Feminino ou Masculino."
            )

        # Durnin–Womersley não deve ser aplicado quando edema/ascite ou
        # amputação alteram a interpretação da composição corporal.
        tem_amputacao = any(str(controle.get()) != "0" for controle in self.av_amputacoes.values())
        composicao_valida = not tem_correcao and not tem_amputacao and peso_aferido is not None
        self._composicao_corporal_atual = None
        if composicao_valida and idade is not None and sexo:
            try:
                resultado = amb.estimar_composicao_por_dobras(
                    peso_aferido, idade, sexo,
                    medidas["dobra_tricipital_mm"].get(),
                    medidas["dobra_bicipital_mm"].get(),
                    medidas["dobra_subescapular_mm"].get(),
                    medidas["dobra_suprailiaca_mm"].get(),
                )
                self._composicao_corporal_atual = resultado
                self.lbl_composicao_corporal.configure(
                    text=(
                        f"Gordura corporal estimada: {resultado['percentual_gordura']:.1f}% "
                        f"({resultado['massa_gorda_kg']:.1f} kg) · "
                        f"Massa livre de gordura: {resultado['massa_livre_gordura_kg']:.1f} kg. "
                        "Estimativa por Durnin–Womersley + Siri."
                    )
                )
            except (amb.ErroAmbulatorial, TypeError, ValueError):
                self.lbl_composicao_corporal.configure(
                    text=(
                        "Estimativa indisponível: informe as quatro dobras (tricipital, bicipital, "
                        "subescapular e supra-ilíaca), peso, idade e gênero; método validado aproximadamente entre 16 e 72 anos."
                    )
                )
        elif not composicao_valida:
            self.lbl_composicao_corporal.configure(
                text="Estimativa de composição corporal suspensa: Durnin–Womersley não deve ser extrapolado na presença de edema, ascite ou amputação."
            )
        else:
            self.lbl_composicao_corporal.configure(
                text="Estimativa indisponível: informe peso, idade, gênero e as quatro dobras de referência."
            )
        self._desenhar_grafico_composicao()
        if hasattr(self, "meta_entries"):
            self._atualizar_metas_automaticas()

    @staticmethod
    def _nome_metodo_estimativa(tipo):
        return "Chumlea (AJ + PB)" if tipo == "Estimado" else "medida aferida"


    def _desenhar_grafico_composicao(self):
        canvas = getattr(self, "canvas_composicao_corporal", None)
        if canvas is None:
            return
        try:
            largura = max(260, int(canvas.winfo_width()))
            altura = max(58, int(canvas.winfo_height()))
            canvas.delete("all")
            resultado = getattr(self, "_composicao_corporal_atual", None)
            if not resultado:
                canvas.create_text(
                    14, altura // 2, anchor="w",
                    text="Aguardando medidas suficientes para calcular a distribuição.",
                    fill=tema.cor_atual(tema.SUAVE),
                    font=("Segoe UI", 9),
                )
                return
            x0, x1 = 14, largura - 14
            y0, y1 = 9, 31
            total = max(1, x1 - x0)
            percentual = max(0.0, min(100.0, resultado["percentual_gordura"]))
            largura_gordura = total * percentual / 100.0
            canvas.create_rectangle(
                x0, y0, x0 + largura_gordura, y1,
                fill=tema.cor_atual(tema.LARANJA), outline="",
            )
            canvas.create_rectangle(
                x0 + largura_gordura, y0, x1, y1,
                fill=tema.cor_atual(tema.AZUL), outline="",
            )
            canvas.create_text(
                x0, 47, anchor="w",
                text=f"Gordura {percentual:.1f}%",
                fill=tema.cor_atual(tema.TEXTO),
                font=("Segoe UI", 9, "bold"),
            )
            canvas.create_text(
                x1, 47, anchor="e",
                text=f"Massa livre de gordura {100.0 - percentual:.1f}%",
                fill=tema.cor_atual(tema.TEXTO),
                font=("Segoe UI", 9, "bold"),
            )
        except (AttributeError, tk.TclError, TypeError, ValueError):
            return

    def _atualizar_idade_pelo_nascimento(self, _evento=None):
        texto = self.e_nascimento.get().strip()
        nascimento = None
        for formato in ("%d/%m/%Y", "%Y-%m-%d"):
            try:
                nascimento = datetime.strptime(texto[:10], formato).date()
                break
            except ValueError:
                continue
        if nascimento:
            data_atendimento = None
            for formato in ("%d/%m/%Y", "%Y-%m-%d"):
                try:
                    data_atendimento = datetime.strptime(
                        self.e_data.get().strip()[:10], formato
                    ).date()
                    break
                except ValueError:
                    continue
            # Durante a edição da data, aguarda um valor completo e válido.
            # Não substitui a idade por uma idade calculada para uma data diferente.
            if data_atendimento is None:
                return
            idade = data_atendimento.year - nascimento.year - (
                (data_atendimento.month, data_atendimento.day) < (nascimento.month, nascimento.day)
            )
            self.e_idade.delete(0, "end")
            self.e_idade.insert(0, str(max(0, idade)))
        if hasattr(self, "lbl_imc_classificacao"):
            self._atualizar_antropometria_automatica()

    def _desvincular_paciente_se_nome_mudar(self, _evento=None):
        if getattr(self, "_bloqueia_nome", False):
            return
        nome = self.e_nome.get().strip()
        if self.id_paciente and nome != getattr(self, "_nome_vinculado", ""):
            self.id_paciente = None
            self._nome_vinculado = ""
            if hasattr(self, "cb_paciente"):
                self.cb_paciente.set("")
            if hasattr(self, "frame_monitoramento_etapa"):
                self._recriar_monitoramento(self.frame_monitoramento_etapa)
            if hasattr(self, "frame_anexos_paciente"):
                self._atualizar_anexos_paciente()
            if hasattr(self, "lbl_status") and self.lbl_status.winfo_exists():
                self.lbl_status.configure(
                    text="O vínculo com o cadastro foi removido; o monitoramento foi desvinculado para evitar troca de paciente.",
                    text_color=tema.LARANJA
                )

    def _preencher_paciente_atual(self, paciente):
        if not paciente or not hasattr(self, "e_nome"):
            return
        self.id_paciente = int(paciente["id_paciente"])
        self._nome_vinculado = paciente.get("nome") or ""
        self._bloqueia_nome = True
        self.e_nome.configure(state="normal")
        self.e_nome.delete(0, "end")
        self.e_nome.insert(0, self._nome_vinculado)
        self.e_nome.configure(state="disabled")
        self._bloqueia_nome = False
        rotulo = f'{paciente["nome"]} · ID {paciente["id_paciente"]}'
        if rotulo in self.pacientes:
            self.cb_paciente.set(rotulo)
        sexo = str(paciente.get("sexo") or "").strip().casefold()
        if sexo in {"f", "feminino", "mulher"}:
            self.cb_genero.set("Feminino")
        elif sexo in {"m", "masculino", "homem"}:
            self.cb_genero.set("Masculino")
        nascimento = tema.data_para_br(paciente.get("data_nascimento"))
        if hasattr(self, "e_nascimento"):
            self.e_nascimento.delete(0, "end")
            self.e_nascimento.insert(0, nascimento)
        try:
            nascimento_data = None
            for formato in ("%Y-%m-%d", "%d/%m/%Y"):
                try:
                    nascimento_data = datetime.strptime(nascimento[:10], formato).date()
                    break
                except ValueError:
                    pass
            if nascimento_data:
                hoje = date.today()
                idade = hoje.year - nascimento_data.year - (
                    (hoje.month, hoje.day) < (nascimento_data.month, nascimento_data.day)
                )
                self.e_idade.delete(0, "end")
                self.e_idade.insert(0, str(idade))
        except (TypeError, ValueError):
            pass
        if hasattr(self, "frame_anexos_paciente"):
            self._atualizar_anexos_paciente()
        if hasattr(self, "lbl_imc_classificacao"):
            self._atualizar_antropometria_automatica()

    def _montar_monitoramento(self, master):
        self.frame_monitoramento_etapa = master
        self._recriar_monitoramento(master)

    def _recriar_monitoramento(self, master):
        for widget in master.winfo_children():
            widget.destroy()
        sec = self._secao(
            master, "Acompanhamento glicêmico e pressórico",
            "Registre HGT e pressão arterial nesta mesma etapa. Os lançamentos são vinculados ao cadastro do paciente "
            "e permanecem no histórico longitudinal; edição e inativação são feitas diretamente nas tabelas abaixo."
        )
        if not self.id_paciente:
            ctk.CTkLabel(
                sec,
                text="Para registrar monitoramentos, vincule esta ficha a um paciente cadastrado na etapa 1. "
                     "As medições não são gravadas em nome livre para evitar associação incorreta.",
                text_color=tema.LARANJA_TEXTO, justify="left", wraplength=980
            ).pack(anchor="w", padx=8, pady=8)
            self.painel_monitoramento_clinico = None
            return
        from monitoramento_glicemico import PainelMonitoramentoClinico
        self.painel_monitoramento_clinico = PainelMonitoramentoClinico(
            sec, self.db, self.id_paciente, fg_color=tema.FUNDO
        )
        self.painel_monitoramento_clinico.pack(fill="both", expand=True, padx=4, pady=4)

    def _caminho_escala(self, tipo):
        arquivos = {
            "bristol": ("bristol", ("escala_bristol.webp", "escala_bristol.jpeg")),
            "urina": ("urina", ("escala_urina_armstrong.webp", "escala_urina_armstrong.png")),
        }
        if tipo not in arquivos:
            return None
        import midias_usuario
        chave, padroes = arquivos[tipo]
        personalizada = midias_usuario.resolver_imagem("escalas", chave)
        if personalizada:
            return str(personalizada)
        for nome in padroes:
            caminho = os.path.join(self.base_dir, "assets", "images", "escalas_visita", nome)
            if os.path.isfile(caminho):
                return caminho
        return None

    def _adicionar_escala_clinica(self, master, tipo, rotulo, valores):
        quadro = ctk.CTkFrame(master, fg_color=tema.FUNDO, corner_radius=8)
        quadro.pack(side="left", fill="both", expand=True, padx=5, pady=4)
        ctk.CTkLabel(
            quadro, text=rotulo, text_color=tema.VERDE_ESC,
            font=tema.fonte(11, "bold")
        ).pack(anchor="w", padx=8, pady=(7, 2))
        caminho = self._caminho_escala(tipo)
        foto = None
        if caminho and os.path.isfile(caminho):
            try:
                from PIL import Image
                imagem = Image.open(caminho).convert("RGB")
                imagem.thumbnail((500, 190), Image.Resampling.LANCZOS)
                foto = ctk.CTkImage(light_image=imagem, dark_image=imagem, size=imagem.size)
                previa = ctk.CTkLabel(quadro, text="", image=foto)
                previa.pack(fill="x", padx=5, pady=3)
                previa._foto_escala = foto
            except (OSError, ValueError, RuntimeError):
                ctk.CTkLabel(
                    quadro, text="Prévia indisponível; utilize a seleção abaixo.",
                    text_color=tema.SUAVE
                ).pack(anchor="w", padx=8, pady=4)
        else:
            ctk.CTkLabel(
                quadro, text="Imagem da escala indisponível neste pacote.",
                text_color=tema.SUAVE
            ).pack(anchor="w", padx=8, pady=4)
        var = tk.StringVar(value="")
        ctk.CTkComboBox(
            quadro, values=valores, variable=var, state="readonly",
            fg_color=tema.BRANCO, border_color=tema.BORDA,
            text_color=tema.TEXTO, width=450
        ).pack(fill="x", padx=8, pady=(4, 8))
        self.escalas_vars[tipo] = var

    def _montar_social(self, master):
        sec = self._secao(master, "Escolaridade e condições socioeconômicas")
        grade = ctk.CTkFrame(sec, fg_color="transparent")
        grade.pack(fill="x")
        self.social_entries = {}
        for idx, (key, label, width) in enumerate((
            ("escolaridade", "Escolaridade", 300),
            ("renda_familiar", "Renda familiar mensal (R$)", 230),
            ("moradores", "Pessoas que residem na casa", 200),
        )):
            bloco, entry = self._campo(grade, label, "", width)
            bloco.grid(row=0, column=idx, sticky="ew", padx=5, pady=4)
            self.social_entries[key] = entry
        self.var_geladeira = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            sec, text="Possui geladeira", variable=self.var_geladeira,
            text_color=tema.TEXTO
        ).pack(anchor="w", padx=8, pady=5)

        sec = self._secao(master, "Equipamentos de cocção",
                          "Marque todos os equipamentos disponíveis na residência.")
        self.dispositivos = {}
        grade = ctk.CTkFrame(sec, fg_color="transparent")
        grade.pack(fill="x")
        for idx, label in enumerate(("Fogão", "Torradeira", "Micro-ondas", "Air fryer")):
            var = tk.BooleanVar(value=False)
            self.dispositivos[label] = var
            ctk.CTkCheckBox(grade, text=label, variable=var, text_color=tema.TEXTO).grid(
                row=idx // 4, column=idx % 4, sticky="w", padx=8, pady=6
            )
        bloco, self.e_dispositivo_outro = self._campo(sec, "Outro equipamento", "Descreva outros aparelhos", 500)
        bloco.pack(fill="x", padx=5, pady=4)

        sec = self._secao(master, "Temperos utilizados em casa")
        self.temperos = {}
        linha = ctk.CTkFrame(sec, fg_color="transparent")
        linha.pack(fill="x")
        for label in ("Naturais", "Tempero completo"):
            var = tk.BooleanVar(value=False)
            self.temperos[label] = var
            ctk.CTkCheckBox(linha, text=label, variable=var, text_color=tema.TEXTO).pack(
                side="left", padx=8, pady=5
            )
        bloco, self.e_tempero_outro = self._campo(sec, "Outros temperos", "Descreva", 500)
        bloco.pack(fill="x", padx=5, pady=4)

    def _criar_historico(self, master, titulo):
        sec = self._secao(master, titulo)
        variaveis = {}
        for codigo, nome in self.HISTORICO:
            var = tk.BooleanVar(value=False)
            variaveis[codigo] = var
            ctk.CTkCheckBox(
                sec, text=f"{codigo} — {nome}", variable=var,
                text_color=tema.TEXTO
            ).pack(anchor="w", padx=8, pady=3)
        if titulo == "Doenças e condições clínicas relatadas":
            self._montar_detalhes_dm_drc(sec, variaveis)
        bloco, outro = self._campo(sec, "Outro", "Descreva outras doenças/complicações", 620)
        bloco.pack(fill="x", padx=5, pady=4)
        return variaveis, outro

    def _montar_detalhes_dm_drc(self, master, variaveis):
        """Exibe os detalhes da condição somente quando a doença correspondente é marcada."""
        self.frame_dm_detalhes = ctk.CTkFrame(master, fg_color=tema.FUNDO, corner_radius=8)
        ctk.CTkLabel(
            self.frame_dm_detalhes, text="Detalhamento do diabetes mellitus",
            font=tema.fonte(10, "bold"), text_color=tema.VERDE_ESC,
        ).pack(anchor="w", padx=8, pady=(7, 2))
        bloco, campo_temporario = self._campo(self.frame_dm_detalhes, "Tipo de diabetes", "", 260)
        campo_temporario.destroy()
        self.cb_tipo_dm = ctk.CTkComboBox(
            bloco, values=["Tipo 1", "Tipo 2", "Gestacional"],
            state="readonly", width=260, fg_color=tema.BRANCO,
            border_color=tema.BORDA,
        )
        self.cb_tipo_dm.pack(fill="x")
        self.cb_tipo_dm.set("")
        bloco.pack(fill="x", padx=8, pady=(2, 7))
        self.frame_drc_detalhes = ctk.CTkFrame(master, fg_color=tema.FUNDO, corner_radius=8)
        ctk.CTkLabel(
            self.frame_drc_detalhes, text="Detalhamento da doença renal",
            font=tema.fonte(10, "bold"), text_color=tema.VERDE_ESC,
        ).pack(anchor="w", padx=8, pady=(7, 2))
        grade_drc = ctk.CTkFrame(self.frame_drc_detalhes, fg_color="transparent")
        grade_drc.pack(fill="x", padx=5, pady=3)
        blocos_drc = []
        bloco, campo_temporario = self._campo(grade_drc, "Modalidade/tratamento", "", 255)
        campo_temporario.destroy()
        self.cb_modalidade_drc = ctk.CTkComboBox(
            bloco,
            values=[
                "Tratamento conservador", "Hemodiálise", "Diálise peritoneal",
                "Transplante renal", "Lesão renal aguda", "Outra / não informada",
            ],
            state="readonly", width=255, fg_color=tema.BRANCO, border_color=tema.BORDA,
        )
        self.cb_modalidade_drc.pack(fill="x")
        self.cb_modalidade_drc.set("")
        blocos_drc.append(bloco)
        bloco, campo_temporario = self._campo(grade_drc, "Estágio da DRC", "", 160)
        campo_temporario.destroy()
        self.cb_estagio_drc = ctk.CTkComboBox(
            bloco, values=["G1", "G2", "G3a", "G3b", "G4", "G5", "Não informado"],
            state="readonly", width=160, fg_color=tema.BRANCO, border_color=tema.BORDA,
        )
        self.cb_estagio_drc.pack(fill="x")
        self.cb_estagio_drc.set("")
        blocos_drc.append(bloco)
        bloco, self.e_tfge_drc = self._campo(
            grade_drc, "TFGe do laudo (mL/min/1,73 m²)", "", 240
        )
        blocos_drc.append(bloco)
        self._aplicar_grade_responsiva(grade_drc, blocos_drc, 3, largura_minima=250)
        ctk.CTkLabel(
            self.frame_drc_detalhes,
            text="Registre os dados do laudo; o estágio não é inferido apenas pela marcação de DRC.",
            text_color=tema.SUAVE, font=tema.fonte(9), wraplength=680, anchor="w",
        ).pack(fill="x", padx=8, pady=(0, 7))
        variaveis["DM"].trace_add(
            "write", lambda *_: self._atualizar_visibilidade_detalhes_condicoes()
        )
        variaveis["DRC"].trace_add(
            "write", lambda *_: self._atualizar_visibilidade_detalhes_condicoes()
        )
        self._atualizar_visibilidade_detalhes_condicoes()

    def _atualizar_visibilidade_detalhes_condicoes(self):
        if not hasattr(self, "hist_pessoal"):
            return
        if self.hist_pessoal["DM"].get():
            self.frame_dm_detalhes.pack(fill="x", padx=7, pady=4)
        else:
            self.frame_dm_detalhes.pack_forget()
        if self.hist_pessoal["DRC"].get():
            self.frame_drc_detalhes.pack(fill="x", padx=7, pady=4)
        else:
            self.frame_drc_detalhes.pack_forget()

    def _montar_exames(self, master):
        sec_escalas = self._secao(
            master, "Consistência das fezes e coloração da urina",
            "Selecione o tipo de fezes pela Escala de Bristol e a cor observada pela escala de Armstrong."
        )
        self.escalas_vars = {}
        linha_escalas = ctk.CTkFrame(sec_escalas, fg_color="transparent")
        linha_escalas.pack(fill="x")
        bristol = [
            "1 — Fragmentos duros separados", "2 — Forma de salsicha, grumosa",
            "3 — Salsicha com rachaduras", "4 — Lisa e macia",
            "5 — Bolas macias com bordas definidas", "6 — Pastosa, bordas irregulares",
            "7 — Líquida, sem pedaços sólidos",
        ]
        urina = [
            "1 — Muito clara", "2 — Clara", "3 — Amarelo claro", "4 — Amarelo",
            "5 — Amarelo escuro", "6 — Âmbar", "7 — Âmbar escuro", "8 — Marrom",
        ]
        self._adicionar_escala_clinica(linha_escalas, "bristol", "Escala de Bristol — fezes", bristol)
        self._adicionar_escala_clinica(linha_escalas, "urina", "Coloração da urina — Armstrong", urina)

        self.hist_pessoal, self.e_hist_outro = self._criar_historico(
            master, "Doenças e condições clínicas relatadas"
        )
        self.hist_familiar, self.e_hist_familiar_outro = self._criar_historico(
            master, "Histórico familiar de doenças"
        )
        sec = self._secao(
            master, "Exames laboratoriais",
            "A classificação automática compara o resultado aos limites inferior/superior informados no laudo. "
            "Para hemoglobina, ferritina, HbA1c, albumina/pré-albumina e função renal, o sistema sugere observações "
            "com referências. A sugestão deve ser conferida pelo nutricionista; não é diagnóstico."
        )
        topo = ctk.CTkFrame(sec, fg_color="transparent")
        topo.pack(fill="x")
        ctk.CTkButton(
            topo, text="＋ Adicionar exame", command=self._adicionar_exame,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER
        ).pack(side="left", padx=4, pady=4)
        self.lista_exames = ctk.CTkFrame(sec, fg_color="transparent")
        self.lista_exames.pack(fill="x", pady=4)
        self._adicionar_exame()

        self._montar_anexos_paciente(master)

        sec_medicamentos = self._secao(
            master, "Medicamentos em uso",
            "Registre os medicamentos relatados pela paciente após a revisão dos exames e das sugestões referenciadas. "
            "Confirme dose, via e frequência com a prescrição ou embalagem."
        )
        self.frame_medicamentos = ctk.CTkFrame(sec_medicamentos, fg_color="transparent")
        self.frame_medicamentos.pack(fill="x")
        self.medicamentos = []
        ctk.CTkButton(
            sec_medicamentos, text="＋ Adicionar medicamento",
            command=self._novo_medicamento,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER
        ).pack(anchor="w", padx=5, pady=6)

    def _montar_anexos_paciente(self, master):
        sec = self._secao(
            master, "Fotos e arquivos do paciente",
            "Anexe fotos, laudos e documentos relacionados aos exames. Os arquivos permanecem no cadastro do paciente "
            "e também ficam disponíveis na aba Exames e Arquivos do perfil, usando o armazenamento já existente."
        )
        topo = ctk.CTkFrame(sec, fg_color="transparent")
        topo.pack(fill="x", padx=4, pady=(2, 6))
        self.btn_anexar_arquivo = ctk.CTkButton(
            topo, text="＋ Anexar fotos / arquivos",
            command=self._anexar_arquivos_paciente,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
            width=190
        )
        self.btn_anexar_arquivo.pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            topo, text="Atualizar lista", command=self._atualizar_anexos_paciente,
            fg_color=tema.SUAVE, hover_color=tema.SUAVE, width=115
        ).pack(side="left")
        self.frame_anexos_paciente = ctk.CTkFrame(sec, fg_color="transparent")
        self.frame_anexos_paciente.pack(fill="x", padx=4, pady=3)
        self._atualizar_anexos_paciente()

    def _atualizar_anexos_paciente(self):
        if not hasattr(self, "frame_anexos_paciente"):
            return
        for widget in self.frame_anexos_paciente.winfo_children():
            widget.destroy()
        if not self.id_paciente:
            if hasattr(self, "btn_anexar_arquivo"):
                self.btn_anexar_arquivo.configure(state="disabled")
            ctk.CTkLabel(
                self.frame_anexos_paciente,
                text="Selecione um paciente cadastrado na etapa 1 para anexar ou consultar arquivos.",
                text_color=tema.LARANJA_TEXTO, anchor="w", justify="left"
            ).pack(fill="x", padx=8, pady=6)
            return
        if hasattr(self, "btn_anexar_arquivo"):
            self.btn_anexar_arquivo.configure(state="normal")
        try:
            anexos = ap.listar_anexos(self.db, self.id_paciente)
        except (sqlite3.Error, OSError, ValueError) as exc:
            ctk.CTkLabel(
                self.frame_anexos_paciente,
                text=f"Não foi possível consultar os arquivos do paciente: {exc}",
                text_color=tema.ERRO, anchor="w"
            ).pack(fill="x", padx=8, pady=6)
            return
        if not anexos:
            ctk.CTkLabel(
                self.frame_anexos_paciente, text="Nenhuma foto ou arquivo anexado a este paciente.",
                text_color=tema.SUAVE, anchor="w"
            ).pack(fill="x", padx=8, pady=6)
            return
        for anexo in anexos:
            card = ctk.CTkFrame(
                self.frame_anexos_paciente, fg_color=tema.FUNDO,
                corner_radius=8, border_width=1, border_color=tema.BORDA
            )
            card.pack(fill="x", padx=3, pady=3)
            caminho = ap.resolver_caminho_anexo(
                anexo, self.id_paciente, self.base_dir
            )
            nome = str(anexo.get("nome_arquivo") or "Arquivo sem nome")
            data = str(anexo.get("data_upload") or "Data não informada")
            ctk.CTkLabel(
                card, text=f"{nome}  ·  {data}",
                text_color=tema.TEXTO if caminho else tema.LARANJA,
                anchor="w", justify="left"
            ).pack(side="left", fill="x", expand=True, padx=10, pady=7)
            ctk.CTkButton(
                card, text="Abrir", width=72,
                command=lambda item=dict(anexo), destino=caminho: self._abrir_anexo_paciente(item, destino),
                state="normal" if caminho else "disabled",
                fg_color=tema.VERDE if caminho else tema.SUAVE,
                hover_color=tema.VERDE_HOVER if caminho else tema.SUAVE
            ).pack(side="right", padx=8, pady=5)
            ctk.CTkButton(
                card, text="Desvincular", width=96,
                command=lambda item=dict(anexo): self._desvincular_anexo_paciente(item),
                fg_color=tema.ERRO, hover_color=tema.ERRO,
            ).pack(side="right", padx=4, pady=5)

    def _anexar_arquivos_paciente(self):
        if not self.id_paciente:
            messagebox.showwarning(
                "Anexos do paciente",
                "Selecione um paciente cadastrado na etapa 1 antes de anexar arquivos.",
                parent=self.app
            )
            return
        caminhos = filedialog.askopenfilenames(
            parent=self.app, title="Selecione fotos, exames e documentos",
            filetypes=[
                ("Documentos e imagens", "*.pdf *.png *.jpg *.jpeg *.webp *.doc *.docx *.xls *.xlsx *.txt *.rtf *.ppt *.pptx"),
                ("Imagens", "*.png *.jpg *.jpeg *.webp"),
                ("PDF", "*.pdf"),
                ("Documentos Office", "*.doc *.docx *.xls *.xlsx *.ppt *.pptx"),
                ("Todos os arquivos", "*.*"),
            ]
        )
        if not caminhos:
            return
        try:
            adicionados = ap.anexar_arquivos(
                self.db, self.id_paciente, caminhos, self.base_dir
            )
            self._atualizar_anexos_paciente()
            messagebox.showinfo(
                "Anexos do paciente",
                f"{len(adicionados)} arquivo(s) anexado(s) ao cadastro do paciente.",
                parent=self.app
            )
        except Exception as exc:
            messagebox.showerror(
                "Anexos do paciente",
                f"Não foi possível anexar os arquivos.\n\n{exc}",
                parent=self.app
            )

    def _desvincular_anexo_paciente(self, anexo):
        if not self.id_paciente:
            messagebox.showwarning(
                "Anexos do paciente",
                "Selecione um paciente cadastrado antes de desvincular arquivos.",
                parent=self.app
            )
            return
        nome = str(anexo.get("nome_arquivo") or "arquivo selecionado")
        confirma = messagebox.askyesno(
            "Desvincular anexo",
            f'Deseja desvincular "{nome}" deste paciente?\n\n'
            "O arquivo será removido da lista do paciente e também da aba "
            "Exames e Arquivos do perfil. A cópia interna será apagada somente "
            "quando estiver na pasta gerenciada deste paciente e não houver "
            "outro vínculo. O arquivo original selecionado no computador não será alterado.",
            parent=self.app
        )
        if not confirma:
            return
        try:
            resultado = ap.desvincular_anexo(
                self.db, self.id_paciente, anexo.get("id_arquivo"), self.base_dir
            )
            if not resultado.get("desvinculado"):
                messagebox.showwarning(
                    "Desvincular anexo",
                    "Este anexo já não está vinculado ao paciente.",
                    parent=self.app
                )
                self._atualizar_anexos_paciente()
                return
            self._atualizar_anexos_paciente()
            detalhe = (
                "A cópia interna também foi excluída."
                if resultado.get("arquivo_excluido")
                else "O vínculo foi removido; o arquivo físico foi preservado."
            )
            messagebox.showinfo(
                "Anexo desvinculado",
                f'"{nome}" foi removido do cadastro do paciente.\n{detalhe}',
                parent=self.app
            )
        except Exception as exc:
            messagebox.showerror(
                "Desvincular anexo",
                f"Não foi possível remover o vínculo do arquivo.\n\n{exc}",
                parent=self.app
            )

    def _abrir_anexo_paciente(self, anexo, caminho=None):
        destino = caminho or ap.resolver_caminho_anexo(
            anexo, self.id_paciente, self.base_dir
        )
        if not destino:
            messagebox.showerror(
                "Anexos do paciente",
                f'O arquivo "{anexo.get("nome_arquivo") or "selecionado"}" não foi encontrado.',
                parent=self.app
            )
            return
        try:
            ap.abrir_anexo(destino)
        except Exception as exc:
            messagebox.showerror("Abrir anexo", str(exc), parent=self.app)

    def _novo_medicamento(self, dados=None):
        dados = dados or {}
        card = ctk.CTkFrame(self.frame_medicamentos, fg_color=tema.FUNDO, corner_radius=8)
        card.pack(fill="x", padx=4, pady=4)
        grade = ctk.CTkFrame(card, fg_color="transparent")
        grade.pack(fill="x", padx=5, pady=5)
        campos = {}
        for idx, (key, label, width) in enumerate((
            ("nome", "Medicamento", 220), ("dose", "Dose", 110),
            ("via", "Via", 95), ("frequencia", "Frequência/horário", 170),
            ("indicacao", "Indicação", 170),
        )):
            bloco, entry = self._campo(grade, label, "", width, dados.get(key, ""))
            bloco.grid(row=0, column=idx, sticky="ew", padx=3, pady=2)
            campos[key] = entry
        botoes = ctk.CTkFrame(card, fg_color="transparent")
        botoes.pack(fill="x", padx=6, pady=(0, 5))
        ctk.CTkButton(
            botoes, text="Remover medicamento", width=145, height=25,
            fg_color=tema.LARANJA, hover_color=tema.LARANJA_TEXTO,
            command=lambda c=card: self._remover_medicamento(c)
        ).pack(side="right")
        self.medicamentos.append({"card": card, "campos": campos})

    def _remover_medicamento(self, card):
        card.destroy()
        self.medicamentos[:] = [x for x in self.medicamentos if x["card"] is not card]

    def _adicionar_exame(self):
        card = ctk.CTkFrame(self.lista_exames, fg_color=tema.FUNDO, corner_radius=8)
        card.pack(fill="x", padx=4, pady=5)
        grade = ctk.CTkFrame(card, fg_color="transparent")
        grade.pack(fill="x", padx=6, pady=5)
        linha = {}
        for idx, (key, label, width) in enumerate((
            ("nome", "Exame", 220), ("valor", "Resultado", 105), ("unidade", "Unidade", 80),
            ("minimo", "Limite inferior", 105), ("maximo", "Limite superior", 105),
        )):
            bloco, entry = self._campo(grade, label, "", width)
            bloco.grid(row=0, column=idx, sticky="ew", padx=3, pady=2)
            linha[key] = entry
        status = ctk.CTkLabel(card, text="Sem intervalo de referência",
                              text_color=tema.SUAVE, font=tema.fonte(10, "bold"))
        status.pack(anchor="w", padx=10, pady=(0, 2))
        grade2 = ctk.CTkFrame(card, fg_color="transparent")
        grade2.pack(fill="x", padx=6, pady=(0, 6))
        for idx, (key, label, width) in enumerate((
            ("referencia", "Referência descrita no laudo", 250),
            ("fonte", "Fonte / referência bibliográfica", 320),
            ("implicacoes", "Possíveis implicações / observações", 440),
        )):
            bloco, entry = self._campo(grade2, label, "", width)
            bloco.grid(row=0, column=idx, sticky="ew", padx=3, pady=2)
            linha[key] = entry
        linha["status"] = status
        linha["card"] = card
        self.exam_rows.append(linha)
        for key in ("valor", "minimo", "maximo"):
            linha[key].bind("<KeyRelease>", lambda _e, row=linha: self._classificar_linha_exame(row), add="+")
            linha[key].bind("<FocusOut>", lambda _e, row=linha: self._sugerir_implicacao_linha_exame(row), add="+")
        linha["nome"].bind("<FocusOut>", lambda _e, row=linha: self._sugerir_implicacao_linha_exame(row), add="+")
        remover = ctk.CTkButton(
            card, text="Remover exame", width=105, height=25,
            fg_color=tema.LARANJA, hover_color=tema.LARANJA,
            command=lambda row=linha: self._remover_exame(row)
        )
        remover.pack(anchor="e", padx=8, pady=(0, 6))

    def _classificar_linha_exame(self, linha):
        resultado = fd.classificar_exame(
            linha["valor"].get(), linha["minimo"].get(), linha["maximo"].get()
        )
        cor = tema.SUAVE
        if resultado.startswith("Abaixo"):
            cor = tema.LARANJA
        elif resultado.startswith("Acima"):
            cor = tema.LARANJA
        elif resultado.startswith("Dentro"):
            cor = tema.VERDE
        linha["status"].configure(text=resultado, text_color=cor)

    def _sugerir_implicacao_linha_exame(self, linha):
        """Sugere observação e referência apenas para analitos cobertos por fonte cadastrada."""
        sugestao = fd.sugestao_implicacao_exame(
            linha["nome"].get(), linha["status"].cget("text")
        )
        if not sugestao:
            return
        if not linha["implicacoes"].get().strip():
            linha["implicacoes"].insert(0, sugestao["implicacoes"])
        if not linha["fonte"].get().strip():
            linha["fonte"].insert(0, sugestao["fonte"])

    def _remover_exame(self, linha):
        linha["card"].destroy()
        if linha in self.exam_rows:
            self.exam_rows.remove(linha)

    def _montar_metas(self, master):
        sec = self._secao(
            master, "Metas nutricionais",
            "O sistema pode calcular estimativas a partir dos dados preenchidos. Confira a indicação, a equação e os valores "
            "antes de utilizá-los; todos os resultados permanecem editáveis pelo profissional."
        )
        controles = ctk.CTkFrame(sec, fg_color=tema.FUNDO, corner_radius=8)
        controles.pack(fill="x", padx=5, pady=4)
        self.var_meta_energia_auto = tk.BooleanVar(value=False)
        self.var_meta_proteina_auto = tk.BooleanVar(value=False)
        linha_checks = ctk.CTkFrame(controles, fg_color="transparent")
        linha_checks.pack(fill="x", padx=6, pady=(5, 2))
        ctk.CTkCheckBox(
            linha_checks, text="Calcular energia automaticamente",
            variable=self.var_meta_energia_auto,
            command=self._atualizar_metas_automaticas,
            text_color=tema.TEXTO,
        ).pack(anchor="w", padx=4, pady=3)
        ctk.CTkCheckBox(
            linha_checks, text="Calcular proteína por g/kg",
            variable=self.var_meta_proteina_auto,
            command=self._atualizar_metas_automaticas,
            text_color=tema.TEXTO,
        ).pack(anchor="w", padx=4, pady=3)
        grade_controles = ctk.CTkFrame(controles, fg_color="transparent")
        grade_controles.pack(fill="x", padx=4, pady=2)
        blocos_controles = []
        bloco, self.cb_metodo_energia = self._campo(
            grade_controles, "Método energético", "Selecione o método", 250
        )
        self.cb_metodo_energia.destroy()
        self.cb_metodo_energia = ctk.CTkComboBox(
            bloco, values=["DRI 2023 (ciclo de vida)", "Fórmula de bolso", "Manual"],
            state="readonly", width=250, fg_color=tema.BRANCO,
            command=lambda _v: self._atualizar_metas_automaticas(),
        )
        self.cb_metodo_energia.set("DRI 2023 (ciclo de vida)")
        self.cb_metodo_energia.pack(fill="x")
        blocos_controles.append(bloco)
        bloco, self.cb_naf_meta = self._campo(grade_controles, "NAF (Nível de Atividade Física)", "", 220)
        self.cb_naf_meta.destroy()
        self.cb_naf_meta = ctk.CTkComboBox(
            bloco, values=["Inativo", "Pouco ativo", "Ativo", "Muito ativo"],
            state="readonly", width=180, fg_color=tema.BRANCO,
            command=lambda _v: self._atualizar_metas_automaticas(),
        )
        self.cb_naf_meta.set("Inativo")
        self.cb_naf_meta.pack(fill="x")
        blocos_controles.append(bloco)

        self.frame_dri_reprodutivo = ctk.CTkFrame(
            controles, fg_color=tema.FUNDO, corner_radius=8,
        )
        ctk.CTkLabel(
            self.frame_dri_reprodutivo,
            text="DRI 2023 — condição reprodutiva (somente quando aplicável)",
            font=tema.fonte(10, "bold"), text_color=tema.VERDE_ESC,
        ).pack(anchor="w", padx=8, pady=(6, 2))
        linha_dri_condicao = ctk.CTkFrame(
            self.frame_dri_reprodutivo, fg_color="transparent"
        )
        linha_dri_condicao.pack(fill="x", padx=6, pady=(0, 4))
        ctk.CTkLabel(
            linha_dri_condicao, text="Condição", text_color=tema.TEXTO,
            font=tema.fonte(10, "bold"),
        ).pack(side="left", padx=(2, 6))
        self.cb_dri_condicao = ctk.CTkComboBox(
            linha_dri_condicao,
            values=["Não se aplica", "Gestante", "Lactante"],
            state="readonly", width=210, fg_color=tema.BRANCO,
            border_color=tema.BORDA,
            command=lambda _v: self._atualizar_metas_automaticas(),
        )
        self.cb_dri_condicao.set("Não se aplica")
        self.cb_dri_condicao.pack(side="left", padx=3)

        self.frame_dri_gestacao = ctk.CTkFrame(
            self.frame_dri_reprodutivo, fg_color="transparent"
        )
        bloco, self.e_dri_semanas = self._campo(
            self.frame_dri_gestacao, "Semanas de gestação", "Ex.: 24", 190
        )
        self.e_dri_semanas.bind(
            "<KeyRelease>", self._atualizar_metas_automaticas, add="+"
        )
        bloco.pack(side="left", padx=4, pady=3)
        bloco, campo_temp = self._campo(
            self.frame_dri_gestacao, "IMC pré-gestacional", "", 220
        )
        campo_temp.destroy()
        self.cb_dri_imc_pre = ctk.CTkComboBox(
            bloco,
            values=["Selecione", "Baixo peso", "Eutrofia", "Sobrepeso", "Obesidade"],
            state="readonly", width=220, fg_color=tema.BRANCO,
            border_color=tema.BORDA,
            command=lambda _v: self._atualizar_metas_automaticas(),
        )
        self.cb_dri_imc_pre.set("Selecione")
        self.cb_dri_imc_pre.pack(fill="x")
        bloco.pack(side="left", padx=4, pady=3)

        self.frame_dri_lactacao = ctk.CTkFrame(
            self.frame_dri_reprodutivo, fg_color="transparent"
        )
        bloco, self.e_dri_meses_posparto = self._campo(
            self.frame_dri_lactacao, "Meses pós-parto", "0 a 12", 170
        )
        self.e_dri_meses_posparto.bind(
            "<KeyRelease>", self._atualizar_metas_automaticas, add="+"
        )
        bloco.pack(side="left", padx=4, pady=3)
        bloco, campo_temp = self._campo(
            self.frame_dri_lactacao, "Padrão de amamentação", "", 220
        )
        campo_temp.destroy()
        self.cb_dri_amamentacao = ctk.CTkComboBox(
            bloco, values=["Exclusiva", "Parcial"], state="readonly",
            width=220, fg_color=tema.BRANCO, border_color=tema.BORDA,
            command=lambda _v: self._atualizar_metas_automaticas(),
        )
        self.cb_dri_amamentacao.set("Exclusiva")
        self.cb_dri_amamentacao.pack(fill="x")
        bloco.pack(side="left", padx=4, pady=3)
        self.lbl_dri_reprodutiva = ctk.CTkLabel(
            self.frame_dri_reprodutivo,
            text=(
                "Para homens, esta condição é automaticamente definida como “Não se aplica”. "
                "Gestação e lactação só aparecem para mulheres adultas; a equação não é extrapolada para menores de 19 anos."
            ),
            text_color=tema.SUAVE, font=tema.fonte(9), wraplength=850,
            justify="left", anchor="w",
        )
        self.lbl_dri_reprodutiva.pack(fill="x", padx=8, pady=(1, 6))

        bloco, self.cb_fator_kcal_kg = self._campo(grade_controles, "Fator de bolso (kcal/kg)", "", 180)
        self.cb_fator_kcal_kg.destroy()
        self.cb_fator_kcal_kg = ctk.CTkComboBox(
            bloco, values=["25", "30", "35"], width=180,
            fg_color=tema.BRANCO,
            command=lambda _v: self._atualizar_metas_automaticas(),
        )
        self.cb_fator_kcal_kg.set("25")
        self.cb_fator_kcal_kg.pack(fill="x")
        blocos_controles.append(bloco)
        bloco, self.cb_fator_proteina = self._campo(grade_controles, "Proteína (g/kg)", "", 180)
        self.cb_fator_proteina.destroy()
        self.cb_fator_proteina = ctk.CTkComboBox(
            bloco, values=["0,8", "1,0", "1,2", "1,5", "2,0"],
            width=180, fg_color=tema.BRANCO,
            command=lambda _v: self._atualizar_metas_automaticas(),
        )
        self.cb_fator_proteina.set("1,0")
        self.cb_fator_proteina.pack(fill="x")
        blocos_controles.append(bloco)
        self._aplicar_grade_responsiva(
            grade_controles, blocos_controles, 4, largura_minima=240
        )
        self.lbl_metas_calculo = ctk.CTkLabel(
            controles,
            text="Os cálculos só são executados quando a respectiva caixa está marcada.",
            text_color=tema.SUAVE, font=tema.fonte(9), anchor="w", justify="left",
        )
        self.lbl_metas_calculo.pack(fill="x", padx=8, pady=(0, 6))
        ctk.CTkLabel(
            controles,
            text=(
                "A DRI 2023 é aplicada somente nas faixas e condições cobertas pelas equações disponíveis. "
                "Gestação e lactação exigem os dados adicionais indicados; outras fases/condições devem ser individualizadas."
            ),
            text_color=tema.SUAVE, font=tema.fonte(9), anchor="w", justify="left",
        ).pack(fill="x", padx=8, pady=(0, 6))

        grade = ctk.CTkFrame(sec, fg_color="transparent")
        grade.pack(fill="x")
        self.meta_entries = {}
        campos = (
            ("energia_kcal_dia", "Energia (kcal/dia)"),
            ("proteina_g_dia", "Proteínas (g/dia)"),
            ("carboidrato_g_dia", "Carboidratos (g/dia)"),
            ("lipidios_g_dia", "Lipídios (g/dia)"),
            ("fibras_g_dia", "Fibras (g/dia)"),
            ("agua_ml_dia", "Água (mL/dia)"),
            ("sodio_mg_dia", "Sódio (mg/dia)"),
        )
        blocos_metas = []
        for key, label in campos:
            bloco, entry = self._campo(grade, label, "", 210)
            blocos_metas.append(bloco)
            self.meta_entries[key] = entry
        self._aplicar_grade_responsiva(
            grade, blocos_metas, 4, largura_minima=235
        )
        bloco, self.t_meta_observacoes = self._texto(
            sec, "Observações e justificativa das metas", 3, 900
        )
        bloco.pack(fill="x", padx=5, pady=4)

        self.var_aplicar_distribuicao_macros = tk.BooleanVar(value=False)
        barra_macros = ctk.CTkFrame(sec, fg_color=tema.FUNDO, corner_radius=8)
        barra_macros.pack(fill="x", padx=5, pady=(4, 1))
        ctk.CTkCheckBox(
            barra_macros, text="Calcular macronutrientes por distribuição energética",
            variable=self.var_aplicar_distribuicao_macros,
            command=self._aplicar_distribuicao_macros,
            text_color=tema.TEXTO,
        ).pack(anchor="w", padx=8, pady=(6, 2))
        self.cb_distribuicao_macros = ctk.CTkComboBox(
            barra_macros,
            values=[
                "Personalizada", "50% carboidratos / 20% proteínas / 30% lipídios",
                "55% carboidratos / 15% proteínas / 30% lipídios",
                "45% carboidratos / 25% proteínas / 30% lipídios",
            ],
            state="readonly", width=300, fg_color=tema.BRANCO,
            command=lambda _v: self._aplicar_distribuicao_macros(),
        )
        self.cb_distribuicao_macros.set("Personalizada")
        self.cb_distribuicao_macros.pack(fill="x", padx=8, pady=(2, 6))
        self.meta_entries["energia_kcal_dia"].bind(
            "<KeyRelease>", self._aplicar_distribuicao_macros, add="+"
        )

    def _atualizar_visibilidade_dri_ciclo_vida(self):
        if not hasattr(self, "frame_dri_reprodutivo"):
            return
        metodo = self.cb_metodo_energia.get()
        sexo = self._sexo_antropometrico()
        idade, _meses = self._idade_completa_e_meses()
        aplicavel = (
            metodo == "DRI 2023 (ciclo de vida)"
            and sexo == "M"
            and idade is not None
            and idade >= 19
        )
        if not aplicavel:
            self.frame_dri_reprodutivo.pack_forget()
            if sexo == "H":
                self.cb_dri_condicao.set("Não se aplica")
            return
        self.frame_dri_reprodutivo.pack(fill="x", padx=5, pady=(0, 6))
        condicao = self.cb_dri_condicao.get()
        self.frame_dri_gestacao.pack_forget()
        self.frame_dri_lactacao.pack_forget()
        if condicao == "Gestante":
            self.frame_dri_gestacao.pack(fill="x", padx=6, pady=2)
        elif condicao == "Lactante":
            self.frame_dri_lactacao.pack(fill="x", padx=6, pady=2)

    def _atualizar_metas_automaticas(self, _evento=None):
        """Calcula DRI 2023 do ciclo de vida ou fórmula de bolso sem sobrescrever entrada manual desmarcada."""
        if not hasattr(self, "meta_entries"):
            return
        self._atualizar_visibilidade_dri_ciclo_vida()
        avisos = []
        peso = getattr(self, "_peso_considerado_calculo", None)
        if peso is None and hasattr(self, "antropometria"):
            peso = nc.parse_num(self.antropometria["peso_kg"].get())
        idade, meses_extra = self._idade_completa_e_meses()
        sexo = self._sexo_antropometrico()
        altura = getattr(self, "_altura_considerada_cm", None)
        if altura is None and hasattr(self, "antropometria"):
            altura = nc.parse_num(self.antropometria["altura_cm"].get())

        if self.var_meta_energia_auto.get():
            metodo = self.cb_metodo_energia.get()
            try:
                if metodo == "DRI 2023 (ciclo de vida)":
                    if idade is None:
                        raise amb.ErroAmbulatorial("Informe a idade ou a data de nascimento.")
                    if sexo is None:
                        raise amb.ErroAmbulatorial("Informe o sexo registrado compatível com a equação DRI 2023.")
                    if peso is None or altura is None:
                        raise amb.ErroAmbulatorial(
                            "Informe ou estime peso e altura antes de calcular a DRI 2023."
                        )
                    naf = {
                        "Inativo": "inativo", "Pouco ativo": "pouco_ativo",
                        "Ativo": "ativo", "Muito ativo": "muito_ativo",
                    }.get(self.cb_naf_meta.get(), "inativo")
                    condicao = "nao_se_aplica"
                    if sexo == "M":
                        condicao = {
                            "Não se aplica": "nao_se_aplica",
                            "Gestante": "gestante",
                            "Lactante": "lactante",
                        }.get(self.cb_dri_condicao.get(), "nao_se_aplica")
                    semanas_gestacao = self.e_dri_semanas.get().strip()
                    semanas = nc.parse_num(semanas_gestacao)
                    if (
                        condicao == "gestante"
                        and semanas is not None
                        and semanas > 13
                        and self.cb_dri_imc_pre.get() == "Selecione"
                    ):
                        raise amb.ErroAmbulatorial(
                            "Informe a classificação do IMC pré-gestacional para calcular a DRI a partir da 14ª semana."
                        )
                    resultado = amb.calcular_dri_2023_ciclo_vida(
                        idade + (meses_extra or 0) / 12.0,
                        sexo, peso, altura, naf,
                        condicao_reprodutiva=condicao,
                        semanas_gestacao=semanas_gestacao,
                        imc_pre_gestacional=self.cb_dri_imc_pre.get(),
                        meses_posparto=self.e_dri_meses_posparto.get(),
                        tipo_amamentacao={
                            "Exclusiva": "exclusiva", "Parcial": "parcial"
                        }.get(self.cb_dri_amamentacao.get()),
                    )
                elif metodo == "Fórmula de bolso":
                    fator = nc.parse_num(self.cb_fator_kcal_kg.get())
                    resultado = amb.calcular_formula_bolso(peso, fator)
                else:
                    resultado = None
                if resultado is not None:
                    self.meta_entries["energia_kcal_dia"].delete(0, "end")
                    self.meta_entries["energia_kcal_dia"].insert(0, f"{resultado:.0f}")
                    avisos.append(f"Energia estimada: {resultado:.0f} kcal/dia.")
            except (amb.ErroAmbulatorial, TypeError, ValueError) as exc:
                avisos.append(str(exc))
        if self.var_meta_proteina_auto.get():
            try:
                fator = nc.parse_num(self.cb_fator_proteina.get())
                resultado = amb.calcular_necessidade_proteica(peso, fator)
                self.meta_entries["proteina_g_dia"].delete(0, "end")
                self.meta_entries["proteina_g_dia"].insert(0, f"{resultado:.1f}")
                avisos.append(
                    f"Proteína estimada: {resultado:.1f} g/dia ({fator:g} g/kg)."
                )
            except (amb.ErroAmbulatorial, TypeError, ValueError) as exc:
                avisos.append(str(exc))
        if not avisos:
            avisos.append(
                "Estimativas desativadas; os campos continuam livres para preenchimento manual."
            )
        self.lbl_metas_calculo.configure(text=" ".join(avisos))
        if self.var_aplicar_distribuicao_macros.get():
            self._aplicar_distribuicao_macros()
        if hasattr(self, "lbl_resumo_dieta"):
            self._atualizar_resumo_dieta_proposta()

    def _aplicar_distribuicao_macros(self, _evento=None):
        if not hasattr(self, "meta_entries") or not self.var_aplicar_distribuicao_macros.get():
            return
        distribuicao = self.cb_distribuicao_macros.get()
        mapa = {
            "50% carboidratos / 20% proteínas / 30% lipídios": (50, 20, 30),
            "55% carboidratos / 15% proteínas / 30% lipídios": (55, 15, 30),
            "45% carboidratos / 25% proteínas / 30% lipídios": (45, 25, 30),
        }
        if distribuicao not in mapa:
            self.lbl_metas_calculo.configure(
                text="Distribuição personalizada: informe diretamente os gramas de cada macronutriente."
            )
            return
        kcal = nc.parse_num(self.meta_entries["energia_kcal_dia"].get())
        if kcal is None or kcal <= 0:
            self.lbl_metas_calculo.configure(
                text="Informe ou calcule primeiro a energia diária para aplicar a distribuição de macros."
            )
            return
        carbo_pct, proteina_pct, lip_pct = mapa[distribuicao]
        carbo = kcal * carbo_pct / 100 / 4
        proteina = kcal * proteina_pct / 100 / 4
        lipidios = kcal * lip_pct / 100 / 9
        self.var_meta_proteina_auto.set(False)
        for chave, valor in (
            ("carboidrato_g_dia", carbo),
            ("proteina_g_dia", proteina),
            ("lipidios_g_dia", lipidios),
        ):
            self.meta_entries[chave].delete(0, "end")
            self.meta_entries[chave].insert(0, f"{valor:.1f}")
        self.lbl_metas_calculo.configure(
            text=(
                f"Distribuição aplicada sobre {kcal:.0f} kcal/dia: "
                f"{carbo_pct}% de carboidratos, {proteina_pct}% de proteínas "
                f"e {lip_pct}% de lipídios. Os três valores permanecem editáveis."
            )
        )

    def _montar_recordatorio(self, master):
        sec = self._secao(
            master, "Recordatório alimentar de 24 horas",
            "Marque as refeições realizadas, registre o horário e descreva as preparações consumidas."
        )
        self.frame_recordatorio = ctk.CTkFrame(sec, fg_color="transparent")
        self.frame_recordatorio.pack(fill="x")
        self.meals = []
        for nome in self.REFEICOES_PADRAO:
            self._nova_refeicao(nome, False)
        ctk.CTkButton(
            sec, text="＋ Adicionar refeição (ex.: segundo lanche)",
            command=self._adicionar_refeicao_extra,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER
        ).pack(anchor="w", padx=5, pady=8)

    def _nova_refeicao(self, nome, extra=False):
        card = ctk.CTkFrame(self.frame_recordatorio, fg_color=tema.BRANCO,
                            border_width=1, border_color=tema.BORDA, corner_radius=9)
        card.pack(fill="x", padx=4, pady=4)
        topo = ctk.CTkFrame(card, fg_color="transparent")
        topo.pack(fill="x", padx=8, pady=(6, 2))
        habilitada = tk.BooleanVar(value=bool(extra))
        ctk.CTkCheckBox(
            topo, text=nome, variable=habilitada, text_color=tema.VERDE_ESC,
            font=tema.fonte(11, "bold"),
            command=self._ao_alterar_refeicao
        ).pack(side="left")
        hora = tk.StringVar(value="")
        ctk.CTkLabel(topo, text="Horário", text_color=tema.TEXTO,
                     font=tema.fonte(10, "bold")).pack(side="left", padx=(20, 5))
        horario = ctk.CTkEntry(topo, width=110, placeholder_text="HH:MM",
                               textvariable=hora, fg_color=tema.BRANCO)
        horario.pack(side="left")
        bloco, recordatorio = self._texto(card, "Preparações consumidas", 2, 900)
        bloco.pack(fill="x", padx=8, pady=(2, 6))
        item = {
            "nome": nome, "extra": extra, "habilitada": habilitada,
            "hora": hora, "widget_horario": horario, "card": card,
            "recordatorio_widget": recordatorio, "recordatorio": "",
            "slot_vars": [tk.StringVar(value=""), tk.StringVar(value=""), tk.StringVar(value="")],
            "dose_vars": [tk.StringVar(value="1"), tk.StringVar(value="1"), tk.StringVar(value="1")],
        }
        horario.bind("<FocusOut>", lambda _e: self._ordenar_refeicoes_por_horario(), add="+")
        self.meals.append(item)
        return item

    def _adicionar_refeicao_extra(self):
        numero = 1 + sum(1 for x in self.meals if x.get("extra"))
        self._nova_refeicao(f"Refeição adicional {numero}", True)
        self._render_refeicoes_dieta()
        self.tabs.set("5 · Recordatório 24 h")

    def _ordenar_refeicoes_por_horario(self):
        """Insere horários adicionais na sequência cronológica; a etapa 6 ainda permite ajuste manual."""
        def minutos(item):
            texto = item["hora"].get().strip()
            try:
                hora, minuto = map(int, texto.split(":"))
                if 0 <= hora <= 23 and 0 <= minuto <= 59:
                    return hora * 60 + minuto
            except (TypeError, ValueError):
                pass
            return 24 * 60 + 1

        self.meals = [
            item for _indice, item in sorted(
                enumerate(self.meals), key=lambda par: (minutos(par[1]), par[0])
            )
        ]
        # Reordena também os cartões do recordatório, sem recriar campos nem perder os textos.
        if hasattr(self, "frame_recordatorio"):
            for item in self.meals:
                item["card"].pack_forget()
            for item in self.meals:
                item["card"].pack(fill="x", padx=4, pady=4)
        if hasattr(self, "frame_refeicoes_dieta"):
            self._render_refeicoes_dieta()

    def _capturar_recordatorios(self):
        for item in self.meals:
            try:
                item["recordatorio"] = item["recordatorio_widget"].get("1.0", "end-1c").strip()
            except tk.TclError:
                pass

    def _montar_dieta(self, master):
        sec = self._secao(
            master, "Montagem da dieta proposta",
            "Organize a sequência das refeições e selecione uma preparação principal e até duas substituições por refeição. "
            "A comparação de macros é exibida para apoiar a conferência profissional."
        )
        barra = ctk.CTkFrame(sec, fg_color="transparent")
        barra.pack(fill="x")
        ctk.CTkButton(
            barra, text="＋ Criar nova ficha técnica clínica",
            command=self._abrir_editor_preparacao,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER
        ).pack(side="left", padx=4, pady=4)
        ctk.CTkButton(
            barra, text="Atualizar preparações", command=self._atualizar_catalogo_preparacoes,
            fg_color=tema.SUAVE, hover_color=tema.SUAVE
        ).pack(side="left", padx=4, pady=4)
        self.lbl_catalogo = ctk.CTkLabel(sec, text="", text_color=tema.SUAVE,
                                         font=tema.fonte(10), anchor="w")
        self.lbl_catalogo.pack(fill="x", padx=5, pady=3)
        quadro_resumo_dieta = ctk.CTkFrame(
            sec, fg_color=tema.BRANCO, border_width=1,
            border_color=tema.BORDA, corner_radius=9,
        )
        quadro_resumo_dieta.pack(fill="x", padx=5, pady=(3, 7))
        ctk.CTkLabel(
            quadro_resumo_dieta, text="Resumo nutricional do plano diário",
            text_color=tema.VERDE_ESC, font=tema.fonte(11, "bold"),
        ).pack(anchor="w", padx=9, pady=(6, 1))
        self.lbl_resumo_dieta = ctk.CTkLabel(
            quadro_resumo_dieta,
            text="Marque as refeições e selecione as preparações principais para calcular o total.",
            text_color=tema.SUAVE, font=tema.fonte(10), anchor="w",
            justify="left", wraplength=900,
        )
        self.lbl_resumo_dieta.pack(fill="x", padx=9, pady=(1, 7))
        self.frame_refeicoes_dieta = ctk.CTkFrame(sec, fg_color="transparent")
        self.frame_refeicoes_dieta.pack(fill="x")
        self._render_refeicoes_dieta()

    def _atualizar_catalogo_preparacoes(self):
        try:
            # Snapshots pertencentes a uma ficha aberta não podem desaparecer ao
            # atualizar o catálogo, nem ser substituídos por versões atuais.
            snapshots = {
                label: meta for label, meta in getattr(self, "preparacoes", {}).items()
                if meta.get("snapshot")
            }
            itens = fd.listar_preparacoes(self.db)
            self.preparacoes = {}
            valores = []
            for item in itens:
                origem = "GA" if item["origem"] == "gestao_alimentar" else "Clínica"
                label = f'[{origem}] {item["nome"]} · {item["id"]}'
                valores.append(label)
                self.preparacoes[label] = item
            for label, meta in snapshots.items():
                if label not in self.preparacoes:
                    self.preparacoes[label] = meta
                    valores.append(label)
            if getattr(self, "lbl_catalogo", None) is not None:
                self.lbl_catalogo.configure(
                    text=f"{len(valores)} preparação(ões) disponíveis, incluindo snapshots da ficha aberta."
                )
            if hasattr(self, "frame_refeicoes_dieta"):
                self._render_refeicoes_dieta()
        except Exception as exc:
            if getattr(self, "lbl_catalogo", None) is not None:
                self.lbl_catalogo.configure(text=f"Não foi possível carregar as preparações: {exc}")

    def _ao_alterar_refeicao(self):
        """Atualiza a etapa de prescrição quando uma refeição é marcada/desmarcada."""
        self._render_refeicoes_dieta()

    def _render_refeicoes_dieta(self):
        if not hasattr(self, "frame_refeicoes_dieta"):
            return
        for widget in self.frame_refeicoes_dieta.winfo_children():
            widget.destroy()
        refeicoes_ativas = [
            item for item in self.meals if item["habilitada"].get()
        ]
        if not refeicoes_ativas:
            ctk.CTkLabel(
                self.frame_refeicoes_dieta,
                text="Marque as refeições realizadas na etapa 5 para montar a dieta.",
                text_color=tema.SUAVE
            ).pack(anchor="w", padx=8, pady=8)
            self._atualizar_resumo_dieta_proposta()
            return
        for indice, refeicao in enumerate(refeicoes_ativas):
            if not refeicao.get("slot_vars"):
                refeicao["slot_vars"] = [tk.StringVar(value=""), tk.StringVar(value=""), tk.StringVar(value="")]
            if not refeicao.get("dose_vars"):
                refeicao["dose_vars"] = [tk.StringVar(value="1"), tk.StringVar(value="1"), tk.StringVar(value="1")]
            indice_real = self.meals.index(refeicao)
            card = ctk.CTkFrame(self.frame_refeicoes_dieta, fg_color=tema.BRANCO,
                                 border_width=1, border_color=tema.BORDA, corner_radius=9)
            card.pack(fill="x", padx=4, pady=4)
            topo = ctk.CTkFrame(card, fg_color="transparent")
            topo.pack(fill="x", padx=8, pady=(6, 2))
            ctk.CTkLabel(
                topo, text=f'{indice + 1}. {refeicao["nome"]}',
                text_color=tema.VERDE_ESC, font=tema.fonte(12, "bold")
            ).pack(side="left")
            ctk.CTkLabel(
                topo, text=f'Horário: {refeicao["hora"].get() or "não informado"}',
                text_color=tema.SUAVE, font=tema.fonte(10)
            ).pack(side="left", padx=12)
            if indice > 0:
                ctk.CTkButton(
                    topo, text="↑", width=30, height=25,
                    command=lambda i=indice_real: self._mover_refeicao(i, -1)
                ).pack(side="right", padx=2)
            if indice < len(refeicoes_ativas) - 1:
                ctk.CTkButton(
                    topo, text="↓", width=30, height=25,
                    command=lambda i=indice_real: self._mover_refeicao(i, 1)
                ).pack(side="right", padx=2)
            grid = ctk.CTkFrame(card, fg_color="transparent")
            grid.pack(fill="x", padx=8, pady=(2, 6))
            for slot, (papel, rotulo) in enumerate((
                ("principal", "Preparação do paciente"),
                ("sub1", "Substituição 1"), ("sub2", "Substituição 2")
            )):
                linha = ctk.CTkFrame(grid, fg_color="transparent")
                linha.pack(fill="x", pady=3)
                ctk.CTkLabel(
                    linha, text=rotulo, width=170, anchor="w",
                    text_color=tema.TEXTO, font=tema.fonte(10, "bold")
                ).pack(side="left", padx=3)
                cb = ctk.CTkComboBox(
                    linha, values=list(self.preparacoes), width=390,
                    variable=refeicao["slot_vars"][slot],
                    fg_color=tema.BRANCO, border_color=tema.BORDA,
                    command=lambda _v, m=refeicao: self._atualizar_equivalencia(m)
                )
                cb.pack(side="left", padx=4, fill="x", expand=True)
                dose = ctk.CTkEntry(
                    linha, width=82, textvariable=refeicao["dose_vars"][slot],
                    placeholder_text="Porções", fg_color=tema.BRANCO
                )
                dose.pack(side="left", padx=4)
                dose.bind("<KeyRelease>", lambda _e, m=refeicao: self._atualizar_equivalencia(m), add="+")
                dose.bind("<FocusOut>", lambda _e, m=refeicao: self._atualizar_equivalencia(m), add="+")
            equivalencia = ctk.CTkLabel(
                card, text="", text_color=tema.SUAVE, font=tema.fonte(9),
                anchor="w", justify="left"
            )
            equivalencia.pack(fill="x", padx=12, pady=(0, 7))
            refeicao["lbl_equivalencia"] = equivalencia
            self._atualizar_equivalencia(refeicao)
        self._atualizar_resumo_dieta_proposta()

    def _atualizar_resumo_dieta_proposta(self):
        """Soma as preparações principais planejadas e compara com as metas preenchidas."""
        rotulo = getattr(self, "lbl_resumo_dieta", None)
        if rotulo is None:
            return
        refeicoes = []
        cache_receitas = {}
        porcoes_invalidas = []
        for refeicao in getattr(self, "meals", []):
            if not refeicao["habilitada"].get():
                continue
            preparacoes = []
            label = refeicao["slot_vars"][0].get().strip()
            if label and label in self.preparacoes:
                meta = self.preparacoes[label]
                chave = (meta.get("origem"), meta.get("id"), label)
                try:
                    if chave not in cache_receitas:
                        cache_receitas[chave] = (
                            copy.deepcopy(meta["snapshot"])
                            if meta.get("snapshot")
                            else fd.obter_preparacao(
                                self.db, meta["origem"], meta["id"]
                            )
                        )
                    quantidade = nc.parse_num(refeicao["dose_vars"][0].get())
                    if quantidade is None or quantidade <= 0:
                        porcoes_invalidas.append(refeicao["nome"])
                    else:
                        preparacoes.append({
                            "papel": "principal",
                            "quantidade_porcoes": quantidade,
                            "receita": cache_receitas[chave],
                        })
                except (fd.ErroFichaDieta, KeyError, TypeError, ValueError, sqlite3.Error):
                    porcoes_invalidas.append(refeicao["nome"])
            refeicoes.append({
                "nome": refeicao["nome"],
                "preparacoes": preparacoes,
            })
        if not refeicoes:
            rotulo.configure(
                text="Marque as refeições realizadas na etapa 6 para montar o plano e calcular os totais."
            )
            return
        if porcoes_invalidas:
            rotulo.configure(
                text=(
                    "Revise a quantidade de porções ou a disponibilidade da preparação em: "
                    + ", ".join(dict.fromkeys(porcoes_invalidas))
                    + ". O total ainda não está completo."
                )
            )
            return
        try:
            resumo = fd._resumo_dieta({"refeicoes": refeicoes})
        except (TypeError, ValueError, KeyError):
            rotulo.configure(
                text="Não foi possível calcular o total do plano. Confira as fichas técnicas e os dados da TBCA."
            )
            return

        partes = []
        kcal = resumo.get("kcal_dia")
        if kcal is None:
            partes.append(
                "Energia: cálculo incompleto — escolha uma preparação principal em cada refeição ativa e confira os valores da ficha técnica/TBCA."
            )
        else:
            texto = f"Energia planejada: {kcal:.0f} kcal/dia"
            meta_kcal = nc.parse_num(self.meta_entries["energia_kcal_dia"].get())
            if meta_kcal and meta_kcal > 0:
                texto += f" ({kcal / meta_kcal * 100:.1f}% da meta de {meta_kcal:.0f} kcal)"
            else:
                texto += " (meta não informada)"
            partes.append(texto)

        macros = resumo.get("macros_dia") or {}
        proteina = macros.get("proteina")
        if proteina is None:
            partes.append("Proteína: não calculada para todas as preparações.")
        else:
            texto = f"Proteína planejada: {proteina:.1f} g/dia"
            meta_proteina = nc.parse_num(self.meta_entries["proteina_g_dia"].get())
            if meta_proteina and meta_proteina > 0:
                texto += f" ({proteina / meta_proteina * 100:.1f}% da meta de {meta_proteina:.1f} g)"
            else:
                texto += " (meta não informada)"
            partes.append(texto)
        for chave, nome, unidade in (
            ("carboidrato", "Carboidratos", "g"),
            ("lipidio", "Lipídios", "g"),
        ):
            valor = macros.get(chave)
            partes.append(
                f"{nome}: {valor:.1f} {unidade}/dia"
                if valor is not None else f"{nome}: cálculo incompleto"
            )
        partes.append(
            "O total considera somente a preparação principal de cada refeição; substituições são alternativas e não são somadas."
        )
        rotulo.configure(text="\n".join(partes))

    def _mover_refeicao(self, indice, deslocamento):
        """Move a refeição entre posições marcadas, sem trocar com cartões ocultos."""
        posicoes_ativas = [
            i for i, item in enumerate(self.meals) if item["habilitada"].get()
        ]
        try:
            posicao_visivel = posicoes_ativas.index(indice)
        except ValueError:
            return
        destino_visivel = posicao_visivel + int(deslocamento)
        if destino_visivel < 0 or destino_visivel >= len(posicoes_ativas):
            return
        origem = posicoes_ativas[posicao_visivel]
        destino = posicoes_ativas[destino_visivel]
        self.meals[origem], self.meals[destino] = self.meals[destino], self.meals[origem]
        self._render_refeicoes_dieta()

    def _atualizar_equivalencia(self, refeicao):
        try:
            labels = [var.get().strip() for var in refeicao["slot_vars"]]
            if not labels[0] or labels[0] not in self.preparacoes:
                texto = "Selecione a preparação principal para comparar as substituições."
            else:
                def carregar(slot):
                    meta = self.preparacoes[labels[slot]]
                    receita = (
                        copy.deepcopy(meta["snapshot"])
                        if meta.get("snapshot")
                        else fd.obter_preparacao(self.db, meta["origem"], meta["id"])
                    )
                    try:
                        dose = float(refeicao["dose_vars"][slot].get().strip().replace(",", "."))
                    except (TypeError, ValueError):
                        dose = 1.0
                    nutrientes = receita.get("nutrientes_por_porcao") or {}
                    receita["nutrientes_por_porcao"] = {
                        chave: (valor * dose if isinstance(valor, (int, float)) else None)
                        for chave, valor in nutrientes.items()
                    }
                    return receita

                principal = carregar(0)
                partes = []
                for slot in (1, 2):
                    if not labels[slot] or labels[slot] not in self.preparacoes:
                        continue
                    meta = self.preparacoes[labels[slot]]
                    alternativa = carregar(slot)
                    diferencas = fd.comparar_substituicao(principal, alternativa)
                    resumo = []
                    for chave, rotulo in (("kcal", "kcal"), ("proteina", "proteína"),
                                          ("carboidrato", "carboidrato"), ("lipidio", "lipídios")):
                        valor = diferencas.get(chave)
                        resumo.append(f"{rotulo}: {'não calculado' if valor is None else f'{valor:+.1f}%'}")
                    partes.append(meta["nome"] + " — " + "; ".join(resumo))
                texto = (
                    "Diferença das quantidades escolhidas em relação à principal: "
                    + (" | ".join(partes) if partes else "selecione ao menos uma substituição.")
                )
            if refeicao.get("lbl_equivalencia") is not None:
                refeicao["lbl_equivalencia"].configure(text=texto)
        except Exception as exc:
            if refeicao.get("lbl_equivalencia") is not None:
                refeicao["lbl_equivalencia"].configure(text=f"Comparação indisponível: {exc}")
        self._atualizar_resumo_dieta_proposta()

    def _montar_combinados(self, master):
        sec = self._secao(
            master, "Combinados com o paciente",
            "Os combinados serão impressos logo após o quadro DIETA PROPOSTA, numerados na ordem abaixo."
        )
        self.frame_combinados = ctk.CTkFrame(sec, fg_color="transparent")
        self.frame_combinados.pack(fill="x")
        self.combinados = []
        for _ in range(6):
            self._novo_combinado()
        ctk.CTkButton(
            sec, text="＋ Adicionar combinado",
            command=self._novo_combinado,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER
        ).pack(anchor="w", padx=5, pady=8)

    def _novo_combinado(self):
        indice = len(self.combinados) + 1
        bloco, campo = self._texto(
            self.frame_combinados, f"Combinado {indice}", 2, 900
        )
        bloco.pack(fill="x", padx=5, pady=4)
        self.combinados.append(campo)

    def _coletar(self):
        self._capturar_recordatorios()
        exames = []
        for linha in self.exam_rows:
            nome = linha["nome"].get().strip()
            valor = linha["valor"].get().strip()
            if not nome and not valor:
                continue
            minimo, maximo = linha["minimo"].get().strip(), linha["maximo"].get().strip()
            classificacao = fd.classificar_exame(valor, minimo, maximo)
            exames.append({
                "nome": nome, "valor": valor, "unidade": linha["unidade"].get().strip(),
                "limite_inferior": minimo, "limite_superior": maximo,
                "referencia": linha["referencia"].get().strip() or (
                    f"{minimo or '—'} a {maximo or '—'} {linha['unidade'].get().strip()}".strip()
                ),
                "classificacao": classificacao,
                "implicacoes": linha["implicacoes"].get().strip(),
                "fonte": linha["fonte"].get().strip(),
            })
        historico = [codigo for codigo, var in self.hist_pessoal.items() if var.get()]
        familiar = [codigo for codigo, var in self.hist_familiar.items() if var.get()]
        if self.e_hist_outro.get().strip():
            historico.append("Outro: " + self.e_hist_outro.get().strip())
        if self.e_hist_familiar_outro.get().strip():
            familiar.append("Outro: " + self.e_hist_familiar_outro.get().strip())
        condicoes_especificas = {}
        if self.hist_pessoal["DM"].get():
            condicoes_especificas["diabetes"] = {
                "tipo": self.cb_tipo_dm.get().strip(),
            }
            if not condicoes_especificas["diabetes"]["tipo"]:
                raise fd.ErroFichaDieta(
                    "Selecione se o diabetes mellitus é tipo 1, tipo 2 ou gestacional."
                )
        if self.hist_pessoal["DRC"].get():
            condicoes_especificas["drc"] = {
                "modalidade": self.cb_modalidade_drc.get().strip(),
                "estagio": self.cb_estagio_drc.get().strip(),
                "tfge_ml_min_173": self.e_tfge_drc.get().strip(),
            }
            if not condicoes_especificas["drc"]["modalidade"]:
                raise fd.ErroFichaDieta(
                    "Selecione a modalidade/tratamento da doença renal crônica."
                )
        social = {key: widget.get().strip() for key, widget in self.social_entries.items()}
        social["possui_geladeira"] = bool(self.var_geladeira.get())
        social["aparelhos_coccao"] = [
            label for label, var in self.dispositivos.items() if var.get()
        ]
        if self.e_dispositivo_outro.get().strip():
            social["aparelhos_coccao"].append("Outro: " + self.e_dispositivo_outro.get().strip())
        social["temperos"] = [label for label, var in self.temperos.items() if var.get()]
        if self.e_tempero_outro.get().strip():
            social["temperos"].append("Outro: " + self.e_tempero_outro.get().strip())

        identificacao = {
            "idade": self.e_idade.get().strip(),
            "data_nascimento": self.e_nascimento.get().strip() or None,
            "genero": self.cb_genero.get().strip(),
            "cor_raca": self.cb_cor.get().strip(),
            "hora_atendimento": self.e_hora_atendimento.get().strip(),
            **{key: widget.get().strip() for key, widget in self.antropometria.items()
               if key != "imc"},
            "classificacao_imc": self.lbl_imc_classificacao.cget("text"),
            "risco_cintura": self.lbl_risco_cintura.cget("text"),
            "relacao_cintura_quadril": self.lbl_rcq.cget("text"),
            "risco_panturrilha": self.lbl_risco_panturrilha.cget("text"),
            "composicao_corporal_estimativa": copy.deepcopy(
                self._composicao_corporal_atual
            ),
            "edema": self.cb_av_edema.get(),
            "ascite": self.cb_av_ascite.get(),
            "amputacoes": {
                nivel: int(float(controle.get() or 0))
                for nivel, controle in self.av_amputacoes.items()
            },
            "peso_considerado_calculo_kg": self._peso_considerado_calculo,
            "altura_considerada_calculo_cm": self._altura_considerada_cm,
            "avaliacao_antropometrica_avisos": list(
                (getattr(self, "_resultado_avaliacao_antropometrica", {}) or {}).get("avisos") or []
            ),
        }
        escalas = {
            chave: variavel.get().strip()
            for chave, variavel in self.escalas_vars.items()
        }
        medicamentos = []
        for item in self.medicamentos:
            valores = {chave: campo.get().strip() for chave, campo in item["campos"].items()}
            if any(valores.values()):
                medicamentos.append(valores)
        metas = {key: widget.get().strip() for key, widget in self.meta_entries.items()}
        metas.update({
            "calculo_energetico_automatico": bool(self.var_meta_energia_auto.get()),
            "metodo_energetico": self.cb_metodo_energia.get(),
            "naf": self.cb_naf_meta.get(),
            "fator_kcal_kg": self.cb_fator_kcal_kg.get(),
            "calculo_proteina_automatico": bool(self.var_meta_proteina_auto.get()),
            "fator_proteina_g_kg": self.cb_fator_proteina.get(),
            "aplicar_distribuicao_macros": bool(self.var_aplicar_distribuicao_macros.get()),
            "distribuicao_macros": self.cb_distribuicao_macros.get(),
            "condicao_reprodutiva": self.cb_dri_condicao.get(),
            "semanas_gestacao": self.e_dri_semanas.get().strip(),
            "imc_pre_gestacional": self.cb_dri_imc_pre.get(),
            "meses_posparto": self.e_dri_meses_posparto.get().strip(),
            "tipo_amamentacao": {
                "Exclusiva": "exclusiva", "Parcial": "parcial"
            }.get(self.cb_dri_amamentacao.get(), "exclusiva"),
        })
        metas["observacoes"] = self.t_meta_observacoes.get("1.0", "end-1c").strip()

        refeicoes = []
        for refeicao in self.meals:
            if not refeicao["habilitada"].get():
                continue
            preparacoes = []
            for indice, var in enumerate(refeicao["slot_vars"]):
                label = var.get().strip()
                if not label or label not in self.preparacoes:
                    continue
                meta = self.preparacoes[label]
                receita = (
                    copy.deepcopy(meta["snapshot"])
                    if meta.get("snapshot")
                    else fd.obter_preparacao(self.db, meta["origem"], meta["id"])
                )
                try:
                    quantidade_porcoes = float(
                        refeicao["dose_vars"][indice].get().strip().replace(",", ".")
                    )
                except (TypeError, ValueError):
                    raise fd.ErroFichaDieta("Informe uma quantidade numérica de porções para cada preparação.")
                if quantidade_porcoes <= 0:
                    raise fd.ErroFichaDieta("A quantidade de porções deve ser maior que zero.")
                preparacoes.append({
                    "papel": "principal" if indice == 0 else "substituicao",
                    "quantidade_porcoes": quantidade_porcoes,
                    "receita": receita,
                })
            refeicoes.append({
                "nome": refeicao["nome"], "horario": refeicao["hora"].get().strip(),
                "recordatorio": refeicao.get("recordatorio", ""),
                "preparacoes": preparacoes,
            })
        return {
            "id_paciente": self.id_paciente,
            "paciente_nome": self.e_nome.get().strip(),
            "data_atendimento": self.e_data.get().strip(),
            "anamnese": {
                "identificacao": identificacao, "social": social,
                "exames": exames, "historico_doencas": historico,
                "historico_familiar": familiar, "escalas": escalas,
                "condicoes_especificas": condicoes_especificas,
                "medicamentos": medicamentos, "metas": metas,
            },
            "refeicoes": refeicoes,
            "combinados": [
                campo.get("1.0", "end-1c").strip()
                for campo in self.combinados if campo.get("1.0", "end-1c").strip()
            ],
        }

    def _preencher_ficha(self, ficha):
        """Restaura campos da ficha selecionada para edição, sem criar um novo registro."""
        anamnese = ficha.get("anamnese") or {}
        identificacao = anamnese.get("identificacao") or {}
        social = anamnese.get("social") or {}
        self.id_ficha_dieta = int(ficha["id_ficha_dieta"])
        self.id_paciente = ficha.get("id_paciente")
        self._bloqueia_nome = True
        self.e_nome.configure(state="normal")
        self.e_nome.delete(0, "end")
        self.e_nome.insert(0, ficha.get("paciente_nome") or "")
        self.e_nome.configure(state="disabled" if self.id_paciente else "normal")
        self._bloqueia_nome = False
        self.e_data.delete(0, "end")
        self.e_data.insert(0, tema.data_para_br(ficha.get("data_atendimento")) or date.today().strftime("%d/%m/%Y"))
        self.e_nascimento.delete(0, "end")
        self.e_nascimento.insert(0, tema.data_para_br(identificacao.get("data_nascimento")))
        self.e_hora_atendimento.delete(0, "end")
        self.e_hora_atendimento.insert(0, identificacao.get("hora_atendimento") or "")
        for chave, campo in self.antropometria.items():
            if chave == "imc":
                continue  # Campo calculado e desabilitado; será refeito a partir de peso e altura.
            campo.delete(0, "end")
            campo.insert(0, str(identificacao.get(chave) or ""))
        self.e_idade.delete(0, "end")
        self.e_idade.insert(0, str(identificacao.get("idade") or ""))
        genero = identificacao.get("genero") or "Prefere não informar"
        if genero in self.cb_genero.cget("values"):
            self.cb_genero.set(genero)
        else:
            self.cb_genero.set("Prefere não informar")
        cor = identificacao.get("cor_raca") or "Prefere não informar"
        if cor in self.cb_cor.cget("values"):
            self.cb_cor.set(cor)
        else:
            self.cb_cor.set("Prefere não informar")
        edema = identificacao.get("edema") or "Ausente"
        ascite = identificacao.get("ascite") or "Ausente"
        if edema in self.cb_av_edema.cget("values"):
            self.cb_av_edema.set(edema)
        if ascite in self.cb_av_ascite.cget("values"):
            self.cb_av_ascite.set(ascite)
        amputacoes = identificacao.get("amputacoes") or {}
        for nivel, controle in self.av_amputacoes.items():
            valor = str(amputacoes.get(nivel, 0))
            controle.set(valor if valor in {"0", "1", "2"} else "0")

        paciente = None
        if self.id_paciente not in (None, ""):
            try:
                paciente = next(
                    (p for p in fd.listar_pacientes(self.db, str(self.id_paciente))
                     if int(p["id_paciente"]) == int(self.id_paciente)),
                    None
                )
            except Exception:
                paciente = None
        self.paciente_atual = paciente
        if paciente:
            self._nome_vinculado = paciente.get("nome") or ""
            self.e_nascimento.delete(0, "end")
            self.e_nascimento.insert(0, tema.data_para_br(paciente.get("data_nascimento")))
            rotulo = f'{paciente["nome"]} · ID {paciente["id_paciente"]}'
            if rotulo in self.pacientes:
                self.cb_paciente.set(rotulo)
        else:
            self._nome_vinculado = ""

        for chave, campo in self.social_entries.items():
            campo.delete(0, "end")
            campo.insert(0, str(social.get(chave) or ""))
        self.var_geladeira.set(bool(social.get("possui_geladeira")))
        aparelhos = list(social.get("aparelhos_coccao") or [])
        temperos = list(social.get("temperos") or [])
        for chave, var in self.dispositivos.items():
            var.set(chave in aparelhos)
        for chave, var in self.temperos.items():
            var.set(chave in temperos)
        self.e_dispositivo_outro.delete(0, "end")
        self.e_dispositivo_outro.insert(
            0, next((x[7:] for x in aparelhos if str(x).startswith("Outro: ")), "")
        )
        self.e_tempero_outro.delete(0, "end")
        self.e_tempero_outro.insert(
            0, next((x[7:] for x in temperos if str(x).startswith("Outro: ")), "")
        )

        historico = list(anamnese.get("historico_doencas") or [])
        familiares = list(anamnese.get("historico_familiar") or [])
        for codigo, var in self.hist_pessoal.items():
            var.set(codigo in historico)
        for codigo, var in self.hist_familiar.items():
            var.set(codigo in familiares)
        self.e_hist_outro.delete(0, "end")
        self.e_hist_outro.insert(
            0, next((x[7:] for x in historico if str(x).startswith("Outro: ")), "")
        )
        self.e_hist_familiar_outro.delete(0, "end")
        self.e_hist_familiar_outro.insert(
            0, next((x[7:] for x in familiares if str(x).startswith("Outro: ")), "")
        )
        especificas = anamnese.get("condicoes_especificas") or {}
        dm = especificas.get("diabetes") or {}
        renal = especificas.get("drc") or {}
        if getattr(self, "cb_tipo_dm", None) is not None:
            self.cb_tipo_dm.set(dm.get("tipo") or "")
        if getattr(self, "cb_modalidade_drc", None) is not None:
            self.cb_modalidade_drc.set(renal.get("modalidade") or "")
        if getattr(self, "cb_estagio_drc", None) is not None:
            self.cb_estagio_drc.set(renal.get("estagio") or "")
        if getattr(self, "e_tfge_drc", None) is not None:
            self.e_tfge_drc.delete(0, "end")
            self.e_tfge_drc.insert(0, str(renal.get("tfge_ml_min_173") or ""))
        self._atualizar_visibilidade_detalhes_condicoes()

        escalas = anamnese.get("escalas") or {}
        for chave, var in self.escalas_vars.items():
            var.set(str(escalas.get(chave) or ""))

        exames = list(anamnese.get("exames") or [])
        if exames:
            for _ in range(max(0, len(exames) - len(self.exam_rows))):
                self._adicionar_exame()
            while len(self.exam_rows) > len(exames):
                self._remover_exame(self.exam_rows[-1])
            for linha, exame in zip(self.exam_rows, exames):
                for chave, campo in linha.items():
                    if chave in {"status", "card"}:
                        continue
                    valor = {
                        "minimo": exame.get("limite_inferior"),
                        "maximo": exame.get("limite_superior"),
                    }.get(chave, exame.get(chave))
                    if valor not in (None, ""):
                        campo.delete(0, "end")
                        campo.insert(0, str(valor))
                self._classificar_linha_exame(linha)

        for item in list(self.medicamentos):
            self._remover_medicamento(item["card"])
        for medicamento in anamnese.get("medicamentos") or []:
            self._novo_medicamento(medicamento)

        metas = anamnese.get("metas") or {}
        for chave, campo in self.meta_entries.items():
            campo.delete(0, "end")
            campo.insert(0, str(metas.get(chave) or ""))
        self.var_meta_energia_auto.set(bool(metas.get("calculo_energetico_automatico")))
        self.cb_metodo_energia.set(metas.get("metodo_energetico") or "DRI 2023 (adulto)")
        self.cb_naf_meta.set(metas.get("naf") or "Inativo")
        self.cb_fator_kcal_kg.set(metas.get("fator_kcal_kg") or "25")
        self.var_meta_proteina_auto.set(bool(metas.get("calculo_proteina_automatico")))
        self.cb_fator_proteina.set(metas.get("fator_proteina_g_kg") or "1,0")
        self.var_aplicar_distribuicao_macros.set(bool(metas.get("aplicar_distribuicao_macros")))
        self.cb_distribuicao_macros.set(metas.get("distribuicao_macros") or "Personalizada")
        self.cb_dri_condicao.set(metas.get("condicao_reprodutiva") or "Não se aplica")
        self.e_dri_semanas.delete(0, "end")
        self.e_dri_semanas.insert(0, str(metas.get("semanas_gestacao") or ""))
        self.cb_dri_imc_pre.set(metas.get("imc_pre_gestacional") or "Selecione")
        self.e_dri_meses_posparto.delete(0, "end")
        self.e_dri_meses_posparto.insert(0, str(metas.get("meses_posparto") or ""))
        self.cb_dri_amamentacao.set(
            {"exclusiva": "Exclusiva", "parcial": "Parcial"}.get(
                str(metas.get("tipo_amamentacao") or "").casefold(), "Exclusiva"
            )
        )
        if metas.get("metodo_energetico") == "DRI 2023 (adulto)":
            self.cb_metodo_energia.set("DRI 2023 (ciclo de vida)")
        self._atualizar_metas_automaticas()
        self.t_meta_observacoes.delete("1.0", "end")
        self.t_meta_observacoes.insert("1.0", str(metas.get("observacoes") or ""))

        refeicoes = list(ficha.get("refeicoes") or [])
        if refeicoes:
            # Preserva os seis cartões padrão, mesmo quando uma refeição não
            # foi preenchida na ficha antiga. Extras são recriados pelo snapshot.
            padroes = {
                item["nome"]: item for item in self.meals if not item.get("extra")
            }
            for extra in [item for item in self.meals if item.get("extra")]:
                extra["card"].destroy()
            self.meals = [padroes[nome] for nome in self.REFEICOES_PADRAO]
            for item in self.meals:
                item["habilitada"].set(False)
                item["hora"].set("")
                item["recordatorio_widget"].delete("1.0", "end")
                for variavel in item["slot_vars"]:
                    variavel.set("")
                for variavel in item["dose_vars"]:
                    variavel.set("1")
            for refeicao in refeicoes:
                nome_refeicao = str(refeicao.get("nome") or "Refeição")
                item = padroes.get(nome_refeicao)
                if item is None:
                    item = self._nova_refeicao(nome_refeicao, True)
                item["habilitada"].set(True)
                item["hora"].set(str(refeicao.get("horario") or ""))
                item["recordatorio_widget"].insert("1.0", str(refeicao.get("recordatorio") or ""))
                for preparo in refeicao.get("preparacoes") or []:
                    receita = preparo.get("receita") or {}
                    indice = 0 if preparo.get("papel") == "principal" else None
                    if indice is None:
                        ocupados = [
                            i for i, var in enumerate(item["slot_vars"])
                            if var.get().strip()
                        ]
                        indice = next((i for i in (1, 2) if i not in ocupados), None)
                    if indice is None:
                        continue
                    # A ficha deve voltar com a receita exata que foi usada,
                    # mesmo que o catálogo tenha sido editado ou inativado depois.
                    origem = receita.get("origem") or "snapshot"
                    id_receita = receita.get("id")
                    rotulo = (
                        f'[Snapshot] {receita.get("nome") or "Preparação"} · '
                        f'{id_receita if id_receita not in (None, "") else "histórico"}'
                    )
                    self.preparacoes[rotulo] = {
                        "origem": origem,
                        "id": id_receita,
                        "nome": receita.get("nome") or "Preparação histórica",
                        "snapshot": copy.deepcopy(receita),
                    }
                    item["slot_vars"][indice].set(rotulo)
                    item["dose_vars"][indice].set(
                        str(preparo.get("quantidade_porcoes") or 1)
                    )
            self._render_refeicoes_dieta()

        combinados = list(ficha.get("combinados") or [])
        for campo in self.combinados:
            campo.master.destroy()
        self.combinados = []
        quantidade = max(6, len(combinados))
        for _ in range(quantidade):
            self._novo_combinado()
        for campo, valor in zip(self.combinados, combinados):
            campo.insert("1.0", str(valor))
        self.lbl_status.configure(
            text=f'Editando ficha {self.id_ficha_dieta} · salva pela última vez em '
                 f'{self._formatar_historico_data(ficha.get("atualizado_em"))}',
            text_color=tema.AZUL
        )
        # Recalcula a idade e os indicadores na data do atendimento salvo,
        # mesmo que a idade armazenada venha de uma versão antiga da tela.
        self._atualizar_idade_pelo_nascimento()

    def salvar(self):
        if getattr(self, "somente_leitura", False):
            return None
        try:
            dados = self._coletar()
            self.id_ficha_dieta = fd.salvar_ficha_dieta(
                self.db, dados, self.id_ficha_dieta
            )
            ficha_salva = fd.obter_ficha_dieta(self.db, self.id_ficha_dieta)
            if ficha_salva:
                self.id_paciente = ficha_salva.get("id_paciente")
                if self.id_paciente:
                    self.paciente_atual = next(
                        (p for p in fd.listar_pacientes(self.db, str(self.id_paciente))
                         if int(p["id_paciente"]) == int(self.id_paciente)), None
                    )
                    if self.paciente_atual:
                        self._nome_vinculado = self.paciente_atual.get("nome") or ""
                        self.e_nome.configure(state="normal")
                        self.e_nome.delete(0, "end")
                        self.e_nome.insert(0, self._nome_vinculado)
                        self.e_nome.configure(state="disabled")
                        self.cb_paciente.set(f'{self._nome_vinculado} · ID {self.id_paciente}')
            self._assinatura_salva = self._assinatura_formulario()
            self.lbl_status.configure(
                text=f'Atendimento salvo · registro {self.id_ficha_dieta} · {datetime.now().strftime("%H:%M:%S")}',
                text_color=tema.VERDE
            )
            return self.id_ficha_dieta
        except Exception as exc:
            messagebox.showerror("Atendimento ambulatorial", str(exc), parent=self.app)
            return None

    def exportar_docx(self):
        identificador = self.id_ficha_dieta if getattr(self, "somente_leitura", False) else self.salvar()
        if not identificador:
            return
        destino = filedialog.asksaveasfilename(
            parent=self.app, title="Exportar ficha de dieta em DOCX",
            defaultextension=".docx", filetypes=[("Documento Word", "*.docx")],
            initialfile="Ficha_de_Dieta.docx"
        )
        if not destino:
            return
        try:
            fd.exportar_docx(self.db, identificador, destino)
            messagebox.showinfo("Exportação concluída", f"Arquivo DOCX criado:\n{destino}", parent=self.app)
        except Exception as exc:
            messagebox.showerror("Exportar DOCX", str(exc), parent=self.app)

    def exportar_pdf(self):
        identificador = self.id_ficha_dieta if getattr(self, "somente_leitura", False) else self.salvar()
        if not identificador:
            return
        destino = filedialog.asksaveasfilename(
            parent=self.app, title="Exportar ficha de dieta em PDF",
            defaultextension=".pdf", filetypes=[("Documento PDF", "*.pdf")],
            initialfile="Ficha_de_Dieta.pdf"
        )
        if not destino:
            return
        try:
            fd.exportar_pdf(self.db, identificador, destino)
            messagebox.showinfo("Exportação concluída", f"Arquivo PDF criado:\n{destino}", parent=self.app)
        except Exception as exc:
            messagebox.showerror("Exportar PDF", str(exc), parent=self.app)

    def _abrir_editor_preparacao(self):
        """Sobrepõe o cadastro à ficha atual sem criar uma janela independente."""
        existente = getattr(self, "_editor_preparacao_overlay", None)
        if existente is not None:
            try:
                if existente.winfo_exists():
                    existente.lift()
                    return
            except tk.TclError:
                pass

        base = getattr(self.app, "area_principal", None)
        if base is None:
            raise RuntimeError("A tela atual do atendimento não está disponível.")
        overlay = ctk.CTkFrame(base, fg_color=tema.FUNDO, corner_radius=0)
        overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
        overlay.lift()
        self._editor_preparacao_overlay = overlay
        linhas_ingredientes = []

        topo = ctk.CTkFrame(overlay, fg_color=tema.VERDE_ESC, corner_radius=0, height=48)
        topo.pack(fill="x", padx=10, pady=(8, 4))
        topo.pack_propagate(False)
        ctk.CTkLabel(
            topo, text="Cadastro de preparação clínica",
            font=tema.fonte(15, "bold"), text_color=tema.TEXTO_INVERTIDO,
        ).pack(side="left", fill="x", expand=True, padx=12)
        conteudo = ctk.CTkScrollableFrame(overlay, fg_color="transparent")
        conteudo.pack(fill="both", expand=True, padx=10, pady=3)
        grade = ctk.CTkFrame(conteudo, fg_color="transparent")
        grade.pack(fill="x")
        bloco, nome = self._campo(grade, "Nome da preparação", "", 360)
        bloco.grid(row=0, column=0, sticky="ew", padx=5, pady=4)
        bloco, categoria = self._campo(grade, "Categoria", "Ex.: prato principal", 200)
        bloco.grid(row=0, column=1, sticky="ew", padx=5, pady=4)
        bloco, rendimento = self._campo(grade, "Rendimento (porções)", "Ex.: 4", 150)
        bloco.grid(row=0, column=2, sticky="ew", padx=5, pady=4)
        bloco, rendimento_texto = self._campo(
            grade, "Rendimento descrito", "Ex.: 4 porções de 120 g", 380
        )
        bloco.grid(row=1, column=0, columnspan=2, sticky="ew", padx=5, pady=4)
        for coluna in range(3):
            grade.grid_columnconfigure(coluna, weight=1)
        bloco, descricao = self._texto(conteudo, "Descrição", 2, 820)
        bloco.pack(fill="x", padx=5, pady=4)
        bloco, modo = self._texto(conteudo, "Modo de preparo", 4, 820)
        bloco.pack(fill="x", padx=5, pady=4)

        sec = self._secao(
            conteudo, "Ingredientes da TBCA",
            "Digite parte do nome e clique em Buscar ingrediente. A lista de resultados aparecerá abaixo da busca. "
            "Informe a quantidade em gramas e a medida caseira. Não há vínculo com produto, preço ou estoque."
        )
        ingredientes_frame = ctk.CTkFrame(sec, fg_color="transparent")
        ingredientes_frame.pack(fill="x")
        estado = {"fechando": False}

        def fechar_overlay():
            if estado["fechando"]:
                return
            estado["fechando"] = True
            try:
                if getattr(self, "_preparacao_escape_bind_id", None):
                    try:
                        self.app.unbind("<Escape>", self._preparacao_escape_bind_id)
                    except (tk.TclError, AttributeError):
                        pass
                    self._preparacao_escape_bind_id = None
                overlay.destroy()
            except tk.TclError:
                pass
            if getattr(self, "_editor_preparacao_overlay", None) is overlay:
                self._editor_preparacao_overlay = None
            try:
                self.app.focus_set()
            except (tk.TclError, AttributeError):
                pass

        def listar_alteracoes():
            alteracoes = []
            for rotulo, campo in (
                ("Nome da preparação", nome),
                ("Categoria", categoria),
                ("Rendimento", rendimento),
                ("Rendimento descrito", rendimento_texto),
            ):
                if campo.get().strip():
                    alteracoes.append(rotulo)
            if descricao.get("1.0", "end-1c").strip():
                alteracoes.append("Descrição")
            if modo.get("1.0", "end-1c").strip():
                alteracoes.append("Modo de preparo")
            for indice, linha in enumerate(linhas_ingredientes, 1):
                if linha["busca"].get().strip() or (
                    linha.get("resultados") is not None
                    and linha["resultados"].get().strip()
                ) or linha["quantidade"].get().strip() or linha["medida"].get().strip():
                    alteracoes.append(f"Ingrediente {indice}")
            return alteracoes

        def cancelar_preparacao():
            alteracoes = listar_alteracoes()
            if alteracoes:
                detalhes = "\n".join(f"• {item}" for item in alteracoes)
                confirmar = messagebox.askyesno(
                    "Reverter cadastro da preparação",
                    "Foram preenchidos ou alterados os seguintes itens:\n\n"
                    + detalhes
                    + "\n\nDeseja descartar tudo e voltar à ficha clínica? "
                    "Nenhum ingrediente será gravado na TBCA nem no catálogo antes de salvar.",
                    parent=self.app,
                )
                if not confirmar:
                    return
            fechar_overlay()

        def remover_ingrediente(linha):
            try:
                linha["card"].destroy()
            except tk.TclError:
                pass
            if linha in linhas_ingredientes:
                linhas_ingredientes.remove(linha)

        def adicionar_ingrediente():
            card = ctk.CTkFrame(
                ingredientes_frame, fg_color=tema.FUNDO,
                corner_radius=8, border_width=1, border_color=tema.BORDA,
            )
            card.pack(fill="x", padx=4, pady=4)
            busca_row = ctk.CTkFrame(card, fg_color="transparent")
            busca_row.pack(fill="x", padx=7, pady=(7, 3))
            busca = ctk.CTkEntry(
                busca_row, placeholder_text="Nome do alimento na TBCA",
                fg_color=tema.BRANCO, border_color=tema.BORDA,
            )
            busca.pack(side="left", fill="x", expand=True, padx=(0, 5))
            resultados_host = ctk.CTkFrame(card, fg_color="transparent")
            resultados_host.pack(fill="x", padx=7, pady=(0, 3))
            quantidade_row = ctk.CTkFrame(card, fg_color="transparent")
            quantidade_row.pack(fill="x", padx=7, pady=(2, 7))
            quantidade = ctk.CTkEntry(
                quantidade_row, placeholder_text="Quantidade (g)",
                width=160, fg_color=tema.BRANCO,
            )
            quantidade.pack(side="left", padx=(0, 5))
            medida = ctk.CTkEntry(
                quantidade_row, placeholder_text="Medida caseira",
                fg_color=tema.BRANCO,
            )
            medida.pack(side="left", fill="x", expand=True)
            linha = {
                "card": card, "busca": busca, "resultados": None,
                "resultados_host": resultados_host, "quantidade": quantidade,
                "medida": medida, "mapa": {},
            }

            def pesquisar():
                termo = busca.get().strip()
                if len(termo) < 2:
                    messagebox.showinfo(
                        "Pesquisa na TBCA",
                        "Digite pelo menos duas letras do nome do alimento.",
                        parent=self.app,
                    )
                    busca.focus_set()
                    return
                try:
                    itens = fd.pesquisar_tbca(self.db, termo, 10000)
                    mapa = {
                        f'{item["alimento"]} · {item["id_tbca"]}': item["id_tbca"]
                        for item in itens
                    }
                    linha["mapa"] = mapa
                    resultados_antigos = linha.get("resultados")
                    if resultados_antigos is not None:
                        resultados_antigos.destroy()
                        linha["resultados"] = None
                    if not mapa:
                        messagebox.showinfo(
                            "Pesquisa na TBCA",
                            "Nenhum alimento corresponde ao termo informado.",
                            parent=self.app,
                        )
                        return
                    resultados = ctk.CTkComboBox(
                        resultados_host, values=list(mapa), state="readonly",
                        fg_color=tema.BRANCO, border_color=tema.BORDA,
                        dropdown_fg_color=tema.BRANCO, height=32,
                    )
                    resultados.pack(fill="x", pady=2)
                    resultados.set("")
                    linha["resultados"] = resultados
                except Exception as exc:
                    messagebox.showerror("Pesquisa na TBCA", str(exc), parent=self.app)

            ctk.CTkButton(
                busca_row, text="Buscar ingrediente", width=150,
                command=pesquisar, fg_color=tema.VERDE,
                hover_color=tema.VERDE_HOVER,
            ).pack(side="left")
            ctk.CTkButton(
                busca_row, text="×", width=32,
                fg_color=tema.LARANJA, hover_color=tema.LARANJA_TEXTO,
                command=lambda item=linha: remover_ingrediente(item),
            ).pack(side="left", padx=(5, 0))
            busca.bind("<Return>", lambda _e: pesquisar(), add="+")
            linhas_ingredientes.append(linha)

        ctk.CTkButton(
            sec, text="＋ Adicionar ingrediente", command=adicionar_ingrediente,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
        ).pack(anchor="w", padx=5, pady=6)
        adicionar_ingrediente()

        rodape = ctk.CTkFrame(overlay, fg_color=tema.BRANCO, corner_radius=0)
        rodape.pack(fill="x", padx=10, pady=(3, 8))
        ctk.CTkButton(
            rodape, text="Salvar preparação", command=lambda: salvar_preparacao(),
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=155,
        ).pack(side="left", padx=7, pady=8)
        ctk.CTkButton(
            rodape, text="Cancelar", command=cancelar_preparacao,
            fg_color=tema.SUAVE, hover_color=tema.SUAVE, width=105,
        ).pack(side="left", padx=4, pady=8)
        ctk.CTkButton(
            topo, text="×", width=34, height=32, fg_color="transparent",
            hover_color=tema.VERDE_HOVER, text_color=tema.TEXTO_INVERTIDO,
            command=cancelar_preparacao,
        ).pack(side="right", padx=8, pady=7)

        def salvar_preparacao():
            try:
                ingredientes = []
                for indice, linha in enumerate(linhas_ingredientes, 1):
                    selecionados = linha.get("resultados")
                    rotulo = selecionados.get().strip() if selecionados is not None else ""
                    tbca_id = linha["mapa"].get(rotulo)
                    informou_ingrediente = bool(
                        linha["busca"].get().strip()
                        or linha["quantidade"].get().strip()
                        or linha["medida"].get().strip()
                        or rotulo
                    )
                    if not tbca_id:
                        if informou_ingrediente:
                            raise fd.ErroFichaDieta(
                                f"Selecione um alimento da TBCA no ingrediente {indice}."
                            )
                        continue
                    quantidade_valor = linha["quantidade"].get().strip()
                    if not quantidade_valor:
                        raise fd.ErroFichaDieta(
                            f"Informe a quantidade em gramas do ingrediente {indice}."
                        )
                    ingredientes.append({
                        "tbca_id": tbca_id, "quantidade_g": quantidade_valor,
                        "medida_caseira": linha["medida"].get().strip(),
                    })
                fd.salvar_preparacao(
                    self.db, nome.get(), categoria.get(), rendimento.get(),
                    ingredientes, descricao.get("1.0", "end-1c"),
                    modo.get("1.0", "end-1c"), rendimento_texto.get(),
                )
                fechar_overlay()
                self._atualizar_catalogo_preparacoes()
                messagebox.showinfo(
                    "Preparação cadastrada",
                    "A nova preparação clínica está disponível para a montagem da dieta.",
                    parent=self.app,
                )
            except Exception as exc:
                messagebox.showerror("Salvar preparação", str(exc), parent=self.app)

        try:
            self._preparacao_escape_bind_id = self.app.bind(
                "<Escape>", lambda _e: (cancelar_preparacao(), "break")[1], add="+"
            )
        except (AttributeError, tk.TclError):
            self._preparacao_escape_bind_id = None
        overlay.after(80, linhas_ingredientes[0]["busca"].focus_set)

