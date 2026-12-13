"""Compatibilidade para o caminho histórico de backup_manager.

A implementação canônica está em :mod:`nutrilab.shared.backup_manager`.
Este módulo mantém os imports e os alvos de monkeypatch usados por integrações
e testes enquanto a migração dos imports ocorre gradualmente.
"""
from pathlib import Path as _Path
import sys as _sys

_RAIZ_REPOSITORIO = _Path(__file__).resolve().parent
_SRC = _RAIZ_REPOSITORIO / "src"
if str(_SRC) not in _sys.path:
    _sys.path.insert(0, str(_SRC))

from nutrilab.shared import backup_manager as _impl  # noqa: E402
from nutrilab.shared.backup_manager import *  # noqa: F401,F403,E402

__doc__ = _impl.__doc__


def __getattr__(nome):
    """Encaminha atributos privados não exportados pelo import *."""
    return getattr(_impl, nome)


def __dir__():
    return sorted(set(globals()) | set(dir(_impl)))
