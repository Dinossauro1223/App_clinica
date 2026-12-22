# -*- coding: utf-8 -*-
"""Preparação e desenho em Canvas das curvas pediátricas oficiais da OMS.

Este módulo só transforma pontos LMS já presentes na tabela de referência em
coordenadas de tela. Não interpola, não extrapola e não cria valores clínicos.
"""
from __future__ import annotations

INDICADORES = {
    "imc_idade": ("IMC/idade", "IMC (kg/m²)", 228),
    "peso_idade": ("Peso/idade", "Peso (kg)", 120),
    "estatura_idade": ("Estatura/idade", "Comprimento/estatura (cm)", 228),
}
_REFERENCIAS = (
    ("oms_2006", "OMS 2006"),
    ("oms_2007", "OMS 2007"),
)
# Paleta categórica estável para manter as cinco curvas z visualmente distinguíveis.
_SERIES_Z = (
    ("z_menos3", "−3 DP", (7, 4), "#1f77b4"),
    ("z_menos2", "−2 DP", (2, 3), "#ff7f0e"),
    ("z_zero", "Mediana", None, "#2ca02c"),
    ("z_mais2", "+2 DP", (2, 3), "#d62728"),
    ("z_mais3", "+3 DP", (7, 4), "#9467bd"),
)


def preparar_grafico(tabela, sexo, indicador):
    """Devolve as séries oficiais filtradas para a faixa publicada de cada referência."""
    if indicador not in INDICADORES:
        raise ValueError("Indicador de curva OMS não reconhecido: " + str(indicador))
    titulo, rotulo_y, limite_meses = INDICADORES[indicador]
    referencias = []

    for codigo, nome in _REFERENCIAS:
        pontos = tabela.curva(indicador, sexo, codigo) or []
        por_z = {chave: [] for chave, _, _, _ in _SERIES_Z}
        for ponto in pontos:
            idade = float(ponto["idade"])
            meses = idade / 30.4375 if codigo == "oms_2006" else idade
            # OMS 2006 cobre até 60 meses; OMS 2007 começa aos 60 meses.
            if codigo == "oms_2006" and not (0 <= meses < 60):
                continue
            if codigo == "oms_2007" and not (60 <= meses <= limite_meses):
                continue
            for chave, _, _, _ in _SERIES_Z:
                por_z[chave].append((meses / 12.0, float(ponto[chave])))

        referencias.append({
            "codigo": codigo,
            "nome": nome,
            "series": [
                {
                    "chave": chave,
                    "rotulo": rotulo,
                    "tracejado": tracejado,
                    "cor": cor,
                    "pontos": por_z[chave],
                }
                for chave, rotulo, tracejado, cor in _SERIES_Z
                if por_z[chave]
            ],
        })

    return {
        "indicador": indicador,
        "titulo": titulo,
        "rotulo_y": rotulo_y,
        "limite_meses": limite_meses,
        "referencias": referencias,
    }


def _formatar_tick(valor):
    arredondado = round(float(valor))
    if abs(float(valor) - arredondado) < 0.05:
        return str(int(arredondado))
    return f"{float(valor):.1f}".replace(".", ",")


def _limites_y(grafico, medida=None, idade_meses=None):
    valores = [
        valor
        for referencia in grafico["referencias"]
        for serie in referencia["series"]
        for _, valor in serie["pontos"]
    ]
    limite = grafico["limite_meses"]
    if medida is not None and idade_meses is not None and 0 <= float(idade_meses) <= limite:
        valores.append(float(medida))
    if not valores:
        return None
    minimo, maximo = min(valores), max(valores)
    amplitude = maximo - minimo
    margem = amplitude * 0.06 if amplitude > 1e-9 else max(abs(minimo) * 0.06, 1.0)
    return minimo - margem, maximo + margem


