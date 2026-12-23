"""Animações pequenas e não bloqueantes para widgets Tk/CustomTkinter."""
from __future__ import annotations


def animar_largura(
    widget, inicio, fim, duracao_ms=180, passos=9, ao_atualizar=None,
    curva="ease_in_out_cubic",
):
    """Anima a largura sem bloquear Tk; oferece easing suave nos dois sentidos."""
    passos = max(1, int(passos))
    duracao_ms = max(1, int(duracao_ms))
    estado_anterior = getattr(widget, "_nutrilab_animacao_largura", None)
    if estado_anterior:
        try:
            widget.after_cancel(estado_anterior.get("after_id"))
        except Exception:
            pass

    estado = {"after_id": None}
    setattr(widget, "_nutrilab_animacao_largura", estado)
    intervalo = max(1, duracao_ms // passos)
    largura_inicial, largura_final = float(inicio), float(fim)

    def quadro(indice):
        t = min(1.0, indice / passos)
        if curva == "ease_out_cubic":
            progresso = 1.0 - (1.0 - t) ** 3
        elif curva == "linear":
            progresso = t
        else:
            # Smoothstep cúbico: acelera e desacelera gradualmente, sem tranco
            # no início nem na chegada da barra.
            progresso = t * t * (3.0 - 2.0 * t)
        largura = round(largura_inicial + (largura_final - largura_inicial) * progresso)
        try:
            widget.configure(width=largura)
            if ao_atualizar:
                ao_atualizar(largura)
        except Exception:
            setattr(widget, "_nutrilab_animacao_largura", None)
            return
        if indice < passos:
            estado["after_id"] = widget.after(intervalo, lambda: quadro(indice + 1))
        else:
            estado["after_id"] = None
            setattr(widget, "_nutrilab_animacao_largura", None)

    quadro(0)


def animar_deslocamento_horizontal(widget, inicio=14, fim=0, duracao_ms=150, passos=6):
    """Desliza um conteúdo poucos pixels, sem redimensionar o painel nem seus controles."""
    passos = max(1, int(passos))
    duracao_ms = max(1, int(duracao_ms))
    estado_anterior = getattr(widget, "_nutrilab_animacao_x", None)
    if estado_anterior:
        try:
            widget.after_cancel(estado_anterior.get("after_id"))
        except Exception:
            pass

    estado = {"after_id": None}
    setattr(widget, "_nutrilab_animacao_x", estado)
    intervalo = max(1, duracao_ms // passos)
    x_inicial, x_final = float(inicio), float(fim)

    def quadro(indice):
        t = min(1.0, indice / passos)
        progresso = 1.0 - (1.0 - t) ** 3
        x = round(x_inicial + (x_final - x_inicial) * progresso)
        try:
            widget.place_configure(x=x)
        except Exception:
            setattr(widget, "_nutrilab_animacao_x", None)
            return
        if indice < passos:
            estado["after_id"] = widget.after(intervalo, lambda: quadro(indice + 1))
        else:
            estado["after_id"] = None
            setattr(widget, "_nutrilab_animacao_x", None)
    quadro(0)
