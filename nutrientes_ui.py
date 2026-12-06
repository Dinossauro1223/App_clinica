# -*- coding: utf-8 -*-
"""Janela compartilhada para inspeção da composição nutricional completa."""

from __future__ import annotations

import customtkinter as ctk

import tema


_GRUPOS = (
    ("Energia e macronutrientes", (
        ("kcal", "Energia", "kcal"),
        ("proteina", "Proteína", "g"),
        ("carboidrato", "Carboidrato", "g"),
        ("lipidio", "Lipídios totais", "g"),
        ("fibra", "Fibra alimentar", "g"),
        ("umidade", "Umidade", "g"),
    )),
    ("Lipídios e colesterol", (
        ("saturados", "Ácidos graxos saturados", "g"),
        ("polinsaturados", "Ácidos graxos poli-insaturados", "g"),
        ("monoinsaturados", "Ácidos graxos monoinsaturados", "g"),
        ("trans", "Ácidos graxos trans", "g"),
        ("colesterol", "Colesterol", "mg"),
    )),
    ("Minerais", (
        ("calcio", "Cálcio", "mg"),
        ("ferro", "Ferro", "mg"),
        ("magnesio", "Magnésio", "mg"),
        ("fosforo", "Fósforo", "mg"),
        ("potassio", "Potássio", "mg"),
        ("sodio", "Sódio", "mg"),
        ("zinco", "Zinco", "mg"),
        ("cobre", "Cobre", "mg"),
        ("selenio", "Selênio", "mcg"),
    )),
    ("Vitaminas", (
        ("vitamina_a_re", "Vitamina A (RE)", "mcg"),
        ("vitamina_a_rae", "Vitamina A (RAE)", "mcg"),
        ("vitamina_d", "Vitamina D", "mcg"),
        ("vitamina_e", "Vitamina E (alfa-tocoferol)", "mg"),
        ("vitamina_c", "Vitamina C", "mg"),
        ("folato", "Folato equivalente", "mcg"),
        ("tiamina", "Tiamina (B1)", "mg"),
        ("riboflavina", "Riboflavina (B2)", "mg"),
        ("niacina", "Niacina (B3)", "mg"),
        ("vitamina_b6", "Vitamina B6", "mg"),
        ("vitamina_b12", "Vitamina B12", "mcg"),
    )),
)
CAMPOS_NUTRIENTES_FIXOS = tuple(campo for _grupo, campos in _GRUPOS for campo, _nome, _unidade in campos)


def _formatar(valor, unidade=""):
    if valor is None or valor == "":
        return "Não informado"
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        texto = str(valor)
    else:
        texto = f"{numero:,.3f}".rstrip("0").rstrip(".")
        texto = texto.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{texto} {unidade}".strip()


