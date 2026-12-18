# -*- coding: utf-8 -*-
"""Sincronização HTTP de pedidos e recebimentos do Almoxarifado desktop.

O livro de pedidos e movimentos permanece local e utilizável offline. Esta
camada cria o espelho remoto, transmite recebimentos com IDs independentes
para pedido/recebimento/movimento e confirma o resultado por leitura HTTP.
"""
from contextlib import closing

import almox_db as adb
import almox_reposicao as arep
import mapa_db
from mobile import desktop_http_outbox as outbox
from mobile.api_client import ErroAPI, ErroTransporte
from mobile.desktop_http_almox import (
    ErroAlmoxHTTP,
    _vinculos_locais,
    sincronizar_catalogo_almox_http,
)
from mobile.desktop_http_almox_movements import (
    ErroMovimentoAlmoxHTTP,
    _device_id,
    _payload_movimento,
    _saldo_antes,
    sincronizar_movimentos_almox_http,
)


_TIPO_PEDIDO = "desktop_almox_pedido"
_TIPO_RECEBIMENTO = "desktop_almox_recebimento"


class ErroPedidosAlmoxHTTP(Exception):
    """Erro na sincronização HTTP de pedidos/recebimentos do Almoxarifado."""


def _preparar(db):
    adb.inicializar(db)
    arep.inicializar(db)
    mapa_db.inicializar(db)
    with closing(adb.conectar(db)) as conexao:
        conexao.execute(
            """CREATE TABLE IF NOT EXISTS Almox_HTTP_Pedidos(
                id_pedido_desktop INTEGER PRIMARY KEY,
                device_id TEXT NOT NULL,
                id_pedido_mobile INTEGER,
                pedido_operation_id TEXT NOT NULL,
                id_movimento_desktop INTEGER,
                id_movimento_mobile INTEGER,
                recebimento_operation_id TEXT,
                status TEXT NOT NULL DEFAULT 'pendente'
                    CHECK(status IN (
                        'pendente','pedido_confirmado','recebimento_confirmado',
                        'conflito','rejeitada'
                    )),
                codigo_erro TEXT,
                sincronizado_em TEXT,
                atualizado_em TEXT NOT NULL
            )"""
        )
        conexao.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS ux_almox_http_pedido_remote
               ON Almox_HTTP_Pedidos(id_pedido_mobile)
               WHERE id_pedido_mobile IS NOT NULL"""
        )
        conexao.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS ux_almox_http_pedido_operation
               ON Almox_HTTP_Pedidos(pedido_operation_id)"""
        )
        conexao.commit()


def _usuario_admin(api):
    resposta = api.usuario_atual()
    usuario = resposta.get("usuario") if isinstance(resposta, dict) else None
    if not isinstance(usuario, dict) or usuario.get("perfil") != "admin":
        raise ErroPedidosAlmoxHTTP(
            "A sincronização de pedidos e recebimentos exige sessão Administrador."
        )
    return int(usuario["id"])


def _agora():
    from datetime import datetime
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _ids(device_id, id_pedido, id_movimento=None):
    pedido = "almox-pedido-%s-%d" % (device_id, int(id_pedido))
    recebimento = (
        "almox-recebimento-%s-%d" % (device_id, int(id_movimento))
        if id_movimento is not None else None
    )
    movimento = (
        "almox-%s-%d" % (device_id, int(id_movimento))
        if id_movimento is not None else None
    )
    return pedido, recebimento, movimento


def _status_local(db):
    _preparar(db)
    with closing(adb.conectar(db)) as conexao:
        return {
            int(row["id_pedido_desktop"]): dict(row)
            for row in conexao.execute(
                "SELECT * FROM Almox_HTTP_Pedidos"
            ).fetchall()
        }


def status_pedidos_almox_http(db):
    """Estado local de sincronização por pedido, sem realizar chamadas de rede."""
    return _status_local(db)


