# -*- coding: utf-8 -*-
"""Sincronização HTTP do livro de movimentos do Almoxarifado.

Os movimentos locais são imutáveis. Cada um é enviado uma única vez com
identidade persistente do dispositivo e ID local; a outbox conserva a mesma
operação nas retomadas. O saldo remoto só muda quando ainda coincide com o
saldo anterior calculado pelo livro local.
"""
import hashlib
import json
import secrets
import uuid
from contextlib import closing

import almox_db as adb
import mapa_db
from mobile import desktop_http_outbox as outbox
from mobile.api_client import ErroAPI, ErroTransporte
from mobile.desktop_http_almox import (
    ErroAlmoxHTTP,
    _vinculos_locais,
    sincronizar_catalogo_almox_http,
)


_TIPO_OUTBOX = "desktop_almox_movimento"
_CHAVE_DEVICE = "almox_http_device_id"


class ErroMovimentoAlmoxHTTP(Exception):
    """Erro de sincronização do livro de movimentos do Almoxarifado."""


def _device_id(db):
    mapa_db.inicializar(db)
    atual = str(mapa_db.obter_config(db, _CHAVE_DEVICE, "") or "").strip().lower()
    if atual:
        return atual
    atual = uuid.uuid4().hex
    mapa_db.salvar_config(db, _CHAVE_DEVICE, atual)
    return atual


