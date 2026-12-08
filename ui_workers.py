# -*- coding: utf-8 -*-
"""Execução de tarefas de I/O fora do loop gráfico do Tk.

Um pool fixo de trabalhadores daemon limita a concorrência e evita criar uma
thread por ação. As tarefas não podem acessar widgets; callbacks são entregues
pelo loop principal via after().
"""
from __future__ import annotations

import queue
import threading
from time import perf_counter_ns
from typing import Callable, Optional, TypeVar

import perf_monitor

T = TypeVar("T")

MAX_TRABALHADORES = 3
_FILA_TAREFAS = queue.Queue()
_TRABALHADORES = []
_LOCK_TRABALHADORES = threading.Lock()


class _HandleTarefa:
    """Parte pública compatível com o uso de Thread.join()/is_alive() nos chamadores."""

    def __init__(self, nome: str):
        self.name = str(nome)
        self.daemon = True
        self._concluido = threading.Event()
        self._iniciado = threading.Event()

    def join(self, timeout: Optional[float] = None) -> None:
        self._concluido.wait(timeout)

    def is_alive(self) -> bool:
        return not self._concluido.is_set()

    def _marcar_inicio(self) -> None:
        self._iniciado.set()

    def _marcar_fim(self) -> None:
        self._concluido.set()


def _executar_tarefa(janela, trabalho, ao_sucesso, ao_erro, ao_finalizar, nome, inicio_fila):
    inicio = perf_counter_ns() if perf_monitor.habilitado() else None
    resultado = None
    erro = None
    try:
        if inicio_fila is not None:
            perf_monitor.registrar_duracao(
                "ui.worker.queue." + str(nome)[:58],
                (perf_counter_ns() - inicio_fila) / 1_000_000,
            )
        resultado = trabalho()
    except Exception as exc:
        erro = exc
    finally:
        if inicio is not None:
            perf_monitor.registrar_duracao(
                "ui.worker." + str(nome)[:70],
                (perf_counter_ns() - inicio) / 1_000_000,
                erro=erro is not None,
            )

    def entregar():
        try:
            if hasattr(janela, "winfo_exists") and not janela.winfo_exists():
                return
            if erro is not None:
                if ao_erro:
                    ao_erro(erro)
            elif ao_sucesso:
                ao_sucesso(resultado)
        finally:
            if ao_finalizar:
                ao_finalizar()

    try:
        janela.after(0, entregar)
    except Exception:
        # A janela pode ter sido encerrada enquanto a tarefa terminava.
        pass


def _loop_trabalhador():
    while True:
        handle, argumentos = _FILA_TAREFAS.get()
        try:
            handle._marcar_inicio()
            try:
                _executar_tarefa(*argumentos)
            except Exception:
                # Uma falha inesperada na entrega de uma tarefa não pode encerrar
                # o trabalhador nem impedir a execução das próximas tarefas.
                pass
        finally:
            handle._marcar_fim()
            _FILA_TAREFAS.task_done()


def _garantir_trabalhadores():
    with _LOCK_TRABALHADORES:
        while len(_TRABALHADORES) < MAX_TRABALHADORES:
            numero = len(_TRABALHADORES) + 1
            thread = threading.Thread(
                target=_loop_trabalhador,
                name=f"nutrilab-ui-worker-{numero}",
                daemon=True,
            )
            thread.start()
            _TRABALHADORES.append(thread)


def executar_em_segundo_plano(
    janela,
    trabalho: Callable[[], T],
    ao_sucesso: Optional[Callable[[T], None]] = None,
    ao_erro: Optional[Callable[[Exception], None]] = None,
    ao_finalizar: Optional[Callable[[], None]] = None,
    nome: str = "nutrilab-tarefa",
) -> _HandleTarefa:
    """Enfileira I/O/cálculo no pool e entrega o resultado no thread do Tk."""
    handle = _HandleTarefa(nome)
    inicio_fila = perf_counter_ns() if perf_monitor.habilitado() else None
    argumentos = (janela, trabalho, ao_sucesso, ao_erro, ao_finalizar, nome, inicio_fila)
    _garantir_trabalhadores()
    _FILA_TAREFAS.put((handle, argumentos))
    return handle
