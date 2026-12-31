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
import gestao_alimentar_db as ga
import mapa_db as mdb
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
        fd.inicializar(self.db)

    def mostrar(self):
        """A entrada do módulo é a lista de pacientes, não um formulário em branco."""
        self._mostrar_lista_pacientes()

    def _mostrar_lista_pacientes(self):
        self.app.limpar_area_principal()
        self.id_ficha_dieta = None
        self.id_paciente = None
        self.paciente_atual = None
        area = self.app.area_principal
        tema.cabecalho_pagina(
            area, "Pacientes cadastrados",
            "Pesquise um paciente e abra seu histórico de fichas de dieta. Dê duplo clique para consultar."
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
            barra, text="＋ Adicionar novo paciente",
            command=self._alternar_novo_paciente,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=190
        ).pack(side="left", padx=4)
        self.btn_abrir_historico = ctk.CTkButton(
            barra, text="Abrir histórico",
            command=self._abrir_paciente_selecionado,
            fg_color=tema.AZUL, hover_color=tema.AZUL_HOVER,
            width=130, state="disabled"
        )
        self.btn_abrir_historico.pack(side="left", padx=4)

        self.frame_novo_paciente = ctk.CTkFrame(
            area, fg_color=tema.VERDE_CLARO, corner_radius=10,
            border_width=1, border_color=tema.BORDA
        )
        self.frame_novo_paciente.pack(fill="x", padx=18, pady=(0, 8))
        self.frame_novo_paciente.pack_forget()
        ctk.CTkLabel(
            self.frame_novo_paciente, text="Novo cadastro de paciente",
            text_color=tema.VERDE_ESC, font=tema.fonte(13, "bold")
        ).pack(anchor="w", padx=12, pady=(8, 2))
        campos = ctk.CTkFrame(self.frame_novo_paciente, fg_color="transparent")
        campos.pack(fill="x", padx=8, pady=6)
        self.e_novo_nome = ctk.CTkEntry(
            campos, placeholder_text="Nome completo", width=390,
            fg_color=tema.BRANCO, border_color=tema.BORDA, text_color=tema.TEXTO
        )
        self.e_novo_nome.grid(row=0, column=0, padx=4, pady=4, sticky="ew")
        self.e_novo_nascimento = ctk.CTkEntry(
            campos, placeholder_text="Nascimento (DD/MM/AAAA)", width=190,
            fg_color=tema.BRANCO, border_color=tema.BORDA, text_color=tema.TEXTO
        )
        self.e_novo_nascimento.grid(row=0, column=1, padx=4, pady=4)
        self.cb_novo_sexo = ctk.CTkComboBox(
            campos, values=["Feminino", "Masculino"],
            width=190, fg_color=tema.BRANCO, border_color=tema.BORDA
        )
        self.cb_novo_sexo.set("Feminino")
        self.cb_novo_sexo.grid(row=0, column=2, padx=4, pady=4)
        ctk.CTkButton(
            campos, text="Salvar paciente", command=self._salvar_novo_paciente,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=135
        ).grid(row=0, column=3, padx=4, pady=4)
        ctk.CTkButton(
            campos, text="Cancelar", command=lambda: self.frame_novo_paciente.pack_forget(),
            fg_color=tema.SUAVE, hover_color=tema.SUAVE, width=90
        ).grid(row=0, column=4, padx=4, pady=4)
        campos.grid_columnconfigure(0, weight=1)

        quadro = ctk.CTkFrame(area, fg_color=tema.FUNDO, corner_radius=9)
        quadro.pack(fill="both", expand=True, padx=18, pady=(2, 12))
        self.tree_pacientes = ttk.Treeview(
            quadro, columns=("id", "nome", "nascimento", "sexo"),
            show="headings", style="Treeview"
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
        tema.aplicar_tema_ttk(self.app)
        self._atualizar_lista_pacientes()

    def _atualizar_lista_pacientes(self):
        termo = self.e_busca_paciente.get().strip() if hasattr(self, "e_busca_paciente") else ""
        try:
            pacientes = fd.listar_pacientes(self.db, termo)
        except Exception as exc:
            messagebox.showerror("Pacientes", f"Não foi possível carregar os pacientes: {exc}", parent=self.app)
            return
        for iid in self.tree_pacientes.get_children():
            self.tree_pacientes.delete(iid)
        self.pacientes_lista = {}
        for item in pacientes:
            iid = str(item["id_paciente"])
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
        self.btn_abrir_historico.configure(state="normal" if selecionados else "disabled")

    def _alternar_novo_paciente(self):
        if self.frame_novo_paciente.winfo_manager():
            self.frame_novo_paciente.pack_forget()
        else:
            self.frame_novo_paciente.pack(fill="x", padx=18, pady=(0, 8), before=self.tree_pacientes.master)
            self.e_novo_nome.focus_set()

    def _salvar_novo_paciente(self):
        nome = self.e_novo_nome.get().strip()
        nascimento = self.e_novo_nascimento.get().strip()
        sexo = self.cb_novo_sexo.get().strip() or "Prefere não informar"
        if not nome:
            messagebox.showwarning("Novo paciente", "Informe o nome completo.", parent=self.app)
            self.e_novo_nome.focus_set()
            return
        if nascimento:
            valido = False
            for formato in ("%d/%m/%Y", "%Y-%m-%d"):
                try:
                    datetime.strptime(nascimento, formato)
                    valido = True
                    break
                except ValueError:
                    pass
            if not valido:
                messagebox.showwarning(
                    "Novo paciente", "Informe uma data válida no formato DD/MM/AAAA.", parent=self.app
                )
                return
        try:
            with closing(sqlite3.connect(self.db)) as conn:
                with conn:
                    cur = conn.execute(
                        "INSERT INTO Pacientes (nome,data_nascimento,sexo) VALUES (?,?,?)",
                        (nome, nascimento, sexo)
                    )
                    id_paciente = int(cur.lastrowid)
        except sqlite3.Error as exc:
            messagebox.showerror("Novo paciente", f"Não foi possível salvar o cadastro: {exc}", parent=self.app)
            return
        self._atualizar_lista_pacientes()
        self.frame_novo_paciente.pack_forget()
        item = fd.listar_pacientes(self.db, str(id_paciente))
        paciente = next(
            (p for p in item if int(p["id_paciente"]) == id_paciente),
            None
        )
        if paciente:
            self._mostrar_historico_paciente(paciente)
        else:
            self._mostrar_lista_pacientes()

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
            topo, text=f'Histórico de fichas — {paciente["nome"]}',
            text_color=tema.TEXTO, font=tema.fonte(20, "bold"), anchor="w"
        ).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(
            topo, text="＋ Nova ficha", command=self._nova_ficha_para_paciente,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=130
        ).pack(side="right")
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

        rodape = ctk.CTkFrame(area, fg_color="transparent")
        rodape.pack(fill="x", padx=18, pady=(0, 12))
        ctk.CTkButton(
            rodape, text="Abrir ficha selecionada", command=self._abrir_ficha_selecionada,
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
        try:
            return date.fromisoformat(str(valor)[:10]).strftime("%d/%m/%Y")
        except (TypeError, ValueError):
            return str(valor or "—")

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
        self._mostrar_formulario(ficha)

    def _nova_ficha_para_paciente(self):
        self.id_ficha_dieta = None
        self.preparacoes = {
            label: meta for label, meta in self.preparacoes.items()
            if not meta.get("snapshot")
        }
        self._mostrar_formulario(None)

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

    def _mostrar_formulario(self, ficha=None):
        self.app.limpar_area_principal()
        if ficha:
            self.id_ficha_dieta = int(ficha["id_ficha_dieta"])
            self.id_paciente = ficha.get("id_paciente")
        else:
            self.id_ficha_dieta = None
            self.id_paciente = int(self.paciente_atual["id_paciente"]) if self.paciente_atual else None

        area = self.app.area_principal
        topo = ctk.CTkFrame(area, fg_color="transparent")
        topo.pack(fill="x", padx=18, pady=(10, 2))
        ctk.CTkButton(
            topo, text="← Histórico do paciente",
            command=self._voltar_historico_com_confirmacao,
            fg_color=tema.SUAVE, hover_color=tema.SUAVE, width=160
        ).pack(side="left", padx=(0, 10))
        subtitulo = "Editar ficha salva" if ficha else "Nova ficha de dieta"
        ctk.CTkLabel(
            topo, text=subtitulo, text_color=tema.TEXTO, font=tema.fonte(18, "bold")
        ).pack(side="left")
        tema.cabecalho_pagina(
            area, "Ficha clínica de dieta",
            "Preencha as oito etapas do atendimento. A ficha é vinculada ao paciente e pode ser exportada novamente."
        ).pack(fill="x", padx=20, pady=(2, 5))

        self.tabs = ctk.CTkTabview(
            area, segmented_button_selected_color=tema.VERDE_CLARO,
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
        self.exam_rows = []
        self.combinados = []
        self.meals = []
        for titulo, montar in paginas:
            aba = self.tabs.add(titulo)
            scroll = ctk.CTkScrollableFrame(aba, fg_color="transparent")
            scroll.pack(fill="both", expand=True, padx=6, pady=6)
            self.paginas[titulo] = scroll
            montar(scroll)

        rodape = ctk.CTkFrame(area, fg_color="transparent")
        rodape.pack(fill="x", padx=18, pady=(0, 12))
        ctk.CTkButton(
            rodape, text="Salvar ficha", command=self.salvar,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=130
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            rodape, text="Exportar DOCX", command=self.exportar_docx,
            fg_color=tema.AZUL, hover_color=tema.AZUL_HOVER, width=130
        ).pack(side="left", padx=6)
        ctk.CTkButton(
            rodape, text="Exportar PDF", command=self.exportar_pdf,
            fg_color=tema.AZUL, hover_color=tema.AZUL_HOVER, width=130
        ).pack(side="left", padx=6)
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
        elif self.paciente_atual:
            self._preencher_paciente_atual(self.paciente_atual)
        self._assinatura_salva = self._assinatura_formulario()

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
        if atual is None or salvo is None or atual != salvo:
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
        campo = ctk.CTkEntry(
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
        nascimento = str(item.get("data_nascimento") or "").strip()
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

    def _montar_identificacao(self, master):
        sec = self._secao(master, "Paciente e atendimento",
                          "Selecione um paciente já cadastrado ou informe o nome completo. A seleção preserva o vínculo pelo ID.")
        bloco, self.cb_paciente = self._campo(sec, "Buscar paciente cadastrado", "Digite ou selecione um paciente", 520)
        self.cb_paciente.destroy()
        self.cb_paciente = ctk.CTkComboBox(
            bloco, values=[], width=520, command=self._selecionar_paciente,
            fg_color=tema.BRANCO, border_color=tema.BORDA,
            text_color=tema.TEXTO, dropdown_fg_color=tema.BRANCO
        )
        self.cb_paciente.pack(fill="x")
        bloco.pack(fill="x", padx=4, pady=4)
        grade = ctk.CTkFrame(sec, fg_color="transparent")
        grade.pack(fill="x", padx=4, pady=4)
        campos = [
            ("Nome completo", "Nome do paciente", 350),
            ("Data do atendimento", "AAAA-MM-DD", 155),
            ("Horário do atendimento", "HH:MM", 105),
            ("Idade", "Anos", 85),
        ]
        self.e_nome = self.e_data = self.e_hora_atendimento = self.e_idade = None
        self._nome_vinculado = getattr(self, "_nome_vinculado", "")
        self._bloqueia_nome = False
        for idx, (rotulo, placeholder, width) in enumerate(campos):
            valor_inicial = date.today().isoformat() if rotulo.startswith("Data") else (
                datetime.now().strftime("%H:%M") if rotulo.startswith("Horário") else ""
            )
            box, entry = self._campo(grade, rotulo, placeholder, width, valor_inicial)
            box.grid(row=0, column=idx, sticky="ew", padx=5, pady=4)
            if rotulo == "Nome completo":
                self.e_nome = entry
            elif rotulo.startswith("Data"):
                self.e_data = entry
            elif rotulo.startswith("Horário"):
                self.e_hora_atendimento = entry
            else:
                self.e_idade = entry
        self.e_nome.bind("<KeyRelease>", self._desvincular_paciente_se_nome_mudar, add="+")
        for col in range(4):
            grade.grid_columnconfigure(col, weight=1)
        linha = ctk.CTkFrame(sec, fg_color="transparent")
        linha.pack(fill="x", padx=4, pady=4)
        ctk.CTkLabel(linha, text="Gênero", font=tema.fonte(11, "bold"),
                     text_color=tema.VERDE_ESC).pack(side="left", padx=(5, 8))
        self.cb_genero = ctk.CTkComboBox(
            linha, values=["Feminino", "Masculino", "Outro", "Prefere não informar"],
            width=210, fg_color=tema.BRANCO, border_color=tema.BORDA
        )
        self.cb_genero.set("Prefere não informar")
        self.cb_genero.pack(side="left", padx=4)
        ctk.CTkLabel(linha, text="Cor/raça", font=tema.fonte(11, "bold"),
                     text_color=tema.VERDE_ESC).pack(side="left", padx=(18, 8))
        self.cb_cor = ctk.CTkComboBox(
            linha, values=["Branca", "Preta", "Parda", "Amarela", "Indígena", "Prefere não informar"],
            width=230, fg_color=tema.BRANCO, border_color=tema.BORDA
        )
        self.cb_cor.set("Prefere não informar")
        self.cb_cor.pack(side="left", padx=4)

        sec = self._secao(master, "Antropometria")
        grade = ctk.CTkFrame(sec, fg_color="transparent")
        grade.pack(fill="x")
        self.antropometria = {}
        specs = (
            ("peso_kg", "Peso atual (kg)"), ("altura_cm", "Altura (cm)"),
            ("imc", "IMC (kg/m²)"), ("circunferencia_cintura_cm", "Cintura (cm)"),
            ("circunferencia_braco_cm", "Braço (cm)"), ("circunferencia_panturrilha_cm", "Panturrilha (cm)"),
            ("dobras_cutaneas_mm", "Dobras cutâneas (mm)"), ("outras_medidas", "Outras medidas"),
        )
        for idx, (key, label) in enumerate(specs):
            box, entry = self._campo(grade, label, "", 205)
            box.grid(row=idx // 4, column=idx % 4, sticky="ew", padx=5, pady=4)
            self.antropometria[key] = entry
        for col in range(4):
            grade.grid_columnconfigure(col, weight=1)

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
        nascimento = str(paciente.get("data_nascimento") or "").strip()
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
        bloco, outro = self._campo(sec, "Outro", "Descreva outras doenças/complicações", 620)
        bloco.pack(fill="x", padx=5, pady=4)
        return variaveis, outro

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
            f'Deseja desvincular "{nome}" deste paciente?\\n\\n'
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
                f'"{nome}" foi removido do cadastro do paciente.\\n{detalhe}',
                parent=self.app
            )
        except Exception as exc:
            messagebox.showerror(
                "Desvincular anexo",
                f"Não foi possível remover o vínculo do arquivo.\\n\\n{exc}",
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
        sec = self._secao(master, "Metas nutricionais",
                          "As metas são definidas pelo nutricionista conforme avaliação e necessidades individuais.")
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
        for idx, (key, label) in enumerate(campos):
            bloco, entry = self._campo(grade, label, "", 210)
            bloco.grid(row=idx // 4, column=idx % 4, sticky="ew", padx=5, pady=4)
            self.meta_entries[key] = entry
        for col in range(4):
            grade.grid_columnconfigure(col, weight=1)
        bloco, self.t_meta_observacoes = self._texto(sec, "Observações e justificativa das metas", 3, 900)
        bloco.pack(fill="x", padx=5, pady=4)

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
            "genero": self.cb_genero.get().strip(),
            "cor_raca": self.cb_cor.get().strip(),
            "hora_atendimento": self.e_hora_atendimento.get().strip(),
            **{key: widget.get().strip() for key, widget in self.antropometria.items()},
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
        self.e_data.insert(0, ficha.get("data_atendimento") or date.today().isoformat())
        self.e_hora_atendimento.delete(0, "end")
        self.e_hora_atendimento.insert(0, identificacao.get("hora_atendimento") or "")
        for chave, campo in self.antropometria.items():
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

    def salvar(self):
        try:
            dados = self._coletar()
            self.id_ficha_dieta = fd.salvar_ficha_dieta(
                self.db, dados, self.id_ficha_dieta
            )
            self._assinatura_salva = self._assinatura_formulario()
            self.lbl_status.configure(
                text=f'Ficha salva · registro {self.id_ficha_dieta} · {datetime.now().strftime("%H:%M:%S")}',
                text_color=tema.VERDE
            )
            return self.id_ficha_dieta
        except Exception as exc:
            messagebox.showerror("Ficha clínica de dieta", str(exc), parent=self.app)
            return None

    def exportar_docx(self):
        identificador = self.salvar()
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
        identificador = self.salvar()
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
        janela = ctk.CTkToplevel(self.app)
        janela.title("Nova ficha técnica clínica")
        janela.geometry("900x760")
        janela.minsize(720, 600)
        janela.transient(self.app)
        janela.grab_set()
        titulo = ctk.CTkFrame(janela, fg_color="transparent")
        titulo.pack(fill="x", padx=14, pady=(12, 5))
        ctk.CTkLabel(
            titulo, text="Cadastro de preparação clínica",
            font=tema.fonte(18, "bold"), text_color=tema.VERDE_ESC
        ).pack(side="left")
        scroll = ctk.CTkScrollableFrame(janela, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=10, pady=4)
        grade = ctk.CTkFrame(scroll, fg_color="transparent")
        grade.pack(fill="x")
        bloco, nome = self._campo(grade, "Nome da preparação", "", 360)
        bloco.grid(row=0, column=0, sticky="ew", padx=5, pady=4)
        bloco, categoria = self._campo(grade, "Categoria", "Ex.: prato principal", 200)
        bloco.grid(row=0, column=1, sticky="ew", padx=5, pady=4)
        bloco, rendimento = self._campo(grade, "Rendimento (porções)", "Ex.: 4", 150)
        bloco.grid(row=0, column=2, sticky="ew", padx=5, pady=4)
        bloco, rendimento_texto = self._campo(grade, "Rendimento descrito", "Ex.: 4 porções de 120 g", 380)
        bloco.grid(row=1, column=0, columnspan=2, sticky="ew", padx=5, pady=4)
        bloco, descricao = self._texto(scroll, "Descrição", 2, 820)
        bloco.pack(fill="x", padx=5, pady=4)
        bloco, modo = self._texto(scroll, "Modo de preparo", 4, 820)
        bloco.pack(fill="x", padx=5, pady=4)

        sec = self._secao(scroll, "Ingredientes da TBCA",
                          "Informe a quantidade em gramas e a medida caseira correspondente. Não há vínculo com produto, preço ou estoque.")
        ingredientes_frame = ctk.CTkFrame(sec, fg_color="transparent")
        ingredientes_frame.pack(fill="x")
        linhas_ingredientes = []

        def adicionar_ingrediente():
            card = ctk.CTkFrame(ingredientes_frame, fg_color=tema.FUNDO, corner_radius=8)
            card.pack(fill="x", padx=4, pady=4)
            busca = ctk.CTkEntry(card, placeholder_text="Pesquisar alimento na TBCA", width=260)
            busca.grid(row=0, column=0, padx=4, pady=7)
            resultados = ctk.CTkComboBox(card, values=[], width=370, fg_color=tema.BRANCO)
            resultados.grid(row=0, column=1, padx=4, pady=7)
            quantidade = ctk.CTkEntry(card, placeholder_text="Quantidade (g)", width=120)
            quantidade.grid(row=0, column=2, padx=4, pady=7)
            medida = ctk.CTkEntry(card, placeholder_text="Medida caseira", width=190)
            medida.grid(row=0, column=3, padx=4, pady=7)
            linha = {"card": card, "busca": busca, "resultados": resultados,
                     "quantidade": quantidade, "medida": medida, "mapa": {}}

            def pesquisar():
                try:
                    itens = fd.pesquisar_tbca(self.db, busca.get().strip(), 60)
                    mapa = {
                        f'{x["alimento"]} · {x["id_tbca"]}': x["id_tbca"] for x in itens
                    }
                    linha["mapa"] = mapa
                    resultados.configure(values=list(mapa))
                    if mapa:
                        resultados.set(next(iter(mapa)))
                    else:
                        resultados.set("")
                        messagebox.showinfo("TBCA", "Nenhum alimento encontrado para a busca.", parent=janela)
                except Exception as exc:
                    messagebox.showerror("TBCA", str(exc), parent=janela)

            ctk.CTkButton(card, text="Buscar", width=65, command=pesquisar).grid(
                row=0, column=4, padx=3, pady=7
            )
            ctk.CTkButton(
                card, text="×", width=30, fg_color=tema.LARANJA,
                command=lambda row=linha: remover_ingrediente(row)
            ).grid(row=0, column=5, padx=3, pady=7)
            linhas_ingredientes.append(linha)

        def remover_ingrediente(linha):
            linha["card"].destroy()
            if linha in linhas_ingredientes:
                linhas_ingredientes.remove(linha)

        ctk.CTkButton(
            sec, text="＋ Adicionar ingrediente", command=adicionar_ingrediente,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER
        ).pack(anchor="w", padx=5, pady=6)
        adicionar_ingrediente()

        botoes = ctk.CTkFrame(janela, fg_color="transparent")
        botoes.pack(fill="x", padx=14, pady=12)

        def salvar_preparacao():
            try:
                ingredientes = []
                for linha in linhas_ingredientes:
                    rotulo = linha["resultados"].get().strip()
                    tbca_id = linha["mapa"].get(rotulo)
                    if not tbca_id:
                        continue
                    quantidade = linha["quantidade"].get().strip()
                    if not quantidade:
                        raise fd.ErroFichaDieta("Informe a quantidade em gramas de todos os ingredientes selecionados.")
                    ingredientes.append({
                        "tbca_id": tbca_id, "quantidade_g": quantidade,
                        "medida_caseira": linha["medida"].get().strip(),
                    })
                fd.salvar_preparacao(
                    self.db, nome.get(), categoria.get(), rendimento.get(),
                    ingredientes, descricao.get("1.0", "end-1c"),
                    modo.get("1.0", "end-1c"), rendimento_texto.get()
                )
                janela.destroy()
                self._atualizar_catalogo_preparacoes()
                messagebox.showinfo(
                    "Preparação cadastrada",
                    "A nova preparação clínica está disponível para a montagem da dieta.",
                    parent=self.app
                )
            except Exception as exc:
                messagebox.showerror("Salvar preparação", str(exc), parent=janela)

        ctk.CTkButton(
            botoes, text="Salvar preparação", command=salvar_preparacao,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=155
        ).pack(side="left", padx=4)
        ctk.CTkButton(
            botoes, text="Cancelar", command=janela.destroy,
            fg_color=tema.SUAVE, width=100
        ).pack(side="left", padx=4)
