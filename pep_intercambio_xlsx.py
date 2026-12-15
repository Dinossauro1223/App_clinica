# -*- coding: utf-8 -*-
"""Empacotamento portátil dos documentos PEP para intercâmbio XLSX.

Os registros são exportados como documentos de origem: IDs e autoria são
preservados apenas como metadados históricos e nunca como credenciais locais.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime

from mapa_intercambio_xlsx import InterchangeError, MAX_CELL_CHARS

SHEET_NAME = "_NutriLab_PEP"
FORMAT_NAME = "nutrilab.pep.documents"
FORMAT_VERSION = 1


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False, default=str)


def coletar_documentos_pep(db_path, patient_ids, data_iso):
    """Coleta evoluções assinadas, rascunhos e trilhas do dia, sem credenciais."""
    ids_validos = set()
    for value in patient_ids:
        if value in (None, ""):
            continue
        try:
            ids_validos.add(int(value))
        except (TypeError, ValueError, OverflowError):
            # Alguns módulos usam IDs textuais; o PEP legado usa chave inteira.
            # Não interrompe a exportação do mapa nem associa por nome.
            continue
    ids = sorted(ids_validos)
    try:
        data = datetime.strptime(str(data_iso)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        try:
            data = datetime.strptime(str(data_iso)[:10], "%d/%m/%Y").date()
        except (TypeError, ValueError):
            raise InterchangeError("Data do PEP inválida para exportação.") from None
    datas_busca = (data.isoformat(), data.strftime("%d/%m/%Y"))
    resultado = {"format": FORMAT_NAME, "version": FORMAT_VERSION,
                 "source_date": data.isoformat(), "patients": []}
    if not db_path or not ids:
        return resultado

    import sqlite3
    conn = None
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        tabelas = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        obrigatorias = {"Pep_Config", "Pep_Evolucoes", "Pep_Evolucao_Metadados",
                        "Pep_Evolucao_Equipe", "Pep_Rascunhos",
                        "Pep_Rascunho_Equipe", "Pep_Rascunho_Historico",
                        "Pep_Equipe"}
        if "Pep_Evolucoes" not in tabelas:
            # Instalações anteriores ao módulo PEP continuam exportáveis.
            return resultado
        faltantes = obrigatorias - tabelas
        if faltantes:
            raise InterchangeError(
                "O banco possui PEP, mas o esquema documental está incompleto. "
                "Aplique as migrações antes de exportar."
            )

        source_row = conn.execute(
            "SELECT valor FROM Pep_Config WHERE chave='interchange_source_instance_id'"
        ).fetchone()
        source_instance_id = str(source_row[0]).strip() if source_row and source_row[0] else ""
        if not source_instance_id:
            source_instance_id = uuid.uuid4().hex
            conn.execute(
                "INSERT OR IGNORE INTO Pep_Config (chave, valor) VALUES "
                "('interchange_source_instance_id', ?)", (source_instance_id,)
            )
            conn.commit()
            source_row = conn.execute(
                "SELECT valor FROM Pep_Config WHERE chave='interchange_source_instance_id'"
            ).fetchone()
            source_instance_id = str(source_row[0]).strip()
        if not source_instance_id or len(source_instance_id) > 128:
            raise InterchangeError("Identificador da instalação de origem inválido.")

        resultado["source_instance_id"] = source_instance_id
        pacientes = []
        for patient_id in ids:
            evolucoes = [dict(row) for row in conn.execute(
                f"SELECT * FROM Pep_Evolucoes WHERE id_paciente=? "
                f"AND data_evolucao IN (?, ?) ORDER BY id_evolucao",
                (patient_id, *datas_busca))]
            for evolucao in evolucoes:
                eid = evolucao["id_evolucao"]
                meta = conn.execute(
                    "SELECT id_elaborador, elaborador_nome, fechada_em, dados_json, "
                    "confirmacao_json FROM Pep_Evolucao_Metadados WHERE id_evolucao=?",
                    (eid,)).fetchone()
                evolucao["metadados_fechamento"] = dict(meta) if meta else None
                evolucao["equipe_snapshot"] = [dict(row) for row in conn.execute(
                    "SELECT id_membro, papel, nome_snapshot, crn_snapshot "
                    "FROM Pep_Evolucao_Equipe WHERE id_evolucao=? ORDER BY id_membro",
                    (eid,))]
                # IDs locais do usuário nunca são usados como identidade/autenticação.
                evolucao.pop("id_usuario", None)

            rascunhos = [dict(row) for row in conn.execute(
                f"SELECT * FROM Pep_Rascunhos WHERE id_paciente=? "
                f"AND data_evolucao IN (?, ?) ORDER BY id_rascunho",
                (patient_id, *datas_busca))]
            for rascunho in rascunhos:
                rid = rascunho["id_rascunho"]
                rascunho["equipe"] = [dict(row) for row in conn.execute(
                    "SELECT E.id_membro, E.nome, E.funcao, E.crn "
                    "FROM Pep_Rascunho_Equipe R JOIN Pep_Equipe E "
                    "ON E.id_membro=R.id_membro WHERE R.id_rascunho=? "
                    "ORDER BY E.id_membro", (rid,))]
                elaborador = conn.execute(
                    "SELECT id_membro, nome, funcao, crn FROM Pep_Equipe WHERE id_membro=?",
                    (rascunho["id_elaborador"],)).fetchone()
                rascunho["elaborador_snapshot"] = dict(elaborador) if elaborador else None
                rascunho["historico"] = [dict(row) for row in conn.execute(
                    "SELECT H.id_historico, H.id_autor, H.acao, H.snapshot_json, "
                    "H.criado_em, E.nome AS autor_nome, E.funcao AS autor_funcao, "
                    "E.crn AS autor_crn FROM Pep_Rascunho_Historico H "
                    "LEFT JOIN Pep_Equipe E ON E.id_membro=H.id_autor "
                    "WHERE H.id_rascunho=? ORDER BY H.id_historico", (rid,))]
                rascunho.pop("fechado_por", None)
            if evolucoes or rascunhos:
                pacientes.append({"source_patient_id": str(patient_id),
                                  "signed_evolutions": evolucoes,
                                  "drafts": rascunhos})
        resultado["patients"] = pacientes
        return resultado
    except InterchangeError:
        raise
    except (sqlite3.Error, OSError, TypeError, ValueError) as exc:
        raise InterchangeError("Não foi possível coletar os documentos PEP do dia.") from exc
    finally:
        if conn is not None:
            conn.close()


def anexar_documentos_pep(workbook, payload):
    """Grava o pacote PEP em aba técnica separada, oculta e fragmentada."""
    if not isinstance(payload, dict) or payload.get("format") != FORMAT_NAME:
        raise InterchangeError("Pacote PEP inválido.")
    texto = _json(payload)
    partes = [texto[i:i + MAX_CELL_CHARS]
              for i in range(0, len(texto), MAX_CELL_CHARS)] or [""]
    if SHEET_NAME in workbook.sheetnames:
        del workbook[SHEET_NAME]
    ws = workbook.create_sheet(SHEET_NAME)
    ws.sheet_state = "veryHidden"
    ws.append([FORMAT_NAME, FORMAT_VERSION, len(partes)])
    for indice, parte in enumerate(partes):
        ws.append([indice, parte])
    # Vincula a aba PEP ao manifesto principal para detectar remoção acidental.
    from mapa_intercambio_xlsx import SHEET_NAME as MAP_SHEET_NAME
    if MAP_SHEET_NAME in workbook.sheetnames:
        manifesto_ws = workbook[MAP_SHEET_NAME]
        try:
            manifesto = json.loads(manifesto_ws["A1"].value or "{}")
        except (TypeError, ValueError):
            raise InterchangeError("Manifesto principal inválido ao anexar documentos PEP.")
        total_documentos = sum(
            len(p.get("signed_evolutions") or []) + len(p.get("drafts") or [])
            for p in payload.get("patients", [])
        )
        manifesto["pep_sheet_name"] = SHEET_NAME
        manifesto["pep_document_count"] = total_documentos
        manifesto["pep_source_instance_id"] = str(payload.get("source_instance_id") or "")
        manifesto["pep_payload_sha256"] = hashlib.sha256(texto.encode("utf-8")).hexdigest()
        manifesto_ws["A1"] = _json(manifesto)
    return ws


def carregar_documentos_pep(caminho, sha256_esperado=None):
    """Lê e valida o pacote PEP, sem gravar dados no banco de destino."""
    from openpyxl import load_workbook
    try:
        wb = load_workbook(caminho, read_only=True, data_only=False, keep_links=False)
    except Exception as exc:
        raise InterchangeError("Não foi possível abrir o pacote PEP do XLSX.") from exc
    try:
        if SHEET_NAME not in wb.sheetnames:
            return {"format": FORMAT_NAME, "version": FORMAT_VERSION,
                    "source_date": None, "patients": []}
        ws = wb[SHEET_NAME]
        linhas = ws.iter_rows(values_only=True)
        cabecalho = next(linhas, None)
        if not cabecalho or tuple(cabecalho[:2]) != (FORMAT_NAME, FORMAT_VERSION):
            raise InterchangeError("Identificação do pacote PEP inválida.")
        quantidade = cabecalho[2]
        if type(quantidade) is not int or quantidade < 1 or quantidade > 100_000:
            raise InterchangeError("Contagem de fragmentos PEP inválida.")
        partes = []
        for esperado, row in enumerate(linhas):
            if esperado >= quantidade or not row or row[0] != esperado:
                raise InterchangeError("Fragmentos PEP incompletos ou fora de ordem.")
            fragmento = "" if row[1] is None else row[1]
            if not isinstance(fragmento, str) or len(fragmento) > MAX_CELL_CHARS:
                raise InterchangeError("Fragmento PEP excede o limite seguro de célula.")
            partes.append(fragmento)
        if len(partes) != quantidade:
            raise InterchangeError("Pacote PEP incompleto.")
        texto = "".join(partes)
        if sha256_esperado:
            checksum = hashlib.sha256(texto.encode("utf-8")).hexdigest()
            if checksum != str(sha256_esperado).casefold():
                raise InterchangeError("O checksum do pacote PEP não confere; o conteúdo pode ter sido alterado.")
        try:
            payload = json.loads(texto)
        except (TypeError, ValueError):
            raise InterchangeError("Conteúdo JSON do pacote PEP inválido.") from None
        if (not isinstance(payload, dict) or payload.get("format") != FORMAT_NAME
                or payload.get("version") != FORMAT_VERSION
                or not isinstance(payload.get("patients"), list)):
            raise InterchangeError("Estrutura do pacote PEP inválida.")
        return payload
    finally:
        wb.close()
