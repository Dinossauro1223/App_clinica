"""Rolagem por pixels, com deslocamentos curtos e proporcionais à roda do mouse.

A rolagem usa o tamanho real da região visível do Canvas. Assim, um entalhe
não vira dezenas de unidades de Canvas (que podem representar uma fração grande
da tela) e listas roláveis internas continuam independentes.
"""
from __future__ import annotations

import sys
import tkinter as tk


PIXELS_POR_ENTALHE = 20
_PIXELS_TRACKPAD_MAC = 10
_INSTALADO = False


def pixels_rolagem_mouse(delta=0, plataforma=None, numero=None,
                         pixels_por_entalhe=PIXELS_POR_ENTALHE):
    """Converte roda/trackpad em pixels; positivo significa mover o conteúdo para cima."""
    plataforma = (plataforma or sys.platform).lower()
    try:
        delta = float(delta or 0)
        pixels_por_entalhe = max(1, int(pixels_por_entalhe))
    except (TypeError, ValueError, OverflowError):
        return 0

    if numero == 4:
        return -pixels_por_entalhe
    if numero == 5:
        return pixels_por_entalhe
    if not delta:
        return 0

    if plataforma.startswith("darwin"):
        pixels = -delta * _PIXELS_TRACKPAD_MAC
    else:
        # Windows e a maioria dos dispositivos Linux enviam 120 unidades por entalhe.
        pixels = -(delta / 120.0) * pixels_por_entalhe

    resultado = int(round(pixels))
    if resultado == 0:
        resultado = -1 if pixels > 0 else 1
    return resultado


def _regiao_canvas(canvas, eixo):
    """Retorna extensão e tamanho visível da região rolável no eixo escolhido."""
    indice_inicio, indice_fim = (0, 2) if eixo == "x" else (1, 3)
    try:
        regiao = canvas.cget("scrollregion")
        if isinstance(regiao, str):
            coordenadas = tuple(float(v) for v in regiao.split())
        else:
            coordenadas = tuple(float(v) for v in regiao)
        if len(coordenadas) != 4:
            raise ValueError("scrollregion inválida")
    except (AttributeError, TypeError, ValueError, tk.TclError):
        try:
            coordenadas = canvas.bbox("all")
            if not coordenadas:
                return 0.0, 0.0
            coordenadas = tuple(float(v) for v in coordenadas)
        except (AttributeError, TypeError, tk.TclError):
            return 0.0, 0.0

    extensao = coordenadas[indice_fim] - coordenadas[indice_inicio]
    visivel = canvas.winfo_width() if eixo == "x" else canvas.winfo_height()
    return max(0.0, extensao), max(0.0, float(visivel))


def rolar_canvas_em_pixels(canvas, pixels, eixo="y"):
    """Move o Canvas pela quantidade exata de pixels, sem saltos de unidades/pages."""
    try:
        pixels = float(pixels)
        if not pixels or eixo not in ("x", "y"):
            return False
        extensao, visivel = _regiao_canvas(canvas, eixo)
        if extensao <= visivel or extensao <= 0 or visivel <= 0:
            return False

        vista = canvas.xview() if eixo == "x" else canvas.yview()
        if not vista:
            return False
        limite = max(0.0, 1.0 - visivel / extensao)
        destino = min(limite, max(0.0, float(vista[0]) + pixels / extensao))
        if eixo == "x":
            canvas.xview_moveto(destino)
        else:
            canvas.yview_moveto(destino)
        return True
    except (AttributeError, TypeError, ValueError, tk.TclError):
        return False


def _evento_em_scrollable_aninhado(widget, scrollable_atual, canvas_atual, classe_scrollable):
    """Evita que um scrollable externo capture a roda de uma lista interna."""
    atual = widget
    while atual is not None:
        if atual is canvas_atual:
            return False
        if atual is not scrollable_atual and isinstance(atual, classe_scrollable):
            return True
        atual = getattr(atual, "master", None)
    return False


def _mouse_wheel_suave(scrollable, evento, classe_scrollable):
    try:
        if not scrollable.check_if_master_is_canvas(evento.widget):
            return None
        canvas = scrollable._parent_canvas
        if _evento_em_scrollable_aninhado(
            evento.widget, scrollable, canvas, classe_scrollable
        ):
            return None

        pixels = pixels_rolagem_mouse(
            getattr(evento, "delta", 0), numero=getattr(evento, "num", None)
        )
        if not pixels:
            return None
        eixo = "x" if getattr(scrollable, "_shift_pressed", False) else "y"
        rolar_canvas_em_pixels(canvas, pixels, eixo=eixo)
        return "break"
    except (AttributeError, TypeError, ValueError, tk.TclError):
        return None


def instalar_rolagem_mouse_suave():
    """Instala uma única vez a rolagem curta por pixels nos CTkScrollableFrame."""
    global _INSTALADO
    if _INSTALADO:
        return False

    import customtkinter as ctk

    classe = ctk.CTkScrollableFrame
    metodo_atual = getattr(classe, "_mouse_wheel_all", None)
    if getattr(metodo_atual, "_nutrilab_suave", False):
        _INSTALADO = True
        return False

    def mouse_wheel_all(self, evento):
        return _mouse_wheel_suave(self, evento, ctk.CTkScrollableFrame)

    mouse_wheel_all._nutrilab_suave = True
    classe._mouse_wheel_all = mouse_wheel_all

    # No Linux/X11 a roda pode chegar como Button-4/Button-5.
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


# Compatibilidade com telas/plug-ins antigos que ainda importem o nome anterior.
instalar_rolagem_mouse_3x = instalar_rolagem_mouse_suave
