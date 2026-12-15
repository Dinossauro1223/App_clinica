# -*- coding: utf-8 -*-
"""Cálculo auditável do aporte de suplementos/fórmulas em relação às metas informadas.

Não estima metas clínicas. O profissional informa meta energética/proteica; valores ausentes
na ficha ou na dose permanecem pendentes e nunca são substituídos por produtos semelhantes.
"""
from math import isfinite


def _positivo(valor):
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return None
    return n if isfinite(n) and n > 0 else None


def calcular_oferta(itens, peso_kg=None, meta_kcal=None, meta_proteina_g=None, meta_fibras_g=None):
    """Calcula aporte diário e participação nas metas.

    Cada item deve trazer qtd_dia, unidade ('ml' ou 'g') e composição por 100 unidades:
    kcal_100, ptn_100, lip_100, carb_100 e sod_100. Composição ausente não é inferida.
    Totais de cada nutriente só são considerados completos quando todos os itens têm
    dose, unidade e valor daquele nutriente.
    """
    peso = _positivo(peso_kg)
    meta_e = _positivo(meta_kcal)
    meta_p = _positivo(meta_proteina_g)
    campos = ("kcal_100", "ptn_100", "lip_100", "carb_100", "sod_100")
    resultados = []
    totais = {c: 0.0 for c in campos}
    completos = {c: True for c in campos}
    total_fibra = 0.0
    fibra_completa = True
    pendencias = []

    for indice, item in enumerate(itens or [], 1):
        nome = str(item.get("nome") or f"Item {indice}")
        qtd = _positivo(item.get("qtd_dia"))
        unidade = str(item.get("unidade") or "").strip().lower()
        valido_un = unidade in ("ml", "g")
        aporte = {}
        motivos = []
        if qtd is None:
            motivos.append("quantidade diária não informada")
        if not valido_un:
            motivos.append("unidade não informada ou incompatível")
        for campo in campos:
            composicao = item.get(campo)
            try:
                composicao = float(composicao) if composicao is not None else None
            except (TypeError, ValueError):
                composicao = None
            if composicao is None or not isfinite(composicao) or composicao < 0:
                aporte[campo] = None
                completos[campo] = False
            elif qtd is None or not valido_un:
                aporte[campo] = None
                completos[campo] = False
            else:
                aporte[campo] = composicao * qtd / 100.0
                totais[campo] += aporte[campo]
        fibra_ref = item.get("fibra_g_100")
        try:
            fibra_ref = float(fibra_ref) if fibra_ref is not None else None
        except (TypeError, ValueError):
            fibra_ref = None
        if fibra_ref is None or not isfinite(fibra_ref) or fibra_ref < 0 or qtd is None or not valido_un:
            fibra_ofertada = None
            fibra_completa = False
        else:
            fibra_ofertada = fibra_ref * qtd / 100.0
            total_fibra += fibra_ofertada
        if motivos or any(aporte[c] is None for c in campos):
            pendencias.append({"nome": nome, "motivos": motivos or ["ficha técnica incompleta"]})
        resultados.append({"nome": nome, "quantidade": qtd, "unidade": unidade or None,
                           "fibra_g": round(fibra_ofertada, 4) if fibra_ofertada is not None else None,
                           "tipo_fibra": item.get("tipo_fibra") or "nao_informado",
                           "descricao_fibra": item.get("descricao_fibra"), **aporte})

    totais_saida = {c: (round(totais[c], 4) if completos[c] else None) for c in campos}
    fibra_saida = round(total_fibra, 4) if fibra_completa else None
    kcal = totais_saida["kcal_100"]
    proteina = totais_saida["ptn_100"]
    return {
        "itens": resultados,
        "totais": totais_saida,
        "meta_kcal": meta_e,
        "meta_proteina_g": meta_p,
        "peso_kg": peso,
        "percentual_meta_kcal": round(kcal / meta_e * 100, 2) if kcal is not None and meta_e else None,
        "percentual_meta_proteina": round(proteina / meta_p * 100, 2) if proteina is not None and meta_p else None,
        "fibra_g_dia": fibra_saida,
        "meta_fibras_g": _positivo(meta_fibras_g),
        "percentual_meta_fibras": round(fibra_saida / _positivo(meta_fibras_g) * 100, 2)
            if fibra_saida is not None and _positivo(meta_fibras_g) else None,
        "proteina_g_kg": round(proteina / peso, 3) if proteina is not None and peso else None,
        "completo": not pendencias,
        "pendencias": pendencias,
    }




