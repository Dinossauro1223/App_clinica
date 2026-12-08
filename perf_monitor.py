# -*- coding: utf-8 -*-
"""Métricas leves e opcionais de desempenho do NutriLab.

Ative com NUTRILAB_PERF_MONITOR=1. Não registra SQL, parâmetros, nomes de pacientes,
caminhos de arquivos ou resultados: somente rótulo técnico, duração e ocorrência de erro.
"""
from __future__ import annotations

import os
import functools
import threading
from collections import OrderedDict
from contextlib import contextmanager
from time import perf_counter_ns

_LIMITE_METRICAS = 128
_LOCK = threading.RLock()
_METRICAS = OrderedDict()


def habilitado() -> bool:
    return os.environ.get("NUTRILAB_PERF_MONITOR", "").strip().lower() in {"1", "true", "sim", "on"}


def registrar_duracao(nome: str, duracao_ms: float, *, erro: bool = False) -> None:
    """Acumula duração agregada sem guardar dados operacionais."""
    if not habilitado():
        return
    chave = str(nome or "operacao")[:100]
    try:
        duracao = max(0.0, float(duracao_ms))
    except (TypeError, ValueError, OverflowError):
        return
    with _LOCK:
        item = _METRICAS.get(chave)
        if item is None:
            if len(_METRICAS) >= _LIMITE_METRICAS:
                _METRICAS.popitem(last=False)
            item = {"contagem": 0, "erros": 0, "total_ms": 0.0, "max_ms": 0.0}
            _METRICAS[chave] = item
        item["contagem"] += 1
        item["erros"] += int(bool(erro))
        item["total_ms"] += duracao
        item["max_ms"] = max(item["max_ms"], duracao)
        _METRICAS.move_to_end(chave)


@contextmanager
def medir(nome: str):
    """Mede um bloco somente quando o monitor está ativado."""
    if not habilitado():
        yield
        return
    inicio = perf_counter_ns()
    falhou = False
    try:
        yield
    except BaseException:
        falhou = True
        raise
    finally:
        registrar_duracao(nome, (perf_counter_ns() - inicio) / 1_000_000, erro=falhou)


def snapshot():
    """Retorna cópia dos agregados, com média calculada."""
    with _LOCK:
        resultado = {}
        for nome, item in _METRICAS.items():
            copia = dict(item)
            copia["media_ms"] = copia["total_ms"] / copia["contagem"] if copia["contagem"] else 0.0
            resultado[nome] = copia
        return resultado


def limpar():
    """Limpa somente as métricas em memória; não afeta dados do NutriLab."""
    with _LOCK:
        _METRICAS.clear()


def medir_funcao(nome: str | None = None):
    """Decorador para medir uma função sem alterar seu retorno ou suas exceções."""
    def decorar(funcao):
        rotulo = nome or f"{funcao.__module__}.{funcao.__qualname__}"

        @functools.wraps(funcao)
        def executar(*args, **kwargs):
            if not habilitado():
                return funcao(*args, **kwargs)
            inicio = perf_counter_ns()
            falhou = False
            try:
                return funcao(*args, **kwargs)
            except BaseException:
                falhou = True
                raise
            finally:
                registrar_duracao(rotulo, (perf_counter_ns() - inicio) / 1_000_000, erro=falhou)
        return executar
    return decorar
