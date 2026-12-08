"""Diagnóstico somente-leitura de dados de instalações anteriores do NutriLab.

A análise nunca altera a pasta selecionada. Ela identifica bancos SQLite, integridade,
tabelas/contagens e arquivos auxiliares para preparar uma migração explícita e auditável.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

IGNORAR = {".git", ".venv", "venv", "__pycache__", "node_modules", "build", "dist"}
EXTENSOES_AUXILIARES = {".xlsx", ".xls", ".csv", ".csv.gz", ".json", ".pdf", ".png", ".jpg", ".jpeg", ".webp"}


def analisar_pasta_anterior(pasta):
    raiz = Path(pasta).expanduser().resolve()
    if not raiz.is_dir():
        raise FileNotFoundError(f"Pasta não encontrada: {raiz}")

    bancos = []
    auxiliares = []
    for atual, diretorios, arquivos in os.walk(raiz):
        diretorios[:] = [d for d in diretorios if d.lower() not in IGNORAR]
        base = Path(atual)
        for nome in arquivos:
            arquivo = base / nome
            relativo = str(arquivo.relative_to(raiz))
            baixo = nome.lower()
            if baixo.endswith((".db", ".sqlite", ".sqlite3")):
                item = {"arquivo": relativo, "tamanho": arquivo.stat().st_size,
                        "integro": False, "detalhes": [], "tabelas": {}}
                try:
                    uri = arquivo.resolve().as_uri() + "?mode=ro"
                    conn = sqlite3.connect(uri, uri=True, timeout=5)
                    try:
                        check = [str(r[0]) for r in conn.execute("PRAGMA quick_check")]
                        item["integro"] = check == ["ok"]
                        item["detalhes"] = check[:3]
                        if item["integro"]:
                            tabelas = conn.execute(
                                "SELECT name FROM sqlite_master WHERE type='table' "
                                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
                            ).fetchall()
                            for (tabela,) in tabelas:
                                try:
                                    item["tabelas"][tabela] = int(
                                        conn.execute('SELECT COUNT(*) FROM "' + tabela.replace('"', '""') + '"').fetchone()[0]
                                    )
                                except sqlite3.Error as erro:
                                    item["tabelas"][tabela] = "erro: " + str(erro)
                    finally:
                        conn.close()
                except (OSError, sqlite3.Error) as erro:
                    item["detalhes"] = [f"{type(erro).__name__}: {erro}"]
                bancos.append(item)
            elif arquivo.suffix.lower() in EXTENSOES_AUXILIARES or baixo.endswith(".csv.gz"):
                auxiliares.append({"arquivo": relativo, "tamanho": arquivo.stat().st_size})

    return {
        "pasta": str(raiz),
        "bancos": sorted(bancos, key=lambda x: x["arquivo"].lower()),
        "arquivos_auxiliares": sorted(auxiliares, key=lambda x: x["arquivo"].lower()),
    }


def resumir_inventario(inventario):
    linhas = [f"Pasta analisada: {inventario['pasta']}", ""]
    bancos = inventario["bancos"]
    if not bancos:
        linhas.append("Nenhum banco SQLite foi encontrado.")
    for banco in bancos:
        estado = "íntegro" if banco["integro"] else "não validado / com erro"
        linhas.append(f"Banco: {banco['arquivo']} ({estado}; {banco['tamanho']} bytes)")
        if banco["detalhes"]:
            linhas.append("  Verificação: " + "; ".join(banco["detalhes"]))
        for tabela, quantidade in banco["tabelas"].items():
            linhas.append(f"  • {tabela}: {quantidade} registro(s)")
    linhas.extend(["", f"Arquivos auxiliares encontrados: {len(inventario['arquivos_auxiliares'])}"])
    for item in inventario["arquivos_auxiliares"][:40]:
        linhas.append(f"  • {item['arquivo']} ({item['tamanho']} bytes)")
    if len(inventario["arquivos_auxiliares"]) > 40:
        linhas.append(f"  • ... e mais {len(inventario['arquivos_auxiliares']) - 40} arquivo(s)")
    return "\n".join(linhas)
