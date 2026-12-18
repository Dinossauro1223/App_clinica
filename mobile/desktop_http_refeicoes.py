# -*- coding: utf-8 -*-
"""Cliente HTTP para relatório de refeições servidas e autorizações."""
from datetime import date, time
from decimal import Decimal, InvalidOperation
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



_PUBLICOS_JANELAS = frozenset({"paciente", "funcionario"})
_PUBLICOS_PRECOS = frozenset({"paciente", "funcionario", "acompanhante"})
_REFEICOES_CONFIG = frozenset({
    "desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"
})


def listar_janelas_refeicoes_http(api):
    """Obtém as janelas de distribuição sem abrir o SQLite operacional."""
    resposta = api.get("refeicoes/janelas")
    janelas = resposta.get("janelas") if isinstance(resposta, dict) else None
    if not isinstance(janelas, list):
        raise ErroRefeicoesHTTP("O servidor retornou uma lista de janelas inválida.")
    resultado = []
    for item in janelas:
        if not isinstance(item, dict):
            raise ErroRefeicoesHTTP("O servidor retornou uma janela em formato inválido.")
        publico = str(item.get("publico") or "").strip().lower()
        refeicao = str(item.get("refeicao") or "").strip().lower()
        if publico not in _PUBLICOS_JANELAS or refeicao not in _REFEICOES_CONFIG:
            raise ErroRefeicoesHTTP("O servidor retornou uma janela sem público/refeição reconhecido.")
        resultado.append(dict(item))
    return resultado


def salvar_janela_refeicao_http(api, publico, refeicao, inicio=None, fim=None):
    """Cria, atualiza ou remove uma janela por API HTTP v1."""
    publico = str(publico or "").strip().lower()
    refeicao = str(refeicao or "").strip().lower()
    if publico not in _PUBLICOS_JANELAS or refeicao not in _REFEICOES_CONFIG:
        raise ValueError("Selecione um público e uma refeição válidos.")
    inicio = str(inicio or "").strip()
    fim = str(fim or "").strip()
    if bool(inicio) != bool(fim):
        raise ValueError("Preencha início e fim ou deixe os dois campos vazios.")
    dados = {"publico": publico, "refeicao": refeicao}
    if inicio and fim:
        try:
            hora_inicio = time.fromisoformat(inicio)
            hora_fim = time.fromisoformat(fim)
        except ValueError:
            raise ValueError("Informe os horários no formato HH:MM.") from None
        if hora_inicio >= hora_fim:
            raise ValueError("O início deve ser anterior ao fim.")
        dados.update({"inicio": inicio, "fim": fim})
    return api.post(
        "refeicoes/janelas",
        dados,
        operation_id=uuid.uuid4().hex,
    )


def listar_precos_refeicoes_http(api):
    """Obtém os custos por refeição e público pela API HTTP."""
    resposta = api.get("refeicoes/precos")
    precos = resposta.get("precos") if isinstance(resposta, dict) else None
    if not isinstance(precos, list):
        raise ErroRefeicoesHTTP("O servidor retornou uma lista de preços inválida.")
    resultado = []
    for item in precos:
        if not isinstance(item, dict):
            raise ErroRefeicoesHTTP("O servidor retornou um preço em formato inválido.")
        publico = str(item.get("publico") or "").strip().lower()
        refeicao = str(item.get("refeicao") or "").strip().lower()
        if publico not in _PUBLICOS_PRECOS or refeicao not in _REFEICOES_CONFIG:
            raise ErroRefeicoesHTTP("O servidor retornou um preço sem público/refeição reconhecido.")
        resultado.append(dict(item))
    return resultado


def salvar_preco_refeicao_http(api, publico, refeicao, valor_unitario=None):
    """Cria, atualiza ou remove o custo por porção pela API HTTP v1."""
    publico = str(publico or "").strip().lower()
    refeicao = str(refeicao or "").strip().lower()
    if publico not in _PUBLICOS_PRECOS or refeicao not in _REFEICOES_CONFIG:
        raise ValueError("Selecione um público e uma refeição válidos.")
    texto = str(valor_unitario or "").strip().replace(",", ".")
    valor = None
    if texto:
        try:
            valor_decimal = Decimal(texto)
        except InvalidOperation:
            raise ValueError("Informe um custo numérico válido.") from None
        if not valor_decimal.is_finite() or valor_decimal < 0:
            raise ValueError("O custo não pode ser negativo ou inválido.")
        valor = format(valor_decimal, "f")
    return api.post(
        "refeicoes/precos",
        {"publico": publico, "refeicao": refeicao, "valor_unitario": valor},
        operation_id=uuid.uuid4().hex,
    )
