"""Crescimento automático de caixas de texto multilinha do CustomTkinter.

Mantém a altura inicial definida por cada tela e amplia somente quando o texto
passa a ocupar novas linhas visuais. Não reconstrói formulários nem agenda
tarefas repetitivas por caractere.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont


def calcular_altura_dinamica(linhas, altura_inicial, altura_linha, margem=18):
    """Calcula altura em pixels, respeitando o tamanho inicial configurado."""
    try:
        quantidade = max(1, int(linhas))
        inicial = max(1, int(float(altura_inicial)))
        linha = max(1, int(float(altura_linha)))
        espaco = max(0, int(margem))
    except (TypeError, ValueError, OverflowError):
        return max(1, int(float(altura_inicial or 1)))
    return max(inicial, quantidade * linha + espaco)


def instalar_textbox_autocrescimento():
    """Instala uma única vez o redimensionamento em todos os CTkTextbox."""
    try:
        import customtkinter as ctk
    except ImportError:
        return False

    classe = ctk.CTkTextbox
    if getattr(classe, "_nutrilab_autocrescimento", False):
        return False

    init_original = classe.__init__

    def init_com_autocrescimento(self, *args, **kwargs):
        altura_inicial = kwargs.get("height", 120)
        init_original(self, *args, **kwargs)
        try:
            altura_inicial_num = max(1, int(float(altura_inicial)))
        except (TypeError, ValueError, OverflowError):
            altura_inicial_num = 120
        self._nutrilab_altura_inicial = altura_inicial_num
        self._nutrilab_altura_agendada = False
        texto = getattr(self, "_textbox", None)
        if texto is None:
            return

        def ajustar():
            self._nutrilab_altura_agendada = False
            try:
                if not self.winfo_exists() or not texto.winfo_exists():
                    return
                contagem = texto.count("1.0", "end-1c", "displaylines")
                linhas = contagem[0] if contagem else 1
                fonte = tkfont.Font(root=texto, font=texto.cget("font"))
                altura_linha = fonte.metrics("linespace")
                nova_altura = calcular_altura_dinamica(
                    linhas, self._nutrilab_altura_inicial, altura_linha
                )
                atual = float(self.cget("height"))
                if abs(atual - nova_altura) >= 2:
                    self.configure(height=nova_altura)
            except (AttributeError, IndexError, TypeError, ValueError, tk.TclError):
                return

        def agendar(_evento=None):
            if self._nutrilab_altura_agendada:
                return
            self._nutrilab_altura_agendada = True
            try:
                self.after_idle(ajustar)
            except (AttributeError, tk.TclError):
                self._nutrilab_altura_agendada = False

        def texto_modificado(_evento=None):
            try:
                if texto.edit_modified():
                    texto.edit_modified(False)
                    agendar()
            except (AttributeError, tk.TclError):
                agendar()

        try:
            texto.edit_modified(False)
            texto.bind("<KeyRelease>", agendar, add="+")
            texto.bind("<<Paste>>", agendar, add="+")
            texto.bind("<<Cut>>", agendar, add="+")
            texto.bind("<<Modified>>", texto_modificado, add="+")
            self.bind("<Configure>", agendar, add="+")
            self.after_idle(agendar)
        except (AttributeError, tk.TclError):
            return

    init_com_autocrescimento._nutrilab_autocrescimento = True
    classe.__init__ = init_com_autocrescimento
    classe._nutrilab_autocrescimento = True
    return True
