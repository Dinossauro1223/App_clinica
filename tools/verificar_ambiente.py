"""Compatibilidade para o verificador de ambiente no caminho histórico.

A implementação canônica está em :mod:`tools.quality.verificar_ambiente`.
Este módulo mantém imports, CLI antigos e substituições temporárias dos testes/integradores.
"""
from pathlib import Path as _Path
import sys as _sys

_RAIZ_REPOSITORIO = _Path(__file__).resolve().parents[1]
if str(_RAIZ_REPOSITORIO) not in _sys.path:
    _sys.path.insert(0, str(_RAIZ_REPOSITORIO))

from tools.quality import verificar_ambiente as _impl  # noqa: E402
from tools.quality.verificar_ambiente import *  # noqa: F401,F403,E402

__doc__ = _impl.__doc__
_saida_tolerante = _impl._saida_tolerante


def __getattr__(nome):
    """Encaminha também atributos privados usados por integrações antigas."""
    return getattr(_impl, nome)


def __dir__():
    return sorted(set(globals()) | set(dir(_impl)))


def main(argv=None):
    """Executa a CLI respeitando substituições temporárias feitas no módulo legado."""
    nomes = (
        "verificar",
        "formatar",
        "versao_instalada",
        "fuso_disponivel",
        "tkinter_disponivel",
        "_saida_tolerante",
    )
    originais = {nome: getattr(_impl, nome) for nome in nomes}
    try:
        for nome in nomes:
            if nome in globals():
                setattr(_impl, nome, globals()[nome])
        return _impl.main(argv)
    finally:
        for nome, valor in originais.items():
            setattr(_impl, nome, valor)


if __name__ == "__main__":
    raise SystemExit(main())
