# -*- coding: utf-8 -*-
"""Exportação do Mapa Nutricional para Excel (.xlsx) e PDF.

Layout pedido: uma linha por leito; a célula do paciente tem 4 divisões:
  1) Nome (Arial 10, negrito)
  2) Sexo, Cor, AJ, PP, PB            (Arial 8, sem negrito)
  3) Altura (cm) e Peso (kg), com (E)stimado/(R)eal
  4) IMC (kg/m²) + (classificação) em vermelho
No PDF todos os títulos são abreviados (legenda no rodapé de cada página).
"""
import math
import json
import sqlite3
import unicodedata
from datetime import datetime

import nutri_calculos as nc
import mapa_db as mdb
import mapa_apresentacao as mpa

# chave, título abreviado, largura no PDF (mm), largura no Excel (caracteres)
COLUNAS = [
    ("leito", "LEITO", 12, 8), ("acomp", "AC.", 8, 6),
    ("paciente", "PACIENTE", 70, 52), ("idade", "IDADE", 8, 6),
    ("reav", "REAV.", 15, 11), ("via", "VIA", 12, 9),
    ("carac_dm", "DM", 5.5, 5), ("carac_has", "HAS", 5.5, 5),
    ("carac_lax", "LAX", 5.5, 5), ("carac_con", "CON", 5.5, 5),
    ("carac_drc", "DRC", 5.5, 5), ("carac_itu", "ITU", 5.5, 5),
    ("cons_LV", "LV", 5.5, 5), ("cons_BR", "BR", 5.5, 5),
    ("cons_PAS", "PAS", 5.5, 5), ("cons_LPAS", "LÍQ. PAS", 8, 8),
    ("cons_LIQ", "LÍQ.", 5.5, 5), ("supl", "SUPLEMENTOS", 30, 22),
    ("fi", "F. INT.", 15, 11), ("via_inst", "VIA ALM.", 12, 9),
    ("supl_inst", "SUPLEMENTAÇÃO / DIETA ENTERAL", 32, 25),
    ("preferencias", "PREFERÊNCIAS", 28, 22), ("diagnosticos", "DIAGNÓSTICOS", 20, 16),
]


def _colunas(setor_nome):
    """Mantém o mesmo cabeçalho para mapas individuais e para o mapa geral."""
    return COLUNAS


LEGENDA = ("Lt = leito; Ac. = possui acompanhante; Sx = sexo (H = homem, M = mulher); Cor (B = branco, N = negro); "
           "AJ = altura do joelho (cm); PP = perímetro da panturrilha (cm); PB = perímetro do braço (cm); "
           "Alt = altura; E = estimada/o, R = real; Id. = idade (anos); Reav. = data prevista para reavaliação; "
           "DM = diabetes mellitus; HAS = hipertensão arterial; Lax. = laxativa; Const. = constipante; "
           "DRC = doença renal; ITU = infecção do trato urinário; Consist. = consistência; Líq/Past = líquido-pastosa; "
           "F. Int. = função intestinal (Pres. = presente, em vezes por dia; Aus. = ausente, em dias).")

VERDE_PDF = (15, 61, 46)
VERMELHO_PDF = (180, 35, 45)
LARANJA_PDF = (229, 138, 54)

# ----------------------------------------------------------------- textos das células


def _n(v, casas=1):
    """Número com vírgula; inteiros sem casas ('48' em vez de '48,0'). None -> '-'."""
    if v is None:
        return "-"
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return nc.fmt_num(v, casas)


def _idade_txt(reg):
    a, m = reg.get("idade_anos"), reg.get("idade_meses")
    if a is None:
        return ""
    if a < 5 and m:
        return f"{a}a{m}m" if a else f"{m}m"
    return str(a)


def _fi_txt(reg, abreviar):
    est = reg.get("fi_estado")
    if est == "P":
        f = reg.get("fi_freq")
        freq = f"{_n(f)}x/d" if f else "?"
        return f"Pres. ({freq})" if abreviar else f"Presente ({freq})"
    if est == "A":
        d = reg.get("fi_dias_ausente")
        dias = f"{d} d" if d is not None else "?"
        return f"Aus. ({dias})" if abreviar else f"Ausente ({dias.replace(' d', ' dias')})"
    return ""


def linhas_paciente(reg, abreviar=True):
    """Quatro linhas de segmentos [(texto, estilo)], estilo: 'nome' | 'normal' | 'alerta'."""
    nome = (reg.get("nome_paciente") or "").strip()
    sx, cor = reg.get("sexo"), reg.get("cor")
    if abreviar:
        sx_t = {"H": "H", "M": "M"}.get(sx, "-")
        cor_t = {"B": "B", "N": "N"}.get(cor, "-")
        l2 = f"Sx: {sx_t}  Cor: {cor_t}  AJ: {_n(reg.get('aj_cm'))}  PP: {_n(reg.get('pp_cm'))}  PB: {_n(reg.get('pb_cm'))}"
        l3 = "Alt (cm): {}{}   Peso (kg): {}{}"
        ori_a = {"E": " (Estimativa automática)", "R": " (Aferida)", "F": " (Referida)"}
        ori_p = {"E": " (Estimativa automática)", "R": " (Aferido)", "F": " (Referido)"}
    else:
        sx_t = {"H": "Homem", "M": "Mulher"}.get(sx, "-")
        cor_t = {"B": "Branco", "N": "Negro"}.get(cor, "-")
        l2 = (f"Sexo: {sx_t}  Cor: {cor_t}  AJ: {_n(reg.get('aj_cm'))} cm  "
              f"PP: {_n(reg.get('pp_cm'))} cm  PB: {_n(reg.get('pb_cm'))} cm")
        l3 = "Altura (cm): {}{}   Peso (kg): {}{}"
        ori_a = {"E": " (Estimativa automática)", "R": " (Aferida)", "F": " (Referida)"}
        ori_p = {"E": " (Estimativa automática)", "R": " (Aferido)", "F": " (Referido)"}
    l3 = l3.format(_n(reg.get("altura_cm")), ori_a.get(reg.get("altura_origem"), ""),
                   _n(reg.get("peso_kg")), ori_p.get(reg.get("peso_origem"), ""))
    imc = reg.get("imc")
    l4 = [(f"IMC (kg/m²): {nc.fmt_num(imc, 1)}", "normal")]
    if imc is not None and reg.get("imc_class"):
        l4.append((f" ({reg['imc_class']})", "alerta"))
    return [[(nome, "nome")], [(l2, "normal")], [(l3, "normal")], l4]


