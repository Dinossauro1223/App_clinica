# -*- coding: utf-8 -*-
"""Fila local persistente para arquivamento institucional de fechamentos.

Este módulo prepara e mantém pacotes exportados enquanto o transporte HTTPS do
hospital não estiver configurado. Não envia arquivos e nunca marca um pacote
como arquivado sem confirmação explícita e validada do servidor.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_MANIFESTO = "nutrilab.manifesto-fechamento"
ESTADOS = ("pendente", "enviando", "confirmado", "falha_recuperavel", "falha_permanente")


class ErroFilaFechamento(ValueError):
    """Falha de validação ou transição da fila de arquivamento."""


def _agora():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(caminho):
    digest = hashlib.sha256()
    with open(caminho, "rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def _conectar(banco):
    raiz = Path(banco)
    raiz.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(raiz), timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=20000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS fechamento_fila (
            id TEXT PRIMARY KEY,
            idempotency_key TEXT NOT NULL UNIQUE,
            fechamento_id TEXT NOT NULL,
            data_competencia TEXT NOT NULL,
            versao INTEGER NOT NULL CHECK(versao >= 1),
            sha256_pacote TEXT NOT NULL UNIQUE,
            caminho_pacote TEXT NOT NULL,
            estado TEXT NOT NULL CHECK(estado IN
                ('pendente','enviando','confirmado','falha_recuperavel','falha_permanente')),
            tentativas INTEGER NOT NULL DEFAULT 0,
            criado_em TEXT NOT NULL,
            atualizado_em TEXT NOT NULL,
            proxima_tentativa_em TEXT,
            codigo_erro TEXT,
            id_arquivamento_servidor TEXT,
            confirmado_em TEXT,
            sha256_confirmado TEXT
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS ix_fechamento_fila_estado ON fechamento_fila(estado, criado_em)")
    conn.commit()
    return conn


def _validar_pacote(arquivo_zip):
    caminho = Path(arquivo_zip)
    if not caminho.is_file() or caminho.suffix.lower() != ".zip":
        raise ErroFilaFechamento("Selecione um pacote ZIP de fechamento já exportado.")
    try:
        with zipfile.ZipFile(caminho, "r") as pacote:
            if pacote.testzip() is not None:
                raise ErroFilaFechamento("O pacote ZIP contém um arquivo corrompido.")
            nomes = pacote.namelist()
            manifestos = [n for n in nomes if n.endswith("/manifesto.json") or n == "manifesto.json"]
            if len(manifestos) != 1:
                raise ErroFilaFechamento("O pacote deve conter exatamente um manifesto.")
            manifesto = json.loads(pacote.read(manifestos[0]).decode("utf-8"))
            if manifesto.get("schema") != SCHEMA_MANIFESTO:
                raise ErroFilaFechamento("Manifesto incompatível com o formato NutriLab.")
            fechamento_id = str(manifesto.get("fechamento_id") or "")
            data = str(manifesto.get("data_competencia") or "")
            versao_manifesto = manifesto.get("versao_fechamento", 1)
            if isinstance(versao_manifesto, bool) or not isinstance(versao_manifesto, int) or versao_manifesto < 1:
                raise ErroFilaFechamento("Versão do fechamento inválida no manifesto.")
            arquivos = manifesto.get("arquivos")
            if not fechamento_id or len(fechamento_id) > 100 or len(data) != 10 or not isinstance(arquivos, dict):
                raise ErroFilaFechamento("Manifesto sem identificador, data ou lista de arquivos válidos.")
            prefixo = manifestos[0].rsplit("/", 1)[0] if "/" in manifestos[0] else ""
            for nome, metadados in arquivos.items():
                membro = (prefixo + "/" if prefixo else "") + nome
                if membro not in nomes:
                    raise ErroFilaFechamento("O pacote está incompleto segundo o manifesto.")
                conteudo = pacote.read(membro)
                digest = hashlib.sha256(conteudo).hexdigest()
                if digest != metadados.get("sha256") or len(conteudo) != metadados.get("tamanho_bytes"):
                    raise ErroFilaFechamento("A integridade de um arquivo do pacote não foi confirmada.")
            return fechamento_id, data, versao_manifesto
    except (OSError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ErroFilaFechamento("Não foi possível validar o pacote ZIP de fechamento.") from exc


def enfileirar_pacote(banco_fila, diretorio_pacotes, arquivo_zip, *, versao=1):
    """Copia e valida o pacote no spool local; repetição idêntica é idempotente."""
    if isinstance(versao, bool) or not isinstance(versao, int) or versao < 1:
        raise ErroFilaFechamento("Versão do fechamento inválida.")
    fechamento_id, data, versao_manifesto = _validar_pacote(arquivo_zip)
    if versao != versao_manifesto:
        raise ErroFilaFechamento("A versão informada não corresponde à versão registrada no manifesto.")
    origem = Path(arquivo_zip)
    digest = _sha256(origem)
    raiz = Path(diretorio_pacotes)
    raiz.mkdir(parents=True, exist_ok=True)
    destino = raiz / (digest + ".zip")
    conn = _conectar(banco_fila)
    try:
        existente = conn.execute("SELECT * FROM fechamento_fila WHERE sha256_pacote=?", (digest,)).fetchone()
        if existente:
            return dict(existente)
        temporario = destino.with_name(destino.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            shutil.copyfile(origem, temporario)
            if _sha256(temporario) != digest:
                raise ErroFilaFechamento("A cópia local do pacote não passou na verificação SHA-256.")
            try:
                os.replace(temporario, destino)
            except OSError:
                if not destino.is_file() or _sha256(destino) != digest:
                    raise
        finally:
            try:
                temporario.unlink()
            except FileNotFoundError:
                pass
        agora = _agora()
        item_id = str(uuid.uuid4())
        chave = str(uuid.uuid4())
        try:
            conn.execute("""INSERT INTO fechamento_fila
                (id,idempotency_key,fechamento_id,data_competencia,versao,sha256_pacote,
                 caminho_pacote,estado,criado_em,atualizado_em)
                VALUES (?,?,?,?,?,?,?,'pendente',?,?)""",
                (item_id, chave, fechamento_id, data, versao, digest, str(destino), agora, agora))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            existente = conn.execute("SELECT * FROM fechamento_fila WHERE sha256_pacote=?", (digest,)).fetchone()
            if existente:
                return dict(existente)
            raise
        return dict(conn.execute("SELECT * FROM fechamento_fila WHERE id=?", (item_id,)).fetchone())
    finally:
        conn.close()


def recuperar_envios_interrompidos(banco_fila, *, limite_minutos=120, agora=None):
    """Libera envios abandonados há pelo menos duas horas para reenvio idempotente.

    A janela longa evita recuperar um upload ainda ativo. A atualização é
    atômica no SQLite; a chave de idempotência original é preservada.
    """
    if isinstance(limite_minutos, bool) or not isinstance(limite_minutos, (int, float)) or limite_minutos < 1:
        raise ErroFilaFechamento("O limite para recuperação deve ser positivo.")
    instante = agora or datetime.now(timezone.utc)
    if not isinstance(instante, datetime) or instante.tzinfo is None:
        raise ErroFilaFechamento("O instante de recuperação deve conter fuso horário.")
    limite = (instante.astimezone(timezone.utc) -
              __import__("datetime").timedelta(minutes=limite_minutos)).isoformat(timespec="seconds")
    conn = _conectar(banco_fila)
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute("""UPDATE fechamento_fila
            SET estado='falha_recuperavel', codigo_erro='ENVIO_INTERROMPIDO',
                proxima_tentativa_em=NULL, atualizado_em=?
            WHERE estado='enviando' AND atualizado_em < ?""",
            (instante.astimezone(timezone.utc).isoformat(timespec="seconds"), limite))
        conn.commit()
        return cur.rowcount
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def listar_fila(banco_fila):
    """Lista apenas metadados operacionais; nenhum conteúdo clínico é retornado."""
    recuperar_envios_interrompidos(banco_fila)
    conn = _conectar(banco_fila)
    try:
        rows = conn.execute("""SELECT id,idempotency_key,fechamento_id,data_competencia,versao,
            sha256_pacote,estado,tentativas,criado_em,atualizado_em,proxima_tentativa_em,
            codigo_erro,id_arquivamento_servidor,confirmado_em,sha256_confirmado
            FROM fechamento_fila ORDER BY criado_em,id""").fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def obter_pacote_pendente(banco_fila, item_id):
    """Retorna pacote e chave de idempotência para um worker de transporte autorizado."""
    conn = _conectar(banco_fila)
    try:
        row = conn.execute("SELECT * FROM fechamento_fila WHERE id=?", (item_id,)).fetchone()
        if not row:
            raise ErroFilaFechamento("Item da fila não encontrado.")
        if row["estado"] not in ("pendente", "falha_recuperavel"):
            raise ErroFilaFechamento("Somente itens pendentes ou com falha recuperável podem ser enviados.")
        proxima = row["proxima_tentativa_em"]
        if proxima:
            try:
                instante = datetime.fromisoformat(proxima.replace("Z", "+00:00"))
                if instante.tzinfo is None:
                    instante = instante.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError) as exc:
                raise ErroFilaFechamento("Agendamento de nova tentativa inválido.") from exc
            if datetime.now(timezone.utc) < instante.astimezone(timezone.utc):
                raise ErroFilaFechamento("O prazo de espera para nova tentativa ainda não terminou.")
        caminho = Path(row["caminho_pacote"])
        if not caminho.is_file() or _sha256(caminho) != row["sha256_pacote"]:
            raise ErroFilaFechamento("O pacote local está ausente ou foi alterado.")
        return {"id": row["id"], "idempotency_key": row["idempotency_key"],
                "caminho_pacote": str(caminho), "sha256_pacote": row["sha256_pacote"],
                "fechamento_id": row["fechamento_id"], "data_competencia": row["data_competencia"],
                "versao": row["versao"]}
    finally:
        conn.close()


def marcar_envio_iniciado(banco_fila, item_id):
    conn = _conectar(banco_fila)
    try:
        agora = _agora()
        cur = conn.execute("""UPDATE fechamento_fila SET estado='enviando',
            tentativas=tentativas+1,atualizado_em=?,codigo_erro=NULL
            WHERE id=? AND estado IN ('pendente','falha_recuperavel')""", (agora, item_id))
        conn.commit()
        if cur.rowcount != 1:
            raise ErroFilaFechamento("Transição inválida: item não está disponível para envio.")
    finally:
        conn.close()


def registrar_falha(banco_fila, item_id, codigo_erro, *, recuperavel=True, proxima_tentativa_em=None):
    codigo = str(codigo_erro or "").strip()
    if not codigo or len(codigo) > 80 or any(ord(ch) < 32 for ch in codigo):
        raise ErroFilaFechamento("Informe um código de erro técnico curto, sem dados clínicos.")
    estado = "falha_recuperavel" if recuperavel else "falha_permanente"
    conn = _conectar(banco_fila)
    try:
        cur = conn.execute("""UPDATE fechamento_fila SET estado=?,codigo_erro=?,
            proxima_tentativa_em=?,atualizado_em=? WHERE id=? AND estado='enviando'""",
            (estado, codigo, proxima_tentativa_em, _agora(), item_id))
        conn.commit()
        if cur.rowcount != 1:
            raise ErroFilaFechamento("Somente um envio em andamento pode receber resultado de falha.")
    finally:
        conn.close()


def confirmar_arquivamento(banco_fila, item_id, *, id_arquivamento, sha256_confirmado):
    """Confirma somente se o hash devolvido pelo servidor for idêntico ao enviado."""
    identificador = str(id_arquivamento or "").strip()
    if not identificador or len(identificador) > 200:
        raise ErroFilaFechamento("Identificador de arquivamento do servidor inválido.")
    conn = _conectar(banco_fila)
    try:
        row = conn.execute("SELECT sha256_pacote,estado FROM fechamento_fila WHERE id=?", (item_id,)).fetchone()
        if not row:
            raise ErroFilaFechamento("Item da fila não encontrado.")
        if row["estado"] != "enviando":
            raise ErroFilaFechamento("Somente um envio em andamento pode ser confirmado.")
        if not sha256_confirmado or not __import__("hmac").compare_digest(str(sha256_confirmado), row["sha256_pacote"]):
            raise ErroFilaFechamento("O hash confirmado pelo servidor não corresponde ao pacote enviado.")
        agora = _agora()
        conn.execute("""UPDATE fechamento_fila SET estado='confirmado',id_arquivamento_servidor=?,
            confirmado_em=?,sha256_confirmado=?,atualizado_em=?,codigo_erro=NULL,
            proxima_tentativa_em=NULL WHERE id=?""",
            (identificador, agora, row["sha256_pacote"], agora, item_id))
        conn.commit()
    finally:
        conn.close()
