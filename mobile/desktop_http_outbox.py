# -*- coding: utf-8 -*-
"""Outbox durável para operações HTTP do desktop.

A fila guarda o payload operacional até confirmação do servidor e nunca guarda
senha nem token Bearer. O identificador é criado antes do POST e permanece igual
em cada reenvio da mesma operação.
"""
import hashlib
import json
import re
import secrets
from contextlib import closing
from datetime import datetime

import mapa_db


_TIPO_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_CHAVE_MAX = 180
_PAYLOAD_MAX = 2_000_000
_RESPOSTA_MAX = 100_000
_ESTADOS = ("pendente", "confirmada", "rejeitada")
_ERRO_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


def _agora():
    return datetime.now().isoformat(timespec="microseconds")


def _serializar(valor, limite, rotulo):
    try:
        bruto = json.dumps(
            valor,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError):
        raise ValueError("%s não contém JSON válido." % rotulo) from None
    if len(bruto.encode("utf-8")) > limite:
        raise ValueError("%s excede o limite permitido." % rotulo)
    return bruto


def _abrir(db_path):
    """Cria a tabela de outbox sem alterar o esquema clínico existente."""
    c = mapa_db.conectar(db_path)
    c.execute(
        """CREATE TABLE IF NOT EXISTS Mobile_HTTP_Operacoes(
            operation_id TEXT PRIMARY KEY,
            tipo TEXT NOT NULL,
            chave TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            payload_json TEXT,
            resposta_json TEXT,
            status TEXT NOT NULL DEFAULT 'pendente'
                CHECK(status IN ('pendente','confirmada','rejeitada')),
            criada_em TEXT NOT NULL,
            atualizada_em TEXT NOT NULL,
            tentativas INTEGER NOT NULL DEFAULT 0,
            ultimo_erro TEXT
        )"""
    )
    c.execute(
        """CREATE INDEX IF NOT EXISTS ix_mobile_http_operacoes_pendentes
           ON Mobile_HTTP_Operacoes(status,tipo,chave,criada_em)"""
    )
    return c


def enfileirar(db_path, tipo, chave, payload, operation_id=None):
    """Persiste uma operação antes do envio e devolve seu ID estável.

    Um pending operation com mesmo tipo/chave e fingerprint é reutilizado.
    Operações diferentes nunca sobrescrevem uma operação ainda não confirmada.
    """
    tipo = str(tipo or "").strip().lower()
    chave = str(chave or "").strip()
    if not _TIPO_RE.fullmatch(tipo):
        raise ValueError("Tipo de operação inválido.")
    if not chave or len(chave) > _CHAVE_MAX:
        raise ValueError("Chave de operação inválida.")

    bruto = _serializar(payload, _PAYLOAD_MAX, "Payload")
    fingerprint = hashlib.sha256(bruto.encode("utf-8")).hexdigest()
    operation_id = str(operation_id or secrets.token_urlsafe(24)).strip()
    if not operation_id or len(operation_id) > 128:
        raise ValueError("Identificador de operação inválido.")

    with closing(_abrir(db_path)) as c:
        c.execute("BEGIN IMMEDIATE")
        existente = c.execute(
            "SELECT operation_id,tipo,chave,fingerprint,status "
            "FROM Mobile_HTTP_Operacoes WHERE operation_id=?",
            (operation_id,),
        ).fetchone()
        if existente:
            if (
                existente["tipo"] != tipo
                or existente["chave"] != chave
                or existente["fingerprint"] != fingerprint
            ):
                c.rollback()
                raise ValueError("Identificador já utilizado por outra operação.")
            c.commit()
            return operation_id

        pendente = c.execute(
            """SELECT operation_id,fingerprint FROM Mobile_HTTP_Operacoes
               WHERE tipo=? AND chave=? AND status='pendente'
               ORDER BY criada_em,operation_id LIMIT 1""",
            (tipo, chave),
        ).fetchone()
        if pendente and pendente["fingerprint"] == fingerprint:
            c.commit()
            return pendente["operation_id"]

        agora = _agora()
        c.execute(
            """INSERT INTO Mobile_HTTP_Operacoes
               (operation_id,tipo,chave,fingerprint,payload_json,status,
                criada_em,atualizada_em,tentativas)
               VALUES(?,?,?,?,?,'pendente',?,?,0)""",
            (operation_id, tipo, chave, fingerprint, bruto, agora, agora),
        )
        c.commit()
    return operation_id


