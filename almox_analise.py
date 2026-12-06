# -*- coding: utf-8 -*-
"""Indicadores do almoxarifado e Curva ABC por período, com custo histórico dos movimentos."""
from __future__ import annotations

import calendar
from collections import defaultdict
from contextlib import closing
from datetime import date, timedelta

import almox_db as adb


def periodo_datas(tipo, selecao, hoje=None):
    """Converte semana, mês ou ano em um intervalo ISO inclusivo."""
    hoje = hoje or date.today()
    tipo = str(tipo or "").strip().lower()
    texto = str(selecao or "").strip()
    if tipo in ("semana", "semanal"):
        try:
            ancora = date.fromisoformat(texto)
        except ValueError as exc:
            raise ValueError("Informe uma data válida para localizar a semana.") from exc
        inicio = ancora - timedelta(days=ancora.weekday())
        fim = inicio + timedelta(days=6)
    elif tipo in ("mes", "mês", "mensal"):
        try:
            ano, mes = map(int, texto.split("-"))
            if not 1 <= mes <= 12:
                raise ValueError
            inicio = date(ano, mes, 1)
        except (ValueError, TypeError) as exc:
            raise ValueError("Selecione o mês no formato AAAA-MM.") from exc
        fim = date(ano, mes, calendar.monthrange(ano, mes)[1])
    elif tipo in ("ano", "anual"):
        try:
            ano = int(texto)
            if ano < 1900 or ano > 2200:
                raise ValueError
        except (ValueError, TypeError) as exc:
            raise ValueError("Selecione um ano válido.") from exc
        inicio, fim = date(ano, 1, 1), date(ano, 12, 31)
    else:
        raise ValueError("Período inválido. Use semana, mês ou ano.")
    return inicio.isoformat(), fim.isoformat()


def meses_disponiveis(db, hoje=None):
    """Competências encontradas nos movimentos, incluindo o mês atual."""
    hoje = hoje or date.today()
    with closing(adb.conectar(db)) as c:
        meses = {r[0] for r in c.execute("SELECT DISTINCT substr(data,1,7) FROM Almox_Movimentos")}
    meses.add(hoje.strftime("%Y-%m"))
    return sorted((m for m in meses if m), reverse=True)


def anos_disponiveis(db, hoje=None):
    """Anos com movimentação, incluindo o ano atual."""
    hoje = hoje or date.today()
    with closing(adb.conectar(db)) as c:
        anos = {int(r[0]) for r in c.execute("SELECT DISTINCT substr(data,1,4) FROM Almox_Movimentos")}
    anos.add(hoje.year)
    return sorted(anos, reverse=True)


def _linha_agregada(agregado, id_item, nome, unidade):
    """Mantém identidades distintas mesmo quando nome e unidade parecem semelhantes."""
    chave = int(id_item)
    if chave not in agregado:
        agregado[chave] = {
            "id_item": chave, "nome": nome, "unidade": unidade,
            "quantidade": 0.0, "custo": 0.0, "movimentos": 0
        }
    return agregado[chave]


