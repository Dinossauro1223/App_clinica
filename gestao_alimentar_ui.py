# -*- coding: utf-8 -*-
"""Interface desktop da Gestão alimentar (Fichas técnicas)."""
from __future__ import annotations

import os
import io
import uuid
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from ui_textbox import AutoGrowTextbox

import gestao_alimentar_db as ga
import refeicoes_db as rdb
import integracao_mobile as im
from mobile.desktop_api_dialog import abrir_dialogo_conexao_http
from mobile.desktop_http_almox import sincronizar_catalogo_almox_http
from mobile.desktop_http_transfers import importar_movimentos_cozinha_http
from mobile.desktop_http_menu import publicar_menu_dia_http, importar_registros_producao_http
from mobile.desktop_http_refeicoes import carregar_relatorio_refeicoes_http, alterar_autorizacao_refeicao_http
import ui_workers
import tema
import nutrientes_ui
import perf_monitor

VERDE_ESC = tema.VERDE_ESC
VERDE = tema.VERDE
VERDE_HOVER = tema.VERDE_HOVER
LARANJA = tema.LARANJA
CINZA = tema.SUAVE
UNIDADES = ["g", "kg", "mg", "ml", "L", "un"]
CATEGORIAS = ["Salada", "Acompanhamento", "Prato principal", "Guarnição", "Sobremesa", "Suco", "Preparação", "Outra"]

CATEGORIAS_MENU_PRINCIPAIS = [
    ("Saladas", "salada"), ("Entradas", "entrada"),
    ("Prato principal", "prato_principal"), ("Acompanhamentos", "acompanhamento"),
    ("Sobremesas", "sobremesa"), ("Suco/fruta", "suco_fruta"),
]


def _categorias_menu(refeicao):
    if refeicao in ("almoco", "jantar"):
        return CATEGORIAS_MENU_PRINCIPAIS
    return [("Geral", "geral")]


def _rotulo_categoria_menu(refeicao, categoria):
    return next((rotulo for rotulo, valor in _categorias_menu(refeicao) if valor == categoria),
                "Sem categoria" if not categoria else str(categoria))



def _fmt_num(valor, casas=2):
    if valor is None:
        return "—"
    try:
        return (f"{float(valor):,.{casas}f}").replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return str(valor)


def _fmt_brl(valor):
    return "—" if valor is None else "R$ " + _fmt_num(valor, 2)


def _btn(master, texto, comando, largura=145, cor=VERDE, hover=VERDE_HOVER):
    return ctk.CTkButton(
        master, text=texto, command=comando, width=largura, height=tema.ALTURA_CONTROLE,
        corner_radius=tema.RAIO_CONTROLE, fg_color=cor, hover_color=hover,
        font=tema.fonte(12, "bold")
    )


def _tree(master, definicoes, altura=12):
    cols = [x[0] for x in definicoes]
    frame = ctk.CTkFrame(master, fg_color="transparent")
    try:
        tema.aplicar_tema_ttk(frame.winfo_toplevel())
    except Exception:
        pass
    tree = ttk.Treeview(frame, columns=cols, show="headings", height=altura,
                        selectmode="browse", style="Treeview")
    tree.tag_configure("linha_par", background=tema.cor_atual(tema.FUNDO),
                       foreground=tema.cor_atual(tema.TEXTO))
    tree.tag_configure("linha_impar", background=tema.cor_atual(tema.BRANCO),
                       foreground=tema.cor_atual(tema.TEXTO))
    for key, titulo, largura, ancora in definicoes:
        tree.heading(key, text=titulo)
        tree.column(key, width=largura, minwidth=max(48, min(largura, 72)), anchor=ancora, stretch=True)
    sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    return frame, tree


class _PainelJanela(ctk.CTkFrame):
    """Container compatível com diálogos antigos, agora hospedado em uma guia lateral."""

    def __init__(self, app, titulo, largura=560):
        # Alguns diálogos da Gestão Alimentar abrem outro editor dentro do painel atual.
        # Nesses casos, o master é um frame e o dono do painel está em master.app.
        hospedeiro = app
        visitados = set()
        while hospedeiro is not None and id(hospedeiro) not in visitados:
            visitados.add(id(hospedeiro))
            if hasattr(hospedeiro, "abrir_painel_lateral"):
                break
            proximo = getattr(hospedeiro, "app", None)
            if proximo is None or proximo is hospedeiro:
                break
            hospedeiro = proximo
        self.app = hospedeiro if hospedeiro is not None else app
        self._painel_externo = bool(self.app and hasattr(self.app, "abrir_painel_lateral"))
        if self._painel_externo:
            abrir = getattr(self.app, "abrir_painel_modal", self.app.abrir_painel_lateral)
            self._painel_frame = abrir(titulo, lambda: None, largura=largura)
            pai = self._painel_frame
        else:
            self._painel_frame = None
            pai = getattr(app, "area_principal", app)
        super().__init__(pai, fg_color="transparent")
        self.pack(fill="both", expand=True)

    def title(self, *_args): return None
    def geometry(self, *_args): return None
    def minsize(self, *_args): return None
    def transient(self, *_args): return None
    def grab_set(self): return None
    def protocol(self, *_args): return None
    def resizable(self, *_args): return None
    def attributes(self, *_args, **_kwargs): return None

    def destroy(self):
        if getattr(self, "_destroy_em_progresso", False):
            return super().destroy()
        if self._painel_externo and self._painel_frame is not None:
            try:
                if getattr(self._painel_frame, "_fechando_painel", False):
                    return super().destroy()
                self._destroy_em_progresso = True
                self.app.fechar_painel_lateral(self._painel_frame)
                return
            except (tk.TclError, AttributeError):
                pass
        return super().destroy()


