# -*- coding: utf-8 -*-
"""Relatório gerencial, ABC e trilha de auditoria das retiradas do Almoxarifado."""
from __future__ import annotations

import calendar
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta

import almox_db as adb


def _pdf_text(value):
    texto = str(value if value not in (None, "") else "—")
    texto = texto.replace("—", "-").replace("–", "-").replace("•", "-")
    return unicodedata.normalize("NFKD", texto).encode("latin-1", "ignore").decode("latin-1")


def _dinheiro(v):
    return ("R$ " + f"{float(v or 0):,.2f}").replace(",", "X").replace(".", ",").replace("X", ".")


def _numero(v, casas=3):
    s = f"{float(v or 0):,.{casas}f}".rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _mes_anterior(ano, mes):
    return (ano - 1, 12) if mes == 1 else (ano, mes - 1)


def _periodo(ano, mes):
    dias = calendar.monthrange(ano, mes)[1]
    return date(ano, mes, 1).isoformat(), date(ano, mes, dias).isoformat()


def _estornado(mov):
    return bool(mov.get("estornado_em"))


def _liquidos(movimentos):
    return [m for m in movimentos if not _estornado(m)]


def classificar_abc(itens):
    """Classifica por custo efetivo retirado; inclui o item que cruza o limite na classe."""
    ordenados = sorted(itens, key=lambda x: (-float(x.get("custo_total") or 0), str(x.get("item") or "").casefold()))
    total = sum(float(x.get("custo_total") or 0) for x in ordenados)
    acumulado = 0.0
    saida = []
    for item in ordenados:
        custo = float(item.get("custo_total") or 0)
        anterior = acumulado / total if total else 0.0
        classe = "C" if total <= 0 else "A" if anterior < .80 else "B" if anterior < .95 else "C"
        acumulado += custo
        saida.append({**item, "custo_total": custo,
                      "participacao": custo / total * 100 if total else 0,
                      "acumulado": acumulado / total * 100 if total else 0,
                      "classe_abc": classe})
    return saida


def consolidar_retiradas(movimentos):
    """Consolida somente retiradas não estornadas; a trilha completa permanece nas páginas diárias."""
    por_item = {}
    por_dia = defaultdict(float)
    for mov in _liquidos(movimentos):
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
    return classificar_abc(list(por_item.values())), dict(por_dia)


def _texto(pdf, x, y, valor, tamanho=7, negrito=False, cor=(25, 25, 25)):
    pdf.set_font("Arial", "B" if negrito else "", tamanho)
    pdf.set_text_color(*cor)
    pdf.text(x, y, _pdf_text(valor))


def _quebrar(pdf, valor, largura, tamanho=5.5):
    """Quebra por largura real da fonte, preservando todo o conteúdo."""
    texto = _pdf_text(valor)
    pdf.set_font("Arial", "", tamanho)
    linhas = []
    for paragrafo in texto.splitlines() or [""]:
        palavras = paragrafo.split()
        atual = ""
        for palavra in palavras:
            teste = palavra if not atual else atual + " " + palavra
            if atual and pdf.get_string_width(teste) > largura:
                linhas.append(atual)
                atual = palavra
            else:
                atual = teste
            while atual and pdf.get_string_width(atual) > largura:
                corte = len(atual)
                while corte > 1 and pdf.get_string_width(atual[:corte]) > largura:
                    corte -= 1
                linhas.append(atual[:corte])
                atual = atual[corte:]
        linhas.append(atual)
    return linhas or [""]


def _cabecalho(pdf, titulo, mes_label, subtitulo="", gerado_em=None, corte=None):
    pdf.set_text_color(25, 70, 48)
    pdf.set_font("Arial", "B", 13)
    pdf.text(12, 14, _pdf_text("SETOR DE NUTRICAO - ALMOXARIFADO"))
    pdf.set_font("Arial", "B", 11)
    pdf.text(12, 21, _pdf_text(titulo))
    pdf.set_font("Arial", "", 7)
    pdf.set_text_color(70, 70, 70)
    pdf.text(12, 27, _pdf_text(f"Competencia: {mes_label} | {subtitulo}"))
    pdf.text(12, 31, _pdf_text(f"Gerado em: {gerado_em or date.today().isoformat()} | Data de corte dos estornos: {corte or date.today().isoformat()}"))
    pdf.set_draw_color(100, 130, 110)
    pdf.line(12, 34, 198, 34)


