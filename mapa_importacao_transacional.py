# -*- coding: utf-8 -*-
"""Persistência segura do intercâmbio XLSX do mapa.

A gravação é deliberadamente separada da prévia. Exige decisões explícitas
para pacientes e conflitos, cria backup SQLite e grava o lote em uma transação.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path


class ImportacaoTransacionalError(ValueError):
    """Lote não pode ser importado com segurança."""


def chave_suplemento(suplemento):
    """Chave legível e estável para mapear o snapshot ao catálogo local."""
    nome = str(suplemento.get("nome") or "").strip().casefold()
    modulo = str(suplemento.get("modulo") or "").strip().casefold()
    return nome + "|" + modulo


def _agora():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _json_seguro(valor):
    return json.dumps(valor, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _colunas(conn, tabela):
    return {linha[1] for linha in conn.execute("PRAGMA table_info(" + tabela + ")")}


def _backup_sqlite(db_path, backup_dir=None):
    origem = Path(db_path)
    if not origem.is_file():
        raise ImportacaoTransacionalError("Banco de destino não encontrado.")
    pasta = Path(backup_dir) if backup_dir else origem.parent / "backups_importacao"
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / (origem.stem + "_antes_importacao_" +
                       datetime.now().strftime("%Y%m%d_%H%M%S_%f") + origem.suffix)
    # API backup do SQLite gera cópia consistente mesmo com WAL ativo.
    src = sqlite3.connect(str(origem))
    dst = sqlite3.connect(str(destino))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return str(destino)


def _fingerprint_documento_pep(source_system, source_instance_id, source_patient_id,
                                  tipo, chave_id, documento):
    source_document_id = documento.get(chave_id)
    material = {
        "source_system": source_system,
        "source_instance_id": source_instance_id,
        "source_patient_id": source_patient_id,
        "source_document_id": str(source_document_id),
        "tipo_documento": tipo,
        "conteudo": documento,
    }
    return hashlib.sha256(_json_seguro(material).encode("utf-8")).hexdigest()


def _vinculos_pep_ja_arquivados(conn, pep_documents, metadata):
    """Localiza o paciente de destino pela identidade e pelos fingerprints PEP já arquivados."""
    pacientes = (pep_documents or {}).get("patients") or []
    if not pacientes or not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Pep_Documentos_Origem'"
    ).fetchone():
        return {}
    source_system = str((metadata or {}).get("schema") or "nutrilab")
    source_instance_id = str((pep_documents or {}).get("source_instance_id") or "").strip()
    if not source_instance_id:
        return {}
    vinculados = {}
    for paciente in pacientes:
        if not isinstance(paciente, dict):
            continue
        source_patient_id = str(paciente.get("source_patient_id") or "").strip()
        if not source_patient_id:
            continue
        ids = {
            int(row[0]) for row in conn.execute(
                "SELECT DISTINCT id_paciente FROM Pep_Documentos_Origem "
                "WHERE source_system=? AND source_instance_id=? AND source_patient_id=?",
                (source_system, source_instance_id, source_patient_id),
            )
        }
        for tipo, campo, chave_id in (
            ("evolucao_assinada", "signed_evolutions", "id_evolucao"),
            ("rascunho", "drafts", "id_rascunho"),
        ):
            for documento in paciente.get(campo) or []:
                if not isinstance(documento, dict) or documento.get(chave_id) in (None, ""):
                    continue
                fingerprint = _fingerprint_documento_pep(
                    source_system, source_instance_id, source_patient_id,
                    tipo, chave_id, documento,
                )
                row = conn.execute(
                    "SELECT id_paciente FROM Pep_Documentos_Origem WHERE fingerprint=?",
                    (fingerprint,),
                ).fetchone()
                if row:
                    ids.add(int(row[0]))
        if len(ids) > 1:
            raise ImportacaoTransacionalError(
                "A instalação de origem possui documentos PEP associados a mais de um paciente local."
            )
        if ids:
            vinculados[source_patient_id] = next(iter(ids))
    return vinculados


def _persistir_documentos_pep(conn, pep_documents, mapa_pacientes,
                               pacientes_criados, metadata, operador, agora):
    """Arquiva documentos PEP de origem sem criar assinaturas ou PEP ativo local."""
    pacientes = (pep_documents or {}).get("patients") or []
    if not pacientes:
        return {"archived": 0, "already_archived": 0}
    tabela = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Pep_Documentos_Origem'"
    ).fetchone()
    if not tabela:
        raise ImportacaoTransacionalError(
            "O banco de destino não possui o arquivo histórico PEP. Aplique as migrações."
        )
    source_system = str((metadata or {}).get("schema") or "nutrilab")
    source_instance_id = str(pep_documents.get("source_instance_id") or "").strip()
    exported_at = (metadata or {}).get("exported_at")
    metadata_json = _json_seguro(metadata or {})
    if not source_instance_id or len(source_instance_id) > 128:
        raise ImportacaoTransacionalError(
            "O pacote PEP não identifica de forma válida a instalação de origem."
        )
    fingerprints_lote = set()
    total = 0
    ja_arquivados = 0
    for paciente in pacientes:
        if not isinstance(paciente, dict):
            raise ImportacaoTransacionalError("Pacote PEP contém paciente com estrutura inválida.")
        source_patient_id = str(paciente.get("source_patient_id") or "").strip()
        if not source_patient_id or source_patient_id not in mapa_pacientes:
            raise ImportacaoTransacionalError(
                "Defina explicitamente o paciente local correspondente a cada documento PEP."
            )
        decisao = mapa_pacientes[source_patient_id]
        if isinstance(decisao, dict) and decisao.get("acao") == "criar":
            id_paciente = pacientes_criados.get(source_patient_id)
        else:
            try:
                id_paciente = int(decisao)
            except (TypeError, ValueError):
                raise ImportacaoTransacionalError("Vínculo local do documento PEP inválido.") from None
        if not id_paciente or not conn.execute(
            "SELECT 1 FROM Pacientes WHERE id_paciente=?", (id_paciente,)
        ).fetchone():
            raise ImportacaoTransacionalError(
                "O paciente local do documento PEP não foi criado ou não existe."
            )
        colecoes = (
            ("evolucao_assinada", "signed_evolutions", "id_evolucao"),
            ("rascunho", "drafts", "id_rascunho"),
        )
        for tipo, campo, chave_id in colecoes:
            documentos = paciente.get(campo) or []
            if not isinstance(documentos, list):
                raise ImportacaoTransacionalError("Lista de documentos PEP inválida: " + campo)
            for documento in documentos:
                if not isinstance(documento, dict):
                    raise ImportacaoTransacionalError("Documento PEP possui estrutura inválida.")
                if "id_usuario" in documento or "fechado_por" in documento:
                    raise ImportacaoTransacionalError(
                        "O pacote PEP contém identificadores de autenticação locais indevidos."
                    )
                source_document_id = documento.get(chave_id)
                data_origem = documento.get("data_evolucao")
                if source_document_id in (None, "") or data_origem in (None, ""):
                    raise ImportacaoTransacionalError(
                        "Documento PEP sem identificador ou data de origem."
                    )
                conteudo_json = _json_seguro(documento)
                fingerprint = _fingerprint_documento_pep(
                    source_system, source_instance_id, source_patient_id,
                    tipo, chave_id, documento,
                )
                if fingerprint in fingerprints_lote:
                    raise ImportacaoTransacionalError(
                        "O próprio arquivo XLSX repete um documento PEP de origem."
                    )
                fingerprints_lote.add(fingerprint)
                existente = conn.execute(
                    "SELECT id_paciente FROM Pep_Documentos_Origem WHERE fingerprint=?",
                    (fingerprint,),
                ).fetchone()
                if existente:
                    if int(existente["id_paciente"]) != int(id_paciente):
                        raise ImportacaoTransacionalError(
                            "Documento PEP já arquivado para outro paciente local. "
                            "A reatribuição do documento de origem não é permitida."
                        )
                    ja_arquivados += 1
                    continue
                conn.execute(
                    "INSERT INTO Pep_Documentos_Origem "
                    "(id_paciente, source_system, source_instance_id, source_patient_id, source_document_id, "
                    "tipo_documento, data_origem, source_exported_at, importado_em, "
                    "importado_por, fingerprint, conteudo_json, metadados_origem_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (id_paciente, source_system, source_instance_id, source_patient_id,
                     str(source_document_id), tipo, str(data_origem), exported_at, agora,
                     str(operador).strip(), fingerprint, conteudo_json, metadata_json),
                )
                total += 1
    return {"archived": total, "already_archived": ja_arquivados}


def _validar_previa(conn, previa, mapa_pacientes, mapa_suplementos):
    if not isinstance(previa, dict) or not previa.get("ready"):
        raise ImportacaoTransacionalError("A prévia contém pendências. Resolva todos os mapeamentos.")
    pep_documents = previa.get("pep_documents") or {}
    if not isinstance(pep_documents, dict) or not isinstance(pep_documents.get("patients", []), list):
        raise ImportacaoTransacionalError("Pacote de documentos PEP inválido.")
    for paciente_pep in pep_documents.get("patients", []):
        if not isinstance(paciente_pep, dict):
            raise ImportacaoTransacionalError("Paciente do pacote PEP possui estrutura inválida.")
        origem = str(paciente_pep.get("source_patient_id") or "").strip()
        if not origem or origem not in mapa_pacientes:
            raise ImportacaoTransacionalError(
                "Defina explicitamente o vínculo local de cada paciente com documentos PEP."
            )
    if previa.get("writes_performed") != 0:
        raise ImportacaoTransacionalError("A prévia não está em estado válido para gravação.")
    itens = previa.get("items")
    if not isinstance(itens, list) or not itens:
        raise ImportacaoTransacionalError("A prévia não contém registros para importar.")
    if not isinstance(mapa_pacientes, dict) or not isinstance(mapa_suplementos, dict):
        raise ImportacaoTransacionalError("Mapeamentos de pacientes e suplementos são obrigatórios.")
    leitos_validos = {str(r[0]): str(r[1]) for r in conn.execute(
        "SELECT id_leito, id_setor FROM Mapa_Leitos")}
    data_lote = previa.get("target_date")
    try:
        datetime.strptime(str(data_lote), "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ImportacaoTransacionalError("Data de destino inválida.") from None
    for item in itens:
        if not isinstance(item, dict):
            raise ImportacaoTransacionalError("Item da prévia possui estrutura inválida.")
        if item.get("target_date") != data_lote:
            raise ImportacaoTransacionalError("Os registros não pertencem à mesma data de destino.")
        if item.get("record") is None:
            continue
        leito = item.get("target_bed_id")
        if leito in (None, "") or str(leito) not in leitos_validos:
            raise ImportacaoTransacionalError("Leito de destino inexistente.")
        if str(leitos_validos[str(leito)]) != str(item.get("target_sector_id")):
            raise ImportacaoTransacionalError("O leito de destino não pertence ao setor mapeado.")
        registro = item["record"]
        if not isinstance(registro, dict) or not registro.get("nome_paciente"):
            raise ImportacaoTransacionalError("Registro sem nome de paciente.")
        origem_paciente = registro.get("source_patient_id")
        if origem_paciente not in (None, ""):
            chave_paciente = str(origem_paciente)
            if chave_paciente not in mapa_pacientes:
                raise ImportacaoTransacionalError(
                    "Defina se cada paciente de origem será associado a um paciente local ou criado."
                )
            decisao = mapa_pacientes[chave_paciente]
            if isinstance(decisao, dict):
                if decisao != {"acao": "criar"}:
                    raise ImportacaoTransacionalError("Decisão de criação de paciente inválida.")
            else:
                try:
                    id_local = int(decisao)
                except (TypeError, ValueError):
                    raise ImportacaoTransacionalError("Vínculo de paciente local inválido.") from None
                if not conn.execute(
                    "SELECT 1 FROM Pacientes WHERE id_paciente=?", (id_local,)
                ).fetchone():
                    raise ImportacaoTransacionalError("Paciente local selecionado não existe.")
        suplementos = registro.get("suplementos") or []
        if not isinstance(suplementos, list):
            raise ImportacaoTransacionalError("Lista de suplementos possui estrutura inválida.")
        for suplemento in suplementos:
            if not isinstance(suplemento, dict):
                raise ImportacaoTransacionalError("Suplemento possui estrutura inválida.")
            chave = chave_suplemento(suplemento)
            if chave not in mapa_suplementos:
                raise ImportacaoTransacionalError(
                    "Defina o vínculo local ou a preservação sem vínculo para o suplemento: "
                    + str(suplemento.get("nome") or "(sem nome)")
                )
            destino_sup = mapa_suplementos[chave]
            if destino_sup not in (None, ""):
                try:
                    id_suplemento = int(destino_sup)
                except (TypeError, ValueError):
                    raise ImportacaoTransacionalError("Vínculo de suplemento local inválido.") from None
                existe = conn.execute(
                    "SELECT 1 FROM Mapa_Suplementos WHERE id_suplemento=?", (id_suplemento,)
                ).fetchone()
                if not existe:
                    raise ImportacaoTransacionalError("Suplemento de destino inexistente.")
    pep_pacientes = pep_documents.get("patients") or []
    pep_com_documentos = any(
        (p.get("signed_evolutions") or p.get("drafts"))
        for p in pep_pacientes if isinstance(p, dict)
    )
    if pep_com_documentos:
        source_instance_id = str(pep_documents.get("source_instance_id") or "").strip()
        if not source_instance_id or len(source_instance_id) > 128:
            raise ImportacaoTransacionalError(
                "O pacote PEP não identifica de forma válida a instalação de origem."
            )
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Pep_Documentos_Origem'"
        ).fetchone():
            raise ImportacaoTransacionalError(
                "O banco de destino não possui o arquivo histórico PEP. Aplique as migrações."
            )
        ids_pacientes_no_mapa = {
            str((item.get("record") or {}).get("source_patient_id"))
            for item in itens if item.get("record") is not None
            and (item.get("record") or {}).get("source_patient_id") not in (None, "")
        }
        for paciente_pep in pep_pacientes:
            if not isinstance(paciente_pep, dict):
                raise ImportacaoTransacionalError("Paciente do pacote PEP possui estrutura inválida.")
            origem = str(paciente_pep.get("source_patient_id") or "").strip()
            if not origem or origem not in mapa_pacientes:
                raise ImportacaoTransacionalError(
                    "Defina explicitamente o vínculo local de cada paciente com documentos PEP."
                )
            decisao = mapa_pacientes[origem]
            if isinstance(decisao, dict):
                if decisao != {"acao": "criar"} or origem not in ids_pacientes_no_mapa:
                    raise ImportacaoTransacionalError(
                        "Paciente PEP marcado para criação precisa estar vinculado a um registro do mapa."
                    )
            else:
                try:
                    id_local = int(decisao)
                except (TypeError, ValueError):
                    raise ImportacaoTransacionalError("Vínculo local do documento PEP inválido.") from None
                if not conn.execute(
                    "SELECT 1 FROM Pacientes WHERE id_paciente=?", (id_local,)
                ).fetchone():
                    raise ImportacaoTransacionalError("Paciente local do documento PEP não existe.")
            for campo, chave_id in (("signed_evolutions", "id_evolucao"), ("drafts", "id_rascunho")):
                documentos = paciente_pep.get(campo) or []
                if not isinstance(documentos, list):
                    raise ImportacaoTransacionalError("Lista de documentos PEP inválida: " + campo)
                for documento in documentos:
                    if not isinstance(documento, dict):
                        raise ImportacaoTransacionalError("Documento PEP possui estrutura inválida.")
                    if "id_usuario" in documento or "fechado_por" in documento:
                        raise ImportacaoTransacionalError(
                            "O pacote PEP contém identificadores de autenticação locais indevidos."
                        )
                    if documento.get(chave_id) in (None, "") or documento.get("data_evolucao") in (None, ""):
                        raise ImportacaoTransacionalError(
                            "Documento PEP sem identificador ou data de origem."
                        )
                    if documento.get("id_paciente") not in (None, "") and str(
                        documento["id_paciente"]
                    ) != origem:
                        raise ImportacaoTransacionalError(
                            "O paciente interno do documento PEP diverge do vínculo de origem."
                        )
                    data_pep = str(documento.get("data_evolucao"))[:10]
                    try:
                        datetime.strptime(data_pep, "%Y-%m-%d")
                    except ValueError:
                        try:
                            datetime.strptime(data_pep, "%d/%m/%Y")
                        except ValueError:
                            raise ImportacaoTransacionalError(
                                "Data de origem inválida em documento PEP."
                            ) from None
    return itens


def importar_previa_transacional(
    db_path, previa, mapa_pacientes, mapa_suplementos, operador,
    backup_dir=None, politica_conflito="abortar",
):
    """Importa todo o lote ou nada.

    mapa_pacientes: {id_origem: id_local} ou {id_origem: {"acao":"criar"}}.
    mapa_suplementos: {chave_suplemento: id_local ou None}; None preserva snapshot.
    Conflitos data/leito são sempre abortados nesta primeira versão.
    """
    if politica_conflito != "abortar":
        raise ImportacaoTransacionalError(
            "Nesta versão, conflitos são abortados; sobrescrita não está habilitada."
        )
    if not str(operador or "").strip():
        raise ImportacaoTransacionalError("Identifique o operador responsável pela importação.")
    from mapa_db import conectar, _CAMPOS_REG

    conn = conectar(db_path)
    backup = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        itens = _validar_previa(conn, previa, mapa_pacientes, mapa_suplementos)
        # Conflitos são verificados para o lote inteiro antes de qualquer escrita.
        chaves = set()
        for item in itens:
            if item.get("record") is None:
                continue
            chave = (str(item["target_date"]), str(item["target_bed_id"]))
            if chave in chaves:
                raise ImportacaoTransacionalError("O próprio arquivo contém destino repetido.")
            chaves.add(chave)
            if conn.execute(
                "SELECT 1 FROM Mapa_Registros WHERE data=? AND id_leito=?", chave
            ).fetchone():
                raise ImportacaoTransacionalError(
                    "Já existe registro na data e leito de destino "
                    + chave[0] + " / " + chave[1] + ". Nenhum dado foi alterado."
                )
        # A auditoria idempotente também impede reimportar o mesmo lote.
        conn.execute("""CREATE TABLE IF NOT EXISTS Mapa_Importacoes_XLSX (
            id_importacao INTEGER PRIMARY KEY AUTOINCREMENT,
            fingerprint TEXT NOT NULL UNIQUE, origem TEXT, data_destino TEXT NOT NULL,
            operador TEXT NOT NULL, importado_em TEXT NOT NULL, backup_path TEXT NOT NULL,
            resumo_json TEXT NOT NULL
        )""")
        material = {
            "metadata": previa.get("metadata") or {},
            "target_date": previa.get("target_date"),
            "mapa_pacientes": mapa_pacientes,
            "mapa_suplementos": mapa_suplementos,
            "pep_documents": previa.get("pep_documents") or {},
            "items": [{
                "source_record_id": i.get("source_record_id"),
                "target_sector_id": i.get("target_sector_id"),
                "target_bed_id": i.get("target_bed_id"),
                "target_date": i.get("target_date"),
                "record": i.get("record"),
            } for i in itens],
        }
        fingerprint = hashlib.sha256(_json_seguro(material).encode("utf-8")).hexdigest()
        if conn.execute(
            "SELECT 1 FROM Mapa_Importacoes_XLSX WHERE fingerprint=?", (fingerprint,)
        ).fetchone():
            raise ImportacaoTransacionalError("Este lote já foi importado anteriormente.")
        # Mantém o bloqueio de escrita adquirido por BEGIN IMMEDIATE durante o
        # backup e a importação. Assim, outro processo não altera o banco entre
        # a validação dos conflitos e a gravação efetiva.
        backup = _backup_sqlite(db_path, backup_dir)
        criados_pacientes = {}
        vinculados_pep = _vinculos_pep_ja_arquivados(
            conn, previa.get("pep_documents") or {}, previa.get("metadata") or {},
        )
        ids_registros = []
        agora = _agora()
        colunas_reg = _colunas(conn, "Mapa_Registros")
        colunas_sup = _colunas(conn, "Mapa_Registro_Suplementos")
        for item in itens:
            registro = item.get("record")
            if registro is None:
                continue
            origem_paciente = registro.get("source_patient_id")
            id_paciente = None
            if origem_paciente not in (None, ""):
                decisao = mapa_pacientes[str(origem_paciente)]
                if isinstance(decisao, dict) and decisao.get("acao") == "criar":
                    if str(origem_paciente) not in criados_pacientes:
                        # Reexportações reutilizam o vínculo resolvido pela identidade de origem
                        # e pelos fingerprints exatos dos documentos já arquivados.
                        # Nunca associamos automaticamente por nome.
                        vinculado = vinculados_pep.get(str(origem_paciente))
                        if vinculado:
                            criados_pacientes[str(origem_paciente)] = vinculado
                        else:
                            cur = conn.execute(
                                "INSERT INTO Pacientes (nome, data_nascimento, sexo) VALUES (?, ?, ?)",
                                (registro.get("nome_paciente"), registro.get("data_nascimento"), registro.get("sexo")),
                            )
                            criados_pacientes[str(origem_paciente)] = cur.lastrowid
                    id_paciente = criados_pacientes[str(origem_paciente)]
                else:
                    id_paciente = int(decisao)
            dados = {k: v for k, v in registro.items()
                     if k in _CAMPOS_REG and k in colunas_reg}
            dados["id_paciente"] = id_paciente
            dados["data"] = item["target_date"]
            dados["id_leito"] = item["target_bed_id"]
            dados["criado_em"] = agora
            dados["atualizado_em"] = agora
            campos = list(dados)
            cur = conn.execute(
                "INSERT INTO Mapa_Registros (" + ", ".join(campos) + ") VALUES (" +
                ", ".join("?" for _ in campos) + ")",
                [dados[c] for c in campos],
            )
            id_registro = cur.lastrowid
            ids_registros.append(id_registro)
            for suplemento in registro.get("suplementos") or []:
                # Os campos relacionais do banco são *_json; os aliases
                # refeicoes/preparacoes do XLSX precisam ser convertidos antes
                # do filtro de colunas, pois não existem como colunas SQLite.
                linha = {k: v for k, v in suplemento.items() if k in colunas_sup}
                for origem, destino in (
                    ("refeicoes", "refeicoes_json"),
                    ("preparacoes", "preparacoes_json"),
                ):
                    if origem in suplemento:
                        valor = suplemento[origem]
                        linha[destino] = (
                            _json_seguro(valor) if isinstance(valor, (list, dict))
                            else str(valor) if valor is not None else "[]"
                        )
                linha["id_registro"] = id_registro
                destino_suplemento = mapa_suplementos[chave_suplemento(suplemento)]
                linha["id_suplemento"] = (
                    int(destino_suplemento) if destino_suplemento not in (None, "") else None
                )
                linha.pop("id", None)
                campos_sup = list(linha)
                conn.execute(
                    "INSERT INTO Mapa_Registro_Suplementos (" + ", ".join(campos_sup) +
                    ") VALUES (" + ", ".join("?" for _ in campos_sup) + ")",
                    [linha[c] for c in campos_sup],
                )
            evolucao = registro.get("evolucao_json")
            if evolucao not in (None, ""):
                objeto = json.loads(evolucao) if isinstance(evolucao, str) else evolucao
                if not isinstance(objeto, dict):
                    raise ImportacaoTransacionalError("Estrutura da evolução nutricional inválida.")
                conn.execute(
                    "INSERT INTO Mapa_Evolucao_Dados "
                    "(id_registro, dados_json, criado_em, atualizado_em) VALUES (?, ?, ?, ?)",
                    (id_registro, _json_seguro(objeto), agora, agora),
                )
        resumo_documentos_pep = _persistir_documentos_pep(
            conn, previa.get("pep_documents") or {}, mapa_pacientes,
            criados_pacientes, previa.get("metadata") or {}, operador, agora,
        )
        # Verifica violações referenciais produzidas pelas linhas deste lote.
        # O PRAGMA examina o banco inteiro, então filtramos pelos IDs recém-criados
        # para não bloquear a importação por inconsistências legadas não relacionadas.
        ids_novos = {int(valor) for valor in ids_registros}
        violacoes_novas = []
        for violacao in conn.execute("PRAGMA foreign_key_check"):
            tabela, rowid = violacao[0], violacao[1]
            if (tabela in {"Mapa_Registros", "Mapa_Evolucao_Dados"}
                    and rowid is not None and int(rowid) in ids_novos):
                violacoes_novas.append(violacao)
        if violacoes_novas:
            raise ImportacaoTransacionalError(
                "A importação produziria violações de integridade referencial. "
                "Nenhum dado foi confirmado."
            )

        resumo = {
            "records_imported": len(ids_registros),
            "patients_created": len(criados_pacientes),
            "supplement_snapshots": sum(len(i["record"].get("suplementos") or [])
                                        for i in itens if i.get("record") is not None),
            "pep_documents_archived": resumo_documentos_pep["archived"],
            "pep_documents_already_archived": resumo_documentos_pep["already_archived"],
        }
        conn.execute(
            "INSERT INTO Mapa_Importacoes_XLSX "
            "(fingerprint, origem, data_destino, operador, importado_em, backup_path, resumo_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (fingerprint, str((previa.get("metadata") or {}).get("source_sector_name") or ""),
             str(previa["target_date"]), str(operador).strip(), agora, backup, _json_seguro(resumo)),
        )
        conn.commit()
        return {"success": True, "backup_path": backup, "record_ids": ids_registros,
                "summary": resumo, "fingerprint": fingerprint}
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        if backup and os.path.exists(backup):
            # Backup é mantido mesmo após rollback para investigação/auditoria.
            pass
        raise
    finally:
        conn.close()