def analisar_periodo(db, inicio, fim):
    """Agrega compras, consumo, perdas e ajustes; estornos revertem a classe do movimento original.

    A classificação ABC usa o custo líquido histórico de consumo, nunca o preço atual do cadastro.
    A categoria do item é a categoria atualmente cadastrada no almoxarifado.
    """
    inicio, fim = adb._data(inicio), adb._data(fim)
    with closing(adb.conectar(db)) as c:
        movimentos = [dict(r) for r in c.execute(
            """SELECT m.*, i.nome AS item, i.unidade, COALESCE(i.categoria,'Outros') AS categoria,
                      origem.motivo AS motivo_original, origem.operacao AS operacao_original
               FROM Almox_Movimentos m
               JOIN Almox_Itens i ON i.id_item=m.id_item
               LEFT JOIN Almox_Movimentos origem ON origem.id_movimento=m.id_estorno_de
               WHERE m.data BETWEEN ? AND ?
               ORDER BY m.data,m.hora,m.id_movimento""",
            (inicio, fim)
        )]

    entradas_categoria = defaultdict(lambda: {"nome": "", "quantidade": 0.0, "custo": 0.0, "movimentos": 0})
    consumo_categoria = defaultdict(lambda: {"nome": "", "quantidade": 0.0, "custo": 0.0, "movimentos": 0})
    perdas_categoria = defaultdict(lambda: {"nome": "", "quantidade": 0.0, "custo": 0.0, "movimentos": 0})
    itens = {}
    custos_dia = defaultdict(float)
    ajustes_liquidos = 0.0
    contagens = {"entradas": 0, "consumos": 0, "perdas": 0, "ajustes": 0, "estornos": 0}

    for movimento in movimentos:
        estorno = movimento["motivo"] == "estorno"
        motivo = movimento["motivo_original"] if estorno else movimento["motivo"]
        operacao = movimento["operacao_original"] if estorno else movimento["operacao"]
        if not motivo or not operacao:
            continue
        sinal = -1.0 if estorno else 1.0
        quantidade = float(movimento["quantidade"] or 0) * sinal
        custo = float(movimento["valor_total"] or 0) * sinal
        categoria = movimento["categoria"] or "Outros"
        unidade = movimento["unidade"] or ""
        nome = movimento["item"] or "Item sem nome"

        if estorno:
            contagens["estornos"] += 1
        if motivo == "compra" and operacao == "entrada":
            destino = entradas_categoria[categoria]
            destino["nome"] = categoria
            destino["quantidade"] += quantidade
            destino["custo"] += custo
            destino["movimentos"] += int(sinal)
            contagens["entradas"] += int(sinal)
        elif motivo == "consumo" and operacao == "saida":
            destino = consumo_categoria[categoria]
            destino["nome"] = categoria
            destino["quantidade"] += quantidade
            destino["custo"] += custo
            destino["movimentos"] += int(sinal)
            item = _linha_agregada(itens, movimento["id_item"], nome, unidade)
            item["quantidade"] += quantidade
            item["custo"] += custo
            item["movimentos"] += int(sinal)
            custos_dia[movimento["data"]] += custo
            contagens["consumos"] += int(sinal)
        elif motivo == "perda" and operacao == "saida":
            destino = perdas_categoria[categoria]
            destino["nome"] = categoria
            destino["quantidade"] += quantidade
            destino["custo"] += custo
            destino["movimentos"] += int(sinal)
            contagens["perdas"] += int(sinal)
        elif motivo == "ajuste":
            fator_operacao = 1.0 if operacao == "entrada" else -1.0
            ajustes_liquidos += custo * fator_operacao * sinal
            contagens["ajustes"] += int(sinal)

    def valores_positivos(grupo):
        return sorted(
            [dict(x) for x in grupo.values() if x["custo"] > 0.000001 or x["quantidade"] > 0.000001],
            key=lambda x: (x["custo"], x["quantidade"], x["nome"].casefold()),
            reverse=True,
        )

    entradas = valores_positivos(entradas_categoria)
    consumo = valores_positivos(consumo_categoria)
    perdas = valores_positivos(perdas_categoria)
    itens_mais_usados = sorted(
        [dict(x) for x in itens.values() if x["movimentos"] > 0 and x["quantidade"] > 0],
        key=lambda x: (x["movimentos"], x["custo"], x["nome"].casefold()),
        reverse=True,
    )[:12]

    base_abc = sorted(
        [dict(x) for x in itens.values() if x["quantidade"] > 0 and x["custo"] >= 0],
        key=lambda x: (x["custo"], x["quantidade"], x["nome"].casefold()),
        reverse=True,
    )
    total_abc = sum(max(0.0, x["custo"]) for x in base_abc)
    acumulado = 0.0
    abc = []
    for item in base_abc:
        valor = max(0.0, item["custo"])
        classe_base = acumulado / total_abc if total_abc > 0 else 1.0
        classe = "A" if classe_base < 0.80 else "B" if classe_base < 0.95 else "C"
        acumulado += valor
        abc.append({
            **item,
            "custo": round(valor, 2),
            "percentual": round((100.0 * valor / total_abc) if total_abc > 0 else 0.0, 2),
            "acumulado": round((100.0 * acumulado / total_abc) if total_abc > 0 else 0.0, 2),
            "classe": classe,
        })

    # Os indicadores monetários consideram os agregadores líquidos completos.
    # Um estorno em competência posterior pode deixar o total negativo; não deve
    # desaparecer só porque a categoria não tem saldo positivo para o gráfico.
    custo_entradas = sum(x["custo"] for x in entradas_categoria.values())
    custo_consumo = sum(x["custo"] for x in consumo_categoria.values())
    custo_perdas = sum(x["custo"] for x in perdas_categoria.values())
    valor_estornos = sum(
        float(m["valor_total"] or 0) for m in movimentos if m["motivo"] == "estorno"
    )
    return {
        "inicio": inicio, "fim": fim,
        "totais": {
            "entradas": round(custo_entradas, 2),
            "consumo": round(custo_consumo, 2),
            "perdas": round(custo_perdas, 2),
            "ajustes_liquidos": round(ajustes_liquidos, 2),
            "movimentos_entrada": max(0, contagens["entradas"]),
            "movimentos_consumo": max(0, contagens["consumos"]),
            "movimentos_perda": max(0, contagens["perdas"]),
            "movimentos_ajuste": max(0, contagens["ajustes"]),
            "estornos": contagens["estornos"],
            "estornos_valor": round(valor_estornos, 2),
        },
        "entradas_categoria": entradas,
        "consumo_categoria": consumo,
        "perdas_categoria": perdas,
        "itens_mais_usados": itens_mais_usados,
        "custos_dia": [
            {"nome": data[8:10] + "/" + data[5:7], "data": data, "custo": round(valor, 2)}
            for data, valor in sorted(custos_dia.items()) if valor > 0.000001
        ],
        "curva_abc": abc,
        "total_abc": round(total_abc, 2),
    }


