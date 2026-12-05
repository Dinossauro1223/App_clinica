# -*- coding: utf-8 -*-
"""Relatório mensal de retiradas do Almoxarifado em PDF."""
from __future__ import annotations

import calendar
import unicodedata
from collections import defaultdict
from datetime import date

import almox_db as adb


def _pdf_text(value):
    texto = str(value if value not in (None, "") else "—")
    texto = texto.replace("—", "-").replace("–", "-").replace("•", "-")
    return unicodedata.normalize("NFKD", texto).encode("latin-1", "ignore").decode("latin-1")


def classificar_abc(itens):
    """Classifica pelo custo total retirado: A até 80%, B até 95%, C restante."""
    ordenados = sorted(itens, key=lambda x: (-float(x.get("custo_total") or 0), str(x.get("item") or "").casefold()))
    total = sum(float(x.get("custo_total") or 0) for x in ordenados)
    acumulado = 0.0
    saida = []
    for item in ordenados:
        custo = float(item.get("custo_total") or 0)
        anterior = acumulado / total if total else 0.0
        classe = ("C" if total <= 0 else "A" if anterior < 0.80 else "B" if anterior < 0.95 else "C")
        acumulado += custo
        saida.append({**item, "custo_total": custo, "participacao": custo / total * 100 if total else 0,
                      "acumulado": acumulado / total * 100 if total else 0, "classe_abc": classe})
    return saida


def consolidar_retiradas(movimentos):
    por_item = {}
    por_dia = defaultdict(float)
    for mov in movimentos:
        chave = int(mov["id_item"])
        item = por_item.setdefault(chave, {
            "id_item": chave, "item": mov.get("item") or "Item sem nome",
            "unidade": mov.get("unidade") or "", "quantidade": 0.0,
            "custo_total": 0.0, "movimentos": 0,
        })
        item["quantidade"] += float(mov.get("quantidade") or 0)
        item["custo_total"] += float(mov.get("valor_total") or 0)
        item["movimentos"] += 1
        por_dia[mov["data"]] += float(mov.get("valor_total") or 0)
    abc = classificar_abc(list(por_item.values()))
    return abc, dict(por_dia)


def _dinheiro(v):
    return ("R$ " + f"{float(v or 0):,.2f}").replace(",", "X").replace(".", ",").replace("X", ".")


def _numero(v):
    s = f"{float(v or 0):,.3f}".rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _cabecalho(pdf, titulo, mes_label, pagina_subtitulo=""):
    pdf.set_text_color(25, 70, 48)
    pdf.set_font("Arial", "B", 15)
    pdf.text(12, 15, _pdf_text("SETOR DE NUTRIÇÃO — ALMOXARIFADO"))
    pdf.set_font("Arial", "B", 12)
    pdf.text(12, 23, _pdf_text(titulo))
    pdf.set_font("Arial", "", 8)
    pdf.set_text_color(70, 70, 70)
    pdf.text(12, 29, _pdf_text(f"Competência: {mes_label}   |   {pagina_subtitulo}"))
    pdf.set_draw_color(100, 130, 110)
    pdf.line(12, 33, 198, 33)


def _texto(pdf, x, y, valor, tamanho=7, negrito=False, cor=(25, 25, 25)):
    pdf.set_font("Arial", "B" if negrito else "", tamanho)
    pdf.set_text_color(*cor)
    pdf.text(x, y, _pdf_text(valor))


