# -*- coding: utf-8 -*-
"""Pedidos de Almoxarifado e relatórios de refeições via API HTTP."""
from datetime import date

from mobile import desktop_http_outbox as outbox
from mobile.api_client import ErroAPI, ErroTransporte


_TIPO_OUTBOX = "desktop_ga_almox"


class ErroGestaoAlimentarHTTP(Exception):
    """Falha ao consultar ou alterar dados operacionais via HTTP."""


def _exigir_admin(api):
    resposta = api.usuario_atual()
    usuario = resposta.get("usuario") if isinstance(resposta, dict) else None
    if not isinstance(usuario, dict) or usuario.get("perfil") != "admin":
        raise ErroGestaoAlimentarHTTP(
            "Esta operação exige sessão Administrador no servidor."
        )
    return usuario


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
    if status in (400, 403, 404, 409, 413, 422):
        outbox.rejeitar(db, operation_id, codigo)
    else:
        outbox.registrar_tentativa(db, operation_id, codigo)


def listar_pedidos_almox_http(api, apenas_pendentes=False):
    _exigir_admin(api)
    resposta = api.get("admin/almox/pedidos")
    pedidos = resposta.get("pedidos") if isinstance(resposta, dict) else None
    if not isinstance(pedidos, list):
        raise ErroGestaoAlimentarHTTP(
            "O servidor retornou uma lista de pedidos inválida."
        )
    if apenas_pendentes:
        pedidos = [p for p in pedidos if p.get("status") == "pendente"]
    return pedidos


def listar_prazos_almox_http(api):
    _exigir_admin(api)
    resposta = api.get("admin/almox/prazos")
    prazos = resposta.get("prazos") if isinstance(resposta, dict) else None
    if not isinstance(prazos, list):
        raise ErroGestaoAlimentarHTTP(
            "O servidor retornou uma lista de prazos inválida."
        )
    return prazos


def _processar_pedido_pendente(db, api, operacao):
    operation_id = operacao["operation_id"]
    payload = operacao.get("payload") or {}
    acao = payload.get("acao")
    try:
        if acao == "criar":
            corpo = {
                "id_item": int(payload["id_item"]),
                "qtd": payload["qtd"],
                "fornecedor": payload.get("fornecedor"),
                "observacao": payload.get("observacao"),
            }
            resposta = api.post(
                "admin/almox/pedidos",
                corpo,
                operation_id=operation_id,
            )
            pedido_id = resposta.get("id") if isinstance(resposta, dict) else None
            if not pedido_id:
                raise ErroGestaoAlimentarHTTP(
                    "O servidor não confirmou o ID do pedido."
                )
            outbox.confirmar(
                db, operation_id,
                {"id_pedido": int(pedido_id), "acao": "criar"},
            )
            return {"id": int(pedido_id), "status": "pendente"}
        if acao == "receber":
            pedido_id = int(payload["id_pedido"])
            resposta = api.post(
                "admin/almox/pedidos/%d/receber" % pedido_id,
                {"confirmar": True},
                operation_id=operation_id,
            )
            if not isinstance(resposta, dict) or not resposta.get("ok"):
                raise ErroGestaoAlimentarHTTP(
                    "O servidor não confirmou o recebimento do pedido."
                )
            outbox.confirmar(
                db, operation_id,
                {
                    "id_pedido": pedido_id,
                    "id_movimento": resposta.get("id_movimento"),
                    "saldo": resposta.get("saldo"),
                    "acao": "receber",
                },
            )
            return {
                "id": pedido_id,
                "status": "recebido",
                "saldo": resposta.get("saldo"),
            }
        outbox.rejeitar(db, operation_id, "acao_invalida")
        raise ErroGestaoAlimentarHTTP(
            "Há uma operação de pedido pendente com ação inválida."
        )
    except Exception as exc:
        if isinstance(exc, ErroGestaoAlimentarHTTP):
            outbox.registrar_tentativa(db, operation_id, "resposta_invalida")
            raise
        _registrar_falha(db, operation_id, exc)
        raise ErroGestaoAlimentarHTTP(
            "Não foi possível concluir a operação do pedido por HTTP. "
            "A operação permanece na fila local para retomada."
        ) from exc


def retomar_pedidos_almox_http(db, api):
    _exigir_admin(api)
    resultados = []
    for operacao in outbox.listar_pendentes(
        db, _TIPO_OUTBOX, limite=1000
    ):
        resultados.append(
            _processar_pedido_pendente(db, api, operacao)
        )
    return resultados