def _gravar_status(
    db, id_pedido, device_id, pedido_operation_id, *,
    status="pendente", id_pedido_mobile=None, id_movimento=None,
    id_movimento_mobile=None, recebimento_operation_id=None, codigo_erro=None,
):
    _preparar(db)
    now = _agora()
    with closing(adb.conectar(db)) as conexao:
        conexao.execute(
            """INSERT INTO Almox_HTTP_Pedidos(
                   id_pedido_desktop,device_id,id_pedido_mobile,pedido_operation_id,
                   id_movimento_desktop,id_movimento_mobile,recebimento_operation_id,
                   status,codigo_erro,sincronizado_em,atualizado_em
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id_pedido_desktop) DO UPDATE SET
                   device_id=excluded.device_id,
                   id_pedido_mobile=COALESCE(excluded.id_pedido_mobile,
                                             Almox_HTTP_Pedidos.id_pedido_mobile),
                   pedido_operation_id=excluded.pedido_operation_id,
                   id_movimento_desktop=COALESCE(excluded.id_movimento_desktop,
                                                  Almox_HTTP_Pedidos.id_movimento_desktop),
                   id_movimento_mobile=COALESCE(excluded.id_movimento_mobile,
                                                 Almox_HTTP_Pedidos.id_movimento_mobile),
                   recebimento_operation_id=COALESCE(excluded.recebimento_operation_id,
                                                     Almox_HTTP_Pedidos.recebimento_operation_id),
                   status=excluded.status,
                   codigo_erro=excluded.codigo_erro,
                   sincronizado_em=COALESCE(excluded.sincronizado_em,
                                             Almox_HTTP_Pedidos.sincronizado_em),
                   atualizado_em=excluded.atualizado_em""",
            (
                int(id_pedido), device_id, id_pedido_mobile, pedido_operation_id,
                id_movimento, id_movimento_mobile, recebimento_operation_id,
                status, codigo_erro, now if status in (
                    "pedido_confirmado", "recebimento_confirmado"
                ) else None, now,
            ),
        )
        conexao.commit()


def _pedidos_locais(db, limite):
    with closing(adb.conectar(db)) as conexao:
        return [
            dict(row)
            for row in conexao.execute(
                """SELECT p.*,i.nome AS item,i.unidade,i.ativo AS item_ativo
                   FROM Almox_Pedidos_Reposicao p
                   JOIN Almox_Itens i ON i.id_item=p.id_item
                   WHERE p.status IN ('pendente','recebido')
                   ORDER BY p.solicitado_em,p.id_pedido
                   LIMIT ?""",
                (int(limite),),
            ).fetchall()
        ]


def _obter_movimento_local(db, id_movimento):
    with closing(adb.conectar(db)) as conexao:
        row = conexao.execute(
            """SELECT m.*,i.nome AS item,i.unidade
               FROM Almox_Movimentos m
               JOIN Almox_Itens i ON i.id_item=m.id_item
               WHERE m.id_movimento=?""",
            (int(id_movimento),),
        ).fetchone()
        if not row:
            raise ErroPedidosAlmoxHTTP(
                "O movimento local #%d do recebimento não foi encontrado."
                % int(id_movimento)
            )
        movimento = dict(row)
        movimento["saldo_antes"] = _saldo_antes(conexao, movimento)
        return movimento


def _obter_movimento_confirmado(db, id_movimento):
    with closing(adb.conectar(db)) as conexao:
        row = conexao.execute(
            """SELECT id_movimento_mobile,operation_id,status
               FROM Almox_HTTP_Movimentos
               WHERE id_movimento_desktop=?""",
            (int(id_movimento),),
        ).fetchone()
        return dict(row) if row else None


def _obter_ou_enfileirar_pedido(db, device_id, pedido, id_item_remoto):
    local_id = int(pedido["id_pedido"])
    pedido_operation_id, _, _ = _ids(device_id, local_id)
    payload = {
        "device_id": device_id,
        "id_pedido_desktop": local_id,
        "id_item": int(id_item_remoto),
        "quantidade": round(float(pedido["quantidade"]), 7),
        "solicitado_em": str(pedido["solicitado_em"]),
        "solicitado_por": str(pedido.get("solicitado_por") or "")[:120] or None,
        "fornecedor": str(pedido.get("fornecedor") or "")[:160] or None,
        "observacao": str(pedido.get("observacao") or "")[:1000] or None,
        "operation_id": pedido_operation_id,
    }
    chave = "%s:%d" % (device_id, local_id)
    operation_id = outbox.enfileirar(
        db, _TIPO_PEDIDO, chave, payload, operation_id=pedido_operation_id
    )
    return operation_id, payload


