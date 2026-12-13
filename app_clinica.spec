# -*- mode: python ; coding: utf-8 -*-
"""Compatibilidade temporária para chamadas antigas a app_clinica.spec.

A configuração canônica está em packaging/desktop/app_clinica.spec.
Executamos no mesmo namespace para preservar as variáveis fornecidas pelo
PyInstaller, inclusive SPECPATH, CONF e opções internas.
"""
from pathlib import Path

_SPEC_CANONICO = Path(__file__).resolve().parent / "packaging" / "desktop" / "app_clinica.spec"
exec(compile(_SPEC_CANONICO.read_text(encoding="utf-8"), str(_SPEC_CANONICO), "exec"), globals())