class GestaoAlimentarUI:
    """Tela principal da função de fichas técnicas."""

    def __init__(self, app, db_path, base_dir):
        self.app, self.db, self.base_dir = app, db_path, base_dir
        self.fichas_tree = None
        self.fichas_cards_frame = None
        self._cartoes_fichas = {}
        self._ficha_card_images = []
        self._texto_relatorio_almox = ""
        self.produtos_tree = None
        self.tbca_tree = None
        self.lbl_status = None
        self.lbl_resumo = None
        self.lbl_tbca_count = None
        self.var_busca_tbca = tk.StringVar(value="")
        self._ficha_selecionada = None
        self._movimentos_cache = {}
        self.tree_movimentos = None
        self.tree_medias_consumo = None
        self.tree_preparacoes_consumo = None
        self.tree_custo_real = None
        self.lbl_consumo_status = None
        self._sincronizando = False
        self._importando_tbca = False
        self._importando_retiradas = False
        self._carregando_refeicoes = False
        self._alterando_autorizacao_refeicao = False
        self._tbca_busca_after_id = None
        self._abas_montadas = set()
        self._montadores_abas = {}
        ga.inicializar(self.db)
        rdb.inicializar(self.db)

    @perf_monitor.medir_funcao()
    def mostrar(self):
        self._cancelar_busca_tbca_pendente()
        self._abas_montadas.clear()
        self.app.limpar_area_principal()
        area = self.app.area_principal
        topo = tema.cabecalho_pagina(
            area, "Gestão alimentar",
            "Fichas técnicas, cardápios, programação e consumo observado.",
            acao=("Sincronizar Almoxarifado", self.sincronizar, 190)
        )
        topo.pack(fill="x", padx=20, pady=(14, 8))
        self.lbl_status = ctk.CTkLabel(area, text="Produtos do Almoxarifado ainda não sincronizados nesta sessão.",
                                       text_color=tema.SUAVE, font=ctk.CTkFont(size=11), anchor="w")
        self.lbl_status.pack(fill="x", padx=20, pady=(0, 3))

        self.tabs = ctk.CTkTabview(area, segmented_button_selected_color=tema.VERDE_CLARO,
                                  segmented_button_selected_hover_color=tema.SELECAO_HOVER,
                                  segmented_button_unselected_color=tema.BRANCO,
                                  segmented_button_unselected_hover_color=tema.VERDE_CLARO,
                                  text_color=tema.TEXTO, corner_radius=tema.RAIO_CONTROLE,
                                  command=self._montar_aba_selecionada)
        self.tabs.pack(fill="both", expand=True, padx=14, pady=(2, 12))
        self.tab_tutorial = self.tabs.add("Tutorial")
        self.tab_almox = self.tabs.add("Almoxarifado")
        self.tab_tbca = self.tabs.add("Banco de dados nutricional")
        self.tab_fichas = self.tabs.add("Fichas técnicas")
        self.tab_cardapios = self.tabs.add("Cardápios")
        self.tab_programacao = self.tabs.add("Programação")
        self.tab_consumo = self.tabs.add("Consumo observado")
        self.tab_refeicoes = self.tabs.add("Refeições servidas")

        self._montadores_abas = {
            "Tutorial": (self.tab_tutorial, self._montar_tab_tutorial),
            "Almoxarifado": (self.tab_almox, self._montar_tab_almox),
            "Banco de dados nutricional": (self.tab_tbca, self._montar_tab_tbca),
            "Fichas técnicas": (self.tab_fichas, self._montar_tab_fichas),
            "Cardápios": (self.tab_cardapios, self._montar_tab_cardapios),
            "Programação": (self.tab_programacao, self._montar_tab_programacao),
            "Consumo observado": (self.tab_consumo, self._montar_tab_consumo),
            "Refeições servidas": (self.tab_refeicoes, self._montar_tab_refeicoes),
        }
        # Constrói somente a aba inicial. As outras serão montadas quando abertas,
        # evitando criar dezenas de widgets e consultar tabelas que o usuário ainda
        # não acessou nesta sessão.
        self._garantir_aba_montada(self.tabs.get())
        # A sincronização continua automática e em segundo plano; se a aba de produtos
        # ainda não estiver aberta, o banco será consultado quando ela for exibida.
        self.sincronizar(silencioso=True)

    def _montar_tab_tutorial(self):
        """Guia inicial em aba própria; não ocupa espaço nas áreas operacionais."""
        guia_inicio = tema.cartao(
            self.tab_tutorial, fg_color=tema.VERDE_CLARO,
            border_width=0, corner_radius=14
        )
        guia_inicio.pack(fill="x", padx=16, pady=16)
        ctk.CTkLabel(
            guia_inicio, text="PRIMEIRO USO · siga a sequência",
            font=tema.fonte(12, "bold"), text_color=VERDE_ESC
        ).pack(anchor="w", padx=14, pady=(12, 3))
        ctk.CTkLabel(
            guia_inicio,
            text="Este guia fica disponível nesta primeira aba. Para trabalhar, selecione diretamente "
                 "Almoxarifado, Banco de dados nutricional, Fichas técnicas, Cardápios, Programação "
                 "ou Consumo observado.",
            font=tema.fonte(10), text_color=tema.SUAVE,
            wraplength=1050, justify="left"
        ).pack(anchor="w", padx=14, pady=(0, 10))
        etapas_inicio = ctk.CTkFrame(guia_inicio, fg_color="transparent")
        etapas_inicio.pack(fill="x", padx=8, pady=(0, 10))

        passos_primeiro_uso = (
            ("1", "Almoxarifado", "Almoxarifado: confira os produtos, unidades, embalagens e saldos.", "Almoxarifado"),
            ("2", "Banco de dados nutricional", "Banco de dados nutricional: pesquise alimentos e confira a composição disponível.", "Banco de dados nutricional"),
            ("3", "Fichas técnicas", "Fichas técnicas: cadastre ingredientes, rendimento, porções e modo de preparo.", "Fichas técnicas"),
            ("4", "Cardápios", "Cardápios: escolha a data, a refeição e as preparações planejadas.", "Cardápios"),
            ("5", "Programação", "Programação: confira a necessidade prevista de insumos antes da produção.", "Programação"),
            ("6", "Consumo observado", "Consumo observado: compare retiradas, devoluções e destinações registradas.", "Consumo observado"),
        )
        for coluna in range(3):
            etapas_inicio.grid_columnconfigure(coluna, weight=1, uniform="primeiro_uso")
        for indice, (numero, titulo, descricao, aba) in enumerate(passos_primeiro_uso):
            cartao_etapa = tema.cartao(etapas_inicio, corner_radius=10)
            cartao_etapa.grid(
                row=indice // 3, column=indice % 3, sticky="nsew",
                padx=4, pady=4
            )
            ctk.CTkButton(
                cartao_etapa, text=f"{numero} · {titulo}",
                command=lambda destino=aba: self._selecionar_aba(destino),
                anchor="w", height=34, corner_radius=8,
                fg_color=tema.BRANCO, hover_color=tema.VERDE_CLARO,
                text_color=tema.VERDE_ESC, font=tema.fonte(11, "bold")
            ).pack(fill="x")
            ctk.CTkLabel(
                cartao_etapa, text=descricao, font=tema.fonte(10),
                text_color=tema.SUAVE, anchor="w", justify="left",
                wraplength=320
            ).pack(fill="x", padx=4, pady=(5, 1))

    def _selecionar_aba(self, nome):
        self.tabs.set(nome)
        self._garantir_aba_montada(nome)

    def _montar_aba_selecionada(self):
        try:
            nome = self.tabs.get()
        except Exception:
            return
        self._garantir_aba_montada(nome)

    @perf_monitor.medir_funcao()
    def _garantir_aba_montada(self, nome):
        if not nome or nome in self._abas_montadas:
            return
        configuracao = self._montadores_abas.get(nome)
        if configuracao is None:
            return
        aba, montar = configuracao
        try:
            montar()
            if nome == "Fichas técnicas":
                self.carregar_fichas()
            elif nome == "Almoxarifado":
                self.carregar_produtos()
            elif nome == "Banco de dados nutricional":
                self.carregar_tbca_count()
            elif nome == "Refeições servidas":
                self._carregar_refeicoes_servidas()
            self._abas_montadas.add(nome)
        except Exception as exc:
            # Uma falha de construção não deixa widgets parciais acumularem na
            # próxima tentativa de abrir a aba.
            for widget in aba.winfo_children():
                try:
                    widget.destroy()
                except Exception:
                    pass
            messagebox.showerror(
                "Gestão alimentar",
                f"Não foi possível abrir a aba '{nome}'.\n\n{exc}",
                parent=self.app,
            )

    def _montar_tab_fichas(self):
        barra = ctk.CTkFrame(self.tab_fichas, fg_color="transparent")
        barra.pack(fill="x", padx=8, pady=(6, 4))
        _btn(barra, "＋ Nova ficha", self.nova_ficha, 125).pack(side="left")
        _btn(barra, "Editar selecionada", self.editar_ficha, 150, cor=CINZA, hover=tema.SUAVE).pack(side="left", padx=6)
        _btn(barra, "Inativar", self.inativar_ficha, 95, cor=LARANJA, hover=tema.LARANJA).pack(side="left")
        _btn(barra, "Gerar exemplos de almoço", self.criar_modelos_almoco, 185, cor=tema.AZUL).pack(side="left", padx=6)

        corpo = ctk.CTkFrame(self.tab_fichas, fg_color="transparent")
        corpo.pack(fill="both", expand=True, padx=7, pady=(3, 6))
        corpo.grid_columnconfigure(0, weight=1, uniform="fichas_detalhes", minsize=280)
        corpo.grid_columnconfigure(1, weight=1, uniform="fichas_detalhes", minsize=280)
        corpo.grid_rowconfigure(0, weight=1)
        esquerda = ctk.CTkFrame(corpo, fg_color=tema.FUNDO, corner_radius=14)
        esquerda.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        direita = ctk.CTkFrame(corpo, fg_color=tema.BRANCO, corner_radius=14)
        direita.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        topo_esquerda = ctk.CTkFrame(esquerda, fg_color="transparent")
        topo_esquerda.pack(fill="x", padx=12, pady=(10, 5))
        ctk.CTkLabel(
            topo_esquerda, text="Preparações cadastradas",
            font=ctk.CTkFont(size=14, weight="bold"), text_color=VERDE_ESC,
        ).pack(side="left")
        self.lbl_total_fichas = ctk.CTkLabel(
            topo_esquerda, text="0 fichas", font=ctk.CTkFont(size=10), text_color=tema.SUAVE,
        )
        self.lbl_total_fichas.pack(side="right")
        self.fichas_cards_frame = ctk.CTkScrollableFrame(
            esquerda, fg_color="transparent", corner_radius=12,
        )
        self.fichas_cards_frame.pack(fill="both", expand=True, padx=6, pady=(0, 8))
        for coluna in range(3):
            self.fichas_cards_frame.grid_columnconfigure(coluna, weight=1, uniform="cartao_preparacao")

        # Árvore auxiliar não exibida: mantém seleção incremental e compatibilidade interna.
        self._fichas_tree_compat_host = ctk.CTkFrame(self.tab_fichas, width=1, height=1)
        _frame, self.fichas_tree = _tree(
            self._fichas_tree_compat_host,
            [("nome", "Preparação", 220, "w"), ("porcoes", "Porções", 65, "center")],
            altura=1,
        )
        self.fichas_tree.tag_configure(
            "paciente_sem_sal", background=tema.cor_atual(tema.VERDE_CLARO),
            foreground=tema.cor_atual(tema.TEXTO),
        )
        self.fichas_tree.tag_configure(
            "funcionario_normal", background=tema.cor_atual(tema.AZUL),
            foreground=tema.cor_atual(tema.BRANCO),
        )
        self.fichas_tree.tag_configure(
            "revisar_publico", background=tema.cor_atual(tema.LARANJA_CLARO),
            foreground=tema.cor_atual(tema.LARANJA_TEXTO),
        )
        self.fichas_tree.bind("<<TreeviewSelect>>", self._selecionar_ficha)

        ctk.CTkLabel(
            direita, text="Detalhes da preparação selecionada",
            font=ctk.CTkFont(size=14, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=13, pady=(10, 3))
        self.detalhes_ficha_scroll = ctk.CTkScrollableFrame(
            direita, fg_color="transparent", corner_radius=12,
        )
        self.detalhes_ficha_scroll.pack(fill="both", expand=True, padx=5, pady=(0, 7))
        self.lbl_resumo = ctk.CTkLabel(
            self.detalhes_ficha_scroll, text="Selecione um cartão para consultar a ficha.",
            anchor="w", justify="left", wraplength=520,
            font=ctk.CTkFont(size=12), text_color=tema.TEXTO,
        )
        self.lbl_resumo.pack(fill="x", padx=8, pady=(5, 8))

        metricas = ctk.CTkFrame(self.detalhes_ficha_scroll, fg_color="transparent")
        metricas.pack(fill="x", padx=5, pady=(0, 9))
        for coluna in range(3):
            metricas.grid_columnconfigure(coluna, weight=1, uniform="metrica_ficha")
        self.lbl_rendimento_ficha = self._criar_metrica_ficha(metricas, 0, "RENDIMENTO", "—")
        self.lbl_custo_total_ficha = self._criar_metrica_ficha(metricas, 1, "CUSTO TOTAL", "—")
        self.lbl_custo_porcao_ficha = self._criar_metrica_ficha(metricas, 2, "CUSTO / PORÇÃO", "—")

        ctk.CTkLabel(
            self.detalhes_ficha_scroll, text="Ingredientes — quantidade por 1 porção",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=9, pady=(2, 3))
        frame, self.ingredientes_tree = _tree(self.detalhes_ficha_scroll, [
            ("nome", "Ingrediente", 142, "w"), ("qtd", "Porção", 78, "e"),
            ("fc", "FC", 48, "center"), ("bruto", "Bruto/porção", 90, "e"),
            ("custo", "Custo/porção", 90, "e"), ("estoque", "Almox.", 82, "center"),
        ], altura=8)
        frame.pack(fill="x", padx=6, pady=(0, 8))
        ctk.CTkLabel(
            self.detalhes_ficha_scroll, text="Modo de preparo — etapas",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=9, pady=(3, 3))
        self.frame_etapas_ficha = ctk.CTkFrame(self.detalhes_ficha_scroll, fg_color="transparent")
        self.frame_etapas_ficha.pack(fill="x", padx=6, pady=(0, 7))
        barra_nutrientes = ctk.CTkFrame(self.detalhes_ficha_scroll, fg_color=tema.FUNDO, corner_radius=9)
        barra_nutrientes.pack(fill="x", padx=7, pady=(0, 8))
        self.lbl_nutrientes = ctk.CTkLabel(
            barra_nutrientes, text="", anchor="w", justify="left", wraplength=500,
            font=ctk.CTkFont(size=11), text_color=tema.SUAVE,
        )
        self.lbl_nutrientes.pack(fill="x", padx=9, pady=7)
        self.btn_composicao_ficha = _btn(
            self.detalhes_ficha_scroll, "Ver composição nutricional completa",
            self.mostrar_composicao_ficha, 230, cor=tema.AZUL, hover=tema.AZUL_HOVER,
        )
        self.btn_composicao_ficha.pack(anchor="e", padx=8, pady=(0, 8))

    def _criar_metrica_ficha(self, pai, coluna, titulo, inicial):
        cartao = ctk.CTkFrame(
            pai, fg_color=tema.FUNDO, corner_radius=10, border_width=1, border_color=tema.BORDA,
        )
        cartao.grid(row=0, column=coluna, sticky="nsew", padx=3)
        ctk.CTkLabel(
            cartao, text=titulo, font=ctk.CTkFont(size=9, weight="bold"), text_color=tema.SUAVE,
        ).pack(anchor="w", padx=7, pady=(6, 1))
        valor = ctk.CTkLabel(
            cartao, text=inicial, font=ctk.CTkFont(size=12, weight="bold"),
            text_color=VERDE_ESC, anchor="w",
        )
        valor.pack(anchor="w", padx=7, pady=(0, 7))
        return valor

    # -------------------------------------------------------------- cardápios
    def _montar_tab_cardapios(self):
        topo = ctk.CTkFrame(self.tab_cardapios, fg_color="transparent")
        topo.pack(fill="x", padx=10, pady=(10, 5))
        ctk.CTkLabel(
            topo, text="Montagem dos cardápios por data e refeição",
            font=ctk.CTkFont(size=15, weight="bold"), text_color=VERDE_ESC,
        ).pack(side="left")
        self.e_cardapio_data = tema.CampoData(topo, width=125, placeholder_text="DD/MM/AAAA")
        self.e_cardapio_data.pack(side="left", padx=(14, 4))
        self.e_cardapio_data.insert(0, __import__("datetime").date.today().strftime("%d/%m/%Y"))
        self.cb_cardapio_ref = ctk.CTkComboBox(
            topo, values=["desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"], width=145,
        )
        self.cb_cardapio_ref.pack(side="left", padx=4)
        self.cb_cardapio_ref.set("almoco")
        _btn(topo, "Montar / editar cardápio", self._abrir_cardapio_selecionado, 190, cor=VERDE).pack(side="left", padx=5)
        _btn(topo, "Atualizar lista", self._atualizar_cardapios, 120, cor=CINZA, hover=tema.SUAVE).pack(side="left", padx=3)

        self.lbl_cardapio_status = ctk.CTkLabel(
            self.tab_cardapios,
            text="Selecione a data. O relatório ao lado consolida os ingredientes de todas as refeições cadastradas.",
            anchor="w", justify="left", text_color=tema.SUAVE, font=ctk.CTkFont(size=11),
        )
        self.lbl_cardapio_status.pack(fill="x", padx=12, pady=(2, 7))
        corpo = ctk.CTkFrame(self.tab_cardapios, fg_color="transparent")
        corpo.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        corpo.grid_columnconfigure(0, weight=1, uniform="cardapio_relatorio", minsize=280)
        corpo.grid_columnconfigure(1, weight=1, uniform="cardapio_relatorio", minsize=280)
        corpo.grid_rowconfigure(0, weight=1)
        painel_lista = ctk.CTkFrame(corpo, fg_color=tema.BRANCO, corner_radius=12)
        painel_lista.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        ctk.CTkLabel(
            painel_lista, text="Preparações do cardápio",
            font=ctk.CTkFont(size=13, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=10, pady=(9, 4))
        frame, self.tree_cardapios = _tree(painel_lista, [
            ("data", "Data", 85, "center"), ("refeicao", "Refeição", 95, "w"),
            ("preparacao", "Preparação", 165, "w"), ("porcoes", "Porções", 75, "e"),
            ("categoria", "Grupo", 105, "w"),
        ], altura=17)
        frame.pack(fill="both", expand=True, padx=7, pady=(0, 7))

        painel_relatorio = ctk.CTkFrame(corpo, fg_color=tema.BRANCO, corner_radius=12)
        painel_relatorio.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        cab_relatorio = ctk.CTkFrame(painel_relatorio, fg_color="transparent")
        cab_relatorio.pack(fill="x", padx=10, pady=(9, 4))
        ctk.CTkLabel(
            cab_relatorio, text="Relatório para separação no Almoxarifado",
            font=ctk.CTkFont(size=13, weight="bold"), text_color=VERDE_ESC,
        ).pack(side="left")
        _btn(cab_relatorio, "Copiar", self._copiar_relatorio_almox, 85, cor=CINZA, hover=tema.SUAVE).pack(side="right")
        ctk.CTkLabel(
            painel_relatorio,
            text="Quantidades brutas consolidadas por ingrediente; o fator de correção já está aplicado.",
            anchor="w", justify="left", wraplength=520,
            font=ctk.CTkFont(size=10), text_color=tema.SUAVE,
        ).pack(fill="x", padx=11, pady=(0, 4))
        self.txt_relatorio_almox = ctk.CTkTextbox(
            painel_relatorio, wrap="word", font=ctk.CTkFont(size=11),
        )
        self.txt_relatorio_almox.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._atualizar_cardapios()

    def _atualizar_relatorio_almox(self, data):
        """Escreve as quantidades consolidadas para retirada com base nas fichas vinculadas."""
        try:
            calculo = ga.calcular_necessidades_cardapio(self.db, data)
            preparacoes = calculo["preparacoes"]
            itens = calculo["itens"]
            pendencias = calculo["pendencias"]
            nomes_ref = {
                "desjejum": "Desjejum", "colacao": "Colação", "almoco": "Almoço",
                "lanche": "Lanche da tarde", "jantar": "Jantar", "ceia": "Ceia",
            }
            linhas = [
                f"RELATÓRIO DE SEPARAÇÃO — {tema.data_para_br(data)}",
                f"Preparações no dia: {len(preparacoes)}", "", "PREPARAÇÕES E PORÇÕES",
            ]
            if preparacoes:
                for preparo in preparacoes:
                    linhas.append(
                        f"• {nomes_ref.get(preparo.get('refeicao'), preparo.get('refeicao'))}: "
                        f"{preparo.get('nome')} — {_fmt_num(preparo.get('porcoes_previstas'), 0)} porções"
                    )
            else:
                linhas.append("Nenhum cardápio cadastrado para esta data.")
            linhas.extend(["", "INGREDIENTES A SEPARAR — TOTAL DO DIA"])
            if itens:
                for item in itens:
                    linhas.append(
                        f"• {item['nome']}: {_fmt_num(item['qtd_necessaria'])} {item['unidade_base']}"
                    )
                    if item.get("id_produto_mobile") is None:
                        linhas.append("  PENDÊNCIA: ingrediente sem vínculo com item do Almoxarifado.")
                    else:
                        linhas.append(f"  Almoxarifado · item {item['id_produto_mobile']}")
            else:
                linhas.append("Nenhum ingrediente pôde ser calculado a partir das fichas vinculadas.")
            if pendencias:
                linhas.extend(["", "PENDÊNCIAS DE CÁLCULO"])
                linhas.extend(f"• {pendencia}" for pendencia in pendencias)
            linhas.extend([
                "", "CONFERÊNCIA",
                "As quantidades são brutas e já incluem o fator de correção cadastrado em cada ficha.",
                "Confira unidades, vínculos e saldo antes da retirada. Este relatório não baixa estoque nem registra consumo.",
            ])
            self._texto_relatorio_almox = "\n".join(linhas)
        except Exception as exc:
            self._texto_relatorio_almox = f"Não foi possível gerar o relatório de separação.\n\n{exc}"
        if hasattr(self, "txt_relatorio_almox"):
            self.txt_relatorio_almox.configure(state="normal")
            self.txt_relatorio_almox.delete("1.0", "end")
            self.txt_relatorio_almox.insert("1.0", self._texto_relatorio_almox)
            self.txt_relatorio_almox.configure(state="disabled")

    def _copiar_relatorio_almox(self):
        texto = self._texto_relatorio_almox.strip()
        if not texto:
            messagebox.showinfo("Relatório de separação", "Atualize o cardápio para gerar o relatório.", parent=self.app)
            return
        try:
            self.tab_cardapios.clipboard_clear()
            self.tab_cardapios.clipboard_append(texto)
            self.tab_cardapios.update_idletasks()
            messagebox.showinfo("Relatório de separação", "Relação de ingredientes copiada.", parent=self.app)
        except tk.TclError as exc:
            messagebox.showerror("Relatório de separação", f"Não foi possível copiar o relatório: {exc}", parent=self.app)

    def _abrir_cardapio_selecionado(self):
        try:
            data = ga._data_iso(self.e_cardapio_data.get().strip())
            refeicao = self.cb_cardapio_ref.get().strip().lower()
            if refeicao not in {"desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"}:
                raise ValueError("Selecione uma refeição válida.")
            dialogo = PreparacoesDiaDialog(
                self.app, self.db, data,
                lambda: (self._atualizar_cardapios(), self._carregar_programacao_cardapio()))
            dialogo.cb_ref.set(refeicao)
            dialogo._mudar_refeicao(refeicao)
        except Exception as exc:
            messagebox.showerror("Cardápios", str(exc), parent=self.tab_cardapios)

    def _atualizar_cardapios(self):
        if not hasattr(self, "tree_cardapios"):
            return
        try:
            data = ga._data_iso(self.e_cardapio_data.get().strip())
            linhas = ga.listar_preparacoes_dia(self.db, data)
            self.tree_cardapios.delete(*self.tree_cardapios.get_children())
            nomes_ref = {"desjejum":"Desjejum","colacao":"Colação","almoco":"Almoço",
                         "lanche":"Lanche da tarde","jantar":"Jantar","ceia":"Ceia"}
            for indice, item in enumerate(linhas):
                nome_exibido = (
                    item.get("nome_ficha")
                    or (str(item.get("nome") or "Preparação") + " · legado sem ficha")
                )
                self.tree_cardapios.insert("", "end", iid=str(indice), values=(
                    data, nomes_ref.get(item.get("refeicao"), item.get("refeicao")),
                    nome_exibido, _fmt_num(item.get("porcoes_previstas")),
                    _rotulo_categoria_menu(item.get("refeicao"), item.get("categoria"))
                ))
            self.lbl_cardapio_status.configure(
                text=f"{len(linhas)} preparação(ões) cadastrada(s) para {data}. "
                     "O relatório ao lado consolida os ingredientes para separação no Almoxarifado.")
            self._atualizar_relatorio_almox(data)
        except Exception as exc:
            self.lbl_cardapio_status.configure(text=f"Não foi possível carregar o cardápio: {exc}")

    # ---------------------------------------------------------- programação
    def _montar_tab_programacao(self):
        topo = ctk.CTkFrame(self.tab_programacao, fg_color="transparent")
        topo.pack(fill="x", padx=10, pady=(10, 5))
        ctk.CTkLabel(topo, text="Previsão de insumos a partir dos cardápios",
                     font=ctk.CTkFont(size=15, weight="bold"), text_color=VERDE_ESC).pack(side="left")
        self.e_programacao_data = tema.CampoData(topo, width=125, placeholder_text="DD/MM/AAAA")
        self.e_programacao_data.pack(side="left", padx=(14, 4))
        self.e_programacao_data.insert(0, __import__("datetime").date.today().strftime("%d/%m/%Y"))
        _btn(topo, "Calcular necessidades", self._carregar_programacao_cardapio,
             175, cor=VERDE).pack(side="left", padx=4)
        self.lbl_programacao_status = ctk.CTkLabel(
            self.tab_programacao,
            text="A programação é gerada automaticamente a partir das fichas técnicas vinculadas ao cardápio. "
                 "Monte primeiro as fichas e o cardápio; nenhum saldo será baixado nesta etapa.",
            anchor="w", justify="left", text_color=tema.SUAVE, font=ctk.CTkFont(size=11),
            wraplength=1050)
        self.lbl_programacao_status.pack(fill="x", padx=12, pady=(2, 6))
        ctk.CTkLabel(self.tab_programacao, text="Preparações do cardápio",
                     font=ctk.CTkFont(size=12, weight="bold"), anchor="w").pack(fill="x", padx=10)
        frame, self.tree_programacao_preparacoes = _tree(self.tab_programacao, [
            ("refeicao", "Refeição", 105, "w"), ("preparacao", "Preparação", 210, "w"),
            ("porcoes", "Porções", 85, "e"), ("ficha", "Ficha vinculada", 190, "w"),
            ("situacao", "Situação", 170, "w")
        ], altura=7)
        frame.pack(fill="x", padx=9, pady=(2, 7))
        ctk.CTkLabel(self.tab_programacao, text="Conferência de saldo e déficit do Almoxarifado",
                     font=ctk.CTkFont(size=12, weight="bold"), anchor="w").pack(fill="x", padx=10)
        frame, self.tree_programacao_insumos = _tree(self.tab_programacao, [
            ("item", "Insumo", 190, "w"), ("unidade", "Unidade", 70, "center"),
            ("estoque", "Saldo atual", 105, "e"), ("deficit", "Déficit", 105, "e"),
            ("custo", "Custo estimado", 115, "e"), ("fonte", "Vínculo/fonte", 150, "w")
        ], altura=9)
        frame.pack(fill="both", expand=True, padx=9, pady=(2, 8))
        self._carregar_programacao_cardapio()

    def _carregar_programacao_cardapio(self):
        if not hasattr(self, "tree_programacao_preparacoes"):
            return
        try:
            data = ga._data_iso(self.e_programacao_data.get().strip())
            calculo = ga.calcular_necessidades_cardapio(self.db, data)
            preparacoes = calculo["preparacoes"]
            itens = calculo["itens"]
            pendencias = calculo["pendencias"]
            self.tree_programacao_preparacoes.delete(*self.tree_programacao_preparacoes.get_children())
            self.tree_programacao_insumos.delete(*self.tree_programacao_insumos.get_children())
            nomes_ref = {
                "desjejum": "Desjejum", "colacao": "Colação", "almoco": "Almoço",
                "lanche": "Lanche da tarde", "jantar": "Jantar", "ceia": "Ceia",
            }
            for indice, preparo in enumerate(preparacoes):
                self.tree_programacao_preparacoes.insert("", "end", iid=str(indice), values=(
                    nomes_ref.get(preparo.get("refeicao"), preparo.get("refeicao")),
                    preparo.get("nome"), _fmt_num(preparo.get("porcoes_previstas"), 0),
                    preparo.get("nome_ficha") or "—", preparo.get("situacao"),
                ))
            for indice, item in enumerate(itens):
                origem = ", ".join(item.get("origens") or [])
                if item.get("sem_vinculo_almox"):
                    origem = "Sem vínculo com Almoxarifado"
                elif not origem:
                    origem = "Composição não informada"
                self.tree_programacao_insumos.insert("", "end", iid=str(indice), values=(
                    item["nome"], item["unidade_base"],
                    _fmt_num(item.get("estoque_disponivel_base")),
                    _fmt_num(item.get("deficit_previsto")),
                    _fmt_brl(item.get("custo_estimado")), origem,
                ))
            if not preparacoes:
                mensagem = (
                    f"Nenhum cardápio cadastrado para {data}. "
                    "Monte primeiro as fichas técnicas e o cardápio na aba Cardápios."
                )
            else:
                mensagem = (
                    f"{len(preparacoes)} preparação(ões) · {calculo['preparacoes_validas']} "
                    f"com cálculo válido · {len(itens)} insumo(s) com saldo conferido. "
                    "Consulte a relação de quantidades na aba Cardápios. "
                    "Esta conferência não baixa estoque nem registra consumo."
                )
            if pendencias:
                mensagem += " Pendências: " + " | ".join(pendencias[:5])
            self.lbl_programacao_status.configure(text=mensagem)
        except Exception as exc:
            self.lbl_programacao_status.configure(text=f"Não foi possível conferir o estoque: {exc}")

    def _montar_tab_almox(self):
        topo = ctk.CTkFrame(self.tab_almox, fg_color="transparent")
        topo.pack(fill="x", padx=8, pady=(8, 4))
        ctk.CTkLabel(topo, text="Itens recebidos do estoque Almoxarifado no mobile",
                     font=ctk.CTkFont(size=14, weight="bold"), text_color=VERDE_ESC).pack(side="left")
        _btn(topo, "Atualizar agora", self.sincronizar, 125, cor=CINZA, hover=tema.SUAVE).pack(side="right")
        _btn(topo, "Editar / vincular ao banco de dados nutricional", lambda: self._editar_produto_almox(False), 175, cor=tema.AZUL).pack(side="right", padx=5)
        _btn(topo, "＋ Novo produto", lambda: self._editar_produto_almox(True), 135).pack(side="right", padx=5)
        _btn(topo, "Pedidos de reposição", self._abrir_pedidos_almox, 155, cor=CINZA, hover=tema.SUAVE).pack(side="right", padx=5)
        _btn(topo, "Prazo médio", self._abrir_prazos_almox, 115, cor=CINZA, hover=tema.SUAVE).pack(side="right", padx=5)
        ctk.CTkLabel(self.tab_almox,
                     text="O saldo é lido do mobile. Preço unitário refere-se à unidade de estoque cadastrada; conteúdo da embalagem informa quantos g/ml/un essa unidade contém.",
                     font=ctk.CTkFont(size=11), text_color=tema.SUAVE, anchor="w", justify="left", wraplength=900).pack(fill="x", padx=10, pady=4)
        frame, self.produtos_tree = _tree(self.tab_almox, [
            ("nome", "Produto", 190, "w"), ("un", "Un. estoque", 85, "center"),
            ("preco", "Preço unitário", 105, "e"), ("emb", "Conteúdo/unidade", 115, "e"),
            ("saldo", "Qtd. em estoque", 105, "e"), ("data", "Data do saldo", 110, "center"),
            ("tbca", "Alimento vinculado", 250, "w")], altura=18)
        frame.pack(fill="both", expand=True, padx=8, pady=(4, 8))

    def _montar_tab_tbca(self):
        topo = ctk.CTkFrame(self.tab_tbca, fg_color="transparent")
        topo.pack(fill="x", padx=8, pady=(8, 5))
        _btn(topo, "Atualizar por Excel (opcional)", self.importar_tbca, 175).pack(side="left")
        self.lbl_tbca_count = ctk.CTkLabel(topo, text="Alimentos na base: 0", font=ctk.CTkFont(size=12, weight="bold"),
                                           text_color=VERDE_ESC)
        self.lbl_tbca_count.pack(side="left", padx=12)
        busca = ctk.CTkEntry(topo, textvariable=self.var_busca_tbca, width=250, placeholder_text="Buscar alimento ou código")
        busca.pack(side="right", padx=(4, 0))
        busca.bind("<Return>", lambda _e: self.buscar_tbca())
        busca.bind("<KeyRelease>", self._agendar_busca_tbca)
        _btn(topo, "Buscar", self.buscar_tbca, 85, cor=CINZA, hover=tema.SUAVE).pack(side="right")
        _btn(topo, "Ver todos os nutrientes", self.mostrar_composicao_tbca, 165,
             cor=tema.AZUL, hover=tema.AZUL_HOVER).pack(side="right", padx=4)
        ctk.CTkLabel(self.tab_tbca,
                     text="O catálogo nativo é carregado automaticamente quando o pacote local contém o arquivo de dados autorizado. A planilha Excel pode ser importada opcionalmente para atualizar os registros.",
                     font=ctk.CTkFont(size=11), text_color=tema.SUAVE, anchor="w", justify="left", wraplength=930).pack(fill="x", padx=10, pady=3)
        frame, self.tbca_tree = _tree(self.tab_tbca, [
            ("id", "ID", 90, "center"), ("alimento", "Alimento", 330, "w"),
            ("kcal", "kcal/100g", 90, "e"), ("proteina", "Proteína/100g", 110, "e"),
            ("carbo", "Carboidrato/100g", 120, "e"), ("lipidio", "Lipídio/100g", 100, "e")], altura=18)
        self.tbca_tree.configure(selectmode="extended")
        self.tbca_tree.bind("<Double-1>", lambda _e: self.mostrar_composicao_tbca())
        self.tbca_tree.tag_configure("tbca_par", background=tema.cor_atual(tema.FUNDO),
                                     foreground=tema.cor_atual(tema.TEXTO))
        self.tbca_tree.tag_configure("tbca_impar", background=tema.cor_atual(tema.BRANCO),
                                     foreground=tema.cor_atual(tema.TEXTO))
        frame.pack(fill="both", expand=True, padx=8, pady=(4, 8))
        self.buscar_tbca()

    # --------------------------------------------------------------- fichas
    @perf_monitor.medir_funcao()
    def carregar_fichas(self):
        ids_anteriores = list(self.fichas_tree.get_children())
        ids_existentes = set(ids_anteriores)
        selecao_anterior = tuple(self.fichas_tree.selection())
        fichas = ga.listar_fichas_resumo(self.db)
        ids_desejados = []
        for indice, ficha in enumerate(fichas):
            iid = str(ficha["id_ficha"])
            valores = (ficha["nome"], _fmt_num(ficha["porcoes"], 0))
            if ficha.get("publico") == "paciente_sem_sal":
                tag = "paciente_sem_sal"
            elif ficha.get("publico") == "funcionario_normal":
                tag = "funcionario_normal"
            elif ficha.get("publico") == "revisar":
                tag = "revisar_publico"
            else:
                tag = "linha_par" if indice % 2 == 0 else "linha_impar"
            tags = (tag,)
            if iid in ids_existentes:
                self.fichas_tree.item(iid, values=valores, tags=tags)
            else:
                self.fichas_tree.insert("", "end", iid=iid, values=valores, tags=tags)
            ids_desejados.append(iid)

        ids_desejados_set = set(ids_desejados)
        removidos = [iid for iid in ids_anteriores if iid not in ids_desejados_set]
        if removidos:
            self.fichas_tree.delete(*removidos)
        if list(self.fichas_tree.get_children()) != ids_desejados:
            for indice, iid in enumerate(ids_desejados):
                self.fichas_tree.move(iid, "", indice)

        selecionado = next((iid for iid in selecao_anterior if iid in ids_desejados_set), None)
        if selecionado is None and ids_desejados:
            selecionado = ids_desejados[0]
        if selecionado is not None:
            self.fichas_tree.selection_set(selecionado)
            self.fichas_tree.focus(selecionado)
            self._ficha_selecionada = int(selecionado)
        else:
            self._ficha_selecionada = None
        self._renderizar_cartoes_fichas(fichas)
        if selecionado is not None:
            self._selecionar_ficha()
        else:
            self.lbl_resumo.configure(text="Nenhuma ficha cadastrada. Use ‘Nova ficha’ para começar.")
            self.lbl_rendimento_ficha.configure(text="—")
            self.lbl_custo_total_ficha.configure(text="—")
            self.lbl_custo_porcao_ficha.configure(text="—")
            for iid in self.ingredientes_tree.get_children():
                self.ingredientes_tree.delete(iid)
            for widget in self.frame_etapas_ficha.winfo_children():
                widget.destroy()
            self.lbl_nutrientes.configure(text="")

    def _miniatura_ficha(self, id_ficha):
        """Carrega a foto principal de cada preparação e mantém a referência visual."""
        for tipo in ("porcao_individual", "recipiente_cheio"):
            registro = ga.obter_imagem_ficha(self.db, id_ficha, tipo)
            if not registro or not registro.get("conteudo"):
                continue
            try:
                from PIL import Image, ImageOps
                with Image.open(io.BytesIO(registro["conteudo"])) as original:
                    miniatura = ImageOps.fit(
                        original.convert("RGB"), (280, 168),
                        method=Image.Resampling.LANCZOS, centering=(0.5, 0.5),
                    )
                imagem = ctk.CTkImage(light_image=miniatura, dark_image=miniatura, size=(140, 84))
                self._ficha_card_images.append(imagem)
                return imagem
            except Exception:
                continue
        return None

    def _renderizar_cartoes_fichas(self, fichas):
        """Biblioteca de preparações em três cartões por linha."""
        if self.fichas_cards_frame is None:
            return
        for widget in self.fichas_cards_frame.winfo_children():
            widget.destroy()
        self._cartoes_fichas.clear()
        self._ficha_card_images.clear()
        self.lbl_total_fichas.configure(text=f"{len(fichas)} ficha(s)")
        if not fichas:
            ctk.CTkLabel(
                self.fichas_cards_frame, text="Nenhuma preparação cadastrada.\nUse ‘Nova ficha’ para começar.",
                justify="center", text_color=tema.SUAVE,
            ).grid(row=0, column=0, columnspan=3, sticky="ew", padx=12, pady=25)
            return
        for indice, ficha in enumerate(fichas):
            id_ficha = int(ficha["id_ficha"])
            linha, coluna = divmod(indice, 3)
            cartao = ctk.CTkFrame(
                self.fichas_cards_frame, fg_color=tema.BRANCO,
                corner_radius=14, border_width=2 if id_ficha == self._ficha_selecionada else 1,
                border_color=VERDE if id_ficha == self._ficha_selecionada else tema.BORDA,
            )
            cartao.grid(row=linha, column=coluna, sticky="nsew", padx=6, pady=6)
            self._cartoes_fichas[id_ficha] = cartao
            foto = self._miniatura_ficha(id_ficha)
            if foto is not None:
                ctk.CTkButton(
                    cartao, text="", image=foto,
                    command=lambda chave=id_ficha: self._selecionar_ficha_id(chave),
                    width=140, height=88, corner_radius=11,
                    fg_color=tema.FUNDO, hover_color=tema.VERDE_CLARO,
                ).pack(fill="x", padx=6, pady=(6, 3))
            else:
                ctk.CTkButton(
                    cartao, text="Adicionar foto",
                    command=lambda chave=id_ficha: self.editar_imagem_ficha(chave),
                    width=140, height=88, corner_radius=11,
                    fg_color=tema.FUNDO, hover_color=tema.VERDE_CLARO,
                    text_color=tema.SUAVE, font=ctk.CTkFont(size=11),
                ).pack(fill="x", padx=6, pady=(6, 3))
            publico = (
                "Paciente · sem sal" if ficha.get("publico") == "paciente_sem_sal" else
                "Equipe · normal" if ficha.get("publico") == "funcionario_normal" else
                "Público pendente"
            )
            ctk.CTkLabel(
                cartao, text=f"{_fmt_num(ficha.get('porcoes'), 0)} porções · {publico}",
                font=ctk.CTkFont(size=9), text_color=tema.SUAVE,
            ).pack(fill="x", padx=5, pady=(0, 2))
            ctk.CTkButton(
                cartao, text="Editar foto",
                command=lambda chave=id_ficha: self.editar_imagem_ficha(chave),
                height=24, corner_radius=8, fg_color=tema.FUNDO,
                hover_color=tema.VERDE_CLARO, text_color=VERDE_ESC,
                font=ctk.CTkFont(size=10, weight="bold"),
            ).pack(fill="x", padx=6, pady=(1, 3))
            # Nome da preparação no rodapé do cartão, como seu rótulo principal.
            ctk.CTkButton(
                cartao, text=ficha["nome"],
                command=lambda chave=id_ficha: self._selecionar_ficha_id(chave),
                width=140, height=34, corner_radius=8, fg_color="transparent",
                hover_color=tema.VERDE_CLARO, text_color=tema.TEXTO,
                font=ctk.CTkFont(size=11, weight="bold"), wraplength=145,
            ).pack(fill="x", padx=6, pady=(0, 6))

    def _selecionar_ficha_id(self, id_ficha):
        iid = str(int(id_ficha))
        if self.fichas_tree.exists(iid):
            self.fichas_tree.selection_set(iid)
            self.fichas_tree.focus(iid)
        self._ficha_selecionada = int(id_ficha)
        self._selecionar_ficha()

    def editar_imagem_ficha(self, id_ficha):
        """Abre a ficha na etapa de modo de preparo e fotos, diretamente pelo cartão."""
        ficha = ga.obter_ficha(self.db, int(id_ficha))
        if not ficha:
            messagebox.showwarning("Imagem da preparação", "A ficha não está mais disponível.", parent=self.app)
            return
        editor = FichaDialog(self, ficha, self.carregar_fichas)
        editor._mostrar_etapa(2)

    def criar_modelos_almoco(self):
        """Gera fichas demonstrativas pela TBCA; vínculo com estoque real é complementar."""
        try:
            resultado = ga.criar_fichas_modelo_almoco(self.db)
        except Exception as exc:
            messagebox.showerror("Exemplos de almoço", str(exc), parent=self.app)
            return
        self.carregar_fichas()
        if resultado["criados"]:
            texto = (
                f"{resultado['criados']} ficha(s) demonstrativa(s) criada(s) com composição da TBCA. "
                "Revise quantidades, FC, rendimento e modo de preparo antes de utilizar."
            )
        elif resultado["pendencias_vinculo"]:
            texto = "Não foi possível criar as fichas porque faltam alimentos correspondentes na TBCA."
        else:
            texto = "As fichas demonstrativas já existiam; nenhum registro foi duplicado."
        if resultado["pendencias_vinculo"]:
            texto += "\nPendências TBCA: " + ", ".join(resultado["pendencias_vinculo"])
        pendencias_almox = resultado.get("pendencias_almoxarifado") or []
        if pendencias_almox:
            texto += (
                f"\n\n{len(pendencias_almox)} ingrediente(s) ainda não têm produto real vinculado "
                "no Almoxarifado. A composição nutricional pela TBCA está disponível; custo e saldo "
                "de estoque ficarão pendentes, sem criar produtos ou quantidades fictícias."
            )
        if resultado["ignoradas_existentes"]:
            texto += f"\n{len(resultado['ignoradas_existentes'])} ficha(s) já existiam e foram preservadas."
        messagebox.showinfo("Exemplos de almoço", texto, parent=self.app)

    def _selecionar_ficha(self, _event=None):
        selecionados = self.fichas_tree.selection()
        if not selecionados:
            return
        self._ficha_selecionada = int(selecionados[0])
        for chave, cartao in self._cartoes_fichas.items():
            ativo = chave == self._ficha_selecionada
            cartao.configure(border_width=2 if ativo else 1, border_color=VERDE if ativo else tema.BORDA)
        self._mostrar_detalhes(self._ficha_selecionada)

    def _mostrar_detalhes(self, id_ficha):
        try:
            resultado = ga.calcular_ficha(self.db, id_ficha)
        except Exception as exc:
            messagebox.showerror("Gestão alimentar", f"Não foi possível calcular a ficha.\n\n{exc}")
            return
        self._resultado_ficha_atual = resultado
        ficha = resultado["ficha"]
        rendimento = float(ficha.get("porcoes") or 0)
        publico_rotulo = (
            "Paciente — sem sal" if ficha.get("publico") == "paciente_sem_sal" else
            "Funcionário/acompanhante — normal" if ficha.get("publico") == "funcionario_normal" else
            "CLASSIFICAÇÃO PENDENTE — revisar antes de incluir no cardápio"
        )
        resumo = (
            f"{ficha['nome']}\n{ficha.get('categoria') or 'Sem categoria'} · {publico_rotulo}\n"
            f"{ficha.get('descricao') or 'Sem descrição adicional.'}"
        )
        alertas = []
        if resultado.get("custos_faltantes"):
            alertas.append(f"{resultado['custos_faltantes']} ingrediente(s) sem preço compatível")
        if resultado.get("estoque_insuficiente"):
            alertas.append(f"{resultado['estoque_insuficiente']} ingrediente(s) com saldo insuficiente")
        if resultado.get("estoque_incompleto"):
            alertas.append(f"{resultado['estoque_incompleto']} ingrediente(s) sem cadastro completo no Almoxarifado")
        if resultado.get("vinculos_tbca_incompativeis"):
            alertas.append(f"{resultado['vinculos_tbca_incompativeis']} vínculo(s) TBCA incompatível(is)")
        if alertas:
            resumo += "\nConferência: " + "; ".join(alertas)
        self.lbl_resumo.configure(text=resumo)
        self.lbl_rendimento_ficha.configure(text=f"{_fmt_num(rendimento, 0)} porções")
        custo_total = resultado.get("custo_total")
        custo_porcao = resultado.get("custo_por_porcao")
        self.lbl_custo_total_ficha.configure(
            text=_fmt_brl(custo_total) if custo_total is not None
            else "Parcial · " + _fmt_brl(resultado.get("custo_parcial_total"))
        )
        self.lbl_custo_porcao_ficha.configure(text=_fmt_brl(custo_porcao))

        for iid in self.ingredientes_tree.get_children():
            self.ingredientes_tree.delete(iid)
        for indice, item in enumerate(resultado["linhas"]):
            estado = "Sem vínculo"
            if item.get("id_produto_mobile") is not None:
                estado = "Vinculado" if item.get("estoque_suficiente") is not None else "Cadastro incompleto"
            if item.get("estoque_suficiente") is True:
                estado = "Suficiente"
            elif item.get("estoque_suficiente") is False:
                estado = "Insuficiente"
            bruto_porcao = (
                float(item.get("qtd_bruta_total") or 0) / rendimento if rendimento > 0 else None
            )
            custo_porcao_linha = (
                float(item.get("custo_total")) / rendimento
                if rendimento > 0 and item.get("custo_total") is not None else None
            )
            self.ingredientes_tree.insert("", "end", values=(
                item["nome"], f"{_fmt_num(item['qtd_per_capita'])} {item['unidade']}",
                _fmt_num(item["fator_correcao"], 3),
                f"{_fmt_num(bruto_porcao)} {item['unidade']}",
                _fmt_brl(custo_porcao_linha), estado,
            ), tags=("linha_par" if indice % 2 == 0 else "linha_impar",))

        for widget in self.frame_etapas_ficha.winfo_children():
            widget.destroy()
        etapas = sorted(
            [item for item in (ficha.get("etapas_preparo") or []) if str(item.get("instrucao") or "").strip()],
            key=lambda item: int(item.get("ordem") or 0),
        )
        instrucoes = [str(item.get("instrucao") or "").strip() for item in etapas]
        modo = str(ficha.get("modo_preparo") or "").strip()
        if not instrucoes and modo:
            instrucoes = [linha.strip() for linha in modo.splitlines() if linha.strip()]
        if not instrucoes and not modo:
            ctk.CTkLabel(
                self.frame_etapas_ficha, text="Modo de preparo ainda não cadastrado.",
                text_color=tema.SUAVE, anchor="w",
            ).pack(fill="x", padx=5, pady=5)
        else:
            if modo and etapas:
                ctk.CTkLabel(
                    self.frame_etapas_ficha, text=modo, anchor="w", justify="left",
                    wraplength=480, text_color=tema.SUAVE,
                ).pack(fill="x", padx=6, pady=(0, 5))
            for numero, instrucao in enumerate(instrucoes, 1):
                etapa = ctk.CTkFrame(self.frame_etapas_ficha, fg_color=tema.FUNDO, corner_radius=9)
                etapa.pack(fill="x", padx=3, pady=3)
                ctk.CTkLabel(
                    etapa, text=f"{numero:02d}", width=34, height=30,
                    fg_color=tema.VERDE_CLARO, corner_radius=8, text_color=VERDE_ESC,
                    font=ctk.CTkFont(size=10, weight="bold"),
                ).pack(side="left", padx=6, pady=5)
                ctk.CTkLabel(
                    etapa, text=instrucao, anchor="w", justify="left",
                    wraplength=440, font=ctk.CTkFont(size=11),
                ).pack(side="left", fill="x", expand=True, padx=(0, 7), pady=5)

        n = resultado["nutrientes_per_capita"]
        falt = resultado["nutrientes_faltantes"]
        resumo_n = (
            "Composição por 1 porção — "
            f"Energia: {_fmt_num(n['kcal'])} kcal · proteína: {_fmt_num(n['proteina'])} g · "
            f"carboidratos: {_fmt_num(n['carboidrato'])} g · lipídios: {_fmt_num(n['lipidio'])} g."
        )
        if any(falt[k] for k in ("kcal", "proteina", "carboidrato", "lipidio")):
            resumo_n += " Há ingredientes sem composição ou conversão; os valores são parciais."
        else:
            resumo_n += " Calculado a partir do banco nutricional cadastrado."
        self.lbl_nutrientes.configure(text=resumo_n)

    def mostrar_composicao_ficha(self):
        resultado = getattr(self, "_resultado_ficha_atual", None)
        if not resultado:
            messagebox.showinfo("Composição nutricional", "Selecione uma ficha técnica para consultar a composição.", parent=self.app)
            return
        nutrientes_ui.mostrar_composicao_nutricional(
            self.app, f"Composição nutricional · {resultado['ficha']['nome']}",
            resultado.get("nutrientes_per_capita"),
            resultado.get("nutrientes_adicionais"),
            base="por porção individual",
            nutrientes_faltantes=resultado.get("nutrientes_faltantes"),
        )


    def nova_ficha(self):
        FichaDialog(self, None, self.carregar_fichas)

    def editar_ficha(self):
        if not self._ficha_selecionada:
            messagebox.showinfo("Gestão alimentar", "Selecione uma ficha para editar.")
            return
        ficha = ga.obter_ficha(self.db, self._ficha_selecionada)
        if ficha:
            FichaDialog(self, ficha, self.carregar_fichas)

    def inativar_ficha(self):
        if not self._ficha_selecionada:
            messagebox.showinfo("Gestão alimentar", "Selecione uma ficha para inativar.")
            return
        ficha = ga.obter_ficha(self.db, self._ficha_selecionada)
        if not ficha:
            return
        if messagebox.askyesno("Inativar ficha", f"Inativar ‘{ficha['nome']}’? Ela deixará de aparecer na lista, mas seus dados serão mantidos."):
            ga.inativar_ficha(self.db, self._ficha_selecionada)
            self._ficha_selecionada = None
            self.carregar_fichas()

    # ------------------------------------------------------------ almoxarifado
    def _sessao_api_mobile(self):
        """Retorna a sessão HTTP administrativa já autenticada no módulo Mobile."""
        sessao = getattr(self.app, "_sessao_api_mobile", None)
        if sessao is None or not getattr(sessao, "conectada", False):
            return None
        try:
            return sessao.cliente
        except Exception:
            return None

    def _exigir_api_mobile(self, titulo, ao_conectar=None):
        """Exige HTTP apenas para sincronização, com login aberto no desktop."""
        api = self._sessao_api_mobile()
        if api:
            return api
        abrir_dialogo_conexao_http(
            self.app, self.db, ao_conectar=ao_conectar,
            status_widget=getattr(self, "lbl_consumo_status", None),
            titulo=titulo,
        )
        return None

    def sincronizar(self, silencioso=False):
        """Atualiza o espelho local de produtos somente pela API HTTP administrativa."""
        if self._sincronizando:
            return None
        api = self._sessao_api_mobile()
        if not api:
            try:
                ga.inicializar(self.db)
                total = len(ga.listar_produtos_almox_resumo(self.db))
                if self.lbl_status and self._widgets_disponiveis():
                    self.lbl_status.configure(
                        text="Sem sessão HTTP: exibindo %d produto(s) do último cache local." % total
                    )
            except Exception:
                total = 0
            if not silencioso:
                self._exigir_api_mobile("Sincronizar Almoxarifado")
            return None

        self._sincronizando = True
        if self.lbl_status:
            self.lbl_status.configure(text="Sincronizando catálogo do Almoxarifado por HTTP…")

        def trabalho():
            return sincronizar_catalogo_almox_http(self.db, api)

        def sucesso(resultado):
            if not self._widgets_disponiveis():
                return
            self.lbl_status.configure(
                text="Almoxarifado sincronizado por HTTP: %d produto(s) no espelho local."
                % resultado.get("produtos_espelhados", 0)
            )
            if self.produtos_tree is not None and self.produtos_tree.winfo_exists():
                self.carregar_produtos()
            if (self._ficha_selecionada and self.fichas_tree is not None
                    and self.fichas_tree.winfo_exists()):
                self._mostrar_detalhes(self._ficha_selecionada)
            erros = resultado.get("erros") or []
            if erros and not silencioso:
                messagebox.showwarning(
                    "Sincronização do Almoxarifado",
                    "%d produto(s) exigem revisão. O restante foi sincronizado." % len(erros),
                    parent=self.app,
                )

        def erro(exc):
            if self._widgets_disponiveis():
                self.lbl_status.configure(
                    text="Almoxarifado não sincronizado por HTTP."
                )
                if not silencioso:
                    messagebox.showwarning(
                        "Sincronização do Almoxarifado", str(exc), parent=self.app
                    )

        def finalizar():
            self._sincronizando = False

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
            ao_finalizar=finalizar, nome="nutrilab-sincronizar-almoxarifado-http",
        )

    def _widgets_disponiveis(self):
        try:
            return bool(self.lbl_status and self.lbl_status.winfo_exists())
        except Exception:
            return False


    def _editar_produto_almox(self, novo=False):
        selecionado = self.produtos_tree.selection() if self.produtos_tree else ()
        if not novo and not selecionado:
            messagebox.showinfo("Almoxarifado", "Selecione um produto para editar ou vincular ao banco de dados nutricional.")
            return
        id_item = None if novo else int(selecionado[0])
        item = None if novo else ga.obter_produto_almox(self.db, id_item)
        if not novo and not item:
            messagebox.showwarning("Almoxarifado", "Produto não encontrado. Sincronize o catálogo e tente novamente.")
            return
        janela = _PainelJanela(self.app, "Cadastrar produto do Almoxarifado" if novo else "Editar produto e vínculo nutricional")
        janela.title("Cadastrar produto do Almoxarifado" if novo else "Editar produto e vínculo nutricional")
        janela.geometry("760x620")
        janela.minsize(650, 540)
        janela.transient(self.app)
        janela.grab_set()
        ctk.CTkLabel(
            janela, text="Catálogo compartilhado com o mobile",
            font=ctk.CTkFont(size=18, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=20, pady=(16, 4))
        ctk.CTkLabel(
            janela,
            text="O conteúdo da embalagem (g/mL/un) é diferente da quantidade de embalagens em estoque. O vínculo ao banco de dados nutricional será reutilizado ao montar fichas técnicas.",
            font=ctk.CTkFont(size=11), text_color=tema.SUAVE,
            wraplength=700, justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 10))
        form = ctk.CTkFrame(janela, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=18)
        form.grid_columnconfigure(1, weight=1)

        def campo(rotulo, linha, valor="", placeholder=""):
            ctk.CTkLabel(form, text=rotulo).grid(
                row=linha, column=0, sticky="w", padx=4, pady=6
            )
            entrada = ctk.CTkEntry(form, placeholder_text=placeholder)
            entrada.grid(row=linha, column=1, sticky="ew", padx=4, pady=6)
            if valor not in (None, ""):
                entrada.insert(0, str(valor))
            return entrada

        nome = campo("Nome do produto *", 0, item.get("nome") if item else "", "Ex.: Leite integral")
        unidade = campo("Unidade de estoque *", 1, item.get("unidade_estoque") if item else "pacote", "Ex.: pacote, frasco, lata")
        preco = campo("Preço por unidade de estoque (R$)", 2, item.get("preco_unitario") if item else "", "Ex.: 8,50")
        conteudo = campo("Conteúdo de cada embalagem", 3, item.get("embalagem_qtd") if item else "", "Ex.: 500")
        ctk.CTkLabel(form, text="Unidade do conteúdo").grid(
            row=4, column=0, sticky="w", padx=4, pady=6
        )
        unidade_var = ctk.StringVar(value=(item.get("embalagem_un") if item else None) or "g")
        seg = tema.segmentado(form, values=["g", "mL", "un"], variable=unidade_var)
        seg.grid(row=4, column=1, sticky="w", padx=4, pady=6)
        saldo = campo(
            "Saldo do almoxarifado (embalagens)", 5, "",
            "Deixe vazio para não alterar o saldo",
        )
        alimentos = ga.listar_alimentos(self.db, limite=10000)
        rotulos = ["— sem vínculo com o banco de dados nutricional —"] + [
            f"{a['id_tbca']} | {a['alimento']}" for a in alimentos
        ]
        por_id = {str(a["id_tbca"]): a for a in alimentos}
        ctk.CTkLabel(form, text="Alimento do banco de dados nutricional").grid(
            row=6, column=0, sticky="w", padx=4, pady=6
        )
        tbca = ctk.CTkComboBox(form, values=rotulos, width=480)
        tbca.grid(row=6, column=1, sticky="ew", padx=4, pady=6)
        tbca.set("— sem vínculo com o banco de dados nutricional —")
        if item and item.get("tbca_id"):
            alimento = por_id.get(str(item["tbca_id"]))
            if alimento:
                tbca.set(f"{alimento['id_tbca']} | {alimento['alimento']}")
        if not alimentos:
            tbca.configure(state="disabled")
            ctk.CTkLabel(
                form, text="Importe o banco de dados nutricional na aba Banco de dados nutricional para habilitar o vínculo.",
                font=ctk.CTkFont(size=10), text_color=tema.SUAVE,
            ).grid(row=7, column=1, sticky="w", padx=4)

        prazo_label = ctk.CTkLabel(
            form, text="Prazo médio: consultando API quando a janela for salva…",
            font=ctk.CTkFont(size=11), text_color=tema.SUAVE,
            wraplength=690, justify="left",
        )
        prazo_label.grid(row=7, column=0, columnspan=2, sticky="w", padx=4, pady=(8, 2))
        if item:
            api_prazo = self._sessao_api_mobile()
            if api_prazo:
                def carregar_prazo():
                    resultado = api_prazo.get("admin/almox/prazos")
                    return next(
                        (p for p in resultado.get("prazos", [])
                         if int(p.get("id_item", -1)) == int(id_item)),
                        None,
                    )
                def prazo_ok(prazo):
                    if not self._widgets_disponiveis() or not janela.winfo_exists():
                        return
                    if prazo:
                        texto = (
                            "Prazo médio de recebimento: %.1f dia(s) corrido(s) · "
                            "%d pedido(s) recebido(s) · %d pendente(s)"
                        ) % (
                            prazo.get("prazo_medio_dias") or 0,
                            prazo.get("pedidos_recebidos") or 0,
                            prazo.get("pendentes") or 0,
                        )
                    else:
                        texto = "Ainda não há histórico de pedidos e recebimentos para este insumo."
                    prazo_label.configure(text=texto)
                ui_workers.executar_em_segundo_plano(
                    self.app, carregar_prazo, ao_sucesso=prazo_ok,
                    ao_erro=lambda exc: prazo_label.configure(
                        text="Prazo médio indisponível: %s" % exc
                    ),
                    nome="nutrilab-prazo-produto-http",
                )
            else:
                prazo_label.configure(
                    text="Conecte a sessão Administrador HTTP para consultar o prazo médio."
                )

        rodape = ctk.CTkFrame(janela, fg_color="transparent")
        rodape.pack(fill="x", padx=18, pady=14)

        def salvar():
            api = self._exigir_api_mobile("Salvar produto do Almoxarifado")
            if not api:
                return
            escolha = tbca.get().strip()
            tbca_id = None if not escolha or escolha.startswith("—") else escolha.split(" | ", 1)[0].strip()
            dados_form = {
                "nome": nome.get().strip(),
                "unidade": unidade.get().strip(),
                "preco_unitario": preco.get().strip() or None,
                "embalagem_qtd": conteudo.get().strip() or None,
                "embalagem_un": unidade_var.get(),
                "tbca_id": tbca_id,
            }
            if not dados_form["nome"] or not dados_form["unidade"]:
                messagebox.showwarning(
                    "Almoxarifado", "Nome e unidade são obrigatórios.", parent=janela
                )
                return
            saldo_inicial = saldo.get().strip()
            operation_id = uuid.uuid4().hex
            botao_salvar.configure(state="disabled", text="Salvando…")

            def trabalho():
                catalogo = api.get("admin/almox/catalogo")
                remoto = None if novo else next(
                    (x for x in catalogo.get("itens", [])
                     if int(x.get("id_item", -1)) == int(id_item)),
                    None,
                )
                if not novo and remoto is None:
                    raise ValueError("O produto não existe mais no catálogo do servidor.")
                payload = {
                    **dados_form,
                    "categoria": (remoto or {}).get("categoria") or "Gêneros alimentícios",
                    "validade": (remoto or {}).get("validade"),
                    "ativo": (remoto or {}).get("ativo", True),
                }
                rota = "admin/itens" if novo else "admin/itens/%d" % int(id_item)
                resposta = api.post(rota, payload, operation_id=operation_id)
                id_salvo = int(resposta.get("id") or id_item)
                saldo_atualizado = False
                if saldo_inicial:
                    api.post(
                        "estoque",
                        {
                            "estoque": "almox",
                            "data": date.today().isoformat(),
                            "linhas": [{"id_item": id_salvo, "qtd": saldo_inicial}],
                        },
                        operation_id=uuid.uuid4().hex,
                    )
                    saldo_atualizado = True
                sincronizacao = sincronizar_catalogo_almox_http(self.db, api)
                return {
                    "id": id_salvo,
                    "saldo_atualizado": saldo_atualizado,
                    "sincronizacao": sincronizacao,
                }

            def sucesso(resultado):
                if not self._widgets_disponiveis():
                    return
                janela.destroy()
                self.sincronizar(silencioso=True)
                texto = "Produto salvo e compartilhado com o Mobile por HTTP."
                if not resultado["saldo_atualizado"]:
                    texto += " O saldo inicial não foi alterado."
                messagebox.showinfo("Almoxarifado", texto, parent=self.app)

            def erro(exc):
                if self._widgets_disponiveis() and janela.winfo_exists():
                    botao_salvar.configure(state="normal", text="Salvar produto")
                    messagebox.showwarning("Almoxarifado", str(exc), parent=janela)

            return ui_workers.executar_em_segundo_plano(
                self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
                nome="nutrilab-almox-salvar-produto-http",
            )

        botao_salvar = _btn(rodape, "Salvar produto", salvar, 140)
        botao_salvar.pack(side="right", padx=4)
        _btn(rodape, "Cancelar", janela.destroy, 100, cor=CINZA, hover=tema.SUAVE).pack(side="right", padx=4)
        if item:
            _btn(
                rodape, "＋ Pedido de reposição",
                lambda: self._novo_pedido_almox(id_item, janela),
                165, cor=tema.AZUL, hover=tema.AZUL_HOVER,
            ).pack(side="left", padx=4)

    def _novo_pedido_almox(self, id_item, parent=None):
        api = self._exigir_api_mobile("Pedido de reposição")
        if not api:
            return
        produto = ga.obter_produto_almox(self.db, id_item)
        if not produto:
            messagebox.showwarning("Pedido de reposição", "Produto não encontrado.")
            return
        janela = _PainelJanela(self.app, "Registrar pedido de reposição")
        janela.title("Registrar pedido de reposição")
        janela.geometry("460x360")
        janela.transient(parent or self.app)
        janela.grab_set()
        ctk.CTkLabel(
            janela, text="Pedido de reposição",
            font=ctk.CTkFont(size=17, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(
            janela, text=produto["nome"],
            font=ctk.CTkFont(size=13, weight="bold"),
        ).pack(anchor="w", padx=18, pady=(0, 12))
        ctk.CTkLabel(janela, text="Quantidade de embalagens/unidades solicitadas").pack(anchor="w", padx=18)
        qtd = ctk.CTkEntry(janela, placeholder_text="Ex.: 20")
        qtd.pack(fill="x", padx=18, pady=(4, 10))
        ctk.CTkLabel(janela, text="Fornecedor (opcional)").pack(anchor="w", padx=18)
        fornecedor = ctk.CTkEntry(janela, placeholder_text="Nome do fornecedor")
        fornecedor.pack(fill="x", padx=18, pady=(4, 10))
        ctk.CTkLabel(janela, text="Observação (opcional)").pack(anchor="w", padx=18)
        obs = ctk.CTkEntry(janela, placeholder_text="Prazo informado, número do pedido…")
        obs.pack(fill="x", padx=18, pady=(4, 12))

        def salvar_pedido():
            quantidade = qtd.get().strip()
            if not quantidade:
                messagebox.showwarning(
                    "Pedido de reposição", "Informe a quantidade solicitada.", parent=janela
                )
                return
            botao.configure(state="disabled", text="Registrando…")
            def trabalho():
                return api.post(
                    "admin/almox/pedidos",
                    {
                        "id_item": int(id_item),
                        "qtd": quantidade,
                        "fornecedor": fornecedor.get().strip() or None,
                        "observacao": obs.get().strip() or None,
                    },
                    operation_id=uuid.uuid4().hex,
                )
            def sucesso(_):
                if not self._widgets_disponiveis():
                    return
                janela.destroy()
                messagebox.showinfo(
                    "Pedido registrado",
                    "O pedido foi registrado no servidor. Quando o material chegar, confirme o recebimento para atualizar o estoque e calcular o prazo.",
                    parent=parent or self.app,
                )
                self._abrir_pedidos_almox()
            def erro(exc):
                if self._widgets_disponiveis() and janela.winfo_exists():
                    botao.configure(state="normal", text="Registrar pedido")
                    messagebox.showwarning("Pedido de reposição", str(exc), parent=janela)
            ui_workers.executar_em_segundo_plano(
                self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
                nome="nutrilab-almox-pedido-http",
            )

        rodape = ctk.CTkFrame(janela, fg_color="transparent")
        rodape.pack(fill="x", padx=18, pady=12)
        _btn(rodape, "Cancelar", janela.destroy, 100, cor=CINZA, hover=tema.SUAVE).pack(side="right", padx=4)
        botao = _btn(rodape, "Registrar pedido", salvar_pedido, 140)
        botao.pack(side="right", padx=4)

    def _abrir_pedidos_almox(self):
        api = self._exigir_api_mobile("Pedidos de reposição")
        if not api:
            return

        def montar(pedidos):
            if not self._widgets_disponiveis():
                return
            janela = _PainelJanela(self.app, "Pedidos de reposição pendentes")
            janela.title("Pedidos de reposição pendentes")
            janela.geometry("820x500")
            ctk.CTkLabel(
                janela, text="Pedidos aguardando recebimento",
                font=ctk.CTkFont(size=18, weight="bold"), text_color=VERDE_ESC,
            ).pack(anchor="w", padx=18, pady=(16, 8))
            frame, arvore = _tree(janela, [
                ("item", "Insumo", 220, "w"), ("qtd", "Quantidade", 100, "e"),
                ("data", "Solicitado em", 150, "center"), ("por", "Solicitado por", 130, "w"),
                ("forn", "Fornecedor", 150, "w"),
            ], altura=12)
            frame.pack(fill="both", expand=True, padx=14, pady=8)
            for pedido in pedidos:
                if pedido.get("status") != "pendente":
                    continue
                arvore.insert(
                    "", "end", iid=str(pedido["id"]),
                    values=(
                        pedido["item"], _fmt_num(pedido["qtd"]),
                        pedido["solicitado_em"], pedido.get("solicitado_nome") or "—",
                        pedido.get("fornecedor") or "—",
                    ),
                )

            def receber():
                sel = arvore.selection()
                if not sel:
                    messagebox.showinfo("Recebimento", "Selecione um pedido pendente.", parent=janela)
                    return
                pedido_id = int(sel[0])
                if not messagebox.askyesno(
                    "Confirmar recebimento",
                    "Confirmar a chegada do pedido? A quantidade será adicionada ao estoque do Almoxarifado.",
                    parent=janela,
                ):
                    return
                btn_receber.configure(state="disabled", text="Registrando…")
                def trabalho_receber():
                    return api.post(
                        "admin/almox/pedidos/%d/receber" % pedido_id,
                        {}, operation_id=uuid.uuid4().hex,
                    )
                def recebido(_):
                    if not self._widgets_disponiveis():
                        return
                    janela.destroy()
                    self.sincronizar(silencioso=True)
                    messagebox.showinfo(
                        "Recebimento registrado",
                        "A entrada foi registrada no servidor e o saldo do Almoxarifado foi atualizado.",
                        parent=self.app,
                    )
                    self._abrir_pedidos_almox()
                def falha(exc):
                    if self._widgets_disponiveis() and janela.winfo_exists():
                        btn_receber.configure(state="normal", text="Registrar recebimento")
                        messagebox.showwarning("Recebimento", str(exc), parent=janela)
                ui_workers.executar_em_segundo_plano(
                    self.app, trabalho_receber, ao_sucesso=recebido,
                    ao_erro=falha, nome="nutrilab-almox-receber-http",
                )

            rodape = ctk.CTkFrame(janela, fg_color="transparent")
            rodape.pack(fill="x", padx=14, pady=(0, 14))
            _btn(
                rodape, "Atualizar lista",
                lambda: (janela.destroy(), self._abrir_pedidos_almox()),
                130, cor=CINZA, hover=tema.SUAVE,
            ).pack(side="left")
            btn_receber = _btn(rodape, "Registrar recebimento", receber, 170)
            btn_receber.pack(side="right")

        def erro(exc):
            if self._widgets_disponiveis():
                messagebox.showwarning("Pedidos de reposição", str(exc), parent=self.app)

        ui_workers.executar_em_segundo_plano(
            self.app,
            lambda: api.get("admin/almox/pedidos").get("pedidos", []),
            ao_sucesso=montar, ao_erro=erro,
            nome="nutrilab-almox-pedidos-http",
        )

    def _abrir_prazos_almox(self):
        api = self._exigir_api_mobile("Prazo médio de reposição")
        if not api:
            return

        def montar(resultado):
            if not self._widgets_disponiveis():
                return
            prazos = resultado.get("prazos") or []
            janela = _PainelJanela(self.app, "Prazo médio de recebimento por insumo")
            janela.title("Prazo médio de recebimento por insumo")
            janela.geometry("760x540")
            ctk.CTkLabel(
                janela, text="Prazo médio de reposição",
                font=ctk.CTkFont(size=19, weight="bold"), text_color=VERDE_ESC,
            ).pack(anchor="w", padx=20, pady=(18, 4))
            ctk.CTkLabel(
                janela,
                text="Dias corridos entre o registro do pedido e a confirmação do recebimento. A média é calculada apenas com pedidos recebidos.",
                font=ctk.CTkFont(size=11), text_color=tema.SUAVE,
                wraplength=700, justify="left",
            ).pack(anchor="w", padx=20, pady=(0, 12))
            lista = ctk.CTkScrollableFrame(janela, fg_color="transparent")
            lista.pack(fill="both", expand=True, padx=16, pady=8)
            if not prazos:
                ctk.CTkLabel(
                    lista, text="Ainda não há pedidos e recebimentos registrados."
                ).pack(anchor="w", padx=8, pady=8)
                return
            maximo = max([float(p.get("prazo_medio_dias") or 0) for p in prazos] + [1.0])
            for p in prazos:
                linha = ctk.CTkFrame(lista, corner_radius=10)
                linha.pack(fill="x", padx=4, pady=5)
                cab = ctk.CTkFrame(linha, fg_color="transparent")
                cab.pack(fill="x", padx=12, pady=(8, 2))
                ctk.CTkLabel(
                    cab, text=p["nome"], font=ctk.CTkFont(size=12, weight="bold")
                ).pack(side="left")
                prazo = p.get("prazo_medio_dias")
                ctk.CTkLabel(
                    cab,
                    text=("%.1f dia(s)" % prazo) if prazo is not None else "Sem recebimentos",
                    text_color=VERDE_ESC, font=ctk.CTkFont(size=12, weight="bold"),
                ).pack(side="right")
                barra = ctk.CTkProgressBar(linha, height=9, progress_color=VERDE)
                barra.pack(fill="x", padx=12, pady=3)
                barra.set(float(prazo or 0) / maximo)
                ctk.CTkLabel(
                    linha,
                    text="%d pedido(s) recebido(s) · %d pendente(s)" % (
                        p.get("pedidos_recebidos") or 0, p.get("pendentes") or 0
                    ),
                    font=ctk.CTkFont(size=10), text_color=tema.SUAVE,
                ).pack(anchor="w", padx=12, pady=(0, 8))

        ui_workers.executar_em_segundo_plano(
            self.app, lambda: api.get("admin/almox/prazos"),
            ao_sucesso=montar,
            ao_erro=lambda exc: messagebox.showwarning(
                "Prazo médio de reposição", str(exc), parent=self.app
            ),
            nome="nutrilab-almox-prazos-http",
        )

    def carregar_produtos(self):
        if not self.produtos_tree:
            return
        itens = ga.listar_produtos_almox_resumo(self.db)
        ids_anteriores = list(self.produtos_tree.get_children())
        ids_existentes = set(ids_anteriores)
        ids_desejados = []
        for indice, item in enumerate(itens):
            conteudo = "—"
            if item.get("embalagem_qtd") is not None and item.get("embalagem_un"):
                conteudo = f"{_fmt_num(item['embalagem_qtd'])} {item['embalagem_un']}"
            iid = str(item["id_mobile"])
            valores = (
                item["nome"], item.get("unidade_estoque") or "—",
                _fmt_brl(item.get("preco_unitario")), conteudo,
                _fmt_num(item.get("estoque_qtd")), tema.data_para_br(item.get("estoque_data")) or "—",
                item.get("tbca_alimento") or ("ID " + str(item["tbca_id"]) if item.get("tbca_id") else "—"),
            )
            tags = ("linha_par" if indice % 2 == 0 else "linha_impar",)
            if iid in ids_existentes:
                self.produtos_tree.item(iid, values=valores, tags=tags)
            else:
                self.produtos_tree.insert("", "end", iid=iid, values=valores, tags=tags)
            ids_desejados.append(iid)

        ids_desejados_set = set(ids_desejados)
        removidos = [iid for iid in ids_anteriores if iid not in ids_desejados_set]
        if removidos:
            self.produtos_tree.delete(*removidos)
        if list(self.produtos_tree.get_children()) != ids_desejados:
            for indice, iid in enumerate(ids_desejados):
                self.produtos_tree.move(iid, "", indice)


    # ------------------------------------------------------ consumo observado
    def _montar_tab_consumo(self):
        topo = ctk.CTkFrame(self.tab_consumo, fg_color="transparent")
        topo.pack(fill="x", padx=8, pady=(7, 4))
        hoje = __import__("datetime").date.today()
        inicio = hoje.replace(day=1).strftime("%d/%m/%Y")
        self.e_consumo_inicio = tema.CampoData(topo, width=115, placeholder_text="DD/MM/AAAA")
        self.e_consumo_inicio.pack(side="left", padx=3)
        self.e_consumo_inicio.insert(0, inicio)
        self.e_consumo_fim = tema.CampoData(topo, width=115, placeholder_text="DD/MM/AAAA")
        self.e_consumo_fim.pack(side="left", padx=3)
        self.e_consumo_fim.insert(0, hoje.strftime("%d/%m/%Y"))
        _btn(topo, "Importar retiradas mobile", self.importar_retiradas, 170, cor=VERDE).pack(side="left", padx=4)
        _btn(topo, "Atualizar relatório", self.carregar_consumo, 135, cor=CINZA, hover=tema.SUAVE).pack(side="left", padx=4)
        _btn(topo, "Preparações esperadas", self.abrir_preparacoes, 165, cor=CINZA, hover=tema.SUAVE).pack(side="left", padx=4)
        _btn(topo, "Publicar Menu do Dia para mobile", self.publicar_menu_mobile, 220, cor=tema.AZUL).pack(side="left", padx=4)
        _btn(topo, "Registrar produção", self.abrir_registro_producao, 145, cor=VERDE).pack(side="left", padx=4)
        _btn(topo, "Histórico da produção", self.abrir_historico_producao, 165, cor=CINZA, hover=tema.SUAVE).pack(side="left", padx=4)
        _btn(topo, "Gerar rascunhos por horário", self.gerar_rascunhos_por_horario, 205, cor=tema.AZUL).pack(side="left", padx=4)
        self.lbl_consumo_status = ctk.CTkLabel(self.tab_consumo,
            text="Importe o histórico de retiradas Almoxarifado → Cozinha. Movimentos Cozinha → Copa não entram como novo consumo.",
            anchor="w", justify="left", text_color=tema.SUAVE, font=ctk.CTkFont(size=11))
        self.lbl_consumo_status.pack(fill="x", padx=12, pady=(0, 5))

        sub = ctk.CTkTabview(
            self.tab_consumo, fg_color=tema.FUNDO,
            segmented_button_selected_color=tema.VERDE_CLARO,
            segmented_button_selected_hover_color=tema.SELECAO_HOVER,
            segmented_button_unselected_color=tema.BRANCO,
            segmented_button_unselected_hover_color=tema.VERDE_CLARO,
            text_color=tema.TEXTO, corner_radius=tema.RAIO_CONTROLE
        )
        sub.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        tab_mov = sub.add("Movimentações e destinações")
        tab_med = sub.add("Média por ingrediente")
        tab_prep = sub.add("Consumo por preparação")
        barra = ctk.CTkFrame(tab_mov, fg_color="transparent")
        barra.pack(fill="x", padx=6, pady=5)
        _btn(barra, "Distribuir retirada selecionada", self.alocar_retirada, 210).pack(side="left")
        defs = [("data","Data",90,"center"),("hora","Hora",65,"center"),("item","Ingrediente",180,"w"),
                ("qtd","Retirada",90,"e"),("devolvido","Devolvido",85,"e"),("alocado","Alocado",90,"e"),("pendente","Sem destino",95,"e"),
                ("preco","Preço/un.",90,"e"),("custo","Custo",95,"e"),("fonte","Preço",95,"center"),("observacao","Observação",220,"w")]
        frame,self.tree_movimentos = _tree(tab_mov,defs,altura=13)
        frame.pack(fill="both",expand=True,padx=6,pady=(0,6))
        self.tree_movimentos.bind("<Double-1>", lambda _e: self.alocar_retirada())

        frame,self.tree_medias_consumo = _tree(tab_med,[
            ("item","Ingrediente",190,"w"),("total","Retirada líquida",110,"e"),
            ("media","Média/dia calendário",125,"e"),("intervalo","Intervalo médio",110,"e"),
            ("alocado","Associado",90,"e"),("pendente","Pendente",90,"e"),
            ("custo","Custo líquido",105,"e")],altura=16)
        frame.pack(fill="both",expand=True,padx=6,pady=6)
        ctk.CTkLabel(tab_med,text="A média diária divide a retirada líquida (retiradas menos devoluções) pelos dias do período. O intervalo médio considera datas com movimentação; nenhum desses indicadores equivale sozinho ao consumo efetivo.",
                     text_color=tema.SUAVE,font=ctk.CTkFont(size=10),wraplength=850,justify="left").pack(anchor="w",padx=9,pady=(0,8))
        # Dois quadros com a mesma divisão vertical: cada Treeview recebe metade
        # da área útil, sem deixar o quadro de custo/porção comprimido no rodapé.
        tab_prep.grid_columnconfigure(0, weight=1)
        tab_prep.grid_rowconfigure(0, weight=1, uniform="consumo_preparacoes")
        tab_prep.grid_rowconfigure(1, weight=1, uniform="consumo_preparacoes")

        painel_previsto = ctk.CTkFrame(tab_prep, fg_color=tema.BRANCO, corner_radius=8)
        painel_previsto.grid(row=0, column=0, sticky="nsew", padx=6, pady=(6, 3))
        ctk.CTkLabel(
            painel_previsto, text="Consumo por preparação e ingrediente",
            font=ctk.CTkFont(size=11, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=9, pady=(7, 2))
        frame,self.tree_preparacoes_consumo = _tree(painel_previsto,[
            ("refeicao","Refeição",90,"center"),("preparacao","Preparação",180,"w"),
            ("item","Ingrediente",175,"w"),("media","Média/execução",110,"e"),
            ("porcao","Quantidade/porção prevista",145,"e"),("execucoes","Execuções",75,"center"),
            ("custo","Custo observado",110,"e")],altura=6)
        frame.pack(fill="both",expand=True,padx=6,pady=(2,4))
        ctk.CTkLabel(
            painel_previsto,
            text="Custo/execução: retiradas associadas aos ingredientes da ficha divididas pelas porções produzidas. Preços históricos são separados de estimativas pelo preço atual do estoque.",
            text_color=tema.SUAVE,font=ctk.CTkFont(size=9),wraplength=1050,justify="left"
        ).pack(anchor="w",padx=9,pady=(0,6))

        painel_real = ctk.CTkFrame(tab_prep, fg_color=tema.BRANCO, corner_radius=8)
        painel_real.grid(row=1, column=0, sticky="nsew", padx=6, pady=(3, 6))
        ctk.CTkLabel(
            painel_real, text="Produção real e custo por porção",
            font=ctk.CTkFont(size=11, weight="bold"), text_color=VERDE_ESC,
        ).pack(anchor="w", padx=9, pady=(7, 2))
        frame,self.tree_custo_real = _tree(painel_real,[
            ("data","Data",90,"center"),("refeicao","Refeição",90,"center"),
            ("preparacao","Preparação",190,"w"),("produzidas","Porções produzidas",115,"e"),
            ("custo","Custo alocado",105,"e"),("porcao","Custo/porção",120,"e"),
            ("origem","Origem do preço",100,"center"),("ingredientes","Ingredientes",220,"w")],altura=6)
        frame.pack(fill="both",expand=True,padx=6,pady=(2,4))
        ctk.CTkLabel(
            painel_real,
            text="Dados observacionais da produção real. A origem do preço identifica snapshots históricos ou estimativas; ingredientes sem destinação aparecem como pendência.",
            text_color=tema.SUAVE,font=ctk.CTkFont(size=9),wraplength=1050,justify="left"
        ).pack(anchor="w",padx=9,pady=(0,6))


    def gerar_rascunhos_por_horario(self):
        """Importa transferências por HTTP e sugere fichas pela janela de refeição."""
        api = self._exigir_api_mobile(
            "Geração automática por horário",
            ao_conectar=lambda *_: self.gerar_rascunhos_por_horario(),
        )
        if not api:
            return
        if self._importando_retiradas:
            return
        try:
            inicio, fim = self._periodo_consumo()
        except Exception as exc:
            messagebox.showerror(
                "Geração automática por horário", str(exc), parent=self.tab_consumo
            )
            return
        self._importando_retiradas = True
        if self.lbl_consumo_status:
            self.lbl_consumo_status.configure(text="Consultando transferências e horários por HTTP…")

        def trabalho():
            importacao = importar_movimentos_cozinha_http(self.db, api, inicio, fim)
            config = api.get("admin/refeicoes").get("refeicoes", [])
            janelas = {
                str(x["refeicao"]).strip().lower(): {
                    "abre": x.get("abre"), "fecha": x.get("fecha")
                }
                for x in config if x.get("ativa")
            }
            from datetime import date as data_cls, timedelta
            primeiro = data_cls.fromisoformat(inicio)
            ultimo = data_cls.fromisoformat(fim)
            totais = {
                "alocadas": 0, "rascunhos": 0, "sem_horario": 0,
                "horario_ambiguo": 0, "sem_preparacao": 0,
                "varias_preparacoes": 0, "ja_alocadas": 0, "sem_porcoes": 0,
            }
            erros = []
            dia = primeiro
            while dia <= ultimo:
                data = dia.isoformat()
                movimentos = ga.listar_movimentos_cozinha(self.db, data, data)
                resultado = ga.gerar_rascunhos_por_horario(
                    self.db, data, movimentos, janelas
                )
                for chave in totais:
                    totais[chave] += int(resultado.get(chave, 0))
                erros.extend(resultado.get("erros", []))
                dia += timedelta(days=1)
            return importacao, totais, erros

        def sucesso(resultado):
            self._importando_retiradas = False
            if not self._widgets_disponiveis():
                return
            importacao, totais, erros = resultado
            self.carregar_consumo()
            texto = (
                "Importação de movimentos: %s retirada(s) Almoxarifado → Cozinha.\\n\\n"
                "Alocações automáticas: %d\\nRascunhos de fichas criados: %d\\n"
                "Sem horário compatível: %d\\nHorários sobrepostos: %d\\n"
                "Sem preparação agendada: %d\\nMais de uma preparação na refeição: %d\\n"
                "Já alocadas/sem saldo pendente: %d\\nPreparações sem porções: %d"
            ) % (
                importacao.get("retiradas_cozinha", 0), totais["alocadas"],
                totais["rascunhos"], totais["sem_horario"],
                totais["horario_ambiguo"], totais["sem_preparacao"],
                totais["varias_preparacoes"], totais["ja_alocadas"],
                totais["sem_porcoes"],
            )
            if erros:
                texto += "\\n\\nOcorrências: " + " | ".join(erros[:4])
            texto += (
                "\\n\\nAs fichas geradas estão marcadas como 'Rascunho automático'. "
                "Revise quantidades, unidades e vínculos ao banco de dados nutricional antes de utilizá-las."
            )
            messagebox.showinfo(
                "Geração automática por horário", texto, parent=self.tab_consumo
            )

        def erro(exc):
            self._importando_retiradas = False
            if self._widgets_disponiveis():
                messagebox.showerror(
                    "Geração automática por horário", str(exc), parent=self.tab_consumo
                )

        def finalizar():
            self._importando_retiradas = False

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
            ao_finalizar=finalizar, nome="nutrilab-rascunhos-horario-http",
        )

    def _periodo_consumo(self):
        ini, fim = self.e_consumo_inicio.get().strip(), self.e_consumo_fim.get().strip()
        if not ini or not fim:
            raise ValueError("Informe as datas inicial e final.")
        try:
            inicio_iso = tema.data_para_iso(ini)
            fim_iso = tema.data_para_iso(fim)
        except ValueError:
            raise ValueError("Informe o período no formato DD/MM/AAAA.") from None
        if fim_iso < inicio_iso:
            raise ValueError("A data final deve ser igual ou posterior à inicial.")
        return inicio_iso, fim_iso

    def importar_retiradas(self):
        if self._importando_retiradas:
            return None
        api = self._exigir_api_mobile(
            "Importação de retiradas",
            ao_conectar=lambda *_: self.importar_retiradas(),
        )
        if not api:
            return None
        try:
            inicio, fim = self._periodo_consumo()
        except Exception as exc:
            messagebox.showerror("Importação de retiradas", str(exc), parent=self.tab_consumo)
            return None
        self._importando_retiradas = True
        if self.lbl_consumo_status:
            self.lbl_consumo_status.configure(text="Importando retiradas do Mobile por HTTP…")

        def trabalho():
            return importar_movimentos_cozinha_http(self.db, api, inicio, fim)

        def sucesso(resultado):
            if not self._widgets_disponiveis():
                return
            self.carregar_consumo()
            if self.lbl_consumo_status:
                self.lbl_consumo_status.configure(
                    text=(
                        "Importação HTTP concluída: %d retirada(s) Almoxarifado → Cozinha; "
                        "%d movimento(s) consultado(s). IDs e snapshots históricos preservados; "
                        "repetir a importação não duplica registros."
                    ) % (
                        resultado["retiradas_cozinha"],
                        resultado.get("consultados_no_servidor", resultado["importados"]),
                    )
                )

        def erro(exc):
            if not self._widgets_disponiveis():
                return
            messagebox.showerror("Importação de retiradas", str(exc), parent=self.tab_consumo)
            if self.lbl_consumo_status:
                self.lbl_consumo_status.configure(
                    text="Não foi possível importar as retiradas pela API HTTP."
                )

        def finalizar():
            self._importando_retiradas = False

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
            ao_finalizar=finalizar, nome="nutrilab-importar-retiradas-http",
        )

    def carregar_consumo(self):
        if not self.tree_movimentos:
            return None
        try:
            inicio, fim = self._periodo_consumo()
            movimentos = ga.listar_movimentos_cozinha(self.db, inicio, fim)
            resumo = ga.resumo_consumo_observado(self.db, inicio, fim)
            self._movimentos_cache = {(m["data"],int(m["id_mobile"])):m for m in movimentos}
            for tree in (self.tree_movimentos,self.tree_medias_consumo,self.tree_preparacoes_consumo,self.tree_custo_real):
                for iid in tree.get_children():
                    tree.delete(iid)
            for indice, m in enumerate(movimentos):
                fonte = {"historico":"Histórico","atual_estimado":"Atual*","pendente":"Sem preço"}.get(m.get("origem_preco"),"—")
                observacao = m.get("observacao") or "—"
                if float(m.get("qtd_devolvida_alocada") or 0) > 1e-8:
                    observacao += " · Devolução já alocada: revise a destinação"
                if float(m.get("devolucao_sobre_alocada") or 0) > 1e-8:
                    observacao += " · Devolução excede retiradas anteriores"
                self.tree_movimentos.insert("", "end", iid=f"{m['data']}|{m['id_mobile']}",
                    values=(tema.data_para_br(m["data"]),m["hora"],m["item"],
                            _fmt_num(m["qtd"]),_fmt_num(float(m.get("qtd_devolvida") or 0)+float(m.get("qtd_devolvida_alocada") or 0)),
                            _fmt_num(m["qtd_alocada"]),_fmt_num(m["qtd_disponivel_para_alocar"]),
                            _fmt_brl(m.get("preco_unitario_snapshot")),
                            _fmt_brl(m.get("custo_retirada")),fonte,observacao),
                    tags=("linha_par" if indice % 2 == 0 else "linha_impar",))
            for indice, item in enumerate(resumo["itens"]):
                intervalo = "—" if item["intervalo_medio_dias"] is None else _fmt_num(item["intervalo_medio_dias"],1)+" d"
                self.tree_medias_consumo.insert("", "end",
                    values=(item["item"],_fmt_num(item["total_retirado"]),_fmt_num(item["media_diaria_periodo"]),
                            intervalo,_fmt_num(item["total_alocado"]),_fmt_num(item["total_pendente"]),
                            _fmt_brl(item.get("custo_total"))),
                    tags=("linha_par" if indice % 2 == 0 else "linha_impar",))
            for indice, p in enumerate(resumo["por_preparacao"]):
                refeicao = p["refeicao"] or "—"
                self.tree_preparacoes_consumo.insert("", "end",
                    values=(refeicao,p["preparacao"],p["item"],_fmt_num(p["media_por_execucao"]),
                            _fmt_num(p["media_por_porcao_prevista"]),p["execucoes"],_fmt_brl(p.get("custo_total"))),
                    tags=("linha_par" if indice % 2 == 0 else "linha_impar",))
            for indice, p in enumerate(resumo.get("custo_real_por_preparacao", [])):
                self.tree_custo_real.insert("", "end", values=(tema.data_para_br(p["data"]), p["refeicao"], p["preparacao"],
                    _fmt_num(p.get("porcoes_produzidas")), _fmt_brl(p.get("custo_total")),
                    (_fmt_brl(p.get("custo_por_porcao_real")) if p.get("custo_por_porcao_real") is not None
                     else ("≈ " + _fmt_brl(p.get("custo_por_porcao_estimado")) if p.get("custo_por_porcao_estimado") is not None else "—")),
                    p.get("origem_custo") or "—", ", ".join(p.get("ingredientes") or []) or "Sem destinação"),
                    tags=("linha_par" if indice % 2 == 0 else "linha_impar",))
            pendentes = resumo["movimentos_pendentes"]
            self.lbl_consumo_status.configure(
                text=f"{resumo['movimentos']} movimentação(ões) no período · {pendentes} com quantidade ainda sem destinação. *Preço atual é apenas estimativa para movimentos antigos sem snapshot histórico."
            )
            return resumo
        except Exception as exc:
            messagebox.showerror("Consumo observado", str(exc), parent=self.tab_consumo)
            return None

    def abrir_preparacoes(self):
        try:
            _, data = self._periodo_consumo()
            PreparacoesDiaDialog(self.app,self.db,data,self.carregar_consumo)
        except Exception as exc:
            messagebox.showerror("Preparações esperadas",str(exc),parent=self.tab_consumo)

    def publicar_menu_mobile(self):
        api = self._exigir_api_mobile(
            "Publicar Menu do Dia",
            ao_conectar=lambda *_: self.publicar_menu_mobile(),
        )
        if not api:
            return
        try:
            _inicio, data = self._periodo_consumo()
        except Exception as exc:
            messagebox.showerror(
                "Publicar Menu do Dia", str(exc), parent=self.tab_consumo
            )
            return

        self.lbl_consumo_status.configure(
            text="Enviando snapshots do Menu do Dia ao servidor por HTTP…"
        )

        def trabalho():
            return publicar_menu_dia_http(self.db, api, data)

        def sucesso(resultado):
            if not self._widgets_disponiveis():
                return
            publicacoes = resultado.get("publicacoes") or []
            alteradas = sum(1 for item in publicacoes if item.get("alterado"))
            self.lbl_consumo_status.configure(
                text="Menu do Dia publicado no servidor por HTTP: %d refeição(ões), %d versão(ões) nova(s)."
                % (resultado.get("total", len(publicacoes)), alteradas)
            )
            messagebox.showinfo(
                "Menu do Dia publicado",
                "Publicação concluída para %s.\nRefeições verificadas: %d.\n"
                "Snapshots novos/atualizados: %d.\n"
                "O histórico de versões permanece no servidor; o Mobile receberá a versão publicada na consulta."
                % (tema.data_para_br(data), resultado.get("total", len(publicacoes)), alteradas),
                parent=self.tab_consumo,
            )

        def erro(exc):
            if self._widgets_disponiveis():
                self.lbl_consumo_status.configure(
                    text="Falha ao publicar o Menu do Dia por HTTP."
                )
                messagebox.showerror(
                    "Publicar Menu do Dia", str(exc), parent=self.tab_consumo
                )

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
            nome="nutrilab-menu-dia-publicar-http",
        )

    def abrir_registro_producao(self):
        try:
            _, data = self._periodo_consumo()
            RegistroProducaoDialog(self.app, self.db, data, self.carregar_consumo)
        except Exception as exc:
            messagebox.showerror("Registro de produção", str(exc), parent=self.tab_consumo)

    def abrir_historico_producao(self):
        try:
            inicio, fim = self._periodo_consumo()
        except Exception as exc:
            messagebox.showerror(
                "Histórico da produção", str(exc), parent=self.tab_consumo
            )
            return

        api = self._sessao_api_mobile()
        if not api:
            messagebox.showinfo(
                "Histórico da produção",
                "Sem conexão HTTP: será exibida a última cópia de produção já importada no desktop, que pode estar desatualizada.",
                parent=self.tab_consumo,
            )
            RegistroProducaoHistoricoDialog(self.app, self.db, inicio, fim)
            return

        self.lbl_consumo_status.configure(
            text="Consultando histórico de produção no servidor por HTTP…"
        )

        def trabalho():
            return importar_registros_producao_http(self.db, api, inicio, fim)

        def sucesso(resultado):
            if not self._widgets_disponiveis():
                return
            RegistroProducaoHistoricoDialog(self.app, self.db, inicio, fim)
            self.lbl_consumo_status.configure(
                text="Histórico sincronizado por HTTP: %d registro(s) importado(s), %d já atualizado(s)/ignorados."
                % (
                    resultado.get("importados", 0),
                    resultado.get("ignorados", 0),
                )
            )

        def erro(exc):
            if self._widgets_disponiveis():
                messagebox.showwarning(
                    "Sincronização da produção mobile",
                    "Não foi possível importar o histórico por HTTP. "
                    "O relatório será aberto com os dados já disponíveis no desktop.\n\n%s" % exc,
                    parent=self.tab_consumo,
                )
                RegistroProducaoHistoricoDialog(self.app, self.db, inicio, fim)

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
            nome="nutrilab-historico-producao-http",
        )

    def alocar_retirada(self):
        sel = self.tree_movimentos.selection() if self.tree_movimentos else ()
        if not sel:
            messagebox.showinfo("Destinação da retirada","Selecione uma retirada na tabela.",parent=self.tab_consumo)
            return
        chave = sel[0].split("|",1)
        mov = self._movimentos_cache.get((chave[0],int(chave[1])))
        if not mov:
            self.carregar_consumo()
            return
        if float(mov.get("qtd") or 0) <= 0:
            messagebox.showinfo("Devolução registrada","Este movimento é uma devolução ao almoxarifado e já foi descontado do total líquido. Não precisa ser destinado a uma preparação.",parent=self.tab_consumo)
            return
        AlocarRetiradaDialog(self.app,self.db,mov,self.carregar_consumo)

    # ------------------------------------------------------------------- banco de dados nutricional
    def carregar_tbca_count(self):
        total = ga.contar_alimentos(self.db)
        self.lbl_tbca_count.configure(text=f"Alimentos na base: {total:,}".replace(",", "."))

    def importar_tbca(self):
        caminho = filedialog.askopenfilename(title="Atualizar o banco de dados nutricional",
            filetypes=[("Planilhas Excel", "*.xlsx"), ("Todos os arquivos", "*.*")])
        if not caminho or self._importando_tbca:
            return
        self._importando_tbca = True
        self.lbl_tbca_count.configure(text="Importando banco de dados nutricional…")
        def trabalho():
            return ga.importar_tbca_excel(self.db, caminho)
        def sucesso(total):
            if not self._widgets_disponiveis():
                return
            self.carregar_tbca_count()
            self.buscar_tbca()
            messagebox.showinfo("Importação do banco de dados nutricional", f"{total} alimento(s) importado(s)/atualizado(s) com sucesso.")
        def erro(exc):
            if self._widgets_disponiveis():
                messagebox.showerror("Importação do banco de dados nutricional", str(exc))
        def finalizar():
            self._importando_tbca = False
        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro, ao_finalizar=finalizar,
            nome="nutrilab-importar-tbca")

    def _cancelar_busca_tbca_pendente(self):
        identificador = self._tbca_busca_after_id
        self._tbca_busca_after_id = None
        if identificador is not None:
            try:
                self.app.after_cancel(identificador)
            except Exception:
                pass

    def _agendar_busca_tbca(self, _evento=None):
        """Evita consultar e redesenhar a base a cada tecla digitada."""
        self._cancelar_busca_tbca_pendente()
        try:
            self._tbca_busca_after_id = self.app.after(180, self._executar_busca_tbca_agendada)
        except Exception:
            self._tbca_busca_after_id = None
            self.buscar_tbca()

    def _executar_busca_tbca_agendada(self):
        self._tbca_busca_after_id = None
        try:
            if not self.tbca_tree or not self.tbca_tree.winfo_exists():
                return
        except Exception:
            return
        self.buscar_tbca()

    @perf_monitor.medir_funcao()
    def buscar_tbca(self):
        self._cancelar_busca_tbca_pendente()
        if not self.tbca_tree:
            return
        termo = self.var_busca_tbca.get().strip()
        rows = ga.buscar_alimentos_tbca_resumo(self.db, termo=termo, limite=10000)

        # Reaproveita os itens pelo código banco de dados nutricional, em vez de destruir e reconstruir
        # milhares de linhas a cada tecla ou refinamento de prefixo.
        ids_anteriores = list(self.tbca_tree.get_children())
        ids_existentes = set(ids_anteriores)
        ids_desejados = []
        encontrados = []
        for indice, item in enumerate(rows):
            codigo = str(item["id_tbca"])
            iid = "tbca:" + codigo
            valores = (
                codigo, item["alimento"], _fmt_num(item.get("kcal")),
                _fmt_num(item.get("proteina")), _fmt_num(item.get("carboidrato")),
                _fmt_num(item.get("lipidio")),
            )
            tag = "tbca_par" if indice % 2 == 0 else "tbca_impar"
            ids_desejados.append(iid)
            encontrados.append(iid)
            if iid in ids_existentes:
                self.tbca_tree.item(iid, values=valores, tags=(tag,))
            else:
                self.tbca_tree.insert("", "end", iid=iid, values=valores, tags=(tag,))

        desejados = set(ids_desejados)
        removidos = [iid for iid in ids_anteriores if iid not in desejados]
        if removidos:
            self.tbca_tree.delete(*removidos)
        if list(self.tbca_tree.get_children()) != ids_desejados:
            for indice, iid in enumerate(ids_desejados):
                self.tbca_tree.move(iid, "", indice)

        # Mantém o comportamento anterior: ao pesquisar, todos os resultados
        # encontrados ficam destacados simultaneamente para facilitar conferência.
        if termo and encontrados:
            self.tbca_tree.selection_set(*encontrados)
            self.tbca_tree.focus(encontrados[0])
            self.tbca_tree.see(encontrados[0])
        else:
            selecao = self.tbca_tree.selection()
            if selecao:
                self.tbca_tree.selection_remove(*selecao)


    def mostrar_composicao_tbca(self):
        selecionados = self.tbca_tree.selection() if self.tbca_tree else ()
        if len(selecionados) != 1:
            messagebox.showinfo(
                "Composição nutricional",
                "Selecione apenas um alimento do banco de dados nutricional para consultar todos os nutrientes.",
                parent=self.app,
            )
            return
        valores = self.tbca_tree.item(selecionados[0], "values")
        codigo = str(valores[0]) if valores else ""
        item = next(
            (x for x in ga.listar_alimentos(self.db, termo=codigo, limite=1)
             if str(x.get("id_tbca")) == codigo),
            None,
        )
        if not item:
            messagebox.showwarning("Composição nutricional", "O alimento selecionado não foi localizado na base.", parent=self.app)
            return
        nutrientes_ui.mostrar_composicao_nutricional(
            self.app, f"Banco de dados nutricional {codigo} · {item['alimento']}",
            item, item.get("nutrientes_adicionais"),
            base="por 100 g de alimento",
        )


    def _montar_tab_refeicoes(self):
        """Consulta o histórico individualizado no mesmo banco compartilhado do mobile."""
        topo = ctk.CTkFrame(self.tab_refeicoes, fg_color="transparent")
        topo.pack(fill="x", padx=8, pady=(8, 4))
        ctk.CTkLabel(topo, text="Histórico de refeições efetivamente servidas",
                     font=ctk.CTkFont(size=14, weight="bold"), text_color=VERDE_ESC).pack(side="left")
        filtros = ctk.CTkFrame(self.tab_refeicoes, fg_color="transparent")
        filtros.pack(fill="x", padx=8, pady=4)
        ctk.CTkLabel(filtros, text="De").pack(side="left")
        self.e_ref_inicio = tema.CampoData(filtros, width=112, placeholder_text="DD/MM/AAAA")
        self.e_ref_inicio.pack(side="left", padx=4)
        self.e_ref_inicio.insert(0, __import__("datetime").date.today().strftime("%d/%m/%Y"))
        ctk.CTkLabel(filtros, text="Até").pack(side="left", padx=(8, 0))
        self.e_ref_fim = tema.CampoData(filtros, width=112, placeholder_text="DD/MM/AAAA")
        self.e_ref_fim.pack(side="left", padx=4)
        self.e_ref_fim.insert(0, __import__("datetime").date.today().strftime("%d/%m/%Y"))
        _btn(filtros, "Atualizar relatório", self._carregar_refeicoes_servidas, 155,
             cor=CINZA, hover=tema.SUAVE).pack(side="left", padx=6)
        _btn(filtros, "Consultar Mobile (opcional)", self._consultar_refeicoes_mobile, 205,
             cor=tema.AZUL).pack(side="left", padx=6)
        self.lbl_ref_custos = ctk.CTkLabel(self.tab_refeicoes, text="",
            font=ctk.CTkFont(size=12, weight="bold"), anchor="w", justify="left")
        self.lbl_ref_custos.pack(fill="x", padx=12, pady=(4, 8))
        ctk.CTkLabel(self.tab_refeicoes, text="Serviços registrados",
                     font=ctk.CTkFont(size=12, weight="bold"), anchor="w").pack(fill="x", padx=10)
        frame, self.tree_refeicoes = _tree(self.tab_refeicoes, [
            ("data", "Data", 85, "center"), ("hora", "Horário", 75, "center"),
            ("ref", "Refeição", 105, "w"), ("publico", "Público", 100, "w"),
            ("dest", "Destinatário", 160, "w"), ("paciente", "Paciente vinculado", 160, "w"),
            ("leito", "Leito", 65, "center"), ("qtd", "Qtd.", 65, "e"),
            ("custo", "Custo", 95, "e"), ("usuario", "Registrado por", 125, "w")
        ], altura=12)
        frame.pack(fill="both", expand=True, padx=8, pady=(2, 8))
        ctk.CTkLabel(self.tab_refeicoes, text="Autorizações ativas de acompanhantes",
                     font=ctk.CTkFont(size=12, weight="bold"), anchor="w").pack(fill="x", padx=10)
        frame, self.tree_ref_aut = _tree(self.tab_refeicoes, [
            ("id", "ID", 48, "center"), ("paciente", "Paciente", 170, "w"),
            ("leito", "Leito", 65, "center"), ("qtd", "Acompanhantes", 90, "center"),
            ("refs", "Refeições autorizadas", 180, "w"), ("just", "Justificativa", 220, "w"),
            ("responsavel", "Autorizado por", 120, "w"), ("vigencia", "Vigência", 170, "w")
        ], altura=6)
        frame.pack(fill="both", expand=True, padx=8, pady=(2, 4))
        acoes_auth = ctk.CTkFrame(self.tab_refeicoes, fg_color="transparent")
        acoes_auth.pack(anchor="e", padx=10, pady=(0, 10))
        _btn(acoes_auth, "Encerrar autorização", self._encerrar_autorizacao_refeicao,
             190, cor=LARANJA, hover=tema.LARANJA).pack(side="left", padx=4)
        _btn(acoes_auth, "Cancelar autorização", self._cancelar_autorizacao_refeicao,
             190, cor=LARANJA, hover=tema.LARANJA).pack(side="left", padx=4)

    def _carregar_refeicoes_servidas(self):
        """Exibe primeiro os registros do banco do computador, sem exigir o servidor."""
        try:
            from datetime import date as data_cls
            inicio = tema.data_para_iso(self.e_ref_inicio.get().strip())
            fim = tema.data_para_iso(self.e_ref_fim.get().strip())
            if fim < inicio:
                raise ValueError("A data final deve ser igual ou posterior à inicial.")
            rdb.inicializar(self.db)
            resultado = {
                "inicio": inicio,
                "fim": fim,
                "servicos": rdb.listar_refeicoes_servidas(self.db, inicio, fim),
                "custos": rdb.resumo_custos(self.db, inicio, fim),
                "autorizacoes": rdb.listar_autorizacoes_acompanhante(
                    self.db, situacao="ativa"
                ),
            }
            fonte = "Banco local do computador"
            usar_cache = False
            # Se ainda não há serviços locais para o período, reaproveita a última
            # consulta voluntária ao Mobile. A origem e o possível atraso ficam
            # explícitos na identificação do relatório.
            if not resultado["servicos"]:
                cache = ga.obter_cache_relatorio_refeicoes(self.db, inicio, fim)
                if cache and cache.get("servicos"):
                    resultado = cache
                    fonte = "Cache local do Mobile"
                    usar_cache = True
        except Exception as exc:
            messagebox.showerror("Relatório de refeições", str(exc), parent=self.app)
            return None
        self._refeicoes_fonte = "mobile" if usar_cache else "computador"
        self._exibir_relatorio_refeicoes(
            resultado, inicio, fim, cache=usar_cache, fonte=fonte
        )
        return resultado

    def _consultar_refeicoes_mobile(self):
        """Atualização opcional pelo servidor; não bloqueia a consulta local."""
        try:
            from datetime import date as data_cls
            inicio = tema.data_para_iso(self.e_ref_inicio.get().strip())
            fim = tema.data_para_iso(self.e_ref_fim.get().strip())
            if fim < inicio:
                raise ValueError("A data final deve ser igual ou posterior à inicial.")
        except Exception as exc:
            messagebox.showerror("Consultar Mobile", str(exc), parent=self.app)
            return None
        if self._carregando_refeicoes:
            return None
        api = self._sessao_api_mobile()
        if not api:
            return self._exigir_api_mobile(
                "Consultar refeições do Mobile",
                ao_conectar=lambda *_: self._consultar_refeicoes_mobile(),
            )
        self._carregando_refeicoes = True
        self.lbl_ref_custos.configure(text="Consultando serviços e autorizações do Mobile…")

        def trabalho():
            resultado = carregar_relatorio_refeicoes_http(api, inicio, fim)
            ga.salvar_cache_relatorio_refeicoes(self.db, inicio, fim, resultado)
            return resultado

        def sucesso(resultado):
            self._carregando_refeicoes = False
            if self._widgets_disponiveis():
                self._refeicoes_fonte = "mobile"
                self._exibir_relatorio_refeicoes(
                    resultado, inicio, fim, cache=False, fonte="Servidor Mobile HTTP"
                )

        def erro(exc):
            self._carregando_refeicoes = False
            if not self._widgets_disponiveis():
                return
            cache = ga.obter_cache_relatorio_refeicoes(self.db, inicio, fim)
            if cache:
                self._refeicoes_fonte = "mobile"
                self._exibir_relatorio_refeicoes(
                    cache, inicio, fim, cache=True, fonte="Cache local do Mobile"
                )
                messagebox.showwarning(
                    "Consultar Mobile",
                    "Não foi possível atualizar os dados do servidor. Exibindo a última cópia recebida, que pode estar desatualizada.\n\n%s" % exc,
                    parent=self.app,
                )
            else:
                self._carregar_refeicoes_servidas()
                messagebox.showwarning(
                    "Consultar Mobile",
                    "A consulta ao servidor falhou. O relatório local do computador continua disponível.\n\n%s" % exc,
                    parent=self.app,
                )

        def finalizar():
            self._carregando_refeicoes = False

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
            ao_finalizar=finalizar, nome="nutrilab-relatorio-refeicoes-mobile-opcional",
        )

    def _exibir_relatorio_refeicoes(self, resultado, inicio, fim, cache=False, fonte=None):
        if not self._widgets_disponiveis():
            return
        custos = resultado.get("custos") or {}
        servicos = resultado.get("servicos") or []
        autorizacoes = resultado.get("autorizacoes") or []
        nomes = {
            "pacientes": "Pacientes",
            "funcionarios": "Funcionários",
            "acompanhantes": "Acompanhantes",
        }
        resumo = "   ·   ".join(
            f"{nomes[chave]}: {_fmt_brl(custos.get(chave, {}).get('custo'))} "
            f"({custos.get(chave, {}).get('servicos', 0)} serviço(s))"
            for chave in nomes
        )
        situacao = fonte or ("Cache local" if cache else "Servidor HTTP")
        atualizado = resultado.get("cache_atualizado_em")
        if cache and atualizado:
            situacao += " de %s" % tema.data_hora_para_br(atualizado)
        aviso = " · pode estar desatualizado" if cache else " · atualizado"
        self.lbl_ref_custos.configure(
            text=f"Período {tema.data_para_br(inicio)} a {tema.data_para_br(fim)}   |   {resumo}   |   {situacao}{aviso}"
        )

        for iid in self.tree_refeicoes.get_children():
            self.tree_refeicoes.delete(iid)
        refs = {
            "desjejum": "Desjejum", "colacao": "Colação", "almoco": "Almoço",
            "lanche": "Lanche da tarde", "jantar": "Jantar", "ceia": "Ceia",
        }
        publicos = {
            "paciente": "Paciente", "funcionario": "Funcionário",
            "acompanhante": "Acompanhante",
        }
        for indice, row in enumerate(servicos):
            self.tree_refeicoes.insert(
                "", "end", iid=str(row.get("id_servico", indice)),
                values=(
                    tema.data_para_br(row.get("data_refeicao")),
                    str(row.get("servido_em", "")).replace("T", " ")[11:16],
                    refs.get(row.get("refeicao"), row.get("refeicao")),
                    publicos.get(row.get("publico"), row.get("publico")),
                    row.get("destinatario_nome_snapshot"),
                    row.get("nome_paciente_snapshot") or "—",
                    row.get("leito_snapshot") or "—",
                    _fmt_num(row.get("quantidade")),
                    _fmt_brl(row.get("custo_total_snapshot")),
                    row.get("usuario_registro") or "—",
                ),
                tags=("linha_par" if indice % 2 == 0 else "linha_impar",),
            )

        for iid in self.tree_ref_aut.get_children():
            self.tree_ref_aut.delete(iid)
        for indice, row in enumerate(autorizacoes):
            vigencia = tema.data_hora_para_br(row.get("inicio_vigencia"))
            if row.get("fim_vigencia"):
                vigencia += " até " + tema.data_hora_para_br(row["fim_vigencia"])
            else:
                vigencia += " em aberto"
            self.tree_ref_aut.insert(
                "", "end", iid=str(row["id_autorizacao"]),
                values=(
                    row["id_autorizacao"], row["nome_paciente_snapshot"],
                    row["leito_snapshot"], row["quantidade_acompanhantes"],
                    ", ".join(refs.get(x, x) for x in row.get("refeicoes", [])),
                    row["justificativa"], row["autorizado_por"], vigencia,
                ),
                tags=("linha_par" if indice % 2 == 0 else "linha_impar",),
            )

    def _alterar_autorizacao_refeicao(self, situacao):
        selecao = self.tree_ref_aut.selection()
        if not selecao:
            messagebox.showinfo(
                "Autorizações", "Selecione uma autorização ativa.", parent=self.app
            )
            return
        rotulo = "Cancelar" if situacao == "cancelada" else "Encerrar"
        if not messagebox.askyesno(
            rotulo + " autorização",
            rotulo + " esta autorização? Refeições já servidas serão preservadas.",
            parent=self.app,
        ):
            return
        id_autorizacao = int(selecao[0])
        if self._alterando_autorizacao_refeicao:
            return

        # O computador é a fonte principal. Alterações em autorizações locais
        # são gravadas no banco da clínica sem depender de login ou conexão.
        if getattr(self, "_refeicoes_fonte", "computador") != "mobile":
            try:
                alterada = rdb.encerrar_autorizacao_acompanhante(
                    self.db, id_autorizacao, situacao
                )
                if not alterada:
                    raise ValueError("A autorização não está mais ativa ou já foi alterada.")
                messagebox.showinfo(
                    "Autorizações",
                    "Autorização %s no banco do computador. Os serviços já registrados foram preservados."
                    % ("cancelada" if situacao == "cancelada" else "encerrada"),
                    parent=self.app,
                )
                self._carregar_refeicoes_servidas()
            except Exception as exc:
                messagebox.showerror("Autorizações", str(exc), parent=self.app)
            return

        api = self._sessao_api_mobile()
        if not api:
            return self._exigir_api_mobile(
                "Autorizações de acompanhantes",
                ao_conectar=lambda *_: self._alterar_autorizacao_refeicao(situacao),
            )
        self._alterando_autorizacao_refeicao = True

        def trabalho():
            return alterar_autorizacao_refeicao_http(api, id_autorizacao, situacao)

        def sucesso(_resultado):
            self._alterando_autorizacao_refeicao = False
            if not self._widgets_disponiveis():
                return
            messagebox.showinfo(
                "Autorizações",
                "Autorização %s no servidor Mobile. Os serviços já registrados foram preservados."
                % ("cancelada" if situacao == "cancelada" else "encerrada"),
                parent=self.app,
            )
            self._consultar_refeicoes_mobile()

        def erro(exc):
            self._alterando_autorizacao_refeicao = False
            if self._widgets_disponiveis():
                messagebox.showerror("Autorizações", str(exc), parent=self.app)

        def finalizar():
            self._alterando_autorizacao_refeicao = False

        return ui_workers.executar_em_segundo_plano(
            self.app, trabalho, ao_sucesso=sucesso, ao_erro=erro,
            ao_finalizar=finalizar, nome="nutrilab-autorizacao-refeicao-http",
        )

    def _cancelar_autorizacao_refeicao(self):
        return self._alterar_autorizacao_refeicao("cancelada")

    def _encerrar_autorizacao_refeicao(self):
        return self._alterar_autorizacao_refeicao("encerrada")