def _consultar_pedido_remoto(api, device_id, id_pedido):
    resposta = api.get(
        "admin/almox/pedidos",
        parametros={
            "device_id": device_id,
            "id_pedido_desktop": int(id_pedido),
        },
    )
    pedidos = resposta.get("pedidos") if isinstance(resposta, dict) else None
    if not isinstance(pedidos, list):
        raise ErroPedidosAlmoxHTTP(
            "O servidor retornou uma lista de pedidos em formato inesperado."
        )
    correspondentes = [
        item for item in pedidos
        if str(item.get("device_id") or "").lower() == device_id
        and int(item.get("id_pedido_desktop") or 0) == int(id_pedido)
    ]
    if len(correspondentes) != 1:
        raise ErroPedidosAlmoxHTTP(
            "Não foi possível confirmar o pedido local #%d no servidor."
            % int(id_pedido)
        )
    return correspondentes[0]


def _confirmar_pedido(db, api, device_id, pedido, id_item_remoto, api_response):
    local_id = int(pedido["id_pedido"])
    operation_id, _ = _obter_ou_enfileirar_pedido(
        db, device_id, pedido, id_item_remoto
    )
    remoto = _consultar_pedido_remoto(api, device_id, local_id)
    remote_id = remoto.get("id")
    if not remote_id:
        remote_id = api_response.get("id_pedido_mobile")
    if not remote_id or int(remote_id) != int(api_response.get("id_pedido_mobile") or 0):
        raise ErroPedidosAlmoxHTTP(
            "O servidor não confirmou o vínculo remoto do pedido #%d." % local_id
        )
    if remoto.get("pedido_operation_id") != operation_id:
        raise ErroPedidosAlmoxHTTP(
            "O servidor retornou um pedido com identidade de operação diferente."
        )
    if abs(float(remoto.get("qtd") or 0) - float(pedido["quantidade"])) > 0.000001:
        raise ErroPedidosAlmoxHTTP(
            "A quantidade do pedido remoto não corresponde ao registro local."
        )
    outbox.confirmar(
        db, operation_id,
        {
            "id_pedido_desktop": local_id,
            "id_pedido_mobile": int(remote_id),
            "status": remoto.get("status"),
        },
    )
    _gravar_status(
        db, local_id, device_id, operation_id,
        status="pedido_confirmado", id_pedido_mobile=int(remote_id),
    )
    return int(remote_id)


def _enviar_pedido(db, api, device_id, pedido, id_item_remoto):
    local_id = int(pedido["id_pedido"])
    operation_id, payload = _obter_ou_enfileirar_pedido(
        db, device_id, pedido, id_item_remoto
    )
    try:
        resposta = api.post(
            "admin/almox/pedidos/sincronizar",
            payload,
            operation_id=operation_id,
        )
        if not isinstance(resposta, dict) or not resposta.get("id_pedido_mobile"):
            raise ErroPedidosAlmoxHTTP(
                "O servidor não confirmou a criação do pedido #%d." % local_id
            )
        return _confirmar_pedido(
            db, api, device_id, pedido, id_item_remoto, resposta
        )
    except Exception as exc:
        status = getattr(exc, "status", None)
        if isinstance(exc, ErroPedidosAlmoxHTTP):
            outbox.registrar_tentativa(db, operation_id, "resposta_invalida")
            _gravar_status(
                db, local_id, device_id, operation_id,
                status="pendente", codigo_erro="resposta_invalida",
            )
            raise
        if status in (400, 403, 404, 413, 422):
            codigo = "http_%d" % int(status)
            outbox.rejeitar(db, operation_id, codigo)
            _gravar_status(
                db, local_id, device_id, operation_id,
                status="rejeitada", codigo_erro=codigo,
            )
        elif status == 409:
            outbox.registrar_tentativa(db, operation_id, "conflito_identidade")
            _gravar_status(
                db, local_id, device_id, operation_id,
                status="conflito", codigo_erro="conflito_identidade",
            )
        else:
            codigo = "falha_transporte" if isinstance(
                exc, (ErroTransporte, TimeoutError, OSError)
            ) else "falha_requisicao"
            outbox.registrar_tentativa(db, operation_id, codigo)
            _gravar_status(
                db, local_id, device_id, operation_id,
                status="pendente", codigo_erro=codigo,
            )
        raise ErroPedidosAlmoxHTTP(
            "Não foi possível confirmar o pedido local #%d. "
            "O identificador estável foi preservado para retomada." % local_id
        ) from exc