def _cartao(pdf, x, rotulo, valor, largura=43):
    pdf.set_draw_color(170, 185, 175)
    pdf.set_fill_color(242, 247, 243)
    pdf.rect(x, 38, largura, 18, "DF")
    _texto(pdf, x + 2, 44, rotulo, 5.2, True, (70, 90, 75))
    _texto(pdf, x + 2, 52, valor, 9, True, (25, 70, 48))


def _agregados(movimentos):
    saidas = _liquidos(movimentos)
    por_tipo = defaultdict(float)
    por_refeicao = defaultdict(float)
    por_dia = defaultdict(float)
    por_item = defaultdict(float)
    for m in saidas:
        valor = float(m.get("valor_total") or 0)
        tipo = m.get("motivo") or "ajuste"
        por_tipo[tipo] += valor
        por_refeicao[m.get("refeicao") or "sem_refeicao"] += valor
        por_dia[m["data"]] += valor
        por_item[int(m["id_item"])] += valor
    estornados = [m for m in movimentos if _estornado(m)]
    return {
        "liquidos": saidas, "bruto": sum(float(m.get("valor_total") or 0) for m in movimentos),
        "liquido": sum(float(m.get("valor_total") or 0) for m in saidas),
        "estornado": sum(float(m.get("valor_total") or 0) for m in estornados),
        "por_tipo": dict(por_tipo), "por_refeicao": dict(por_refeicao),
        "por_dia": dict(por_dia), "por_item": dict(por_item),
        "sem_responsavel": sum(1 for m in saidas if not str(m.get("usuario") or "").strip()),
        "perdas_qtd": sum(1 for m in saidas if m.get("motivo") == "perda"),
        "movimentos": len(movimentos), "estornos_qtd": len(estornados),
    }


def _rotulo_tipo(tipo):
    return {"consumo": "Consumo", "perda": "Perda", "ajuste": "Ajuste"}.get(tipo, str(tipo))


def _rotulo_ref(ref):
    return adb.REFEICOES_LABEL.get(ref, "Sem refeicao" if ref == "sem_refeicao" else str(ref))