def _resumo(pdf, mes_label, movimentos, abc, por_dia, ano, mes, dias):
    pdf.add_page()
    _cabecalho(pdf, "RELATÓRIO MENSAL DE RETIRADAS", mes_label, "Resumo gerencial e classificação ABC")
    total = sum(float(m.get("valor_total") or 0) for m in movimentos)
    quantidade = len(movimentos)
    itens = len(abc)
    cards = [(12, "CUSTO TOTAL", _dinheiro(total)), (76, "RETIRADAS REGISTRADAS", str(quantidade)),
             (140, "ITENS DIFERENTES", str(itens))]
    for x, rotulo, valor in cards:
        pdf.set_draw_color(170, 185, 175)
        pdf.set_fill_color(242, 247, 243)
        pdf.rect(x, 39, 57, 20, "DF")
        _texto(pdf, x + 3, 46, rotulo, 6, True, (70, 90, 75))
        _texto(pdf, x + 3, 54, valor, 11, True, (25, 70, 48))

    # Gráfico vetorial de custo diário: funciona offline e não depende de imagens externas.
    _texto(pdf, 12, 69, "CUSTO DAS RETIRADAS POR DIA", 9, True)
    x0, y0, largura, altura = 17, 116, 178, 39
    pdf.set_draw_color(120, 120, 120)
    pdf.line(x0, y0, x0 + largura, y0)
    pdf.line(x0, y0 - altura, x0, y0)
    valores = [float(por_dia.get(date(ano, mes, dia).isoformat(), 0)) for dia in range(1, dias + 1)]
    maximo = max(valores) if valores else 0
    espacamento = largura / max(1, dias)
    barra = max(1.0, espacamento * 0.68)
    for indice, valor in enumerate(valores):
        altura_barra = (valor / maximo * (altura - 3)) if maximo else 0
        x = x0 + indice * espacamento + (espacamento - barra) / 2
        if altura_barra:
            pdf.set_fill_color(65, 135, 91)
            pdf.rect(x, y0 - altura_barra, barra, altura_barra, "F")
        if indice % 2 == 0 or indice == dias - 1:
            _texto(pdf, x - 0.2, y0 + 5, str(indice + 1), 5)
    _texto(pdf, 12, 162, f"Total no período: {_dinheiro(total)}   |   Dias com retirada: {sum(1 for v in valores if v > 0)}", 7, True)
    _texto(pdf, 12, 168, "Critério ABC: A = até 80% do custo acumulado; B = 80% a 95%; C = acima de 95%.", 5.5)

    _texto(pdf, 12, 173, "ITENS RETIRADOS — CLASSIFICAÇÃO ABC POR CUSTO", 9, True)
    cab = [("ABC", 12), ("ITEM", 78), ("QTD. TOTAL", 111), ("CUSTO", 139), ("% ITEM", 164), ("% ACUM.", 181)]
    pdf.set_fill_color(220, 233, 223)
    pdf.set_draw_color(130, 145, 135)
    pdf.rect(12, 177, 186, 6, "DF")
    for label, x in cab:
        _texto(pdf, x, 181.3, label, 6, True)
    return total


def _tabela_abc(pdf, abc, mes_label, inicio=186):
    y = inicio
    for item in abc:
        if y > 286:
            pdf.add_page()
            _cabecalho(pdf, "CLASSIFICAÇÃO ABC — CONTINUAÇÃO", mes_label)
            y = 42
            pdf.set_fill_color(220, 233, 223)
            pdf.rect(12, 35, 186, 6, "DF")
            for label, x in [("ABC",12),("ITEM",78),("QTD. TOTAL",111),("CUSTO",139),("% ITEM",164),("% ACUM.",181)]:
                _texto(pdf,x,39.3,label,6,True)
        classe = item["classe_abc"]
        cor = {"A": (25, 105, 55), "B": (160, 110, 20), "C": (85, 85, 85)}[classe]
        pdf.set_draw_color(220, 220, 220)
        pdf.line(12, y + 2, 198, y + 2)
        _texto(pdf, 15, y, classe, 7, True, cor)
        nome = _pdf_text(item["item"])
        if len(nome) > 32:
            nome = nome[:29] + "..."
        _texto(pdf, 25, y, nome, 5.5)
        _texto(pdf, 112, y, f"{_numero(item['quantidade'])} {item['unidade']}", 5.5)
        _texto(pdf, 139, y, _dinheiro(item["custo_total"]), 5.5)
        _texto(pdf, 165, y, f"{item['participacao']:.1f}%".replace(".", ","), 5.5)
        _texto(pdf, 182, y, f"{item['acumulado']:.1f}%".replace(".", ","), 5.5)
        y += 4.2