def _payload_recebimento(db, device_id, pedido, id_movimento, id_pedido_mobile, id_item_remoto):
    movimento = _obter_movimento_local(db, id_movimento)
    estado_movimento = _obter_movimento_confirmado(db, id_movimento)
    if (
        not estado_movimento
        or estado_movimento.get("status") != "confirmada"
        or not estado_movimento.get("id_movimento_mobile")
        or not estado_movimento.get("operation_id")
    ):
        raise ErroPedidosAlmoxHTTP(
            "O movimento de entrada #%d ainda não foi confirmado no livro HTTP."
            % int(id_movimento)
        )

    _, recebimento_operation_id, movement_operation_id = _ids(
        device_id, int(pedido["id_pedido"]), id_movimento
    )
    if movement_operation_id != estado_movimento["operation_id"]:
        raise ErroPedidosAlmoxHTTP(
            "A identidade do movimento já sincronizado diverge do identificador esperado."
        )
    movimento_api = _payload_movimento(
        device_id, movimento, id_item_remoto, movement_operation_id
    )
    payload = {
        "operation_id": recebimento_operation_id,
        "data_recebimento": str(pedido["recebido_em"]),
        "recebido_por": str(pedido.get("recebido_por") or "")[:120] or None,
        "quantidade_recebida": round(float(pedido["quantidade_recebida"]), 7),
        "custo_total_compra": round(float(pedido["custo_total_recebido"]), 2),
        "movimento": movimento_api,
    }
    chave = "%s:%d:%d" % (
        device_id, int(pedido["id_pedido"]), int(id_movimento)
    )
    operacao = outbox.enfileirar(
        db, _TIPO_RECEBIMENTO, chave, payload,
        operation_id=recebimento_operation_id,
    )
    return operacao, payload, estado_movimento


def _confirmar_recebimento(db, api, device_id, pedido, id_movimento,
                           id_pedido_mobile, id_item_remoto, resposta):
    operation_id, payload, estado_movimento = _payload_recebimento(
        db, device_id, pedido, id_movimento, id_pedido_mobile, id_item_remoto
    )
    remoto = _consultar_pedido_remoto(
        api, device_id, int(pedido["id_pedido"])
    )
    if int(remoto.get("id") or 0) != int(id_pedido_mobile):
        raise ErroPedidosAlmoxHTTP(
            "O recebimento foi processado, mas o servidor retornou outro pedido."
        )
    if remoto.get("status") != "recebido":
        raise ErroPedidosAlmoxHTTP(
            "O servidor ainda não marcou o pedido como recebido."
        )
    if remoto.get("recebimento_operation_id") != operation_id:
        raise ErroPedidosAlmoxHTTP(
            "O identificador do recebimento no servidor diverge da operação local."
        )
    if abs(float(remoto.get("quantidade_recebida") or 0)
           - float(pedido["quantidade_recebida"])) > 0.000001:
        raise ErroPedidosAlmoxHTTP(
            "A quantidade recebida no servidor diverge do registro local."
        )
    if abs(float(remoto.get("custo_total_recebido") or 0)
           - float(pedido["custo_total_recebido"])) > 0.011:
        raise ErroPedidosAlmoxHTTP(
            "O custo recebido no servidor diverge do registro local."
        )
    if int(remoto.get("id_almox_movimento_desktop") or 0) != int(
        estado_movimento["id_movimento_mobile"]
    ):
        raise ErroPedidosAlmoxHTTP(
            "O pedido remoto não está vinculado ao movimento de estoque esperado."
        )
    outbox.confirmar(
        db, operation_id,
        {
            "id_pedido_desktop": int(pedido["id_pedido"]),
            "id_pedido_mobile": int(id_pedido_mobile),
            "id_movimento_desktop": int(id_movimento),
            "id_movimento_mobile": int(estado_movimento["id_movimento_mobile"]),
            "quantidade_recebida": payload["quantidade_recebida"],
        },
    )
    pedido_operation_id, _, _ = _ids(device_id, int(pedido["id_pedido"]))
    _gravar_status(
        db, int(pedido["id_pedido"]), device_id, pedido_operation_id,
        status="recebimento_confirmado",
        id_pedido_mobile=int(id_pedido_mobile),
        id_movimento=int(id_movimento),
        id_movimento_mobile=int(estado_movimento["id_movimento_mobile"]),
        recebimento_operation_id=operation_id,
    )
    return resposta


