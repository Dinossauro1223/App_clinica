# -*- coding: utf-8 -*-
"""Editor administrativo de características nutricionais e recomendações por faixa etária."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk

import mapa_db as mdb
import tema


class JanelaCaracteristicasNutricionais(ctk.CTkToplevel):
    """Cadastro versionável de orientações nutricionais; nunca grava metas no paciente."""

    OPERACOES = ("Adicionar característica", "Editar característica")
    UNIDADES = {
        "kcal": ("kcal/kg/dia", "kcal/dia"),
        "proteina": ("g/kg/dia", "g/dia"),
        "carboidrato": ("g/kg/dia", "g/dia", "% VET"),
        "fibras": ("g/dia", "g/1000 kcal", "g/kg/dia"),
    }

    def __init__(self, master, db_path):
        super().__init__(master)
        self.db_path = db_path
        self.title("Características nutricionais — NutriLab")
        self.geometry("1040x820")
        self.minsize(860, 650)
        self.transient(master)
        self.configure(fg_color=tema.FUNDO)
        self.grab_set()
        self._linhas_faixas = []
        self._caracteristicas = []
        self._id_caracteristica = None
        self._montar()
        self._adicionar_faixa()
        self._atualizar_catalogo()

    def _montar(self):
        topo = ctk.CTkFrame(self, fg_color="transparent")
        topo.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(
            topo, text="CARACTERÍSTICAS NUTRICIONAIS",
            font=tema.fonte(18, "bold"), text_color=tema.VERDE,
        ).pack(side="left")
        ctk.CTkButton(
            topo, text="Fechar", width=90, command=self.destroy,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        ).pack(side="right")

        corpo = ctk.CTkScrollableFrame(self, fg_color="transparent")
        corpo.pack(fill="both", expand=True, padx=12, pady=(0, 6))

        seletor = tema.cartao(corpo)
        seletor.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(seletor, text="1. Operação", font=tema.fonte(13, "bold"),
                     text_color=tema.VERDE_ESC).pack(anchor="w", padx=14, pady=(12, 4))
        linha = ctk.CTkFrame(seletor, fg_color="transparent")
        linha.pack(fill="x", padx=12, pady=(0, 12))
        self.cb_operacao = ctk.CTkOptionMenu(
            linha, values=list(self.OPERACOES), command=self._operacao_mudou,
            fg_color=tema.VERDE, button_color=tema.VERDE,
            button_hover_color=tema.VERDE_HOVER, width=240,
        )
        self.cb_operacao.set(self.OPERACOES[0])
        self.cb_operacao.pack(side="left", padx=(0, 12))
        self.cb_caracteristica = ctk.CTkComboBox(
            linha, values=[""], state="readonly", width=360,
            command=self._caracteristica_selecionada,
        )
        self.cb_caracteristica.set("")
        self.cb_caracteristica.pack(side="left")
        self.cb_caracteristica.configure(state="disabled")

        self.card_identificacao = tema.cartao(corpo)
        self.card_identificacao.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(self.card_identificacao, text="2. Identificação da característica",
                     font=tema.fonte(13, "bold"), text_color=tema.VERDE_ESC).pack(
                         anchor="w", padx=14, pady=(12, 4))
        grade = ctk.CTkFrame(self.card_identificacao, fg_color="transparent")
        grade.pack(fill="x", padx=12, pady=(0, 6))
        grade.grid_columnconfigure((0, 1, 2), weight=1)
        self.e_codigo = self._campo(grade, 0, 0, "Código interno", "Ex.: dm2, has, drc_pediatrica")
        self.e_sigla = self._campo(grade, 0, 1, "Sigla exibida", "Ex.: DM, HAS, DRC")
        self.e_nome = self._campo(grade, 0, 2, "Nome completo", "Ex.: Diabetes mellitus")
        self.t_legenda = self._texto(
            self.card_identificacao, "Legenda geral",
            "Explique como a característica deve orientar a avaliação, ressalvas e situações em que não se aplica.",
            height=82,
        )
        self.var_ativo = tk.IntVar(value=1)
        ctk.CTkCheckBox(
            self.card_identificacao, text="Característica ativa e disponível no Mapa",
            variable=self.var_ativo,
        ).pack(anchor="w", padx=14, pady=(0, 12))

        self.card_faixas = tema.cartao(corpo)
        self.card_faixas.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(
            self.card_faixas, text="3. Recomendações por faixa etária",
            font=tema.fonte(13, "bold"), text_color=tema.VERDE_ESC,
        ).pack(anchor="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(
            self.card_faixas,
            text=("Adicione uma linha para cada intervalo de idade. Os campos numéricos são opcionais: "
                  "deixe-os vazios quando a diretriz não trouxer uma faixa quantitativa. "
                  "A recomendação é exibida para revisão profissional e não altera automaticamente as metas do paciente."),
            font=tema.fonte(11), text_color=tema.SUAVE, wraplength=920, justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 8))
        self.area_faixas = ctk.CTkFrame(self.card_faixas, fg_color="transparent")
        self.area_faixas.pack(fill="x", padx=6)
        ctk.CTkButton(
            self.card_faixas, text="＋ Adicionar faixa etária",
            command=self._adicionar_faixa, fg_color=tema.SUAVE,
            hover_color=tema.BORDA, text_color=tema.TEXTO,
        ).pack(anchor="w", padx=14, pady=(4, 10))

        self.lbl_status = ctk.CTkLabel(self, text="", text_color=tema.SUAVE,
                                       wraplength=960, justify="left")
        self.lbl_status.pack(fill="x", padx=20, pady=(0, 5))
        botoes = ctk.CTkFrame(self, fg_color="transparent")
        botoes.pack(fill="x", padx=18, pady=(0, 14))
        ctk.CTkButton(
            botoes, text="Salvar característica", command=self._salvar,
            fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER, width=190,
        ).pack(side="left")
        ctk.CTkButton(
            botoes, text="Limpar formulário", command=self._limpar,
            fg_color=tema.SUAVE, hover_color=tema.BORDA, text_color=tema.TEXTO,
        ).pack(side="left", padx=8)

    def _campo(self, pai, linha, coluna, titulo, dica, largura=230):
        quadro = ctk.CTkFrame(pai, fg_color="transparent")
        quadro.grid(row=linha, column=coluna, sticky="ew", padx=5, pady=5)
        ctk.CTkLabel(quadro, text=titulo, font=tema.fonte(11, "bold"),
                     text_color=tema.TEXTO).pack(anchor="w", pady=(0, 3))
        campo = ctk.CTkEntry(quadro, placeholder_text=dica, width=largura)
        campo.pack(fill="x")
        return campo

    def _texto(self, pai, titulo, dica, height=72):
        quadro = ctk.CTkFrame(pai, fg_color="transparent")
        quadro.pack(fill="x", padx=12, pady=5)
        ctk.CTkLabel(quadro, text=titulo, font=tema.fonte(11, "bold"),
                     text_color=tema.TEXTO).pack(anchor="w", pady=(0, 3))
        ctk.CTkLabel(
            quadro, text=dica, font=tema.fonte(10),
            text_color=tema.SUAVE, wraplength=900, justify="left",
        ).pack(anchor="w", pady=(0, 3))
        campo = ctk.CTkTextbox(quadro, height=height, border_width=1, border_color=tema.BORDA)
        campo.pack(fill="x")
        return campo

    @staticmethod
    def _texto_valor(widget):
        return widget.get("1.0", "end-1c").strip()

    @staticmethod
    def _definir_texto(widget, valor):
        widget.delete("1.0", "end")
        if valor not in (None, ""):
            widget.insert("1.0", str(valor))

    @staticmethod
    def _definir_entry(widget, valor):
        widget.delete(0, "end")
        if valor not in (None, ""):
            widget.insert(0, str(valor))

    def _atualizar_catalogo(self):
        self._caracteristicas = mdb.listar_caracteristicas_nutricionais(
            self.db_path, apenas_ativas=False
        )
        self._por_rotulo = {
            f'{item["sigla"]} — {item["nome"]}': item for item in self._caracteristicas
        }
        self.cb_caracteristica.configure(values=list(self._por_rotulo))
        if self.cb_operacao.get() == "Editar característica":
            atual = self.cb_caracteristica.get()
            self.cb_caracteristica.configure(state="readonly")
            if atual in self._por_rotulo:
                self._caracteristica_selecionada(atual)
            elif self._por_rotulo:
                primeiro = next(iter(self._por_rotulo))
                self.cb_caracteristica.set(primeiro)
                self._caracteristica_selecionada(primeiro)

    def _operacao_mudou(self, operacao):
        editar = operacao == "Editar característica"
        self.cb_caracteristica.configure(state="readonly" if editar else "disabled")
        if editar:
            self._atualizar_catalogo()
        else:
            self.cb_caracteristica.set("")
            self._limpar()

    def _caracteristica_selecionada(self, rotulo):
        item = self._por_rotulo.get(rotulo)
        if not item:
            return
        self._limpar(preservar_catalogo=True)
        self._id_caracteristica = item["id_caracteristica"]
        self.e_codigo.insert(0, item["codigo"])
        self.e_sigla.insert(0, item["sigla"])
        self.e_nome.insert(0, item["nome"])
        self._definir_texto(self.t_legenda, item.get("legenda"))
        self.var_ativo.set(int(bool(item.get("ativo", 1))))
        legado = bool(item.get("campo_legado"))
        # O código é a chave persistida no histórico; a sigla visível pode ser editada
        # apenas nas características personalizadas.
        self.e_codigo.configure(state="disabled")
        self.e_sigla.configure(state="disabled" if legado else "normal")
        faixas = mdb.listar_faixas_caracteristica(self.db_path, item["id_caracteristica"])
        for faixa in faixas:
            self._adicionar_faixa(faixa)

    def _adicionar_faixa(self, dados=None):
        dados = dict(dados or {})
        indice = len(self._linhas_faixas) + 1
        card = ctk.CTkFrame(
            self.area_faixas, fg_color=tema.FUNDO, border_width=1,
            border_color=tema.BORDA, corner_radius=10,
        )
        card.pack(fill="x", padx=8, pady=6)
        topo = ctk.CTkFrame(card, fg_color="transparent")
        topo.pack(fill="x", padx=10, pady=(8, 2))
        titulo = ctk.CTkLabel(topo, text=f"Faixa etária {indice}",
                              font=tema.fonte(12, "bold"), text_color=tema.VERDE)
        titulo.pack(side="left")
        linha = ctk.CTkFrame(card, fg_color="transparent")
        linha.pack(fill="x", padx=8, pady=4)
        idade_min = self._campo(linha, 0, 0, "Idade mínima (anos)", "Ex.: 18", 110)
        idade_max = self._campo(linha, 0, 1, "Idade máxima (anos)", "Ex.: 59", 110)
        _ = linha.grid_columnconfigure((0, 1), weight=1)
        self._definir_entry(idade_min, dados.get("idade_min_anos"))
        self._definir_entry(idade_max, dados.get("idade_max_anos"))

        quadro_citacao = ctk.CTkFrame(card, fg_color="transparent")
        quadro_citacao.pack(fill="x", padx=12, pady=4)
        ctk.CTkLabel(quadro_citacao, text="Citação curta", font=tema.fonte(11, "bold"),
                     text_color=tema.TEXTO).pack(anchor="w", pady=(0, 3))
        ref_citacao = ctk.CTkEntry(quadro_citacao, placeholder_text="Ex.: (KDIGO, 2024)")
        ref_citacao.pack(fill="x")
        self._definir_entry(ref_citacao, dados.get("referencia_citacao"))
        ctk.CTkLabel(
            card,
            text="Esta citação curta aparece junto da recomendação na evolução; a referência ABNT completa e o link entram no acervo bibliográfico do programa.",
            font=tema.fonte(10), text_color=tema.SUAVE, wraplength=900, justify="left",
        ).pack(anchor="w", padx=12, pady=(1, 4))

        legenda = self._texto(
            card, "Legenda desta faixa etária",
            "Explique a recomendação e em quais situações ela se aplica ou não se aplica.", 72,
        )
        self._definir_texto(legenda, dados.get("legenda"))

        abnt = self._texto(card, "Referência completa em ABNT",
                           "Cole a referência completa conforme ABNT.", 68)
        self._definir_texto(abnt, dados.get("referencia_abnt"))
        quadro_url = ctk.CTkFrame(card, fg_color="transparent")
        quadro_url.pack(fill="x", padx=12, pady=4)
        ctk.CTkLabel(quadro_url, text="Link da referência", font=tema.fonte(11, "bold"),
                     text_color=tema.TEXTO).pack(anchor="w", pady=(0, 3))
        url = ctk.CTkEntry(quadro_url, placeholder_text="https://...")
        url.pack(fill="x")
        self._definir_entry(url, dados.get("referencia_url"))

        tabela = ctk.CTkFrame(card, fg_color="transparent")
        tabela.pack(fill="x", padx=12, pady=(6, 8))
        tabela.grid_columnconfigure((0, 1), weight=1)
        campos = {}
        rotulos = (
            ("kcal", "Energia (kcal)", self.UNIDADES["kcal"]),
            ("proteina", "Proteína", self.UNIDADES["proteina"]),
            ("carboidrato", "Carboidratos", self.UNIDADES["carboidrato"]),
            ("fibras", "Fibras", self.UNIDADES["fibras"]),
        )
        for idx, (chave, titulo_campo, unidades) in enumerate(rotulos):
            quadro = ctk.CTkFrame(tabela, fg_color="transparent")
            quadro.grid(row=idx // 2, column=idx % 2, sticky="ew", padx=4, pady=4)
            ctk.CTkLabel(quadro, text=titulo_campo, font=tema.fonte(11, "bold"),
                         text_color=tema.TEXTO).pack(anchor="w", pady=(0, 3))
            faixa = ctk.CTkFrame(quadro, fg_color="transparent")
            faixa.pack(fill="x")
            minimo = ctk.CTkEntry(faixa, width=75, placeholder_text="Mín.")
            minimo.pack(side="left", padx=(0, 4))
            maximo = ctk.CTkEntry(faixa, width=75, placeholder_text="Máx.")
            maximo.pack(side="left", padx=(0, 6))
            unidade = ctk.CTkOptionMenu(
                faixa, values=list(unidades), width=130,
                fg_color=tema.VERDE, button_color=tema.VERDE,
                button_hover_color=tema.VERDE_HOVER,
            )
            unidade.set(dados.get(f"{chave}_unidade") or unidades[0])
            unidade.pack(side="left")
            self._definir_entry(minimo, dados.get(f"{chave}_min"))
            self._definir_entry(maximo, dados.get(f"{chave}_max"))
            campos[chave] = (minimo, maximo, unidade)

        def remover():
            if card in self._linhas_faixas:
                self._linhas_faixas.remove(card)
            card.destroy()
            self._renumerar_faixas()

        ctk.CTkButton(
            topo, text="Remover faixa", width=110, height=28,
            command=remover, fg_color=tema.SUAVE, hover_color=tema.BORDA,
            text_color=tema.TEXTO,
        ).pack(side="right")

        self._linhas_faixas.append(card)
        card._dados_faixa = {
            "idade_min_anos": idade_min, "idade_max_anos": idade_max,
            "referencia_citacao": ref_citacao, "referencia_abnt": abnt,
            "referencia_url": url, "legenda": legenda, "nutrientes": campos,
        }
        self._renumerar_faixas()

    def _renumerar_faixas(self):
        for indice, card in enumerate(self._linhas_faixas, start=1):
            for filho in card.winfo_children():
                if isinstance(filho, ctk.CTkFrame):
                    labels = [w for w in filho.winfo_children() if isinstance(w, ctk.CTkLabel)]
                    if labels and labels[0].cget("text").startswith("Faixa etária"):
                        labels[0].configure(text=f"Faixa etária {indice}")
                        break

    def _limpar(self, preservar_catalogo=False):
        for card in getattr(self, "_linhas_faixas", []):
            card.destroy()
        self._linhas_faixas = []
        self._id_caracteristica = None
        for campo in (self.e_codigo, self.e_sigla, self.e_nome):
            campo.configure(state="normal")
            campo.delete(0, "end")
        self._definir_texto(self.t_legenda, "")
        self.var_ativo.set(1)
        if not preservar_catalogo:
            self._adicionar_faixa()

    def _coletar(self):
        faixas = []
        for card in self._linhas_faixas:
            campos = card._dados_faixa
            dados = {
                "idade_min_anos": campos["idade_min_anos"].get().strip(),
                "idade_max_anos": campos["idade_max_anos"].get().strip(),
                "referencia_citacao": campos["referencia_citacao"].get().strip(),
                "referencia_abnt": self._texto_valor(campos["referencia_abnt"]),
                "referencia_url": campos["referencia_url"].get().strip(),
                "legenda": self._texto_valor(campos["legenda"]),
            }
            for chave, (minimo, maximo, unidade) in campos["nutrientes"].items():
                dados[f"{chave}_min"] = minimo.get().strip()
                dados[f"{chave}_max"] = maximo.get().strip()
                dados[f"{chave}_unidade"] = unidade.get()
            faixas.append(dados)
        return faixas

    def _salvar(self):
        dados = {
            "id_caracteristica": self._id_caracteristica,
            "codigo": self.e_codigo.get().strip().lower(),
            "sigla": self.e_sigla.get().strip().upper(),
            "nome": self.e_nome.get().strip(),
            "legenda": self._texto_valor(self.t_legenda),
            "ativo": self.var_ativo.get(),
        }
        try:
            salvo_id = mdb.salvar_caracteristica_nutricional(
                self.db_path, dados, self._coletar()
            )
        except (ValueError, TypeError) as exc:
            self.lbl_status.configure(text=str(exc), text_color=tema.ERRO)
            return
        self.lbl_status.configure(
            text="Característica e faixas etárias salvas. As recomendações serão exibidas como referência para revisão, sem alterar metas dos pacientes.",
            text_color=tema.VERDE,
        )
        self._atualizar_catalogo()
        if self.cb_operacao.get() == "Adicionar característica":
            self._limpar()
        else:
            item = next((x for x in self._caracteristicas if x["id_caracteristica"] == salvo_id), None)
            if item:
                rotulo = f'{item["sigla"]} — {item["nome"]}'
                self.cb_caracteristica.set(rotulo)
                self._caracteristica_selecionada(rotulo)

