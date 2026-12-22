# -*- coding: utf-8 -*-
"""Renderização PNG dos gráficos do Mapa usando Pillow e a mesma cena do Canvas.

O renderer não depende de Matplotlib/NumPy. A geometria, os valores, as cores e
as posições são produzidos por graficos_nativos; Pillow apenas pinta a cena.
"""
from __future__ import annotations

import io
import math
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import customtkinter
import graficos_nativos as gn

_SUPER = 2
_FUNDO = "#f7fbf8"
_ANCHOR = {
    "nw": "la",
    "w": "lm",
    "e": "rm",
    "n": "ma",
    "s": "ms",
    "center": "mm",
    "sw": "ls",
}


@lru_cache(maxsize=2)
def _caminho_fonte(negrito: bool) -> str:
    """Usa as fontes Roboto já distribuídas com o CustomTkinter."""
    caminho_modulo = getattr(customtkinter, "__file__", None)
    if caminho_modulo:
        raiz_pacote = Path(caminho_modulo).resolve().parent
    else:
        # Alguns testes substituem o módulo por um stub sem __file__; consulta a
        # distribuição instalada sem depender do objeto simulado.
        try:
            raiz_pacote = Path(distribution("customtkinter").locate_file("customtkinter")).resolve()
        except PackageNotFoundError as exc:
            raise FileNotFoundError(
                "Não foi possível localizar as fontes Roboto distribuídas pelo CustomTkinter."
            ) from exc
    pasta = raiz_pacote / "assets" / "fonts" / "Roboto"
    nome = "Roboto-Medium.ttf" if negrito else "Roboto-Regular.ttf"
    caminho = pasta / nome
    if not caminho.is_file():
        raise FileNotFoundError(
            "Fonte obrigatória para exportar gráficos não encontrada: " + str(caminho)
        )
    return str(caminho)


@lru_cache(maxsize=128)
def _fonte(tamanho: float, negrito: bool):
    px = max(1, int(round(float(tamanho) * _SUPER)))
    return ImageFont.truetype(_caminho_fonte(bool(negrito)), px)


def _medir(texto, tamanho, negrito):
    return _fonte(round(float(tamanho), 3), bool(negrito)).getlength(str(texto or "")) / _SUPER


def _tracejar(draw, pontos, cor, largura, padrao):
    """Desenha uma linha tracejada preservando o padrão ao longo dos segmentos."""
    if not padrao or len(padrao) < 2:
        draw.line(pontos, fill=cor, width=max(1, int(round(largura))), joint="curve")
        return
    sobra, ligado = 0.0, True
    atual = max(0.1, float(padrao[0]) * largura)
    for (x0, y0), (x1, y1) in zip(pontos, pontos[1:]):
        distancia = math.hypot(x1 - x0, y1 - y0)
        if distancia <= 1e-9:
            continue
        posicao = 0.0
        while posicao < distancia:
            passo = min(atual - sobra, distancia - posicao)
            if ligado and passo > 0:
                ax = x0 + (x1 - x0) * posicao / distancia
                ay = y0 + (y1 - y0) * posicao / distancia
                bx = x0 + (x1 - x0) * (posicao + passo) / distancia
                by = y0 + (y1 - y0) * (posicao + passo) / distancia
                draw.line(
                    [(ax, ay), (bx, by)],
                    fill=cor,
                    width=max(1, int(round(largura))),
                )
            posicao += passo
            sobra += passo
            if sobra >= atual - 1e-9:
                ligado = not ligado
                sobra = 0.0
                atual = max(0.1, float(padrao[0 if ligado else 1]) * largura)


def _desenhar_formas(formas, largura, altura):
    s = _SUPER
    imagem = Image.new("RGB", (int(largura * s), int(altura * s)), _FUNDO)
    desenho = ImageDraw.Draw(imagem)

    for forma in formas:
        if forma.get("visivel") is False:
            continue
        coords, tipo = forma["c"], forma["t"]
        if tipo == "ret":
            desenho.rectangle([v * s for v in coords], fill=forma.get("fill"))
        elif tipo == "poli":
            fill = forma.get("fill") or None
            outline = forma.get("outline") or None
            if forma.get("suave"):
                x0 = min(coords[0::2])
                y0 = min(coords[1::2])
                x1 = max(coords[0::2])
                y1 = max(coords[1::2])
                raio = max(0, int(round((coords[0] - x0) * s)))
                desenho.rounded_rectangle(
                    [x0 * s, y0 * s, x1 * s, y1 * s],
                    radius=raio,
                    fill=fill,
                    outline=outline,
                )
            else:
                pontos = [(x * s, y * s) for x, y in zip(coords[0::2], coords[1::2])]
                desenho.polygon(pontos, fill=fill, outline=outline)
        elif tipo == "linha":
            pontos = [(coords[i] * s, coords[i + 1] * s) for i in range(0, len(coords), 2)]
            largura_linha = max(1, int(round(forma["largura"] * s)))
            if forma.get("tracejado"):
                _tracejar(
                    desenho,
                    pontos,
                    forma["fill"],
                    largura_linha,
                    forma["tracejado"],
                )
            else:
                desenho.line(pontos, fill=forma["fill"], width=largura_linha, joint="curve")
        elif tipo == "oval":
            desenho.ellipse([v * s for v in coords], fill=forma["fill"])
        elif tipo == "arco":
            x0, y0, x1, y1 = (v * s for v in coords)
            inicio, extensao = forma["inicio"], forma["extensao"]
            desenho.arc(
                [x0, y0, x1, y1],
                start=-inicio,
                end=-(inicio + extensao),
                fill=forma["fill"],
                width=max(1, int(round(forma["largura"] * s))),
            )
        elif tipo == "texto":
            tamanho = float(forma["tam"])
            desenho.text(
                (coords[0] * s, coords[1] * s),
                str(forma["texto"]),
                fill=forma["fill"],
                font=_fonte(round(tamanho, 3), bool(forma["negrito"])),
                anchor=_ANCHOR.get(forma.get("ancora"), "mm"),
            )
        else:
            raise ValueError("Tipo de forma de gráfico não reconhecido: " + str(tipo))

    filtro = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
    return imagem.resize((int(largura), int(altura)), filtro)


def renderizar_png(spec, largura=900):
    """Renderiza uma especificação como PNG usando Pillow, sem importar Matplotlib."""
    largura = max(320, int(largura))
    altura = gn.altura_natural(spec, largura, _medir, 1.0)
    formas, altura = gn.construir(spec, largura, 1.0, _medir, 1.0, altura)
    imagem = _desenhar_formas(formas, largura, altura)
    buffer = io.BytesIO()
    imagem.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
