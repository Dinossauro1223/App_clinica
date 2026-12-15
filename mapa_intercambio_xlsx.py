# -*- coding: utf-8 -*-
"""Contrato versionado de intercâmbio XLSX do mapa NutriLab.

A aba técnica é um payload portátil, não uma cópia do banco SQLite. IDs locais
são preservados apenas como identificadores de origem e nunca são tratados como
IDs equivalentes no banco de destino.
"""
from __future__ import annotations

import json
import re
import zipfile
from datetime import date, datetime
from pathlib import Path

SCHEMA_NAME = "nutrilab.mapa.interchange"
SCHEMA_VERSION = 2
LEGACY_SCHEMA_VERSION = 1
MAX_CELL_CHARS = 32_000
MAX_PAYLOAD_ROWS = 1_000_000
SHEET_NAME = "_NutriLab_Intercambio"
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_RECORDS = 100_000
MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_ZIP_ENTRIES = 20_000
LEGACY_HEADERS = (
    "source_sector_id", "source_sector_name", "source_bed_id",
    "source_record_id", "source_date", "bed_json", "record_json",
)
HEADERS = (
    "source_item_index", "source_sector_id", "source_sector_name",
    "source_bed_id", "source_record_id", "source_date",
    "payload_part_index", "payload_part_count", "bed_json_part", "record_json_part",
)


class InterchangeError(ValueError):
    """Arquivo XLSX incompatível ou inseguro para importação."""


def _json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (set, tuple)):
        return list(value)
    if hasattr(value, "item"):
        return value.item()
    raise TypeError("Valor não serializável no intercâmbio XLSX: " + type(value).__name__)


def _json_dumps(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        default=_json_default, allow_nan=False,
    )


def _valid_date(value):
    texto = str(value) if value is not None else ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", texto):
        raise InterchangeError("Data deve estar no formato AAAA-MM-DD.")
    try:
        date.fromisoformat(texto)
    except (TypeError, ValueError):
        raise InterchangeError("Data deve estar no formato AAAA-MM-DD.") from None
    return texto


def _text_id(value):
    return "" if value is None else str(value)


def _fragmentar_json(texto):
    """Divide texto sem cortar caracteres Unicode; cada célula fica abaixo do limite Excel."""
    if len(texto) <= MAX_CELL_CHARS:
        return [texto]
    return [texto[i:i + MAX_CELL_CHARS] for i in range(0, len(texto), MAX_CELL_CHARS)]


def anexar_payload_portatil(workbook, linhas_mapa, data_iso, setor_nome):
    """Anexa payload integral em fragmentos, sem exceder o limite de célula do Excel."""
    data_iso = _valid_date(data_iso)
    if len(linhas_mapa) > MAX_RECORDS:
        raise InterchangeError("A exportação excede o limite de registros do intercâmbio.")
    if SHEET_NAME in workbook.sheetnames:
        del workbook[SHEET_NAME]
    ws = workbook.create_sheet(SHEET_NAME)
    ws.sheet_state = "veryHidden"
    metadata = {
        "schema": SCHEMA_NAME,
        "schema_version": SCHEMA_VERSION,
        "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_date": data_iso,
        "source_sector_name": str(setor_nome or ""),
        "record_count": len(linhas_mapa),
        "id_semantics": "source_only",
        "payload_encoding": "json_chunks_v1",
    }
    ws.append([_json_dumps(metadata)])
    ws.append(list(HEADERS))
    total_rows = 0
    for indice, item in enumerate(linhas_mapa):
        leito = item.get("leito") or {}
        registro = item.get("registro")
        bed_parts = _fragmentar_json(_json_dumps(leito))
        record_parts = _fragmentar_json(_json_dumps(registro) if registro is not None else "")
        quantidade = max(len(bed_parts), len(record_parts))
        total_rows += quantidade
        if total_rows > MAX_PAYLOAD_ROWS:
            raise InterchangeError("O payload excede o limite de linhas técnicas do Excel.")
        valores_base = [
            indice, _text_id(leito.get("id_setor")),
            str(leito.get("setor") or setor_nome or ""),
            _text_id(leito.get("id_leito")),
            _text_id((registro or {}).get("id_registro")), data_iso,
        ]
        for parte in range(quantidade):
            ws.append(valores_base + [
                parte, quantidade,
                bed_parts[parte] if parte < len(bed_parts) else "",
                record_parts[parte] if parte < len(record_parts) else "",
            ])
    metadata["payload_row_count"] = total_rows
    ws["A1"] = _json_dumps(metadata)
    return ws

