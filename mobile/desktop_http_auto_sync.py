# -*- coding: utf-8 -*-
"""Sincronização automática desktop ↔ servidor exclusivamente pela API HTTP v1.

O serviço envia o mapa/catálogo por HTTP, recebe o snapshot do dia e atualiza
caches auxiliares. Propostas clínicas são apenas contadas e devolvidas para
revisão humana; nenhuma correção é aprovada automaticamente.
"""
from datetime import date

from mobile.desktop_http_receive import receber_snapshot_http
from mobile.desktop_http_sync import enviar_mapa_http


def _data_iso(valor):
    try:
        return date.fromisoformat(str(valor)).isoformat()
    except (TypeError, ValueError):
        raise ValueError("Informe uma data válida no formato AAAA-MM-DD.") from None


def sincronizar_automaticamente_http(db, api, data_iso):
    """Envia catálogo/mapa e recebe o snapshot sem abrir o SQLite do servidor.

    A sessão precisa ser autenticada como Administrador. Falhas de transporte
    são propagadas ao chamador; operações POST incertas permanecem no outbox.
    """
    data_iso = _data_iso(data_iso)

    envio = enviar_mapa_http(db, api, data_iso)
    recebimento = receber_snapshot_http(db, api, data_iso)

    propostas = recebimento.get("propostas") or []
    exportacao = recebimento.get("exportacao") or {}
    correcoes = exportacao.get("correcoes_pendentes") or []
    outras_correcoes = [
        item for item in correcoes
        if str(item.get("tipo") or "") != "mapa"
    ]

    setores = envio.get("setores") or []
    decisoes = recebimento.get("decisoes") or {}

    return {
        "via_http": True,
        "data": data_iso,
        "leitos_enviados": sum(int(item.get("leitos") or 0) for item in setores),
        "leitos_confirmados": sum(int(item.get("confirmados") or 0) for item in setores),
        "leitos_divergentes": sum(int(item.get("divergentes") or 0) for item in setores),
        "setores_sem_mudancas": sum(
            1 for item in setores if item.get("sem_mudancas")
        ),
        "propostas_mapa": len(propostas),
        "outras_correcoes": len(outras_correcoes),
        "revisoes_pendentes": len(propostas) + len(outras_correcoes),
        "refeicoes_importadas": int(recebimento.get("refeicoes_importadas") or 0),
        "itens_estoque_importados": int(recebimento.get("estoque_importado") or 0),
        "movimentos_importados": int(recebimento.get("movimentos_importados") or 0),
        "decisoes_retomas": len(decisoes.get("confirmadas") or []),
        "decisoes_pendentes": int(decisoes.get("pendentes") or 0),
        "decisoes_com_erro": len(decisoes.get("erros") or []),
    }