def _normalizar_linha(row):
    if not row:
        return None
    item = dict(row)
    item["payload"] = (
        json.loads(item.pop("payload_json"))
        if item.get("payload_json") is not None else None
    )
    item["resposta"] = (
        json.loads(item.pop("resposta_json"))
        if item.get("resposta_json") is not None else None
    )
    return item


def obter(db_path, operation_id):
    """Consulta uma operação pelo identificador, incluindo seu estado."""
    with closing(_abrir(db_path)) as c:
        row = c.execute(
            "SELECT * FROM Mobile_HTTP_Operacoes WHERE operation_id=?",
            (str(operation_id),),
        ).fetchone()
        return _normalizar_linha(row)


def listar_pendentes(db_path, tipo=None, chave=None, limite=100):
    """Retorna operações ainda não confirmadas, da mais antiga para a mais nova."""
    try:
        limite = int(limite)
    except (TypeError, ValueError):
        raise ValueError("Limite de operações inválido.") from None
    if not 1 <= limite <= 1000:
        raise ValueError("Limite deve estar entre 1 e 1000.")
    filtros, valores = ["status='pendente'"], []
    if tipo is not None:
        filtros.append("tipo=?")
        valores.append(str(tipo))
    if chave is not None:
        filtros.append("chave=?")
        valores.append(str(chave))
    valores.append(limite)
    with closing(_abrir(db_path)) as c:
        rows = c.execute(
            "SELECT * FROM Mobile_HTTP_Operacoes WHERE "
            + " AND ".join(filtros)
            + " ORDER BY criada_em,operation_id LIMIT ?",
            valores,
        ).fetchall()
    return [_normalizar_linha(row) for row in rows]


def registrar_tentativa(db_path, operation_id, codigo_erro=None):
    """Registra tentativa sem persistir texto livre, corpo HTTP ou credenciais."""
    codigo = str(codigo_erro or "").strip().lower()
    if codigo and not _ERRO_RE.fullmatch(codigo):
        raise ValueError("Código de erro deve ser um identificador técnico curto.")
    with closing(_abrir(db_path)) as c:
        cursor = c.execute(
            """UPDATE Mobile_HTTP_Operacoes
               SET tentativas=tentativas+1,ultimo_erro=?,atualizada_em=?
               WHERE operation_id=? AND status='pendente'""",
            (codigo or None, _agora(), str(operation_id)),
        )
        c.commit()
        return bool(cursor.rowcount)


def confirmar(db_path, operation_id, resposta=None):
    """Confirma operação e elimina o payload clínico enfileirado."""
    bruto = None if resposta is None else _serializar(
        resposta, _RESPOSTA_MAX, "Resposta"
    )
    with closing(_abrir(db_path)) as c:
        cursor = c.execute(
            """UPDATE Mobile_HTTP_Operacoes
               SET status='confirmada',payload_json=NULL,resposta_json=?,
                   ultimo_erro=NULL,atualizada_em=?
               WHERE operation_id=? AND status='pendente'""",
            (bruto, _agora(), str(operation_id)),
        )
        c.commit()
        return bool(cursor.rowcount)


def rejeitar(db_path, operation_id, codigo_erro):
    """Marca falha não recuperável, sem manter o payload na fila ativa."""
    codigo = str(codigo_erro or "").strip().lower()
    if not _ERRO_RE.fullmatch(codigo):
        raise ValueError("Código de erro inválido.")
    with closing(_abrir(db_path)) as c:
        cursor = c.execute(
            """UPDATE Mobile_HTTP_Operacoes
               SET status='rejeitada',payload_json=NULL,ultimo_erro=?,
                   atualizada_em=?
               WHERE operation_id=? AND status='pendente'""",
            (codigo, _agora(), str(operation_id)),
        )
        c.commit()
        return bool(cursor.rowcount)


def resumo(db_path):
    """Contagens por estado, sem devolver conteúdo dos payloads."""
    with closing(_abrir(db_path)) as c:
        linhas = c.execute(
            "SELECT status,COUNT(*) quantidade FROM Mobile_HTTP_Operacoes GROUP BY status"
        ).fetchall()
    resultado = {estado: 0 for estado in _ESTADOS}
    resultado.update({row["status"]: int(row["quantidade"]) for row in linhas})
    return resultado