def _validar_container(path):
    arquivo = Path(path)
    if arquivo.suffix.lower() != ".xlsx":
        raise InterchangeError("Use um arquivo .xlsx. Arquivos .xlsm e formatos antigos não são aceitos.")
    try:
        tamanho = arquivo.stat().st_size
    except OSError as exc:
        raise InterchangeError("Não foi possível acessar o arquivo XLSX.") from exc
    if tamanho <= 0 or tamanho > MAX_FILE_BYTES:
        raise InterchangeError("O arquivo está vazio ou excede o limite de 50 MB.")
    try:
        with zipfile.ZipFile(arquivo) as pacote:
            infos = pacote.infolist()
            nomes = [info.filename for info in infos]
            nomes_normalizados = [nome.casefold() for nome in nomes]
            if len(nomes_normalizados) != len(set(nomes_normalizados)):
                raise InterchangeError("O arquivo contém componentes ZIP duplicados.")
            obrigatorios = {"[content_types].xml", "xl/workbook.xml"}
            if not obrigatorios.issubset(set(nomes_normalizados)):
                raise InterchangeError("O pacote não contém a estrutura mínima de um XLSX.")
            if len(infos) > MAX_ZIP_ENTRIES:
                raise InterchangeError("O arquivo contém componentes ZIP em excesso.")
            if any(info.flag_bits & 0x1 for info in infos):
                raise InterchangeError("Componentes ZIP criptografados não são aceitos.")
            if any(n.lower().startswith("xl/externallinks/") for n in nomes):
                raise InterchangeError("Planilhas com vínculos externos não são aceitas.")
            if any(n.lower().endswith("vbaproject.bin") for n in nomes):
                raise InterchangeError("Macros não são aceitas.")
            # Aplicar limites usando apenas o diretório central antes de descompactar
            # qualquer componente. testzip() lê todos os membros e, portanto, só
            # pode ser chamado depois destas verificações preventivas.
            total = sum(info.file_size for info in infos)
            if total > MAX_UNCOMPRESSED_BYTES:
                raise InterchangeError("O conteúdo descompactado excede o limite permitido.")
            if any(info.file_size > 0 and info.file_size / max(info.compress_size, 1) > 1000
                   for info in infos):
                raise InterchangeError("O arquivo possui compactação suspeita.")
            membro_corrompido = pacote.testzip()
            if membro_corrompido is not None:
                raise InterchangeError("O arquivo contém componente ZIP corrompido.")
    except (OSError, zipfile.BadZipFile) as exc:
        raise InterchangeError("O arquivo não é um XLSX válido.") from exc


def _validar_linha_payload(setor_id, setor_nome, leito_id, registro_id,
                           data_origem, leito, registro, metadata, numero):
    if not isinstance(leito, dict) or (registro is not None and not isinstance(registro, dict)):
        raise InterchangeError("Estrutura de registro inválida na linha " + str(numero) + ".")
    if _valid_date(data_origem) != metadata["source_date"]:
        raise InterchangeError("Data de origem divergente do manifesto na linha " + str(numero) + ".")
    if _text_id(setor_id) != _text_id(leito.get("id_setor")):
        raise InterchangeError("Setor de origem divergente do conteúdo do leito na linha " + str(numero) + ".")
    if _text_id(leito_id) != _text_id(leito.get("id_leito")):
        raise InterchangeError("Leito de origem divergente do conteúdo JSON na linha " + str(numero) + ".")
    if _text_id(registro_id) != _text_id((registro or {}).get("id_registro")):
        raise InterchangeError("Registro de origem divergente do conteúdo JSON na linha " + str(numero) + ".")
    return {
        "source_sector_id": _text_id(setor_id),
        "source_sector_name": str(setor_nome or ""),
        "source_bed_id": _text_id(leito_id),
        "source_record_id": _text_id(registro_id),
        "source_date": _valid_date(data_origem),
        "bed": leito,
        "record": registro,
    }


