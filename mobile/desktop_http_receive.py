# -*- coding: utf-8 -*-
"""Recebimento e revisão de alterações mobile por HTTP no desktop.

O módulo consulta somente a API v1. O banco SQLite operacional do servidor
nunca é aberto pelo desktop. Decisões de correções são persistidas no outbox
antes do POST e só alteram o mapa local depois de confirmadas no servidor.
"""
from datetime import date
from contextlib import closing

import integracao_mobile as im
import mapa_db
from mobile import desktop_http_outbox as outbox
from mobile.api_client import ErroAPI, ErroTransporte


_TIPO_DECISAO = "desktop_decisao_correcao"


class ErroRecepcaoHTTP(Exception):
    """Falha ao consultar ou importar o snapshot remoto."""

    def __init__(self, mensagem, status=None):
        self.status = status
        super().__init__(str(mensagem))


class ConflitoDecisaoRemota(ErroRecepcaoHTTP):
    """A correção foi decidida remotamente com ação oposta à escolhida no desktop."""


def _validar_data(valor):
    try:
        return date.fromisoformat(str(valor)).isoformat()
    except (TypeError, ValueError):
        raise ValueError("Informe a data no formato AAAA-MM-DD.") from None


def _validar_exportacao(dados, data_iso):
    if not isinstance(dados, dict) or dados.get("esquema") != 4:
        raise ErroRecepcaoHTTP("O servidor retornou um snapshot incompatível; esperado esquema 4.")
    if dados.get("data") != data_iso:
        raise ErroRecepcaoHTTP("O servidor retornou um snapshot de outra data.")
    obrigatorios = (
        "setores", "leitos", "mapa", "correcoes_pendentes",
        "refeicoes", "estoque", "movimentos", "itens",
    )
    for campo in obrigatorios:
        if not isinstance(dados.get(campo), list):
            raise ErroRecepcaoHTTP("O snapshot remoto não contém uma lista válida em '%s'." % campo)
    return dados


def _codigo_erro(exc):
    status = getattr(exc, "status", None)
    if status is not None:
        return "http_%d" % int(status)
    if isinstance(exc, (ErroTransporte, TimeoutError, OSError)):
        return "falha_transporte"
    if isinstance(exc, ErroRecepcaoHTTP):
        return "falha_local"
    return "falha_requisicao"


def _correcoes_por_status(api, status):
    resposta = api.get("nutri/correcoes", parametros={"status": status})
    itens = resposta.get("correcoes") if isinstance(resposta, dict) else None
    if not isinstance(itens, list):
        raise ErroRecepcaoHTTP("O servidor retornou uma lista de decisões em formato inesperado.")
    return {int(item["id"]): item for item in itens if item.get("id") is not None}


def _confirmar_estado_remoto(api, id_correcao, acao):
    """Resolve HTTP 404 consultando o estado final, inclusive decisão feita na web."""
    aprovadas = _correcoes_por_status(api, "aprovada")
    recusadas = _correcoes_por_status(api, "recusada")
    if id_correcao in aprovadas:
        estado = "aprovar"
    elif id_correcao in recusadas:
        estado = "recusar"
    else:
        return "ausente"
    return "igual" if estado == acao else "oposta"


def _ja_marcada_localmente(db, proposta):
    with closing(mapa_db.conectar(db)) as c:
        return bool(c.execute(
            """SELECT 1 FROM Mobile_Visto
               WHERE data=? AND setor=? AND leito=? AND assinatura=?""",
            (
                proposta["data"],
                proposta["setor"],
                proposta["leito"],
                proposta["assinatura"],
            ),
        ).fetchone())


def _local_reflete_aprovacao(db, proposta):
    """Distingue aprovação já aplicada de uma proposta apenas marcada como vista."""
    with closing(mapa_db.conectar(db)) as conexao:
        id_leito = im._achar_leito(
            conexao, proposta["setor"], proposta["leito"]
        )
    if not id_leito:
        return False
    registro = mapa_db.obter_registro(db, proposta["data"], id_leito)
    if proposta.get("tipo") == "liberar":
        return registro is None or not registro.get("nome_paciente")
    if not registro:
        return False

    valores = proposta.get("mobile") or {}
    campos = proposta.get("campos") or []
    for campo in campos:
        esperado = valores.get(campo)
        if im._cmp(campo, registro.get(campo)) != im._cmp(campo, esperado):
            return False
    return bool(campos)


