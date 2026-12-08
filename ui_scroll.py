"""Rolagem por pixels, com deslocamentos curtos e proporcionais à roda do mouse.

A roda move aproximadamente 96 px por entalhe e usa uma animação curta com
saída suavizada. A distância é calculada pela região real do Canvas, e listas
roláveis internas continuam independentes.
"""
from __future__ import annotations

import sys
import tkinter as tk


PIXELS_POR_ENTALHE = 96
_PIXELS_TRACKPAD_MAC = 12
_DURACAO_ANIMACAO_MS = 96
_INTERVALO_ANIMACAO_MS = 8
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


def _animar_canvas_para(canvas, eixo, inicio, destino):
    """Interpola a posição do Canvas em ~96 ms, cancelando/reapontando animações antigas."""
    try:
        agendar = getattr(canvas, "after", None)
        if not callable(agendar):
            (canvas.xview_moveto if eixo == "x" else canvas.yview_moveto)(destino)
            return True

        animacoes = getattr(canvas, "_nutrilab_rolagem_animacoes", None)
        if not isinstance(animacoes, dict):
            animacoes = {}
            canvas._nutrilab_rolagem_animacoes = animacoes

        anterior = animacoes.get(eixo)
        if anterior:
            cancelar = getattr(canvas, "after_cancel", None)
            if callable(cancelar) and anterior.get("after_id") is not None:
                try:
                    cancelar(anterior["after_id"])
                except tk.TclError:
                    pass

        animacao = {"destino": destino, "passo": 0, "after_id": None}
        animacoes[eixo] = animacao
        total_passos = max(1, _DURACAO_ANIMACAO_MS // _INTERVALO_ANIMACAO_MS)

        def atualizar():
            if animacoes.get(eixo) is not animacao:
                return
            animacao["passo"] += 1
            progresso = min(1.0, animacao["passo"] / total_passos)
            suavizado = 1.0 - (1.0 - progresso) ** 3
            posicao = inicio + (destino - inicio) * suavizado
            try:
                (canvas.xview_moveto if eixo == "x" else canvas.yview_moveto)(posicao)
            except (AttributeError, tk.TclError):
                animacoes.pop(eixo, None)
                return
            if progresso >= 1.0:
                animacoes.pop(eixo, None)
            else:
                animacao["after_id"] = canvas.after(_INTERVALO_ANIMACAO_MS, atualizar)

        animacao["after_id"] = canvas.after(0, atualizar)
        return True
    except (AttributeError, TypeError, ValueError, tk.TclError):
        try:
            (canvas.xview_moveto if eixo == "x" else canvas.yview_moveto)(destino)
            return True
        except (AttributeError, tk.TclError):
            return False


def rolar_canvas_em_pixels(canvas, pixels, eixo="y", animar=False):
    """Move o Canvas em pixels; a roda usa easing curto e mantém chamadas programáticas imediatas."""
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

        animacoes = getattr(canvas, "_nutrilab_rolagem_animacoes", {})
        anterior = animacoes.get(eixo) if animar and isinstance(animacoes, dict) else None
        base = anterior["destino"] if anterior else float(vista[0])
        limite = max(0.0, 1.0 - visivel / extensao)
        destino = min(limite, max(0.0, base + pixels / extensao))
        if animar:
            return _animar_canvas_para(canvas, eixo, float(vista[0]), destino)

        if eixo == "x":
            canvas.xview_moveto(destino)
        else:
            canvas.yview_moveto(destino)
        return True
    except (AttributeError, TypeError, ValueError, tk.TclError):
        return False


def _canvas_pode_rolar(canvas, pixels, eixo="y"):
    """Informa se há conteúdo disponível no sentido solicitado."""
    try:
        vista = canvas.xview() if eixo == "x" else canvas.yview()
        if not vista or len(vista) < 2:
            return False
        inicio, fim = float(vista[0]), float(vista[1])
        if pixels < 0:
            return inicio > 0.0001
        if pixels > 0:
            return fim < 0.9999
        return False
    except (AttributeError, TypeError, ValueError, tk.TclError):
        return False


def _evento_em_scrollable_aninhado(
    widget, scrollable_atual, canvas_atual, classe_scrollable, pixels=1, eixo="y"
):
    """Prioriza listas internas somente enquanto ainda puderem rolar no sentido pedido."""
    atual = widget
    while atual is not None:
        if atual is canvas_atual:
            return False
        if atual is not scrollable_atual and isinstance(atual, classe_scrollable):
            canvas_interno = getattr(atual, "_parent_canvas", None)
            # Se não for possível inspecionar um componente de terceiros, preserva
            # o comportamento seguro anterior: não desloca o painel externo.
            if canvas_interno is None:
                return True
            return _canvas_pode_rolar(canvas_interno, pixels, eixo)
        atual = getattr(atual, "master", None)
    return False


def _mouse_wheel_suave(scrollable, evento, classe_scrollable):
    try:
        if not scrollable.check_if_master_is_canvas(evento.widget):
            return None
        canvas = scrollable._parent_canvas
        pixels = pixels_rolagem_mouse(
            getattr(evento, "delta", 0), numero=getattr(evento, "num", None)
        )
        if not pixels:
            return None
        eixo = "x" if getattr(scrollable, "_shift_pressed", False) else "y"
        if _evento_em_scrollable_aninhado(
            evento.widget, scrollable, canvas, classe_scrollable, pixels, eixo
        ):
            return None
        # No limite da lista interna, deixa o evento subir para o painel externo.
        if not _canvas_pode_rolar(canvas, pixels, eixo):
            return None
        # Uma única movimentação por evento evita 12 callbacks de animação por
        # entalhe, que aumentavam o trabalho do Tk em computadores mais modestos.
        return "break" if rolar_canvas_em_pixels(
            canvas, pixels, eixo=eixo, animar=False
        ) else None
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