def carregar_payload_portatil(caminho):
    """Lê e valida o contrato técnico; não grava nem altera qualquer banco."""
    _validar_container(caminho)
    from openpyxl import load_workbook

    try:
        wb = load_workbook(caminho, read_only=True, data_only=False, keep_links=False)
    except Exception as exc:
        raise InterchangeError("Não foi possível abrir a planilha.") from exc
    try:
        if SHEET_NAME not in wb.sheetnames:
            raise InterchangeError(
                "Esta planilha não contém dados portáteis NutriLab. "
                "Reimporte apenas XLSX exportado por uma versão compatível do programa."
            )
        ws = wb[SHEET_NAME]
        linhas = ws.iter_rows(values_only=True)
        primeira = next(linhas, None)
        try:
            metadata = json.loads(primeira[0]) if primeira and primeira[0] else None
        except (TypeError, ValueError, IndexError):
            metadata = None
        if not isinstance(metadata, dict) or metadata.get("schema") != SCHEMA_NAME:
            raise InterchangeError("Identificação do formato NutriLab ausente ou inválida.")
        versao = metadata.get("schema_version")
        if versao not in (LEGACY_SCHEMA_VERSION, SCHEMA_VERSION):
            raise InterchangeError("Versão de intercâmbio não suportada: " + str(versao))
        _valid_date(metadata.get("source_date"))
        quantidade_manifesto = metadata.get("record_count")
        if (type(quantidade_manifesto) is not int
                or quantidade_manifesto < 0 or quantidade_manifesto > MAX_RECORDS):
            raise InterchangeError("Contagem de registros inválida no manifesto.")
        if metadata.get("id_semantics") != "source_only":
            raise InterchangeError("Semântica dos identificadores de origem inválida.")
        cabecalho = next(linhas, None)
        esperado = LEGACY_HEADERS if versao == LEGACY_SCHEMA_VERSION else HEADERS
        if tuple(cabecalho or ()) != esperado:
            raise InterchangeError("Estrutura da área técnica inválida.")
        registros = []
        if versao == LEGACY_SCHEMA_VERSION:
            for numero, row in enumerate(linhas, start=3):
                if not row or not any(value is not None for value in row):
                    continue
                if numero > MAX_RECORDS + 2 or len(row) < len(LEGACY_HEADERS):
                    raise InterchangeError("Registro incompleto ou limite excedido na linha " + str(numero) + ".")
                try:
                    leito = json.loads(row[5]) if row[5] else {}
                    registro = json.loads(row[6]) if row[6] else None
                except (TypeError, ValueError):
                    raise InterchangeError("JSON inválido na linha " + str(numero) + ".") from None
                registros.append(_validar_linha_payload(row[0], row[1], row[2], row[3],
                    row[4], leito, registro, metadata, numero))
        else:
            item_atual = None
            partes_bed, partes_record = [], []
            esperado_parte = 0
            quantidade_partes = None
            base = None
            total_linhas = 0

            def finalizar_item():
                if item_atual is None:
                    return
                if esperado_parte != quantidade_partes:
                    raise InterchangeError("Fragmentos incompletos no item " + str(item_atual) + ".")
                try:
                    leito = json.loads("".join(partes_bed))
                    texto_registro = "".join(partes_record)
                    registro = json.loads(texto_registro) if texto_registro else None
                except (TypeError, ValueError):
                    raise InterchangeError("JSON fragmentado inválido no item " + str(item_atual) + ".") from None
                registros.append(_validar_linha_payload(base[1], base[2], base[3],
                    base[4], base[5], leito, registro, metadata, item_atual + 3))

            for numero, row in enumerate(linhas, start=3):
                if not row or not any(value is not None for value in row):
                    continue
                total_linhas += 1
                if total_linhas > MAX_PAYLOAD_ROWS or len(row) < len(HEADERS):
                    raise InterchangeError("Limite de linhas ou fragmento incompleto na linha " + str(numero) + ".")
                indice, setor_id, setor_nome, leito_id, registro_id, data_origem, parte, total = row[:8]
                if type(indice) is not int or indice < 0 or indice >= quantidade_manifesto:
                    raise InterchangeError("Índice de item inválido na linha " + str(numero) + ".")
                if (type(parte) is not int or type(total) is not int
                        or total < 1 or total > MAX_PAYLOAD_ROWS
                        or parte < 0 or parte >= total):
                    raise InterchangeError("Índice ou contagem de fragmentos inválida na linha " + str(numero) + ".")
                # O Excel armazena strings vazias como células em branco; openpyxl
                # as devolve como None. Normalizar antes da recomposição preserva
                # o fragmento vazio sem confundi-lo com uma estrutura ausente.
                bed_chunk = "" if row[8] is None else row[8]
                record_chunk = "" if row[9] is None else row[9]
                if not isinstance(bed_chunk, str) or not isinstance(record_chunk, str):
                    raise InterchangeError("Fragmento JSON deve ser texto na linha " + str(numero) + ".")
                if len(bed_chunk) > MAX_CELL_CHARS or len(record_chunk) > MAX_CELL_CHARS:
                    raise InterchangeError("Fragmento excede o limite seguro de célula na linha " + str(numero) + ".")
                if indice != item_atual:
                    finalizar_item()
                    if indice != len(registros):
                        raise InterchangeError("Sequência de itens fragmentados inválida.")
                    item_atual = indice
                    esperado_parte = 0
                    quantidade_partes = total
                    base = row
                    partes_bed, partes_record = [], []
                if total != quantidade_partes or tuple(row[1:6]) != tuple(base[1:6]):
                    raise InterchangeError("Metadados divergentes entre fragmentos do mesmo item.")
                if parte != esperado_parte:
                    raise InterchangeError("Fragmentos fora de ordem ou duplicados na linha " + str(numero) + ".")
                partes_bed.append(bed_chunk)
                partes_record.append(record_chunk)
                esperado_parte += 1
            finalizar_item()
            if metadata.get("payload_row_count") != total_linhas:
                raise InterchangeError("A contagem de fragmentos não corresponde ao manifesto.")
        if metadata.get("record_count") != len(registros):
            raise InterchangeError("A contagem de registros não corresponde ao manifesto interno.")
        from pep_intercambio_xlsx import (
            SHEET_NAME as PEP_SHEET_NAME, carregar_documentos_pep,
        )
        if metadata.get("pep_sheet_name") and PEP_SHEET_NAME not in wb.sheetnames:
            raise InterchangeError("A aba de documentos PEP indicada no manifesto está ausente.")
        pep_documents = carregar_documentos_pep(
            caminho, sha256_esperado=metadata.get("pep_payload_sha256")
        )
        quantidade_pep = sum(
            len(p.get("signed_evolutions") or []) + len(p.get("drafts") or [])
            for p in pep_documents.get("patients", [])
        )
        if metadata.get("pep_document_count", 0) != quantidade_pep:
            raise InterchangeError("A contagem de documentos PEP não corresponde ao manifesto.")
        source_instance_manifest = metadata.get("pep_source_instance_id")
        source_instance_payload = pep_documents.get("source_instance_id")
        if quantidade_pep and not source_instance_payload:
            raise InterchangeError("O pacote PEP não identifica a instalação de origem.")
        if source_instance_manifest and source_instance_manifest != source_instance_payload:
            raise InterchangeError("A identidade da instalação de origem diverge do manifesto.")
        return {"metadata": metadata, "records": registros,
                "pep_documents": pep_documents}
    finally:
        wb.close()


