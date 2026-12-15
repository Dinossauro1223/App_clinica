# -*- coding: utf-8 -*-
"""Resumo clínico compartilhado pelo mapa, PDF e XLSX.

O módulo só apresenta dados persistidos e chama os calculadores oficiais. Não
infere ingestão, não substitui fichas técnicas e não completa composições ausentes.
"""
import math
import sqlite3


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
    # R é histórico: versões antigas registravam "Real", sem separar aferida/referida.
    return {
        "A": "Aferida",
        "I": "Referida",
        "E": "Estimada",
        "R": "Real (origem não diferenciada no registro antigo)",
        "F": "Referida",
    }.get(str(codigo or "").strip().upper(), "Origem não informada")


def _objeto_json(valor):
    if isinstance(valor, dict):
        return valor
    try:
        import json
        objeto = json.loads(valor or "{}")
        return objeto if isinstance(objeto, dict) else {}
    except (TypeError, ValueError):
        return {}


def peso_para_calculo(registro):
    """Usa o peso ajustado já calculado/salvo; não refaz correções clínicas."""
    avaliacao = _objeto_json(registro.get("avaliacao_json"))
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
    for campo, rotulo, origem, unidade in (
        ("altura_cm", "Altura", "altura_origem", "cm"),
        ("peso_kg", "Peso", "peso_origem", "kg"),
        ("aj_cm", "AJ", "aj_origem", "cm"),
        ("pp_cm", "PP", "pp_origem", "cm"),
        ("pb_cm", "PB", "pb_origem", "cm"),
    ):
        valor = registro.get(campo)
        if valor in (None, ""):
            continue
        linhas.append(
            f"{rotulo}: {numero_pt(valor, 1)} {unidade} — {origem_medida(registro.get(origem))}"
        )
    if registro.get("imc") not in (None, ""):
        linha = f"IMC: {numero_pt(registro.get('imc'), 1)} kg/m²"
        if registro.get("imc_class"):
            linha += f" ({registro['imc_class']})"
        linhas.append(linha)
    return linhas


def texto_metas(registro):
    linhas = []
    energia = _num(registro.get("meta_kcal"))
    proteina = _num(registro.get("meta_proteina_g"))
    if energia is not None and energia > 0:
        linhas.append(f"Meta de energia: {numero_pt(energia, 0, True)} kcal/dia")
    if proteina is not None and proteina > 0:
        linha = f"Meta proteica: {numero_pt(proteina, 1)} g/dia"
        peso = peso_para_calculo(registro)
        if peso:
            linha += f" · {numero_pt(proteina / peso, 2)} g/kg/dia"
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
    linhas = []
    prefere = str(registro.get("obs_sim") or "").strip()
    evita = str(registro.get("obs_nao") or "").strip()
    if prefere:
        linhas.append("Prefere consumir: " + prefere)
    if evita:
        linhas.append("Não gosta de consumir: " + evita)
    return linhas


def texto_suplementos(registro):
    refeicoes = {
        "desjejum": "Desjejum", "colacao": "Colação", "almoco": "Almoço",
        "lanche": "Lanche", "jantar": "Jantar", "ceia": "Ceia",
    }
    linhas = []
    for item in registro.get("suplementos") or []:
        nome = str(item.get("nome") or "Suplemento").strip()
        unidade = str(item.get("unidade") or "").strip()
        unidade_exibicao = "mL" if unidade.casefold() == "ml" else unidade
        qtd = item.get("qtd_dia")
        dose = item.get("ml_oferta")
        horarios = item.get("refeicoes") or []
        if dose not in (None, "") and horarios:
            texto = (
                f"{nome}: {numero_pt(dose, 1)} {unidade_exibicao or 'mL'}/oferta × {len(horarios)} "
                f"= {numero_pt(qtd, 1) if qtd not in (None, '') else '—'} {unidade_exibicao or 'mL'}/d"
            )
        elif qtd not in (None, ""):
            texto = f"{nome}: {numero_pt(qtd, 1)} {unidade_exibicao or 'unidade'}/d"
        else:
            texto = f"{nome}: dose diária não informada"
        if horarios:
            texto += " (" + ", ".join(refeicoes.get(x, x) for x in horarios) + ")"
        preparacoes = item.get("preparacoes") or []
        if preparacoes:
            detalhes_preparacoes = []
            for preparacao in preparacoes:
                refeicao = refeicoes.get(preparacao.get("refeicao"), preparacao.get("refeicao") or "Preparação")
                agua_misturada = preparacao.get("agua_adicionada_ml")
                agua_separada = preparacao.get("agua_separada_ml")
                texto_misturada = (
                    f"água misturada {numero_pt(agua_misturada, 1)} mL"
                    if agua_misturada not in (None, "") else "água misturada não informada"
                )
                texto_separada = (
                    f"água separada {numero_pt(agua_separada, 1)} mL"
                    if agua_separada not in (None, "") else "água separada não informada"
                )
                detalhes_preparacoes.append(
                    f"{refeicao}: {texto_misturada}; {texto_separada}"
                )
            texto += "; preparações: " + " | ".join(detalhes_preparacoes)
        else:
            agua = _num(item.get("agua_ml"))
            if "agua_ml" in item:
                texto += (
                    f"; água registrada: {numero_pt(agua, 1)} mL"
                    if agua is not None else "; água: não informada"
                )
        if item.get("batido_fruta"):
            texto += " (batido com fruta)"
        linhas.append(texto)
    return linhas