def especificar_graficos(resumo, periodo_label):
    """Agrupa gráficos simples de entradas, frequência de consumo, custos e perdas."""
    verde = "#4caf50"
    azul = "#1565c0"
    laranja = "#ef6c00"
    cinza = "#78909c"

    def barras(titulo, descricao, linhas, total, cor, rotulo, formato=None):
        linhas = [
            {"nome": x["nome"], "valor": round(float(x["valor"]), 2), "cor": x.get("cor", cor)}
            for x in linhas if float(x["valor"]) > 0
        ]
        if not linhas:
            return {
                "tipo": "vazio", "titulo": titulo, "periodo": periodo_label,
                "mensagem": "Sem registros deste tipo no período selecionado.", "descricao": descricao,
            }
        return {
            "tipo": "barras_h", "titulo": titulo, "periodo": periodo_label,
            "descricao": descricao, "itens": linhas, "total": max(float(total), 0.000001),
            "cor": cor, "rotulo_x": rotulo, **({"formato": formato} if formato else {}),
        }

    entradas = [
        {"nome": x["nome"], "valor": x["custo"]}
        for x in resumo["entradas_categoria"]
    ]
    mais_usados = [
        {"nome": f"{x['nome']} ({x['unidade']})", "valor": x["movimentos"]}
        for x in resumo["itens_mais_usados"]
    ]
    consumo = [{"nome": x["nome"], "valor": x["custo"]} for x in resumo["consumo_categoria"]]
    perdas = [{"nome": x["nome"], "valor": x["custo"]} for x in resumo["perdas_categoria"]]
    dias = [
        {"nome": x["nome"], "valor": x["custo"]}
        for x in sorted(resumo["custos_dia"], key=lambda x: x["custo"], reverse=True)[:12]
    ]
    specs = [
        barras(
            "Entradas por categoria", "Compara o custo registrado das compras recebidas, agrupado pela categoria atual do item.",
            entradas, sum(x["valor"] for x in entradas), verde, "Valor das entradas (R$)", "moeda",
        ),
        barras(
            "Itens mais utilizados", "Ordena os insumos pelo número de lançamentos de consumo no período, sem misturar unidades diferentes.",
            mais_usados, sum(x["valor"] for x in mais_usados), azul, "Lançamentos de consumo",
        ),
        barras(
            "Custo de consumo por categoria", "Mostra o valor histórico das saídas classificadas como consumo; perdas ficam em gráfico separado.",
            consumo, sum(x["valor"] for x in consumo), verde, "Custo de consumo (R$)", "moeda",
        ),
        barras(
            "Perdas por categoria", "Destaca o custo histórico das perdas e permite localizar as categorias com maior impacto financeiro.",
            perdas, sum(x["valor"] for x in perdas), laranja, "Custo das perdas (R$)", "moeda",
        ),
        barras(
            "Dias com maior custo de consumo", "Compara os dias com maior custo de consumo lançado. O gráfico mostra até os 12 dias de maior valor.",
            sorted(dias, key=lambda x: x["valor"], reverse=True), sum(x["valor"] for x in dias),
            cinza, "Custo de consumo (R$)", "moeda",
        ),
    ]
    return [
        {"id": "entradas", "titulo": "Entradas recebidas", "descricao": "Compras registradas no período, por categoria.",
         "cor": verde, "graficos": [("entradas", specs[0]["titulo"], specs[0])]},
        {"id": "uso", "titulo": "Consumo e utilização", "descricao": "Frequência de uso e custo real dos itens consumidos.",
         "cor": azul, "graficos": [("mais_usados", specs[1]["titulo"], specs[1]),
                                  ("consumo_categoria", specs[2]["titulo"], specs[2])]},
        {"id": "perdas", "titulo": "Perdas e custos", "descricao": "Perdas registradas e dias de maior custo de consumo.",
         "cor": laranja, "graficos": [("perdas_categoria", specs[3]["titulo"], specs[3]),
                                     ("custo_dia", specs[4]["titulo"], specs[4])]},
    ]


