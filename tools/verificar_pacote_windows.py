"""Compatibilidade para o verificador do pacote Windows no caminho histórico.

A implementação canônica está em :mod:`tools.quality.verificar_pacote_windows`.
Este módulo mantém imports e chamadas CLI antigos.
"""
from pathlib import Path as _Path
import sys as _sys

_RAIZ_REPOSITORIO = _Path(__file__).resolve().parents[1]
if str(_RAIZ_REPOSITORIO) not in _sys.path:
    _sys.path.insert(0, str(_RAIZ_REPOSITORIO))

from tools.quality import verificar_pacote_windows as _impl  # noqa: E402
from tools.quality.verificar_pacote_windows import *  # noqa: F401,F403,E402

__doc__ = _impl.__doc__


def __getattr__(nome):
    """Encaminha atributos adicionais para a implementação canônica."""
    return getattr(_impl, nome)


def __dir__():
    return sorted(set(globals()) | set(dir(_impl)))


if __name__ == "__main__":
    raise SystemExit(_impl.main())
