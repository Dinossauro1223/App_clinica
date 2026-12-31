# -*- coding: utf-8 -*-
"""Exportação documental do snapshot diário do NutriLab.

O JSON é a representação canônica. XLSX e PDF são visões documentais; o XLSX
mantém cada registro integral em fragmentos JSON para não perder campos, BLOBs
ou estruturas aninhadas por limitações de células do Excel.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
import zipfile
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from fpdf import FPDF

import fechamento_diario


class ErroExportacao(ValueError):
    """Falha de validação ou geração do pacote documental."""


TAMANHO_FRAGMENTO = 30000
MAX_LINHAS_EXCEL = 1048576
SCHEMA_MANIFESTO = "nutrilab.manifesto-fechamento"


def _json(valor):
    return json.dumps(valor, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _sha256(caminho):
    digest = hashlib.sha256()
    with open(caminho, "rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def _nome_arquivo(valor):
    texto = unicodedata.normalize("NFKD", str(valor))
    texto = texto.encode("ascii", "ignore").decode("ascii")
    texto = re.sub(r"[^A-Za-z0-9_-]+", "_", texto).strip("_")
    return texto[:80] or "fechamento"


def _nome_aba(valor, usados):
    base = re.sub(r"[\\/*?:\[\]]", "_", str(valor))[:31] or "Dados"
    nome = base
    indice = 2
    while nome.casefold() in usados:
        sufixo = f"_{indice}"
        nome = base[:31 - len(sufixo)] + sufixo
        indice += 1
    usados.add(nome.casefold())
    return nome


def _texto_pdf(valor):
    texto = str(valor if valor not in (None, "") else "—")
    return unicodedata.normalize("NFKD", texto).encode("latin-1", "replace").decode("latin-1")


def _validar_snapshot(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get("schema") != fechamento_diario.SCHEMA:
        raise ErroExportacao("Snapshot NutriLab inválido ou incompatível.")
    if not isinstance(snapshot.get("secoes"), dict):
        raise ErroExportacao("Snapshot sem seções estruturadas.")
    if not snapshot.get("fechamento_id") or not snapshot.get("data_competencia"):
        raise ErroExportacao("Snapshot sem identificador ou data de competência.")
    # A serialização canônica também rejeita NaN/Infinity e objetos não serializáveis.
    fechamento_diario.serializar_snapshot(snapshot)


def _gerar_xlsx(snapshot, destino):
    wb = Workbook()
    resumo = wb.active
    resumo.title = "Resumo"
    resumo.append(["Campo", "Valor"])
    data_competencia = datetime.strptime(str(snapshot["data_competencia"])[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    gerado_em = str(snapshot.get("gerado_em", ""))
    try:
        gerado_em = datetime.fromisoformat(gerado_em.replace("Z", "+00:00")).strftime("%d/%m/%Y %H:%M:%S")
    except (TypeError, ValueError):
        pass
    campos = (
        ("Identificador", snapshot["fechamento_id"]),
        ("Data de competência", data_competencia),
        ("Gerado em", gerado_em),
        ("Fuso horário", snapshot.get("fuso_horario", "")),
        ("Estado local", snapshot.get("estado", "")),
        ("Estado remoto", snapshot.get("arquivamento_remoto", {}).get("estado", "")),
        ("Versão do esquema", snapshot.get("schema_version", "")),
        ("SHA-256 do conteúdo", snapshot.get("sha256_conteudo", "")),
    )
    for linha in campos:
        resumo.append(list(linha))
    resumo.append([])
    resumo.append(["Seção", "Tabela", "Registros"])
    for secao, tabelas in sorted(snapshot["secoes"].items()):
        for tabela, registros in sorted(tabelas.items()):
            resumo.append([secao, tabela, len(registros)])

    dados = wb.create_sheet("Registros_JSON")
    dados.append(["secao", "tabela", "indice_registro", "fragmento", "total_fragmentos", "json"])
    for secao, tabelas in sorted(snapshot["secoes"].items()):
        for tabela, registros in sorted(tabelas.items()):
            for indice, registro in enumerate(registros, 1):
                conteudo = _json(registro)
                partes = [conteudo[i:i + TAMANHO_FRAGMENTO]
                          for i in range(0, len(conteudo), TAMANHO_FRAGMENTO)] or [""]
                for numero, parte in enumerate(partes, 1):
                    if dados.max_row >= MAX_LINHAS_EXCEL:
                        raise ErroExportacao("O volume excede o limite de linhas do Excel.")
                    dados.append([secao, tabela, indice, numero, len(partes), parte])

    for ws in wb.worksheets:
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="24543B")
        for coluna in ws.columns:
            letra = get_column_letter(coluna[0].column)
            largura = min(48, max(12, max((len(str(c.value or "")) for c in coluna[:200]), default=12) + 2))
            ws.column_dimensions[letra].width = largura
    wb.save(destino)
    import exportacoes
    exportacoes.validar_xlsx(destino)


def _multi_cell_segura(pdf, altura, texto):
    """Quebra também identificadores sem espaços antes de enviá-los ao FPDF."""
    largura = pdf.epw
    linhas_saida = []
    for linha in str(texto).splitlines() or [""]:
        palavras = linha.split(" ")
        linha_atual = ""
        for palavra in palavras:
            partes = []
            trecho = ""
            for caractere in palavra:
                candidato = trecho + caractere
                if trecho and pdf.get_string_width(candidato) > largura:
                    partes.append(trecho)
                    trecho = caractere
                else:
                    trecho = candidato
            if trecho or not partes:
                partes.append(trecho)
            for parte in partes:
                candidato = parte if not linha_atual else linha_atual + " " + parte
                if linha_atual and pdf.get_string_width(candidato) > largura:
                    linhas_saida.append(linha_atual)
                    linha_atual = parte
                else:
                    linha_atual = candidato
        linhas_saida.append(linha_atual)
    # Width zero is relative to the current X position in FPDF; after prior cells\n    # it can become narrower than the measured line. Pin X and pass the full\n    # effective page width explicitly to keep wrapping deterministic.\n    pdf.set_x(pdf.l_margin)\n    pdf.multi_cell(pdf.epw, altura, "\n".join(linhas_saida))


def _gerar_pdf(snapshot, destino, versao_nutrilab=None):
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_title("Fechamento diário NutriLab - " + str(snapshot["data_competencia"]))
    pdf.set_author("NutriLab")
    pdf.add_page()
    pdf.set_font("Arial", "B", 16)
    pdf.cell(0, 10, _texto_pdf("NUTRILAB - FECHAMENTO DIARIO"), ln=1)
    pdf.set_font("Arial", size=10)
    data_competencia = datetime.strptime(str(snapshot["data_competencia"])[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    pdf.cell(0, 7, _texto_pdf("Data de competencia: " + data_competencia), ln=1)
    pdf.cell(0, 7, _texto_pdf("Identificador: " + str(snapshot["fechamento_id"])), ln=1)
    gerado_em = str(snapshot.get("gerado_em", ""))
    try:
        gerado_em = datetime.fromisoformat(gerado_em.replace("Z", "+00:00")).strftime("%d/%m/%Y %H:%M:%S")
    except (TypeError, ValueError):
        pass
    pdf.cell(0, 7, _texto_pdf("Gerado em: " + gerado_em), ln=1)
    pdf.cell(0, 7, _texto_pdf("Fuso: " + str(snapshot.get("fuso_horario", ""))), ln=1)
    pdf.cell(0, 7, _texto_pdf("Versao NutriLab: " + str(versao_nutrilab or "nao informada")), ln=1)
    pdf.ln(4)
    pdf.set_font("Arial", "B", 12)
    pdf.cell(0, 8, _texto_pdf("INDICE DOS DADOS CONSOLIDADOS"), ln=1)
    pdf.set_font("Arial", size=9)
    for secao, tabelas in sorted(snapshot["secoes"].items()):
        pdf.set_font("Arial", "B", 10)
        _multi_cell_segura(pdf, 6, _texto_pdf(secao.upper()))
        pdf.set_font("Arial", size=8)
        if not tabelas:
            _multi_cell_segura(pdf, 5, _texto_pdf("Sem registros nesta secao."))
        for tabela, registros in sorted(tabelas.items()):
            _multi_cell_segura(pdf, 5, _texto_pdf(f"- {tabela}: {len(registros)} registro(s)"))
        pdf.ln(1)
    pdf.ln(3)
    pdf.set_font("Arial", "B", 9)
    _multi_cell_segura(pdf, 5, _texto_pdf(
        "Integridade: o JSON contem o snapshot estruturado canonico e o XLSX "
        "reproduz integralmente os registros em fragmentos JSON. Consulte o manifesto "
        "para tamanhos e hashes SHA-256. Este pacote esta fechado localmente; "
        "nao significa que foi recebido ou arquivado pelo servidor hospitalar."
    ))
    pdf.output(str(destino))


def _gerar_auditoria_csv(snapshot, destino):
    campos = ("secao", "tabela", "indice_registro", "registro_json")
    with open(destino, "w", newline="", encoding="utf-8-sig") as arquivo:
        writer = csv.DictWriter(arquivo, fieldnames=campos, delimiter=";")
        writer.writeheader()
        for tabela, registros in sorted(snapshot["secoes"].get("auditoria", {}).items()):
            for indice, registro in enumerate(registros, 1):
                writer.writerow({"secao": "auditoria", "tabela": tabela,
                                 "indice_registro": indice, "registro_json": _json(registro)})


def exportar_pacote_fechamento(snapshot, diretorio_saida, *, versao_nutrilab=None, versao_fechamento=1):
    """Gera diretório documental e ZIP; não altera o snapshot nem o banco operacional."""
    _validar_snapshot(snapshot)
    if isinstance(versao_fechamento, bool) or not isinstance(versao_fechamento, int) or versao_fechamento < 1:
        raise ErroExportacao("Versão do fechamento inválida.")
    raiz = Path(diretorio_saida)
    raiz.mkdir(parents=True, exist_ok=True)
    nome = "NUTRILAB_" + _nome_arquivo(snapshot.get("data_competencia")) + "_" + _nome_arquivo(snapshot["fechamento_id"])
    pasta = raiz / nome
    if pasta.exists():
        raise ErroExportacao("Já existe um pacote com este identificador; a exportação não sobrescreve arquivos.")
    pasta.mkdir()
    arquivos = {
        "Relatorio_Diario.pdf": "application/pdf",
        "Dados_Completos.xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "fechamento.json": "application/json",
        "auditoria.csv": "text/csv",
    }
    try:
        (pasta / "fechamento.json").write_text(
            fechamento_diario.serializar_snapshot(snapshot), encoding="utf-8"
        )
        _gerar_xlsx(snapshot, pasta / "Dados_Completos.xlsx")
        _gerar_pdf(snapshot, pasta / "Relatorio_Diario.pdf", versao_nutrilab)
        _gerar_auditoria_csv(snapshot, pasta / "auditoria.csv")
        manifesto = {
            "schema": SCHEMA_MANIFESTO,
            "schema_version": 1,
            "fechamento_id": snapshot["fechamento_id"],
            "versao_fechamento": versao_fechamento,
            "data_competencia": snapshot["data_competencia"],
            "gerado_em": datetime.now().astimezone().isoformat(timespec="seconds"),
            "versao_nutrilab": versao_nutrilab,
            "snapshot_schema": snapshot["schema"],
            "snapshot_schema_version": snapshot["schema_version"],
            "arquivamento_remoto": snapshot.get("arquivamento_remoto", {}),
            "arquivos": {},
        }
        for arquivo, mime in arquivos.items():
            caminho = pasta / arquivo
            manifesto["arquivos"][arquivo] = {
                "mime_type": mime, "tamanho_bytes": caminho.stat().st_size,
                "sha256": _sha256(caminho),
            }
        (pasta / "manifesto.json").write_text(_json(manifesto), encoding="utf-8")
        zip_path = raiz / (nome + ".zip")
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as pacote:
            for caminho in sorted(pasta.iterdir()):
                pacote.write(caminho, arcname=f"{nome}/{caminho.name}")
        return {"diretorio": str(pasta), "arquivo_zip": str(zip_path),
                "manifesto": manifesto, "arquivos": tuple(sorted((*arquivos, "manifesto.json")))}
    except Exception:
        # Mantém o diretório de evidência para diagnóstico, sem criar ZIP incompleto.
        raise