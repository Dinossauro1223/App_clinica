# -*- coding: utf-8 -*-
"""Tema compartilhado inicial do NutriLab.

Utilitários visuais pequenos e independentes, para integração gradual com as telas
existentes sem alterar o comportamento clínico ou os dados do aplicativo.
"""
from __future__ import annotations

from datetime import datetime
import json
import os
import tkinter as tk
from tkinter import ttk

import customtkinter as ctk

# Pares (claro, escuro): o CustomTkinter seleciona a cor conforme o modo ativo.
BRANCO = ("#FFFFFF", "#202C27")
# Cor amostrada no fundo do GIF oficial NUTRILAB_broto_logo_loop_HD_2segundos.gif (RGB 249, 252, 248).
FUNDO_ABERTURA = "#F9FCF8"
TEXTO_INVERTIDO = ("#FFFFFF", "#10251A")
FUNDO = ("#F4F8F5", "#151E1A")
BORDA = ("#DFE9E2", "#34473D")
VERDE_ESC = ("#0F3D2E", "#B8F2D0")
VERDE = ("#247A55", "#49A879")
VERDE_HOVER = ("#1D6748", "#55A97A")
# Degradê da identidade tipográfica da marca NutriLab, reutilizável em telas.
VERDE_MARCA_INICIO = ("#064D3C", "#064D3C")
VERDE_MARCA_FIM = ("#35A765", "#35A765")
VERDE_CLARO = ("#E8F3EC", "#294638")
SELECAO_HOVER = ("#D4E8DA", "#355B46")
LARANJA = ("#E58A36", "#F2A65E")
LARANJA_CLARO = ("#FFF3E5", "#3B2D20")
LARANJA_TEXTO = ("#925016", "#F6BE7E")
TEXTO_LARANJA_BOTAO = ("#1D3027", "#10251A")
TEXTO = ("#1D3027", "#E6EEE9")
STATUS_SYNC_PENDENTE = ("#FFF0B8", "#51420B")
STATUS_SYNC_PENDENTE_TEXTO = ("#624800", "#FCE9A8")
STATUS_COMPLETO = ("#DFF3E4", "#1D3D2A")
STATUS_COMPLETO_TEXTO = ("#1D3D2A", "#DDF4E4")
STATUS_VISITA = ("#FFE1C6", "#4B2B0B")
STATUS_VISITA_TEXTO = ("#704012", "#FFD8B1")
SUAVE = ("#64776D", "#AABBB1")

# Tokens visuais compartilhados pelos módulos desktop.
FAMILIA_FONTE = "Segoe UI"
RAIO_CARTAO = 14
RAIO_CONTROLE = 9
ALTURA_CONTROLE = 40
ESPACO_TELA = 20
ESPACO_CARTAO = 14
ERRO = ("#B3261E", "#F28B82")
ERRO_HOVER = ("#8E0000", "#CF6679")
AZUL = ("#1565C0", "#82B1FF")
AZUL_HOVER = ("#0D47A1", "#5C8FE6")
AZUL_CLARO = ("#E7F0FF", "#263A55")
ERRO_CLARO = ("#FDE9E7", "#4A2525")
QR_MODULO = ("#0F3D2E", "#FFFFFF")


def cor_atual(paleta, modo=None):
    """Resolve uma cor (claro, escuro) também em ambientes com CustomTkinter simulado."""
    if modo is None:
        obter_modo = getattr(ctk, "get_appearance_mode", None)
        try:
            modo = obter_modo() if callable(obter_modo) else "Light"
        except (AttributeError, RuntimeError):
            modo = "Light"
    modo = str(modo or "Light").lower()
    if isinstance(paleta, (tuple, list)) and len(paleta) == 2:
        return paleta[1] if modo == "dark" else paleta[0]
    return paleta

def fonte(tamanho: int = 13, peso: str = "normal"):
    """Retorna fonte padrão; em testes sem raiz Tk, usa a tupla nativa do Tk."""
    try:
        return ctk.CTkFont(family=FAMILIA_FONTE, size=tamanho, weight=peso)
    except RuntimeError as erro:
        # Muitos testes usam widgets simulados sem criar uma janela Tk padrão.
        # O CustomTkinter aceita a tupla (família, tamanho, peso) nesses casos.
        if "no default root window" not in str(erro):
            raise
        return (FAMILIA_FONTE, int(tamanho), str(peso))