def _enviar_recebimento(db, api, device_id, pedido, id_item_remoto,
                        id_pedido_mobile):
    local_id = int(pedido["id_pedido"])
    id_movimento = int(pedido.get("id_movimento") or 0)
    if not id_movimento:
        raise ErroPedidosAlmoxHTTP(
            "O pedido recebido #%d não referencia seu movimento local." % local_id
        )
    operation_id, payload, estado_movimento = _payload_recebimento(
        db, device_id, pedido, id_movimento, id_pedido_mobile, id_item_remoto
    )
    try:
        resposta = api.post(
            "admin/almox/pedidos/%d/receber/sincronizar" % int(id_pedido_mobile),
            payload,
            operation_id=operation_id,
        )
        if not isinstance(resposta, dict):
            raise ErroPedidosAlmoxHTTP(
                "O servidor retornou confirmação inválida para o recebimento."
            )
        if int(resposta.get("id_movimento_mobile") or 0) != int(
            estado_movimento["id_movimento_mobile"]
        ):
            raise ErroPedidosAlmoxHTTP(
                "O movimento confirmado pelo recebimento diverge do livro sincronizado."
            )
        return _confirmar_recebimento(
            db, api, device_id, pedido, id_movimento,
            id_pedido_mobile, id_item_remoto, resposta,
        )
    except Exception as exc:
        status = getattr(exc, "status", None)
        if isinstance(exc, ErroPedidosAlmoxHTTP):
            outbox.registrar_tentativa(db, operation_id, "resposta_invalida")
            _gravar_status(
                db, local_id, device_id, _ids(device_id, local_id)[0],
                status="conflito", id_pedido_mobile=id_pedido_mobile,
                id_movimento=id_movimento,
                id_movimento_mobile=estado_movimento.get("id_movimento_mobile"),
                recebimento_operation_id=operation_id,
                codigo_erro="resposta_invalida",
            )
            raise
        if status in (400, 403, 404, 413, 422):
            codigo = "http_%d" % int(status)
            outbox.rejeitar(db, operation_id, codigo)
            _gravar_status(
                db, local_id, device_id, _ids(device_id, local_id)[0],
                status="rejeitada", id_pedido_mobile=id_pedido_mobile,
                id_movimento=id_movimento,
                id_movimento_mobile=estado_movimento.get("id_movimento_mobile"),
                recebimento_operation_id=operation_id, codigo_erro=codigo,
            )
        elif status == 409:
            codigo = "conflito_pedido"
            outbox.registrar_tentativa(db, operation_id, codigo)
            _gravar_status(
                db, local_id, device_id, _ids(device_id, local_id)[0],
                status="conflito", id_pedido_mobile=id_pedido_mobile,
                id_movimento=id_movimento,
                id_movimento_mobile=estado_movimento.get("id_movimento_mobile"),
                recebimento_operation_id=operation_id, codigo_erro=codigo,
            )
        else:
            codigo = "falha_transporte" if isinstance(
                exc, (ErroTransporte, TimeoutError, OSError)
            ) else "falha_requisicao"
            outbox.registrar_tentativa(db, operation_id, codigo)
            _gravar_status(
                db, local_id, device_id, _ids(device_id, local_id)[0],
                status="pendente", id_pedido_mobile=id_pedido_mobile,
                id_movimento=id_movimento,
                id_movimento_mobile=estado_movimento.get("id_movimento_mobile"),
                recebimento_operation_id=operation_id, codigo_erro=codigo,
            )
        raise ErroPedidosAlmoxHTTP(
            "Não foi possível confirmar o recebimento do pedido #%d. "
            "A mesma operação permanece na fila local para retomada." % local_id
        ) from exc


