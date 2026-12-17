# -*- coding: utf-8 -*-
"""Leitura HTTP autenticada das transferências operacionais do Mobile."""
from datetime import date

import integracao_mobile as im


class ErroTransferenciasHTTP(Exception):
    """Falha ao consultar transferências móveis pela API HTTP."""


def importar_movimentos_cozinha_http(db, api, inicio, fim, limite=1000):
    """Importa o intervalo completo por páginas sem abrir o banco SQLite do servidor."""
    try:
        inicio = date.fromisoformat(str(inicio)).isoformat()
        fim = date.fromisoformat(str(fim)).isoformat()
    except (TypeError, ValueError):
        raise ValueError("Informe as datas no formato AAAA-MM-DD.") from None
    if fim < inicio:
        raise ValueError("A data final deve ser igual ou posterior à data inicial.")
    try:
        limite = int(limite)
    except (TypeError, ValueError):
        raise ValueError("Limite de consulta inválido.") from None
    if not 1 <= limite <= 1000:
        raise ValueError("O limite deve estar entre 1 e 1000.")

    linhas = []
    offset = 0
    total = None
    while True:
        resposta = api.get(
            "admin/movimentos/transferencias",
            parametros={
                "inicio": inicio,
                "fim": fim,
                "limite": limite,
                "offset": offset,
            },
        )
        pagina = resposta.get("movimentos") if isinstance(resposta, dict) else None
        if not isinstance(pagina, list):
            raise ErroTransferenciasHTTP(
                "O servidor retornou uma lista de transferências inválida."
            )
        linhas.extend(pagina)
        total = resposta.get("total", total)
        offset += len(pagina)
        if not resposta.get("mais"):
            break
        if not pagina:
            raise ErroTransferenciasHTTP(
                "A paginação do servidor não avançou; a importação foi interrompida."
            )

    resultado = im.importar_movimentos_cozinha_dados(
        db, linhas, inicio, fim
    )
    resultado["consultados_no_servidor"] = (
        int(total) if total is not None else len(linhas)
    )
    return resultado