def _resumo(pdf, mes_label, ano, mes, movimentos, agreg, abc, anterior, gerado, corte):
    pdf.add_page()
    _cabecalho(pdf, "RELATORIO MENSAL DE RETIRADAS", mes_label,
               "Resumo gerencial", gerado, corte)
    liquido = agreg["liquido"]
    delta = liquido - anterior["liquido"]
    variacao = (delta / anterior["liquido"] * 100) if anterior["liquido"] else None
    variacao_txt = "sem base anterior" if variacao is None else f"{variacao:+.1f}%".replace(".", ",")
    cartoes = [
        (12, "CUSTO LIQUIDO", _dinheiro(liquido)),
        (59, "MES ANTERIOR", _dinheiro(anterior["liquido"])),
        (106, "VARIACAO MENSAL", variacao_txt),
        (153, "ESTORNOS", _dinheiro(agreg["estornado"])),
    ]
    for x, label, value in cartoes:
        _cartao(pdf, x, label, value, 43)
    _texto(pdf, 12, 63, f"Retiradas brutas: {_dinheiro(agreg['bruto'])} | Liquidas: {_dinheiro(liquido)} | "
                         f"Movimentos: {agreg['movimentos']} | Estornados: {agreg['estornos_qtd']}", 7, True)
    _texto(pdf, 12, 69, f"Perdas: {_dinheiro(agreg['por_tipo'].get('perda', 0))} "
                         f"({agreg['perdas_qtd']} lancamento(s)) | Sem responsavel: {agreg['sem_responsavel']}", 7)
    dias_com_mov = len([v for v in agreg["por_dia"].values() if v > 0])
    media = liquido / dias_com_mov if dias_com_mov else 0
    maiores = sorted(agreg["por_dia"].items(), key=lambda x: -x[1])[:3]
    maiores_txt = " | ".join(f"{date.fromisoformat(d).day:02d}: {_dinheiro(v)}" for d, v in maiores) or "Sem retiradas"
    _texto(pdf, 12, 75, f"Custo medio por dia com movimento: {_dinheiro(media)} | Maiores dias: {maiores_txt}", 6.5)

    _texto(pdf, 12, 84, "CUSTO LIQUIDO DAS RETIRADAS POR DIA", 8.5, True)
    x0, y0, largura, altura = 17, 124, 178, 34
    pdf.set_draw_color(120, 120, 120)
    pdf.line(x0, y0, x0 + largura, y0)
    pdf.line(x0, y0 - altura, x0, y0)
    dias = calendar.monthrange(ano, mes)[1]
    valores = [float(agreg["por_dia"].get(date(ano, mes, d).isoformat(), 0)) for d in range(1, dias + 1)]
    maximo = max(valores) if valores else 0
    esp = largura / max(1, dias)
    barra = max(1.0, esp * .68)
    for i, valor in enumerate(valores):
        h = valor / maximo * (altura - 3) if maximo else 0
        x = x0 + i * esp + (esp - barra) / 2
        if h:
            pdf.set_fill_color(65, 135, 91)
            pdf.rect(x, y0 - h, barra, h, "F")
        if i % 2 == 0 or i == dias - 1:
            _texto(pdf, x - .2, y0 + 5, str(i + 1), 5)
    _texto(pdf, 12, 137, f"Dias com movimentacao: {dias_com_mov} | Media calculada somente nos dias com retirada efetiva", 6)

    _texto(pdf, 12, 148, "DISTRIBUICAO POR TIPO DE SAIDA", 8, True)
    y = 154
    for tipo in ("consumo", "perda", "ajuste"):
        valor = agreg["por_tipo"].get(tipo, 0)
        pct = valor / liquido * 100 if liquido else 0
        _texto(pdf, 14, y, f"{_rotulo_tipo(tipo)}: {_dinheiro(valor)} ({pct:.1f}%)".replace(".", ","), 6.5)
        y += 5
    _texto(pdf, 106, 148, "DISTRIBUICAO POR REFEICAO", 8, True)
    y = 154
    refeicoes = sorted(agreg["por_refeicao"].items(), key=lambda x: -x[1])
    for ref, valor in refeicoes[:6]:
        pct = valor / liquido * 100 if liquido else 0
        _texto(pdf, 108, y, f"{_rotulo_ref(ref)}: {_dinheiro(valor)} ({pct:.1f}%)".replace(".", ","), 6)
        y += 5
    if not refeicoes:
        _texto(pdf, 108, y, "Sem retiradas registradas", 6)
    _texto(pdf, 12, 177, "ABC: classificacao pelo custo efetivo das retiradas nao estornadas; nao representa quantidade nem preco unitario.", 5.7)
    _texto(pdf, 12, 183, "Retiradas estornadas permanecem na auditoria diaria, mas nao compoem custo liquido nem curva ABC.", 5.7)
    _texto(pdf, 12, 189, f"Comparacao mensal: {_dinheiro(liquido)} contra {_dinheiro(anterior['liquido'])} no mes anterior ({variacao_txt}).", 6.2, True)
    _texto(pdf, 12, 195, "Data de corte: estornos registrados ate a data de geracao deste documento.", 5.7)


