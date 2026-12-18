# -*- coding: utf-8 -*-
"""Publicação do Menu do Dia e consulta de produção via API HTTP."""
from datetime import date
import uuid

import integracao_mobile as im


class ErroMenuHTTP(Exception):
    """O servidor devolveu um contrato inesperado para menu/produção."""


def _periodo(inicio, fim):
    try:
        inicio = date.fromisoformat(str(inicio)).isoformat()
        fim = date.fromisoformat(str(fim)).isoformat()
    except (TypeError, ValueError):
        raise ValueError("Informe um período válido no formato AAAA-MM-DD.") from None
    if fim < inicio:
        raise ValueError("A data final deve ser igual ou posterior à inicial.")
    return inicio, fim


def publicar_menu_dia_http(db, api, data_iso, refeicao=None):
    """Envia snapshots do menu ao servidor; a versão e o horário são definidos no servidor."""
    payload = im.preparar_snapshots_menu_dia(db, data_iso, refeicao)
    resultado = api.post(
        "admin/menu-dia/publicar",
        payload,
        operation_id=uuid.uuid4().hex,
    )
    if not isinstance(resultado, dict) or not isinstance(resultado.get("publicacoes"), list):
        raise ErroMenuHTTP("O servidor retornou uma confirmação de publicação inválida.")
    return resultado


def importar_registros_producao_http(db, api, inicio, fim, limite=500):
    """Importa todo o intervalo por páginas e aplica a mesma regra de conflito do histórico local."""
    inicio, fim = _periodo(inicio, fim)
    try:
        limite = int(limite)
    except (TypeError, ValueError):
        raise ValueError("Limite de consulta inválido.") from None
    if not 1 <= limite <= 1000:
        raise ValueError("O limite deve estar entre 1 e 1000.")

    registros = []
    offset = 0
    total = None
    while True:
        resposta = api.get(
            "menu-dia/producao",
            parametros={
                "inicio": inicio,
                "fim": fim,
                "limite": limite,
                "offset": offset,
            },
        )
        pagina = resposta.get("registros") if isinstance(resposta, dict) else None
        if not isinstance(pagina, list):
            raise ErroMenuHTTP("O servidor retornou um histórico de produção inválido.")
        registros.extend(pagina)
        total = resposta.get("total", total)
        offset += len(pagina)
        if not resposta.get("mais"):
            break
        if not pagina:
            raise ErroMenuHTTP("A paginação do histórico de produção não avançou.")

    resultado = im.importar_registros_producao_dados(db, registros)
    resultado["consultados_no_servidor"] = (
        int(total) if total is not None else len(registros)
    )
    resultado["inicio"] = inicio
    resultado["fim"] = fim
    return resultado