def _preparar_tabela_local(db):
    adb.inicializar(db)
    with closing(adb.conectar(db)) as conexao:
        conexao.execute(
            """CREATE TABLE IF NOT EXISTS Almox_HTTP_Movimentos(
                id_movimento_desktop INTEGER PRIMARY KEY,
                id_movimento_mobile INTEGER,
                operation_id TEXT,
                status TEXT NOT NULL DEFAULT 'pendente'
                    CHECK(status IN ('pendente','conflito','confirmada','rejeitada')),
                codigo_erro TEXT,
                sincronizado_em TEXT
            )"""
        )
        conexao.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS ux_almox_http_mov_remote
               ON Almox_HTTP_Movimentos(id_movimento_mobile)
               WHERE id_movimento_mobile IS NOT NULL"""
        )
        conexao.commit()


def _saldo_antes(conexao, movimento):
    """Saldo do livro local imediatamente antes da linha, na ordem data/hora/ID."""
    row = conexao.execute(
        """SELECT COALESCE(SUM(
                   CASE WHEN operacao='entrada' THEN quantidade ELSE -quantidade END
               ),0) AS saldo
           FROM Almox_Movimentos
           WHERE id_item=?
             AND (
                 data < ?
                 OR (data=? AND hora < ?)
                 OR (data=? AND hora=? AND id_movimento < ?)
             )""",
        (
            int(movimento["id_item"]),
            movimento["data"],
            movimento["data"],
            movimento["hora"],
            movimento["data"],
            movimento["hora"],
            int(movimento["id_movimento"]),
        ),
    ).fetchone()
    return round(float(row["saldo"] or 0), 7)


def _movimentos_locais_pendentes(db, limite):
    with closing(adb.conectar(db)) as conexao:
        rows = conexao.execute(
            """SELECT m.*,i.nome AS item,i.unidade,
                      s.id_movimento_mobile,s.operation_id AS sync_operation_id,
                      s.status AS sync_status,s.codigo_erro
               FROM Almox_Movimentos m
               JOIN Almox_Itens i ON i.id_item=m.id_item
               LEFT JOIN Almox_HTTP_Movimentos s
                 ON s.id_movimento_desktop=m.id_movimento
               WHERE s.status IS NULL OR s.status IN ('pendente','conflito')
               ORDER BY m.data,m.hora,m.id_movimento
               LIMIT ?""",
            (int(limite),),
        ).fetchall()
        resultado = []
        for row in rows:
            movimento = dict(row)
            movimento["saldo_antes"] = _saldo_antes(conexao, movimento)
            resultado.append(movimento)
        return resultado


def _movimento_ja_sincronizado_depois(db, movimento):
    """Bloqueia inclusão retroativa anterior a um evento já confirmado no remoto."""
    with closing(adb.conectar(db)) as conexao:
        row = conexao.execute(
            """SELECT m.id_movimento,m.data,m.hora
               FROM Almox_Movimentos m
               JOIN Almox_HTTP_Movimentos s
                 ON s.id_movimento_desktop=m.id_movimento
               WHERE m.id_item=?
                 AND s.status='confirmada'
                 AND (
                    m.data>?
                    OR (m.data=? AND m.hora>?)
                    OR (m.data=? AND m.hora=? AND m.id_movimento>?)
                 )
               ORDER BY m.data,m.hora,m.id_movimento
               LIMIT 1""",
            (
                int(movimento["id_item"]),
                movimento["data"],
                movimento["data"],
                movimento["hora"],
                movimento["data"],
                movimento["hora"],
                int(movimento["id_movimento"]),
            ),
        ).fetchone()
        return dict(row) if row else None


def _payload_movimento(device_id, movimento, id_item_remoto, operation_id):
    return {
        "device_id": device_id,
        "id_movimento_desktop": int(movimento["id_movimento"]),
        "id_item": int(id_item_remoto),
        "data": str(movimento["data"]),
        "hora": str(movimento["hora"]),
        "operacao": str(movimento["operacao"]),
        "motivo": str(movimento["motivo"]),
        "quantidade": round(float(movimento["quantidade"]), 7),
        "valor_unitario": round(float(movimento["valor_unitario"]), 7),
        "refeicao": movimento.get("refeicao"),
        "observacao": str(movimento.get("observacao") or "")[:1000],
        "responsavel": str(movimento.get("usuario") or "").strip(),
        "id_estorno_de_desktop": (
            int(movimento["id_estorno_de"])
            if movimento.get("id_estorno_de") is not None else None
        ),
        "saldo_antes": round(float(movimento["saldo_antes"]), 7),
        "operation_id": operation_id,
    }


def _fingerprint_sem_operation(payload):
    base = {k: v for k, v in payload.items() if k != "operation_id"}
    return hashlib.sha256(json.dumps(
        base, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")).hexdigest()


def _obter_ou_enfileirar(db, device_id, movimento, id_item_remoto):
    local_id = int(movimento["id_movimento"])
    chave = "%s:%d" % (device_id, local_id)
    pendentes = outbox.listar_pendentes(
        db, _TIPO_OUTBOX, chave, limite=10
    )
    if pendentes:
        operacao = pendentes[0]
        payload_salvo = operacao.get("payload") or {}
        esperado = _payload_movimento(
            device_id, movimento, id_item_remoto,
            str(payload_salvo.get("operation_id") or operacao["operation_id"]),
        )
        if _fingerprint_sem_operation(esperado) != _fingerprint_sem_operation(payload_salvo):
            raise ErroMovimentoAlmoxHTTP(
                "O movimento local #%d mudou depois de entrar na fila. "
                "A operação pendente foi preservada para revisão." % local_id
            )
        return operacao["operation_id"], payload_salvo

    operation_id = secrets.token_urlsafe(24)
    payload = _payload_movimento(
        device_id, movimento, id_item_remoto, operation_id
    )
    outbox.enfileirar(
        db, _TIPO_OUTBOX, chave, payload, operation_id=operation_id
    )
    return operation_id, payload


def _atualizar_status_local(db, local_id, *, operation_id=None,
                            status="pendente", remote_id=None, codigo=None):
    from datetime import datetime

    instante = datetime.now().astimezone().isoformat(timespec="seconds")
    with closing(adb.conectar(db)) as conexao:
        conexao.execute(
            """INSERT INTO Almox_HTTP_Movimentos(
                   id_movimento_desktop,id_movimento_mobile,operation_id,
                   status,codigo_erro,sincronizado_em
               ) VALUES(?,?,?,?,?,?)
               ON CONFLICT(id_movimento_desktop) DO UPDATE SET
                   id_movimento_mobile=COALESCE(excluded.id_movimento_mobile,
                                                Almox_HTTP_Movimentos.id_movimento_mobile),
                   operation_id=COALESCE(excluded.operation_id,
                                         Almox_HTTP_Movimentos.operation_id),
                   status=excluded.status,
                   codigo_erro=excluded.codigo_erro,
                   sincronizado_em=COALESCE(excluded.sincronizado_em,
                                             Almox_HTTP_Movimentos.sincronizado_em)""",
            (
                int(local_id),
                int(remote_id) if remote_id is not None else None,
                operation_id,
                status,
                codigo,
                instante if status == "confirmada" else None,
            ),
        )
        conexao.commit()


def _recuperar_confirmacao_local(db, movimento):
    operation_id = movimento.get("sync_operation_id")
    if not operation_id:
        return False
    operacao = outbox.obter(db, operation_id)
    if not operacao or operacao.get("status") != "confirmada":
        return False
    resposta = operacao.get("resposta") or {}
    remote_id = resposta.get("id_movimento_mobile")
    if not remote_id:
        raise ErroMovimentoAlmoxHTTP(
            "A operação #%d consta confirmada, mas não contém o ID remoto."
            % int(movimento["id_movimento"])
        )
    _atualizar_status_local(
        db, movimento["id_movimento"],
        operation_id=operation_id,
        status="confirmada",
        remote_id=remote_id,
    )
    return True


def sincronizar_movimentos_almox_http(db, api, limite=500):
    """Envia o livro de movimentos local em ordem cronológica e confirma IDs remotos.

    Antes do envio, sincroniza o catálogo para resolver os IDs dos itens. Cada
    movimento é persistido na outbox antes do POST. O servidor compara saldo
    esperado e saldo central atual; divergências ficam pendentes para revisão.
    """
    atual = api.usuario_atual()
    usuario = atual.get("usuario") if isinstance(atual, dict) else None
    if not isinstance(usuario, dict) or usuario.get("perfil") != "admin":
        raise ErroMovimentoAlmoxHTTP(
            "A sincronização de movimentos exige sessão Administrador."
        )
    try:
        limite = int(limite)
    except (TypeError, ValueError):
        raise ValueError("Limite de movimentos inválido.") from None
    if not 1 <= limite <= 1000:
        raise ValueError("O limite deve estar entre 1 e 1000.")

    _preparar_tabela_local(db)
    catalogo = sincronizar_catalogo_almox_http(db, api)
    if catalogo.get("erros"):
        raise ErroMovimentoAlmoxHTTP(
            "Não foi possível resolver todos os vínculos dos itens do Almoxarifado. "
            "Corrija os erros do catálogo antes de enviar movimentos."
        )
    vinculos = _vinculos_locais(db)
    device_id = _device_id(db)
    movimentos = _movimentos_locais_pendentes(db, limite)

    resultado = {
        "device_id": device_id,
        "sincronizados": 0,
        "pendentes": 0,
        "conflitos": [],
        "erros": [],
    }
    bloqueados = set()
    for movimento in movimentos:
        local_id = int(movimento["id_movimento"])
        item_local = int(movimento["id_item"])
        if item_local in bloqueados:
            resultado["pendentes"] += 1
            continue
        if movimento.get("sync_status") == "pendente" and _recuperar_confirmacao_local(db, movimento):
            resultado["sincronizados"] += 1
            continue

        posterior = _movimento_ja_sincronizado_depois(db, movimento)
        if posterior:
            msg = (
                "Movimento retroativo #%d (%s %s) é anterior ao movimento #%d "
                "já sincronizado. Não foi enviado para preservar a ordem do livro."
                % (
                    local_id, movimento["data"], movimento["hora"],
                    int(posterior["id_movimento"]),
                )
            )
            resultado["conflitos"].append({"id_movimento": local_id, "erro": msg})
            bloqueados.add(item_local)
            resultado["pendentes"] += 1
            continue

        id_remoto = vinculos.get(item_local)
        if not id_remoto:
            resultado["erros"].append({
                "id_movimento": local_id,
                "erro": "Item local sem vínculo remoto após sincronização do catálogo.",
            })
            bloqueados.add(item_local)
            resultado["pendentes"] += 1
            continue

        try:
            operation_id, payload = _obter_ou_enfileirar(
                db, device_id, movimento, id_remoto
            )
            _atualizar_status_local(
                db, local_id, operation_id=operation_id,
                status="pendente",
            )
            resposta = api.post(
                "admin/almox/movimentos/sincronizar",
                payload,
                operation_id=operation_id,
            )
            remote_id = resposta.get("id_movimento_mobile")
            saldo_remoto = resposta.get("saldo")
            if not remote_id or saldo_remoto is None:
                raise ErroMovimentoAlmoxHTTP(
                    "O servidor não confirmou o ID remoto e o saldo do movimento."
                )
            resumo = {
                "id_movimento_mobile": int(remote_id),
                "saldo": float(saldo_remoto),
                "aplicado_em": resposta.get("aplicado_em"),
                "duplicado": bool(resposta.get("duplicado")),
            }
            outbox.confirmar(db, operation_id, resumo)
            _atualizar_status_local(
                db, local_id, operation_id=operation_id,
                status="confirmada", remote_id=remote_id,
            )
            resultado["sincronizados"] += 1
        except Exception as exc:
            status = getattr(exc, "status", None)
            if status == 409:
                codigo = "conflito_saldo"
                outbox.registrar_tentativa(db, operation_id, codigo)
                _atualizar_status_local(
                    db, local_id, operation_id=operation_id,
                    status="conflito", codigo=codigo,
                )
                resultado["conflitos"].append({
                    "id_movimento": local_id,
                    "erro": str(exc),
                })
            elif status in (400, 401, 403, 404, 413, 422):
                codigo = "http_%d" % int(status)
                outbox.rejeitar(db, operation_id, codigo)
                _atualizar_status_local(
                    db, local_id, operation_id=operation_id,
                    status="rejeitada", codigo=codigo,
                )
                resultado["erros"].append({
                    "id_movimento": local_id,
                    "erro": str(exc),
                })
            else:
                codigo = "falha_transporte" if isinstance(
                    exc, (ErroTransporte, TimeoutError, OSError)
                ) else "falha_requisicao"
                outbox.registrar_tentativa(db, operation_id, codigo)
                _atualizar_status_local(
                    db, local_id, operation_id=operation_id,
                    status="pendente", codigo=codigo,
                )
                resultado["erros"].append({
                    "id_movimento": local_id,
                    "erro": (
                        "Não foi possível confirmar o movimento #%d. "
                        "A mesma operação permanecerá na fila para retomada."
                        % local_id
                    ),
                })
            bloqueados.add(item_local)
            resultado["pendentes"] += 1

    resumo_outbox = outbox.resumo(db)
    resultado["outbox"] = resumo_outbox
    return resultado