def _aplicar_localmente(db, proposta, acao, criterio_idoso="lipschitz", lms=None):
    """Conclui a parte local uma única vez depois da decisão confirmada no servidor."""
    if acao == "aprovar" and _local_reflete_aprovacao(db, proposta):
        return {"aplicados": 0, "ignorados": 0, "ja_concluida": True}
    if acao == "recusar" and _ja_marcada_localmente(db, proposta):
        return {"aplicados": 0, "ignorados": 0, "ja_concluida": True}

    if acao == "aprovar":
        resultado = im.aplicar_mapa(
            db, [proposta], mobile_db=None,
            criterio_idoso=criterio_idoso, lms=lms,
        )
        if resultado.get("erros") or resultado.get("aplicados") != 1:
            raise ErroRecepcaoHTTP(
                "A decisão foi confirmada no servidor, mas não foi possível aplicar "
                "a proposta ao mapa local: %s" % "; ".join(resultado.get("erros") or [])
            )
        return {"aplicados": 1, "ignorados": 0, "ja_concluida": False}

    proposta_local = dict(proposta)
    proposta_local.pop("id_correcao", None)
    im.ignorar_mapa(db, [proposta_local], mobile_db=None)
    return {"aplicados": 0, "ignorados": 1, "ja_concluida": False}


def _processar_operacao(db, api, operacao, criterio_idoso="lipschitz", lms=None):
    payload = operacao.get("payload") or {}
    id_correcao = int(payload.get("id_correcao") or 0)
    acao = str(payload.get("acao") or "")
    proposta = payload.get("proposta")

    if id_correcao <= 0 or acao not in ("aprovar", "recusar") or not isinstance(proposta, dict):
        outbox.rejeitar(db, operacao["operation_id"], "payload_invalido")
        raise ErroRecepcaoHTTP("A operação pendente de revisão contém dados inválidos.")

    try:
        api.post(
            "nutri/correcoes/%d" % id_correcao,
            {"acao": acao},
            operation_id=operacao["operation_id"],
        )
    except ErroAPI as exc:
        if exc.status != 404:
            raise
        estado = _confirmar_estado_remoto(api, id_correcao, acao)
        if estado == "oposta":
            outbox.rejeitar(db, operacao["operation_id"], "decisao_conflitante")
            raise ConflitoDecisaoRemota(
                "A correção %d já foi decidida no servidor com ação oposta; "
                "o mapa local não foi alterado." % id_correcao
            ) from None
        if estado == "ausente":
            outbox.rejeitar(db, operacao["operation_id"], "correcao_inexistente")
            raise ErroRecepcaoHTTP(
                "A correção %d não existe mais no servidor." % id_correcao
            ) from None
        # O estado remoto já corresponde à decisão solicitada. Prossegue para
        # completar o mapa local após uma decisão feita por outro painel ou
        # uma resposta HTTP perdida.

    resultado_local = _aplicar_localmente(
        db, proposta, acao, criterio_idoso=criterio_idoso, lms=lms
    )
    outbox.confirmar(
        db,
        operacao["operation_id"],
        {
            "id_correcao": id_correcao,
            "acao": acao,
            "local": resultado_local,
        },
    )
    return {
        "id_correcao": id_correcao,
        "acao": acao,
        "operation_id": operacao["operation_id"],
        **resultado_local,
    }


def processar_decisoes_pendentes_http(
    db, api, criterio_idoso="lipschitz", lms=None, limite=100
):
    """Retoma decisões que aguardam confirmação, preservando seu operation_id."""
    im.garantir_tabelas(db)
    pendentes = outbox.listar_pendentes(db, _TIPO_DECISAO, limite=limite)
    confirmadas, erros = [], []
    for operacao in pendentes:
        try:
            confirmadas.append(
                _processar_operacao(
                    db, api, operacao,
                    criterio_idoso=criterio_idoso, lms=lms,
                )
            )
        except ConflitoDecisaoRemota as exc:
            erros.append({
                "operation_id": operacao["operation_id"],
                "erro": str(exc),
                "conflito": True,
            })
        except Exception as exc:
            outbox.registrar_tentativa(
                db, operacao["operation_id"], _codigo_erro(exc)
            )
            erros.append({
                "operation_id": operacao["operation_id"],
                "erro": str(exc),
                "conflito": False,
            })
    return {
        "confirmadas": confirmadas,
        "erros": erros,
        "pendentes": len(outbox.listar_pendentes(db, _TIPO_DECISAO, limite=limite)),
    }