def _extrair_id_tbca(valor):
    """Aceita tanto o rótulo selecionado 'ID | nome' quanto um ID digitado manualmente."""
    texto = str(valor or "").strip()
    if not texto or texto.startswith("—"):
        return None
    return texto.split(" | ", 1)[0].strip() or None

class FichaDialog:
    """Editor de preparação com linhas de ingrediente e vínculo opcional ao banco de dados nutricional e ao Almoxarifado."""

    def __init__(self, tela: GestaoAlimentarUI, ficha, ao_salvar):
        self.tela, self.ao_salvar, self.ficha = tela, ao_salvar, ficha
        self.janela = _PainelJanela(tela.app, "Editar ficha técnica" if ficha else "Nova ficha técnica", largura=760)
        self.janela.title("Editar ficha técnica" if ficha else "Nova ficha técnica")
        self.janela.geometry("1320x720")
        self.janela.minsize(1080, 620)
        self.janela.transient(tela.app)
        self.janela.grab_set()
        self.rows = []
        self._imagens_pendentes = {}
        self._imagens_removidas = set()
        self._preview_refs = {}
        self._etapa_atual = 0
        self.produtos = ga.listar_produtos_almox(tela.db)
        self.tbca = ga.listar_alimentos(tela.db, limite=10000)
        self._tbca_por_rotulo = {
            f"{item['id_tbca']} | {item['alimento']}": item for item in self.tbca
        }
        self._produtos_por_rotulo = {
            self._rotulo_produto(item): item for item in self.produtos
        }
        self._opcoes_tbca = ["— selecionar alimento do banco de dados nutricional —"] + list(self._tbca_por_rotulo)
        self._montar()
        self._preencher()

    def _montar(self):
        area = self.janela
        cabecalho = ctk.CTkFrame(area, fg_color="transparent")
        cabecalho.pack(fill="x", padx=16, pady=(10, 4))
        ctk.CTkLabel(cabecalho, text="Cadastro guiado da ficha técnica",
                     font=ctk.CTkFont(size=18, weight="bold"), text_color=VERDE_ESC).pack(anchor="w")
        self.lbl_etapa = ctk.CTkLabel(cabecalho, text="", font=ctk.CTkFont(size=12, weight="bold"),
                                      text_color=tema.SUAVE)
        self.lbl_etapa.pack(anchor="w", pady=(2, 3))
        self.progresso_etapas = ctk.CTkProgressBar(cabecalho, height=8)
        self.progresso_etapas.pack(fill="x", pady=(0, 3))
        passos=ctk.CTkFrame(cabecalho,fg_color="transparent")
        passos.pack(fill="x",pady=(3,1))
        self._passos_visuais=[]
        for numero,titulo in enumerate(("Identificação","Ingredientes","Preparo e imagens","Revisão"),1):
            rotulo=ctk.CTkLabel(passos,text=f"{numero:02d}  {titulo}",
                                font=ctk.CTkFont(size=10,weight="bold"),
                                fg_color=tema.FUNDO,text_color=tema.SUAVE,
                                corner_radius=6)
            rotulo.pack(side="left",fill="x",expand=True,padx=2,pady=2)
            self._passos_visuais.append(rotulo)

        self.area_etapas = ctk.CTkFrame(area, fg_color="transparent")
        self.area_etapas.pack(fill="both", expand=True, padx=14, pady=3)
        self._telas = [ctk.CTkFrame(self.area_etapas, fg_color="transparent") for _ in range(4)]

        # Etapa 1: identificação, rendimento e público da preparação.
        tela = self._telas[0]
        ctk.CTkLabel(tela, text="1. Identificação da preparação",
                     font=ctk.CTkFont(size=15, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=4, pady=(6, 8))
        cab = ctk.CTkFrame(tela, fg_color="transparent")
        cab.pack(fill="x", padx=3)
        cab.grid_columnconfigure(1, weight=1)
        cab.grid_columnconfigure(3, weight=1)
        ctk.CTkLabel(cab, text="Nome da preparação *").grid(row=0, column=0, sticky="w", padx=3, pady=6)
        self.nome = ctk.CTkEntry(cab, placeholder_text="Ex.: arroz branco")
        self.nome.grid(row=0, column=1, sticky="ew", padx=3, pady=6)
        ctk.CTkLabel(cab, text="Categoria").grid(row=0, column=2, sticky="w", padx=(12, 3), pady=6)
        self.categoria = ctk.CTkComboBox(cab, values=CATEGORIAS, width=180)
        self.categoria.grid(row=0, column=3, sticky="ew", padx=3, pady=6)
        ctk.CTkLabel(cab, text="Rendimento (porções) *").grid(row=1, column=0, sticky="w", padx=3, pady=6)
        self.porcoes = ctk.CTkEntry(cab, width=110, placeholder_text="Ex.: 20")
        self.porcoes.grid(row=1, column=1, sticky="w", padx=3, pady=6)
        ctk.CTkLabel(cab, text="Preparação destinada a *").grid(row=2, column=0, sticky="w", padx=3, pady=6)
        self.publico = ctk.CTkComboBox(
            cab, width=330,
            values=["Paciente — sem sal", "Funcionário/acompanhante — normal", "Revisar — dados pendentes"])
        self.publico.grid(row=2, column=1, columnspan=3, sticky="ew", padx=3, pady=6)
        ctk.CTkLabel(tela, text="Descrição ou observação (opcional)",
                     font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=6, pady=(12, 2))
        self.descricao = AutoGrowTextbox(tela, height=95)
        self.descricao.pack(fill="x", padx=5, pady=(0, 5))

        # Etapa 2: ingredientes e respectivas referências nutricionais/estoque.
        tela = self._telas[1]
        ctk.CTkLabel(tela, text="2. Ingredientes e quantidades",
                     font=ctk.CTkFont(size=15, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=4, pady=(6, 2))
        barra = ctk.CTkFrame(tela, fg_color="transparent")
        barra.pack(fill="x", padx=3, pady=(1, 2))
        ctk.CTkLabel(barra, text="Cadastre cada ingrediente em um cartão.",
                     font=ctk.CTkFont(size=11), text_color=tema.SUAVE).pack(side="left")
        _btn(barra, "＋ Adicionar ingrediente", self.adicionar_linha, 175).pack(side="right")
        ctk.CTkLabel(
            tela,
            text=("Para cada ingrediente, informe quanto será usado por pessoa (1 porção) e escolha a unidade (g, kg, mL, L ou unidade). "
                  "O fator de correção (FC) ajusta a quantidade de compra para a parte realmente utilizada; preencha conforme a ficha ou o padrão adotado pelo serviço. "
                  "Depois, escolha o alimento correspondente no banco de dados nutricional. Se não houver correspondência, use o rótulo nutricional cadastrado no Almoxarifado. "
                  "Para alimentos já prontos, selecione o item identificado como PRONTA e informe a quantidade servida."),
            text_color=tema.SUAVE, font=ctk.CTkFont(size=10), wraplength=1100,
            justify="left", anchor="w").pack(fill="x", padx=5, pady=(0, 4))
        ctk.CTkLabel(tela,
                     text="Fonte nutricional: banco de dados nutricional quando houver correspondência; caso contrário, selecione um produto com rótulo cadastrado no Almoxarifado. Os valores do rótulo são aplicados pela porção e unidade declaradas.",
                     text_color=tema.AZUL,font=ctk.CTkFont(size=10),wraplength=1100,
                     justify="left",anchor="w").pack(fill="x",padx=5,pady=(0,4))
        self.scroll = ctk.CTkScrollableFrame(tela, fg_color=tema.FUNDO)
        self.scroll.pack(fill="both", expand=True, padx=2, pady=3)

        # Etapa 3: instruções na ordem do preparo e imagens de referência.
        tela = self._telas[2]
        ctk.CTkLabel(tela, text="3. Modo de preparo e apresentação",
                     font=ctk.CTkFont(size=15, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=4, pady=(6, 2))
        self._montar_conteudo_visual(tela)

        # Etapa 4: conferência antes de persistir.
        tela = self._telas[3]
        ctk.CTkLabel(tela, text="4. Confira a ficha antes de salvar",
                     font=ctk.CTkFont(size=15, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=4, pady=(6, 6))
        revisao = ctk.CTkScrollableFrame(tela, fg_color=tema.FUNDO)
        revisao.pack(fill="both", expand=True, padx=3, pady=3)
        self.lbl_revisao = ctk.CTkLabel(revisao, text="", justify="left", anchor="nw",
                                        wraplength=690, font=ctk.CTkFont(size=12))
        self.lbl_revisao.pack(fill="x", padx=10, pady=10)

        # Legenda inferior fixa e botões de navegação.
        rodape = ctk.CTkFrame(area, fg_color="transparent")
        rodape.pack(fill="x", side="bottom", padx=14, pady=(2, 9))
        legenda = ctk.CTkFrame(rodape, fg_color=tema.FUNDO, corner_radius=7)
        legenda.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(legenda, text="O que fazer nesta etapa",
                     font=ctk.CTkFont(size=10, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=9, pady=(5, 0))
        self.lbl_orientacao = ctk.CTkLabel(legenda, text="", justify="left", anchor="w",
                                           wraplength=1050, font=ctk.CTkFont(size=11))
        self.lbl_orientacao.pack(fill="x", padx=9, pady=(1, 6))
        acoes = ctk.CTkFrame(rodape, fg_color="transparent")
        acoes.pack(fill="x")
        _btn(acoes, "Cancelar", self.janela.destroy, 100, cor=CINZA, hover=tema.SUAVE).pack(side="left")
        self.btn_voltar = _btn(acoes, "Voltar", self._voltar_etapa, 100, cor=CINZA, hover=tema.SUAVE)
        self.btn_voltar.pack(side="right", padx=(5, 0))
        self.btn_avancar = _btn(acoes, "Avançar", self._avancar_etapa, 115)
        self.btn_avancar.pack(side="right")
        self.btn_salvar = _btn(acoes, "Salvar ficha", self.salvar, 130)
        self._mostrar_etapa(0)

    def _mostrar_etapa(self, indice):
        titulos = ["Identificação", "Ingredientes e quantidades", "Modo de preparo", "Conferência final"]
        orientacoes = [
            ("1. Identificação: dê um nome fácil de reconhecer, escolha a categoria e informe quantas porções a receita rende (rendimento total da preparação pronta). "
             "Escolha para quem será servida: paciente (sem sal) ou funcionário/acompanhante (normal). Cadastre versões separadas quando forem diferentes."),
            ("2. Ingredientes: clique em “Adicionar ingrediente” e preencha uma linha para cada item. Informe a quantidade usada por pessoa e a unidade. "
             "Use o banco de dados nutricional se encontrar o mesmo alimento; caso contrário, selecione o produto com rótulo nutricional no Almoxarifado. Confira o rótulo nutricional do produto no Almoxarifado. Não escolha apenas pelo nome parecido."),
            ("3. Preparo e imagens: escreva as etapas na ordem em que a equipe deve executá-las, cada ação em uma linha. "
             "As fotos são opcionais e ajudam a mostrar a porção individual e como a preparação deve ficar pronta."),
            ("4. Revisão: confira rendimento, ingredientes, unidades, fonte nutricional e público. Verifique o cálculo da oferta oral do paciente e se os valores calculados fazem sentido "
             "e se a versão destinada ao paciente está sem sal adicionado. Não misture gramas e mililitros sem conversão apropriada.")
        ]
        self._etapa_atual = max(0, min(int(indice), len(self._telas) - 1))
        for tela in self._telas:
            tela.pack_forget()
        self._telas[self._etapa_atual].pack(fill="both", expand=True)
        self.lbl_etapa.configure(text=f"Etapa {self._etapa_atual + 1} de 4 — {titulos[self._etapa_atual]}")
        self.progresso_etapas.set((self._etapa_atual + 1) / len(self._telas))
        for indice,rotulo in enumerate(self._passos_visuais):
            rotulo.configure(text_color=VERDE_ESC if indice<=self._etapa_atual else tema.SUAVE,
                             fg_color=tema.VERDE_CLARO if indice<=self._etapa_atual else tema.FUNDO)
        self.lbl_orientacao.configure(text=orientacoes[self._etapa_atual])
        self.btn_voltar.configure(state="disabled" if self._etapa_atual == 0 else "normal")
        self.btn_avancar.pack_forget()
        self.btn_salvar.pack_forget()
        if self._etapa_atual < len(self._telas) - 1:
            self.btn_avancar.pack(side="right")
        else:
            self._atualizar_resumo()
            self.btn_salvar.pack(side="right")

    def _linha_ingrediente_vazia(self, linha):
        """Identifica o cartão inicial ainda não preenchido sem ignorar linhas parciais."""
        return (
            not linha["nome"].get().strip()
            and not linha["qtd"].get().strip()
            and not _extrair_id_tbca(linha["tbca"].get())
            and linha["produto"].get() in ("", "— sem vínculo com Almoxarifado —")
            and not linha["medida"].get().strip()
            and not linha["npu"].get().strip()
            and not linha["dens"].get().strip()
            and not linha["preco"].get().strip()
        )

    def _validar_etapa(self, indice):
        if indice == 0:
            if not self.nome.get().strip():
                messagebox.showwarning("Ficha técnica", "Informe o nome da preparação.", parent=self.janela)
                return False
            porcoes = ga._numero(self.porcoes.get())
            if porcoes is None or porcoes <= 0:
                messagebox.showwarning("Ficha técnica", "Informe um rendimento maior que zero.", parent=self.janela)
                return False
            if not self.publico.get().startswith(("Paciente", "Funcionário", "Revisar")):
                messagebox.showwarning("Ficha técnica", "Escolha o público ou marque a ficha como pendente de revisão.", parent=self.janela)
                return False
        elif indice == 1:
            unidades_validas = {u.lower() for u in UNIDADES}
            linhas_validas = 0
            for numero, linha in enumerate(self.rows, 1):
                if self._linha_ingrediente_vazia(linha):
                    continue
                linhas_validas += 1
                qtd = ga._numero(linha["qtd"].get())
                fc = ga._numero(linha["fc"].get() or "1")
                if not linha["nome"].get().strip() or qtd is None or qtd <= 0:
                    messagebox.showwarning("Ficha técnica",
                        f"Revise o ingrediente {numero}: informe nome e quantidade por pessoa maior que zero.",
                        parent=self.janela)
                    return False
                if fc is None or fc <= 0:
                    messagebox.showwarning("Ficha técnica",
                        f"Revise o FC do ingrediente {numero}: o valor precisa ser maior que zero.",
                        parent=self.janela)
                    return False
                if linha["unidade"].get().strip().lower() not in unidades_validas:
                    messagebox.showwarning("Ficha técnica",
                        f"Selecione uma unidade válida para o ingrediente {numero}.", parent=self.janela)
                    return False
            if not linhas_validas and not self.publico.get().startswith("Revisar"):
                messagebox.showwarning("Ficha técnica", "Adicione pelo menos um ingrediente ou marque a ficha como pendente de revisão.", parent=self.janela)
                return False
        return True

    def _avancar_etapa(self):
        if not self._validar_etapa(self._etapa_atual):
            return
        self._mostrar_etapa(self._etapa_atual + 1)

    def _voltar_etapa(self):
        self._mostrar_etapa(self._etapa_atual - 1)

    def _atualizar_resumo(self):
        if not hasattr(self, "lbl_revisao"):
            return
        linhas = [
            f"Preparação: {self.nome.get().strip() or 'Não informada'}",
            f"Categoria: {self.categoria.get().strip() or 'Não informada'}",
            f"Rendimento: {self.porcoes.get().strip() or 'Não informado'} porções",
            f"Público: {self.publico.get()}",
            f"Descrição: {self.descricao.get('1.0', 'end').strip() or 'Não informada'}",
            "", f"INGREDIENTES ({len(self.rows)})"
        ]
        sem_tbca = com_rotulo = sem_composicao = sem_densidade = sem_estoque = 0
        rotulo_incompativel = rotulo_incompleto = 0
        for numero, linha in enumerate(self.rows, 1):
            alimento = linha["tbca"].get()
            produto = linha["produto"].get()
            produto_info=self._produtos_por_rotulo.get(produto)
            tem_tbca=bool(_extrair_id_tbca(alimento))
            unidade_item=linha["unidade"].get().strip().lower()
            unidade_rotulo=str((produto_info or {}).get("rotulo_porcao_un") or "").strip().lower()
            dimensao_item="massa" if unidade_item in {"g","kg","mg"} else "volume" if unidade_item in {"ml","l"} else None
            dimensao_rotulo="massa" if unidade_rotulo in {"g","kg","mg"} else "volume" if unidade_rotulo in {"ml","l"} else None
            rotulo_cadastrado=bool(produto_info and produto_info.get("rotulo_porcao_qtd") is not None)
            tem_rotulo=bool(rotulo_cadastrado and dimensao_item and dimensao_item==dimensao_rotulo)
            if tem_tbca:
                fonte="banco de dados nutricional"
            elif tem_rotulo:
                fonte="Rótulo da embalagem"
                com_rotulo += 1
                if produto_info.get("rotulo_kcal") is None or produto_info.get("rotulo_proteina") is None:
                    rotulo_incompleto += 1
            elif rotulo_cadastrado:
                fonte="Rótulo — unidade incompatível"
                rotulo_incompativel += 1
                sem_tbca += 1
            else:
                fonte="Sem composição nutricional"
                sem_tbca += 1
                sem_composicao += 1
            if linha["unidade"].get().strip().lower() in {"ml", "l"} and not linha["dens"].get().strip() and fonte=="banco de dados nutricional":
                sem_densidade += 1
            if produto == "— sem vínculo com Almoxarifado —":
                sem_estoque += 1
            tipo_produto=" · PREPARAÇÃO PRONTA" if produto_info and produto_info.get("tipo_item")=="preparacao_pronta" else ""
            linhas.append(
                f"{numero}. {linha['nome'].get().strip()} — {linha['qtd'].get().strip()} "
                f"{linha['unidade'].get()} por 1 porção; FC {linha['fc'].get().strip() or '1'}"
            )
            linhas.append(f"   Fonte nutricional: {fonte}")
            linhas.append(f"   Almoxarifado: {produto if produto != '— sem vínculo com Almoxarifado —' else 'sem vínculo'}{tipo_produto}")
        linhas.extend(["", "PONTOS PARA CONFERIR"])
        if com_rotulo:
            linhas.append(f"• {com_rotulo} ingrediente(s) usarão a tabela nutricional própria da embalagem, conforme a porção e unidade cadastradas.")
        if sem_composicao:
            linhas.append(f"• {sem_composicao} ingrediente(s) sem banco de dados nutricional ou rótulo válido: kcal e proteína ficarão incompletas.")
        if rotulo_incompativel:
            linhas.append(f"• {rotulo_incompativel} rótulo(s) usam uma unidade diferente da quantidade do ingrediente. Ajuste a unidade para g ou mL compatível; o sistema não fará conversão implícita.")
        if rotulo_incompleto:
            linhas.append(f"• {rotulo_incompleto} rótulo(s) não informam kcal e/ou proteína por porção; esses nutrientes continuarão indisponíveis.")
        if sem_densidade:
            linhas.append(f"• {sem_densidade} ingrediente(s) em mL/L sem densidade: o banco de dados nutricional não poderá converter volume em gramas.")
        if sem_estoque:
            linhas.append(f"• {sem_estoque} ingrediente(s) sem vínculo com Almoxarifado: custo e saldo podem ficar incompletos.")
        if not (sem_tbca or sem_densidade or sem_estoque or rotulo_incompativel or rotulo_incompleto):
            linhas.append("Todas as linhas têm fonte nutricional e vínculo de estoque para conferência.")
        linhas.extend(["", "Para preparações prontas, vincule o produto acabado como ingrediente e use sua porção efetivamente servida.",
                       "As fichas de paciente e de funcionário/acompanhante são cadastradas separadamente."])
        self.lbl_revisao.configure(text="\n".join(linhas))

    def _preencher(self):
        if self.ficha:
            self.nome.insert(0, self.ficha["nome"])
            self.categoria.set(self.ficha.get("categoria") or "")
            self.porcoes.insert(0, str(self.ficha["porcoes"]))
            self.publico.set("Funcionário/acompanhante — normal" if self.ficha.get("publico") == "funcionario_normal" else
                             "Paciente — sem sal" if self.ficha.get("publico") == "paciente_sem_sal" else
                             "Revisar — dados pendentes")
            self.descricao.insert("1.0", self.ficha.get("descricao") or "")
            self.modo_preparo.insert("1.0", self.ficha.get("modo_preparo") or "")
            self.etapas_preparo.insert("1.0", "\n".join(e.get("instrucao", "") for e in self.ficha.get("etapas_preparo", [])))
            self._carregar_previews_existentes()
            for item in self.ficha["ingredientes"]:
                self.adicionar_linha(item)
        else:
            self.categoria.set(CATEGORIAS[0])
            self.publico.set("Paciente — sem sal")
            self.porcoes.insert(0, "1")
            self.adicionar_linha()

    def _montar_conteudo_visual(self, area):
        """Editor de instruções, etapas ordenadas e duas imagens independentes."""
        bloco = ctk.CTkFrame(area, fg_color=tema.BRANCO, corner_radius=8)
        bloco.pack(fill="x", padx=16, pady=(2, 5))
        ctk.CTkLabel(bloco, text="Modo de preparo", font=ctk.CTkFont(size=12, weight="bold"),
                     text_color=VERDE_ESC).pack(anchor="w", padx=9, pady=(6, 0))
        self.modo_preparo = AutoGrowTextbox(bloco, height=48)
        self.modo_preparo.pack(fill="x", padx=8, pady=(2, 5))
        ctk.CTkLabel(bloco, text="Etapas (uma por linha; a ordem será preservada)",
                     font=ctk.CTkFont(size=11, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=9, pady=(2, 0))
        self.etapas_preparo = AutoGrowTextbox(bloco, height=66)
        self.etapas_preparo.pack(fill="x", padx=8, pady=(2, 5))
        ctk.CTkLabel(bloco,
                     text="Imagens de referência (opcionais): prefira fotos nítidas, com boa iluminação. A foto individual orienta a porção servida; a foto da cuba orienta o volume e a apresentação coletiva. Formatos aceitos: PNG, JPG ou WebP, até 5 MB por imagem.",
                     text_color=tema.SUAVE,font=ctk.CTkFont(size=10),wraplength=1100,
                     justify="left").pack(fill="x",padx=9,pady=(2,4))
        linha_fotos = ctk.CTkFrame(bloco, fg_color="transparent")
        linha_fotos.pack(fill="x", padx=8, pady=(2, 7))
        self._labels_imagens = {}
        for tipo, titulo in (("porcao_individual", "1. Porção individual / prato"),
                             ("recipiente_cheio", "2. Recipiente cheio / cuba")):
            cartao = ctk.CTkFrame(linha_fotos, fg_color=tema.FUNDO, corner_radius=6)
            cartao.pack(side="left", fill="both", expand=True, padx=3)
            ctk.CTkLabel(cartao, text=titulo, font=ctk.CTkFont(size=11, weight="bold")).pack(
                anchor="w", padx=7, pady=(5, 1))
            preview = ctk.CTkLabel(cartao, text="Nenhuma imagem cadastrada", height=72)
            preview.pack(fill="x", padx=6, pady=2)
            self._labels_imagens[tipo] = preview
            acoes = ctk.CTkFrame(cartao, fg_color="transparent")
            acoes.pack(fill="x", padx=5, pady=(1, 5))
            ctk.CTkButton(acoes, text="Selecionar / substituir", width=145, height=27,
                          command=lambda t=tipo: self._selecionar_imagem_ficha(t)).pack(
                              side="left", padx=2)
            ctk.CTkButton(acoes, text="Remover", width=70, height=27,
                          fg_color=CINZA, hover_color=tema.SUAVE,
                          command=lambda t=tipo: self._remover_imagem_ficha(t)).pack(
                              side="left", padx=2)

    def _exibir_preview_ficha(self, tipo, dados, texto=None):
        """Cria preview limitado e mantém referência da imagem para o CustomTkinter."""
        label = self._labels_imagens[tipo]
        if not dados:
            label.configure(text=texto or "Nenhuma imagem cadastrada", image=None)
            self._preview_refs.pop(tipo, None)
            return
        try:
            from PIL import Image
            with Image.open(io.BytesIO(dados)) as original:
                imagem = original.convert("RGB")
                imagem.thumbnail((280, 150), Image.Resampling.LANCZOS)
            foto = ctk.CTkImage(light_image=imagem, dark_image=imagem, size=imagem.size)
            self._preview_refs[tipo] = foto
            label.configure(text="", image=foto)
        except Exception:
            label.configure(text="Imagem cadastrada, mas não foi possível gerar o preview.", image=None)
            self._preview_refs.pop(tipo, None)

    def _carregar_previews_existentes(self):
        if not self.ficha:
            return
        metadados = {i.get("tipo"): i for i in self.ficha.get("imagens", [])}
        for tipo in ("porcao_individual", "recipiente_cheio"):
            if tipo not in metadados:
                continue
            registro = ga.obter_imagem_ficha(self.tela.db, self.ficha["id_ficha"], tipo)
            if registro:
                self._exibir_preview_ficha(tipo, registro.get("conteudo"))

    def _selecionar_imagem_ficha(self, tipo):
        caminho = filedialog.askopenfilename(
            parent=self.janela, title="Selecionar imagem da ficha",
            filetypes=[("Imagens", "*.png *.jpg *.jpeg *.webp")])
        if not caminho:
            return
        try:
            with open(caminho, "rb") as arquivo:
                dados = arquivo.read()
            dados, _, _ = ga._validar_imagem_ficha(dados)
        except Exception as exc:
            messagebox.showerror("Imagem da ficha", str(exc), parent=self.janela)
            return
        self._imagens_pendentes[tipo] = dados
        self._imagens_removidas.discard(tipo)
        self._exibir_preview_ficha(tipo, dados)

    def _remover_imagem_ficha(self, tipo):
        self._imagens_pendentes.pop(tipo, None)
        self._imagens_removidas.add(tipo)
        self._exibir_preview_ficha(tipo, None, "Imagem será removida ao salvar")

    def adicionar_linha(self, item=None):
        # Cada ingrediente ocupa um cartão com linhas próprias para identificação,
        # referência banco de dados nutricional, parâmetros nutricionais e vínculo/custo do Almoxarifado.
        linha = ctk.CTkFrame(self.scroll, fg_color=tema.BRANCO, corner_radius=6)
        linha.pack(fill="x", padx=2, pady=4)

        linha_identificacao = ctk.CTkFrame(linha, fg_color="transparent")
        linha_identificacao.pack(fill="x", padx=6, pady=(6, 2))
        nome = ctk.CTkEntry(linha_identificacao, width=210, placeholder_text="Ingrediente *")
        nome.pack(side="left", padx=(0, 4), pady=3)
        qtd = ctk.CTkEntry(linha_identificacao, width=95, placeholder_text="Qtd/porção *")
        qtd.pack(side="left", padx=3, pady=3)
        unidade = ctk.CTkComboBox(linha_identificacao, width=72, values=UNIDADES)
        unidade.set("g")
        unidade.pack(side="left", padx=3, pady=3)
        fc = ctk.CTkEntry(linha_identificacao, width=65, placeholder_text="FC")
        fc.insert(0, "1")
        fc.pack(side="left", padx=3, pady=3)

        linha_tbca = ctk.CTkFrame(linha, fg_color="transparent")
        linha_tbca.pack(fill="x", padx=6, pady=2)
        ctk.CTkLabel(linha_tbca, text="Banco de dados nutricional:", text_color=tema.SUAVE).pack(side="left", padx=(0, 4))
        tbca = ctk.CTkComboBox(
            linha_tbca, width=210, values=self._opcoes_tbca,
            command=lambda valor: self._selecionar_tbca(registro, valor)
        )
        tbca.set("— selecionar alimento do banco de dados nutricional —")
        tbca.pack(side="left", padx=3, pady=3)
        ctk.CTkLabel(linha_tbca, text="Medida caseira:", text_color=tema.SUAVE).pack(side="left", padx=(8, 4))
        medida = ctk.CTkEntry(linha_tbca, width=120, placeholder_text="Ex.: 1 colher")
        medida.pack(side="left", padx=3, pady=3)

        linha_referencias = ctk.CTkFrame(linha, fg_color="transparent")
        linha_referencias.pack(fill="x", padx=6, pady=2)
        ctk.CTkLabel(linha_referencias, text="NPU:", text_color=tema.SUAVE).pack(side="left", padx=(0, 4))
        npu = ctk.CTkEntry(linha_referencias, width=75, placeholder_text="NPU")
        npu.pack(side="left", padx=3, pady=3)
        ctk.CTkLabel(linha_referencias, text="Densidade (g/mL):", text_color=tema.SUAVE).pack(side="left", padx=(8, 4))
        dens = ctk.CTkEntry(linha_referencias, width=95, placeholder_text="g/mL")
        dens.pack(side="left", padx=3, pady=3)

        linha_estoque = ctk.CTkFrame(linha, fg_color="transparent")
        linha_estoque.pack(fill="x", padx=6, pady=(2, 6))
        opcoes = ["— sem vínculo com Almoxarifado —"] + [self._rotulo_produto(p) for p in self.produtos]
        ctk.CTkLabel(linha_estoque, text="Almoxarifado:", text_color=tema.SUAVE).pack(side="left", padx=(0, 4))
        produto = ctk.CTkComboBox(linha_estoque, width=250, values=opcoes,
                                  command=lambda valor: self._selecionar_produto(registro, valor))
        produto.set(opcoes[0])
        produto.pack(side="left", padx=3, pady=3)
        ctk.CTkLabel(linha_estoque, text="Preço manual (R$/unid.):", width=130,
                     font=ctk.CTkFont(size=11), text_color=tema.SUAVE).pack(side="left", padx=(8, 3))
        preco = ctk.CTkEntry(linha_estoque, width=90, placeholder_text="0,00")
        preco.pack(side="left", padx=3, pady=3)
        remover = ctk.CTkButton(
            linha_identificacao, text="×", width=28, height=28,
            fg_color=tema.ERRO_HOVER, hover_color=tema.ERRO_HOVER,
            command=lambda: self._remover_linha(registro)
        )
        remover.pack(side="left", padx=4)

        registro = {"frame": linha, "nome": nome, "qtd": qtd, "unidade": unidade, "fc": fc,
                    "medida": medida, "tbca": tbca, "npu": npu, "dens": dens,
                    "produto": produto, "preco": preco}
        self.rows.append(registro)
        if item:
            nome.insert(0, item.get("nome") or "")
            qtd.insert(0, str(item.get("qtd_per_capita") or ""))
            unidade.set(item.get("unidade") or "g")
            fc.delete(0, "end"); fc.insert(0, str(item.get("fator_correcao") or 1))
            medida.insert(0, item.get("medida_caseira") or "")
            if item.get("tbca_id"):
                rotulo_tbca = next(
                    (rotulo for rotulo, alimento in self._tbca_por_rotulo.items()
                     if str(alimento["id_tbca"]) == str(item["tbca_id"])),
                    None,
                )
                if rotulo_tbca:
                    tbca.set(rotulo_tbca)
            else:
                produto_com_rotulo=bool(item.get("produto_com_rotulo"))
                tbca.set("— usar rótulo da embalagem —" if produto_com_rotulo else "— selecionar alimento do banco de dados nutricional —")
            npu.insert(0, str(item.get("npu") if item.get("npu") is not None else ""))
            dens.insert(0, str(item.get("densidade_g_ml") or ""))
            preco.insert(0, str(item.get("preco_unitario_manual") or ""))
            if item.get("id_produto_mobile") is not None:
                for op in opcoes[1:]:
                    if op.startswith(str(item["id_produto_mobile"]) + " |"):
                        produto.set(op)
                        break
            if item.get("tipo_produto")=="preparacao_pronta":
                # O produto já está preparado; a ficha pode representar sua porção servida.
                if not nome.get().strip():
                    nome.insert(0,item.get("nome_produto") or item.get("nome") or "")
            if item.get("produto_com_rotulo") and not item.get("tbca_id"):
                tbca.set("— usar rótulo da embalagem —")

    def _rotulo_produto(self, produto):
        sufixo=" — PRONTA" if produto.get("tipo_item")=="preparacao_pronta" else ""
        return f"{produto['id_mobile']} | {produto['nome']}{sufixo}"

    def _selecionar_tbca(self, registro, valor):
        """Vincula o nome escolhido ao código do alimento e preenche referências da própria tabela."""
        alimento = self._tbca_por_rotulo.get(valor)
        if not alimento:
            return
        nome = registro["nome"]
        nome.delete(0, "end")
        nome.insert(0, alimento["alimento"])
        if alimento.get("fc_referencia") not in (None, 0):
            registro["fc"].delete(0, "end")
            registro["fc"].insert(0, str(alimento["fc_referencia"]))
        if alimento.get("medida_caseira"):
            registro["medida"].delete(0, "end")
            registro["medida"].insert(0, str(alimento["medida_caseira"]))
        if alimento.get("npu") is not None:
            registro["npu"].delete(0, "end")
            registro["npu"].insert(0, str(alimento["npu"]))
        # Se houver um único produto do estoque associado a este código do alimento, vincula-o
        # automaticamente. Havendo mais de uma apresentação, exige escolha humana.
        correspondentes = [p for p in self.produtos if str(p.get("tbca_id") or "") == str(alimento["id_tbca"])]
        if len(correspondentes) == 1:
            produto = correspondentes[0]
            registro["produto"].set(self._rotulo_produto(produto))


    def _selecionar_produto(self, registro, valor):
        """Associa a fonte nutricional e diferencia insumos de preparações prontas."""
        produto = self._produtos_por_rotulo.get(valor)
        if not produto:
            return
        if produto.get("tipo_item")=="preparacao_pronta" and not registro["nome"].get().strip():
            registro["nome"].insert(0,produto.get("nome") or "")
        if produto.get("tbca_id"):
            rotulo = next((r for r, a in self._tbca_por_rotulo.items()
                           if str(a["id_tbca"]) == str(produto["tbca_id"])), None)
            if rotulo and registro["tbca"].get() in ("— selecionar alimento do banco de dados nutricional —","— usar rótulo da embalagem —"):
                registro["tbca"].set(rotulo)
                self._selecionar_tbca(registro, rotulo)
        elif produto.get("rotulo_porcao_qtd") is not None:
            registro["tbca"].set("— usar rótulo da embalagem —")
        else:
            registro["tbca"].set("— selecionar alimento do banco de dados nutricional —")

    def _remover_linha(self, registro):
        registro["frame"].destroy()
        if registro in self.rows:
            self.rows.remove(registro)

    def salvar(self):
        publico_ui = self.publico.get()
        publico = (
            "paciente_sem_sal" if publico_ui.startswith("Paciente") else
            "funcionario_normal" if publico_ui.startswith("Funcionário") else
            "revisar" if publico_ui.startswith("Revisar") else None
        )
        if publico is None:
            messagebox.showwarning(
                "Ficha técnica", "Selecione o público ou marque a ficha como pendente de revisão.",
                parent=self.janela
            )
            return
        ingredientes = []
        for linha in self.rows:
            if self._linha_ingrediente_vazia(linha):
                continue
            nome_ingrediente = linha["nome"].get().strip()
            quantidade = linha["qtd"].get().strip()
            codigo_tbca = _extrair_id_tbca(linha["tbca"].get())
            produto_txt = linha["produto"].get()
            id_produto = None
            if produto_txt != "— sem vínculo com Almoxarifado —" and " | " in produto_txt:
                try:
                    id_produto = int(produto_txt.split(" | ", 1)[0])
                except ValueError:
                    id_produto = None
            ingredientes.append({
                "nome": nome_ingrediente, "qtd_per_capita": quantidade,
                "unidade": linha["unidade"].get(), "fator_correcao": linha["fc"].get() or 1,
                "medida_caseira": linha["medida"].get().strip() or None,
                "tbca_id": codigo_tbca,
                "npu": linha["npu"].get().strip() or None,
                "densidade_g_ml": linha["dens"].get().strip() or None,
                "preco_unitario_manual": linha["preco"].get().strip() or None,
                "id_produto_mobile": id_produto,
            })
        if not ingredientes and publico != "revisar":
            messagebox.showwarning("Ficha técnica", "Adicione pelo menos um ingrediente ou marque a ficha como pendente de revisão.", parent=self.janela)
            return
        try:
            id_ficha = ga.salvar_ficha(
                self.tela.db, self.nome.get(), self.categoria.get(), self.porcoes.get(), ingredientes,
                descricao=self.descricao.get("1.0", "end").strip(),
                id_ficha=self.ficha["id_ficha"] if self.ficha else None,
                publico=publico)
            etapas = [linha.strip() for linha in self.etapas_preparo.get("1.0", "end").splitlines()
                      if linha.strip()]
            imagens = dict(self._imagens_pendentes)
            for tipo in self._imagens_removidas:
                imagens[tipo] = None
            ga.salvar_conteudo_visual_ficha(
                self.tela.db, id_ficha,
                modo_preparo=self.modo_preparo.get("1.0", "end").strip(),
                etapas=etapas, imagens=imagens)
        except Exception as exc:
            messagebox.showerror("Ficha técnica", str(exc), parent=self.janela)
            return
        self.janela.destroy()
        self.ao_salvar()


class PreparacoesDiaDialog:
    """Cadastro do cardápio esperado por dia/refeição, com vínculo opcional a uma ficha existente."""

    def __init__(self, app, db_path, data, ao_salvar):
        self.app,self.db,self.data,self.ao_salvar=app,db_path,data,ao_salvar
        self.janela=_PainelJanela(app, "Preparações esperadas — " + str(data), largura=760)
        self.janela.title("Preparações esperadas — "+data)
        self.janela.geometry("820x570")
        self.janela.transient(app);self.janela.grab_set()
        self.rows=[]
        self._etapa_atual = 0
        self.fichas=ga.listar_fichas_resumo(db_path)
        self.fichas_validas = [
            ficha for ficha in self.fichas
            if ficha.get("publico") in ("paciente_sem_sal", "funcionario_normal")
        ]
        self._fichas_menu_por_id = {str(x["id_ficha"]): x for x in self.fichas_validas}
        self._montar()
        self._carregar()

    def _montar(self):
        area = self.janela
        cabecalho = ctk.CTkFrame(area, fg_color="transparent")
        cabecalho.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(cabecalho, text="Montagem guiada do cardápio",
                     font=ctk.CTkFont(size=17, weight="bold"), text_color=VERDE_ESC).pack(anchor="w")
        self.lbl_etapa = ctk.CTkLabel(cabecalho, text="", font=ctk.CTkFont(size=11, weight="bold"),
                                      text_color=tema.SUAVE)
        self.lbl_etapa.pack(anchor="w", pady=(2, 3))
        self.progresso_etapas = ctk.CTkProgressBar(cabecalho, height=8)
        self.progresso_etapas.pack(fill="x", pady=(0, 2))
        passos=ctk.CTkFrame(cabecalho,fg_color="transparent")
        passos.pack(fill="x",pady=(3,1))
        self._passos_menu=[]
        for numero,titulo in enumerate(("Dia e refeição","Preparações","Revisão"),1):
            rotulo=ctk.CTkLabel(passos,text=f"{numero:02d}  {titulo}",
                                font=ctk.CTkFont(size=10,weight="bold"),
                                fg_color=tema.FUNDO,text_color=tema.SUAVE,corner_radius=6)
            rotulo.pack(side="left",fill="x",expand=True,padx=2,pady=2)
            self._passos_menu.append(rotulo)

        self.area_etapas = ctk.CTkFrame(area, fg_color="transparent")
        self.area_etapas.pack(fill="both", expand=True, padx=12, pady=3)
        self._telas = [ctk.CTkFrame(self.area_etapas, fg_color="transparent") for _ in range(3)]

        # Etapa 1 — data e refeição.
        tela = self._telas[0]
        ctk.CTkLabel(tela, text="1. Escolha o dia e a refeição",
                     font=ctk.CTkFont(size=14, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=5, pady=(8, 6))
        dados = ctk.CTkFrame(tela, fg_color=tema.FUNDO, corner_radius=7)
        dados.pack(fill="x", padx=5, pady=5)
        ctk.CTkLabel(dados, text="Data").grid(row=0, column=0, sticky="w", padx=9, pady=12)
        self.e_data = tema.CampoData(dados, width=130, placeholder_text="DD/MM/AAAA")
        self.e_data.grid(row=0, column=1, sticky="w", padx=5, pady=12)
        self.e_data.insert(0, tema.data_para_br(self.data))
        ctk.CTkLabel(dados, text="Refeição").grid(row=0, column=2, sticky="w", padx=(14, 5), pady=12)
        self.cb_ref = ctk.CTkComboBox(
            dados, width=165, values=["desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"],
            command=self._mudar_refeicao)
        self.cb_ref.set("almoco")
        self.cb_ref.grid(row=0, column=3, sticky="w", padx=5, pady=12)
        self._refeicao_atual = "almoco"
        _btn(dados, "Carregar cardápio salvo", self._carregar, 175,
             cor=CINZA, hover=tema.SUAVE).grid(row=0, column=4, padx=8, pady=12)

        # Etapa 2 — inclusão de preparações.
        tela = self._telas[1]
        ctk.CTkLabel(tela, text="2. Adicione as preparações desta refeição",
                     font=ctk.CTkFont(size=14, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=4, pady=(5, 2))
        bloco = ctk.CTkFrame(tela, fg_color=tema.FUNDO, corner_radius=7)
        bloco.pack(fill="x", padx=4, pady=4)
        bloco.grid_columnconfigure(0, weight=3, uniform="preparacao_menu")
        bloco.grid_columnconfigure(1, weight=2, uniform="preparacao_menu")
        op = [
            f"{x['id_ficha']} | {'[PACIENTE — SEM SAL]' if x.get('publico') == 'paciente_sem_sal' else '[FUNCIONÁRIO/ACOMPANHANTE — NORMAL]'} {x['nome']}"
            for x in self.fichas_validas
        ]
        self.cb_ficha = ctk.CTkComboBox(
            bloco, width=360, values=op or ["— nenhuma ficha técnica disponível —"],
            command=self._selecionar_ficha_menu,
        )
        self.cb_ficha.set("— selecione uma ficha técnica —" if op else "— nenhuma ficha técnica disponível —")
        self.cb_ficha.grid(row=0, column=0, columnspan=2, sticky="ew", padx=8, pady=(8, 5))
        ctk.CTkLabel(bloco, text="Porções que serão produzidas").grid(
            row=1, column=0, sticky="w", padx=8, pady=(2, 1)
        )
        self.e_porcoes = ctk.CTkEntry(bloco, width=150, placeholder_text="Ex.: 120")
        self.e_porcoes.grid(row=1, column=1, sticky="ew", padx=8, pady=(2, 1))
        ctk.CTkLabel(bloco, text="Grupo no cardápio").grid(
            row=2, column=0, sticky="w", padx=8, pady=(3, 1)
        )
        self.cb_categoria = ctk.CTkComboBox(bloco, width=190, values=[])
        self.cb_categoria.grid(row=2, column=1, sticky="ew", padx=8, pady=(3, 1))
        _btn(bloco, "Adicionar ficha ao cardápio", self._adicionar, 220).grid(
            row=3, column=0, columnspan=2, sticky="e", padx=8, pady=(5, 8)
        )
        self.lbl_ficha_menu = ctk.CTkLabel(
            bloco, text="As quantidades dos ingredientes serão multiplicadas pelas porções informadas.",
            anchor="w", justify="left", text_color=tema.SUAVE,
            font=ctk.CTkFont(size=10), wraplength=660,
        )
        self.lbl_ficha_menu.grid(row=4, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 7))
        self._atualizar_categorias()
        ctk.CTkLabel(
            tela,
            text=("Adicione somente fichas técnicas cadastradas e classificadas. "
                  "Escolha a preparação e informe quantas porções serão produzidas; o sistema recalcula a necessidade de todos os ingredientes."),
            text_color=tema.SUAVE, font=ctk.CTkFont(size=10), wraplength=700,
            justify="left", anchor="w").pack(fill="x", padx=5, pady=(1, 3))
        frame, self.tree = _tree(tela, [
            ("categoria","Grupo",125,"w"), ("nome","Preparação",235,"w"),
            ("porcoes","Porções previstas",115,"e"), ("ficha","Ficha vinculada",220,"w")
        ], altura=6)
        self.tree.configure(show="tree headings")
        self.tree.heading("#0", text="")
        self.tree.column("#0", width=22, minwidth=22, stretch=False)
        self.tree.tag_configure("grupo_menu", font=("TkDefaultFont", 10, "bold"),
                                background=tema.cor_atual(tema.FUNDO),
                                foreground=tema.cor_atual(tema.TEXTO))
        frame.pack(fill="both", expand=True, padx=4, pady=4)
        self.tree.bind("<Double-1>", self._editar_preparacao_selecionada)

        # Etapa 3 — revisão final.
        tela = self._telas[2]
        ctk.CTkLabel(tela, text="3. Conferência do cardápio",
                     font=ctk.CTkFont(size=14, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=4, pady=(6, 4))
        caixa = ctk.CTkScrollableFrame(tela, fg_color=tema.FUNDO)
        caixa.pack(fill="both", expand=True, padx=4, pady=4)
        self.lbl_revisao = ctk.CTkLabel(caixa, text="", justify="left", anchor="nw",
                                        wraplength=740, font=ctk.CTkFont(size=11))
        self.lbl_revisao.pack(fill="x", padx=10, pady=10)

        # Legenda fixa no rodapé com instruções específicas.
        rodape = ctk.CTkFrame(area, fg_color="transparent")
        rodape.pack(side="bottom", fill="x", padx=14, pady=(2, 9))
        legenda = ctk.CTkFrame(rodape, fg_color=tema.FUNDO, corner_radius=7)
        legenda.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(legenda, text="O que fazer nesta etapa",
                     font=ctk.CTkFont(size=10, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=9, pady=(5, 0))
        self.lbl_orientacao = ctk.CTkLabel(legenda, text="", justify="left", anchor="w",
                                           wraplength=1000, font=ctk.CTkFont(size=10))
        self.lbl_orientacao.pack(fill="x", padx=9, pady=(1, 6))
        acoes = ctk.CTkFrame(rodape, fg_color="transparent")
        acoes.pack(fill="x")
        _btn(acoes, "Cancelar", self.janela.destroy, 100, cor=CINZA, hover=tema.SUAVE).pack(side="left")
        self.btn_voltar = _btn(acoes, "Voltar", self._voltar_etapa, 100, cor=CINZA, hover=tema.SUAVE)
        self.btn_voltar.pack(side="right", padx=(5, 0))
        self.btn_avancar = _btn(acoes, "Avançar", self._avancar_etapa, 115)
        self.btn_avancar.pack(side="right")
        self.btn_salvar = _btn(acoes, "Salvar cardápio", self._salvar, 150)
        self._mostrar_etapa(0)

    def _mostrar_etapa(self, indice):
        titulos = ["Dia e refeição", "Preparações", "Conferência final"]
        orientacoes = [
            ("Informe a data no formato DD/MM/AAAA e selecione a refeição. "
             "Use 'Carregar cardápio salvo' para consultar o que já foi cadastrado para esse dia e horário."),
            ("Adicione cada preparação, selecione a ficha técnica correta e informe as porções previstas. "
             "A classificação aparece no seletor: paciente — sem sal ou funcionário/acompanhante — normal. "
             "Não escolha uma ficha com público pendente."),
            ("Confira a lista antes de salvar. Fichas sem classificação ou sem vínculo não compõem o cálculo nutricional completo. "
             "Depois de salvar, publique o Menu do Dia na tela anterior. "
             "O cardápio previsto não significa que a refeição foi efetivamente consumida.")
        ]
        self._etapa_atual = max(0, min(int(indice), len(self._telas) - 1))
        for tela in self._telas:
            tela.pack_forget()
        self._telas[self._etapa_atual].pack(fill="both", expand=True)
        self.lbl_etapa.configure(text=f"Etapa {self._etapa_atual + 1} de 3 — {titulos[self._etapa_atual]}")
        self.progresso_etapas.set((self._etapa_atual + 1) / len(self._telas))
        for indice,rotulo in enumerate(self._passos_menu):
            rotulo.configure(text_color=VERDE_ESC if indice<=self._etapa_atual else tema.SUAVE,
                             fg_color=tema.VERDE_CLARO if indice<=self._etapa_atual else tema.FUNDO)
        self.lbl_orientacao.configure(text=orientacoes[self._etapa_atual])
        self.btn_voltar.configure(state="disabled" if self._etapa_atual == 0 else "normal")
        self.btn_avancar.pack_forget()
        self.btn_salvar.pack_forget()
        if self._etapa_atual < len(self._telas) - 1:
            self.btn_avancar.pack(side="right")
        else:
            self._atualizar_revisao()
            self.btn_salvar.pack(side="right")

    def _avancar_etapa(self):
        if self._etapa_atual == 0:
            try:
                self.data = ga._data_iso(self.e_data.get().strip())
                if self.cb_ref.get().strip() not in {"desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"}:
                    raise ValueError("Selecione uma refeição válida.")
            except Exception as exc:
                messagebox.showwarning("Cardápio do dia", str(exc), parent=self.janela)
                return
        self._mostrar_etapa(self._etapa_atual + 1)

    def _voltar_etapa(self):
        self._mostrar_etapa(self._etapa_atual - 1)

    def _atualizar_revisao(self):
        if not hasattr(self, "lbl_revisao"):
            return
        fichas_por_id = {str(x["id_ficha"]): x for x in self.fichas}
        nomes_refeicao = {"desjejum": "Desjejum", "colacao": "Colação", "almoco": "Almoço",
                          "lanche": "Lanche da tarde", "jantar": "Jantar", "ceia": "Ceia"}
        linhas = [
            f"Data: {self.e_data.get().strip()}",
            f"Refeição: {nomes_refeicao.get(self.cb_ref.get(), self.cb_ref.get())}",
            f"Preparações cadastradas: {len(self.rows)}", ""
        ]
        sem_ficha = sem_publico = pacientes = equipe = 0
        for numero, item in enumerate(self.rows, 1):
            ficha = fichas_por_id.get(str(item.get("id_ficha"))) if item.get("id_ficha") else None
            if not ficha:
                sem_ficha += 1
                nome_ficha, publico = "—", "Sem ficha vinculada"
            else:
                nome_ficha = ficha["nome"]
                publico = {
                    "paciente_sem_sal": "Paciente — sem sal",
                    "funcionario_normal": "Funcionário/acompanhante — normal"
                }.get(ficha.get("publico"), "Público pendente — revisar")
                if ficha.get("publico") == "paciente_sem_sal":
                    pacientes += 1
                elif ficha.get("publico") == "funcionario_normal":
                    equipe += 1
                else:
                    sem_publico += 1
            linhas.append(
                f"{numero}. {nome_ficha} — {item.get('porcoes_previstas') or 'porções não informadas'} porções"
            )
            linhas.append(f"   Ficha: {nome_ficha} | {publico}")
        linhas.extend(["", f"Versões para pacientes: {pacientes}",
                       f"Versões para funcionários/acompanhantes: {equipe}"])
        if sem_ficha:
            linhas.append(f"ATENÇÃO: {sem_ficha} preparação(ões) sem ficha. Não entram no cálculo da oferta oral.")
        if sem_publico:
            linhas.append(f"ATENÇÃO: {sem_publico} ficha(s) com público pendente. Revise antes de publicar.")
        if not self.rows:
            linhas.append("Nenhuma preparação cadastrada. O cardápio será salvo vazio para esta refeição.")
        self.lbl_revisao.configure(text="\n".join(linhas))

    def _mudar_refeicao(self, nova_refeicao):
        if nova_refeicao == self._refeicao_atual:
            return
        if self.rows and not messagebox.askyesno(
                "Trocar refeição",
                "A lista será carregada novamente. Alterações ainda não salvas serão descartadas. Continuar?",
                parent=self.janela):
            self.cb_ref.set(self._refeicao_atual)
            self._atualizar_categorias()
            return
        self._refeicao_atual=nova_refeicao
        self._atualizar_categorias()
        self._carregar()

    def _selecionar_ficha_menu(self, valor=None):
        valor = str(valor or self.cb_ficha.get())
        try:
            id_ficha = int(valor.split("|", 1)[0].strip())
        except (TypeError, ValueError):
            self.lbl_ficha_menu.configure(
                text="Cadastre e classifique uma ficha técnica antes de montar o cardápio.",
                text_color=tema.LARANJA_TEXTO,
            )
            return
        ficha = self._fichas_menu_por_id.get(str(id_ficha))
        if not ficha:
            self.lbl_ficha_menu.configure(
                text="Ficha não disponível ou com classificação pendente.",
                text_color=tema.LARANJA_TEXTO,
            )
            return
        publico = (
            "Paciente — sem sal" if ficha["publico"] == "paciente_sem_sal"
            else "Funcionário/acompanhante — normal"
        )
        self.lbl_ficha_menu.configure(
            text=f"{ficha['nome']} · {publico} · rendimento da receita-base: "
                 f"{_fmt_num(ficha.get('porcoes'), 0)} porções. Todos os ingredientes serão escalados automaticamente.",
            text_color=VERDE_ESC,
        )

    def _editar_preparacao_selecionada(self, _evento=None):
        selecionados = self.tree.selection()
        if not selecionados or not str(selecionados[0]).startswith("prep:"):
            return
        try:
            indice = int(str(selecionados[0]).split(":", 1)[1])
            item = self.rows[indice]
        except (ValueError, IndexError):
            return
        ficha_id = item.get("id_ficha")
        if ficha_id in (None, ""):
            self.lbl_ficha_menu.configure(
                text="Esta preparação antiga não está vinculada a uma ficha técnica; mantenha-a para consulta ou remova-a.",
                text_color=tema.LARANJA_TEXTO,
            )
            return
        ficha = self._fichas_menu_por_id.get(str(ficha_id))
        if not ficha:
            return
        rotulo = next(
            (opcao for opcao in self.cb_ficha.cget("values")
             if str(opcao).split("|", 1)[0].strip() == str(ficha_id)),
            None,
        )
        if rotulo:
            self.cb_ficha.set(rotulo)
            self._selecionar_ficha_menu(rotulo)
        self.e_porcoes.delete(0, "end")
        self.e_porcoes.insert(0, str(item.get("porcoes_previstas") or ""))
        self.cb_categoria.set(_rotulo_categoria_menu(self.cb_ref.get(), item.get("categoria")))
        self.e_porcoes.focus_set()

    def _atualizar_categorias(self):
        opcoes=_categorias_menu(self.cb_ref.get())
        rotulos=[rotulo for rotulo,_valor in opcoes]
        self.cb_categoria.configure(values=rotulos)
        atual=self.cb_categoria.get() if hasattr(self,"cb_categoria") else ""
        self.cb_categoria.set(atual if atual in rotulos else rotulos[0])

    def _carregar(self):
        try:
            self.data=self.e_data.get().strip()
            self.rows=ga.listar_preparacoes_dia(self.db,self.data,self.cb_ref.get())
            self._render()
        except Exception as exc:
            messagebox.showerror("Preparações esperadas",str(exc),parent=self.janela)

    def _adicionar(self):
        texto_ficha = self.cb_ficha.get().strip()
        try:
            ficha_id = int(texto_ficha.split("|", 1)[0].strip())
        except (TypeError, ValueError):
            messagebox.showwarning(
                "Preparações esperadas",
                "Selecione uma ficha técnica cadastrada para adicionar ao cardápio.",
                parent=self.janela,
            )
            return
        ficha = self._fichas_menu_por_id.get(str(ficha_id))
        if not ficha or ficha.get("publico") not in ("paciente_sem_sal", "funcionario_normal"):
            messagebox.showwarning(
                "Preparações esperadas",
                "A ficha está indisponível ou possui classificação pendente. Revise-a antes de usar.",
                parent=self.janela,
            )
            return
        porcoes = ga._numero(self.e_porcoes.get())
        if porcoes is None or porcoes <= 0:
            messagebox.showwarning(
                "Preparações esperadas",
                "Informe quantas porções devem ser produzidas. O valor precisa ser maior que zero.",
                parent=self.janela,
            )
            return
        categoria = next((
            valor for rotulo, valor in _categorias_menu(self.cb_ref.get())
            if rotulo == self.cb_categoria.get()
        ), None)
        if not categoria:
            messagebox.showwarning(
                "Preparações esperadas", "Selecione o grupo da preparação.", parent=self.janela
            )
            return
        novo = {
            "nome": ficha["nome"], "porcoes_previstas": porcoes,
            "id_ficha": ficha_id, "categoria": categoria,
        }
        self.rows = [
            item for item in self.rows
            if str(item.get("id_ficha") or "") != str(ficha_id)
        ]
        self.rows.append(novo)
        self._render()
        self.e_porcoes.delete(0, "end")
        self.cb_ficha.set("— selecione uma ficha técnica —")
        self.lbl_ficha_menu.configure(
            text="Selecione a próxima ficha. As porções definem a escala de todos os ingredientes.",
            text_color=tema.SUAVE,
        )

    def _render(self):
        # Mantém o estado de expansão das categorias enquanto a lista é atualizada.
        primeira_renderizacao=not getattr(self,"_render_iniciado",False)
        grupos_existentes=set(self.tree.get_children(""))
        grupos_abertos={iid for iid in grupos_existentes
                        if self.tree.item(iid,"open")}
        for iid in self.tree.get_children():
            self.tree.delete(iid)

        def inserir_preparacao(parent, indice, r, categoria_visivel=True):
            ficha_registro=next((x for x in self.fichas
                                 if str(x["id_ficha"])==str(r.get("id_ficha"))),"")
            ficha_nome=(
                f"{'[PACIENTE — SEM SAL]' if ficha_registro.get('publico') == 'paciente_sem_sal' else '[FUNCIONÁRIO/ACOMPANHANTE — NORMAL]' if ficha_registro.get('publico') == 'funcionario_normal' else '[REVISAR PÚBLICO]'} {ficha_registro['nome']}"
                if ficha_registro else "— sem ficha —"
            )
            categoria=("Geral" if self.cb_ref.get() not in ("almoco","jantar") else
                       _rotulo_categoria_menu(self.cb_ref.get(),r.get("categoria")))
            self.tree.insert(parent,"end",iid=f"prep:{indice}",
                values=(categoria if categoria_visivel else "",r["nome"],
                        _fmt_num(r.get("porcoes_previstas")),ficha_nome),
                tags=("linha_par" if indice % 2 == 0 else "linha_impar",))

        if self.cb_ref.get() in ("almoco","jantar"):
            ordem=list(CATEGORIAS_MENU_PRINCIPAIS)
            agrupadas={valor:[] for _rotulo,valor in ordem}
            sem_categoria=[]
            outras={}
            for indice,r in enumerate(self.rows):
                categoria=r.get("categoria")
                if categoria in agrupadas:
                    agrupadas[categoria].append((indice,r))
                elif not categoria:
                    sem_categoria.append((indice,r))
                else:
                    outras.setdefault(categoria,[]).append((indice,r))
            for rotulo,valor in ordem:
                itens=agrupadas[valor]
                if not itens:
                    continue
                gid=f"grupo:{valor}"
                self.tree.insert("","end",iid=gid,values=(rotulo,"","",""),
                                 open=(primeira_renderizacao or gid in grupos_abertos or gid not in grupos_existentes),
                                 tags=("grupo_menu",))
                for indice,r in itens:
                    inserir_preparacao(gid,indice,r,False)
            for categoria,itens in outras.items():
                gid=f"grupo:{categoria}"
                self.tree.insert("","end",iid=gid,
                    values=(_rotulo_categoria_menu(self.cb_ref.get(),categoria),"","",""),
                    open=(primeira_renderizacao or gid in grupos_abertos or gid not in grupos_existentes),tags=("grupo_menu",))
                for indice,r in itens:
                    inserir_preparacao(gid,indice,r,False)
            if sem_categoria:
                gid="grupo:sem_categoria"
                self.tree.insert("","end",iid=gid,values=("Sem categoria","","",""),
                                 open=(gid in grupos_abertos or not grupos_abertos),
                                 tags=("grupo_menu",))
                for indice,r in sem_categoria:
                    inserir_preparacao(gid,indice,r,False)
        else:
            # Desjejum, colação, lanche e ceia permanecem em lista única (categoria Geral).
            for indice,r in enumerate(self.rows):
                inserir_preparacao("",indice,r,True)
        self._render_iniciado=True
        self._atualizar_revisao()

    def _remover(self):
        sel=self.tree.selection()
        if not sel:return
        iid=sel[0]
        if not iid.startswith("prep:"):
            messagebox.showinfo("Preparações esperadas",
                                "Selecione uma preparação dentro de uma categoria para removê-la.",
                                parent=self.janela)
            return
        idx=int(iid.split(":",1)[1])
        if 0<=idx<len(self.rows):
            self.rows.pop(idx);self._render()

    def _salvar(self):
        try:
            total=ga.salvar_preparacoes_dia(self.db,self.e_data.get().strip(),self.cb_ref.get(),self.rows)
            self.data=self.e_data.get().strip()
            self.janela.destroy()
            messagebox.showinfo("Preparações esperadas",f"{total} preparação(ões) salva(s).",parent=self.app)
            self.ao_salvar()
        except Exception as exc:
            messagebox.showerror("Preparações esperadas",str(exc),parent=self.janela)


class AlocarRetiradaDialog:
    """Distribui uma retirada entre as preparações, uso geral ou perdas."""

    TIPOS={"Preparação":"preparacao","Uso geral / não identificado":"uso_geral","Perda":"perda"}

    def __init__(self,app,db_path,movimento,ao_salvar):
        self.app,self.db,self.mov,self.ao_salvar=app,db_path,movimento,ao_salvar
        self.janela=_PainelJanela(app, "Destinar retirada — " + str(movimento["item"]))
        self.janela.title("Destinar retirada — "+str(movimento["item"]))
        self.janela.geometry("920x620")
        self.janela.transient(app);self.janela.grab_set()
        self.rows=[]
        self.preps=[]
        self._montar()
        self._carregar_existentes()

    def _montar(self):
        m=self.mov
        preco=(_fmt_brl(m.get("preco_unitario_snapshot"))+" · "+
               {"historico":"histórico","atual_estimado":"preço atual estimado","pendente":"sem preço"}.get(m.get("origem_preco"),"sem preço"))
        ctk.CTkLabel(self.janela,
            text=f"{m['data']} {m['hora']} · {m['item']} · retirada { _fmt_num(m['qtd'])} {m['unidade']} · {preco}",
            anchor="w",justify="left",wraplength=880).pack(fill="x",padx=14,pady=(12,6))
        filt=ctk.CTkFrame(self.janela,fg_color="transparent");filt.pack(fill="x",padx=12,pady=5)
        ctk.CTkLabel(filt,text="Preparações da data").pack(side="left")
        self.e_data_prep=tema.CampoData(filt,width=112,placeholder_text="DD/MM/AAAA");self.e_data_prep.pack(side="left",padx=4);self.e_data_prep.insert(0,tema.data_para_br(m["data"]))
        self.cb_ref=ctk.CTkComboBox(filt,width=130,values=["todas","desjejum","colacao","almoco","lanche","jantar","ceia"])
        self.cb_ref.set("todas");self.cb_ref.pack(side="left",padx=4)
        _btn(filt,"Carregar preparações",self._carregar_preps,145,cor=CINZA,hover=tema.SUAVE).pack(side="left",padx=4)
        area=ctk.CTkFrame(self.janela);area.pack(fill="x",padx=14,pady=6)
        self.cb_tipo=ctk.CTkComboBox(area,width=200,values=list(self.TIPOS))
        self.cb_tipo.set("Preparação");self.cb_tipo.pack(side="left",padx=5,pady=8)
        self.cb_prep=ctk.CTkComboBox(area,width=360,values=["— selecione —"])
        self.cb_prep.set("— selecione —");self.cb_prep.pack(side="left",padx=5,pady=8)
        self.e_qtd=ctk.CTkEntry(area,width=100,placeholder_text="Quantidade")
        self.e_qtd.pack(side="left",padx=5,pady=8)
        _btn(area,"Adicionar destino",self._adicionar,135).pack(side="left",padx=5)
        defs=[("tipo","Destino",180,"w"),("qtd","Quantidade",110,"e"),("un","Unidade",80,"center"),
              ("custo","Custo",110,"e")]
        frame,self.tree=_tree(self.janela,defs,altura=12)
        frame.pack(fill="both",expand=True,padx=14,pady=6)
        self.lbl_pendente=ctk.CTkLabel(self.janela,text="",anchor="w")
        self.lbl_pendente.pack(fill="x",padx=16,pady=(0,5))
        rod=ctk.CTkFrame(self.janela,fg_color="transparent");rod.pack(fill="x",padx=14,pady=(4,12))
        _btn(rod,"Remover destino",self._remover,135,cor=LARANJA,hover=tema.LARANJA).pack(side="left")
        _btn(rod,"Salvar destinações",self._salvar,155).pack(side="right")

    def _carregar_preps(self):
        try:
            data=self.e_data_prep.get().strip()
            ref=self.cb_ref.get()
            self.preps=ga.listar_preparacoes_dia(self.db,data,None if ref=="todas" else ref)
            opts=["— selecione —"]+[f"{p['id_preparacao_dia']} | {p['data']} | {p['refeicao']} | {p['nome']}" for p in self.preps]
            self.cb_prep.configure(values=opts);self.cb_prep.set(opts[0])
        except Exception as exc:
            messagebox.showerror("Destinação da retirada",str(exc),parent=self.janela)

    def _carregar_existentes(self):
        try:
            existentes=ga.listar_alocacoes_retirada(self.db,self.mov["data"],self.mov["id_mobile"])
            for a in existentes:
                self.rows.append({"tipo_destino":a["tipo_destino"],"id_preparacao_dia":a.get("id_preparacao_dia"),
                    "quantidade":float(a["quantidade"]),"nome":a["preparacao_nome_snapshot"]})
            self._render()
        except Exception as exc:
            messagebox.showerror("Destinação da retirada",str(exc),parent=self.janela)

    def _adicionar(self):
        tipo=self.TIPOS[self.cb_tipo.get()]
        qtd=ga._numero(self.e_qtd.get())
        if qtd is None or qtd<=0:
            messagebox.showwarning("Destinação da retirada","Informe uma quantidade maior que zero.",parent=self.janela);return
        pid=None;nome="Uso geral / não identificado" if tipo=="uso_geral" else "Perda"
        if tipo=="preparacao":
            txt=self.cb_prep.get()
            if " | " not in txt:
                messagebox.showwarning("Destinação da retirada","Selecione uma preparação.",parent=self.janela);return
            pid=int(txt.split(" | ",1)[0])
            p=next((x for x in self.preps if x["id_preparacao_dia"]==pid),None)
            nome=p["nome"] if p else txt
        self.rows.append({"tipo_destino":tipo,"id_preparacao_dia":pid,"quantidade":qtd,"nome":nome})
        self._render();self.e_qtd.delete(0,"end")

    def _render(self):
        for iid in self.tree.get_children():self.tree.delete(iid)
        total=sum(float(x["quantidade"]) for x in self.rows)
        for i,r in enumerate(self.rows):
            tipo={"preparacao":"Preparação: "+r["nome"],"uso_geral":"Uso geral / não identificado","perda":"Perda"}[r["tipo_destino"]]
            unit=self.mov["unidade"]
            preco=self.mov.get("preco_unitario_snapshot")
            custo=float(r["quantidade"])*float(preco) if preco is not None else None
            self.tree.insert(
                "", "end", iid=str(i),
                values=(tipo, _fmt_num(r["quantidade"]), unit, _fmt_brl(custo)),
                tags=("linha_par" if i % 2 == 0 else "linha_impar",)
            )
        pend=max(0,float(self.mov["qtd"])-total)
        self.lbl_pendente.configure(text=f"Retirada: {_fmt_num(self.mov['qtd'])} {self.mov['unidade']} · Destinado: {_fmt_num(total)} · Sem destino: {_fmt_num(pend)} {self.mov['unidade']}")
        if total>float(self.mov["qtd"])+1e-8:
            self.lbl_pendente.configure(text=self.lbl_pendente.cget("text")+" — a soma ultrapassa a retirada; corrija antes de salvar.",text_color=tema.ERRO)
        else:
            self.lbl_pendente.configure(text_color=tema.TEXTO)

    def _remover(self):
        sel=self.tree.selection()
        if not sel:return
        self.rows.pop(int(sel[0]));self._render()

    def _salvar(self):
        try:
            r=ga.salvar_alocacoes_retirada(self.db,self.mov["data"],self.mov["id_mobile"],self.rows,
                                           usuario=os.environ.get("USERNAME") or os.environ.get("USER") or "desktop")
            self.janela.destroy()
            messagebox.showinfo("Destinação salva",
                f"Revisão {r['revisao']} salva. Destinado: {_fmt_num(r['alocada'])} {self.mov['unidade']} · Sem destino: {_fmt_num(r['pendente'])} {self.mov['unidade']}",
                parent=self.app)
            self.ao_salvar()
        except Exception as exc:
            messagebox.showerror("Destinação da retirada",str(exc),parent=self.janela)

class RegistroProducaoDialog:
    """Formulário para registrar porções, faltas e perdas por cuba."""

    REFEICOES = ["desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"]

    def __init__(self, app, db_path, data, ao_salvar):
        self.app, self.db, self.data, self.ao_salvar = app, db_path, data, ao_salvar
        self.janela = _PainelJanela(app, "Registro diário de produção")
        self.janela.title("Registro diário de produção")
        self.janela.geometry("900x740")
        self.janela.transient(app)
        self.janela.grab_set()
        self.preparacoes, self.linhas_cubas = {}, []
        self._montar()
        self._carregar_preparacoes()

    def _montar(self):
        area = self.janela
        ctk.CTkLabel(area, text="Fechamento da preparação",
                     font=ctk.CTkFont(size=19, weight="bold"), text_color=VERDE_ESC).pack(
                         anchor="w", padx=16, pady=(14, 3))
        ctk.CTkLabel(area, text="Registre o resultado real. Informe sobras e desperdícios separadamente para cada cuba.",
                     font=ctk.CTkFont(size=11), text_color=tema.SUAVE, wraplength=850,
                     justify="left").pack(anchor="w", padx=16, pady=(0, 10))
        filtros = ctk.CTkFrame(area, fg_color="transparent")
        filtros.pack(fill="x", padx=14, pady=4)
        ctk.CTkLabel(filtros, text="Data").pack(side="left")
        self.e_data = tema.CampoData(filtros, width=120, placeholder_text="DD/MM/AAAA")
        self.e_data.pack(side="left", padx=5)
        self.e_data.insert(0, tema.data_para_br(self.data))
        ctk.CTkLabel(filtros, text="Refeição").pack(side="left", padx=(12, 3))
        self.cb_ref = ctk.CTkComboBox(filtros, width=145, values=self.REFEICOES,
                                      command=lambda _v: self._carregar_preparacoes())
        self.cb_ref.set("almoco")
        self.cb_ref.pack(side="left")
        _btn(filtros, "Carregar", self._carregar_preparacoes, 100,
             cor=CINZA, hover=tema.SUAVE).pack(side="left", padx=6)
        selecao = ctk.CTkFrame(area)
        selecao.pack(fill="x", padx=14, pady=5)
        ctk.CTkLabel(selecao, text="Preparação do cardápio").pack(anchor="w", padx=10, pady=(8, 2))
        self.cb_preparacao = ctk.CTkComboBox(selecao, values=[], command=self._selecionar_preparacao)
        self.cb_preparacao.pack(fill="x", padx=10, pady=(0, 8))
        self.lbl_ficha = ctk.CTkLabel(selecao, text="Selecione uma preparação do cardápio.",
                                      text_color=tema.SUAVE, anchor="w")
        self.lbl_ficha.pack(fill="x", padx=10, pady=(0, 8))
        dados = ctk.CTkFrame(area)
        dados.pack(fill="x", padx=14, pady=5)
        self.e_planejadas = self._campo(dados, "Porções planejadas", "0", 0, 0)
        self.e_produzidas = self._campo(dados, "Porções produzidas", "", 0, 1)
        self.e_faltantes = self._campo(dados, "Porções faltantes", "0", 0, 2)
        self.e_peso = self._campo(dados, "Peso por porção (g), opcional", "", 1, 0)
        self.e_usuario = self._campo(dados, "Responsável", getpass.getuser(), 1, 1)
        self.var_faltou = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(dados, text="Não foi produzida/disponibilizada",
                        variable=self.var_faltou).grid(row=1, column=2, sticky="w", padx=8, pady=10)
        for coluna in range(3):
            dados.grid_columnconfigure(coluna, weight=1)
        bloco = ctk.CTkFrame(area)
        bloco.pack(fill="both", expand=True, padx=14, pady=5)
        cab = ctk.CTkFrame(bloco, fg_color="transparent")
        cab.pack(fill="x", padx=8, pady=(8, 3))
        ctk.CTkLabel(cab, text="Sobras e desperdícios por cuba (kg)",
                     font=ctk.CTkFont(size=13, weight="bold")).pack(side="left")
        _btn(cab, "＋ Adicionar cuba", self._adicionar_cuba, 135,
             cor=CINZA, hover=tema.SUAVE).pack(side="right")
        self.cubas_frame = ctk.CTkScrollableFrame(bloco, height=180)
        self.cubas_frame.pack(fill="both", expand=True, padx=7, pady=(2, 8))
        self._adicionar_cuba()
        ctk.CTkLabel(area, text="Observação operacional").pack(anchor="w", padx=16, pady=(5, 1))
        self.txt_observacao = AutoGrowTextbox(area, height=50)
        self.txt_observacao.pack(fill="x", padx=14, pady=(0, 8))
        rodape = ctk.CTkFrame(area, fg_color="transparent")
        rodape.pack(fill="x", padx=14, pady=(0, 14))
        _btn(rodape, "Cancelar", self.janela.destroy, 110, cor=CINZA, hover=tema.SUAVE).pack(side="left")
        _btn(rodape, "Salvar produção", self._salvar, 155).pack(side="right")

    def _campo(self, raiz, rotulo, valor, linha, coluna):
        bloco = ctk.CTkFrame(raiz, fg_color="transparent")
        bloco.grid(row=linha, column=coluna, sticky="ew", padx=6, pady=5)
        ctk.CTkLabel(bloco, text=rotulo, anchor="w", font=ctk.CTkFont(size=10)).pack(anchor="w")
        entrada = ctk.CTkEntry(bloco)
        entrada.pack(fill="x", pady=(2, 0))
        if valor:
            entrada.insert(0, str(valor))
        return entrada

    def _carregar_preparacoes(self):
        try:
            data, refeicao = self.e_data.get().strip(), self.cb_ref.get().strip().lower()
            self.preparacoes = {
                f"{p['id_preparacao_dia']} | {p.get('nome_ficha') or p['nome']}": p
                for p in ga.listar_preparacoes_dia(self.db, data, refeicao)
            }
            opcoes = list(self.preparacoes)
            self.cb_preparacao.configure(values=opcoes)
            self.cb_preparacao.set(opcoes[0] if opcoes else "")
            if opcoes:
                self._selecionar_preparacao(opcoes[0])
            else:
                self.e_planejadas.delete(0, "end")
                self.e_planejadas.insert(0, "0")
                self.lbl_ficha.configure(text="Não há preparações esperadas para esta data e refeição.")
        except Exception as exc:
            messagebox.showerror("Preparações do dia", str(exc), parent=self.janela)

    def _selecionar_preparacao(self, valor):
        p = self.preparacoes.get(valor)
        if p:
            self.e_planejadas.delete(0, "end")
            self.e_planejadas.insert(0, str(p.get("porcoes_previstas") or 0))
            self.lbl_ficha.configure(text=f"Ficha: {p.get('nome_ficha') or 'Sem ficha vinculada'} · Categoria: {p.get('categoria') or 'Geral'}")

    def _adicionar_cuba(self):
        linha = ctk.CTkFrame(self.cubas_frame, fg_color="transparent")
        linha.pack(fill="x", pady=3)
        nome = ctk.CTkEntry(linha, width=135, placeholder_text="Cuba/panela")
        nome.pack(side="left", padx=3)
        sobra = ctk.CTkEntry(linha, width=100, placeholder_text="Sobra kg")
        sobra.pack(side="left", padx=3)
        desperdicio = ctk.CTkEntry(linha, width=110, placeholder_text="Desperdício kg")
        desperdicio.pack(side="left", padx=3)
        obs = ctk.CTkEntry(linha, placeholder_text="Observação")
        obs.pack(side="left", fill="x", expand=True, padx=3)
        _btn(linha, "Remover", lambda: self._remover_cuba(linha), 75,
             cor=LARANJA, hover=tema.LARANJA).pack(side="right", padx=3)
        self.linhas_cubas.append((linha, nome, sobra, desperdicio, obs))

    def _remover_cuba(self, linha):
        self.linhas_cubas = [r for r in self.linhas_cubas if r[0] is not linha]
        linha.destroy()

    def _salvar(self):
        try:
            p = self.preparacoes.get(self.cb_preparacao.get())
            if not p:
                raise ValueError("Selecione uma preparação do cardápio esperado.")
            cubas = []
            for _linha, nome, sobra, desperdicio, obs in self.linhas_cubas:
                if not any(x.get().strip() for x in (nome, sobra, desperdicio, obs)):
                    continue
                cubas.append({"identificacao": nome.get().strip(),
                              "peso_sobra_kg": sobra.get().strip() or 0,
                              "peso_desperdicio_kg": desperdicio.get().strip() or 0,
                              "observacao": obs.get().strip()})
            registro = ga.salvar_registro_producao(
                self.db, p["id_preparacao_dia"], self.e_data.get().strip(),
                self.cb_ref.get().strip().lower(), self.e_planejadas.get().strip(),
                porcoes_produzidas=self.e_produzidas.get().strip() or None,
                porcoes_faltantes=self.e_faltantes.get().strip() or 0,
                faltou_preparacao=self.var_faltou.get(),
                peso_por_porcao_g=self.e_peso.get().strip() or None,
                cubas=cubas, observacao=self.txt_observacao.get("1.0", "end").strip(),
                usuario=self.e_usuario.get().strip())
            self.janela.destroy()
            messagebox.showinfo("Produção registrada",
                f"{registro['nome_preparacao_snapshot']}: {_fmt_num(registro['porcoes_produzidas'])} produzida(s), "
                f"{_fmt_num(registro['porcoes_faltantes'])} faltante(s), {len(registro['cubas'])} cuba(s).",
                parent=self.app)
            self.ao_salvar()
        except Exception as exc:
            messagebox.showerror("Registro de produção", str(exc), parent=self.janela)

class RegistroProducaoHistoricoDialog:
    """Consulta os registros de produção e detalha perdas por cuba."""

    def __init__(self, app, db_path, inicio, fim):
        self.app, self.db = app, db_path
        self.janela = _PainelJanela(app, "Histórico da produção")
        self.janela.title("Histórico da produção")
        self.janela.geometry("980x620")
        self.janela.transient(app)
        filtros = ctk.CTkFrame(self.janela, fg_color="transparent")
        filtros.pack(fill="x", padx=14, pady=(14, 6))
        ctk.CTkLabel(filtros, text="De").pack(side="left")
        self.e_inicio = ctk.CTkEntry(filtros, width=120)
        self.e_inicio.pack(side="left", padx=4)
        self.e_inicio.insert(0, inicio)
        ctk.CTkLabel(filtros, text="Até").pack(side="left", padx=(8, 0))
        self.e_fim = ctk.CTkEntry(filtros, width=120)
        self.e_fim.pack(side="left", padx=4)
        self.e_fim.insert(0, fim)
        _btn(filtros, "Consultar", self.carregar, 110).pack(side="left", padx=6)
        self.lbl_resumo = ctk.CTkLabel(self.janela, text="", anchor="w",
                                       text_color=tema.SUAVE)
        self.lbl_resumo.pack(fill="x", padx=16, pady=(0, 5))
        frame, self.tree = _tree(self.janela, [
            ("data", "Data", 95, "center"), ("refeicao", "Refeição", 95, "center"),
            ("preparacao", "Preparação", 220, "w"), ("categoria", "Categoria", 120, "w"),
            ("planejadas", "Planejadas", 85, "e"), ("produzidas", "Produzidas", 85, "e"),
            ("faltantes", "Faltantes", 85, "e"), ("status", "Situação", 130, "center"),
            ("responsavel", "Responsável", 130, "w")
        ], altura=18)
        frame.pack(fill="both", expand=True, padx=12, pady=6)
        self.tree.bind("<Double-1>", lambda _e: self.detalhar())
        rodape = ctk.CTkFrame(self.janela, fg_color="transparent")
        rodape.pack(fill="x", padx=14, pady=(4, 12))
        _btn(rodape, "Ver detalhes e cubas", self.detalhar, 180).pack(side="left")
        _btn(rodape, "Fechar", self.janela.destroy, 100, cor=CINZA, hover=tema.SUAVE).pack(side="right")
        self.carregar()

    def carregar(self):
        try:
            registros = ga.listar_registros_producao(
                self.db, self.e_inicio.get().strip(), self.e_fim.get().strip())
            self.tree.delete(*self.tree.get_children())
            for indice, r in enumerate(registros):
                situacao = "Não produzida" if r.get("faltou_preparacao") else (
                    "Com falta" if float(r.get("porcoes_faltantes") or 0) > 0 else "Registrada")
                self.tree.insert("", "end", iid=str(r["id_registro"]), values=(
                    r["data"], r["refeicao"], r["nome_preparacao_snapshot"],
                    r.get("categoria_snapshot") or "Geral",
                    _fmt_num(r.get("porcoes_planejadas"), 0),
                    _fmt_num(r.get("porcoes_produzidas"), 0),
                    _fmt_num(r.get("porcoes_faltantes"), 0), situacao,
                    r.get("usuario") or "—"),
                    tags=("linha_par" if indice % 2 == 0 else "linha_impar",))
            total = len(registros)
            faltas = sum(float(r.get("porcoes_faltantes") or 0) for r in registros)
            nao_produzidas = sum(bool(r.get("faltou_preparacao")) for r in registros)
            self.lbl_resumo.configure(
                text=f"{total} registro(s) · {nao_produzidas} preparação(ões) não produzida(s) · "
                     f"{_fmt_num(faltas, 0)} porção(ões) faltante(s)")
        except Exception as exc:
            messagebox.showerror("Histórico da produção", str(exc), parent=self.janela)

    def detalhar(self):
        selecionado = self.tree.selection()
        if not selecionado:
            messagebox.showinfo("Detalhes da produção", "Selecione um registro.", parent=self.janela)
            return
        try:
            registro = ga.obter_registro_producao(self.db, int(selecionado[0]))
            if not registro:
                raise ValueError("O registro selecionado não existe mais.")
            janela = _PainelJanela(self.janela, "Detalhes da produção")
            janela.title("Detalhes da produção")
            janela.geometry("700x540")
            ctk.CTkLabel(janela, text=registro["nome_preparacao_snapshot"],
                         font=ctk.CTkFont(size=17, weight="bold"),
                         text_color=VERDE_ESC).pack(anchor="w", padx=16, pady=(14, 4))
            texto = (
                f"Data: {tema.data_para_br(registro['data'])} · Refeição: {registro['refeicao']}\n"
                f"Categoria: {registro.get('categoria_snapshot') or 'Geral'}\n"
                f"Porções planejadas: {_fmt_num(registro.get('porcoes_planejadas'), 0)}\n"
                f"Porções produzidas: {_fmt_num(registro.get('porcoes_produzidas'), 0)}\n"
                f"Porções faltantes: {_fmt_num(registro.get('porcoes_faltantes'), 0)}\n"
                f"Peso por porção: {_fmt_num(registro.get('peso_por_porcao_g'))} g\n"
                f"Responsável: {registro.get('usuario') or '—'}\n"
                f"Observação: {registro.get('observacao') or '—'}"
            )
            ctk.CTkLabel(janela, text=texto, justify="left", anchor="w",
                         wraplength=650).pack(fill="x", padx=16, pady=8)
            frame, tree = _tree(janela, [
                ("cuba", "Cuba/panela", 170, "w"), ("sobra", "Sobra (kg)", 110, "e"),
                ("desperdicio", "Desperdício (kg)", 130, "e"),
                ("observacao", "Observação", 230, "w")
            ], altura=9)
            frame.pack(fill="both", expand=True, padx=12, pady=8)
            total_sobra = total_desperdicio = 0.0
            for indice, cuba in enumerate(registro.get("cubas") or []):
                sobra = float(cuba.get("peso_sobra_kg") or 0)
                desperdicio = float(cuba.get("peso_desperdicio_kg") or 0)
                total_sobra += sobra
                total_desperdicio += desperdicio
                tree.insert("", "end", values=(cuba["identificacao"], _fmt_num(sobra),
                    _fmt_num(desperdicio), cuba.get("observacao") or "—"),
                    tags=("linha_par" if indice % 2 == 0 else "linha_impar",))
            ctk.CTkLabel(janela, text=f"Total de sobras: {_fmt_num(total_sobra)} kg · "
                         f"Total de desperdício: {_fmt_num(total_desperdicio)} kg",
                         font=ctk.CTkFont(size=12, weight="bold"),
                         text_color=VERDE_ESC).pack(anchor="w", padx=16, pady=(2, 12))
        except Exception as exc:
            messagebox.showerror("Detalhes da produção", str(exc), parent=self.janela)