def calcular_custo_diario(itens):
    """Calcula custo diário usando exclusivamente preço e embalagem do snapshot de uso.

    Não converte g em mL, nem usa o preço atual do catálogo para preencher registros
    antigos. Uma linha sem quantidade, preço, tamanho/unidade da embalagem ou
    procedência temporal do preço permanece pendente.
    """
    resultados = []
    pendencias = []
    custo_parcial = 0.0
    total_completo = True

    def numero_nao_negativo(valor):
        if isinstance(valor, bool):
            return None
        try:
            numero = float(str(valor).replace(",", "."))
        except (TypeError, ValueError):
            return None
        return numero if isfinite(numero) and numero >= 0 else None

    for indice, item in enumerate(itens or [], 1):
        nome = str(item.get("nome") or f"Item {indice}")
        qtd_bruta = numero_nao_negativo(item.get("qtd_dia"))
        qtd = qtd_bruta if qtd_bruta is not None and qtd_bruta > 0 else None
        unidade = str(item.get("unidade") or "").strip().lower()
        preco = numero_nao_negativo(item.get("preco_embalagem_snapshot"))
        embalagem_bruta = numero_nao_negativo(item.get("emb_qtd_snapshot"))
        emb_qtd = embalagem_bruta if embalagem_bruta is not None and embalagem_bruta > 0 else None
        emb_un = str(item.get("emb_un_snapshot") or "").strip().lower()
        data_preco = str(item.get("preco_vigente_em_snapshot") or "").strip()
        fonte_preco = str(item.get("preco_fonte_snapshot") or "").strip()
        motivos = []

        if qtd is None:
            motivos.append("quantidade diária não informada ou inválida")
        if unidade not in ("ml", "g"):
            motivos.append("unidade de uso não informada ou inválida")
        if preco is None:
            motivos.append("preço da embalagem ausente ou inválido")
        if emb_qtd is None:
            motivos.append("conteúdo da embalagem ausente ou inválido")
        if emb_un not in ("ml", "g"):
            motivos.append("unidade da embalagem ausente ou inválida")
        elif unidade in ("ml", "g") and unidade != emb_un:
            motivos.append("unidade de uso diferente da unidade da embalagem; conversão não presumida")
        if not data_preco:
            motivos.append("data de vigência do preço não informada")
        if not fonte_preco:
            motivos.append("fonte do preço não informada")

        valido = not motivos
        embalagens_dia = (qtd / emb_qtd) if valido else None
        custo_dia = (preco * embalagens_dia) if valido else None
        if valido:
            custo_parcial += custo_dia
        else:
            total_completo = False
            pendencias.append({"nome": nome, "motivos": motivos})

        resultados.append({
            "nome": nome,
            "quantidade": qtd,
            "unidade": unidade or None,
            "preco_embalagem": preco,
            "conteudo_embalagem": emb_qtd,
            "unidade_embalagem": emb_un or None,
            "preco_vigente_em": data_preco or None,
            "preco_fonte": fonte_preco or None,
            "embalagens_consumidas_dia": round(embalagens_dia, 6) if embalagens_dia is not None else None,
            "custo_dia": round(custo_dia, 4) if custo_dia is not None else None,
            "status": "calculado" if valido else "pendente",
            "origem_preco": item.get("_origem_preco_custo") or "snapshot do uso",
            "pendencias": motivos,
        })

    custo_parcial = round(custo_parcial, 2)
    return {
        "itens": resultados,
        "custo_total_dia": custo_parcial if total_completo else None,
        "custo_parcial_dia": custo_parcial,
        "completo": total_completo,
        "pendencias": pendencias,
    }