def receber_snapshot_http(db, api, data_iso):
    """Baixa snapshot e correções por HTTP e atualiza somente caches auxiliares locais.

    A função não aplica propostas de mapa. Elas são devolvidas à interface para
    revisão humana. Decisões locais pendentes são retomadas antes da nova leitura.
    """
    data_iso = _validar_data(data_iso)
    im.garantir_tabelas(db)
    decisoes = processar_decisoes_pendentes_http(db, api)

    try:
        exportacao = api.get(
            "admin/exportar",
            parametros={"data": data_iso},
        )
    except Exception as exc:
        raise ErroRecepcaoHTTP(
            "Não foi possível consultar o snapshot administrativo por HTTP: %s" % exc,
            status=getattr(exc, "status", None),
        ) from exc

    exportacao = _validar_exportacao(exportacao, data_iso)
    refeicoes = im.importar_refeicoes(db, exportacao)
    estoque, movimentos = im.importar_estoque(db, exportacao)
    propostas = im.propostas_mapa(db, exportacao)

    return {
        "data": data_iso,
        "exportacao": exportacao,
        "propostas": propostas,
        "refeicoes_importadas": refeicoes,
        "estoque_importado": estoque,
        "movimentos_importados": movimentos,
        "decisoes": decisoes,
    }


def _enfileirar_decisao(db, proposta, acao):
    id_correcao = int(proposta.get("id_correcao") or 0)
    if id_correcao <= 0:
        raise ValueError("A proposta não possui identificador de correção.")
    chave = "correcao:%d" % id_correcao
    payload = {
        "id_correcao": id_correcao,
        "acao": acao,
        "proposta": proposta,
    }
    existentes = outbox.listar_pendentes(
        db, _TIPO_DECISAO, chave, limite=10
    )
    if existentes:
        primeira = existentes[0]
        if primeira.get("payload") != payload:
            raise ErroRecepcaoHTTP(
                "A correção %d já possui outra decisão pendente. "
                "Conecte ao servidor e retome a fila antes de escolher novamente."
                % id_correcao
            )
        return primeira["operation_id"]
    return outbox.enfileirar(db, _TIPO_DECISAO, chave, payload)


def decidir_propostas_http(
    db, api, propostas, acao, criterio_idoso="lipschitz", lms=None
):
    """Aprova/recusa propostas no servidor e só então finaliza a cópia local.

    Propostas de mapa sem id_correcao são diferenças de snapshot e continuam
    sendo aplicadas/ignoradas localmente, sem criar decisão remota.
    """
    im.garantir_tabelas(db)
    if acao not in ("aprovar", "recusar"):
        raise ValueError("Ação de decisão inválida.")
    if not isinstance(propostas, list):
        raise ValueError("Selecione uma lista válida de propostas.")

    retomar = processar_decisoes_pendentes_http(
        db, api, criterio_idoso=criterio_idoso, lms=lms
    )
    if retomar["pendentes"]:
        return {
            "aplicados": 0,
            "ignorados": 0,
            "decisoes_confirmadas": len(retomar["confirmadas"]),
            "pendentes": retomar["pendentes"],
            "erros": retomar["erros"] or [{
                "erro": "Ainda existem decisões remotas aguardando confirmação."
            }],
        }

    aplicados = ignorados = decisoes_confirmadas = 0
    erros = []
    for proposta in propostas:
        try:
            id_correcao = proposta.get("id_correcao")
            if id_correcao:
                operation_id = _enfileirar_decisao(db, proposta, acao)
                operacao = outbox.obter(db, operation_id)
                resultado = _processar_operacao(
                    db, api, operacao,
                    criterio_idoso=criterio_idoso, lms=lms,
                )
                aplicados += int(resultado.get("aplicados", 0))
                ignorados += int(resultado.get("ignorados", 0))
                decisoes_confirmadas += 1
            else:
                resultado = _aplicar_localmente(
                    db, proposta, acao,
                    criterio_idoso=criterio_idoso, lms=lms,
                )
                aplicados += int(resultado.get("aplicados", 0))
                ignorados += int(resultado.get("ignorados", 0))
        except Exception as exc:
            operation_id = None
            if proposta.get("id_correcao"):
                pendentes = outbox.listar_pendentes(
                    db, _TIPO_DECISAO,
                    "correcao:%d" % int(proposta["id_correcao"]),
                    limite=1,
                )
                if pendentes:
                    operation_id = pendentes[0]["operation_id"]
                    outbox.registrar_tentativa(
                        db, operation_id, _codigo_erro(exc)
                    )
            erros.append({
                "id_correcao": proposta.get("id_correcao"),
                "setor": proposta.get("setor"),
                "leito": proposta.get("leito"),
                "erro": str(exc),
                "operation_id": operation_id,
                "status": getattr(exc, "status", None),
            })

    return {
        "aplicados": aplicados,
        "ignorados": ignorados,
        "decisoes_confirmadas": decisoes_confirmadas,
        "pendentes": len(outbox.listar_pendentes(db, _TIPO_DECISAO, limite=1000)),
        "erros": erros,
    }


def resumo_decisoes_http(db):
    """Contagem da fila remota de decisões, sem expor payloads clínicos."""
    return {
        "pendentes": len(outbox.listar_pendentes(db, _TIPO_DECISAO, limite=1000)),
    }
