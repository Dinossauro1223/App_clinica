# -*- coding: utf-8 -*-
"""Sincronização HTTP de pedidos e recebimentos do Almoxarifado desktop."""
from contextlib import closing
from datetime import datetime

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
    _atualizar_status_local,
    _device_id,
    _payload_movimento,
    _preparar_tabela_local,
    _saldo_antes,
)


_TIPO_PEDIDO = "desktop_almox_pedido"
_TIPO_RECEBIMENTO = "desktop_almox_recebimento"


class ErroPedidosAlmoxHTTP(Exception):
    """Falha de sincronização dos pedidos de reposição do Almoxarifado."""

    def __init__(self, mensagem, status=None):
        self.status = status
        super().__init__(str(mensagem))


def _preparar_tabelas(db):
    adb.inicializar(db)
    mapa_db.inicializar(db)
    arep.inicializar(db)
    _preparar_tabela_local(db)
    with closing(adb.conectar(db)) as conexao:
        conexao.execute(
            """CREATE TABLE IF NOT EXISTS Almox_HTTP_Pedidos(
                id_pedido_desktop INTEGER PRIMARY KEY,
                id_pedido_mobile INTEGER UNIQUE,
                device_id TEXT NOT NULL,
                operation_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pendente'
                    CHECK(status IN ('pendente','recebido','conflito','rejeitado')),
                id_movimento_desktop INTEGER,
                id_movimento_mobile INTEGER,
                codigo_erro TEXT,
                sincronizado_em TEXT,
                atualizado_em TEXT NOT NULL
            )"""
        )
        conexao.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS ux_almox_http_pedidos_device_local
               ON Almox_HTTP_Pedidos(device_id,id_pedido_desktop)"""
        )
        conexao.commit()


def _obter_vinculo_pedido(db, id_pedido):
    with closing(adb.conectar(db)) as conexao:
        row = conexao.execute(
            "SELECT * FROM Almox_HTTP_Pedidos WHERE id_pedido_desktop=?",
            (int(id_pedido),),
        ).fetchone()
    return dict(row) if row else None


def _salvar_vinculo_pedido(
    db,
    id_pedido,
    device_id,
    operation_id,
    *,
    id_remoto=None,
    status="pendente",
    id_movimento=None,
    id_movimento_remoto=None,
    codigo=None,
):
    agora = datetime.now().astimezone().isoformat(timespec="seconds")
    with closing(adb.conectar(db)) as conexao:
        conexao.execute(
            """INSERT INTO Almox_HTTP_Pedidos(
                   id_pedido_desktop,id_pedido_mobile,device_id,operation_id,status,
                   id_movimento_desktop,id_movimento_mobile,codigo_erro,
                   sincronizado_em,atualizado_em
               ) VALUES(?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id_pedido_desktop) DO UPDATE SET
                   id_pedido_mobile=COALESCE(excluded.id_pedido_mobile,
                                              Almox_HTTP_Pedidos.id_pedido_mobile),
                   device_id=excluded.device_id,
                   operation_id=excluded.operation_id,
                   status=excluded.status,
                   id_movimento_desktop=COALESCE(excluded.id_movimento_desktop,
                                                 Almox_HTTP_Pedidos.id_movimento_desktop),
                   id_movimento_mobile=COALESCE(excluded.id_movimento_mobile,
                                                Almox_HTTP_Pedidos.id_movimento_mobile),
                   codigo_erro=excluded.codigo_erro,
                   sincronizado_em=COALESCE(excluded.sincronizado_em,
                                             Almox_HTTP_Pedidos.sincronizado_em),
                   atualizado_em=excluded.atualizado_em""",
            (
                int(id_pedido),
                int(id_remoto) if id_remoto is not None else None,
                str(device_id),
                str(operation_id),
                str(status),
                int(id_movimento) if id_movimento is not None else None,
                int(id_movimento_remoto) if id_movimento_remoto is not None else None,
                str(codigo) if codigo else None,
                agora if status == "recebido" else None,
                agora,
            ),
        )
        conexao.commit()


def _codigo_erro(exc):
    status = getattr(exc, "status", None)
    if status is not None:
        return "http_%d" % int(status)
    if isinstance(exc, (ErroTransporte, TimeoutError, OSError)):
        return "falha_transporte"
    return "falha_requisicao"


def _registrar_falha(db, operation_id, exc):
    status = getattr(exc, "status", None)
    codigo = _codigo_erro(exc)
    if status in (400, 401, 403, 404, 413, 422):
        outbox.rejeitar(db, operation_id, codigo)
    else:
        outbox.registrar_tentativa(db, operation_id, codigo)
    return codigo


def _listar_pedido_remoto(api, device_id, id_pedido_local):
    resposta = api.get(
        "admin/almox/pedidos",
        parametros={
            "device_id": device_id,
            "id_pedido_desktop": int(id_pedido_local),
        },
    )
    pedidos = resposta.get("pedidos") if isinstance(resposta, dict) else None
    if not isinstance(pedidos, list) or len(pedidos) != 1:
        raise ErroPedidosAlmoxHTTP(
            "O servidor não retornou exatamente um pedido para a identidade local consultada."
        )
    pedido = pedidos[0]
    if (
        str(pedido.get("device_id") or "").lower() != str(device_id).lower()
        or int(pedido.get("id_pedido_desktop") or 0) != int(id_pedido_local)
    ):
        raise ErroPedidosAlmoxHTTP(
            "A conferência do pedido remoto retornou uma identidade diferente."
        )
    return pedido


def _payload_pedido(device_id, pedido, id_item_remoto, operation_id):
    return {
        "device_id": device_id,
        "id_pedido_desktop": int(pedido["id_pedido"]),
        "id_item": int(id_item_remoto),
        "quantidade": round(float(pedido["quantidade"]), 7),
        "solicitado_em": str(pedido["solicitado_em"])[:10],
        "solicitado_por": str(pedido.get("solicitado_por") or "").strip() or None,
        "fornecedor": str(pedido.get("fornecedor") or "").strip() or None,
        "observacao": str(pedido.get("observacao") or "").strip() or None,
        "operation_id": operation_id,
    }


def _sincronizar_criacao_pedido(
    db, api, device_id, pedido, id_item_remoto
):
    id_local = int(pedido["id_pedido"])
    chave = "%s:%d" % (device_id, id_local)
    operation_id = "almox-pedido-%s-%d" % (device_id, id_local)
    payload = _payload_pedido(
        device_id, pedido, id_item_remoto, operation_id
    )
    outbox.enfileirar(
        db, _TIPO_PEDIDO, chave, payload, operation_id=operation_id
    )
    estado = outbox.obter(db, operation_id)
    if not estado:
        raise ErroPedidosAlmoxHTTP(
            "Não foi possível recuperar a operação persistida do pedido."
        )
    if estado["status"] == "rejeitada":
        raise ErroPedidosAlmoxHTTP(
            "O pedido local foi rejeitado pelo servidor (%s)."
            % (estado.get("ultimo_erro") or "erro permanente")
        )

    resposta = estado.get("resposta") or {}
    if estado["status"] != "confirmada":
        try:
            resposta = api.post(
                "admin/almox/pedidos/sincronizar",
                estado["payload"],
                operation_id=operation_id,
            )
        except Exception as exc:
            codigo = _registrar_falha(db, operation_id, exc)
            raise ErroPedidosAlmoxHTTP(
                "Não foi possível enviar o pedido #%d por HTTP. "
                "A operação continua na fila local para retomada (%s)."
                % (id_local, codigo),
                status=getattr(exc, "status", None),
            ) from exc

    id_remoto = resposta.get("id_pedido_mobile") if isinstance(resposta, dict) else None
    if not id_remoto:
        outbox.registrar_tentativa(db, operation_id, "resposta_sem_id_remoto")
        raise ErroPedidosAlmoxHTTP(
            "O servidor não retornou o ID remoto do pedido #%d." % id_local
        )

    remoto = _listar_pedido_remoto(api, device_id, id_local)
    if (
        int(remoto.get("id") or 0) != int(id_remoto)
        or remoto.get("pedido_operation_id") != operation_id
        or abs(float(remoto.get("qtd") or 0) - float(pedido["quantidade"])) > 0.000001
    ):
        outbox.registrar_tentativa(db, operation_id, "conferencia_pedido_divergente")
        raise ErroPedidosAlmoxHTTP(
            "O pedido #%d foi recebido, mas a leitura de conferência diverge do conteúdo local."
            % id_local
        )

    outbox.confirmar(
        db,
        operation_id,
        {
            "id_pedido_mobile": int(id_remoto),
            "status": remoto.get("status"),
        },
    )
    _salvar_vinculo_pedido(
        db, id_local, device_id, operation_id,
        id_remoto=int(id_remoto),
        status="recebido" if remoto.get("status") == "recebido" else "pendente",
    )
    return remoto


def _obter_movimento_local(db, id_movimento):
    if not id_movimento:
        raise ErroPedidosAlmoxHTTP(
            "O pedido recebido não possui movimento local associado."
        )
    with closing(adb.conectar(db)) as conexao:
        row = conexao.execute(
            "SELECT * FROM Almox_Movimentos WHERE id_movimento=?",
            (int(id_movimento),),
        ).fetchone()
        if not row:
            raise ErroPedidosAlmoxHTTP(
                "O movimento #%s do recebimento não foi encontrado no livro local."
                % id_movimento
            )
        movimento = dict(row)
        movimento["saldo_antes"] = _saldo_antes(conexao, movimento)
    return movimento


def _sincronizar_recebimento_pedido(
    db, api, device_id, pedido, remoto, id_item_remoto
):
    id_local_pedido = int(pedido["id_pedido"])
    id_movimento_local = int(pedido.get("id_movimento") or 0)
    if id_movimento_local <= 0:
        raise ErroPedidosAlmoxHTTP(
            "O pedido #%d está recebido, mas não possui ID de movimento local."
            % id_local_pedido
        )
    movimento = _obter_movimento_local(db, id_movimento_local)
    if int(movimento["id_item"]) != int(pedido["id_item"]):
        raise ErroPedidosAlmoxHTTP(
            "O movimento local do pedido #%d pertence a outro item."
            % id_local_pedido
        )

    # O movimento tem identidade própria, que também é usada pela rotina
    # geral de sincronização do livro. O recebimento do pedido é uma operação
    # distinta: não pode disputar o mesmo operation_id HTTP com outra rota.
    movement_operation_id = "almox-%s-%d" % (
        device_id, id_movimento_local
    )
    receipt_operation_id = "almox-recebimento-%s-%d" % (
        device_id, id_movimento_local
    )
    payload_movimento = _payload_movimento(
        device_id, movimento, id_item_remoto, movement_operation_id
    )
    quantidade = float(
        pedido.get("quantidade_recebida")
        if pedido.get("quantidade_recebida") is not None
        else movimento["quantidade"]
    )
    custo_total = float(
        pedido.get("custo_total_recebido")
        if pedido.get("custo_total_recebido") is not None
        else movimento["valor_total"]
    )
    data_recebimento = str(
        pedido.get("recebido_em") or movimento["data"]
    )[:10]
    recebido_por = str(
        pedido.get("recebido_por") or movimento.get("usuario") or ""
    ).strip() or None
    payload = {
        "operation_id": receipt_operation_id,
        "data_recebimento": data_recebimento,
        "recebido_por": recebido_por,
        "quantidade_recebida": round(quantidade, 7),
        "custo_total_compra": round(custo_total, 2),
        "movimento": payload_movimento,
    }
    chave = "%s:%d" % (device_id, id_movimento_local)
    outbox.enfileirar(
        db, _TIPO_RECEBIMENTO, chave, payload,
        operation_id=receipt_operation_id
    )
    estado = outbox.obter(db, receipt_operation_id)
    if not estado:
        raise ErroPedidosAlmoxHTTP(
            "Não foi possível recuperar a operação persistida do recebimento."
        )
    if estado["status"] == "rejeitada":
        raise ErroPedidosAlmoxHTTP(
            "O recebimento local foi rejeitado pelo servidor (%s)."
            % (estado.get("ultimo_erro") or "erro permanente")
        )

    resposta = estado.get("resposta") or {}
    if estado["status"] != "confirmada":
        try:
            resposta = api.post(
                "admin/almox/pedidos/%d/receber/sincronizar" % int(remoto["id"]),
                estado["payload"],
                operation_id=receipt_operation_id,
            )
        except Exception as exc:
            codigo = _registrar_falha(db, receipt_operation_id, exc)
            raise ErroPedidosAlmoxHTTP(
                "Não foi possível sincronizar o recebimento do pedido #%d. "
                "O mesmo movimento continuará na fila local (%s)."
                % (id_local_pedido, codigo),
                status=getattr(exc, "status", None),
            ) from exc

    id_movimento_remoto = (
        resposta.get("id_movimento_mobile") if isinstance(resposta, dict) else None
    )
    if not id_movimento_remoto:
        outbox.registrar_tentativa(
            db, receipt_operation_id, "resposta_sem_movimento_remoto"
        )
        raise ErroPedidosAlmoxHTTP(
            "O servidor não retornou o ID remoto do movimento do pedido #%d."
            % id_local_pedido
        )

    pedido_remoto = _listar_pedido_remoto(
        api, device_id, id_local_pedido
    )
    if (
        pedido_remoto.get("status") != "recebido"
        or int(pedido_remoto.get("id_almox_movimento_desktop") or 0)
        != int(id_movimento_remoto)
        or int(pedido_remoto.get("id_movimento_desktop") or 0)
        != id_movimento_local
        or pedido_remoto.get("recebimento_operation_id") != receipt_operation_id
        or abs(float(pedido_remoto.get("quantidade_recebida") or 0) - quantidade) > 0.000001
        or abs(float(pedido_remoto.get("custo_total_recebido") or 0) - custo_total) > 0.009
    ):
        outbox.registrar_tentativa(
            db, receipt_operation_id, "conferencia_recebimento_divergente"
        )
        raise ErroPedidosAlmoxHTTP(
            "O recebimento foi aceito, mas a conferência do pedido remoto diverge do livro local."
        )

    resumo = {
        "id_pedido_mobile": int(remoto["id"]),
        "id_movimento_mobile": int(id_movimento_remoto),
        "operation_id_recebimento": receipt_operation_id,
        "operation_id_movimento": movement_operation_id,
        "quantidade_recebida": quantidade,
        "custo_total_recebido": custo_total,
        "saldo": resposta.get("saldo"),
        "aplicado_em": resposta.get("aplicado_em"),
    }
    outbox.confirmar(db, receipt_operation_id, resumo)
    # O movimento usa sua identidade própria na outbox geral do livro,
    # independentemente da identidade da operação que finalizou o pedido.
    _atualizar_status_local(
        db, id_movimento_local,
        operation_id=movement_operation_id,
        status="confirmada",
        remote_id=id_movimento_remoto,
    )
    _salvar_vinculo_pedido(
        db, id_local_pedido, device_id, str(remoto["pedido_operation_id"]),
        id_remoto=int(remoto["id"]),
        status="recebido",
        id_movimento=id_movimento_local,
        id_movimento_remoto=id_movimento_remoto,
    )
    return resumo


def sincronizar_pedidos_almox_http(db, api):
    """Replica pedidos e recebimentos locais sem aplicar um segundo delta no estoque.

    O recebimento envia o mesmo movimento imutável já gravado localmente. Depois
    da confirmação HTTP, o movimento local é marcado como sincronizado para que
    a rotina geral do livro não volte a enviá-lo.
    """
    usuario_atual = api.usuario_atual()
    usuario = usuario_atual.get("usuario") if isinstance(usuario_atual, dict) else None
    if not isinstance(usuario, dict) or usuario.get("perfil") != "admin":
        raise ErroPedidosAlmoxHTTP(
            "A sincronização de pedidos e recebimentos exige uma sessão Administrador."
        )

    _preparar_tabelas(db)
    catalogo = sincronizar_catalogo_almox_http(
        db, api, preservar_preco_remoto=True
    )
    if catalogo.get("erros"):
        raise ErroAlmoxHTTP(
            "Não foi possível resolver os itens do catálogo antes de sincronizar os pedidos."
        )
    vinculos = _vinculos_locais(db)
    device_id = _device_id(db)
    resultado = {
        "device_id": device_id,
        "pedidos_sincronizados": 0,
        "recebimentos_sincronizados": 0,
        "pendentes": 0,
        "conflitos": [],
        "erros": [],
        "cancelados_locais": 0,
    }

    for pedido in arep.listar(db):
        id_local = int(pedido["id_pedido"])
        if pedido["status"] == "cancelado":
            resultado["cancelados_locais"] += 1
            continue

        id_item_remoto = vinculos.get(int(pedido["id_item"]))
        if not id_item_remoto:
            resultado["erros"].append({
                "id_pedido": id_local,
                "erro": "Item sem vínculo remoto após sincronização do catálogo.",
            })
            resultado["pendentes"] += 1
            continue

        try:
            remoto = _sincronizar_criacao_pedido(
                db, api, device_id, pedido, id_item_remoto
            )
            if pedido["status"] == "recebido" and remoto.get("status") in ("pendente", "recebido"):
                _sincronizar_recebimento_pedido(
                    db, api, device_id, pedido, remoto, id_item_remoto
                )
                resultado["recebimentos_sincronizados"] += 1
            elif pedido["status"] == "pendente" and remoto.get("status") == "recebido":
                raise ErroPedidosAlmoxHTTP(
                    "O pedido #%d aparece recebido no servidor, mas continua pendente localmente.",
                    status=409,
                )
            resultado["pedidos_sincronizados"] += 1
        except Exception as exc:
            codigo = _codigo_erro(exc)
            _salvar_vinculo_pedido(
                db, id_local, device_id,
                "almox-pedido-%s-%d" % (device_id, id_local),
                id_remoto=(
                    _obter_vinculo_pedido(db, id_local) or {}
                ).get("id_pedido_mobile"),
                status=(
                    "conflito" if getattr(exc, "status", None) == 409
                    else "rejeitado" if getattr(exc, "status", None) in (400, 401, 403, 404, 413, 422)
                    else "pendente"
                ),
                codigo=codigo,
            )
            resultado["erros"].append({
                "id_pedido": id_local,
                "erro": str(exc),
                "codigo": codigo,
            })
            resultado["pendentes"] += 1
            if getattr(exc, "status", None) == 409:
                resultado["conflitos"].append({
                    "id_pedido": id_local,
                    "erro": str(exc),
                })

    return resultado