def _fmt_data(valor):
    if not valor:
        return ""
    try:
        return datetime.strptime(str(valor)[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return str(valor)


def _fmt_num_pt(valor, casas=1, milhar=False):
    if valor is None or valor == "":
        return ""
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return str(valor)
    texto = f"{numero:,.{casas}f}" if milhar else f"{numero:.{casas}f}"
    texto = texto.replace(",", "#").replace(".", ",").replace("#", ".")
    if casas and texto.endswith("," + "0" * casas):
        texto = texto[:-(casas + 1)]
    return texto


def _consistencias(reg):
    valor = (reg.get("consistencia") or "").strip().lower()
    mapa = {"livre":"LV", "branda":"BR", "pastosa":"PAS",
            "líq/past":"LÍQ. PAS", "liq/past":"LÍQ. PAS",
            "líquida":"LÍQ.", "liquida":"LÍQ.", "líq.":"LÍQ."}
    selecionada = mapa.get(valor, "")
    return {chave: ("X" if chave == selecionada else "")
            for chave in ("LV", "BR", "PAS", "LÍQ. PAS", "LÍQ.")}


def _caracteristicas_marcadas(reg):
    campos = {"carac_dm": "dm", "carac_has": "has", "carac_lax": "laxativa",
              "carac_con": "constipante", "carac_drc": "drc", "carac_itu": "itu"}
    return {coluna: ("X" if reg.get(campo) else "") for coluna, campo in campos.items()}


def _reavaliacao(reg):
    data_base = reg.get("data")
    classificacao = reg.get("nrs2002_classificacao")
    if not classificacao and reg.get("nrs2002_json"):
        try:
            classificacao = json.loads(reg["nrs2002_json"]).get("grau")
        except (TypeError, ValueError, AttributeError):
            classificacao = None
    if reg.get("nrs2002_json"):
        try:
            classificacao = json.loads(reg["nrs2002_json"]).get("grau") or classificacao
        except (TypeError, ValueError, AttributeError):
            pass
    if isinstance(classificacao, str) and classificacao not in (
            "triagem_negativa", "sem_risco", "risco", "alto_risco"):
        rotulo = classificacao.casefold()
        if "alto risco" in rotulo:
            classificacao = "alto_risco"
        elif "sem risco" in rotulo:
            classificacao = "sem_risco"
        elif "risco" in rotulo:
            classificacao = "risco"
        elif "negativa" in rotulo:
            classificacao = "triagem_negativa"
    if not data_base or not classificacao:
        return _fmt_data(reg.get("data_reavaliacao"))
    try:
        import nrs2002
        try:
            intervalos = nrs2002.ler_intervalos()
        except TypeError:
            intervalos = None
        dias = nrs2002.dias_para(classificacao, intervalos)
        base = datetime.strptime(str(data_base)[:10], "%Y-%m-%d").date()
        from datetime import timedelta
        return (base + timedelta(days=dias)).strftime("%d/%m/%Y")
    except (ImportError, ValueError, TypeError, KeyError):
        return _fmt_data(reg.get("data_reavaliacao"))


def textos_linha(leito, reg, abreviar=True, db_path=None):
    """Prepara o resumo clínico compartilhado pelo mapa, PDF e XLSX."""
    sigla = leito.get("sigla_setor")
    t = {"leito": (f"{sigla} {leito['codigo']}" if sigla else str(leito["codigo"]))}
    if setor := leito.get("setor"):
        grupo = leito.get("grupo_setor")
        sigla_setor = leito.get("sigla_setor")
        t["setor"] = (f"{grupo} · {setor} ({sigla_setor})"
                      if grupo and sigla_setor else setor)
    if reg is None:
        t.update(acomp="", paciente=None, idade="", reav="", via="",
                 consistencias={k: "" for k in ("LV", "BR", "PAS", "LÍQ. PAS", "LÍQ")},
                 fi="", supl="", supl_inst="", via_inst="",
                 preferencias="", diagnosticos="")
        return t

    resumo = mpa.montar_apresentacao(reg, db_path)
    nome = (reg.get("nome_paciente") or "").strip()
    primeira = f"{nome} — {_fmt_data(reg.get('data'))}" if nome and reg.get("data") else (nome or _fmt_data(reg.get("data")))
    identificacao = [primeira]
    if reg.get("sexo"):
        sexo_legivel = {"H": "Masculino", "M": "Feminino"}.get(reg["sexo"], reg["sexo"])
        identificacao.append(f"Sexo: {sexo_legivel}")
    if reg.get("cor"):
        cor_legivel = {"B": "Branca", "N": "Negra"}.get(reg["cor"], reg["cor"])
        identificacao.append(f"Cor: {cor_legivel}")
    paciente = "\n".join(identificacao + resumo["antropometria"] + resumo["metas"])

    suplementos = resumo["suplementos"]
    suplemento_completo = suplementos + resumo["adequacao"].get("linhas", [])
    if resumo["adequacao"].get("mensagem"):
        suplemento_completo.append("Nota: " + resumo["adequacao"]["mensagem"])

    preferencias = "\n".join(resumo["preferencias"])
    condicoes_clinicas = mdb.nomes_condicoes(reg.get("condicoes"))
    # DRC é uma característica clínica estruturada do mapa, não integra a lista
    # de condições relatadas usada pelo fluxo de condutas de alta.
    if reg.get("drc"):
        condicoes_clinicas.append("Doença renal crônica")
    diagnosticos = ", ".join(dict.fromkeys(condicoes_clinicas))
    if db_path:
        try:
            adicionais = [
                f'{item["sigla"]} — {item["nome"]}'
                for item in mdb.caracteristicas_selecionadas(db_path, reg)
                if not item.get("campo_legado")
            ]
            if adicionais:
                diagnosticos = "\n".join(
                    parte for parte in (diagnosticos, "Características adicionais: " + ", ".join(adicionais))
                    if parte
                )
        except (sqlite3.Error, ValueError, TypeError):
            # A exportação mantém as colunas legadas mesmo se o catálogo adicional não estiver disponível.
            pass
    if reg.get("diagnosticos"):
        diagnosticos = ", ".join(x for x in (diagnosticos, str(reg["diagnosticos"])) if x)
    tipo_legado = str(reg.get("tipo_dieta") or "").strip()
    tipo_legado_key = tipo_legado.casefold()
    tipos_base_legados = {
        "", "outra", "geral", "livre", "branda", "pastosa",
        "líquida", "liquida", "líquida completa", "líquida restrita",
        "liq/past", "líq/past", "enteral",
    }
    if tipo_legado and tipo_legado_key not in tipos_base_legados:
        diagnosticos = "\n".join(
            parte for parte in (diagnosticos, "Restrição dietética legada: " + tipo_legado)
            if parte
        )
    reav = _reavaliacao(reg)
    if reav:
        diagnosticos = "\n".join(x for x in (diagnosticos, "Reavaliação: " + reav) if x)

    dieta = [x for x in (reg.get("via"), reg.get("consistencia")) if x]
    t.update(
        acomp="X" if reg.get("acompanhante") else "",
        paciente=paciente,
        idade=_idade_txt(reg),
        reav=reav,
        via=" · ".join(dieta),
        consistencias=_consistencias(reg),
        **_caracteristicas_marcadas(reg),
        fi=resumo["funcao_intestinal"],
        supl="\n".join(suplementos),
        supl_inst="\n".join(suplemento_completo),
        via_inst=reg.get("via") or "",
        preferencias=preferencias,
        diagnosticos=diagnosticos,
    )
    return t


def _valor_coluna(textos, key):
    if key.startswith("cons_"):
        codigo = {"cons_LV":"LV", "cons_BR":"BR", "cons_PAS":"PAS",
                  "cons_LPAS":"LÍQ. PAS", "cons_LIQ":"LÍQ."}[key]
        return textos.get("consistencias", {}).get(codigo, "")
    return textos.get(key, "")


def _filtrar(linhas_mapa, incluir_vagos):
    return [l for l in linhas_mapa if incluir_vagos or l["registro"] is not None]



def filtrar_para_impressao(linhas_mapa, grupo="Ambos", incluir_vagos=True,
                           id_setor=None, incluir_outros=False, ocupacao="Todos"):
    """Filtra sem alterar a lista original.

    grupo aceita os legados Ambos/Internos/Externos e os novos Todos/Outros/Setor atual.
    ocupacao: Todos, Ocupados ou Vazios.
    """
    grupos_validos = ("Ambos", "Internos", "Externos", "Todos", "Outros", "Setor atual")
    if grupo not in grupos_validos:
        raise ValueError("Grupo de impressão inválido.")
    if ocupacao not in ("Todos", "Ocupados", "Vazios"):
        raise ValueError("Filtro de ocupação inválido.")
    resultado = []
    for item in linhas_mapa:
        leito = item.get("leito") or {}
        registro = item.get("registro")
        grupo_leito = leito.get("grupo_setor") or "Outros"
        if grupo == "Ambos":
            permitido = grupo_leito in ("Internos", "Externos")
        elif grupo == "Todos":
            permitido = grupo_leito in ("Internos", "Externos") or (incluir_outros and grupo_leito == "Outros")
        elif grupo == "Outros":
            permitido = grupo_leito == "Outros"
        elif grupo == "Setor atual":
            permitido = id_setor is not None and leito.get("id_setor") == id_setor
        else:
            permitido = grupo_leito == grupo
        if not permitido:
            continue
        if id_setor is not None and grupo != "Setor atual" and leito.get("id_setor") != id_setor:
            continue
        if grupo_leito == "Outros" and grupo not in ("Outros", "Setor atual") and not incluir_outros and grupo != "Todos":
            continue
        if grupo == "Todos" and grupo_leito == "Outros" and not incluir_outros:
            continue
        if grupo == "Setor atual" and id_setor is None:
            continue
        if not incluir_vagos and registro is None:
            continue
        if ocupacao == "Ocupados" and registro is None:
            continue
        if ocupacao == "Vazios" and registro is not None:
            continue
        resultado.append(item)
    return resultado


def _titulo_mapa(setor_nome):
    nome = str(setor_nome or "").strip()
    chave = nome.casefold().replace("_", " ").strip()
    if not chave or chave in ("todos os setores", "visão geral", "visao geral", "ambos"):
        return "MAPA NUTRICIONAL — TODOS OS SETORES"
    if chave.startswith("grupo "):
        return "MAPA NUTRICIONAL — " + chave.upper()
    return "MAPA NUTRICIONAL — " + nome.upper()


# ------------------------------------------------------------------------- Excel


def _salvar_xlsx_validado(workbook, caminho):
    """Grava e valida uma planilha OOXML, inclusive quando chamada fora da UI."""
    workbook.save(caminho)
    import exportacoes
    exportacoes.validar_xlsx(caminho)
    return caminho


def exportar_excel(caminho, linhas_mapa, data_iso, setor_nome, abreviar=False,
                    incluir_vagos=True, db_path=None):
    """Gera XLSX em uma aba, com texto integral, linhas dinâmicas e impressão em duas larguras."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.page import PageMargins
    from openpyxl.worksheet.properties import PageSetupProperties

    colunas = _colunas(setor_nome)
    wb = Workbook()
    ws = wb.active
    ws.title = "Mapa"
    ultima = ws.cell(row=1, column=len(colunas)).column_letter
    borda = Side(style="thin", color="808080")
    caixa = Border(left=borda, right=borda, top=borda, bottom=borda)

    ws.merge_cells(f"A1:{ultima}1")
    ws["A1"] = "SETOR DE NUTRIÇÃO"
    ws["A1"].font = Font(name="Arial", size=14, bold=True, color="0F3D2E")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 25
    ws.merge_cells(f"A2:{ultima}2")
    ws["A2"] = _titulo_mapa(setor_nome)
    ws["A2"].font = Font(name="Arial", size=11, bold=True, color="0F3D2E")
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 22
    ws.merge_cells(f"A3:{ultima}3")
    ws["A3"] = "DATA DO MAPA: " + _fmt_data(data_iso) + " · IMPRESSO EM " + datetime.now().strftime("%d/%m/%Y %H:%M")
    ws["A3"].font = Font(name="Arial", size=8, italic=True, color="0F3D2E")
    ws["A3"].alignment = Alignment(horizontal="right", vertical="center")
    ws.row_dimensions[3].height = 18

    chaves = [c[0] for c in colunas]
    grupos = {"CARACTERÍSTICA": [k for k in chaves if k.startswith("carac_")],
              "CONSISTÊNCIA": [k for k in chaves if k.startswith("cons_")]}
    agrupadas = set()
    for titulo, keys in grupos.items():
        if keys:
            indices = [chaves.index(k) + 1 for k in keys]
            inicio, fim = min(indices), max(indices)
            ws.merge_cells(start_row=4, start_column=inicio, end_row=4, end_column=fim)
            ws.cell(row=4, column=inicio, value=titulo)
            agrupadas.update(indices)

    for indice, (key, title, _largura_pdf, largura_excel) in enumerate(colunas, 1):
        ws.column_dimensions[ws.cell(row=5, column=indice).column_letter].width = largura_excel
        if indice not in agrupadas:
            ws.merge_cells(start_row=4, start_column=indice, end_row=5, end_column=indice)
            celula = ws.cell(row=4, column=indice, value=title.upper())
        else:
            celula = ws.cell(row=5, column=indice, value=title.upper())
        cor_cabecalho = "E58A36" if key in ("supl", "supl_inst") else "0F3D2E"
        celula.font = Font(name="Arial", size=8, bold=True, color="FFFFFF")
        celula.fill = PatternFill("solid", fgColor=cor_cabecalho)
        celula.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        celula.border = caixa
    for linha in ws.iter_rows(min_row=4, max_row=5, max_col=len(colunas)):
        for celula in linha:
            key = chaves[celula.column - 1]
            cor_cabecalho = "E58A36" if key in ("supl", "supl_inst") else "0F3D2E"
            celula.font = Font(name="Arial", size=8, bold=True, color="FFFFFF")
            celula.fill = PatternFill("solid", fgColor=cor_cabecalho)
            celula.border = caixa
            celula.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[4].height = 18
    ws.row_dimensions[5].height = 22

    for row_idx, item in enumerate(_filtrar(linhas_mapa, incluir_vagos), start=6):
        textos = textos_linha(item["leito"], item["registro"], abreviar, db_path=db_path)
        max_linhas = 1
        for col_idx, (key, _title, _wp, _wx) in enumerate(colunas, 1):
            valor = _valor_coluna(textos, key)
            celula = ws.cell(row=row_idx, column=col_idx, value=valor or None)
            celula.font = Font(name="Arial", size=8, color="0F3D2E")
            celula.alignment = Alignment(horizontal="left" if key == "paciente" else "center",
                                         vertical="top" if key == "paciente" else "center",
                                         wrap_text=True)
            celula.border = caixa
            if key in ("supl", "supl_inst"):
                celula.fill = PatternFill("solid", fgColor="E58A36")
            if valor:
                max_linhas = max(max_linhas, str(valor).count("\n") + 1)
        ws.row_dimensions[row_idx].height = min(360, max(30, 12 * max_linhas + 4))

    ws.freeze_panes = "A6"
    ws.print_title_rows = "1:5"
    ws.print_title_cols = "A:E"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 2
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_margins = PageMargins(left=0.25, right=0.25, top=0.35, bottom=0.4)
    ws.print_options.horizontalCentered = False
    ws.oddFooter.center.text = "Página &P de &N"
    ws.oddFooter.left.text = "NutriLab"
    ws.print_area = f"A1:{ultima}{ws.max_row}"

    if db_path:
        ws_ref = wb.create_sheet("Refeições orais")
        cab_ref = [
            "Paciente", "Leito", "Refeição", "Situação registrada",
            "Oferta confirmada", "Consumo percentual informado", "Observação",
        ]
        ws_ref.merge_cells("A1:G1")
        ws_ref["A1"] = (
            "REGISTRO DIÁRIO DAS REFEIÇÕES ORAIS — "
            + _fmt_data(data_iso)
            + " | Ausência de registro permanece pendente/não informada."
        )
        ws_ref["A1"].font = Font(name="Arial", size=11, bold=True, color="0F3D2E")
        ws_ref["A1"].alignment = Alignment(wrap_text=True, vertical="center")
        ws_ref.row_dimensions[1].height = 30
        for col_idx, titulo in enumerate(cab_ref, 1):
            celula = ws_ref.cell(row=3, column=col_idx, value=titulo)
            celula.font = Font(name="Arial", size=8, bold=True, color="FFFFFF")
            celula.fill = PatternFill("solid", fgColor="0F3D2E")
            celula.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            celula.border = caixa
        larguras_ref = [34, 12, 18, 34, 20, 25, 48]
        for col_idx, largura in enumerate(larguras_ref, 1):
            ws_ref.column_dimensions[ws_ref.cell(row=3, column=col_idx).column_letter].width = largura
        for row_idx, item_ref in enumerate(
            _linhas_refeicoes_orais_pdf(db_path, linhas_mapa, data_iso), start=4
        ):
            valores_ref = [
                item_ref["paciente"], item_ref["leito"], item_ref["refeicao"],
                item_ref["status"], item_ref["oferta"], item_ref["consumo"],
                item_ref["observacao"],
            ]
            for col_idx, valor_ref in enumerate(valores_ref, 1):
                celula = ws_ref.cell(row=row_idx, column=col_idx, value=valor_ref or None)
                celula.font = Font(name="Arial", size=8, color="0F3D2E")
                celula.alignment = Alignment(vertical="top", wrap_text=True)
                celula.border = caixa
            ws_ref.row_dimensions[row_idx].height = 30
        ws_ref.freeze_panes = "A4"
        ws_ref.auto_filter.ref = f"A3:G{ws_ref.max_row}"
        ws_ref.page_setup.orientation = "landscape"
        ws_ref.page_setup.paperSize = ws_ref.PAPERSIZE_A4
        ws_ref.page_setup.fitToWidth = 1
        ws_ref.page_setup.fitToHeight = 0
        ws_ref.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
        ws_ref.page_margins = PageMargins(left=0.25, right=0.25, top=0.35, bottom=0.4)
        ws_ref.print_title_rows = "1:3"
        ws_ref.oddFooter.center.text = "Página &P de &N"
        ws_ref.oddFooter.left.text = "NutriLab"

    # A aba técnica preserva os registros completos para reimportação, sem alterar
    # o layout legível da planilha. IDs são explicitamente identificadores de origem.
    from mapa_intercambio_xlsx import anexar_payload_portatil
    itens_exportados = _filtrar(linhas_mapa, incluir_vagos)
    anexar_payload_portatil(wb, itens_exportados, data_iso, setor_nome)

    # Documentos PEP do mesmo dia seguem em aba própria: não são confundidos
    # com o registro operacional do leito nem com uma assinatura local.
    from pep_intercambio_xlsx import coletar_documentos_pep, anexar_documentos_pep
    ids_pacientes = [
        item["registro"].get("id_paciente")
        for item in itens_exportados if item.get("registro")
    ]
    pep_payload = coletar_documentos_pep(db_path, ids_pacientes, data_iso)
    anexar_documentos_pep(wb, pep_payload)

    _salvar_xlsx_validado(wb, caminho)
    return caminho



# ------------------------------------------------------------ Mapa operacional da copa


def _data_consulta_copeiras(valor):
    """Converte datas legadas e atuais para comparação cronológica."""
    bruto = str(valor or "").strip()
    for formato in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                    "%d/%m/%Y", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(bruto[:19], formato).date()
        except ValueError:
            continue
    return None


def _alergias_intolerancias_copeiras(db_path, registro, data_iso):
    """Prioriza o campo clínico do mapa e usa a anamnese como compatibilidade legada.

    A informação preenchida no registro do leito é a fonte principal. Para
    pacientes sem esse dado no mapa, preserva a recuperação da anamnese estruturada.
    """
    registro = registro or {}
    for chave in ("alergias_intolerancias", "alergias", "intolerancias"):
        valor = registro.get(chave)
        if valor not in (None, ""):
            return str(valor).strip()
    id_paciente = registro.get("id_paciente")
    if not db_path or id_paciente in (None, ""):
        return ""
    conn = None
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        consultas = conn.execute(
            """SELECT C.id_consulta, C.data_consulta, D.anamnese_guiada_json
               FROM Consultas C
               LEFT JOIN Consulta_Dados_Estruturados D
                 ON D.id_consulta = C.id_consulta
               WHERE C.id_paciente = ?
               ORDER BY C.id_consulta DESC""",
            (id_paciente,),
        ).fetchall()
    except (sqlite3.Error, OSError, TypeError, ValueError):
        return ""
    finally:
        if conn is not None:
            conn.close()
    data_limite = _data_consulta_copeiras(data_iso)
    elegiveis = []
    for consulta in consultas:
        data_consulta = _data_consulta_copeiras(consulta["data_consulta"])
        if data_limite and data_consulta and data_consulta > data_limite:
            continue
        if data_limite and data_consulta is None:
            continue
        elegiveis.append((data_consulta or datetime.min.date(),
                          int(consulta["id_consulta"] or 0), consulta))
    if not elegiveis:
        return ""
    consulta = max(elegiveis, key=lambda item: (item[0], item[1]))[2]
    try:
        dados = json.loads(consulta["anamnese_guiada_json"] or "{}")
    except (TypeError, ValueError):
        return ""
    valor = dados.get("alergias_intolerancias") if isinstance(dados, dict) else ""
    return str(valor or "").strip()


def _idade_copeiras(registro):
    anos, meses = registro.get("idade_anos"), registro.get("idade_meses")
    if anos is None and meses is None:
        return ""
    if anos is None:
        return f"{meses} m"
    texto = f"{anos} {'ano' if int(anos) == 1 else 'anos'}"
    if meses not in (None, "", 0, "0"):
        texto += f" e {meses} m"
    return texto


def _refeicao_copeiras(valor):
    bruto = str(valor or "").strip()
    chave = bruto.casefold().replace("_", " ")
    aliases = {
        "desjejum": "Desjejum", "colacao": "Colação", "colação": "Colação",
        "almoco": "Almoço", "almoço": "Almoço", "lanche": "Lanche",
        "lanche da tarde": "Lanche", "jantar": "Jantar", "ceia": "Ceia",
    }
    return aliases.get(chave, bruto)


def _lista_suplementos_copeiras(registro):
    """Converte os suplementos e suas preparações em linhas próprias da planilha."""
    saida = []
    for suplemento in registro.get("suplementos") or []:
        if not isinstance(suplemento, dict):
            continue
        nome = str(suplemento.get("nome") or suplemento.get("modulo") or "Suplemento").strip()
        unidade = str(suplemento.get("unidade") or "").strip()
        preparacoes = suplemento.get("preparacoes") or []
        if isinstance(preparacoes, dict):
            preparacoes = list(preparacoes.values())
        if preparacoes:
            for preparacao in preparacoes:
                if not isinstance(preparacao, dict):
                    continue
                detalhes = []
                refeicao = _refeicao_copeiras(preparacao.get("refeicao"))
                if refeicao:
                    detalhes.append(refeicao)
                dose = preparacao.get("dose")
                if dose not in (None, ""):
                    detalhes.append(" ".join(x for x in (_fmt_num_pt(dose), unidade) if x))
                horario = str(preparacao.get("horario") or "").strip()
                if horario:
                    detalhes.append(horario)
                agua = preparacao.get("agua_adicionada_ml")
                if agua in (None, ""):
                    detalhes.append("água misturada não informada")
                else:
                    detalhes.append("água misturada " + _fmt_num_pt(agua) + " mL")
                agua_separada = preparacao.get("agua_separada_ml")
                if agua_separada in (None, ""):
                    detalhes.append("água separada não informada")
                else:
                    detalhes.append("água separada " + _fmt_num_pt(agua_separada) + " mL")
                saida.append((nome, " · ".join(detalhes)))
            continue

        quantidade = suplemento.get("ml_oferta")
        if quantidade in (None, ""):
            quantidade = suplemento.get("qtd_dia")
        detalhes = []
        if quantidade not in (None, ""):
            detalhes.append(" ".join(x for x in (_fmt_num_pt(quantidade), unidade) if x))
            if suplemento.get("qtd_dia") not in (None, "") and quantidade == suplemento.get("qtd_dia"):
                detalhes[-1] += "/dia"
        refeicoes = suplemento.get("refeicoes") or []
        if isinstance(refeicoes, dict):
            refeicoes = list(refeicoes.keys())
        nomes_refeicoes = [_refeicao_copeiras(x) for x in refeicoes if x]
        if nomes_refeicoes:
            detalhes.append(", ".join(nomes_refeicoes))
        saida.append((nome, " · ".join(detalhes)))

    operacional = registro.get("dados_copa") or {}
    formula = str(operacional.get("formula") or "").strip()
    instrucao = str(operacional.get("instrucao") or "").strip()
    if formula and not any(formula.casefold() == nome.casefold() for nome, _ in saida):
        saida.append((formula, instrucao))
    elif instrucao and not saida and str(registro.get("via") or "").casefold() == "enteral":
        saida.append(("Dieta enteral", instrucao))
    return saida


def _dados_linha_copeiras(item, data_iso, db_path=None):
    leito = item.get("leito") or {}
    registro = item.get("registro")
    if not registro:
        return {
            "leito": str(leito.get("codigo") or ""),
            "vago": True,
        }

    tipo_legado = str(registro.get("tipo_dieta") or "").strip()
    consistencia = str(registro.get("consistencia") or "").strip()
    via = str(registro.get("via") or "").strip().casefold()
    bases = {
        "geral": "Livre", "geral / livre": "Livre", "livre": "Livre",
        "branda": "Branda", "pastosa": "Pastosa",
        "líq/past": "Líquida pastosa", "líquida pastosa": "Líquida pastosa",
        "liq/past": "Líquida pastosa", "liquida pastosa": "Líquida pastosa",
        "líquida": "Líquida", "liquida": "Líquida",
    }
    via_zero = via in ("zero", "jejum")
    via_enteral = via == "enteral"
    via_mista = via == "mista"
    tipo_legado_key = tipo_legado.casefold()
    consistencia_key = consistencia.casefold()
    caracteristicas = []

    # A fonte atual é via + consistência. Campo antigo é apenas fallback para registros legados.
    if via_zero:
        dieta_base = "Zero"
    elif via_enteral:
        dieta_base = "Enteral"
    elif via_mista:
        dieta_base = "Mista (oral + enteral)"
    else:
        dieta_base = bases.get(consistencia_key)
        if not dieta_base and not consistencia_key and tipo_legado_key in bases:
            dieta_base = bases[tipo_legado_key]
        if tipo_legado and tipo_legado_key not in (
            "", "outra", "geral", "livre", "branda", "pastosa",
            "líquida", "liquida", "líquida completa", "líquida restrita",
            "liq/past", "líq/past", "enteral",
        ) and tipo_legado not in caracteristicas:
            caracteristicas.append(tipo_legado)
        if not dieta_base:
            dieta_base = "Não informada"

    if db_path:
        try:
            for caracteristica in mdb.caracteristicas_selecionadas(db_path, registro):
                nome = str(caracteristica.get("nome") or "").strip()
                if nome and nome not in caracteristicas:
                    caracteristicas.append(nome)
        except (sqlite3.Error, ValueError, TypeError, KeyError):
            pass

    caracteristicas = list(dict.fromkeys(caracteristicas))
    alergias = _alergias_intolerancias_copeiras(db_path, registro, data_iso)
    return {
        "leito": str(leito.get("codigo") or ""),
        "vago": False,
        "paciente": str(registro.get("nome_paciente") or "").strip(),
        "idade": _idade_copeiras(registro),
        "dieta": dieta_base,
        "caracteristicas": caracteristicas,
        "alergias": alergias,
        "aversoes": str(registro.get("obs_nao") or "").strip(),
        "preferencias": str(registro.get("obs_sim") or "").strip(),
        "suplementos": _lista_suplementos_copeiras(registro),
        "acompanhante": "Sim" if registro.get("acompanhante") else "Não",
    }


def exportar_excel_copeiras(caminho, linhas_mapa, data_iso, setor_nome,
                             incluir_vagos=True, db_path=None):
    """Gera a planilha operacional das copeiras, separada do mapa de visita nutricional.

    Uma única aba reúne todos os setores recebidos, com uma faixa divisória por
    setor. O cabeçalho é exibido uma vez e não é repetido nas páginas impressas.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.page import PageMargins
    from openpyxl.worksheet.properties import PageSetupProperties
    from openpyxl.worksheet.datavalidation import DataValidation

    itens = _filtrar(linhas_mapa, incluir_vagos)
    wb = Workbook()
    ws = wb.active
    ws.title = "Mapa das Copeiras"
    ws.sheet_view.showGridLines = False

    verde = "0F3D2E"
    verde_claro = "DDEFE4"
    laranja = "E58A36"
    laranja_claro = "FCE4D6"
    azul_claro = "DDEBF7"
    cinza_claro = "E7E6E6"
    borda_cor = "A6A6A6"
    branco = "FFFFFF"
    texto = "23312C"
    fina = Side(style="thin", color=borda_cor)
    media = Side(style="medium", color=verde)
    borda = Border(left=fina, right=fina, top=fina, bottom=fina)
    borda_setor = Border(top=media, bottom=media)

    larguras = {
        "A": 8, "B": 25, "C": 10, "D": 17, "E": 24, "F": 24, "G": 24,
        "H": 24, "I": 24, "J": 24, "K": 9, "L": 8, "M": 9, "N": 8,
        "O": 8, "P": 8, "Q": 8,
    }
    for coluna, largura in larguras.items():
        ws.column_dimensions[coluna].width = largura

    ws.merge_cells("A1:Q1")
    ws["A1"] = "MAPA DE DIETAS E SUPLEMENTAÇÃO — COPA / COPEIRAS"
    ws["A1"].font = Font(name="Arial", size=15, bold=True, color=verde)
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    pacientes = [item for item in itens if item.get("registro")]
    ws.merge_cells("A2:C2")
    ws["A2"] = "SETOR: " + str(setor_nome or "Todos os setores").replace("_", " ")
    ws.merge_cells("D2:F2")
    ws["D2"] = "DATA: " + _fmt_data(data_iso)
    ws.merge_cells("G2:I2")
    ws["G2"] = f"PACIENTES: {len(pacientes)}"
    ws.merge_cells("J2:Q2")
    ws["J2"] = "Alergias/intolerâncias: conferir a coluna vermelha."
    for faixa in ("A2:C2", "D2:F2", "G2:I2", "J2:Q2"):
        ws[faixa.split(":")[0]].font = Font(name="Arial", size=9, bold=True, color=verde)
        ws[faixa.split(":")[0]].alignment = Alignment(vertical="center", wrap_text=True)
        for linha in ws[faixa]:
            for celula in linha:
                celula.fill = PatternFill("solid", fgColor="F2F6F3")
                celula.border = borda
    ws.row_dimensions[2].height = 25

    ws.merge_cells("A3:I3")
    ws["A3"] = "NUTRICIONISTA: ______________________________________________"
    ws.merge_cells("J3:Q3")
    ws["J3"] = "COPEIRAS: __________________________________________"
    for celula in (ws["A3"], ws["J3"]):
        celula.font = Font(name="Arial", size=9, bold=True, color=texto)
        celula.alignment = Alignment(vertical="center")
    ws.row_dimensions[3].height = 22

    grupos_cabecalho = (
        (1, 3, "IDENTIFICAÇÃO", verde),
        (4, 5, "PRESCRIÇÃO", verde),
        (6, 8, "ALERTAS E PERFIL ALIMENTAR", "9C3B32"),
        (9, 10, "SUPLEMENTAÇÃO", "548235"),
        (11, 11, "ACOMP.", verde),
        (12, 17, "CONFERÊNCIA DE ENTREGA — COPEIRA", verde),
    )
    for inicio, fim, titulo, cor in grupos_cabecalho:
        if inicio != fim:
            ws.merge_cells(start_row=4, start_column=inicio, end_row=4, end_column=fim)
        celula = ws.cell(row=4, column=inicio, value=titulo)
        for coluna in range(inicio, fim + 1):
            faixa = ws.cell(row=4, column=coluna)
            faixa.font = Font(name="Arial", size=8, bold=True, color=branco)
            faixa.fill = PatternFill("solid", fgColor=cor)
            faixa.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            faixa.border = borda
    ws.row_dimensions[4].height = 22

    cabecalhos = [
        "Leito", "Paciente", "Idade", "Dieta base", "Característica da dieta",
        "ALERGIA / INTOLERÂNCIA", "AVERSÕES (não oferecer)", "Preferências",
        "Suplemento", "Horário / Qtde", "Acomp.", "Desj.", "Colação",
        "Almoço", "Lanche", "Jantar", "Ceia",
    ]
    for indice, titulo in enumerate(cabecalhos, 1):
        celula = ws.cell(row=5, column=indice, value=titulo)
        cor = "9C3B32" if indice == 6 else ("548235" if indice in (9, 10) else verde)
        celula.font = Font(name="Arial", size=8, bold=True, color=branco)
        celula.fill = PatternFill("solid", fgColor=cor)
        celula.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        celula.border = borda
    ws.row_dimensions[5].height = 34

    dados_inicio = 6
    linha_atual = dados_inicio
    setor_anterior = None
    validacao = DataValidation(type="list", formula1='"✔,R,J,A"', allow_blank=True)
    validacao.error = "Use somente: ✔, R, J ou A."
    validacao.errorTitle = "Código de conferência inválido"
    validacao.prompt = "✔ entregue | R recusou | J jejum/suspenso | A ausente"
    validacao.promptTitle = "Conferência da entrega"
    ws.add_data_validation(validacao)

    for item in itens:
        leito = item.get("leito") or {}
        setor = str(leito.get("setor") or "Setor não identificado").strip()
        sigla = str(leito.get("sigla_setor") or "").strip()
        grupo = str(leito.get("grupo_setor") or "").strip()
        chave_setor = (grupo, setor, sigla)
        if chave_setor != setor_anterior:
            ws.merge_cells(start_row=linha_atual, start_column=1,
                           end_row=linha_atual, end_column=17)
            faixa = ws.cell(row=linha_atual, column=1)
            identificacao = f"{grupo} · " if grupo else ""
            identificacao += setor + (f" ({sigla})" if sigla else "")
            faixa.value = identificacao.upper()
            faixa.font = Font(name="Arial", size=9, bold=True, color=verde)
            faixa.alignment = Alignment(horizontal="center", vertical="center")
            for coluna in range(1, 18):
                celula_faixa = ws.cell(row=linha_atual, column=coluna)
                celula_faixa.fill = PatternFill("solid", fgColor=cinza_claro)
                celula_faixa.border = borda_setor
            ws.row_dimensions[linha_atual].height = 22
            linha_atual += 1
            setor_anterior = chave_setor

        dados = _dados_linha_copeiras(item, data_iso, db_path=db_path)
        if dados.get("vago"):
            valores = [dados["leito"], "— leito vago —"] + [""] * 15
            for coluna, valor in enumerate(valores, 1):
                celula = ws.cell(row=linha_atual, column=coluna, value=valor or None)
                celula.font = Font(name="Arial", size=8, color=texto)
                celula.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                celula.border = borda
            ws.row_dimensions[linha_atual].height = 22
            linha_atual += 1
            continue

        caracteristicas = dados["caracteristicas"]
        suplementos = dados["suplementos"]
        quantidade_linhas = max(3, len(caracteristicas), len(suplementos))
        inicio_paciente = linha_atual
        fim_paciente = linha_atual + quantidade_linhas - 1
        valores_base = {
            1: dados["leito"], 2: dados["paciente"], 3: dados["idade"],
            4: dados["dieta"], 6: dados["alergias"], 7: dados["aversoes"],
            8: dados["preferencias"], 11: dados["acompanhante"],
        }
        for deslocamento in range(quantidade_linhas):
            numero_linha = inicio_paciente + deslocamento
            for coluna in range(1, 18):
                celula = ws.cell(row=numero_linha, column=coluna)
                celula.font = Font(name="Arial", size=8, color=texto)
                celula.alignment = Alignment(vertical="center", wrap_text=True)
                celula.border = borda
                if coluna in (5, 9, 10):
                    if coluna == 5 and deslocamento < len(caracteristicas):
                        celula.value = caracteristicas[deslocamento]
                    elif coluna in (9, 10) and deslocamento < len(suplementos):
                        celula.value = suplementos[deslocamento][0 if coluna == 9 else 1] or None
                    celula.alignment = Alignment(
                        horizontal="left", vertical="center", wrap_text=True
                    )
                elif coluna in valores_base and deslocamento == 0:
                    celula.value = valores_base[coluna] or None
                    celula.alignment = Alignment(
                        horizontal="center" if coluna in (1, 3, 4, 11) else "left",
                        vertical="center", wrap_text=True
                    )
                elif coluna >= 12:
                    celula.alignment = Alignment(horizontal="center", vertical="center")
            altura = 23
            for coluna, chave_largura in ((5, "E"), (9, "I"), (10, "J")):
                valor_linha = ws.cell(numero_linha, coluna).value
                if valor_linha:
                    linhas_texto = max(1, math.ceil(len(str(valor_linha)) / (larguras[chave_largura] * 1.25)))
                    altura = max(altura, min(58, 13 * linhas_texto + 5))
            ws.row_dimensions[numero_linha].height = altura

        # Células de identificação e alertas ocupam um bloco por leito; as
        # colunas de características/suplementos continuam em linhas individuais.
        for coluna in (1, 2, 3, 4, 6, 7, 8, 11, 12, 13, 14, 15, 16, 17):
            if fim_paciente > inicio_paciente:
                ws.merge_cells(start_row=inicio_paciente, start_column=coluna,
                               end_row=fim_paciente, end_column=coluna)
        ws.cell(inicio_paciente, 2).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.cell(inicio_paciente, 6).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.cell(inicio_paciente, 7).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.cell(inicio_paciente, 8).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

        if dados["alergias"]:
            for numero_linha in range(inicio_paciente, fim_paciente + 1):
                ws.cell(numero_linha, 6).fill = PatternFill("solid", fgColor="F4CCCC")
                ws.cell(numero_linha, 6).border = borda
            ws.cell(inicio_paciente, 6).font = Font(name="Arial", size=8, bold=True, color="9C0006")
        if suplementos:
            for numero_linha in range(inicio_paciente, fim_paciente + 1):
                for coluna in (9, 10):
                    ws.cell(numero_linha, coluna).fill = PatternFill("solid", fgColor="E2F0D9")
        dieta_normalizada = dados["dieta"].casefold()
        if "enteral" in dieta_normalizada or "mista" in dieta_normalizada:
            for numero_linha in range(inicio_paciente, fim_paciente + 1):
                ws.cell(numero_linha, 4).fill = PatternFill("solid", fgColor=azul_claro)
        elif "jejum" in dieta_normalizada or "zero" in dieta_normalizada:
            for numero_linha in range(inicio_paciente, fim_paciente + 1):
                ws.cell(numero_linha, 4).fill = PatternFill("solid", fgColor=cinza_claro)

        for coluna in range(12, 18):
            validacao.add(ws.cell(row=inicio_paciente, column=coluna))

        linha_atual = fim_paciente + 1

    # Assinaturas ficam acima da legenda; a legenda é sempre a última linha impressa.
    ws.merge_cells(start_row=linha_atual, start_column=1, end_row=linha_atual, end_column=8)
    ws.cell(linha_atual, 1, "NUTRICIONISTA: ______________________________________________")
    ws.merge_cells(start_row=linha_atual, start_column=9, end_row=linha_atual, end_column=17)
    ws.cell(linha_atual, 9, "COPEIRAS: __________________________________________")
    for celula in (ws.cell(linha_atual, 1), ws.cell(linha_atual, 9)):
        celula.font = Font(name="Arial", size=9, bold=True, color=texto)
        celula.alignment = Alignment(vertical="center")
    ws.row_dimensions[linha_atual].height = 24
    linha_atual += 1

    ws.merge_cells(start_row=linha_atual, start_column=1, end_row=linha_atual, end_column=17)
    legenda = (
        "LEGENDA DO PREENCHIMENTO — ✔ Entregue  |  R Recusou  |  "
        "J Jejum/suspenso  |  A Ausente (exame/procedimento)  |  "
        "Vermelho: alergia/intolerância — NÃO SERVIR  |  "
        "Verde: suplemento a entregar  |  Azul: dieta enteral/mista  |  Cinza: jejum."
    )
    ws.cell(linha_atual, 1, legenda)
    ws.cell(linha_atual, 1).font = Font(name="Arial", size=8, bold=True, color=verde)
    ws.cell(linha_atual, 1).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    for coluna in range(1, 18):
        celula_legenda = ws.cell(linha_atual, coluna)
        celula_legenda.fill = PatternFill("solid", fgColor="F2F6F3")
        celula_legenda.border = borda
    ws.row_dimensions[linha_atual].height = 32

    ws.freeze_panes = "A6"
    ws.print_title_rows = None
    ws.print_title_cols = None
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_margins = PageMargins(left=0.2, right=0.2, top=0.3, bottom=0.35,
                                  header=0.1, footer=0.15)
    ws.print_options.horizontalCentered = True
    ws.oddFooter.center.text = "Página &P de &N"
    ws.oddFooter.left.text = "NutriLab · Mapa das Copeiras"
    ws.print_area = f"A1:Q{linha_atual}"

    _salvar_xlsx_validado(wb, caminho)

# --------------------------------------------------------------------------- PDF

_SUBST = {"–": "-", "—": "-", "“": '"', "”": '"', "‘": "'", "’": "'", "…": "...", "≥": ">=", "≤": "<=",
          "→": "->", "•": "-", "×": "x", "\u00a0": " "}


def _l1(txt):
    """Texto compatível com as fontes padrão do FPDF (latin-1)."""
    txt = "" if txt is None else str(txt)
    for a, b in _SUBST.items():
        txt = txt.replace(a, b)
    return unicodedata.normalize("NFC", txt).encode("latin-1", "replace").decode("latin-1")


def _quebrar(pdf, texto, largura):
    """Quebra o texto em linhas que cabem em `largura` mm na fonte atual."""
    saida = []
    for par in _l1(texto).split("\n"):
        atual = ""
        for palavra in par.split(" "):
            cand = palavra if not atual else atual + " " + palavra
            if pdf.get_string_width(cand) <= largura:
                atual = cand
                continue
            if atual:
                saida.append(atual)
            while len(palavra) > 1 and pdf.get_string_width(palavra) > largura:
                k = len(palavra)
                while k > 1 and pdf.get_string_width(palavra[:k]) > largura:
                    k -= 1
                saida.append(palavra[:k])
                palavra = palavra[k:]
            atual = palavra
        saida.append(atual)
    return saida


# geometria (mm), A4 paisagem
_MARG = 8.0
_Y_CAB = 19.0
_H_CAB = 6.5
_Y_MAX = 189.0
_LIN = 3.3
_H_LIN_PAC = [4.4, 3.6, 3.6, 3.6]
_H_MIN = sum(_H_LIN_PAC) + 0.8
_CAP_LINHAS = 9


def _linhas_refeicoes_orais_pdf(db_path, linhas_mapa, data_iso):
    """Monta snapshots diários das seis refeições orais sem inferir oferta/consumo."""
    if not db_path:
        return []
    try:
        import refeicoes_db as rdb
        rdb.inicializar(db_path)
        saida = []
        for item in _filtrar(linhas_mapa, incluir_vagos=False):
            registro = item.get("registro") or {}
            if str(registro.get("via") or "").strip().casefold() != "oral":
                continue
            id_paciente = registro.get("id_paciente")
            if id_paciente in (None, ""):
                continue
            paciente = str(id_paciente)
            registros_dia = rdb.listar_status_refeicoes_paciente_data(
                db_path, paciente, data_iso
            )
            permanencias = rdb.listar_permanencias_paciente(db_path, paciente)
            permanencia_na_data = next(
                (x for x in permanencias
                 if str(x.get("inicio_em") or "")[:10] <= str(data_iso)[:10]
                 and (not x.get("fim_em") or str(x["fim_em"])[:10] >= str(data_iso)[:10])),
                None,
            )
            episodio = (
                registros_dia[0]["id_episodio"] if registros_dia else
                permanencia_na_data["id_episodio"] if permanencia_na_data else
                f"patient:{paciente}:{str(data_iso)[:10]}"
            )
            status_por_refeicao = {
                x["refeicao"]: x for x in registros_dia
                if str(x.get("id_episodio") or "") == str(episodio)
            }
            leito = item.get("leito") or {}
            codigo_leito = leito.get("codigo") or registro.get("leito_codigo") or ""
            for refeicao in rdb.REFEICOES:
                atual = status_por_refeicao.get(refeicao) or {}
                status = atual.get("status") or "pendente"
                rotulos = {
                    "ofertada": "OFERTADA - CONSUMO NAO INFORMADO",
                    "consumida": "CONSUMIDA",
                    "nao_realizada": "NAO REALIZADA - SEM CONSUMO",
                    "nao_ofertada": "NAO OFERTADA / NAO APLICAVEL",
                    "pendente": "PENDENTE / NAO INFORMADO",
                    "fora_periodo": "FORA DO PERIODO DE INTERNACAO",
                }
                oferta = (
                    "SIM" if atual.get("oferta_confirmada") == 1 else
                    "NAO" if atual.get("oferta_confirmada") == 0 else
                    "NAO INFORMADO"
                )
                consumo = (
                    _fmt_num_pt(atual["consumo_percentual"], 1) + "%"
                    if atual.get("consumo_percentual") is not None else "NAO INFORMADO"
                )
                saida.append({
                    "paciente": registro.get("nome_paciente") or "",
                    "leito": codigo_leito,
                    "refeicao": refeicao,
                    "status": rotulos.get(status, "NAO INFORMADO"),
                    "oferta": oferta,
                    "consumo": consumo,
                    "observacao": atual.get("observacao") or "",
                })
        return saida
    except (ImportError, OSError, ValueError, TypeError):
        # A exportação principal do mapa não deve falhar por ausência de módulo
        # ou de banco de refeições; não substitui o registro clínico.
        return []



def exportar_pdf_mapa_mobile(caminho, documento, pdf_factory=None):
    """Gera no servidor o PDF operacional da Copa ou o mapa clínico de visitas."""
    documento = documento if isinstance(documento, dict) else {}
    tipo = str(documento.get("tipo") or "").strip().lower()
    if tipo not in ("copeiras", "visitas"):
        raise ValueError("Tipo de mapa mobile inválido.")
    if pdf_factory is None:
        from fpdf import FPDF as pdf_factory

    if tipo == "copeiras":
        titulo = "MAPA DE DIETAS E SUPLEMENTACAO - COPA / COPEIRAS"
        colunas = [
            ("leito", "LEITO", 12), ("paciente", "PACIENTE", 38),
            ("idade", "IDADE", 14), ("dieta", "DIETA BASE", 27),
            ("caracteristicas", "CARACTERISTICAS DA DIETA", 45),
            ("alergias", "ALERGIAS / INTOLERANCIAS", 45),
            ("aversoes", "AVERSOES - NAO OFERECER", 38),
            ("preferencias", "PREFERENCIAS", 38),
            ("suplemento", "SUPLEMENTO", 50),
            ("horario", "HORARIO / QUANTIDADE", 50),
            ("acompanhante", "ACOMP.", 14),
        ]
    else:
        titulo = "MAPA DE VISITAS NUTRICIONAIS"
        colunas = [
            ("leito", "LEITO", 12), ("paciente", "PACIENTE", 40),
            ("idade", "IDADE", 14), ("sexo_cor", "SEXO / COR", 20),
            ("dieta", "DIETA / VIA", 32), ("antropometria", "ANTROPOMETRIA", 48),
            ("metas", "METAS DIARIAS", 40), ("caracteristicas", "CARACTERISTICAS", 42),
            ("diagnostico", "DIAGNOSTICO / CONDICOES", 52),
            ("alergias", "ALERGIAS / INTOLERANCIAS", 45),
            ("preferencias", "PREFERENCIAS / AVERSOES", 45),
            ("suplemento", "SUPLEMENTACAO / ENTERAL", 52),
        ]

    pdf = pdf_factory(orientation="L", unit="mm", format="A3")
    pdf.set_auto_page_break(False)
    pdf.set_margins(7, 7, 7)
    largura_total = sum(coluna[2] for coluna in colunas)
    largura_util = 406.0
    escala = min(1.0, largura_util / largura_total)
    larguras = [coluna[2] * escala for coluna in colunas]
    inicio_x = 7.0
    y_inicio_cabecalho = 27.0
    altura_cabecalho = 10.0
    y_max = 284.0
    setor_atual = ""

    def cabecalho():
        nonlocal setor_atual
        pdf.add_page()
        pdf.set_text_color(*VERDE_PDF)
        pdf.set_font("Helvetica", "B", 13)
        pdf.text(inicio_x, 12, _l1(titulo))
        pdf.set_font("Helvetica", "", 8)
        pdf.text(inicio_x, 18, _l1("DATA: " + _fmt_data(documento.get("data"))))
        pdf.text(330, 18, _l1("SETOR: " + (setor_atual or "TODOS OS SETORES")))
        x = inicio_x
        pdf.set_draw_color(120, 135, 125)
        for _chave, rotulo, largura in colunas:
            pdf.set_fill_color(*VERDE_PDF)
            pdf.rect(x, y_inicio_cabecalho, largura, altura_cabecalho, "FD")
            pdf.set_text_color(255, 255, 255)
            pdf.set_font("Helvetica", "B", 6.3)
            linhas = _quebrar(pdf, rotulo, max(2, largura - 2))[:2]
            base_y = y_inicio_cabecalho + (altura_cabecalho / 2) - ((len(linhas) - 1) * 2.3 / 2)
            for indice, linha in enumerate(linhas):
                pdf.text(x + max(0.7, (largura - pdf.get_string_width(linha)) / 2),
                         base_y + indice * 2.3 + 0.8, linha)
            x += largura

    def faixa_setor(nome):
        nonlocal setor_atual
        setor_atual = str(nome or "Setor")
        pdf.set_fill_color(221, 239, 228)
        pdf.set_draw_color(15, 61, 46)
        pdf.rect(inicio_x, pdf.get_y() if hasattr(pdf, "get_y") else 0, largura_total * escala, 6, "FD")
        y = pdf.get_y() if hasattr(pdf, "get_y") else 0
        pdf.set_text_color(*VERDE_PDF)
        pdf.set_font("Helvetica", "B", 8)
        pdf.text(inicio_x + 1.5, y + 4.2, _l1(setor_atual))
        return y + 7.0

    def desenhar_linha(registro, y):
        valores = [str(registro.get(chave) or "") for chave, _rotulo, _largura in colunas]
        linhas_por_celula = []
        pdf.set_font("Helvetica", "", 7)
        for indice, valor in enumerate(valores):
            linhas = _quebrar(pdf, valor, max(2, larguras[indice] - 2)) if valor else [""]
            linhas_por_celula.append(linhas[:24] or [""])
        altura = max(10.0, max(len(linhas) for linhas in linhas_por_celula) * 3.3 + 3.0)
        if y + altura > y_max:
            cabecalho()
            y = y_inicio_cabecalho + altura_cabecalho
        x = inicio_x
        for indice, linhas in enumerate(linhas_por_celula):
            largura = larguras[indice]
            if tipo == "copeiras" and indice == 5 and valores[indice].strip():
                pdf.set_fill_color(255, 237, 235)
            elif (indice % 2) == 0:
                pdf.set_fill_color(247, 250, 247)
            else:
                pdf.set_fill_color(255, 255, 255)
            pdf.set_draw_color(185, 195, 188)
            pdf.rect(x, y, largura, altura, "FD")
            pdf.set_text_color(*(VERMELHO_PDF if tipo == "copeiras" and indice == 5 and valores[indice].strip()
                                 else (35, 49, 44)))
            pdf.set_font("Helvetica", "B" if indice == 0 else "", 7)
            for j, linha in enumerate(linhas):
                pdf.text(x + 1.0, y + 3.8 + j * 3.3, _l1(linha))
            x += largura
        return y + altura

    cabecalho()
    y = y_inicio_cabecalho + altura_cabecalho
    setores = documento.get("setores") or []
    for setor in setores:
        if y + 9 > y_max:
            cabecalho()
            y = y_inicio_cabecalho + altura_cabecalho
        nome_setor = str(setor.get("nome") or "Setor")
        if nome_setor != setor_atual:
            setor_atual = nome_setor
            pdf.set_fill_color(221, 239, 228)
            pdf.set_draw_color(15, 61, 46)
            pdf.rect(inicio_x, y, largura_total * escala, 6, "FD")
            pdf.set_text_color(*VERDE_PDF)
            pdf.set_font("Helvetica", "B", 8)
            pdf.text(inicio_x + 1.5, y + 4.2, _l1(nome_setor))
            y += 7.0
        linhas = setor.get("linhas") or []
        if not linhas:
            linhas = [{"leito": "—", "paciente": "Nenhum leito cadastrado"}]
        for registro in linhas:
            if y + 10 > y_max:
                cabecalho()
                y = y_inicio_cabecalho + altura_cabecalho
                pdf.set_fill_color(221, 239, 228)
                pdf.rect(inicio_x, y, largura_total * escala, 6, "FD")
                pdf.set_text_color(*VERDE_PDF)
                pdf.set_font("Helvetica", "B", 8)
                pdf.text(inicio_x + 1.5, y + 4.2, _l1(nome_setor))
                y += 7.0
            y = desenhar_linha(registro, y)
    pdf.output(caminho)
    return caminho


def exportar_pdf_retiradas_mobile(caminho, movimentos, ano, mes, pdf_factory=None):
    """Relatório mensal do livro remoto de entradas e saídas do Almoxarifado."""
    ano, mes = int(ano), int(mes)
    if ano < 2000 or mes < 1 or mes > 12:
        raise ValueError("Competência inválida.")
    if pdf_factory is None:
        from fpdf import FPDF as pdf_factory
    pdf = pdf_factory(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(False)
    pdf.set_margins(10, 10, 10)
    meses = ("", "JANEIRO", "FEVEREIRO", "MARÇO", "ABRIL", "MAIO", "JUNHO",
             "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO")
    linhas = list(movimentos or [])
    total = sum(float(x.get("valor_total") or x.get("custo") or 0) for x in linhas)

    def cabecalho():
        pdf.add_page()
        pdf.set_text_color(*VERDE_PDF)
        pdf.set_font("Helvetica", "B", 14)
        pdf.text(10, 14, _l1("RELATORIO MENSAL DE ENTRADAS E SAIDAS - ALMOXARIFADO"))
        pdf.set_font("Helvetica", "", 8)
        pdf.text(10, 20, _l1("%s / %s  |  Gerado em %s" % (meses[mes], ano, datetime.now().strftime("%d/%m/%Y"))))
        pdf.set_font("Helvetica", "B", 8)
        y = 27
        larguras = (25, 23, 65, 34, 24, 28, 30, 48)
        rotulos = ("DATA", "HORA", "ITEM", "TIPO", "QUANTIDADE", "PREÇO UNIT.", "TOTAL", "RESPONSÁVEL / OBSERVAÇÃO")
        x = 10
        for largura, rotulo in zip(larguras, rotulos):
            pdf.set_fill_color(*VERDE_PDF)
            pdf.rect(x, y, largura, 8, "FD")
            pdf.set_text_color(255, 255, 255)
            pdf.text(x + 1, y + 5.2, _l1(rotulo))
            x += largura
        return y + 8

    y = cabecalho()
    for mov in linhas:
        pdf.set_font("Helvetica", "", 7)
        valores = (
            _fmt_data(mov.get("data")), str(mov.get("hora") or ""),
            str(mov.get("item") or mov.get("nome") or ""),
            str(mov.get("tipo") or mov.get("motivo") or "RETIRADA"),
            _fmt_num_pt(mov.get("quantidade") or mov.get("qtd")),
            ("R$ " + _fmt_num_pt(mov.get("valor_unitario") or mov.get("preco_unitario") or 0, 2, milhar=True)),
            ("R$ " + _fmt_num_pt(mov.get("valor_total") or mov.get("custo") or 0, 2, milhar=True)),
            str(mov.get("responsavel") or mov.get("usuario") or "") + (
                " - " + str(mov.get("observacao") or "") if mov.get("observacao") else ""
            ),
        )
        larguras = (25, 23, 65, 34, 24, 28, 30, 48)
        preparados = []
        for valor, largura in zip(valores, larguras):
            preparados.append(_quebrar(pdf, valor, largura - 2)[:4] or [""])
        altura = max(8, max(len(x) for x in preparados) * 3.2 + 2)
        if y + altura > 192:
            y = cabecalho()
        x = 10
        for indice, (valor, largura) in enumerate(zip(preparados, larguras)):
            pdf.set_fill_color(247, 250, 247)
            pdf.set_draw_color(190, 198, 192)
            pdf.rect(x, y, largura, altura, "FD")
            pdf.set_text_color(35, 49, 44)
            for j, linha in enumerate(valor):
                pdf.text(x + 1, y + 3.8 + j * 3.2, _l1(linha))
            x += largura
        y += altura
    pdf.set_text_color(*VERDE_PDF)
    pdf.set_font("Helvetica", "B", 9)
    pdf.text(10, 202, _l1("Registros: %s  |  Valor total documentado: %s" % (len(linhas), ("R$ " + _fmt_num_pt(total, 2, milhar=True)))))
    pdf.output(caminho)
    return caminho

def exportar_pdf(caminho, linhas_mapa, data_iso, setor_nome, incluir_vagos=True,
                  pdf_factory=None, db_path=None, formato_papel="A4"):
    """Gera o mapa em PDF paisagem A4/A3, dimensionando as linhas pelo conteúdo."""
    formato_papel = str(formato_papel or "A4").upper()
    if formato_papel not in ("A4", "A3"):
        raise ValueError("Formato de papel inválido. Use A4 ou A3.")
    if pdf_factory is None:
        from fpdf import FPDF as pdf_factory
    pdf = pdf_factory(orientation="L", unit="mm", format=formato_papel)
    pdf.set_auto_page_break(False)
    pdf.set_margins(5, 5, 5)
    colunas = _colunas(setor_nome)
    total = sum(c[2] for c in colunas)
    largura_pagina = 297.0 if formato_papel == "A4" else 420.0
    escala = min(1.0, (largura_pagina - 10.0) / total)
    larguras = [c[2] * escala for c in colunas]
    xs = [5.0]
    for largura in larguras[:-1]:
        xs.append(xs[-1] + largura)

    itens = []
    for item in _filtrar(linhas_mapa, incluir_vagos):
        textos = textos_linha(item["leito"], item["registro"], True, db_path=db_path)
        linhas_celulas = []
        for indice, coluna in enumerate(colunas):
            valor = _valor_coluna(textos, coluna[0])
            if not valor:
                linhas_celulas.append([])
                continue
            pdf.set_font("Helvetica", "B" if coluna[0] == "leito" else "", 5.2)
            linhas_celulas.append(_quebrar(pdf, str(valor), max(1, larguras[indice] - 1)) or [""])
        itens.append((textos, linhas_celulas))

    def cabecalho():
        pdf.set_text_color(*VERDE_PDF)
        pdf.set_font("Helvetica", "B", 12)
        pdf.text(5, 10, "SETOR DE NUTRICAO")
        pdf.set_font("Helvetica", "B", 10)
        pdf.text(5, 15, _l1(_titulo_mapa(setor_nome)))
        pdf.set_font("Helvetica", "", 7)
        pdf.text(5, 19, _l1("DATA DO MAPA: " + _fmt_data(data_iso)))
        pdf.set_fill_color(*VERDE_PDF)
        pdf.set_draw_color(90, 90, 90)
        pdf.set_font("Helvetica", "B", 5)
        chaves = [coluna[0] for coluna in colunas]
        grupos = {"CARACTERÍSTICA": [k for k in chaves if k.startswith("carac_")],
                  "CONSISTÊNCIA": [k for k in chaves if k.startswith("cons_")]}
        agrupadas = set()
        for titulo, keys in grupos.items():
            if keys:
                indices = [chaves.index(k) for k in keys]
                inicio, fim = min(indices), max(indices)
                x, largura = xs[inicio], sum(larguras[inicio:fim + 1])
                pdf.set_fill_color(*VERDE_PDF)
                pdf.rect(x, 23, largura, 4, "FD")
                pdf.set_text_color(255, 255, 255)
                texto = _l1(titulo)
                pdf.text(x + max(0.3, (largura - pdf.get_string_width(texto)) / 2), 25.8, texto)
                agrupadas.update(indices)
        for indice, (_key, title, _w, _x) in enumerate(colunas):
            x, largura = xs[indice], larguras[indice]
            if indice in agrupadas:
                pdf.set_fill_color(*VERDE_PDF)
                pdf.rect(x, 27, largura, 4, "FD")
                pdf.set_text_color(255, 255, 255)
                texto = _l1(title.upper())
                pdf.text(x + max(0.2, (largura - pdf.get_string_width(texto)) / 2), 29.8, texto)
            else:
                pdf.set_fill_color(*(LARANJA_PDF if _key in ("supl", "supl_inst") else VERDE_PDF))
                pdf.rect(x, 23, largura, 8, "FD")
                pdf.set_text_color(255, 255, 255)
                linhas = _quebrar(pdf, _l1(title.upper()), max(1, largura - 1))[:2]
                passo_cab = 2.2
                inicio_y = 27 - ((len(linhas) - 1) * passo_cab / 2)
                for j, linha in enumerate(linhas):
                    pdf.text(x + max(0.2, (largura - pdf.get_string_width(linha)) / 2),
                             inicio_y + j * passo_cab, linha)

    pdf.add_page()
    cabecalho()
    y = 33
    indice_paciente = next((i for i, coluna in enumerate(colunas) if coluna[0] == "paciente"), None)
    linhas_maximas = 60
    passo = 2.35

    for textos, linhas_celulas in itens:
        max_linhas = max((len(linhas) for linhas in linhas_celulas), default=1)
        nome_paciente = ""
        if indice_paciente is not None and linhas_celulas[indice_paciente]:
            nome_paciente = linhas_celulas[indice_paciente][0]

        for bloco, inicio_linha in enumerate(range(0, max_linhas, linhas_maximas)):
            fim_linha = min(max_linhas, inicio_linha + linhas_maximas)
            linhas_bloco = [linhas[inicio_linha:fim_linha] for linhas in linhas_celulas]
            if bloco and indice_paciente is not None:
                if not linhas_bloco[indice_paciente]:
                    linhas_bloco[indice_paciente] = [nome_paciente + " (continuação)"]
                else:
                    linhas_bloco[indice_paciente][0] = nome_paciente + " (continuação)"
            quantidade = max((len(linhas) for linhas in linhas_bloco), default=1)
            altura = max(9.0, quantidade * passo + 2.0)
            if y + altura > 198:
                pdf.add_page()
                cabecalho()
                y = 33
            pdf.set_draw_color(130, 130, 130)
            for indice_coluna, (x, largura) in enumerate(zip(xs, larguras)):
                if colunas[indice_coluna][0] in ("supl", "supl_inst"):
                    pdf.set_fill_color(*LARANJA_PDF)
                    pdf.rect(x, y, largura, altura, "F")
                pdf.rect(x, y, largura, altura, "D")
            for indice, linhas in enumerate(linhas_bloco):
                if not linhas:
                    continue
                key = colunas[indice][0]
                for j, linha in enumerate(linhas):
                    if not linha:
                        continue
                    estilo = "B" if key == "leito" or (key == "paciente" and j == 0) else ""
                    pdf.set_font("Helvetica", estilo, 6 if key == "paciente" and j == 0 else 5.2)
                    # O IMC e sua classificação mantêm o destaque clínico em vermelho.
                    if key == "paciente" and (linha.startswith("IMC") or linha.startswith("(") or linha.startswith(" (")):
                        pdf.set_text_color(*VERMELHO_PDF)
                    else:
                        pdf.set_text_color(*VERDE_PDF)
                    if key == "paciente":
                        x_texto = xs[indice] + 0.5
                    else:
                        x_texto = xs[indice] + max(0.3, (larguras[indice] - pdf.get_string_width(linha)) / 2)
                    pdf.text(x_texto, y + 3.0 + j * passo, linha)
            pdf.set_text_color(*VERDE_PDF)
            y += altura

    # Anexa uma folha operacional específica: as seis refeições orais por
    # paciente/data, mantendo "não informado" quando não existe marcação.
    refeicoes_pdf = _linhas_refeicoes_orais_pdf(db_path, linhas_mapa, data_iso)
    pdf.add_page()
    pdf.set_text_color(*VERDE_PDF)
    pdf.set_font("Helvetica", "B", 12)
    pdf.text(5, 10, _l1("REGISTRO DIARIO DAS REFEICOES ORAIS"))
    pdf.set_font("Helvetica", "", 7)
    pdf.text(5, 15, _l1("SETOR: " + setor_nome + " | DATA: " + _fmt_data(data_iso)))
    colunas_ref = [
        ("PACIENTE", 43), ("LEITO", 14), ("REFEICAO", 24),
        ("SITUACAO REGISTRADA", 54), ("OFERTA", 22),
        ("CONSUMO INFORMADO", 34), ("OBSERVACAO", 95),
    ]
    x = 5.0
    pdf.set_fill_color(*VERDE_PDF)
    pdf.set_draw_color(90, 90, 90)
    pdf.set_font("Helvetica", "B", 6)
    posicoes_ref = []
    for titulo, largura in colunas_ref:
        posicoes_ref.append((x, largura))
        pdf.rect(x, 20, largura, 7, "FD")
        pdf.set_text_color(255, 255, 255)
        texto = _l1(titulo)
        pdf.text(x + 0.8, 24.5, texto)
        x += largura
    y_ref = 27
    if not refeicoes_pdf:
        pdf.set_text_color(*VERDE_PDF)
        pdf.set_font("Helvetica", "", 8)
        pdf.text(5, 34, _l1("Nenhum registro oral vinculado a paciente com identificador estavel foi encontrado para esta data."))
    for registro_ref in refeicoes_pdf:
        valores = [
            registro_ref["paciente"], registro_ref["leito"],
            registro_ref["refeicao"].replace("_", " ").upper(),
            registro_ref["status"], registro_ref["oferta"],
            registro_ref["consumo"], registro_ref["observacao"],
        ]
        quebradas = []
        pdf.set_font("Helvetica", "", 5.5)
        for valor, (_x, largura) in zip(valores, posicoes_ref):
            quebradas.append(_quebrar(pdf, _l1(valor), max(1, largura - 1.5)) or [""])
        altura_ref = max(6.5, max(len(x) for x in quebradas) * 2.3 + 1.5)
        if y_ref + altura_ref > 198:
            pdf.add_page()
            pdf.set_text_color(*VERDE_PDF)
            pdf.set_font("Helvetica", "B", 12)
            pdf.text(5, 10, _l1("REGISTRO DIARIO DAS REFEICOES ORAIS - CONTINUACAO"))
            pdf.set_font("Helvetica", "B", 6)
            for titulo, (x, largura) in zip((x[0] for x in colunas_ref), posicoes_ref):
                pdf.set_fill_color(*VERDE_PDF)
                pdf.rect(x, 20, largura, 7, "FD")
                pdf.set_text_color(255, 255, 255)
                pdf.text(x + 0.8, 24.5, _l1(titulo))
            y_ref = 27
        for (x, largura), linhas_valor in zip(posicoes_ref, quebradas):
            pdf.set_draw_color(130, 130, 130)
            pdf.rect(x, y_ref, largura, altura_ref, "D")
            pdf.set_text_color(*VERDE_PDF)
            pdf.set_font("Helvetica", "", 5.5)
            for indice_linha, linha in enumerate(linhas_valor):
                pdf.text(x + 0.6, y_ref + 2.8 + indice_linha * 2.3, linha)
        y_ref += altura_ref
    pdf.output(caminho)
    return caminho




def exportar_excel_mapa_mobile(caminho, documento):
    """Gera XLSX do mesmo snapshot de mapa utilizado na visualização mobile."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter

    documento = documento if isinstance(documento, dict) else {}
    tipo = str(documento.get("tipo") or "").strip().lower()
    if tipo not in ("copeiras", "visitas"):
        raise ValueError("Tipo de mapa mobile inválido.")
    if tipo == "copeiras":
        titulo = "MAPA DE DIETAS E SUPLEMENTAÇÃO — COPA"
        colunas = [
            ("leito", "Leito", 12), ("paciente", "Paciente", 30),
            ("idade", "Idade", 12), ("dieta", "Dieta base", 24),
            ("caracteristicas", "Características da dieta", 34),
            ("alergias", "Alergias / intolerâncias", 34),
            ("aversoes", "Aversões — não oferecer", 28),
            ("preferencias", "Preferências", 28),
            ("suplemento", "Suplementação", 38),
            ("horario", "Horários / quantidade", 34),
            ("acompanhante", "Acompanhante", 14),
        ]
    else:
        titulo = "MAPA DE VISITAS NUTRICIONAIS"
        colunas = [
            ("leito", "Leito", 12), ("paciente", "Paciente", 30),
            ("idade", "Idade", 12), ("sexo_cor", "Sexo / cor", 18),
            ("dieta", "Dieta / via", 25), ("antropometria", "Antropometria", 34),
            ("metas", "Metas diárias", 30), ("caracteristicas", "Características", 32),
            ("diagnostico", "Diagnóstico / condições", 38),
            ("alergias", "Alergias / intolerâncias", 34),
            ("preferencias", "Preferências / aversões", 34),
            ("suplemento", "Suplementação / enteral", 40),
        ]

    wb = Workbook()
    ws = wb.active
    ws.title = "Mapa Copa" if tipo == "copeiras" else "Visitas"
    verde = "174F3A"
    verde_claro = "DDEFE4"
    branco = "FFFFFF"
    cinza = "E8EEE9"
    laranja_claro = "FFF0D9"
    vermelho_claro = "FCE7E5"
    linha = Side(style="thin", color="BAC8BE")
    ultima_coluna = len(colunas)

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ultima_coluna)
    ws.cell(1, 1, titulo)
    ws.cell(1, 1).font = Font(bold=True, size=15, color=verde)
    ws.cell(1, 1).alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 26
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ultima_coluna)
    ws.cell(2, 1, "Data: %s" % _fmt_data(documento.get("data")))
    ws.cell(2, 1).font = Font(size=10, color="40564A")
    ws.freeze_panes = "A5"
    ws.sheet_view.showGridLines = False

    for idx, (_, rotulo, largura) in enumerate(colunas, 1):
        celula = ws.cell(4, idx, rotulo)
        celula.fill = PatternFill("solid", fgColor=verde)
        celula.font = Font(bold=True, color=branco)
        celula.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        celula.border = Border(left=linha, right=linha, top=linha, bottom=linha)
        ws.column_dimensions[get_column_letter(idx)].width = largura
    ws.row_dimensions[4].height = 30

    atual = 5
    setores = documento.get("setores") or []
    for setor in setores:
        ws.merge_cells(start_row=atual, start_column=1, end_row=atual, end_column=ultima_coluna)
        cab = ws.cell(atual, 1, str(setor.get("nome") or "Setor"))
        cab.fill = PatternFill("solid", fgColor=verde_claro)
        cab.font = Font(bold=True, color=verde)
        cab.alignment = Alignment(vertical="center")
        atual += 1
        registros = setor.get("linhas") or []
        for registro in registros:
            for idx, (chave, _, _) in enumerate(colunas, 1):
                valor = registro.get(chave)
                celula = ws.cell(atual, idx, "" if valor is None else str(valor))
                celula.alignment = Alignment(vertical="top", wrap_text=True)
                celula.border = Border(left=linha, right=linha, top=linha, bottom=linha)
                if (atual % 2) == 0:
                    celula.fill = PatternFill("solid", fgColor="F7FAF7")
                if tipo == "copeiras" and chave == "alergias" and str(valor or "").strip():
                    celula.fill = PatternFill("solid", fgColor=vermelho_claro)
                    celula.font = Font(color="9C2F24", bold=True)
                elif tipo == "copeiras" and chave == "suplemento" and str(valor or "").strip():
                    celula.fill = PatternFill("solid", fgColor=laranja_claro)
            ws.row_dimensions[atual].height = 42
            atual += 1
        if not registros:
            ws.cell(atual, 1, "Nenhum paciente/leito registrado.")
            atual += 1
    if atual == 5:
        ws.cell(5, 1, "Nenhum setor ou registro disponível.")
    ws.auto_filter.ref = "A4:%s%d" % (get_column_letter(ultima_coluna), max(4, atual - 1))
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_view.zoomScale = 80
    _salvar_xlsx_validado(wb, caminho)
    return caminho


def exportar_xlsx_retiradas_mobile(caminho, movimentos):
    """Gera planilha auditável das entradas e saídas mensais do Almoxarifado."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter

    registros = list(movimentos or [])
    wb = Workbook()
    ws = wb.active
    ws.title = "Movimentações"
    titulo = "MOVIMENTAÇÕES MENSAIS — ENTRADAS E SAÍDAS"
    ws.merge_cells("A1:K1")
    ws["A1"] = titulo
    ws["A1"].font = Font(bold=True, size=14, color="174F3A")
    ws.row_dimensions[1].height = 24
    cabecalhos = [
        "Data", "Hora", "Item", "Unidade", "Operação", "Motivo",
        "Quantidade", "Valor unitário (R$)", "Valor total (R$)",
        "Responsável", "Observação",
    ]
    larguras = [13, 11, 32, 12, 14, 28, 15, 19, 19, 24, 42]
    verde = "174F3A"
    borda = Side(style="thin", color="BAC8BE")
    for idx, (rotulo, largura) in enumerate(zip(cabecalhos, larguras), 1):
        c = ws.cell(3, idx, rotulo)
        c.fill = PatternFill("solid", fgColor=verde)
        c.font = Font(bold=True, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = Border(left=borda, right=borda, top=borda, bottom=borda)
        ws.column_dimensions[get_column_letter(idx)].width = largura
    for num_linha, mov in enumerate(registros, 4):
        valores = [
            mov.get("data"), mov.get("hora"), mov.get("item"), mov.get("unidade"),
            mov.get("tipo") or mov.get("operacao"), mov.get("motivo") or "",
            mov.get("quantidade") or mov.get("qtd") or 0,
            mov.get("valor_unitario") if mov.get("valor_unitario") is not None else mov.get("preco_unitario"),
            mov.get("valor_total") if mov.get("valor_total") is not None else mov.get("custo"),
            mov.get("responsavel") or mov.get("usuario") or "", mov.get("observacao") or "",
        ]
        for idx, valor in enumerate(valores, 1):
            c = ws.cell(num_linha, idx, valor)
            c.alignment = Alignment(vertical="top", wrap_text=True)
            c.border = Border(left=borda, right=borda, top=borda, bottom=borda)
            if num_linha % 2 == 0:
                c.fill = PatternFill("solid", fgColor="F7FAF7")
            if idx in (8, 9) and isinstance(valor, (int, float)):
                c.number_format = '"R$" #,##0.00'
            if idx == 7 and isinstance(valor, (int, float)):
                c.number_format = '#,##0.###'
        ws.row_dimensions[num_linha].height = 28
    linha_total = max(4, len(registros) + 4)
    ws.cell(linha_total, 6, "Total documentado")
    ws.cell(linha_total, 6).font = Font(bold=True, color=verde)
    ws.cell(linha_total, 7, "=SUM(G4:G%d)" % max(3, linha_total - 1))
    ws.cell(linha_total, 9, "=SUM(I4:I%d)" % max(3, linha_total - 1))
    ws.cell(linha_total, 7).number_format = '#,##0.###'
    ws.cell(linha_total, 9).number_format = '"R$" #,##0.00'
    for celula in ws[linha_total]:
        celula.font = Font(bold=True, color=verde)
    ws.freeze_panes = "A4"
    ws.auto_filter.ref = "A3:K%d" % max(3, linha_total - 1)
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    _salvar_xlsx_validado(wb, caminho)
    return caminho