def cartao(master, **kwargs) -> ctk.CTkFrame:
    """Cria um cartão consistente, com superfície, contorno e cantos padronizados."""
    opcoes = {
        "fg_color": BRANCO,
        "border_width": 1,
        "border_color": BORDA,
        "corner_radius": RAIO_CARTAO,
    }
    opcoes.update(kwargs)
    return ctk.CTkFrame(master, **opcoes)


def cabecalho_pagina(master, titulo: str, subtitulo: str = "", acao=None):
    """Monta o cabeçalho reutilizável de uma página, com ação opcional à direita."""
    linha = ctk.CTkFrame(master, fg_color="transparent")
    linha.grid_columnconfigure(0, weight=1)
    textos = ctk.CTkFrame(linha, fg_color="transparent")
    textos.grid(row=0, column=0, sticky="ew")
    ctk.CTkLabel(
        textos, text=str(titulo), font=fonte(25, "bold"),
        text_color=VERDE_ESC, anchor="w"
    ).pack(anchor="w")
    if subtitulo:
        ctk.CTkLabel(
            textos, text=str(subtitulo), font=fonte(12),
            text_color=SUAVE, anchor="w", justify="left"
        ).pack(anchor="w", pady=(3, 0))
    if acao:
        rotulo, comando, *medidas = acao
        largura = medidas[0] if medidas else 160
        botao(linha, rotulo, comando, variante="secundario", width=largura).grid(
            row=0, column=1, sticky="e", padx=(16, 0)
        )
    return linha


def botao(master, texto: str, comando, variante: str = "primario", **kwargs):
    """Cria botão acessível e padronizado para as ações mais comuns."""
    estilos = {
        "primario": {"fg_color": VERDE, "hover_color": VERDE_HOVER, "text_color": TEXTO_INVERTIDO},
        "secundario": {"fg_color": BRANCO, "hover_color": VERDE_CLARO, "text_color": VERDE_ESC,
                       "border_width": 1, "border_color": BORDA},
        "destaque": {"fg_color": LARANJA, "hover_color": LARANJA_TEXTO, "text_color": TEXTO_LARANJA_BOTAO},
    }
    opcoes = estilos.get(variante, estilos["primario"]).copy()
    opcoes.update({
        "height": ALTURA_CONTROLE,
        "corner_radius": RAIO_CONTROLE,
        "font": fonte(13, "bold"),
    })
    opcoes.update(kwargs)
    return ctk.CTkButton(master, text=texto, command=comando, **opcoes)

def segmentado(master, **kwargs):
    """Cria um seletor segmentado com contraste de seleção consistente nos dois temas."""
    opcoes = {
        "selected_color": VERDE_CLARO,
        "selected_hover_color": SELECAO_HOVER,
        "unselected_color": BRANCO,
        "unselected_hover_color": VERDE_CLARO,
        "text_color": TEXTO,
        "text_color_disabled": SUAVE,
    }
    opcoes.update(kwargs)
    return ctk.CTkSegmentedButton(master, **opcoes)


def data_para_iso(valor: str) -> str:
    """Normaliza uma data ISO ou brasileira para AAAA-MM-DD (uso interno)."""
    if isinstance(valor, datetime):
        return valor.date().isoformat()
    texto = str(valor or "").strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(texto[:10], formato).date().isoformat()
        except (TypeError, ValueError):
            continue
    raise ValueError("Informe uma data válida no formato DD/MM/AAAA.")


def data_para_br(valor: str) -> str:
    """Formata data ISO ou brasileira para DD/MM/AAAA para exibição."""
    if valor in (None, ""):
        return ""
    try:
        return datetime.strptime(data_para_iso(valor), "%Y-%m-%d").strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return str(valor)


def data_hora_para_iso(valor: str) -> str:
    """Normaliza data/hora brasileira ou ISO para armazenamento interno."""
    texto = str(valor or "").strip().replace("Z", "+00:00")
    for formato in ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S",
                    "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(texto, formato).isoformat(timespec="seconds")
        except (TypeError, ValueError):
            continue
    try:
        return datetime.fromisoformat(texto).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        raise ValueError("Informe data e horário no formato DD/MM/AAAA HH:MM.") from None


