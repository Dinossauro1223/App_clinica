"""Cálculos de projeção e conversão de doses da suplementação.

As projeções são matemáticas e só são produzidas quando a progressão foi
explicitamente autorizada pelo nutricionista e os dados necessários existem.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta


def _numero(valor):
    try:
        numero = float(str(valor).replace(",", "."))
    except (TypeError, ValueError, OverflowError):
        return None
    return numero if numero >= 0 else None


def _data(valor):
    try:
        return date.fromisoformat(str(valor)[:10])
    except (TypeError, ValueError):
        return None


def _quantidade_ofertas(item):
    preparacoes = item.get("preparacoes") or []
    refeicoes = item.get("refeicoes") or []
    return len(preparacoes) or len(refeicoes) or 0


def volume_atual_por_oferta(item, data_referencia):
    """Calcula volume atual por oferta, respeitando autorização explícita."""
    inicial = _numero(item.get("volume_inicial_ml"))
    if inicial is None:
        inicial = _numero(item.get("ml_oferta"))
    if inicial is None:
        preparacoes = item.get("preparacoes") or []
        inicial = _numero(preparacoes[0].get("dose")) if preparacoes else None
    if inicial is None:
        return None
    if not item.get("progressao_autorizada"):
        return inicial
    meta = _numero(item.get("meta_ml_oferta"))
    incremento = _numero(item.get("incremento_diario_ml"))
    inicio = _data(item.get("data_inicio_evolucao")) or _data(data_referencia)
    referencia = _data(data_referencia)
    if meta is None or incremento not in (30.0, 40.0) or meta < inicial or not inicio or not referencia:
        return inicial
    dias = max(0, (referencia - inicio).days)
    return min(meta, inicial + dias * incremento)


def prever_volumes_enteral(item, data_referencia):
    """Prevê hoje, amanhã e depois de amanhã em mL/dia para um suplemento enteral."""
    if not item.get("progressao_autorizada"):
        return None
    atual = volume_atual_por_oferta(item, data_referencia)
    meta = _numero(item.get("meta_ml_oferta"))
    incremento = _numero(item.get("incremento_diario_ml"))
    ofertas = _quantidade_ofertas(item)
    if atual is None or meta is None or incremento not in (30.0, 40.0) or ofertas <= 0:
        return None
    if str(item.get("unidade") or "ml").casefold() != "ml" or meta < atual:
        return None
    amanha = min(meta, atual + incremento)
    depois = min(meta, atual + 2 * incremento)
    return {
        "volume_atual_ml_dia": round(atual * ofertas, 2),
        "volume_amanha_ml_dia": round(amanha * ofertas, 2),
        "volume_depois_amanha_ml_dia": round(depois * ofertas, 2),
        "faltam_ml_dia": round(max(0.0, meta - atual) * ofertas, 2),
        "volume_meta_ml_dia": round(meta * ofertas, 2),
    }


def calcular_previsao_metas_enteral(itens, meta_kcal, meta_proteina, data_referencia, limite_dias=365):
    """Calcula separadamente o primeiro dia em que energia e proteína chegam a 100%."""
    if not any(isinstance(item, dict) and item.get("progressao_autorizada") for item in (itens or [])):
        return None
    referencia = _data(data_referencia)
    if not referencia:
        return None
    metas = {"kcal": _numero(meta_kcal), "proteina": _numero(meta_proteina)}
    composicoes = {"kcal": "kcal_100", "proteina": "ptn_100"}
    dias_resultado = {"dias_kcal": None, "dias_proteina": None, "datas": {}}
    for nutriente, chave_composicao in composicoes.items():
        meta = metas[nutriente]
        if meta is None or meta <= 0:
            continue
        itens_validos = []
        completo = True
        for item in itens or []:
            if not isinstance(item, dict):
                continue
            if str(item.get("unidade") or "ml").casefold() != "ml":
                completo = False
                break
            teor = _numero(item.get(chave_composicao))
            qtd = _numero(item.get("qtd_dia"))
            ofertas = _quantidade_ofertas(item)
            if teor is None or (qtd is None and ofertas <= 0):
                completo = False
                break
            itens_validos.append((item, teor, qtd, ofertas))
        if not completo or not itens_validos:
            continue
        atingiu = None
        for dia in range(limite_dias + 1):
            total = 0.0
            for item, teor, qtd, ofertas in itens_validos:
                if item.get("progressao_autorizada"):
                    atual = volume_atual_por_oferta(item, referencia.isoformat())
                    alvo = _numero(item.get("meta_ml_oferta"))
                    incremento = _numero(item.get("incremento_diario_ml"))
                    if atual is None or alvo is None or incremento not in (30.0, 40.0):
                        completo = False
                        break
                    volume_dia = min(alvo, atual + dia * incremento) * ofertas
                else:
                    volume_dia = qtd if qtd is not None else 0.0
                total += teor * volume_dia / 100.0
            if not completo:
                break
            if total >= meta:
                atingiu = dia
                break
        if atingiu is not None:
            chave = "dias_kcal" if nutriente == "kcal" else "dias_proteina"
            dias_resultado[chave] = atingiu
            dias_resultado["datas"][chave] = (referencia + timedelta(days=atingiu)).strftime("%d/%m/%Y")
    return dias_resultado if any(v is not None for k, v in dias_resultado.items() if k.startswith("dias_")) else None


def medidas_equivalentes(gramas, gramas_por_medida):
    """Retorna a quantidade de medidas somente quando a gramatura de referência é válida."""
    dose = _numero(gramas)
    medida = _numero(gramas_por_medida)
    if dose is None or medida is None or medida <= 0:
        return None
    return dose / medida