def _dia_coluna(pdf, x, dia, movimentos, mes_label, ano, mes, indice_inicio=0):
    largura = 91
    y = 42
    nome_dia = f"{dia:02d}/{mes:02d}/{ano}"
    _texto(pdf, x, y, f"DIA {dia:02d} — {'PAR' if dia % 2 == 0 else 'ÍMPAR'}", 10, True,
           (25, 90, 50) if dia % 2 == 0 else (70, 80, 140))
    _texto(pdf, x, y + 5, nome_dia, 7)
    pdf.set_fill_color(225, 235, 227)
    pdf.rect(x, y + 8, largura, 6, "F")
    for label, pos in [("HORA", x+1), ("ITEM / TIPO", x+14), ("QTD.", x+59), ("REF.", x+72)]:
        _texto(pdf, pos, y + 12.2, label, 5, True)
    y += 18
    limite = 282
    indice = indice_inicio
    while indice < len(movimentos) and y + 18 <= limite:
        mov = movimentos[indice]
        pdf.set_draw_color(225, 225, 225)
        pdf.line(x, y + 1, x + largura, y + 1)
        _texto(pdf, x + 1, y + 5, str(mov.get("hora") or "—")[:5], 5)
        nome = str(mov.get("item") or "Item")
        if len(nome) > 25:
            nome = nome[:22] + "..."
        _texto(pdf, x + 14, y + 5, nome, 5, True)
        _texto(pdf, x + 59, y + 5, f"{_numero(mov.get('quantidade'))} {mov.get('unidade') or ''}", 5)
        ref = adb.REFEICOES_LABEL.get(mov.get("refeicao"), "—")
        _texto(pdf, x + 72, y + 5, ref[:12], 4.5)
        _texto(pdf, x + 14, y + 9, f"Tipo: {mov.get('motivo') or 'saída'} | Custo: {_dinheiro(mov.get('valor_total'))}", 4.2)
        _texto(pdf, x + 14, y + 13, f"Responsável: {mov.get('usuario') or 'Não informado'}", 4.2)
        observacao = mov.get("observacao") or ""
        if observacao:
            obs = str(observacao).replace("\n", " ")
            _texto(pdf, x + 14, y + 17, f"Obs.: {obs[:42]}", 3.8)
            y += 4
        indice += 1
        y += 13
    return indice


def exportar_relatorio_retiradas_pdf(db, caminho, ano, mes, pdf_factory=None):
    """Exporta resumo ABC, gráfico diário e fichas de retirada com pares à esquerda."""
    ano, mes = int(ano), int(mes)
    if ano < 2000 or mes < 1 or mes > 12:
        raise ValueError("Competência inválida.")
    dias = calendar.monthrange(ano, mes)[1]
    inicio = date(ano, mes, 1).isoformat()
    fim = date(ano, mes, dias).isoformat()
    movimentos = adb.listar_retiradas_periodo(db, inicio, fim)
    abc, por_dia = consolidar_retiradas(movimentos)
    meses_pt = ("", "JANEIRO", "FEVEREIRO", "MARÇO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO")
    mes_label = f"{meses_pt[mes]} / {ano}"
    if pdf_factory is None:
        from fpdf import FPDF as pdf_factory
    pdf = pdf_factory(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(False)
    pdf.set_margins(12, 10, 12)
    _resumo(pdf, mes_label, movimentos, abc, por_dia, ano, mes, dias)
    _tabela_abc(pdf, abc, mes_label)

    por_data = defaultdict(list)
    for mov in movimentos:
        por_data[mov["data"]].append(mov)
    # Uma folha por par de dias: todos os pares ficam à esquerda e todos os ímpares à direita.
    for par in range(2, dias + 1, 2):
        impar = par - 1
        indices = {par: 0, impar: 0}
        while True:
            pdf.add_page()
            _cabecalho(pdf, "CONFERÊNCIA DIÁRIA DAS RETIRADAS", mes_label,
                       "Coluna esquerda: dias pares | coluna direita: dias ímpares")
            restantes = {}
            for dia, x in ((par, 12), (impar, 107)):
                linhas = por_data.get(date(ano, mes, dia).isoformat(), [])
                if not linhas:
                    _texto(pdf, x, 45, f"DIA {dia:02d} — SEM RETIRADAS", 9, True)
                    _texto(pdf, x, 53, "Nenhuma saída registrada nesta data.", 6)
                    restantes[dia] = 0
                else:
                    restantes[dia] = _dia_coluna(pdf, x, dia, linhas, mes_label, ano, mes, indices[dia])
            if restantes[par] >= len(por_data.get(date(ano, mes, par).isoformat(), [])) and restantes[impar] >= len(por_data.get(date(ano, mes, impar).isoformat(), [])):
                break
            indices = restantes
    # O último dia ímpar do mês (quando há 31 dias) ocupa somente a coluna direita.
    if dias % 2:
        dia = dias
        linhas = por_data.get(date(ano, mes, dia).isoformat(), [])
        indice = 0
        while True:
            pdf.add_page()
            _cabecalho(pdf, "CONFERÊNCIA DIÁRIA DAS RETIRADAS", mes_label,
                       "Coluna direita: dias ímpares")
            if not linhas:
                _texto(pdf, 107, 45, f"DIA {dia:02d} — SEM RETIRADAS", 9, True)
                break
            indice = _dia_coluna(pdf, 107, dia, linhas, mes_label, ano, mes, indice)
            if indice >= len(linhas):
                break
    pdf.output(caminho)
    return caminho