def _adequacao_pendente(mensagem):
    return {"status": "pendente", "mensagem": mensagem, "linhas": ["Adequação pendente: " + mensagem]}


def calcular_adequacao(registro, db_path=None):
    """Reutiliza os calculadores do sistema; apresenta oferta prescrita/prevista, não consumo real."""
    via = str(registro.get("via") or "").casefold()
    meta_kcal = _num(registro.get("meta_kcal"))
    meta_ptn = _num(registro.get("meta_proteina_g"))
    if meta_kcal is None or meta_kcal <= 0 or meta_ptn is None or meta_ptn <= 0:
        return _adequacao_pendente("Informe metas energética e proteica válidas.")

    import suplementos_calculos as sc
    peso = peso_para_calculo(registro)
    itens = registro.get("suplementos") or []

    if via == "enteral":
        calculo = sc.calcular_oferta(
            itens, peso_kg=peso, meta_kcal=meta_kcal, meta_proteina_g=meta_ptn
        )
        energia = calculo["totais"].get("kcal_100")
        proteina = calculo["totais"].get("ptn_100")
        linhas = []
        if energia is not None:
            pct = calculo.get("percentual_meta_kcal")
            linhas.append(
                f"Oferta enteral prescrita: {numero_pt(energia, 0, True)} kcal/dia"
                + (f" ({numero_pt(pct, 1)}% da meta)" if pct is not None else "")
            )
        else:
            linhas.append("Energia enteral: pendente — ficha técnica ou dose insuficiente.")
        if proteina is not None:
            pct = calculo.get("percentual_meta_proteina")
            linha = f"Proteína enteral prescrita: {numero_pt(proteina, 1)} g/dia"
            if pct is not None:
                linha += f" ({numero_pt(pct, 1)}% da meta)"
            if peso:
                linha += f" · {numero_pt(proteina / peso, 2)} g/kg/dia"
            linhas.append(linha)
        else:
            linhas.append("Proteína enteral: pendente — ficha técnica ou dose insuficiente.")
        return {
            "status": "calculado" if energia is not None and proteina is not None else "incompleto",
            "mensagem": "Aporte calculado com os snapshots de composição e doses prescritas; não confirma administração efetiva.",
            "linhas": linhas,
            "kcal_dia": energia, "proteina_g_dia": proteina,
            "adequacao_kcal_pct": calculo.get("percentual_meta_kcal"),
            "adequacao_proteina_pct": calculo.get("percentual_meta_proteina"),
            "pendencias": calculo.get("pendencias") or [],
        }

    if via != "oral":
        return {"status": "nao_aplicavel", "mensagem": "Via oral/enteral não aplicável no registro.", "linhas": []}
    if str(registro.get("consistencia") or "").casefold() != "livre":
        return _adequacao_pendente("O cálculo automático do cardápio está habilitado apenas para via oral com consistência livre.")
    if not db_path:
        return _adequacao_pendente("Banco do cardápio indisponível para calcular a oferta oral.")

    try:
        import gestao_alimentar_db as ga
        data = registro.get("data_exibicao") or registro.get("data")
        menu = ga.listar_preparacoes_dia(db_path, data)
        catalogo = {int(f["id_ficha"]): f for f in ga.listar_fichas(db_path)}
        fichas = []
        pendencias = []
        for preparacao in menu:
            id_ficha = preparacao.get("id_ficha")
            nome = preparacao.get("nome") or "Preparação"
            if not id_ficha:
                pendencias.append(f"{nome} sem ficha técnica")
                continue
            ficha = catalogo.get(int(id_ficha))
            if not ficha:
                pendencias.append(f"{nome} com ficha ausente/inativa")
                continue
            publico = ficha.get("publico", "revisar")
            if publico == "paciente_sem_sal":
                fichas.append({"id_ficha": int(id_ficha), "porcoes": 1})
            elif publico == "revisar":
                pendencias.append(f"{ficha.get('nome') or nome} sem classificação de público")
        if pendencias:
            return _adequacao_pendente("Cardápio com pendências: " + "; ".join(pendencias[:5]))
        if not fichas:
            return _adequacao_pendente("Não há fichas técnicas de paciente (sem sal) vinculadas ao cardápio.")

        oral = ga.calcular_adequacao_oral(db_path, fichas, meta_kcal, meta_ptn)
        suplemento = sc.calcular_oferta(
            itens, peso_kg=peso, meta_kcal=meta_kcal, meta_proteina_g=meta_ptn
        )
        kcal_oral = oral["energia"].get("oferta_alimentacao")
        ptn_oral = oral["proteina"].get("oferta_alimentacao")
        kcal_sup = suplemento["totais"].get("kcal_100")
        ptn_sup = suplemento["totais"].get("ptn_100")
        kcal_total = kcal_oral + kcal_sup if kcal_oral is not None and kcal_sup is not None else None
        ptn_total = ptn_oral + ptn_sup if ptn_oral is not None and ptn_sup is not None else None
        linhas = []
        if kcal_total is not None:
            linhas.append(
                f"Oferta prevista no cardápio + suplementação: {numero_pt(kcal_total, 0, True)} kcal/dia "
                f"({numero_pt(kcal_total / meta_kcal * 100, 1)}% da meta)"
            )
        else:
            linhas.append("Energia oral: pendente — ficha técnica ou dose com composição insuficiente.")
        if ptn_total is not None:
            linha = (
                f"Proteína prevista no cardápio + suplementação: {numero_pt(ptn_total, 1)} g/dia "
                f"({numero_pt(ptn_total / meta_ptn * 100, 1)}% da meta)"
            )
            if peso:
                linha += f" · {numero_pt(ptn_total / peso, 2)} g/kg/dia"
            linhas.append(linha)
        else:
            linhas.append("Proteína oral: pendente — ficha técnica ou dose com composição insuficiente.")
        if kcal_oral is not None:
            linhas.append(f"  Cardápio previsto: {numero_pt(kcal_oral, 0, True)} kcal/dia")
        if kcal_sup is not None and itens:
            linhas.append(f"  Suplementação oral: {numero_pt(kcal_sup, 0, True)} kcal/dia")
        if ptn_oral is not None:
            linhas.append(f"  Proteína do cardápio: {numero_pt(ptn_oral, 1)} g/dia")
        if ptn_sup is not None and itens:
            linhas.append(f"  Proteína da suplementação: {numero_pt(ptn_sup, 1)} g/dia")
        return {
            "status": "calculado" if kcal_total is not None and ptn_total is not None else "incompleto",
            "mensagem": "Oferta prevista pelo cardápio (uma porção por preparação) somada à suplementação; não representa consumo real.",
            "linhas": linhas,
            "kcal_dia": kcal_total, "proteina_g_dia": ptn_total,
            "adequacao_kcal_pct": kcal_total / meta_kcal * 100 if kcal_total is not None else None,
            "adequacao_proteina_pct": ptn_total / meta_ptn * 100 if ptn_total is not None else None,
            "kcal_cardapio": kcal_oral, "proteina_cardapio_g": ptn_oral,
            "kcal_suplementacao": kcal_sup, "proteina_suplementacao_g": ptn_sup,
            "pendencias": suplemento.get("pendencias") or [],
        }
    except (ImportError, OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        return _adequacao_pendente(f"Não foi possível calcular o cardápio oral: {exc}")


def montar_apresentacao(registro, db_path=None):
    registro = registro or {}
    adequacao = calcular_adequacao(registro, db_path) if registro else {
        "status": "pendente", "mensagem": "", "linhas": []
    }
    return {
        "antropometria": texto_antropometria(registro),
        "metas": texto_metas(registro),
        "adequacao": adequacao,
        "preferencias": texto_preferencias(registro),
        "funcao_intestinal": texto_funcao_intestinal(registro),
        "suplementos": texto_suplementos(registro),
    }