def gerar_previa_importacao(
    caminho, data_destino, mapa_setores=None, mapa_categorias=None, mapa_leitos=None
):
    """Gera prévia sem gravar; exige mapeamento explícito de setor e leito.

    Chaves de mapa_leitos são IDs de leito de origem (como texto). IDs locais
    de paciente, registro, leito e suplemento nunca são reaproveitados.
    """
    payload = carregar_payload_portatil(caminho)
    destino = _valid_date(data_destino)
    mapa_setores = {str(k): v for k, v in (mapa_setores or {}).items()}
    mapa_categorias = {str(k): v for k, v in (mapa_categorias or {}).items()}
    mapa_leitos = {str(k): v for k, v in (mapa_leitos or {}).items()}
    setores = {}
    categorias = {}
    leitos = {}
    pacientes = {}
    itens = []
    pendencias = []
    pep_documents = payload.get("pep_documents") or {}
    pep_pacientes = pep_documents.get("patients") or []
    if not isinstance(pep_pacientes, list):
        raise InterchangeError("Lista de pacientes do pacote PEP inválida.")
    for paciente_pep in pep_pacientes:
        if not isinstance(paciente_pep, dict):
            raise InterchangeError("Paciente do pacote PEP possui estrutura inválida.")
        origem_id = str(paciente_pep.get("source_patient_id") or "").strip()
        if not origem_id:
            raise InterchangeError("Documento PEP sem identificador de paciente de origem.")
        documentos = (paciente_pep.get("signed_evolutions") or []) + (paciente_pep.get("drafts") or [])
        nome = next((str(d.get("paciente_nome") or "").strip()
                     for d in documentos if isinstance(d, dict) and d.get("paciente_nome")), "")
        pacientes.setdefault(origem_id, {
            "source_id": origem_id, "name": nome, "sex": None,
        })
    for origem in payload["records"]:
        setor_id = origem["source_sector_id"]
        setor_nome = origem["source_sector_name"]
        leito_origem = origem["bed"] or {}
        setor_destino = mapa_setores.get(setor_id)
        leito_id_origem = origem["source_bed_id"]
        setor_chave = (setor_id, setor_nome)
        setores.setdefault(setor_id, setor_nome)
        leitos.setdefault(leito_id_origem, {
            "source_id": leito_id_origem,
            "source_code": str(leito_origem.get("codigo") or ""),
            "source_sector_id": setor_id,
            "source_sector_name": setor_nome,
            "target_id": mapa_leitos.get(leito_id_origem),
            "target_sector_id": setor_destino,
        })
        if setor_destino in (None, ""):
            pendencias.append(
                "Mapear setor de origem: " + (setor_nome or setor_id or "(não identificado)")
            )
        leito_destino = mapa_leitos.get(leito_id_origem)
        if leito_destino in (None, ""):
            pendencias.append(
                "Mapear leito "
                + str(leito_origem.get("codigo") or leito_id_origem or "(não identificado)")
                + " de origem"
            )
        registro = origem["record"] or {}
        for campo in ("categoria", "modulo"):
            valor = registro.get(campo)
            if valor:
                categorias.setdefault(str(valor), str(valor))
        registro_destino = dict(registro)
        registro_destino["data"] = destino
        registro_destino.pop("id_registro", None)
        registro_destino.pop("id_leito", None)
        registro_destino.pop("id_setor", None)
        paciente_origem = registro_destino.pop("id_paciente", None)
        if paciente_origem not in (None, ""):
            paciente_chave = str(paciente_origem)
            pacientes.setdefault(paciente_chave, {
                "source_id": paciente_chave,
                "name": str(registro.get("nome_paciente") or ""),
                "sex": registro.get("sexo"),
            })
        registro_destino["source_patient_id"] = (
            str(paciente_origem) if paciente_origem not in (None, "") else None
        )
        suplementos = []
        for suplemento in registro.get("suplementos") or []:
            if not isinstance(suplemento, dict):
                pendencias.append("Suplemento com estrutura inválida no leito "
                                  + str(leito_origem.get("codigo") or leito_id_origem))
                continue
            item_suplemento = dict(suplemento)
            modulo_origem = item_suplemento.get("modulo")
            if modulo_origem:
                chave_modulo = str(modulo_origem)
                categorias.setdefault(chave_modulo, chave_modulo)
                if chave_modulo in mapa_categorias:
                    item_suplemento["modulo"] = mapa_categorias[chave_modulo]
            # O ID aponta para o catálogo da máquina de origem. O snapshot
            # nutricional é preservado, mas o vínculo local precisa ser resolvido.
            item_suplemento.pop("id", None)
            item_suplemento.pop("id_suplemento", None)
            suplementos.append(item_suplemento)
        if "suplementos" in registro:
            registro_destino["suplementos"] = suplementos
        for campo in ("categoria", "modulo"):
            valor = registro_destino.get(campo)
            if valor and str(valor) in mapa_categorias:
                registro_destino[campo] = mapa_categorias[str(valor)]
        itens.append({
            "source_sector_id": setor_id,
            "target_sector_id": setor_destino,
            "source_bed_id": leito_id_origem,
            "target_bed_id": leito_destino,
            "source_record_id": origem["source_record_id"],
            "target_date": destino,
            "bed": leito_origem,
            "record": registro_destino if origem["record"] is not None else None,
        })
    for categoria_origem in sorted(categorias):
        if mapa_categorias.get(categoria_origem) in (None, ""):
            pendencias.append("Mapear categoria/módulo de origem: " + categoria_origem)
    return {
        "metadata": payload["metadata"],
        "pep_documents": pep_documents,
        "source_date": payload["metadata"]["source_date"],
        "target_date": destino,
        "sectors": [
            {"source_id": key, "source_name": name, "target_id": mapa_setores.get(key)}
            for key, name in sorted(setores.items())
        ],
        "beds": list(leitos.values()),
        "patients": list(pacientes.values()),
        "categories": [
            {"source": key, "target": mapa_categorias.get(key)}
            for key in sorted(categorias)
        ],
        "items": itens,
        "record_count": len(itens),
        "occupied_count": sum(item["record"] is not None for item in itens),
        "pending": list(dict.fromkeys(pendencias)),
        "ready": not pendencias,
        "writes_performed": 0,
    }
