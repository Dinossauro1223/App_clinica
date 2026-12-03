# -*- coding: utf-8 -*-
"""Cálculos centrais da avaliação nutricional (sem interface).

Usa equações já presentes em nutri_calculos.py. Valores estimados e ajustados
são apoio à decisão e devem ser identificados na tela de avaliação.
"""
import nutri_calculos as nc

EDEMA = {"Ausente": 0, "+ tornozelo (1 kg)": 1, "++ joelho (3,5 kg)": 3.5,
         "+++ raiz da coxa (5,5 kg)": 5.5, "++++ anasarca (11 kg)": 11}
ASCITE = {"Ausente": 0, "Leve (2,2 kg)": 2.2, "Moderada (6 kg)": 6, "Grave (14 kg)": 14}
AMPUTACOES = {"Mão": ("sup", 0.7), "Antebraço + mão": ("sup", 2.3), "Braço inteiro": ("sup", 5.0),
              "Pé": ("inf", 1.5), "Perna abaixo do joelho": ("inf", 5.9), "Perna inteira": ("inf", 16.0)}
_PA = {"ad": {"H": (1, 1.11, 1.25, 1.48), "M": (1, 1.12, 1.27, 1.45)},
       "so": {"H": (1, 1.12, 1.29, 1.59), "M": (1, 1.16, 1.27, 1.44)},
       "cr": {"H": (1, 1.13, 1.26, 1.42), "M": (1, 1.16, 1.31, 1.56)}}

# Referência de necessidade hídrica do protocolo PRT.EMTN.001 (HU-UFGD/EBSERH, 2024),
# adaptado de Waitzberg (2009). São valores orientadores, não prescrição universal.
FAIXAS_META_HIDRICA = {
    "40 mL/kg/dia — jovem": 40.0,
    "35 mL/kg/dia — adulto": 35.0,
    "30 mL/kg/dia — 55 a 75 anos": 30.0,
    "25 mL/kg/dia — acima de 75 anos": 25.0,
}
METODO_META_HIDRICA_KCAL = "1 mL/kcal/dia"
METODO_META_HIDRICA_PERSONALIZADA = "Personalizada (mL/kg/dia)"
METODO_META_HIDRICA_HEMODIALISE = "Hemodiálise: 500 mL + diurese de 24h"
REFERENCIA_META_HIDRICA = (
    "HU-UFGD/EBSERH. PRT.EMTN.001 — Indicação e acompanhamento nutricional em paciente "
    "adulto/idoso em uso de terapia nutricional enteral. Versão 02, 15 ago. 2024, p. 6. "
    "Tabela adaptada de Waitzberg (2009)."
)
REFERENCIA_RESTRICAO_DRC = (
    "National Kidney Foundation. Patient Education Handbook. Fluid management for "
    "hemodialysis: approximately 500 mL plus measured urine output."
)


def calcular_meta_hidrica(peso_kg, metodo, meta_kcal=None, personalizada_ml_kg=None,
                          hemodialise=False, diurese_24h_ml=None):
    """Calcula uma referência de volume hídrico total diário, sem prescrever restrição renal."""
    metodo = str(metodo or "").strip()
    if metodo in FAIXAS_META_HIDRICA:
        peso = nc.parse_num(peso_kg)
        if peso is None or peso <= 0:
            raise ValueError("Informe um peso válido para calcular mL/kg/dia.")
        fator = FAIXAS_META_HIDRICA[metodo]
        return {"meta_ml_dia": int(round(peso * fator)), "fator_ml_kg": fator,
                "metodo": metodo, "referencia": REFERENCIA_META_HIDRICA}
    if metodo == METODO_META_HIDRICA_KCAL:
        kcal = nc.parse_num(meta_kcal)
        if kcal is None or kcal <= 0:
            raise ValueError("Informe uma meta energética válida para calcular 1 mL/kcal/dia.")
        return {"meta_ml_dia": int(round(kcal)), "fator_ml_kg": None,
                "metodo": metodo, "referencia": REFERENCIA_META_HIDRICA}
    if metodo == METODO_META_HIDRICA_PERSONALIZADA:
        peso = nc.parse_num(peso_kg)
        fator = nc.parse_num(personalizada_ml_kg)
        if peso is None or peso <= 0 or fator is None or fator <= 0:
            raise ValueError("Informe peso e fator personalizado positivos em mL/kg/dia.")
        return {"meta_ml_dia": int(round(peso * fator)), "fator_ml_kg": fator,
                "metodo": metodo, "referencia": "Fator individualizado informado pelo nutricionista."}
    if metodo == METODO_META_HIDRICA_HEMODIALISE:
        if not hemodialise:
            raise ValueError("A fórmula 500 mL + diurese só pode ser usada após confirmar hemodiálise e prescrição da equipe.")
        diurese = nc.parse_num(diurese_24h_ml)
        if diurese is None or diurese < 0:
            raise ValueError("Informe a diurese medida nas últimas 24 horas (mL), inclusive zero quando anúrico.")
        return {"meta_ml_dia": int(round(500.0 + diurese)), "fator_ml_kg": None,
                "metodo": metodo, "referencia": REFERENCIA_RESTRICAO_DRC}
    raise ValueError("Selecione uma referência hídrica ou informe uma meta manual.")

