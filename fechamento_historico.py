# -*- coding: utf-8 -*-
"""Persistência local imutável do histórico de fechamentos e retificações.

Este módulo não representa arquivamento no servidor hospitalar. Os arquivos
contêm dados clínicos e devem permanecer em diretório protegido pelo hospital.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path

import fechamento_diario

SCHEMA_HISTORICO = "nutrilab.historico-fechamento"
VERSAO_HISTORICO = 1
_RE_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$", re.I)


class ErroHistorico(ValueError):
    """Falha de validação ou integridade do histórico."""


def _json(valor):
    return json.dumps(valor, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _validar_snapshot(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get("schema") != fechamento_diario.SCHEMA:
        raise ErroHistorico("Snapshot NutriLab inválido.")
    if not isinstance(snapshot.get("secoes"), dict):
        raise ErroHistorico("Snapshot sem seções estruturadas.")
    identificador = str(snapshot.get("fechamento_id") or "")
    if not _RE_UUID.fullmatch(identificador):
        raise ErroHistorico("Identificador do fechamento inválido.")
    documento = dict(snapshot)
    hash_informado = documento.pop("sha256_conteudo", None)
    hash_calculado = hashlib.sha256(_json(documento).encode("utf-8")).hexdigest()
    if not hash_informado or hash_informado != hash_calculado:
        raise ErroHistorico("A integridade do snapshot não foi confirmada.")


def _gravar_exclusivo(caminho, conteudo):
    """Cria o arquivo sem sobrescrever outro fechamento ou versão existente."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    try:
        descritor = os.open(str(caminho), flags, 0o600)
    except FileExistsError:
        raise ErroHistorico("Já existe um registro com este identificador; nada foi sobrescrito.") from None
    try:
        with os.fdopen(descritor, "w", encoding="utf-8", newline="\n") as arquivo:
            arquivo.write(conteudo)
            arquivo.flush()
            os.fsync(arquivo.fileno())
    except Exception:
        try:
            caminho.unlink()
        except OSError:
            pass
        raise


def _ler_json(caminho):
    try:
        with open(caminho, "r", encoding="utf-8") as arquivo:
            return json.load(arquivo)
    except (OSError, ValueError) as exc:
        raise ErroHistorico("Não foi possível ler um registro do histórico.") from exc


def _caminho_fechamento(raiz, fechamento_id):
    return Path(raiz) / ("fechamento_" + fechamento_id + ".json")


def registrar_fechamento(diretorio, snapshot):
    """Registra a versão inicial; operação repetida nunca substitui o arquivo."""
    _validar_snapshot(snapshot)
    caminho = _caminho_fechamento(diretorio, snapshot["fechamento_id"])
    envelope = {
        "schema": SCHEMA_HISTORICO,
        "schema_version": VERSAO_HISTORICO,
        "tipo": "fechamento",
        "registrado_em": datetime.now().astimezone().isoformat(timespec="seconds"),
        "snapshot": snapshot,
    }
    _gravar_exclusivo(caminho, _json(envelope))
    return {"caminho": str(caminho), "fechamento_id": snapshot["fechamento_id"],
            "versao": 1, "tipo": "fechamento"}


def _carregar_fechamento(diretorio, fechamento_id):
    if not _RE_UUID.fullmatch(str(fechamento_id or "")):
        raise ErroHistorico("Identificador do fechamento inválido.")
    caminho = _caminho_fechamento(diretorio, fechamento_id)
    if not caminho.is_file():
        raise ErroHistorico("Fechamento original não encontrado no histórico local.")
    envelope = _ler_json(caminho)
    if envelope.get("schema") != SCHEMA_HISTORICO or envelope.get("tipo") != "fechamento":
        raise ErroHistorico("Registro original incompatível.")
    snapshot = envelope.get("snapshot")
    _validar_snapshot(snapshot)
    return snapshot


def listar_versoes(diretorio, fechamento_id):
    """Retorna metadados das versões, sem carregar conteúdo clínico na listagem."""
    original = _carregar_fechamento(diretorio, fechamento_id)
    versoes = [{
        "versao": 1,
        "tipo": "fechamento",
        "fechamento_id": original["fechamento_id"],
        "data_competencia": original["data_competencia"],
        "sha256_conteudo": original["sha256_conteudo"],
        "registrado_em": _ler_json(_caminho_fechamento(diretorio, fechamento_id)).get("registrado_em"),
        "autor": None,
        "justificativa": None,
        "arquivo": _caminho_fechamento(diretorio, fechamento_id).name,
    }]
    raiz = Path(diretorio)
    if raiz.exists():
        for caminho in raiz.glob("retificacao_" + fechamento_id + "_*.json"):
            evento = _ler_json(caminho)
            if evento.get("schema") != SCHEMA_HISTORICO or evento.get("tipo") != "retificacao":
                raise ErroHistorico("Registro de retificação incompatível.")
            snapshot = evento.get("snapshot")
            _validar_snapshot(snapshot)
            if evento.get("fechamento_original_id") != fechamento_id:
                raise ErroHistorico("Retificação vinculada a fechamento diferente.")
            versoes.append({
                "versao": evento.get("versao"),
                "tipo": "retificacao",
                "fechamento_id": snapshot["fechamento_id"],
                "data_competencia": snapshot["data_competencia"],
                "sha256_conteudo": snapshot["sha256_conteudo"],
                "registrado_em": evento.get("registrado_em"),
                "autor": evento.get("autor"),
                "justificativa": evento.get("justificativa"),
                "arquivo": caminho.name,
                "versao_anterior": evento.get("versao_anterior"),
            })
    versoes.sort(key=lambda item: item["versao"])
    esperadas = list(range(1, len(versoes) + 1))
    if [item["versao"] for item in versoes] != esperadas:
        raise ErroHistorico("A sequência de versões do fechamento está incompleta ou duplicada.")
    for indice, item in enumerate(versoes[1:], 1):
        if item.get("versao_anterior") != versoes[indice - 1]["fechamento_id"]:
            raise ErroHistorico("A cadeia de retificações perdeu a referência à versão anterior.")
    return versoes


