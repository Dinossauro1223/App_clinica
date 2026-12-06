# -*- coding: utf-8 -*-
"""Resumo clínico compartilhado pelo mapa, PDF e XLSX.

O módulo formata os dados persistidos e reutiliza os motores oficiais de cálculo.
Não infere composição nutricional, não altera prescrição e não estima consumo.
"""
import math


def _num(valor):
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


def numero_pt(valor, casas=1, milhar=False):
    numero = _num(valor)
    if numero is None:
        return ""
    texto = f"{numero:,.{casas}f}" if milhar else f"{numero:.{casas}f}"
    texto = texto.replace(",", "#").replace(".", ",").replace("#", ".")
    return texto.rstrip("0").rstrip(",") if casas else texto


def origem_medida(codigo):
    """R legado permanece distinto: o formulário antigo dizia 'Real', não 'Aferida'."""
    return {
        "A": "Aferida",
        "I": "Referida",
        "E": "Estimada",
        "R": "Real (origem não diferenciada no registro antigo)",
    }.get(str(codigo or "").strip().upper(), "Origem não informada")


def _json_objeto(valor):
    if isinstance(valor, dict):
        return valor
    try:
        import json
        objeto = json.loads(valor or "{}")
        return objeto if isinstance(objeto, dict) else {}
    except (TypeError, ValueError):
        return {}


def peso_para_calculo(registro):
    """Prioriza peso ajustado já calculado e salvo pela avaliação antropométrica."""
    avaliacao = _json_objeto(registro.get("avaliacao_json"))
    resultado = avaliacao.get("resultado") or {}
    if resultado.get("amputacao_valida") is False:
        return None
    ajustado = _num(resultado.get("ajustado"))
    if ajustado is None:
        ajustado = _num(avaliacao.get("peso_ajustado"))
    if ajustado is not None and ajustado > 0:
        return ajustado
    peso = _num(registro.get("peso_kg"))
    return peso if peso is not None and peso > 0 else None


def texto_antropometria(registro):
    linhas = []
    for campo, rotulo, origem, unidade, casas in (
        ("altura_cm", "Altura", "altura_origem", "cm", 1),
        ("peso_kg", "Peso", "peso_origem", "kg", 1),
        ("aj_cm", "AJ", "aj_origem", "cm", 1),
        ("pp_cm", "PP", "pp_origem", "cm", 1),
        ("pb_cm", "PB", "pb_origem", "cm", 1),
    ):
        valor = registro.get(campo)
        if valor in (None, ""):
            continue
        fonte = origem_medida(registro.get(origem))
        linhas.append(f"{rotulo}: {numero_pt(valor, casas)} {unidade} — {fonte}")
    if registro.get("imc") not in (None, ""):
        linha = f"IMC: {numero_pt(registro.get('imc'), 1)} kg/m²"
        if registro.get("imc_class"):
            linha += f" ({registro['imc_class']})"
        linhas.append(linha)
    return linhas


def texto_metas(registro):
    linhas = []
    meta_kcal = _num(registro.get("meta_kcal"))
    meta_ptn = _num(registro.get("meta_proteina_g"))
    if meta_kcal is not None and meta_kcal > 0:
        linhas.append(f"Meta de energia: {numero_pt(meta_kcal, 0, True)} kcal/dia")
    if meta_ptn is not None and meta_ptn > 0:
        linha = f"Meta proteica: {numero_pt(meta_ptn, 1)} g/dia"
        peso = peso_para_calculo(registro)
        if peso:
            linha += f" · {numero_pt(meta_ptn / peso, 2)} g/kg/dia"
        else:
            linha += " · g/kg não calculável (peso de referência indisponível)"
        linhas.append(linha)
    return linhas


def texto_funcao_intestinal(registro):
    estado = registro.get("fi_estado")
    if estado == "P":
        frequencia = _num(registro.get("fi_freq"))
        return "Presente" + (f" · {numero_pt(frequencia, 1)}x/dia" if frequencia is not None else "")
    if estado == "A":
        dias = registro.get("fi_dias_ausente")
        return "Ausente" + (f" · {int(dias)} dia(s)" if dias not in (None, "") else "")
    return "Não informado"


def texto_preferencias(registro):
    saida = []
    prefere = str(registro.get("obs_sim") or "").strip()
    nao_gosta = str(registro.get("obs_nao") or "").strip()
    if prefere:
        saida.append("Prefere consumir: " + prefere)
    if nao_gosta:
        saida.append("Não gosta de consumir: " + nao_gosta)
    return saida