def mostrar_composicao_nutricional(
    master,
    titulo,
    valores,
    nutrientes_adicionais=None,
    base="por 100 g de alimento",
    nutrientes_faltantes=None,
):
    """Abre uma janela com todos os nutrientes conhecidos e todos os campos extras importados."""
    valores = valores or {}
    adicionais = nutrientes_adicionais or []
    faltantes = nutrientes_faltantes or {}
    janela = ctk.CTkToplevel(master.winfo_toplevel())
    janela.title(titulo)
    janela.geometry("820x720")
    janela.minsize(680, 520)
    janela.transient(master.winfo_toplevel())

    topo = ctk.CTkFrame(janela, fg_color="transparent")
    topo.pack(fill="x", padx=18, pady=(16, 8))
    ctk.CTkLabel(
        topo, text=titulo, font=tema.fonte(17, "bold"),
        text_color=tema.TEXTO, anchor="w", justify="left",
    ).pack(fill="x")
    ctk.CTkLabel(
        topo, text=f"Valores {base}. Zero é mantido como valor informado; ausência de dado aparece como “Não informado”.",
        font=tema.fonte(11), text_color=tema.SUAVE, anchor="w",
        justify="left", wraplength=760,
    ).pack(fill="x", pady=(4, 0))

    corpo = ctk.CTkScrollableFrame(janela, fg_color="transparent")
    corpo.pack(fill="both", expand=True, padx=12, pady=(0, 8))

    def adicionar_grupo(rotulo, campos):
        card = tema.cartao(corpo, fg_color=tema.BRANCO)
        card.pack(fill="x", padx=5, pady=5)
        ctk.CTkLabel(
            card, text=rotulo, font=tema.fonte(13, "bold"),
            text_color=tema.VERDE_ESC, anchor="w",
        ).pack(fill="x", padx=12, pady=(10, 6))
        grade = ctk.CTkFrame(card, fg_color="transparent")
        grade.pack(fill="x", padx=10, pady=(0, 10))
        for coluna in (1, 3):
            grade.grid_columnconfigure(coluna, weight=1)
        for indice, (campo, nome, unidade) in enumerate(campos):
            linha, coluna = divmod(indice, 2)
            col = coluna * 2
            ctk.CTkLabel(
                grade, text=nome, font=tema.fonte(10),
                text_color=tema.SUAVE, anchor="w", justify="left",
                wraplength=225,
            ).grid(row=linha, column=col, sticky="w", padx=(4, 8), pady=4)
            valor = _formatar(valores.get(campo), unidade)
            ausentes = faltantes.get(campo, 0)
            if ausentes:
                valor += f" · {ausentes} ingrediente(s) sem dado"
            ctk.CTkLabel(
                grade, text=valor, font=tema.fonte(11, "bold"),
                text_color=tema.TEXTO, anchor="w", justify="left",
                wraplength=230,
            ).grid(row=linha, column=col + 1, sticky="w", padx=(0, 12), pady=4)

    for grupo, campos in _GRUPOS:
        adicionar_grupo(grupo, campos)

    if adicionais:
        campos_extra = []
        for item in adicionais:
            campo = item.get("campo")
            rotulo = item.get("rotulo") or campo or "Nutriente adicional"
            unidade = item.get("unidade") or ""
            valor = valores.get(campo, item.get("valor"))
            ausentes = faltantes.get(campo, 0)
            texto = _formatar(valor, unidade)
            if ausentes:
                texto += f" · {ausentes} ingrediente(s) sem dado"
            campos_extra.append((rotulo, texto))
        card = tema.cartao(corpo, fg_color=tema.BRANCO)
        card.pack(fill="x", padx=5, pady=5)
        ctk.CTkLabel(
            card, text="Outros nutrientes presentes na planilha",
            font=tema.fonte(13, "bold"), text_color=tema.VERDE_ESC,
            anchor="w",
        ).pack(fill="x", padx=12, pady=(10, 6))
        grade = ctk.CTkFrame(card, fg_color="transparent")
        grade.pack(fill="x", padx=10, pady=(0, 10))
        for coluna in (1, 3):
            grade.grid_columnconfigure(coluna, weight=1)
        for indice, (rotulo, valor) in enumerate(campos_extra):
            linha, coluna = divmod(indice, 2)
            col = coluna * 2
            ctk.CTkLabel(
                grade, text=rotulo, font=tema.fonte(10),
                text_color=tema.SUAVE, anchor="w", justify="left",
                wraplength=225,
            ).grid(row=linha, column=col, sticky="w", padx=(4, 8), pady=4)
            ctk.CTkLabel(
                grade, text=valor, font=tema.fonte(11, "bold"),
                text_color=tema.TEXTO, anchor="w", justify="left",
                wraplength=230,
            ).grid(row=linha, column=col + 1, sticky="w", padx=(0, 12), pady=4)

    rodape = ctk.CTkFrame(janela, fg_color="transparent")
    rodape.pack(fill="x", padx=18, pady=(0, 14))
    ctk.CTkButton(
        rodape, text="Fechar", width=110, command=janela.destroy,
        fg_color=tema.VERDE, hover_color=tema.VERDE_HOVER,
        text_color=tema.TEXTO_INVERTIDO,
    ).pack(side="right")
    janela.grab_set()
    return janela