def sincronizar_pedidos_almox_http(db, api, limite=500):
    """Cria pedidos remotos e sincroniza recebimentos, sem retirar os dados locais."""
    _usuario_admin(api)
    try:
        limite = int(limite)
    except (TypeError, ValueError):
        raise ValueError("Limite de pedidos inválido.") from None
    if not 1 <= limite <= 1000:
        raise ValueError("O limite deve estar entre 1 e 1000.")

    _preparar(db)
    catalogo = sincronizar_catalogo_almox_http(
        db, api, preservar_preco_remoto=True
    )
    if catalogo.get("erros"):
        raise ErroPedidosAlmoxHTTP(
            "Há vínculos de catálogo pendentes; corrija-os antes de sincronizar pedidos."
        )
    vinculos = _vinculos_locais(db)
    device_id = _device_id(db)
    pedidos = _pedidos_locais(db, limite)

    # A rota de recebimento reconcilia o movimento imutável já aplicado no
    # servidor. Primeiro envia os eventos pendentes do livro em ordem cronológica;
    # se houver conflito de saldo, o pedido permanece sem confirmação remota.
    tem_recebimentos = any(
        item.get("status") == "recebido" for item in pedidos
    )
    erro_movimentos = None
    if tem_recebimentos:
        try:
            sincronizar_movimentos_almox_http(db, api, limite=1000)
        except Exception as exc:
            erro_movimentos = str(exc)

    resultado = {
        "device_id": device_id,
        "pedidos_criados": 0,
        "recebimentos_confirmados": 0,
        "pendentes": 0,
        "conflitos": [],
        "erros": [],
    }

    for pedido in pedidos:
        local_id = int(pedido["id_pedido"])
        id_item_remoto = vinculos.get(int(pedido["id_item"]))
        if not id_item_remoto:
            resultado["erros"].append({
                "id_pedido": local_id,
                "erro": "Item local sem vínculo remoto após sincronização do catálogo.",
            })
            resultado["pendentes"] += 1
            continue
        try:
            remoto_id = _status_local(db).get(local_id, {}).get("id_pedido_mobile")
            if not remoto_id:
                remoto_id = _enviar_pedido(
                    db, api, device_id, pedido, id_item_remoto
                )
                resultado["pedidos_criados"] += 1
            else:
                # Confere o espelho remoto antes de usá-lo para o recebimento.
                remoto = _consultar_pedido_remoto(api, device_id, local_id)
                estado_local = _status_local(db).get(local_id) or {}
                if (
                    int(remoto.get("id") or 0) != int(remoto_id)
                    or remoto.get("pedido_operation_id")
                    != estado_local.get("pedido_operation_id")
                ):
                    raise ErroPedidosAlmoxHTTP(
                        "O vínculo/identidade remota do pedido #%d está divergente." % local_id
                    )

            if pedido.get("status") == "recebido":
                estado_local = _status_local(db).get(local_id) or {}
                remoto = _consultar_pedido_remoto(api, device_id, local_id)
                if (
                    estado_local.get("status") == "recebimento_confirmado"
                    and remoto.get("status") == "recebido"
                    and remoto.get("recebimento_operation_id")
                    == estado_local.get("recebimento_operation_id")
                ):
                    continue
                if erro_movimentos:
                    raise ErroPedidosAlmoxHTTP(
                        "O pedido foi recebido localmente, mas o livro de movimentos "
                        "ainda não foi confirmado por HTTP: %s" % erro_movimentos
                    )
                _enviar_recebimento(
                    db, api, device_id, pedido, id_item_remoto, remoto_id
                )
                resultado["recebimentos_confirmados"] += 1
        except Exception as exc:
            resultado["pendentes"] += 1
            item_erro = {"id_pedido": local_id, "erro": str(exc)}
            id_movimento_local = pedido.get("id_movimento")
            movimento_sync = (
                _obter_movimento_confirmado(db, id_movimento_local)
                if pedido.get("status") == "recebido" and id_movimento_local
                else None
            )
            if movimento_sync and movimento_sync.get("status") == "conflito":
                pedido_operation_id, _, _ = _ids(device_id, local_id)
                _gravar_status(
                    db, local_id, device_id, pedido_operation_id,
                    status="conflito", id_pedido_mobile=(
                        _status_local(db).get(local_id, {}).get("id_pedido_mobile")
                    ),
                    id_movimento=id_movimento_local,
                    codigo_erro="conflito_movimento",
                )
                resultado["conflitos"].append(item_erro)
            elif getattr(exc, "status", None) == 409:
                resultado["conflitos"].append(item_erro)
            else:
                resultado["erros"].append(item_erro)

    return resultado
