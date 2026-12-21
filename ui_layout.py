"""Cálculos puros de distribuição responsiva para controles desktop."""
from __future__ import annotations


def colunas_responsivas(
    largura: int,
    *,
    largura_minima: int = 150,
    espacamento: int = 8,
    max_colunas: int = 10,
) -> int:
    """Calcula quantas colunas cabem sem deixar controles abaixo da largura mínima."""
    largura = max(1, int(largura))
    largura_minima = max(1, int(largura_minima))
    espacamento = max(0, int(espacamento))
    max_colunas = max(1, int(max_colunas))
    cabem = max(0, (largura - espacamento) // (largura_minima + espacamento))
    return max(1, min(max_colunas, cabem))


def largura_coluna_responsiva(
    largura: int,
    colunas: int,
    *,
    espacamento: int = 8,
    largura_minima: int = 150,
) -> int:
    """Calcula a largura uniforme dos controles, descontando os intervalos da grade."""
    largura = max(1, int(largura))
    colunas = max(1, int(colunas))
    espacamento = max(0, int(espacamento))
    largura_minima = max(1, int(largura_minima))
    disponivel = largura - espacamento * (colunas + 1)
    return max(largura_minima, disponivel // colunas)