def metodo_hidrico_automatico_por_idade(idade_anos):
    """Escolhe a faixa aplicável do protocolo adulto/idoso HU-UFGD/EBSERH."""
    idade = nc.parse_num(idade_anos)
    if idade is None or idade < 0:
        return None
    # O protocolo consultado é voltado a adultos/idosos e não define corte
    # etário para a categoria "jovem". Não aplicar esta tabela automaticamente
    # a menores de 18 anos nem presumir atividade física.
    if idade < 18:
        return None
    if idade <= 55:
        return "35 mL/kg/dia — adulto"
    if idade <= 75:
        return "30 mL/kg/dia — 55 a 75 anos"
    return "25 mL/kg/dia — acima de 75 anos"


def calcular_meta_hidrica_automatica(peso_kg, idade_anos, drc=False,
                                     diurese_24h_ml=None):
    """Sugere o total diário pela idade/peso ou, em DRC, por 500 mL + diurese.

    A fórmula 500 mL + diurese é uma referência publicada para hemodiálise.
    Quando o campo DRC está marcado, o resultado é apresentado como sugestão
    para revisão clínica, não como restrição universal de toda DRC.
    """
    if drc:
        diurese = nc.parse_num(diurese_24h_ml)
        if diurese is None:
            return {
                "meta_ml_dia": None, "metodo": "DRC — 500 mL + diurese de 24 h",
                "fator_ml_kg": None, "diurese_24h_ml": None,
                "referencia": REFERENCIA_RESTRICAO_DRC,
            }
        if diurese < 0 or diurese > 20000:
            raise ValueError("A diurese de 24 horas deve estar entre 0 e 20.000 mL.")
        return {
            "meta_ml_dia": int(round(500.0 + diurese)),
            "metodo": "DRC — 500 mL + diurese de 24 h",
            "fator_ml_kg": None, "diurese_24h_ml": diurese,
            "referencia": REFERENCIA_RESTRICAO_DRC,
        }

    peso = nc.parse_num(peso_kg)
    metodo = metodo_hidrico_automatico_por_idade(idade_anos)
    if metodo is None:
        return {
            "meta_ml_dia": None, "metodo": "Pediatria — individualizar",
            "fator_ml_kg": None, "diurese_24h_ml": None,
            "referencia": "A tabela HU-UFGD/EBSERH é para adultos/idosos; não aplicar automaticamente a menores de 18 anos.",
        }
    if peso is None or peso <= 0:
        return {
            "meta_ml_dia": None, "metodo": metodo, "fator_ml_kg": None,
            "diurese_24h_ml": None, "referencia": "Informe o peso corrigido para calcular a meta hídrica.",
        }
    fator = {
        "35 mL/kg/dia — adulto": 35.0,
        "30 mL/kg/dia — 55 a 75 anos": 30.0,
        "25 mL/kg/dia — acima de 75 anos": 25.0,
    }[metodo]
    return {
        "meta_ml_dia": int(round(peso * fator)), "metodo": metodo,
        "fator_ml_kg": fator, "diurese_24h_ml": None,
        "referencia": REFERENCIA_META_HIDRICA,
    }


def pct_amputacao(qtd):
    """Percentual de peso correspondente às amputações informadas."""
    membros, pct = {"sup": 0, "inf": 0}, 0.0
    for nivel, n in (qtd or {}).items():
        if nivel not in AMPUTACOES:
            raise ValueError(f"Nível de amputação desconhecido: {nivel}")
        if isinstance(n, bool) or not isinstance(n, int) or n not in (0, 1, 2):
            raise ValueError("Cada nível deve ser informado como 0, 1 ou 2.")
        if n:
            membro, p = AMPUTACOES[nivel]
            membros[membro] += n
            pct += p * n
    if membros["sup"] > 2 or membros["inf"] > 2:
        raise ValueError("Há mais de dois membros superiores ou inferiores marcados: marque só o nível mais alto de cada membro.")
    return pct

def peso_ajustado(peso, fluidos_kg=0.0, amput_pct=0.0):
    """Peso seco e íntegro: (peso aferido - edema/ascite) / (1 - % amputado)."""
    base = peso - fluidos_kg
    if base <= 0:
        raise ValueError("Edema + ascite iguais ou maiores que o peso: confira os dados.")
    if amput_pct >= 100:
        raise ValueError("Soma das amputações >= 100%: revise os níveis marcados.")
    return base / (1 - amput_pct / 100)

def aj_da_altura(altura_cm, idade, sexo):
    """AJ estimada por inversão da equação de Chumlea 1985 para idosos."""
    a, b, k = nc._ALTURA_1985[nc.norm_sexo(sexo)]
    aviso = [] if 60 <= idade <= 90 else ["AJ calculada com equação validada para 60–90 anos."]
    return (altura_cm - a - k * idade) / b, aviso

