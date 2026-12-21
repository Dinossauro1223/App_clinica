"""Bootstrap seguro dos fluxos padrão em executáveis sem console.

No Windows, executáveis PyInstaller com console=False podem iniciar com
sys.stdout/sys.stderr e suas referências __*__ definidos como None. Algumas
bibliotecas escrevem avisos durante o import e esperam um fluxo de texto válido.
"""
from __future__ import annotations

import io
import os
import sys


def _abrir_fluxo(caminho: str, modo: str):
    """Abre um fluxo UTF-8; usa StringIO como último recurso."""
    try:
        if caminho != os.devnull:
            pasta = os.path.dirname(os.path.abspath(caminho))
            if pasta:
                os.makedirs(pasta, exist_ok=True)
        return open(
            caminho,
            modo,
            encoding="utf-8",
            errors="replace",
            buffering=1,
        )
    except (OSError, TypeError, ValueError):
        if caminho != os.devnull:
            try:
                return open(
                    os.devnull,
                    "w",
                    encoding="utf-8",
                    errors="replace",
                    buffering=1,
                )
            except OSError:
                pass
        return io.StringIO()


def garantir_fluxos_texto(caminho_stderr: str | os.PathLike[str] | None = None) -> tuple[str, ...]:
    """Garante stdout/stderr graváveis e retorna os atributos corrigidos.

    A saída padrão vai para os.devnull quando não há console. Avisos de
    bibliotecas são preservados em caminho_stderr, normalmente o log do app.
    A função é idempotente e não substitui fluxos já configurados.
    """
    corrigidos: list[str] = []

    if getattr(sys, "stdout", None) is None:
        sys.stdout = _abrir_fluxo(os.devnull, "w")
        corrigidos.append("stdout")

    if getattr(sys, "__stdout__", None) is None:
        sys.__stdout__ = sys.stdout
        corrigidos.append("__stdout__")

    if getattr(sys, "stderr", None) is None:
        destino = os.fspath(caminho_stderr) if caminho_stderr is not None else os.devnull
        modo = "a" if caminho_stderr is not None else "w"
        sys.stderr = _abrir_fluxo(destino, modo)
        corrigidos.append("stderr")

    if getattr(sys, "__stderr__", None) is None:
        sys.__stderr__ = sys.stderr
        corrigidos.append("__stderr__")

    return tuple(corrigidos)