def calcular_custo_diario_com_catalogo(itens):
    """Calcula custo dos itens atuais usando snapshot salvo ou catálogo vigente.

    A ausência de campos *_snapshot em um item indica um item ainda não salvo:
    nesse caso, usa os campos do catálogo para estimativa. Se os campos de snapshot
    já existem (mesmo com valor NULL), eles são considerados autoritativos e não
    são preenchidos retroativamente pelo catálogo.
    """
    normalizados = []
    for item in itens or []:
        normalizado = dict(item)
        tem_snapshot = "preco_embalagem_snapshot" in item
        if tem_snapshot:
            normalizado["_origem_preco_custo"] = (
                "snapshot do uso" if item.get("preco_embalagem_snapshot") is not None
                else "snapshot sem preço histórico"
            )
        else:
            for catalogo, snapshot in (
                ("preco", "preco_embalagem_snapshot"),
                ("emb_qtd", "emb_qtd_snapshot"),
                ("emb_un", "emb_un_snapshot"),
                ("preco_fonte", "preco_fonte_snapshot"),
                ("preco_vigente_em", "preco_vigente_em_snapshot"),
            ):
                normalizado[snapshot] = item.get(catalogo)
            normalizado["_origem_preco_custo"] = "catálogo vigente (estimativa)"
        normalizados.append(normalizado)
    return calcular_custo_diario(normalizados)

def _comparar_valor(atual, novo):
    if atual is None or novo is None:
        return {"atual": atual, "substituto": novo, "diferenca": None, "diferenca_percentual": None}
    diferenca = round(novo - atual, 4)
    percentual = round(diferenca / atual * 100, 2) if atual != 0 else None
    return {"atual": atual, "substituto": novo, "diferenca": diferenca,
            "diferenca_percentual": percentual}


def _numero_agua_ml(valor):
    """Converte um volume informado; None/vazio permanece dado ausente, nunca zero."""
    if valor in (None, ""):
        return None
    try:
        numero = float(str(valor).replace(",", "."))
    except (TypeError, ValueError, OverflowError):
        return None
    return numero if isfinite(numero) and numero >= 0 else None


def somar_agua_preparacoes(preparacoes, campo):
    """Soma volumes apenas quando todas as preparações têm valor explícito."""
    valores = [_numero_agua_ml(preparacao.get(campo)) for preparacao in preparacoes]
    if any(valor is None for valor in valores):
        return None
    return round(sum(valores), 1)


def resumir_osmolaridade_preparacoes(item):
    preparacoes = item.get("preparacoes")
    if not isinstance(preparacoes, list) or not preparacoes:
        return {"status": "preparacoes_nao_informadas",
                "mensagem": "A distribuição por preparação não foi informada; osmolaridade diária não será presumida.",
                "preparacoes": []}
    resultados = []
    for indice, preparacao in enumerate(preparacoes, 1):
        dose = preparacao.get("dose")
        agua_misturada = preparacao.get("agua_adicionada_ml")
        calculo = calcular_osmolaridade_diluicao(item, dose, agua_misturada)
        dose_ref = _positivo(item.get("dose_ref"))
        volume_ref = _positivo(item.get("volume_final_ref_ml"))
        unidade_dose = str(item.get("unidade_dose_ref") or "").strip().lower()
        unidade_item = str(item.get("unidade") or "").strip().lower()
        dose_num = _positivo(dose)
        volume_final = None
        agua_num = _numero_agua_ml(agua_misturada)
        if dose_ref and volume_ref and dose_num and unidade_dose == unidade_item and agua_num is not None:
            volume_final = round(volume_ref * (dose_num / dose_ref) + agua_num, 1)
        resultados.append({"numero": indice, "refeicao": preparacao.get("refeicao"),
                           "dose": dose, "agua_adicionada_ml": agua_misturada,
                           "agua_separada_ml": preparacao.get("agua_separada_ml"),
                           "volume_final_ml": volume_final, **calculo})
    completo = all(x.get("valor") is not None for x in resultados)
    volume_completo = all(x.get("volume_final_ml") is not None for x in resultados)
    agua_adicionada_total = somar_agua_preparacoes(preparacoes, "agua_adicionada_ml")
    agua_separada_total = somar_agua_preparacoes(preparacoes, "agua_separada_ml")
    return {"status": "calculada" if completo else "dados_incompletos",
            "preparacoes": resultados,
            "volume_final_total_ml": (round(sum(x["volume_final_ml"] for x in resultados), 1)
                                      if volume_completo else None),
            "agua_adicionada_total_ml": agua_adicionada_total,
            "agua_separada_total_ml": agua_separada_total,
            "preparacoes_sem_agua_adicionada": sum(
                1 for p in preparacoes if _numero_agua_ml(p.get("agua_adicionada_ml")) is None),
            "preparacoes_sem_agua_separada": sum(
                1 for p in preparacoes if _numero_agua_ml(p.get("agua_separada_ml")) is None)}