def especificar_curva_abc(resumo, periodo_label):
    """Gráfico de Pareto dos 15 itens de maior custo, mantendo a base total da Curva ABC."""
    verde, laranja, cinza = "#1b5e20", "#ef6c00", "#78909c"
    itens = resumo.get("curva_abc") or []
    if not itens:
        return {
            "tipo": "vazio",
            "titulo": "Itens de maior impacto no consumo",
            "periodo": periodo_label,
            "mensagem": "Sem consumo registrado para compor a Curva ABC neste período.",
            "descricao": "A Curva ABC considera o custo líquido histórico do consumo.",
        }
    selecionados = itens[:15]
    return {
        "tipo": "barras_h",
        "titulo": "Itens de maior impacto no consumo",
        "periodo": periodo_label,
        "descricao": (
            "Pareto dos 15 insumos com maior custo líquido de consumo. "
            "Verde = classe A (até 80% acumulado); laranja = B (até 95%); cinza = C. "
            "A tabela abaixo contém a classificação completa e o percentual acumulado."
        ),
        "itens": [
            {
                "nome": f"{item['classe']} · {item['nome']} ({item['unidade']})",
                "valor": item["custo"],
                "cor": {"A": verde, "B": laranja, "C": cinza}[item["classe"]],
            }
            for item in selecionados
        ],
        "total": max(float(resumo.get("total_abc") or 0), 0.000001),
        "cor": verde,
        "rotulo_x": "Custo histórico do consumo (R$)",
        "formato": "moeda",
    }