def _tabela_abc(pdf, abc, mes_label, classes_anteriores, gerado, corte):
    pdf.add_page()
    _cabecalho(pdf, "CLASSIFICACAO ABC DOS ITENS", mes_label,
               "Valores efetivos, quantidades e variacao de classe", gerado, corte)
    _texto(pdf, 12, 43, "Ordenacao decrescente por custo total. A: ate 80%; B: 80-95%; C: acima de 95%.", 7)
    cab = [(12, "ABC"), (23, "ITEM"), (82, "QUANTIDADE"), (111, "MOV."), (127, "CUSTO"), (153, "CUSTO/UN."), (177, "%"), (190, "% ACUM.")]
    pdf.set_fill_color(220, 233, 223)
    pdf.rect(12, 48, 186, 7, "DF")
    for x, label in cab:
        _texto(pdf, x, 53, label, 5.1, True)
    y = 61
    for item in abc:
        nome = str(item.get("item") or "Item")
        linhas = _quebrar(pdf, nome, 55, 5.4)
        altura = max(5, len(linhas) * 3.2)
        if y + altura > 285:
            pdf.add_page()
            _cabecalho(pdf, "CLASSIFICACAO ABC - CONTINUACAO", mes_label, "Continua", gerado, corte)
            pdf.set_fill_color(220, 233, 223)
            pdf.rect(12, 40, 186, 7, "DF")
            for x, label in cab:
                _texto(pdf, x, 45, label, 5.1, True)
            y = 53
        classe = item["classe_abc"]
        cor = {"A": (25, 105, 55), "B": (160, 110, 20), "C": (85, 85, 85)}[classe]
        anterior = classes_anteriores.get(item["id_item"])
        mudanca = f"{anterior}>{classe}" if anterior and anterior != classe else (classe if anterior else "novo")
        for n, linha in enumerate(linhas):
            _texto(pdf, 23, y + n * 3.2, linha, 5.4)
        custo_unit = item["custo_total"] / item["quantidade"] if item["quantidade"] else 0
        _texto(pdf, 14, y, classe, 6, True, cor)
        _texto(pdf, 82, y, _numero(item["quantidade"]) + " " + str(item["unidade"]), 5.2)
        _texto(pdf, 113, y, str(item["movimentos"]), 5.2)
        _texto(pdf, 127, y, _dinheiro(item["custo_total"]), 5.2)
        _texto(pdf, 153, y, _dinheiro(custo_unit), 5.2)
        _texto(pdf, 177, y, f"{item['participacao']:.1f}%".replace(".", ","), 5.2)
        _texto(pdf, 190, y, f"{item['acumulado']:.1f}%".replace(".", ","), 5.2)
        _texto(pdf, 23, y + len(linhas) * 3.2, f"Classe anterior: {mudanca}", 4.5, False, (90, 90, 90))
        y += altura + 2.5


def _resumo_dia(movimentos):
    por_tipo = defaultdict(float)
    por_ref = defaultdict(float)
    total = 0.0
    qtd = 0.0
    for m in movimentos:
        if _estornado(m):
            continue
        valor = float(m.get("valor_total") or 0)
        total += valor
        qtd += float(m.get("quantidade") or 0)
        por_tipo[m.get("motivo") or "ajuste"] += valor
        por_ref[m.get("refeicao") or "sem_refeicao"] += valor
    return total, qtd, dict(por_tipo), dict(por_ref)


def _dia_coluna(pdf, x, dia, movimentos, mes_label, ano, mes, indice_inicio=0, gerado=None, corte=None):
    largura = 91
    y = 42
    continuacao = " - CONTINUACAO" if indice_inicio else ""
    _texto(pdf, x, y, f"DIA {dia:02d} - {'PAR' if dia % 2 == 0 else 'IMPAR'}{continuacao}", 9, True,
           (25, 90, 50) if dia % 2 == 0 else (70, 80, 140))
    _texto(pdf, x, y + 5, f"{dia:02d}/{mes:02d}/{ano}", 6.5)
    pdf.set_fill_color(225, 235, 227)
    pdf.rect(x, y + 8, largura, 6, "F")
    for label, pos in [("HORA", x + 1), ("ITEM / TIPO", x + 14), ("QTD.", x + 59), ("REF.", x + 76)]:
        _texto(pdf, pos, y + 12.2, label, 4.8, True)
    y += 18
    limite = 268
    indice = indice_inicio
    while indice < len(movimentos):
        mov = movimentos[indice]
        nome = str(mov.get("item") or "Item")
        obs = str(mov.get("observacao") or "").replace("\n", " ").strip()
        responsavel = str(mov.get("usuario") or "NAO INFORMADO").strip()
        estorno = f"ESTORNADO EM {mov.get('estornado_em')}" if _estornado(mov) else ""
        tipo = _rotulo_tipo(mov.get("motivo") or "saida")
        detalhe = f"{tipo} | {_dinheiro(mov.get('valor_total'))}" + (f" | {estorno}" if estorno else "")
        linhas_nome = _quebrar(pdf, nome, 43, 5.0)
        linhas_resp = _quebrar(pdf, "Responsavel: " + responsavel, 75, 4.7)
        linhas_obs = _quebrar(pdf, "Obs.: " + obs, 75, 4.7) if obs else []
        altura = 5 + len(linhas_nome) * 2.8 + 3 + len(linhas_resp) * 2.6 + len(linhas_obs) * 2.6
        if y + altura + 4 > limite:
            break
        pdf.set_draw_color(225, 225, 225)
        pdf.line(x, y + 1, x + largura, y + 1)
        _texto(pdf, x + 1, y + 5, str(mov.get("hora") or "--:--")[:5], 4.8)
        _texto(pdf, x + 59, y + 5, f"{_numero(mov.get('quantidade'))} {mov.get('unidade') or ''}", 4.5)
        ref = _rotulo_ref(mov.get("refeicao"))
        _texto(pdf, x + 76, y + 5, ref[:10], 4.2)
        yy = y + 5
        for linha in linhas_nome:
            _texto(pdf, x + 14, yy, linha, 4.8, True)
            yy += 2.8
        _texto(pdf, x + 14, yy + 1, detalhe, 4.3, True,
               (150, 35, 35) if estorno else (50, 50, 50))
        yy += 4
        for linha in linhas_resp:
            _texto(pdf, x + 14, yy, linha, 4.5)
            yy += 2.6
        for linha in linhas_obs:
            _texto(pdf, x + 14, yy, linha, 4.5, False, (70, 70, 70))
            yy += 2.6
        y += altura + 2
        indice += 1
    if indice >= len(movimentos):
        total, qtd, tipos, refs = _resumo_dia(movimentos)
        _texto(pdf, x, min(y + 3, 279), f"SUBTOTAL LIQUIDO: {_dinheiro(total)} | Quantidade: {_numero(qtd)}", 5.3, True)
        _texto(pdf, x, min(y + 7, 283), "Tipos: " + " / ".join(f"{_rotulo_tipo(k)} {_dinheiro(v)}" for k, v in sorted(tipos.items())), 4.3)
        _texto(pdf, x, min(y + 11, 287), "Refeicoes: " + " / ".join(f"{_rotulo_ref(k)} {_dinheiro(v)}" for k, v in sorted(refs.items(), key=lambda z: -z[1])[:3]), 4.1)
    return indice