def texto_suplementos(registro):
    refeicoes = {
        "desjejum": "Desjejum", "colacao": "Colação", "almoco": "Almoço",
        "lanche": "Lanche", "jantar": "Jantar", "ceia": "Ceia",
    }
    linhas = []
    for item in registro.get("suplementos") or []:
        nome = str(item.get("nome") or "Suplemento").strip()
        unidade = str(item.get("unidade") or "").strip()
        qtd = item.get("qtd_dia")
        dose = item.get("ml_oferta")
        horarios = item.get("refeicoes") or []
        if dose not in (None, "") and horarios:
            linhas.append(
                f"{nome}: {numero_pt(dose, 1)} {unidade or 'mL'}/oferta × {len(horarios)} "
                f"= {numero_pt(qtd, 1) if qtd not in (None, '') else '—'} {unidade or 'mL'}/dia"
            )
        elif qtd not in (None, ""):
            linhas.append(f"{nome}: {numero_pt(qtd, 1)} {unidade or 'unidade'}/dia")
        else:
            linhas.append(f"{nome}: dose diária não informada")
        if horarios:
            linhas[-1] += " (" + ", ".join(refeicoes.get(x, x) for x in horarios) + ")"
        agua = _num(item.get("agua_ml"))
        if agua is not None and agua > 0:
            linhas[-1] += f"; água adicional: {numero_pt(agua, 1)} mL"
        if item.get("batido_fruta"):
            linhas[-1] += "; batido com fruta"
    return linhas