def data_hora_para_br(valor: str) -> str:
    """Formata instante ISO ou brasileiro para DD/MM/AAAA HH:MM."""
    if valor in (None, ""):
        return ""
    try:
        return datetime.fromisoformat(str(valor).strip().replace("Z", "+00:00")).strftime("%d/%m/%Y %H:%M")
    except (TypeError, ValueError):
        texto = str(valor).strip()
        for formato in ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S"):
            try:
                return datetime.strptime(texto, formato).strftime("%d/%m/%Y %H:%M")
            except (TypeError, ValueError):
                continue
        return str(valor)


def data_valida(texto: str) -> bool:
    """Valida data no formato DD/MM/AAAA."""
    try:
        datetime.strptime(texto, "%d/%m/%Y")
        return True
    except (TypeError, ValueError):
        return False

def aplicar_mascara_data(entry, command=None):
    """Aplica DD/MM/AAAA a uma entrada existente, sem exigir subclasse CTkEntry."""
    def formatar(_event=None):
        bruto = entry.get()
        novo = CampoData.formatar(bruto)
        if novo != bruto:
            try:
                cursor = entry.index("insert")
            except Exception:
                cursor = len(novo)
            entry.delete(0, "end")
            entry.insert(0, novo)
            try:
                entry.icursor(min(cursor, len(novo)))
            except Exception:
                pass
        invalida = len(novo) == 10 and not data_valida(novo)
        try:
            entry.configure(border_color=LARANJA if invalida else BORDA)
        except Exception:
            pass
        if command:
            command()
    entry.bind("<KeyRelease>", formatar, add="+")
    return entry


def aplicar_tema_ttk(root: tk.Misc) -> None:
    """Aplica a paleta do modo atual também às tabelas e widgets ttk."""
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    fundo, branco = cor_atual(FUNDO), cor_atual(BRANCO)
    borda, texto, suave = cor_atual(BORDA), cor_atual(TEXTO), cor_atual(SUAVE)
    selecionado, texto_sel = cor_atual(VERDE_CLARO), cor_atual(VERDE_ESC)
    style.configure("NutriLab.TFrame", background=fundo)
    style.configure("NutriLab.TLabel", background=fundo, foreground=texto)
    style.configure("NutriLab.TButton", padding=(12, 8), font=(FAMILIA_FONTE, 10, "bold"))
    for nome in ("Treeview", "NutriLab.Treeview", "Mapa.Treeview"):
        style.configure(nome, rowheight=36, background=branco, fieldbackground=branco,
                        foreground=texto, bordercolor=borda, lightcolor=borda, darkcolor=borda,
                        borderwidth=0, relief="flat", font=(FAMILIA_FONTE, 10))
        style.map(nome, background=[("selected", selecionado)],
                  foreground=[("selected", texto_sel)])
    for nome in ("Treeview.Heading", "NutriLab.Treeview.Heading", "Mapa.Treeview.Heading"):
        style.configure(nome, background=cor_atual(VERDE_CLARO), foreground=cor_atual(VERDE_ESC),
                        relief="flat", bordercolor=borda, padding=(10, 8),
                        font=(FAMILIA_FONTE, 10, "bold"))
        style.map(nome, background=[("active", selecionado)],
                  foreground=[("active", texto)])
    style.configure("TEntry", fieldbackground=branco, foreground=texto)
    style.configure("TCombobox", fieldbackground=branco, foreground=texto,
                    background=fundo, arrowcolor=texto)
    style.map("TCombobox", fieldbackground=[("readonly", branco)],
              foreground=[("readonly", texto)])

    def atualizar_tags(widget):
        try:
            if widget.winfo_class() == "Treeview":
                for tag in ("linha_par", "tbca_par"):
                    widget.tag_configure(tag, background=fundo, foreground=texto)
                for tag in ("linha_impar", "tbca_impar"):
                    widget.tag_configure(tag, background=branco, foreground=texto)
                for tag in ("vago", "inativo"):
                    widget.tag_configure(tag, foreground=suave)
                widget.tag_configure("condpend", foreground=cor_atual(LARANJA))
        except (tk.TclError, AttributeError):
            pass
        try:
            filhos = widget.winfo_children()
        except (tk.TclError, AttributeError):
            return
        for filho in filhos:
            atualizar_tags(filho)

    atualizar_tags(root)

