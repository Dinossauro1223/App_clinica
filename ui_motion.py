"""Animações pequenas e não bloqueantes para widgets Tk/CustomTkinter."""
from __future__ import annotations


def animar_largura(
    widget, inicio, fim, duracao_ms=180, passos=9, ao_atualizar=None,
    curva="ease_out_cubic",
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
    setattr(widget, "_nutrilab_animacao_largura_erro", None)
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
        except Exception:
            setattr(widget, "_nutrilab_animacao_largura", None)
            return

        # Agenda o próximo quadro antes de atualizar elementos auxiliares. Um
        # erro no fade dos rótulos não pode interromper o movimento da sidebar.
        if indice < passos:
            estado["after_id"] = widget.after(intervalo, lambda: quadro(indice + 1))
        else:
            estado["after_id"] = None
            setattr(widget, "_nutrilab_animacao_largura", None)

        if ao_atualizar:
            try:
                ao_atualizar(largura)
            except Exception as erro:
                setattr(widget, "_nutrilab_animacao_largura_erro", erro)
                import traceback
                traceback.print_exc()

    quadro(0)



def animar_cor_texto(widget, inicio, fim, duracao_ms=180, passos=12, ao_final=None):
    """Faz fade de rótulos sem bloquear Tk e cancela a transição anterior do widget."""
    passos = max(1, int(passos))
    duracao_ms = max(1, int(duracao_ms))
    anterior = getattr(widget, "_nutrilab_animacao_cor_texto", None)
    if anterior:
        try:
            widget.after_cancel(anterior.get("after_id"))
        except Exception:
            pass

    def canais(cor):
        valor = str(cor).lstrip("#")
        if len(valor) == 3:
            valor = "".join(par + par for par in valor)
        if len(valor) != 6:
            raise ValueError(f"Cor hexadecimal inválida: {cor!r}")
        return tuple(int(valor[i:i + 2], 16) for i in (0, 2, 4))

    rgb_inicio, rgb_fim = canais(inicio), canais(fim)
    estado = {"after_id": None}
    setattr(widget, "_nutrilab_animacao_cor_texto", estado)
    intervalo = max(1, duracao_ms // passos)

    def quadro(indice):
        t = min(1.0, indice / passos)
        progresso = t * t * (3.0 - 2.0 * t)
        rgb = tuple(
            round(a + (b - a) * progresso)
            for a, b in zip(rgb_inicio, rgb_fim)
        )
        cor = "#{:02X}{:02X}{:02X}".format(*rgb)
        try:
            widget.configure(text_color=cor)
        except Exception:
            setattr(widget, "_nutrilab_animacao_cor_texto", None)
            return
        if indice < passos:
            estado["after_id"] = widget.after(intervalo, lambda: quadro(indice + 1))
        else:
            estado["after_id"] = None
            setattr(widget, "_nutrilab_animacao_cor_texto", None)
            if callable(ao_final):
                ao_final()

    quadro(0)



def animar_coluna_grade(
    widget, coluna, inicio, fim, duracao_ms=320, passos=20, ao_atualizar=None
):
    """Anima minsize de uma coluna Tk de forma independente da largura de widgets."""
    passos = max(1, int(passos))
    duracao_ms = max(1, int(duracao_ms))
    atributo = f"_nutrilab_animacao_coluna_{int(coluna)}"
    anterior = getattr(widget, atributo, None)
    if anterior:
        try:
            widget.after_cancel(anterior.get("after_id"))
        except Exception:
            pass

    estado = {"after_id": None}
    setattr(widget, atributo, estado)
    intervalo = max(1, duracao_ms // passos)
    valor_inicial, valor_final = float(inicio), float(fim)

    def quadro(indice):
        t = min(1.0, indice / passos)
        progresso = t * t * (3.0 - 2.0 * t)
        valor = round(valor_inicial + (valor_final - valor_inicial) * progresso)
        try:
            widget.grid_columnconfigure(int(coluna), minsize=valor)
            if ao_atualizar:
                ao_atualizar(valor)
        except Exception:
            setattr(widget, atributo, None)
            return
        if indice < passos:
            estado["after_id"] = widget.after(intervalo, lambda: quadro(indice + 1))
        else:
            estado["after_id"] = None
            setattr(widget, atributo, None)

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