def desenhar(canvas, graficos, medidas, idade_meses):
    """Pinta três gráficos em um Canvas Tk; medidas usa as chaves de INDICADORES."""
    canvas.delete("all")
    try:
        largura = max(520, int(canvas.winfo_width()))
        altura = max(480, int(canvas.winfo_height()))
    except Exception:
        largura, altura = 900, 660

    texto = "#37474f"
    suave = "#78909c"
    grade = "#e5ece7"
    titulo_cor = "#1b5e20"
    vermelho = "#c62828"

    canvas.create_text(
        largura / 2, 10,
        text="Curvas LMS oficiais  ·  Medida do paciente (vermelho)",
        fill=suave, font=("Roboto", 9), anchor="n",
    )
    top_legenda = 30
    x_legenda = max(12, (largura - 520) / 2)
    for indice, (_chave, rotulo, tracejado, cor) in enumerate(_SERIES_Z):
        x = x_legenda + indice * 104
        linha_kwargs = {"fill": cor, "width": 2}
        if tracejado:
            linha_kwargs["dash"] = tracejado
        canvas.create_line(
            x, top_legenda + 5, x + 24, top_legenda + 5,
            **linha_kwargs,
        )
        canvas.create_text(
            x + 29, top_legenda + 5, text=rotulo,
            fill=texto, font=("Roboto", 8), anchor="w",
        )

    faixa_topo = 52
    altura_painel = max(130, (altura - faixa_topo) / 3)
    for indice, grafico in enumerate(graficos):
        topo = faixa_topo + indice * altura_painel
        baixo = min(altura - 10, topo + altura_painel - 7)
        medida = (medidas or {}).get(grafico["indicador"])
        idade = idade_meses
        limites = _limites_y(grafico, medida, idade)

        canvas.create_text(
            12, topo + 8, text=grafico["titulo"],
            fill=titulo_cor, font=("Roboto", 11, "bold"), anchor="nw",
        )
        if limites is None:
            canvas.create_text(
                largura / 2, (topo + baixo) / 2,
                text="Não há pontos oficiais disponíveis para este indicador e sexo.",
                fill=suave, font=("Roboto", 9), anchor="center",
            )
            continue

        esquerda = 64
        direita = largura - 18
        topo_plot = topo + 32
        baixo_plot = baixo - 30
        if baixo_plot <= topo_plot + 12:
            continue
        minimo, maximo = limites
        amplitude = maximo - minimo

        def px(anos):
            return esquerda + (float(anos) / 19.0) * (direita - esquerda)

        def py(valor):
            return baixo_plot - ((float(valor) - minimo) / amplitude) * (baixo_plot - topo_plot)

        for tick in range(5):
            valor = minimo + amplitude * tick / 4
            y = py(valor)
            canvas.create_line(esquerda, y, direita, y, fill=grade, width=1)
            canvas.create_text(
                esquerda - 7, y, text=_formatar_tick(valor),
                fill=suave, font=("Roboto", 8), anchor="e",
            )

        for ano in (0, 5, 10, 15, 19):
            x = px(ano)
            canvas.create_line(x, topo_plot, x, baixo_plot, fill=grade, width=1)
            canvas.create_text(
                x, baixo_plot + 9, text=str(ano),
                fill=suave, font=("Roboto", 8), anchor="n",
            )

        if grafico["indicador"] == "peso_idade":
            x_limite_peso = px(10)
            canvas.create_line(
                x_limite_peso, topo_plot, x_limite_peso, baixo_plot,
                fill=suave, width=1, dash=(4, 3),
            )

        canvas.create_line(esquerda, topo_plot, esquerda, baixo_plot, fill=suave, width=1)
        canvas.create_line(esquerda, baixo_plot, direita, baixo_plot, fill=suave, width=1)
        canvas.create_text(
            (esquerda + direita) / 2, baixo - 3,
            text="Idade (anos)", fill=texto, font=("Roboto", 8), anchor="s",
        )
        canvas.create_text(
            13, (topo_plot + baixo_plot) / 2,
            text=grafico["rotulo_y"], fill=texto,
            font=("Roboto", 8), anchor="center", angle=90,
        )

        for referencia in grafico["referencias"]:
            for serie in referencia["series"]:
                pontos = serie["pontos"]
                if len(pontos) < 2:
                    continue
                coords = []
                for x_anos, y_valor in pontos:
                    coords.extend((px(x_anos), py(y_valor)))
                kwargs = {
                    "fill": serie["cor"],
                    "width": 2 if serie["chave"] == "z_zero" else 1,
                }
                if serie["tracejado"]:
                    kwargs["dash"] = serie["tracejado"]
                canvas.create_line(*coords, **kwargs)

        if medida is not None and idade is not None and 0 <= float(idade) <= grafico["limite_meses"]:
            x_paciente = px(float(idade) / 12.0)
            y_paciente = py(float(medida))
            canvas.create_oval(
                x_paciente - 5, y_paciente - 5, x_paciente + 5, y_paciente + 5,
                fill=vermelho, outline="#263238", width=1,
            )
            canvas.create_text(
                x_paciente + 8, y_paciente - 7,
                text="Paciente", fill=vermelho,
                font=("Roboto", 8, "bold"), anchor="sw",
            )
        elif grafico["indicador"] == "peso_idade" and idade is not None and float(idade) > 120:
            canvas.create_text(
                esquerda + 7, topo_plot + 7,
                text="Peso/idade não aplicável após 10 anos",
                fill=suave, font=("Roboto", 8), anchor="nw",
            )