def registrar_retificacao(diretorio, fechamento_original_id, novo_snapshot, *, autor, justificativa):
    """Acrescenta versão vinculada ao original, sem editar versões anteriores."""
    original = _carregar_fechamento(diretorio, fechamento_original_id)
    _validar_snapshot(novo_snapshot)
    autor = str(autor or "").strip()
    justificativa = str(justificativa or "").strip()
    if not autor:
        raise ErroHistorico("Informe o autor responsável pela retificação.")
    if not justificativa:
        raise ErroHistorico("Informe a justificativa da retificação.")
    if novo_snapshot["data_competencia"] != original["data_competencia"]:
        raise ErroHistorico("A retificação deve manter a data de competência do fechamento original.")
    if novo_snapshot["fechamento_id"] == fechamento_original_id:
        raise ErroHistorico("A retificação precisa de um novo identificador de fechamento.")
    versoes = listar_versoes(diretorio, fechamento_original_id)
    versao = len(versoes) + 1
    anterior = versoes[-1]["fechamento_id"]
    evento = {
        "schema": SCHEMA_HISTORICO,
        "schema_version": VERSAO_HISTORICO,
        "tipo": "retificacao",
        "fechamento_original_id": fechamento_original_id,
        "versao": versao,
        "versao_anterior": anterior,
        "autor": autor,
        "justificativa": justificativa,
        "registrado_em": datetime.now().astimezone().isoformat(timespec="seconds"),
        "snapshot": novo_snapshot,
    }
    caminho = Path(diretorio) / ("retificacao_" + fechamento_original_id + "_" + str(versao).zfill(4) + ".json")
    _gravar_exclusivo(caminho, _json(evento))
    return {"caminho": str(caminho), "fechamento_original_id": fechamento_original_id,
            "fechamento_id": novo_snapshot["fechamento_id"], "versao": versao,
            "versao_anterior": anterior, "tipo": "retificacao"}


def carregar_versao(diretorio, fechamento_original_id, versao):
    """Carrega e valida o snapshot integral de uma versão específica."""
    if isinstance(versao, bool) or not isinstance(versao, int) or versao < 1:
        raise ErroHistorico("Número de versão inválido.")
    versoes = listar_versoes(diretorio, fechamento_original_id)
    if versao > len(versoes):
        raise ErroHistorico("Versão não encontrada.")
    item = versoes[versao - 1]
    caminho = Path(diretorio) / item["arquivo"]
    envelope = _ler_json(caminho)
    snapshot = envelope.get("snapshot")
    _validar_snapshot(snapshot)
    return snapshot


def verificar_historico(diretorio, fechamento_original_id):
    """Verifica integridade de todas as versões e a continuidade da cadeia."""
    versoes = listar_versoes(diretorio, fechamento_original_id)
    for item in versoes:
        carregar_versao(diretorio, fechamento_original_id, item["versao"])
    return {"valido": True, "quantidade_versoes": len(versoes),
            "fechamento_original_id": fechamento_original_id}

def listar_fechamentos(diretorio):
    """Lista somente metadados dos fechamentos originais armazenados localmente."""
    raiz = Path(diretorio)
    if not raiz.exists():
        return []
    itens = []
    for caminho in raiz.glob("fechamento_*.json"):
        envelope = _ler_json(caminho)
        if envelope.get("schema") != SCHEMA_HISTORICO or envelope.get("tipo") != "fechamento":
            raise ErroHistorico("Registro original incompatível.")
        snapshot = envelope.get("snapshot")
        _validar_snapshot(snapshot)
        itens.append({
            "fechamento_id": snapshot["fechamento_id"],
            "data_competencia": snapshot["data_competencia"],
            "registrado_em": envelope.get("registrado_em"),
            "sha256_conteudo": snapshot["sha256_conteudo"],
            "arquivo": caminho.name,
        })
    return sorted(itens, key=lambda item: (item["data_competencia"], item["registrado_em"] or ""), reverse=True)