def criar_pedido_almox_http(
    db, api, id_item_remoto, quantidade, fornecedor=None, observacao=None
):
    _exigir_admin(api)
    try:
        quantidade = float(str(quantidade).strip().replace(",", "."))
        id_item_remoto = int(id_item_remoto)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Informe produto e quantidade válidos.") from None
    if quantidade <= 0:
        raise ValueError("A quantidade solicitada precisa ser maior que zero.")

    payload = {
        "acao": "criar",
        "id_item": id_item_remoto,
        "qtd": quantidade,
        "fornecedor": str(fornecedor or "").strip() or None,
        "observacao": str(observacao or "").strip() or None,
    }
    # A mesma intenção pendente (mesmo item e conteúdo) reutiliza o operation_id.
    # Depois de confirmada, um novo pedido igual é uma nova ação legítima.
    operation_id = outbox.enfileirar(
        db,
        _TIPO_OUTBOX,
        "novo_pedido:%d" % id_item_remoto,
        payload,
    )
    operacao = next(
        item for item in outbox.listar_pendentes(
            db, _TIPO_OUTBOX, "novo_pedido:%d" % id_item_remoto, limite=1000
        )
        if item["operation_id"] == operation_id
    )
    return _processar_pedido_pendente(db, api, operacao)


def receber_pedido_almox_http(db, api, id_pedido):
    _exigir_admin(api)
    id_pedido = int(id_pedido)
    if id_pedido <= 0:
        raise ValueError("Pedido inválido.")
    retomar_pedidos_almox_http(db, api)

    pedidos = listar_pedidos_almox_http(api, apenas_pendentes=False)
    pedido = next(
        (item for item in pedidos if int(item.get("id") or 0) == id_pedido),
        None,
    )
    if not pedido:
        raise ErroGestaoAlimentarHTTP("Pedido não encontrado no servidor.")
    if pedido.get("status") == "recebido":
        return {"id": id_pedido, "status": "ja_recebido"}
    if pedido.get("status") != "pendente":
        raise ErroGestaoAlimentarHTTP("O pedido não está pendente de recebimento.")

    payload = {"acao": "receber", "id_pedido": id_pedido}
    operation_id = outbox.enfileirar(
        db,
        _TIPO_OUTBOX,
        "receber_pedido:%d" % id_pedido,
        payload,
    )
    operacoes = outbox.listar_pendentes(
        db,
        _TIPO_OUTBOX,
        "receber_pedido:%d" % id_pedido,
        limite=100,
    )
    if not operacoes:
        # A operação já foi confirmada anteriormente. Não repetir o recebimento.
        return {"id": id_pedido, "status": "ja_confirmado"}
    operacao = next(
        (x for x in operacoes if x["operation_id"] == operation_id),
        operacoes[0],
    )
    return _processar_pedido_pendente(db, api, operacao)


def relatorio_refeicoes_servidas_http(api, inicio, fim):
    _exigir_admin(api)
    try:
        inicio = date.fromisoformat(str(inicio)).isoformat()
        fim = date.fromisoformat(str(fim)).isoformat()
    except (TypeError, ValueError):
        raise ValueError("Informe datas válidas no formato AAAA-MM-DD.") from None
    if fim < inicio:
        raise ValueError("A data final deve ser igual ou posterior à inicial.")
    resposta = api.get(
        "refeicoes/relatorio",
        parametros={"inicio": inicio, "fim": fim},
    )
    servicos = resposta.get("servicos") if isinstance(resposta, dict) else None
    custos = resposta.get("custos") if isinstance(resposta, dict) else None
    if not isinstance(servicos, list) or not isinstance(custos, dict):
        raise ErroGestaoAlimentarHTTP(
            "O servidor retornou um relatório de refeições inválido."
        )
    return {"inicio": inicio, "fim": fim, "servicos": servicos, "custos": custos}


def listar_autorizacoes_acompanhante_http(api, data=None):
    """Lista autorizações ativas dos pacientes atuais, consultando setor por setor."""
    _exigir_admin(api)
    data = date.fromisoformat(str(data or date.today().isoformat())).isoformat()
    exportacao = api.get("admin/exportar", parametros={"data": data})
    setores = exportacao.get("setores") if isinstance(exportacao, dict) else None
    if not isinstance(setores, list):
        raise ErroGestaoAlimentarHTTP(
            "O servidor não retornou a lista de setores para consultar autorizações."
        )
    autorizacoes = {}
    for setor in setores:
        id_setor = setor.get("id")
        if id_setor is None:
            continue
        resposta = api.get(
            "refeicoes/autorizacoes",
            parametros={"setor": int(id_setor), "data": data},
        )
        linhas = resposta.get("autorizacoes") if isinstance(resposta, dict) else None
        if not isinstance(linhas, list):
            raise ErroGestaoAlimentarHTTP(
                "O servidor retornou autorizações em formato inválido."
            )
        for item in linhas:
            autorizacoes[int(item["id_autorizacao"])] = item
    return list(autorizacoes.values())


def encerrar_autorizacao_acompanhante_http(api, id_autorizacao, situacao):
    _exigir_admin(api)
    situacao = str(situacao or "").strip().lower()
    if situacao not in ("cancelada", "encerrada"):
        raise ValueError("Situação de encerramento inválida.")
    id_autorizacao = int(id_autorizacao)
    return api.post(
        "refeicoes/autorizacoes/%d" % id_autorizacao,
        {"situacao": situacao},
        operation_id="desktop-refeicao-autorizacao-%d-%s" % (
            id_autorizacao, situacao
        ),
    )
