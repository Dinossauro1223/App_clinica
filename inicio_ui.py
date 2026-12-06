# -*- coding: utf-8 -*-
"""Página inicial orientada a tarefas para a versão desktop do NutriLab."""
from __future__ import annotations

import customtkinter as ctk

import tema


class InicioUI:
    """Apresenta os principais percursos do NutriLab com atalhos reais para cada módulo."""

    AREAS = (
        {
            "icone": "👥",
            "titulo": "Gestão clínica",
            "descricao": "Cadastros, consultas, prontuário e exames laboratoriais.",
            "principal": ("Abrir pacientes", "Pacientes", "tela_pacientes"),
            "atalhos": (
                ("Catálogo de exames", "Catálogo de Exames", "tela_exames"),
            ),
        },
        {
            "icone": "🥗",
            "titulo": "Acompanhamento nutricional",
            "descricao": "Mapa de leitos, evolução, gráficos e suplementação.",
            "principal": ("Abrir mapa nutricional", "Mapa Nutricional", "tela_mapa"),
            "atalhos": (
                ("Gráficos do mês", "Gráficos do Mês", "tela_mapa_graficos"),
                ("Suplementos", "Suplementos", "tela_suplementos"),
            ),
        },
        {
            "icone": "🍲",
            "titulo": "Gestão alimentar",
            "descricao": "Estoque, base TBCA, fichas técnicas, cardápios e consumo observado.",
            "principal": ("Abrir almoxarifado", "Almoxarifado", "tela_almoxarifado"),
            "atalhos": (
                ("Fichas e consumo", "Fichas e consumo", "tela_gestao_alimentar_fichas"),
                ("Painel mobile / copa", "Mobile (copa)", "tela_mobile"),
            ),
        },
    )

    FLUXO = (
        ("1", "Estoque", "Conferir itens, unidades e vínculos TBCA"),
        ("2", "Fichas técnicas", "Registrar ingredientes, rendimento e preparo"),
        ("3", "Cardápios", "Organizar as preparações por data e refeição"),
        ("4", "Programação", "Conferir a previsão de insumos e a operação"),
    )

    def __init__(self, app):
        self.app = app

    def _abrir(self, item_menu: str, titulo: str, metodo: str):
        menu = getattr(self.app, "menu_lateral", None)
        if menu is not None and hasattr(menu, "marcar"):
            menu.marcar(item_menu)
        comando = getattr(self.app, metodo)
        self.app.abrir_pagina_principal(titulo, comando)

    def _cartao_area(self, raiz, dados, indice):
        card = tema.cartao(raiz, corner_radius=16)
        card.grid(row=0, column=indice, sticky="nsew", padx=6, pady=6)
        card.grid_columnconfigure(0, weight=1)

        topo = ctk.CTkFrame(card, fg_color="transparent")
        topo.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        ctk.CTkLabel(
            topo, text=dados["icone"], width=42, height=42,
            corner_radius=12, fg_color=tema.VERDE_CLARO,
            text_color=tema.VERDE_ESC, font=tema.fonte(22, "bold")
        ).pack(side="left")
        ctk.CTkLabel(
            card, text=dados["titulo"], font=tema.fonte(17, "bold"),
            text_color=tema.VERDE_ESC, anchor="w", justify="left"
        ).grid(row=1, column=0, sticky="ew", padx=16)
        ctk.CTkLabel(
            card, text=dados["descricao"], font=tema.fonte(12),
            text_color=tema.SUAVE, anchor="w", justify="left",
            wraplength=320
        ).grid(row=2, column=0, sticky="ew", padx=16, pady=(5, 12))

        rotulo, titulo, metodo = dados["principal"]
        tema.botao(
            card, rotulo, lambda t=titulo, m=metodo: self._abrir(
                t if t != "Fichas e consumo" else "Fichas e consumo da cozinha", t, m
            ),
            width=230
        ).grid(row=3, column=0, sticky="w", padx=16, pady=(0, 9))

        for pos, (nome, alvo, metodo_atalho) in enumerate(dados["atalhos"], start=4):
            menu_item = "Fichas e consumo da cozinha" if alvo == "Fichas e consumo" else alvo
            ctk.CTkButton(
                card, text=f"↗  {nome}", anchor="w", height=32,
                fg_color="transparent", hover_color=tema.VERDE_CLARO,
                text_color=tema.VERDE, font=tema.fonte(12, "bold"),
                command=lambda t=alvo, m=metodo_atalho, mi=menu_item:
                    self._abrir(mi, t, m)
            ).grid(row=pos, column=0, sticky="ew", padx=12, pady=(0, 3))

    def mostrar(self):
        raiz = self.app.area_principal
        for widget in raiz.winfo_children():
            widget.destroy()

        conteudo = ctk.CTkScrollableFrame(raiz, fg_color="transparent")
        conteudo.pack(fill="both", expand=True, padx=14, pady=12)

        tema.cabecalho_pagina(
            conteudo, "Visão geral",
            "Escolha uma área ou acesse diretamente a tarefa que deseja realizar."
        ).pack(fill="x", padx=8, pady=(4, 12))

        destaque = ctk.CTkFrame(
            conteudo, fg_color=tema.VERDE_ESC, corner_radius=18
        )
        destaque.pack(fill="x", padx=8, pady=(0, 14))
        ctk.CTkLabel(
            destaque, text="NutriLab", font=tema.fonte(22, "bold"),
            text_color=tema.TEXTO_INVERTIDO
        ).pack(anchor="w", padx=20, pady=(16, 2))
        ctk.CTkLabel(
            destaque,
            text="Um ponto de entrada para a rotina clínica, o acompanhamento nutricional e a operação alimentar.",
            font=tema.fonte(13), text_color=tema.TEXTO_INVERTIDO,
            justify="left", anchor="w", wraplength=1000
        ).pack(anchor="w", padx=20, pady=(0, 16))

        areas = ctk.CTkFrame(conteudo, fg_color="transparent")
        areas.pack(fill="x", padx=2)
        for coluna in range(3):
            areas.grid_columnconfigure(coluna, weight=1, uniform="areas")
        for indice, dados in enumerate(self.AREAS):
            self._cartao_area(areas, dados, indice)

        tema.cabecalho_pagina(
            conteudo, "Fluxo da gestão alimentar",
            "Uma sequência de trabalho para organizar a produção e acompanhar os registros."
        ).pack(fill="x", padx=8, pady=(18, 8))

        fluxo = tema.cartao(conteudo, corner_radius=16)
        fluxo.pack(fill="x", padx=8, pady=(0, 8))
        faixa = ctk.CTkFrame(fluxo, fg_color="transparent")
        faixa.pack(fill="x", padx=12, pady=12)
        for coluna in range(len(self.FLUXO)):
            faixa.grid_columnconfigure(coluna, weight=1, uniform="fluxo")
        for indice, (numero, titulo, descricao) in enumerate(self.FLUXO):
            passo = ctk.CTkFrame(faixa, fg_color="transparent")
            passo.grid(row=0, column=indice, sticky="nsew", padx=6)
            ctk.CTkLabel(
                passo, text=numero, width=28, height=28, corner_radius=14,
                fg_color=tema.VERDE_CLARO, text_color=tema.VERDE_ESC,
                font=tema.fonte(12, "bold")
            ).pack(anchor="w", pady=(0, 6))
            ctk.CTkLabel(
                passo, text=titulo, font=tema.fonte(13, "bold"),
                text_color=tema.VERDE_ESC, anchor="w"
            ).pack(anchor="w")
            ctk.CTkLabel(
                passo, text=descricao, font=tema.fonte(11),
                text_color=tema.SUAVE, anchor="w", justify="left",
                wraplength=220
            ).pack(anchor="w", pady=(3, 0))

        nota = tema.cartao(conteudo, fg_color=tema.LARANJA_CLARO, border_width=0)
        nota.pack(fill="x", padx=8, pady=(5, 10))
        ctk.CTkLabel(
            nota,
            text=("Importante: a programação mostra a necessidade prevista. "
                  "O consumo observado utiliza os movimentos de retirada e devolução registrados; "
                  "não deve ser interpretado, isoladamente, como confirmação do alimento efetivamente consumido."),
            font=tema.fonte(11), text_color=tema.LARANJA_TEXTO,
            justify="left", anchor="w", wraplength=1050
        ).pack(fill="x", padx=14, pady=12)

        rodape = ctk.CTkFrame(conteudo, fg_color="transparent")
        rodape.pack(fill="x", padx=8, pady=(0, 12))
        tema.botao(
            rodape, "Configurações", lambda: self._abrir(
                "Configurações", "Configurações", "tela_configuracoes"
            ),
            variante="secundario", width=150
        ).pack(side="left")