def configurar_ctk() -> None:
    """Configura tema verde e recupera preferência de aparência do usuário."""
    modo = "Light"
    preferencias = {}
    caminho = os.path.join(os.path.expanduser("~"), ".nutrilab", "preferencias.json")
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            preferencias = json.load(arquivo)
        if isinstance(preferencias, dict) and preferencias.get("aparencia") in ("Light", "Dark", "System"):
            modo = preferencias["aparencia"]
    except (OSError, ValueError, TypeError):
        pass
    setter_aparencia = getattr(ctk, "set_appearance_mode", None)
    escala = 1.0
    try:
        if isinstance(preferencias, dict):
            escala = float(preferencias.get("escala_interface", 1.0))
        if not 0.8 <= escala <= 1.6:
            escala = 1.0
    except (TypeError, ValueError):
        escala = 1.0
    setter_escala = getattr(ctk, "set_widget_scaling", None)
    if callable(setter_escala):
        setter_escala(escala)
    setter_tema = getattr(ctk, "set_default_color_theme", None)
    if callable(setter_aparencia):
        setter_aparencia(modo)
    if callable(setter_tema):
        setter_tema("green")

class CampoData(ctk.CTkEntry):
    """Entrada de data que aplica máscara DD/MM/AAAA e sinaliza data inválida."""
    def __init__(self, master, placeholder_text="dd/mm/aaaa", command=None, **kwargs):
        kwargs.setdefault("border_color", BORDA)
        super().__init__(master, placeholder_text=placeholder_text, **kwargs)
        self._command = command
        self.bind("<KeyRelease>", self._formatar, add="+")

    @staticmethod
    def formatar(texto: str) -> str:
        bruto = str(texto or "").strip()
        try:
            return datetime.strptime(bruto[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
        except (TypeError, ValueError):
            pass
        digitos = "".join(c for c in bruto if c.isdigit())[:8]
        if len(digitos) <= 2:
            return digitos
        if len(digitos) <= 4:
            return digitos[:2] + "/" + digitos[2:]
        return digitos[:2] + "/" + digitos[2:4] + "/" + digitos[4:]

    def _formatar(self, _event=None):
        bruto = self.get()
        novo = self.formatar(bruto)
        if novo != bruto:
            self.delete(0, "end")
            self.insert(0, novo)
        invalida = len(novo) == 10 and not data_valida(novo)
        self.configure(border_color=LARANJA if invalida else BORDA)
        if self._command:
            self._command()



class CampoDataHora(ctk.CTkEntry):
    """Entrada com máscara DD/MM/AAAA HH:MM para registros clínicos."""
    def __init__(self, master, placeholder_text="DD/MM/AAAA HH:MM", **kwargs):
        kwargs.setdefault("border_color", BORDA)
        super().__init__(master, placeholder_text=placeholder_text, **kwargs)
        self.bind("<KeyRelease>", self._formatar, add="+")

    @staticmethod
    def formatar(texto: str) -> str:
        bruto = str(texto or "").strip()
        try:
            instante = datetime.fromisoformat(bruto.replace("Z", "+00:00"))
            return instante.strftime("%d/%m/%Y %H:%M")
        except (TypeError, ValueError):
            pass
        digitos = "".join(c for c in bruto if c.isdigit())[:12]
        data = digitos[:2]
        if len(digitos) > 2:
            data += "/" + digitos[2:4]
        if len(digitos) > 4:
            data += "/" + digitos[4:8]
        if len(digitos) > 8:
            data += " " + digitos[8:10]
        if len(digitos) > 10:
            data += ":" + digitos[10:12]
        return data

    def _formatar(self, _event=None):
        bruto = self.get()
        novo = self.formatar(bruto)
        if novo != bruto:
            cursor = self.index("insert")
            self.delete(0, "end")
            self.insert(0, novo)
            self.icursor(min(cursor, len(novo)))
        invalida = False
        if len(novo) == 16:
            try:
                datetime.strptime(novo, "%d/%m/%Y %H:%M")
            except ValueError:
                invalida = True
        self.configure(border_color=LARANJA if invalida else BORDA)