def eer_dri(sexo, idade, peso, altura_m, atividade=0, imc=None):
    """DRI/EER (IOM 2005); retorna None se insuficiente ou idade < 3 anos."""
    s = nc.norm_sexo(sexo)
    if s is None or None in (idade, peso, altura_m) or idade < 3:
        return None
    if isinstance(atividade, bool) or not isinstance(atividade, int) or atividade not in range(4):
        raise ValueError("Atividade deve ser um inteiro de 0 a 3.")
    if idade >= 19:
        if imc is not None and imc >= 25:
            p = _PA["so"][s][atividade]
            return (1086 - 10.1 * idade + p * (13.7 * peso + 416 * altura_m)) if s == "H" else \
                   (448 - 7.95 * idade + p * (11.4 * peso + 619 * altura_m))
        p = _PA["ad"][s][atividade]
        return (662 - 9.53 * idade + p * (15.91 * peso + 539.6 * altura_m)) if s == "H" else \
               (354 - 6.91 * idade + p * (9.36 * peso + 726 * altura_m))
    p, dep = _PA["cr"][s][atividade], (20 if idade < 9 else 25)
    return (88.5 - 61.9 * idade + p * (26.7 * peso + 903 * altura_m) + dep) if s == "H" else \
           (135.3 - 30.8 * idade + p * (10 * peso + 934 * altura_m) + dep)

def calcular(d, lms=None, criterio_idoso="lipschitz"):
    """Recebe dados da avaliação e retorna peso/altura, ajustes, IMC, metas, DRI e avisos."""
    P, avisos = nc.parse_num, []
    sexo, cor, idade = nc.norm_sexo(d.get("sexo")), nc.norm_cor(d.get("cor")), P(d.get("idade"))
    peso, alt_cm, aj, pb = P(d.get("peso")), P(d.get("altura")), P(d.get("aj")), P(d.get("pb"))
    fluidos = EDEMA.get(d.get("edema"), 0) + ASCITE.get(d.get("ascite"), 0)
    amputacao_valida = True
    try:
        pct = pct_amputacao(d.get("amputacoes") or {})
    except ValueError as erro:
        pct = 0.0
        amputacao_valida = False
        avisos.append(str(erro))
    if aj is None and pct and alt_cm and idade is not None and sexo:
        aj, alertas = aj_da_altura(alt_cm, idade, sexo)
        avisos += [f"AJ calculada a partir da altura informada: {aj:.1f} cm."] + alertas
    tipo_peso = tipo_alt = None
    if peso is not None:
        tipo_peso = "Aferido"
    else:
        try:
            e = nc.estimar_peso(aj, pb, sexo, cor, idade)
            peso, tipo_peso, avisos = e.valor, "Estimado", avisos + list(e.avisos)
        except nc.EstimativaIndisponivel as erro:
            avisos.append(f"Peso: {erro}")
    if alt_cm is not None:
        tipo_alt = "Aferida"
    else:
        try:
            e = nc.estimar_altura(aj, sexo, cor, idade, "chumlea1985")
            alt_cm, tipo_alt, avisos = e.valor, "Estimada", avisos + list(e.avisos) + [f"Altura: {e.equacao}."]
        except nc.EstimativaIndisponivel as erro:
            avisos.append(f"Altura: {erro}")
    ajustado = None
    if peso is not None and amputacao_valida:
        try:
            ajustado = peso_ajustado(peso, fluidos, pct)
        except ValueError as erro:
            avisos.append(str(erro))
    altura_m = alt_cm / 100 if alt_cm else None
    imc = ajustado / altura_m ** 2 if ajustado and altura_m else None
    kk, gk = P(d.get("kcalkg")), P(d.get("ptnkg"))
    kcal = ajustado * kk if ajustado and kk else None
    atividade = int(d.get("atividade") or 0)
    dri = eer_dri(sexo, idade, ajustado, altura_m, atividade, imc) if imc else None
    if imc and idade is not None:
        if idade < 3:
            avisos.append("DRI indisponível abaixo de 3 anos neste programa.")
        elif idade < 19:
            avisos.append("Criança/adolescente: a DRI não classifica o peso; use o escore z (IMC/idade).")
    classe = nc.texto_classificacao(nc.classificar_imc(imc, idade, sexo, 0, criterio_idoso, lms)) if imc and idade is not None else ""
    return {"peso": peso, "tipo_peso": tipo_peso, "altura_m": altura_m, "tipo_alt": tipo_alt,
            "ajustado": ajustado, "ajustou": bool(fluidos or pct or not amputacao_valida),
            "amputacao_valida": amputacao_valida, "fluidos": fluidos, "amput_pct": pct,
            "imc": imc, "classe": classe, "kk": kk, "gk": gk, "kcal": kcal,
            "ptn": ajustado * gk if ajustado and gk else None, "dri": dri,
            "dif_dri_pct": (kcal - dri) / dri * 100 if kcal and dri else None, "avisos": avisos}