def comparar_substituicao(itens_atuais, id_substituido, substituto, *,
                           peso_kg=None, meta_kcal=None, meta_proteina_g=None, meta_fibras_g=None):
    """Compara o aporte diário antes/depois de trocar um suplemento.

    preparacoes é uma lista de administrações independentes com dose,
    agua_adicionada_ml (misturada) e agua_separada_ml (oferta separada).
    Sem essa distribuição, a osmolaridade não é calculada por média diária.
    """
    itens = [dict(x) for x in (itens_atuais or [])]
    atual = next((x for x in itens if x.get("id_suplemento") == id_substituido), None)
    if atual is None:
        raise ValueError("O suplemento que será substituído não foi encontrado na lista atual.")
    novo_item = dict(substituto or {})
    if _positivo(novo_item.get("qtd_dia")) is None:
        raise ValueError("Informe a quantidade diária do suplemento substituto.")
    if str(novo_item.get("unidade") or "").strip().lower() not in ("ml", "g"):
        raise ValueError("A unidade do suplemento substituto deve ser mL ou g.")
    depois_itens = [x for x in itens if x.get("id_suplemento") != id_substituido]
    depois_itens.append(novo_item)
    antes = calcular_oferta(itens, peso_kg, meta_kcal, meta_proteina_g, meta_fibras_g)
    depois = calcular_oferta(depois_itens, peso_kg, meta_kcal, meta_proteina_g, meta_fibras_g)

    def metricas(resultado):
        totais = resultado["totais"]
        kcal, ptn = totais["kcal_100"], totais["ptn_100"]
        peso = resultado["peso_kg"]
        return {
            "energia_kcal_dia": kcal,
            "energia_kcal_kg_dia": round(kcal / peso, 3) if kcal is not None and peso else None,
            "proteina_g_dia": ptn,
            "proteina_g_kg_dia": round(ptn / peso, 3) if ptn is not None and peso else None,
            "sodio_mg_dia": totais["sod_100"],
            "fibras_g_dia": resultado.get("fibra_g_dia"),
            "percentual_meta_fibras": resultado.get("percentual_meta_fibras"),
            "percentual_meta_energetica": resultado["percentual_meta_kcal"],
            "percentual_meta_proteica": resultado["percentual_meta_proteina"],
        }

    m_antes, m_depois = metricas(antes), metricas(depois)
    custo_antes = calcular_custo_diario_com_catalogo(itens)
    custo_depois = calcular_custo_diario_com_catalogo(depois_itens)
    m_antes["custo_estimado_dia"] = custo_antes["custo_total_dia"]
    m_depois["custo_estimado_dia"] = custo_depois["custo_total_dia"]
    def volume_produto(lista):
        if all(str(x.get("unidade") or "").strip().lower() == "ml" and _positivo(x.get("qtd_dia")) is not None
               for x in lista):
            return round(sum(float(x["qtd_dia"]) for x in lista), 1)
        if not lista:
            return 0.0
        return None
    m_antes["volume_produto_ml_dia"] = volume_produto(itens)
    m_depois["volume_produto_ml_dia"] = volume_produto(depois_itens)
    osm_atual = resumir_osmolaridade_preparacoes(atual)
    osm_novo = resumir_osmolaridade_preparacoes(novo_item)
    m_antes["volume_preparacao_final_ml_dia"] = osm_atual.get("volume_final_total_ml")
    m_depois["volume_preparacao_final_ml_dia"] = osm_novo.get("volume_final_total_ml")
    comparacoes = {k: _comparar_valor(m_antes[k], m_depois[k]) for k in m_antes}
    def agua_total(lista, campo):
        total = 0.0
        chave_prep = "agua_adicionada_ml" if campo == "agua_ml" else "agua_separada_ml"
        for item in lista:
            preparacoes = item.get("preparacoes")
            if isinstance(preparacoes, list) and preparacoes:
                parcial = somar_agua_preparacoes(preparacoes, chave_prep)
            else:
                parcial = _numero_agua_ml(item.get(campo))
            if parcial is None:
                return None
            total += parcial
        return round(total, 1)
    return {
        "suplemento_atual": {"id_suplemento": atual.get("id_suplemento"), "nome": atual.get("nome")},
        "suplemento_substituto": {"id_suplemento": novo_item.get("id_suplemento"), "nome": novo_item.get("nome")},
        "antes": m_antes, "depois": m_depois, "comparacoes": comparacoes,
        "aporte_completo": antes["completo"] and depois["completo"],
        "pendencias": {"antes": antes["pendencias"], "depois": depois["pendencias"]},
        "agua_misturada_ml_dia": _comparar_valor(agua_total(itens, "agua_ml"),
                                                  agua_total(depois_itens, "agua_ml")),
        "agua_separada_ml_dia": _comparar_valor(agua_total(itens, "agua_separada_ml"),
                                                 agua_total(depois_itens, "agua_separada_ml")),
        "osmolaridade_atual": osm_atual,
        "osmolaridade_substituto": osm_novo,
        "custo_atual": custo_antes,
        "custo_substituto": custo_depois,
        "alertas": [f"{rotulo} diminui após a substituição." for chave, rotulo in
                    (("energia_kcal_dia", "A oferta energética"),
                     ("proteina_g_dia", "A oferta proteica"))
                    if comparacoes[chave]["diferenca"] is not None and comparacoes[chave]["diferenca"] < 0],
    }


