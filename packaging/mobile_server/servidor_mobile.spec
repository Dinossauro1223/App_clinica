# -*- mode: python ; coding: utf-8 -*-

import os
import sys

PASTA_SPEC = os.path.abspath(SPECPATH)
RAIZ = os.path.abspath(os.path.join(PASTA_SPEC, "..", ".."))
os.chdir(RAIZ)
sys.path.insert(0, RAIZ)

ENTRY = os.path.join(RAIZ, "mobile", "server_entry.py")
APK = os.path.join(RAIZ, "mobile", "apk", "saida", "NutriLab-Mobile.apk")
STATIC = os.path.join(RAIZ, "mobile", "static")
VERSAO = os.path.join(RAIZ, "mobile", "version.properties")

for caminho, descricao in (
    (ENTRY, "entrada do servidor"),
    (APK, "APK mobile que o servidor distribui"),
    (STATIC, "frontend web mobile"),
    (VERSAO, "metadados da versão Android"),
):
    if not os.path.exists(caminho):
        raise SystemExit("Recurso obrigatório ausente (%s): %s" % (descricao, caminho))

DATAS = [
    (STATIC, "mobile/static"),
    (VERSAO, "mobile"),
    (APK, "mobile/apk/saida"),
]

a = Analysis(
    [ENTRY],
    pathex=[RAIZ],
    binaries=[],
    datas=DATAS,
    hiddenimports=[
        "_hashlib",
        "mobile.servidor",
        "mobile.server_metadata",
        "refeicoes_db",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "customtkinter",
        "matplotlib",
        "openpyxl",
        "pandas",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NutriLabServidor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="NutriLabServidor",
)
