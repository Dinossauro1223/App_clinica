"""Ajustes de rolagem para os widgets roláveis do NutriLab.

O CustomTkinter 5.2.2 move 20 unidades por entalhe no Windows (delta/6).
O NutriLab usa três vezes esse deslocamento, respeitando a área sob o ponteiro
e evitando que uma lista rolável interna mova também o painel externo.
"""
from __future__ import annotations

import sys
import tkinter as tk


FATOR_ROLAGEM_MOUSE = 3
_INSTALADO = False


def unidades_rolagem_mouse(delta=0, plataforma=None, numero=None, fator=FATOR_ROLAGEM_MOUSE):
    """Converte um evento da roda em unidades de Canvas com o fator solicitado."""
    plataforma = (plataforma or sys.platform).lower()
    if numero == 4:
        return -int(fator)
    if numero == 5:
        return int(fator)

    try:
        delta = int(delta or 0)
        fator = max(1, int(fator))
    except (TypeError, ValueError, OverflowError):
        return 0
    if not delta:
        return 0

    if plataforma.startswith("win"):
        unidades_base = int(delta * fator / 6)
    else:
        unidades_base = int(delta * fator)
    if unidades_base == 0:
        unidades_base = 1 if delta > 0 else -1
    return -unidades_base


def unidades_rolagem_canvas_nativo(delta=0, numero=None, fator=FATOR_ROLAGEM_MOUSE):
    """Amplia a rolagem do Canvas nativo do formulário do leito em três vezes."""
    try:
        fator = max(1, int(fator))
        delta = int(delta or 0)
    except (TypeError, ValueError, OverflowError):
        return 0
    if numero == 4:
        return -fator
    if numero == 5:
        return fator
    if not delta:
        return 0
    unidades = int(-delta * fator / 120)
    if unidades == 0:
        unidades = -1 if delta > 0 else 1
    return unidades


def _evento_em_scrollable_aninhado(widget, scrollable_atual, canvas_atual, classe_scrollable):
    """Evita que o bind_all de um scrollable externo capture a roda de uma lista interna."""
    atual = widget
    while atual is not None:
        if atual is canvas_atual:
            return False
        if atual is not scrollable_atual and isinstance(atual, classe_scrollable):
            return True
        atual = getattr(atual, "master", None)
    return False


def _mouse_wheel_3x(scrollable, evento, classe_scrollable):
    try:
        if not scrollable.check_if_master_is_canvas(evento.widget):
            return
        if _evento_em_scrollable_aninhado(
            evento.widget, scrollable, scrollable._parent_canvas, classe_scrollable
        ):
            return

        unidades = unidades_rolagem_mouse(
            getattr(evento, "delta", 0),
            numero=getattr(evento, "num", None),
        )
        if not unidades:
            return

        if getattr(scrollable, "_shift_pressed", False):
            if scrollable._parent_canvas.xview() == (0.0, 1.0):
                return
            scrollable._parent_canvas.xview("scroll", unidades, "units")
        else:
            if scrollable._parent_canvas.yview() == (0.0, 1.0):
                return
            scrollable._parent_canvas.yview("scroll", unidades, "units")
    except (AttributeError, TypeError, ValueError, tk.TclError):
        return


def instalar_rolagem_mouse_3x():
    """Instala uma única vez a rolagem acelerada em CTkScrollableFrame."""
    global _INSTALADO
    if _INSTALADO:
        return False

    import customtkinter as ctk

    classe = ctk.CTkScrollableFrame
    metodo_atual = getattr(classe, "_mouse_wheel_all", None)
    if getattr(metodo_atual, "_nutrilab_3x", False):
        _INSTALADO = True
        return False

    def mouse_wheel_all(self, evento):
        return _mouse_wheel_3x(self, evento, ctk.CTkScrollableFrame)

    mouse_wheel_all._nutrilab_3x = True
    classe._mouse_wheel_all = mouse_wheel_all

    # O CustomTkinter 5.2.2 registra somente <MouseWheel>. Em Linux/X11 a roda
    # pode chegar como Button-4/Button-5, portanto também registramos esses eventos.
    if sys.platform.startswith("linux"):
        init_original = classe.__init__
        if not getattr(init_original, "_nutrilab_x11_wheel", False):
            def init_com_botoes_x11(self, *args, **kwargs):
                init_original(self, *args, **kwargs)
                self.bind_all("<Button-4>", self._mouse_wheel_all, add="+")
                self.bind_all("<Button-5>", self._mouse_wheel_all, add="+")

            init_com_botoes_x11._nutrilab_x11_wheel = True
            classe.__init__ = init_com_botoes_x11

    _INSTALADO = True
    return True