def _pagina_aquisicao(pdf, mes_label, abc, db, gerado, corte):
    pdf.add_page()
    _cabecalho(pdf, "INDICADORES PARA PLANEJAMENTO DE AQUISICOES", mes_label,
               "Estoque, consumo observado e historico de preco", gerado, corte)
    itens = adb.listar_itens(db, apenas_ativos=False)
    por_id = {int(x["id_item"]): x for x in itens}
    _texto(pdf, 12, 43, "Estimativa indicativa: estoque minimo + consumo medio diario x 30 dias - saldo atual.", 6.5)
    _texto(pdf, 12, 48, "Nao equivale a pedido de compra; considerar cardapios, programacao, validade e contratos.", 6)
    cab = [(12, "ITEM"), (83, "SALDO"), (105, "MINIMO"), (128, "MEDIA/DIA"), (151, "SUGESTAO"), (178, "PRECO"), (194, "VAR.")]
    pdf.set_fill_color(220, 233, 223)
    pdf.rect(12, 53, 186, 7, "DF")
    for x, label in cab:
        _texto(pdf, x, 58, label, 4.8, True)
    y = 67
    for item in abc:
        cadastro = por_id.get(int(item["id_item"]), {})
        saldo = float(cadastro.get("saldo") or 0)
        minimo = float(cadastro.get("estoque_minimo") or 0)
        media = float(item["quantidade"]) / 30
        sugestao = max(0, minimo + media * 30 - saldo)
        historico = adb.historico_precos(db, item["id_item"])
        historico = [float(h["valor_unitario"]) for h in historico if h.get("valor_unitario") is not None]
        preco = historico[0] if historico else float(cadastro.get("valor_unitario") or 0)
        variacao = ((historico[0] / historico[1] - 1) * 100) if len(historico) > 1 and historico[1] else None
        var_txt = "n/d" if variacao is None else f"{variacao:+.1f}%".replace(".", ",")
        nome_linhas = _quebrar(pdf, item["item"], 67, 4.8)
        if y + max(5, len(nome_linhas) * 2.8) > 285:
            pdf.add_page()
            _cabecalho(pdf, "INDICADORES DE AQUISICAO - CONTINUACAO", mes_label, "", gerado, corte)
            y = 43
        for n, linha in enumerate(nome_linhas):
            _texto(pdf, 12, y + n * 2.8, linha, 4.8)
        _texto(pdf, 83, y, _numero(saldo), 4.8)
        _texto(pdf, 105, y, _numero(minimo), 4.8)
        _texto(pdf, 128, y, _numero(media), 4.8)
        _texto(pdf, 151, y, _numero(sugestao), 4.8, True)
        _texto(pdf, 178, y, _dinheiro(preco), 4.8)
        _texto(pdf, 194, y, var_txt, 4.5)
        y += max(5, len(nome_linhas) * 2.8) + 2