def calcular_osmolaridade_diluicao(item, dose, agua_adicionada_ml=None):
    """Estima mOsm/L para uma preparação com volume de água explicitamente informado.

    Dose e água informadas devem corresponder ao mesmo preparo/refeição. Para
    várias ofertas no dia, use resumir_osmolaridade_preparacoes, que calcula cada
    preparo individualmente. Campo vazio não equivale a 0 mL; a água separada
    não entra na diluição. O resultado é estimativa matemática, não análise laboratorial.
    """
    unidade = str(item.get("unidade_osmolaridade") or "mOsm/L").strip()
    if unidade != "mOsm/L":
        return {"valor": None, "status": "unidade_incompativel", "mensagem": "A ficha informa mOsm/kg; não é possível converter para mOsm/L sem dados de densidade."}
    osm, dose_ref, vol_ref, dose_atual = (_positivo(item.get("osmolaridade_ref")), _positivo(item.get("dose_ref")), _positivo(item.get("volume_final_ref_ml")), _positivo(dose))
    if agua_adicionada_ml in (None, ""):
        return {"valor": None, "status": "agua_nao_informada",
                "mensagem": "Água da preparação não informada; registre 0 mL explicitamente se não houve adição."}
    agua = _numero_agua_ml(agua_adicionada_ml)
    if agua is None:
        return {"valor": None, "status": "agua_invalida", "mensagem": "Quantidade de água inválida; informe um valor não negativo."}
    if osm is None or dose_ref is None or vol_ref is None:
        return {"valor": None, "status": "referencia_incompleta", "mensagem": "Informe osmolaridade, dose de referência e volume final de preparo da ficha técnica."}
    if dose_atual is None:
        return {"valor": None, "status": "dose_ausente", "mensagem": "Informe a quantidade do produto nesta preparação."}
    if str(item.get("unidade_dose_ref") or "").strip().lower() != str(item.get("unidade") or "").strip().lower():
        return {"valor": None, "status": "unidade_dose_incompativel", "mensagem": "A unidade da dose atual difere da unidade de referência da ficha."}
    fator = dose_atual / dose_ref
    osmoles = osm * (vol_ref / 1000.0) * fator
    volume_final_ml = vol_ref * fator + agua
    if volume_final_ml <= 0:
        return {"valor": None, "status": "volume_invalido", "mensagem": "Volume final inválido."}
    return {"valor": round(osmoles / (volume_final_ml / 1000.0), 1), "status": "estimada", "mensagem": "Estimativa matemática baseada na ficha de referência; não equivale a análise laboratorial.", "volume_final_ml": round(volume_final_ml, 1)}