def calcular_adequacao(registro, db_path=None):
    """Calcula oferta prevista a partir das regras existentes no editor do mapa."""
    via = str(registro.get("via") or "").casefold()
    meta_kcal = _num(registro.get("meta_kcal"))
    meta_ptn = _num(registro.get("meta_proteina_g"))
    if meta_kcal is None or meta_kcal <= 0 or meta_ptn is None or meta_ptn <= 0:
        return {"status": "pendente", "mensagem": "Metas energética e proteica não informadas.", "linhas": []}

    import suplementos_calculos as sc
    peso = peso_para_calculo(registro)
    itens = registro.get("suplementos") or []

    if via == "enteral":
        oferta = sc.calcular_oferta(
            itens, peso_kg=peso, meta_kcal=meta_kcal, meta_proteina_g=meta_ptn
        )
        energia = oferta["totais"].get("kcal_100")
        proteina = oferta["totais"].get("ptn_100")
        linhas = []
        if energia is not None:
            pct = oferta.get("percentual_meta_kcal")
            linhas.append(
                f"Oferta enteral: {numero_pt(energia, 0, True)} kcal/dia"
                + (f" ({numero_pt(pct, 1)}% da meta)" if pct is not None else "")
            )
        else:
            linhas.append("Energia enteral: pendente — confira dose e composição da fórmula.")
        if proteina is not None:
            pct = oferta.get("percentual_meta_proteina")
            linha = f"Proteína enteral: {numero_pt(proteina, 1)} g/dia"
            if pct is not None:
                linha += f" ({numero_pt(pct, 1)}% da meta)"
            if peso:
                linha += f" · {numero_pt(proteina / peso, 2)} g/kg/dia"
            linhas.append(linha)
        else:
            linhas.append("Proteína enteral: pendente — confira dose e composição da fórmula.")
        return {
            "status": "calculado" if energia is not None and proteina is not None else "incompleto",
            "mensagem": "Aporte prescrito pelos itens e snapshots das fichas técnicas registrados no mapa.",
            "linhas": linhas,
            "kcal_dia": energia, "proteina_g_dia": proteina,
            "adequacao_kcal_pct": oferta.get("percentual_meta_kcal"),
            "adequacao_proteina_pct": oferta.get("percentual_meta_proteina"),
            "pendencias": oferta.get("pendencias") or [],
        }

    if via != "oral":
        return {"status": "nao_aplicavel", "mensagem": "Via oral/enteral não aplicável no registro.", "linhas": []}
    if str(registro.get("consistencia") or "").casefold() != "livre":
        return {
            "status": "pendente", "mensagem": "Cálculo automático do cardápio está habilitado apenas para via oral com consistência livre.",
            "linhas": ["Adequação oral: pendente para a consistência registrada."],
        }
    if not db_path:
        return {"status": "pendente", "mensagem": "Banco do cardápio indisponível.", "linhas": ["Adequação oral: pendente — banco do cardápio indisponível."]}

    try:
        import gestao_alimentar_db as ga
        data = registro.get("data_exibicao") or registro.get("data")
        menu = ga.listar_preparacoes_dia(db_path, data)
        fichas_catalogo = {int(f["id_ficha"]): f for f in ga.listar_fichas(db_path)}
        fichas, pendencias = [], []
        for preparacao in menu:
            id_ficha = preparacao.get("id_ficha")
            nome = preparacao.get("nome") or "Preparação"
            if not id_ficha:
                pendencias.append(f"{nome} sem ficha técnica")
                continue
            ficha = fichas_catalogo.get(int(id_ficha))
            if not ficha:
                pendencias.append(f"{nome} com ficha ausente ou inativa")
                continue
            publico = ficha.get("publico", "revisar")
            if publico == "paciente_sem_sal":
                fichas.append({"id_ficha": int(id_ficha), "porcoes": 1})
            elif publico == "revisar":
                pendencias.append(f"{ficha.get('nome') or nome} sem classificação de público")
        if pendencias:
            return {
                "status": "pendente",
                "mensagem": "Cardápio com pendências: " + "; ".join(pendencias[:5]),
                "linhas": ["Adequação oral pendente: " + "; ".join(pendencias[:5])],
            }
        if not fichas:
            return {
                "status": "pendente", "mensagem": "Não há fichas de paciente (sem sal) vinculadas ao cardápio.",
                "linhas": ["Adequação oral pendente: não há fichas de paciente vinculadas ao cardápio."],
            }

        oral = ga.calcular_adequacao_oral(db_path, fichas, meta_kcal, meta_ptn)
        sup = sc.calcular_oferta(itens, peso_kg=peso, meta_kcal=meta_kcal, meta_proteina_g=meta_ptn)
        energia_oral = oral["energia"].get("oferta_alimentacao")
        proteina_oral = oral["proteina"].get("oferta_alimentacao")
        energia_sup = sup["totais"].get("kcal_100")
        proteina_sup = sup["totais"].get("ptn_100")
        energia_total = energia_oral + energia_sup if energia_oral is not None and energia_sup is not None else None
        proteina_total = proteina_oral + proteina_sup if proteina_oral is not None and proteina_sup is not None else None
        linhas = []
        if energia_total is not None:
            pct = energia_total / meta_kcal * 100
            linhas.append(
                f"Oferta prevista no cardápio + suplementação: {numero_pt(energia_total, 0, True)} kcal/dia "
                f"({numero_pt(pct, 1)}% da meta)"
            )
        else:
            linhas.append("Energia oral: pendente — ficha técnica ou dose com composição insuficiente.")
        if proteina_total is not None:
            pct = proteina_total / meta_ptn * 100
            linha = (
                f"Proteína prevista no cardápio + suplementação: {numero_pt(proteina_total, 1)} g/dia "
                f"({numero_pt(pct, 1)}% da meta)"
            )
            if peso:
                linha += f" · {numero_pt(proteina_total / peso, 2)} g/kg/dia"
            linhas.append(linha)
        else:
            linhas.append("Proteína oral: pendente — ficha técnica ou dose com composição insuficiente.")
        if energia_oral is not None:
            linhas.append(f"  Cardápio previsto: {numero_pt(energia_oral, 0, True)} kcal/dia")
        if energia_sup is not None and itens:
            linhas.append(f"  Suplementação oral: {numero_pt(energia_sup, 0, True)} kcal/dia")
        if proteina_oral is not None:
            linhas.append(f"  Proteína do cardápio: {numero_pt(proteina_oral, 1)} g/dia")
        if proteina_sup is not None and itens:
            linhas.append(f"  Proteína da suplementação: {numero_pt(proteina_sup, 1)} g/dia")
        return {
            "status": "calculado" if energia_total is not None and proteina_total is not None else "incompleto",
            "mensagem": "Estimativa da oferta prevista no cardápio do dia (uma porção por preparação), mais suplementação registrada; não representa consumo real.",
            "linhas": linhas,
            "kcal_dia": energia_total, "proteina_g_dia": proteina_total,
            "adequacao_kcal_pct": energia_total / meta_kcal * 100 if energia_total is not None else None,
            "adequacao_proteina_pct": proteina_total / meta_ptn * 100 if proteina_total is not None else None,
            "kcal_cardapio": energia_oral, "proteina_cardapio_g": proteina_oral,
            "kcal_suplementacao": energia_sup, "proteina_suplementacao_g": proteina_sup,
            "pendencias": sup.get("pendencias") or [],
        }
    except (ImportError, OSError, ValueError, KeyError, TypeError) as exc:
        return {
            "status": "pendente", "mensagem": f"Não foi possível calcular o cardápio oral: {exc}",
            "linhas": [f"Adequação oral pendente: {exc}"],
        }


def montar_apresentacao(registro, db_path=None):
    registro = registro or {}
    adequacao = calcular_adequacao(registro, db_path) if registro else {"linhas": [], "status": "pendente"}
    return {
        "antropometria": texto_antropometria(registro),
        "metas": texto_metas(registro),
        "adequacao": adequacao,
        "preferencias": texto_preferencias(registro),
        "funcao_intestinal": texto_funcao_intestinal(registro),
        "suplementos": texto_suplementos(registro),
    }
