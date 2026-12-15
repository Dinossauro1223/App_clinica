# -*- coding: utf-8 -*-
"""Contrato versionado de intercâmbio XLSX do mapa NutriLab.

A aba técnica é um payload portátil, não uma cópia do banco SQLite. IDs locais
são preservados apenas como identificadores de origem e nunca são tratados como
IDs equivalentes no banco de destino.
"""
from __future__ import annotations

import json
import os
import re
import zipfile
from datetime import date, datetime
from pathlib import Path

SCHEMA_NAME = "nutrilab.mapa.interchange"
SCHEMA_VERSION = 1
SHEET_NAME = "_NutriLab_Intercambio"
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_RECORDS = 100_000
MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_ZIP_ENTRIES = 20_000
HEADERS = (
    "source_sector_id",
    "source_sector_name",
    "source_bed_id",
    "source_record_id",
    "source_date",
    "bed_json",
    "record_json",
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


def anexar_payload_portatil(workbook, linhas_mapa, data_iso, setor_nome):
    """Anexa registros completos em uma aba oculta sem alterar a aba legível."""
    from openpyxl.cell import WriteOnlyCell

    data_iso = _valid_date(data_iso)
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
    }
    ws.append([_json_dumps(metadata)])
    ws.append(list(HEADERS))
    for item in linhas_mapa:
        leito = item.get("leito") or {}
        registro = item.get("registro")
        setor_id = leito.get("id_setor")
        ws.append([
            _text_id(setor_id),
            str(leito.get("setor") or setor_nome or ""),
            _text_id(leito.get("id_leito")),
            _text_id((registro or {}).get("id_registro")),
            data_iso,
            _json_dumps(leito),
            _json_dumps(registro) if registro is not None else "",
        ])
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
        if metadata.get("schema_version") != SCHEMA_VERSION:
            raise InterchangeError(
                "Versão de intercâmbio não suportada: "
                + str(metadata.get("schema_version"))
            )
        _valid_date(metadata.get("source_date"))
        quantidade_manifesto = metadata.get("record_count")
        if (type(quantidade_manifesto) is not int
                or quantidade_manifesto < 0 or quantidade_manifesto > MAX_RECORDS):
            raise InterchangeError("Contagem de registros inválida no manifesto.")
        if metadata.get("id_semantics") != "source_only":
            raise InterchangeError("Semântica dos identificadores de origem inválida.")
        cabecalho = next(linhas, None)
        if tuple(cabecalho or ()) != HEADERS:
            raise InterchangeError("Estrutura da área técnica inválida.")
        registros = []
        for numero, row in enumerate(linhas, start=3):
            if not row or not any(value is not None for value in row):
                continue
            if numero > MAX_RECORDS + 2:
                raise InterchangeError("A planilha excede o limite de registros.")
            if len(row) < len(HEADERS):
                raise InterchangeError("Registro incompleto na linha " + str(numero) + ".")
            try:
                leito = json.loads(row[5]) if row[5] else {}
                registro = json.loads(row[6]) if row[6] else None
            except (TypeError, ValueError):
                raise InterchangeError("JSON inválido na linha " + str(numero) + ".") from None
            if not isinstance(leito, dict) or (registro is not None and not isinstance(registro, dict)):
                raise InterchangeError("Estrutura de registro inválida na linha " + str(numero) + ".")
            if _valid_date(row[4]) != metadata["source_date"]:
                raise InterchangeError("Data de origem divergente do manifesto na linha " + str(numero) + ".")
            if _text_id(row[0]) != _text_id(leito.get("id_setor")):
                raise InterchangeError("Setor de origem divergente do conteúdo do leito na linha " + str(numero) + ".")
            if _text_id(row[2]) != _text_id(leito.get("id_leito")):
                raise InterchangeError("Leito de origem divergente do conteúdo JSON na linha " + str(numero) + ".")
            id_registro_json = (registro or {}).get("id_registro")
            if _text_id(row[3]) != _text_id(id_registro_json):
                raise InterchangeError("Registro de origem divergente do conteúdo JSON na linha " + str(numero) + ".")
            registros.append({
                "source_sector_id": _text_id(row[0]),
                "source_sector_name": str(row[1] or ""),
                "source_bed_id": _text_id(row[2]),
                "source_record_id": _text_id(row[3]),
                "source_date": _valid_date(row[4]),
                "bed": leito,
                "record": registro,
            })
        if metadata.get("record_count") != len(registros):
            raise InterchangeError("A contagem de registros não corresponde ao manifesto interno.")
        return {"metadata": metadata, "records": registros}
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