def exportar_relatorio_retiradas_pdf(db, caminho, ano, mes, pdf_factory=None):
    """Exporta resumo, ABC, auditoria diária (ímpares à esquerda) e apoio à aquisição."""
    ano, mes = int(ano), int(mes)
    if ano < 2000 or mes < 1 or mes > 12:
        raise ValueError("Competencia invalida.")
    inicio, fim = _periodo(ano, mes)
    movimentos = adb.listar_retiradas_periodo(db, inicio, fim)
    ano_ant, mes_ant = _mes_anterior(ano, mes)
    ini_ant, fim_ant = _periodo(ano_ant, mes_ant)
    movimentos_ant = adb.listar_retiradas_periodo(db, ini_ant, fim_ant)
    abc, por_dia = consolidar_retiradas(movimentos)
    abc_ant, _ = consolidar_retiradas(movimentos_ant)
    classes_anteriores = {int(x["id_item"]): x["classe_abc"] for x in abc_ant}
    agreg = _agregados(movimentos)
    anterior = _agregados(movimentos_ant)
    gerado = date.today().isoformat()
    corte = gerado
    meses_pt = ("", "JANEIRO", "FEVEREIRO", "MARCO", "ABRIL", "MAIO", "JUNHO", "JULHO",
                "AGOSTO", "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO")
    mes_label = f"{meses_pt[mes]} / {ano}"
    if pdf_factory is None:
        from fpdf import FPDF as pdf_factory
    pdf = pdf_factory(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(False)
    pdf.set_margins(12, 10, 12)
    _resumo(pdf, mes_label, ano, mes, movimentos, agreg, abc, anterior, gerado, corte)
    _tabela_abc(pdf, abc, mes_label, classes_anteriores, gerado, corte)

    por_data = defaultdict(list)
    for mov in movimentos:
        por_data[mov["data"]].append(mov)
    dias = calendar.monthrange(ano, mes)[1]
    for par in range(2, dias + 1, 2):
        impar = par - 1
        indices = {par: 0, impar: 0}
        while True:
            pdf.add_page()
            _cabecalho(pdf, "CONFERENCIA DIARIA DAS RETIRADAS", mes_label,
                       "Impares a esquerda | pares a direita", gerado, corte)
            restantes = {}
            for dia, x in ((impar, 12), (par, 107)):
                linhas = por_data.get(date(ano, mes, dia).isoformat(), [])
                if not linhas:
                    _texto(pdf, x, 45, f"DIA {dia:02d} - SEM RETIRADAS", 8, True)
                    _texto(pdf, x, 53, "Nenhuma saida registrada nesta data.", 5.5)
                    restantes[dia] = 0
                else:
                    restantes[dia] = _dia_coluna(pdf, x, dia, linhas, mes_label, ano, mes,
                                                  indices[dia], gerado, corte)
            if all(restantes[d] >= len(por_data.get(date(ano, mes, d).isoformat(), [])) for d in (impar, par)):
                break
            indices = restantes
    if dias % 2:
        dia = dias
        linhas = por_data.get(date(ano, mes, dia).isoformat(), [])
        indice = 0
        while True:
            pdf.add_page()
            _cabecalho(pdf, "CONFERENCIA DIARIA DAS RETIRADAS", mes_label,
                       "Ultimo dia impar - coluna esquerda", gerado, corte)
            if not linhas:
                _texto(pdf, 12, 45, f"DIA {dia:02d} - SEM RETIRADAS", 8, True)
                break
            indice = _dia_coluna(pdf, 12, dia, linhas, mes_label, ano, mes, indice, gerado, corte)
            if indice >= len(linhas):
                break
    _pagina_aquisicao(pdf, mes_label, abc, db, gerado, corte)
    pdf.output(caminho)
    return caminho
