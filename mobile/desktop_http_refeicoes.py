# -*- coding: utf-8 -*-
"""Cliente HTTP para relatório de refeições servidas e autorizações."""
from datetime import date
import uuid


class ErroRefeicoesHTTP(Exception):
    """O servidor devolveu um contrato inesperado para o relatório de refeições."""


def _validar_periodo(inicio, fim):
    try:
        inicio = date.fromisoformat(str(inicio)).isoformat()
        fim = date.fromisoformat(str(fim)).isoformat()
    except (TypeError, ValueError):
        raise ValueError("Informe um período válido no formato AAAA-MM-DD.") from None
    if fim < inicio:
        raise ValueError("A data final deve ser igual ou posterior à inicial.")
    return inicio, fim


def carregar_relatorio_refeicoes_http(api, inicio, fim):
    """Consulta serviços/custos e a lista global de autorizações ativas por HTTP."""
    inicio, fim = _validar_periodo(inicio, fim)
    relatorio = api.get(
        "refeicoes/relatorio",
        parametros={"inicio": inicio, "fim": fim},
    )
    if not isinstance(relatorio, dict):
        raise ErroRefeicoesHTTP("O servidor retornou um relatório de refeições inválido.")
    servicos = relatorio.get("servicos")
    custos = relatorio.get("custos")
    if not isinstance(servicos, list) or not isinstance(custos, dict):
        raise ErroRefeicoesHTTP("O relatório não contém serviços e custos válidos.")

    autorizacoes_resposta = api.get(
        "refeicoes/autorizacoes",
        parametros={"todos": "1", "situacao": "ativa"},
    )
    autorizacoes = (
        autorizacoes_resposta.get("autorizacoes")
        if isinstance(autorizacoes_resposta, dict)
        else None
    )
    if not isinstance(autorizacoes, list):
        raise ErroRefeicoesHTTP("O servidor retornou uma lista de autorizações inválida.")

    return {
        "inicio": inicio,
        "fim": fim,
        "servicos": servicos,
        "custos": custos,
        "autorizacoes": autorizacoes,
    }


def alterar_autorizacao_refeicao_http(api, id_autorizacao, situacao):
    """Encerra ou cancela uma autorização sem alterar serviços já registrados."""
    try:
        id_autorizacao = int(id_autorizacao)
    except (TypeError, ValueError):
        raise ValueError("Identificador de autorização inválido.") from None
    if id_autorizacao <= 0:
        raise ValueError("Identificador de autorização inválido.")
    situacao = str(situacao or "").strip().lower()
    if situacao not in ("encerrada", "cancelada"):
        raise ValueError("A autorização deve ser encerrada ou cancelada.")
    resultado = api.post(
        "refeicoes/autorizacoes/%d" % id_autorizacao,
        {"situacao": situacao},
        operation_id=uuid.uuid4().hex,
    )
    if not isinstance(resultado, dict) or resultado.get("situacao") != situacao:
        raise ErroRefeicoesHTTP("O servidor não confirmou a alteração da autorização.")
    return resultado
