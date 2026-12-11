"""Compatibilidade para o caminho histórico do conferidor de equações.

A implementação canônica está em :mod:`tools.data.conferir_equacoes_planilha`.
Este módulo mantém os imports e o comando CLI antigos.
"""
from pathlib import Path as _Path
import sys as _sys

_RAIZ_REPOSITORIO = _Path(__file__).resolve().parents[1]
if str(_RAIZ_REPOSITORIO) not in _sys.path:
    _sys.path.insert(0, str(_RAIZ_REPOSITORIO))

from tools.data import conferir_equacoes_planilha as _impl  # noqa: E402
from tools.data.conferir_equacoes_planilha import *  # noqa: F401,F403,E402


__doc__ = _impl.__doc__


def __getattr__(nome):
    """Encaminha também atributos privados usados por integrações antigas."""
    return getattr(_impl, nome)


def __dir__():
    return sorted(set(globals()) | set(dir(_impl)))


if __name__ == "__main__":
    raise SystemExit(_impl.main())
