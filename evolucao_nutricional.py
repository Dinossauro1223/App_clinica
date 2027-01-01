# -*- coding: utf-8 -*-
"""Regras puras para montar a evolução nutricional individual do NutriLab.

Este módulo não prescreve condutas. Só calcula a partir de parâmetros informados e
autorizados pelo nutricionista; não contém coeficientes clínicos presumidos.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from math import ceil, isfinite
import json


REFERENCIAS_EVOLUCAO = {
    "dri2023": (
        "NATIONAL ACADEMIES OF SCIENCES, ENGINEERING, AND MEDICINE. "
        "Dietary Reference Intakes for Energy. Washington, DC: The National Academies Press, 2023. "
        "Cap. 5, tabela 5-16. DOI: 10.17226/26818."
    ),
    "nrs2002": (
        "KONDRUP, Jens et al. Nutritional risk screening (NRS 2002): a new method based on an analysis "
        "of controlled clinical trials. Clinical Nutrition, v. 22, n. 3, p. 321-336, 2003. "
        "DOI: 10.1016/S0261-5614(02)00214-5."
    ),
    "ewgsop2_2019": (
        "CRUZ-JENTOFT, Alfonso J. et al. Sarcopenia: revised European consensus on definition and diagnosis. "
        "Age and Ageing, v. 48, n. 1, p. 16-31, 2019. DOI: 10.1093/ageing/afy169."
    ),
    "anzssfr_2022": (
        "DALY, R. M. et al. Screening, Diagnosis and Management of Sarcopenia and Frailty in Hospitalized "
        "Older Adults: Recommendations from the Australian and New Zealand Society for Sarcopenia and "
        "Frailty Research (ANZSSFR) Expert Working Group. The Journal of Nutrition, Health and Aging, "
        "v. 26, n. 6, p. 637-651, 2022. DOI: 10.1007/s12603-022-1801-0."
    ),
    "glim2019": (
        "CEDERHOLM, Tommy et al. GLIM criteria for the diagnosis of malnutrition: a consensus report "
        "from the global clinical nutrition community. Clinical Nutrition, v. 38, n. 1, p. 1-9, 2019. "
        "DOI: 10.1016/j.clnu.2018.08.002."
    ),
    "glim2025": (
        "JENSEN, Gordon L. et al. GLIM consensus approach to diagnosis of malnutrition: a 5-year update. "
        "JPEN Journal of Parenteral and Enteral Nutrition, v. 49, n. 4, p. 414-427, 2025. "
        "DOI: 10.1002/jpen.2756."
    ),
    "harris1919": (
        "HARRIS, J. Arthur; BENEDICT, Francis G. A biometric study of basal metabolism in man. "
        "Washington, DC: Carnegie Institution of Washington, 1919. (Publication, n. 279)."
    ),
    "mifflin1990": (
        "MIFFLIN, Mark D. et al. A new predictive equation for resting energy expenditure in healthy "
        "individuals. The American Journal of Clinical Nutrition, v. 51, n. 2, p. 241-247, 1990. "
        "DOI: 10.1093/ajcn/51.2.241."
    ),
    "cunningham1980": (
        "CUNNINGHAM, J. J. A reanalysis of the factors influencing basal metabolic rate in normal adults. "
        "The American Journal of Clinical Nutrition, v. 33, n. 11, p. 2372-2374, 1980. "
        "DOI: 10.1093/ajcn/33.11.2372."
    ),
    "espen_hospital2021": (
        "THIBAULT, R. et al. ESPEN guideline on hospital nutrition. Clinical Nutrition, v. 40, n. 12, "
        "p. 5684-5709, 2021. DOI: 10.1016/j.clnu.2021.09.039."
    ),
    "kdigo2024": (
        "KIDNEY DISEASE: IMPROVING GLOBAL OUTCOMES (KDIGO). KDIGO 2024 clinical practice guideline "
        "for the evaluation and management of chronic kidney disease. 2024."
    ),
    "kdoqi2020": (
        "IKIZLER, T. Alp et al. KDOQI clinical practice guideline for nutrition in CKD: 2020 update. "
        "American Journal of Kidney Diseases, v. 76, n. 3, supl. 1, p. S1-S107, 2020. "
        "DOI: 10.1053/j.ajkd.2020.05.006."
    ),
    "who2000": (
        "WORLD HEALTH ORGANIZATION. Obesity: preventing and managing the global epidemic. "
        "WHO Technical Report Series 894. Geneva: WHO, 2000."
    ),
    "who1995": (
        "WORLD HEALTH ORGANIZATION. Physical status: the use and interpretation of anthropometry: "
        "report of a WHO Expert Committee. Geneva: WHO, 1995. (WHO Technical Report Series, 854)."
    ),
    "lipschitz1994": (
        "LIPSCHITZ, David A. Screening for nutritional status in the elderly. "
        "Primary Care, v. 21, p. 55-67, 1994."
    ),
    "opas2001": (
        "ORGANIZAÇÃO PAN-AMERICANA DA SAÚDE. Encuesta multicéntrica Salud, Bienestar y Envejecimiento (SABE). 2001."
    ),
    "who2006": (
        "WHO MULTICENTRE GROWTH REFERENCE STUDY GROUP. WHO Child Growth Standards. Geneva: WHO, 2006."
    ),
    "who2007": (
        "DE ONIS, Mercedes et al. Development of a WHO growth reference for school-aged children and adolescents. "
        "Bulletin of the World Health Organization, v. 85, p. 660-667, 2007. "
        "DOI: 10.2471/BLT.07.043497."
    ),
}


def _citar_fonte(fontes_usadas, chave):
    if chave not in REFERENCIAS_EVOLUCAO:
        return ""
    if chave not in fontes_usadas:
        fontes_usadas.append(chave)
    return f" [{fontes_usadas.index(chave) + 1}]"


def _referencia_para_vancouver(referencia):
    """Normaliza referências legadas em ABNT para a apresentação Vancouver numerada."""
    import re

    texto = " ".join(str(referencia or "").split()).strip()
    if not texto:
        return ""
    texto = re.sub(r"^\s*REFERÊNCIAS?\s*:?\s*", "", texto, flags=re.IGNORECASE)

    # Autor pessoal no formato SOBRENOME, Prenomes et al.
    autor = re.match(
        r"^([A-ZÁÀÂÃÉÊÍÓÔÕÚÜÇ][A-ZÁÀÂÃÉÊÍÓÔÕÚÜÇ' -]+),\s*([^.]*(?:et al\.)?)\.\s*(.*)$",
        texto,
    )
    if autor:
        sobrenome = autor.group(1).strip().title()
        prenomes = autor.group(2).strip()
        et_al = bool(re.search(r"\bet\s+al\.?$", prenomes, flags=re.IGNORECASE))
        prenomes = re.sub(r"\s*et\s+al\.?$", "", prenomes, flags=re.IGNORECASE).strip()
        iniciais = "".join(
            parte[0].upper()
            for parte in re.findall(r"[A-Za-zÀ-ÿ]+", prenomes)
            if parte and parte.casefold() not in {"de", "da", "do", "das", "dos", "e"}
        )
        autor_vancouver = f"{sobrenome} {iniciais}".strip()
        if et_al:
            autor_vancouver += ", et al."
        texto = autor_vancouver + ". " + autor.group(3).strip()
    else:
        # Autoria institucional não deve ser dividida em sobrenome e prenomes.
        institucional = re.match(r"^([A-ZÁÀÂÃÉÊÍÓÔÕÚÜÇ][A-ZÁÀÂÃÉÊÍÓÔÕÚÜÇ ]{4,})\.\s*(.*)$", texto)
        if institucional:
            autoria = institucional.group(1).title()
            autoria = re.sub(
                r"\b(De|Da|Do|Das|Dos|E)\b",
                lambda m: m.group(1).lower(),
                autoria,
            )
            texto = autoria + ". " + institucional.group(2).strip()

    # Padrão de artigo: periódico, volume, fascículo, páginas e ano em ordem Vancouver.
    padrao_artigo = re.compile(
        r"(?P<periodico>[^.]+?),\s*v\.\s*(?P<volume>\d+)"
        r"(?:,\s*n\.\s*(?P<numero>[^,]+))?"
        r",\s*p\.\s*(?P<paginas>[^,]+),\s*(?P<ano>\d{4})\.",
        flags=re.IGNORECASE,
    )
    texto = padrao_artigo.sub(
        lambda m: (
            f" {m.group('periodico').strip()}. {m.group('ano')};{m.group('volume')}"
            + (f"({m.group('numero').strip()})" if m.group("numero") else "")
            + f":{m.group('paginas').strip()}."
        ),
        texto,
    )
    texto = re.sub(r",\s*v\.\s*(\d+),\s*p\.\s*([^,]+),\s*(\d{4})\.",
                   r". \3;\1:\2.", texto, flags=re.IGNORECASE)
    texto = re.sub(r"\bDOI\s*:\s*", "doi: ", texto, flags=re.IGNORECASE)
    texto = re.sub(r"\s*;\s*", ";", texto)
    texto = re.sub(r"\s*:\s*", ": ", texto)
    # Em Vancouver, não há espaço entre volume e primeira página.
    texto = re.sub(r"(?<=\d):\s+(?=\d)", ":", texto)
    texto = re.sub(r"\s+\.", ".", texto)
    texto = re.sub(r"\.{2,}", ".", texto)
    return texto.strip()


def _citar_referencia_adicional(fontes_usadas, referencia, referencias_adicionais=None):
    """Registra uma referência completa trazida por um cálculo ou catálogo."""
    texto = _referencia_para_vancouver(referencia)
    if not texto:
        return ""
    chave = "adicional:" + texto
    adicionais = referencias_adicionais if referencias_adicionais is not None else {}
    adicionais[chave] = texto
    if chave not in fontes_usadas:
        fontes_usadas.append(chave)
    return f" [{fontes_usadas.index(chave) + 1}]"


def _formatar_referencias(fontes_usadas, referencias_adicionais=None):
    if not fontes_usadas:
        return ""
    adicionais = referencias_adicionais or {}
    linhas = []
    for indice, chave in enumerate(fontes_usadas, 1):
        referencia = adicionais.get(chave) or REFERENCIAS_EVOLUCAO.get(chave)
        if referencia:
            linhas.append(f"[{indice}] {referencia}")
    return "\n\nReferências utilizadas:\n" + "\n".join(linhas) if linhas else ""

TNO_PERCENTUAIS = {"Ruim": 25, "Baixa": 50, "Regular": 75, "Boa": 100, "Ótima": 100}
TNE_MOTIVOS = {"retrolimentação", "vômitos", "diarreia"}


def _numero(valor, nome, *, minimo=0):
    if isinstance(valor, bool):
        raise ValueError(f"{nome} inválido.")
    try:
        n = float(str(valor).replace(",", "."))
    except (TypeError, ValueError):
        raise ValueError(f"{nome} deve ser numérico.") from None
    if not isfinite(n) or n < minimo:
        raise ValueError(f"{nome} deve ser um número finito maior ou igual a {minimo}.")
    return n


def idade_em_anos(data_nascimento, data_referencia=None):
    """Idade completa em anos; retorna None se a data de nascimento estiver ausente."""
    if not data_nascimento:
        return None
    def parse(v):
        if isinstance(v, date):
            return v
        for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                return datetime.strptime(str(v), fmt).date()
            except ValueError:
                pass
        raise ValueError("Data de nascimento/referência inválida.")
    nasc = parse(data_nascimento)
    ref = parse(data_referencia or date.today())
    if nasc > ref:
        raise ValueError("Data de nascimento posterior à data de referência.")
    return ref.year - nasc.year - ((ref.month, ref.day) < (nasc.month, nasc.day))


def calcular_imc(peso_kg, altura_m):
    peso = _numero(peso_kg, "Peso", minimo=0.000001)
    altura = _numero(altura_m, "Altura", minimo=0.000001)
    return peso / (altura * altura)


def calcular_metas(peso_kg, kcal_kg, proteina_kg):
    peso = _numero(peso_kg, "Peso nutricional", minimo=0.000001)
    kcal = _numero(kcal_kg, "Parâmetro kcal/kg", minimo=0.000001)
    ptn = _numero(proteina_kg, "Parâmetro g/kg", minimo=0.000001)
    return {"kcal_dia": peso * kcal, "proteina_g_dia": peso * ptn,
            "kcal_kg": kcal, "proteina_g_kg": ptn, "peso_referencia_kg": peso}



def classificar_categoria_tfge(tfge_ml_min_173):
    """Classifica a faixa de TFGe; G1/G2 isoladamente não confirmam DRC."""
    if tfge_ml_min_173 in (None, ""):
        return None
    valor = _numero(tfge_ml_min_173, "TFGe")
    if valor >= 90:
        return "G1"
    if valor >= 60:
        return "G2"
    if valor >= 45:
        return "G3a"
    if valor >= 30:
        return "G3b"
    if valor >= 15:
        return "G4"
    return "G5"


def classificar_albuminuria_mg_g(valor_mg_g):
    """Categorias KDIGO A1 (<30), A2 (30–300) e A3 (>300 mg/g)."""
    if valor_mg_g in (None, ""):
        return None
    valor = _numero(valor_mg_g, "Albuminúria")
    if valor < 30:
        return "A1"
    if valor <= 300:
        return "A2"
    return "A3"


def avaliar_contexto_renal(dados, peso_kg=None, idade_anos=None, diabetes=False, idade_meses=None):
    """Organiza dados renais e apresenta referência proteica sem alterar metas prescritas.

    A TFGe é recebida do laudo; creatinina, ureia e albumina sérica são apenas
    dados de apoio e não determinam estágio nem meta proteica isoladamente.
    """
    dados = dict(dados or {})
    referencia = str(dados.get("referencia") or "KDIGO 2024").strip()
    if referencia not in ("KDIGO 2024", "KDOQI 2020"):
        raise ValueError("Referência renal inválida.")
    tfge = _numero(dados["tfge"], "TFGe") if dados.get("tfge") not in (None, "") else None
    faixa_tfge = classificar_categoria_tfge(tfge) if tfge is not None else None
    estagio_informado = str(dados.get("estagio") or "").strip().upper()
    if estagio_informado and estagio_informado not in ("G1", "G2", "G3A", "G3B", "G4", "G5"):
        raise ValueError("Estágio renal inválido.")
    # A categoria G é sempre derivada da TFGe do laudo, nunca da creatinina
    # nem de um estágio digitado isoladamente.
    estagio = faixa_tfge
    if estagio_informado and faixa_tfge is None:
        avisos_estagio_sem_tfge = True
    else:
        avisos_estagio_sem_tfge = False
    albuminuria = (_numero(dados["albuminuria_mg_g"], "Albuminúria")
                   if dados.get("albuminuria_mg_g") not in (None, "") else None)
    categoria_albuminuria = classificar_albuminuria_mg_g(albuminuria) if albuminuria is not None else None
    dialise = str(dados.get("dialise") or "nao").strip().lower()
    modalidade_tratamento = str(dados.get("modalidade_tratamento") or "").strip().casefold()
    if modalidade_tratamento not in ("", "nao_informada", "conservador", "hemodialise", "peritoneal"):
        raise ValueError("Modalidade de tratamento renal inválida.")
    if modalidade_tratamento in ("hemodialise", "peritoneal"):
        if dialise not in ("nao", modalidade_tratamento):
            raise ValueError("Modalidade de tratamento renal e tipo de diálise estão inconsistentes.")
        dialise = modalidade_tratamento
    elif modalidade_tratamento in ("conservador", "nao_informada") and dialise != "nao":
        raise ValueError("A modalidade selecionada não corresponde à diálise informada.")
    frequencia_dialise = (_numero(dados["frequencia_dialise_semana"], "Frequência de diálise", minimo=0.000001)
                          if dados.get("frequencia_dialise_semana") not in (None, "") else None)
    duracao_dialise = (_numero(dados["duracao_dialise_horas"], "Duração da diálise", minimo=0.000001)
                       if dados.get("duracao_dialise_horas") not in (None, "") else None)
    inicio_dialise = str(dados.get("inicio_dialise") or "").strip() or None
    if dialise not in ("nao", "hemodialise", "peritoneal"):
        raise ValueError("Modalidade de diálise inválida.")
    estabilidade = str(dados.get("estabilidade_metabolica") or "nao_informada").strip().lower()
    if estabilidade not in ("estavel", "instavel", "nao_informada"):
        raise ValueError("Estabilidade metabólica inválida.")
    risco_desnutricao = dados.get("risco_desnutricao")
    catabolismo = dados.get("catabolismo")
    sarcopenia = dados.get("fragilidade_sarcopenia")
    indicador_baixa_massa_muscular = dados.get("indicador_baixa_massa_muscular") is True
    peso = _numero(peso_kg, "Peso nutricional", minimo=0.000001) if peso_kg not in (None, "") else None
    if idade_anos not in (None, ""):
        idade = _numero(idade_anos, "Idade")
    elif idade_meses not in (None, ""):
        idade = _numero(idade_meses, "Idade em meses") / 12
    else:
        idade = None
    recomendacao = {"status": "individualizar", "g_kg_dia": None, "g_dia": None,
                    "texto": "Meta proteica deve ser definida individualmente; não há recomendação numérica automática para os dados informados."}
    avisos = []
    confirmada = dados.get("drc_confirmada") is True
    condicao_renal = str(dados.get("condicao_renal") or
                         ("DRC" if confirmada else "NAO_DEFINIDA")).strip().upper()
    if condicao_renal not in ("DRC", "LRA", "DRC + LRA", "NAO_DEFINIDA"):
        raise ValueError("Condição renal inválida.")
    # Uma condição indefinida ou apenas LRA não pode herdar confirmação de DRC
    # enviada por um formulário antigo ou por um campo marcado anteriormente.
    if condicao_renal in ("LRA", "NAO_DEFINIDA"):
        confirmada = False
    if faixa_tfge in ("G1", "G2") and not confirmada:
        avisos.append("TFGe em G1/G2 isoladamente não confirma DRC; é necessário marcador de lesão renal e cronicidade.")
    if tfge is not None and tfge < 60:
        avisos.append("Confirme persistência por pelo menos 3 meses ou outro critério clínico para caracterização de DRC.")
    if avisos_estagio_sem_tfge:
        avisos.append("Estágio G não classificado: informe a TFGe do laudo; estágio digitado isoladamente não determina a categoria.")
    elif estagio_informado and faixa_tfge and estagio_informado != faixa_tfge.upper():
        avisos.append("Estágio informado difere da faixa calculada pela TFGe; prevalece a categoria calculada pelo laudo.")
    if categoria_albuminuria:
        avisos.append(f"Albuminúria: categoria {categoria_albuminuria} (mg/g). Interpretar junto à TFGe e à cronicidade.")
    if condicao_renal in ("LRA", "DRC + LRA"):
        recomendacao["texto"] = "Lesão renal aguda ou condição aguda associada: não aplicar automaticamente recomendações proteicas de DRC; individualizar conforme fase, catabolismo e terapia renal."
    elif idade is not None and idade < 18:
        recomendacao["texto"] = "Em crianças/adolescentes, não aplicar restrição proteica renal automática; considerar crescimento e avaliação especializada."
    elif estabilidade != "estavel" or catabolismo is True:
        recomendacao["texto"] = "Instabilidade metabólica ou catabolismo: não aplicar metas restritivas automáticas; individualizar com a equipe."
    elif risco_desnutricao is True or sarcopenia is True or indicador_baixa_massa_muscular:
        recomendacao["texto"] = (
            "Risco nutricional ou sinal antropométrico de possível baixa massa muscular: "
            "evitar restrição proteica automática e individualizar a meta. O sinal não confirma sarcopenia."
        )
    elif modalidade_tratamento == "nao_informada":
        recomendacao["texto"] = (
            "Modalidade de tratamento da DRC não informada. Não aplicar automaticamente uma meta proteica "
            "de tratamento conservador ou de diálise; confirmar a modalidade com a equipe e individualizar."
        )
    elif dialise in ("hemodialise", "peritoneal"):
        if not confirmada:
            recomendacao["texto"] = "Informe/valide DRC confirmada antes de aplicar referências proteicas de diálise da KDOQI."
        elif referencia == "KDOQI 2020":
            recomendacao.update(status="referencia", g_kg_dia="1,0–1,2",
                                texto="KDOQI 2020: 1,0–1,2 g/kg/dia em adultos metabolicamente estáveis em hemodiálise ou diálise peritoneal.")
        else:
            recomendacao["texto"] = "KDIGO 2024 não define aqui uma meta numérica específica para diálise; individualizar. KDOQI 2020 pode ser consultada como referência alternativa."
    elif estagio in ("G3a", "G3b", "G4", "G5") and confirmada:
        if referencia == "KDIGO 2024":
            recomendacao.update(status="referencia", g_kg_dia=0.8,
                                texto="KDIGO 2024: aproximadamente 0,8 g/kg/dia em adultos com DRC G3–G5; evitar ingestão elevada (>1,3 g/kg/dia) em risco de progressão.")
        elif diabetes:
            recomendacao.update(status="referencia", g_kg_dia="0,6–0,8",
                                texto="KDOQI 2020: 0,6–0,8 g/kg/dia em DRC G3–G5 com diabetes, sob supervisão próxima.")
        else:
            recomendacao.update(status="referencia", g_kg_dia="0,55–0,60",
                                texto="KDOQI 2020: 0,55–0,60 g/kg/dia em DRC G3–G5 sem diabetes, metabolicamente estável e sob supervisão próxima.")
    if isinstance(recomendacao.get("g_kg_dia"), (int, float)) and peso:
        recomendacao["g_dia"] = round(recomendacao["g_kg_dia"] * peso, 1)
    elif isinstance(recomendacao.get("g_kg_dia"), str) and peso:
        partes = recomendacao["g_kg_dia"].replace(",", ".").split("–")
        if len(partes) == 2:
            minimo, maximo = (float(x) for x in partes)
            recomendacao["g_dia"] = (
                f"{formatar_numero_pt(minimo * peso, 1)}–{formatar_numero_pt(maximo * peso, 1)}"
            )
    if dados.get("creatinina") not in (None, ""):
        avisos.append("Creatinina registrada como dado de apoio; não define isoladamente estágio ou meta proteica.")
    if dados.get("ureia") not in (None, "") or dados.get("albumina_serica") not in (None, ""):
        avisos.append("Ureia e albumina sérica são dados de apoio e não alteram automaticamente a meta proteica.")
    return {
        "referencia": referencia, "condicao_renal": condicao_renal,
        "tfge_ml_min_173": tfge, "faixa_tfge": faixa_tfge,
        "drc_confirmada": confirmada, "estagio": estagio,
        "estagio_informado": estagio_informado or None,
        "albuminuria_mg_g": albuminuria, "categoria_albuminuria": categoria_albuminuria,
        "dialise": dialise, "frequencia_dialise_semana": frequencia_dialise,
        "duracao_dialise_horas": duracao_dialise, "inicio_dialise": inicio_dialise,
        "estabilidade_metabolica": estabilidade,
        "catabolismo": catabolismo, "risco_desnutricao": risco_desnutricao,
        "fragilidade_sarcopenia": sarcopenia,
        "indicador_baixa_massa_muscular": indicador_baixa_massa_muscular,
        "recomendacao_proteica": recomendacao,
        "avisos": avisos,
        "exames_apoio": {k: dados.get(k) for k in ("creatinina", "ureia", "albumina_serica")},
    }


def calcular_adequacao(energia_ofertada, proteina_ofertada, meta_kcal, meta_proteina_g):
    energia = _numero(energia_ofertada, "Energia ofertada")
    proteina = _numero(proteina_ofertada, "Proteína ofertada")
    kcal_meta = _numero(meta_kcal, "Meta energética", minimo=0.000001)
    ptn_meta = _numero(meta_proteina_g, "Meta proteica", minimo=0.000001)
    return {"kcal_dia": energia, "proteina_g_dia": proteina,
            "adequacao_kcal_pct": energia / kcal_meta * 100,
            "adequacao_proteina_pct": proteina / ptn_meta * 100,
            "deficit_kcal": max(0.0, kcal_meta - energia)}


def classificar_tne(motivos):
    selecionados = {str(x).strip().casefold() for x in (motivos or []) if str(x).strip()}
    desconhecidos = selecionados - TNE_MOTIVOS
    if desconhecidos:
        raise ValueError("Motivo(s) de TNE desconhecido(s): " + ", ".join(sorted(desconhecidos)))
    if selecionados.intersection({"vômitos", "diarreia"}):
        ordem = [x for x in ("vômitos", "diarreia", "retrolimentação") if x in selecionados]
        return "Ruim", ordem
    if "retrolimentação" in selecionados:
        return "Regular", ["retrolimentação"]
    return "Ótima", []


def validar_progressao_oral(etapas):
    """Valida as cinco etapas crescentes da sequência operacional oral, em mL."""
    if not isinstance(etapas, (list, tuple)) or len(etapas) != 5:
        raise ValueError("Informe exatamente cinco volumes para a progressão oral.")
    volumes = []
    for indice, valor in enumerate(etapas, start=1):
        numero = _numero(valor, f"Volume da etapa {indice}", minimo=0.000001)
        if not numero.is_integer():
            raise ValueError(f"O volume da etapa {indice} deve ser um número inteiro de mL.")
        volumes.append(int(numero))
    if any(atual >= proximo for atual, proximo in zip(volumes, volumes[1:])):
        raise ValueError("Os volumes devem ser positivos e aumentar a cada etapa.")
    return volumes


def volume_meta_enteral(meta_kcal, densidade_kcal_ml):
    meta = _numero(meta_kcal, "Meta energética", minimo=0.000001)
    densidade = _numero(densidade_kcal_ml, "Densidade energética", minimo=0.000001)
    return meta / densidade


ORDEM_PROGRESSAO_ENTERAL = ("almoco", "jantar", "desjejum", "colacao", "lanche", "ceia")
ROTULOS_PROGRESSAO_ENTERAL = {
    "desjejum": "Desjejum", "colacao": "Colação", "almoco": "Almoço",
    "lanche": "Lanche da tarde", "jantar": "Jantar", "ceia": "Ceia"
}


def distribuir_volume_inicial_enteral(volume_por_etapa_ml, etapas, refeicoes=None):
    """Distribui o volume inicial pelas refeições selecionadas, mantendo a ordem do dia."""
    volume = _numero(volume_por_etapa_ml, "Volume por etapa", minimo=0)
    try:
        quantidade = int(etapas)
    except (TypeError, ValueError):
        raise ValueError("Número de refeições inválido.")
    if quantidade < 1 or quantidade > 6:
        raise ValueError("A dieta enteral deve ter de 1 a 6 administrações por dia.")
    aliases = {
        "desjejum": "desjejum", "lanche da manhã": "colacao", "colação": "colacao",
        "almoco": "almoco", "almoço": "almoco", "lanche da tarde": "lanche",
        "lanche": "lanche", "jantar": "jantar", "ceia": "ceia"
    }
    selecionadas = []
    for refeicao in refeicoes or []:
        chave = aliases.get(str(refeicao or "").strip().casefold())
        if chave and chave not in selecionadas:
            selecionadas.append(chave)
    ordem_dia = ("desjejum", "colacao", "almoco", "lanche", "jantar", "ceia")
    if not selecionadas:
        selecionadas = list(ordem_dia[:quantidade])
    if len(selecionadas) != quantidade:
        selecionadas = selecionadas[:quantidade]
        for chave in ordem_dia:
            if len(selecionadas) >= quantidade:
                break
            if chave not in selecionadas:
                selecionadas.append(chave)
    return {chave: volume for chave in ordem_dia if chave in selecionadas}


def planejar_progressao_enteral_percentual(volumes_refeicoes_ml, volume_meta_ml,
                                            incremento_por_refeicao_ml=None,
                                            maximo_diario_ml=None, *, habilitada=True,
                                            autorizada=True, tolerancia=True, restricao=False):
    """Planeja passos por refeição somente com incremento explicitamente definido."""
    meta = _numero(volume_meta_ml, "Volume-meta", minimo=0.000001)
    incremento = (
        _numero(incremento_por_refeicao_ml, "Incremento por refeição", minimo=0.000001)
        if incremento_por_refeicao_ml not in (None, "") else None
    )
    meta_arredondada = float(((int(meta / 10) + (1 if meta % 10 else 0)) * 10))
    limite = meta_arredondada if maximo_diario_ml in (None, "") else min(
        meta_arredondada, _numero(maximo_diario_ml, "Volume máximo"))
    ordem_dia = ("desjejum", "colacao", "almoco", "lanche", "jantar", "ceia")
    volumes = {chave: 0.0 for chave in ordem_dia}
    for chave, valor in dict(volumes_refeicoes_ml or {}).items():
        if chave not in volumes:
            continue
        volumes[chave] = _numero(valor, f"Volume de {ROTULOS_PROGRESSAO_ENTERAL[chave]}")
    atual = sum(volumes.values())
    if atual > limite:
        raise ValueError("Oferta atual excede o limite/meta configurado.")
    motivo = None
    if not habilitada:
        motivo = "progressão não solicitada"
    elif not autorizada:
        motivo = "aguarda autorização do nutricionista"
    elif not tolerancia:
        motivo = "intolerância à dieta"
    elif restricao:
        motivo = "restrição clínica"
    elif atual >= limite:
        motivo = "meta ou volume máximo atingido"
    elif incremento is None:
        motivo = "incremento por refeição não informado; progressão não gerada"
    if motivo:
        return {"ativa": False, "motivo": motivo, "volume_atual_ml": atual,
                "volume_total_ml": atual, "volume_meta_ml": meta,
                "volume_limite_ml": limite, "passos": [],
                "volumes_refeicoes_ml": volumes, "dias_estimados": 0,
                "percentual_meta_atual": round(atual / meta * 100, 2),
                "atinge_meta_no_prazo": False}
    # Primeiro almoço, depois jantar, desjejum, colação, lanche e ceia.
    # Cada passo usa somente o incremento por refeição informado no plano.
    passos = []
    indice = 0
    while atual < limite and len(passos) < 5000:
        refeicao = ORDEM_PROGRESSAO_ENTERAL[indice % len(ORDEM_PROGRESSAO_ENTERAL)]
        incremento_aplicado = min(incremento, limite - atual)
        volumes[refeicao] = round(volumes[refeicao] + incremento_aplicado, 2)
        atual = round(sum(volumes.values()), 2)
        passos.append({
            "dia": len(passos) + 1, "refeicao_incrementada": refeicao,
            "incremento_ml": incremento_aplicado, "volume_total_ml": atual,
            "percentual_meta": round(min(100.0, atual / meta * 100), 2),
            "volumes_refeicoes_ml": dict(volumes)
        })
        indice += 1
    if atual < limite:
        raise ValueError("Não foi possível concluir o plano de progressão dentro do limite de segurança.")
    return {"ativa": True, "motivo": None, "volume_atual_ml": sum(
                _numero(v, "Volume por refeição") for v in (volumes_refeicoes_ml or {}).values()),
            "volume_total_ml": atual, "volume_meta_ml": meta,
            "volume_limite_ml": limite, "passos": passos,
            "volumes_refeicoes_ml": volumes, "dias_estimados": len(passos),
            "percentual_meta_atual": round(min(100.0, sum(
                _numero(v, "Volume por refeição") for v in (volumes_refeicoes_ml or {}).values()) / meta * 100), 2),
            "atinge_meta_no_prazo": True}


def planejar_progressao_enteral(volume_atual_ml, volume_meta_ml, incremento_diario_ml=None,
                                maximo_diario_ml=None, dias_alvo=4, *, habilitada=True,
                                autorizada=True, tolerancia=True, restricao=False, modo="volume",
                                volumes_refeicoes_ml=None, incremento_por_refeicao_ml=None):
    """Plano matemático diário; só fica ativo com autorização e tolerância clínica."""
    atual = _numero(volume_atual_ml, "Volume atual")
    meta = _numero(volume_meta_ml, "Volume-meta")
    modo_percentual = str(modo or "volume").casefold() in ("percentual", "percentual_meta", "meta")
    if modo_percentual:
        return planejar_progressao_enteral_percentual(
            volumes_refeicoes_ml or {}, meta, incremento_por_refeicao_ml, maximo_diario_ml,
            habilitada=habilitada, autorizada=autorizada,
            tolerancia=tolerancia, restricao=restricao)
    if incremento_diario_ml in (None, ""):
        incremento = None
    else:
        incremento = _numero(incremento_diario_ml, "Incremento diário", minimo=0.000001)
    if incremento is not None and incremento <= 0:
        raise ValueError("O incremento diário deve ser maior que zero.")
    if isinstance(dias_alvo, bool) or int(dias_alvo) != float(dias_alvo) or int(dias_alvo) not in (3, 4):
        raise ValueError("O prazo de referência deve ser de 3 ou 4 dias.")
    limite = meta if maximo_diario_ml in (None, "") else min(meta, _numero(maximo_diario_ml, "Volume máximo"))
    if atual > limite:
        raise ValueError("Oferta atual excede o limite/meta configurado.")
    motivo = None
    if not habilitada:
        motivo = "progressão não solicitada"
    elif not autorizada:
        motivo = "aguarda autorização do nutricionista"
    elif not tolerancia:
        motivo = "intolerância à dieta"
    elif restricao:
        motivo = "restrição clínica"
    elif atual >= limite:
        motivo = "meta ou volume máximo atingido"
    elif incremento is None:
        motivo = "incremento diário não informado; progressão não gerada"
    if motivo:
        return {"ativa": False, "motivo": motivo, "volume_atual_ml": atual,
                "volume_meta_ml": meta, "volume_limite_ml": limite, "passos": [],
                "dias_estimados": 0, "atinge_meta_no_prazo": False}
    # Calcula o prazo total para atingir o limite, mas expõe somente os passos
    # dentro da janela solicitada (3 ou 4 dias). O restante continua estimado em dias.
    dias_estimados = 0
    volume_estimado = atual
    while volume_estimado < limite and dias_estimados < 365:
        volume_estimado = min(limite, volume_estimado + incremento)
        dias_estimados += 1
    passos, volume = [], atual
    for dia in range(1, min(dias_estimados, int(dias_alvo)) + 1):
        proximo = min(limite, volume + incremento)
        passos.append({"dia": dia, "volume_total_ml": proximo,
                       "incremento_ml": proximo - volume})
        volume = proximo
    return {"ativa": True, "motivo": None, "volume_atual_ml": atual,
            "volume_meta_ml": meta, "volume_limite_ml": limite, "passos": passos,
            "dias_estimados": dias_estimados,
            "atinge_meta_no_prazo": limite >= meta and dias_estimados <= int(dias_alvo)}


def formatar_numero_pt(valor, casas=0):
    """Formata números no padrão brasileiro, com separador de milhar e decimal."""
    n = float(valor)
    texto = f"{n:,.{int(casas)}f}"
    texto = texto.replace(",", "\0").replace(".", ",").replace("\0", ".")
    if casas:
        texto = texto.rstrip("0").rstrip(",")
    return texto


def estimar_tempo_bomba(volume_adicional_ml, taxa_estimativa_ml_h=10):
    volume = _numero(volume_adicional_ml, "Volume adicional")
    taxa = _numero(taxa_estimativa_ml_h, "Taxa estimativa", minimo=0.000001)
    return volume / taxa



def planejar_administracao_enteral(volume_total_ml, kcal_100ml, duracao_horas, *, usa_bomba=False, fator_gotas_ml=20):
    """Calcula taxa de administração e energia ofertada no período informado.

    O fator de gotas deve corresponder ao equipo utilizado. Bomba retorna mL/h;
    gravidade retorna gotas/min. Resultado matemático, não prescrição de velocidade.
    """
    volume = _numero(volume_total_ml, "Volume total", minimo=0.000001)
    kcal = _numero(kcal_100ml, "Energia por 100 mL", minimo=0.000001)
    horas = _numero(duracao_horas, "Duração da administração", minimo=0.000001)
    taxa_ml_h = volume / horas
    energia_total = volume * kcal / 100
    resultado = {"volume_total_ml": volume, "duracao_horas": horas,
                 "energia_total_kcal": energia_total, "energia_kcal_h": energia_total / horas,
                 "taxa_ml_h": taxa_ml_h, "usa_bomba": bool(usa_bomba)}
    if usa_bomba:
        resultado["velocidade_bomba_ml_h"] = round(taxa_ml_h, 1)
    else:
        fator = _numero(fator_gotas_ml, "Fator de gotas do equipo", minimo=0.000001)
        resultado["fator_gotas_ml"] = fator
        resultado["gotejamento_gotas_min"] = round(taxa_ml_h * fator / 60, 1)
    return resultado


def calcular_oferta_enteral(volume_por_etapa_ml, numero_etapas, kcal_100ml, proteina_100ml):
    """Calcula oferta diária a partir da composição cadastrada por 100 mL da fórmula."""
    volume_etapa = _numero(volume_por_etapa_ml, "Volume por etapa", minimo=0.000001)
    etapas = _numero(numero_etapas, "Número de etapas", minimo=1)
    if int(etapas) != etapas:
        raise ValueError("Número de etapas deve ser inteiro.")
    kcal = _numero(kcal_100ml, "Energia por 100 mL", minimo=0.000001)
    ptn = _numero(proteina_100ml, "Proteína por 100 mL", minimo=0.000001)
    volume_total = volume_etapa * int(etapas)
    return {"volume_por_etapa_ml": volume_etapa, "etapas": int(etapas), "volume_total_ml": volume_total,
            "kcal_dia": volume_total * kcal / 100, "proteina_g_dia": volume_total * ptn / 100,
            "kcal_100ml": kcal, "proteina_100ml": ptn}


def calcular_proxima_antropometria(data_avaliacao, grau_nrs, intervalos=None):
    """Reaproveita a agenda NRS-2002 já configurável no NutriLab."""
    from nrs2002 import proxima_reavaliacao
    data = datetime.strptime(_data_br_ou_iso(data_avaliacao), "%Y-%m-%d").date()
    return proxima_reavaliacao(data, grau_nrs, intervalos).strftime("%d/%m/%Y")


def _data_br_ou_iso(valor):
    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(valor), formato).date().isoformat()
        except (TypeError, ValueError):
            pass
    raise ValueError("Data antropométrica inválida.")


def aviso_bomba(volume_atual_ml, volume_meta_ml, usa_bomba, taxa_estimativa_ml_h=10):
    """Retorna aviso apenas para dieta enteral com bomba; 10 mL/h é estimativa, não prescrição."""
    if not usa_bomba:
        return None
    atual = _numero(volume_atual_ml, "Volume atual")
    meta = _numero(volume_meta_ml, "Volume-meta")
    adicional = max(0.0, meta - atual)
    horas = estimar_tempo_bomba(adicional, taxa_estimativa_ml_h)
    return {"volume_adicional_ml": adicional, "horas_estimadas": horas,
            "texto": (f"Atenção: faltam aproximadamente {adicional:.0f} mL para atingir o volume correspondente "
                      f"à meta nutricional. Considerando {taxa_estimativa_ml_h:g} mL/h em bomba de infusão, "
                      f"esse volume corresponde a aproximadamente {horas:.1f} horas estimadas adicionais de infusão.")}


def formatar_antropometria(dados):
    """Formata antropometria compacta, preservando origem e rastreabilidade."""
    data = dados.get("data") or date.today().strftime("%d/%m/%Y")
    idade = dados.get("idade_anos")
    if idade is None:
        idade = idade_em_anos(dados.get("data_nascimento"), dados.get("data_referencia") or data)
    partes = [f"Idade: {idade if idade is not None else 'não informada'} anos"]
    if dados.get("nao_realizada"):
        motivo = str(dados.get("motivo_nao_realizada") or "").strip()
        linha = f"**Antropometria {data}:** Não foi possível realizar a avaliação antropométrica."
        if motivo:
            linha += " Motivo: " + motivo.rstrip(".") + "."
        return linha
    origem_peso = str(dados.get("peso_origem") or "").upper()
    origem_altura = str(dados.get("altura_origem") or "").upper()
    origem_peso = {"R": "A", "F": "R", "REAL": "A", "AFERIDO": "A",
                   "REFERIDO": "R", "ESTIMADO": "E"}.get(origem_peso, origem_peso)
    origem_altura = {"R": "A", "F": "R", "REAL": "A", "AFERIDA": "A",
                     "REFERIDA": "R", "ESTIMADA": "E"}.get(origem_altura, origem_altura)
    if origem_peso not in {"A", "E", "R"} or origem_altura not in {"A", "E", "R"}:
        raise ValueError("Origem do peso e da altura deve ser aferida, referida ou estimada automaticamente.")
    if origem_peso == "E" or origem_altura == "E":
        for chave, rotulo in (("aj_cm", "AJ"), ("pp_cm", "PP"), ("pb_cm", "PB")):
            if dados.get(chave) not in (None, ""):
                partes.append(f"{rotulo}: {formatar_numero_pt(_numero(dados[chave], rotulo), 1)} cm")
    if dados.get("altura_m") is not None:
        altura = _numero(dados["altura_m"], "Altura", minimo=0.000001)
    elif dados.get("altura_cm") is not None:
        altura = _numero(dados["altura_cm"], "Altura", minimo=0.000001) / 100
    else:
        raise ValueError("Altura ausente.")
    origem_altura_txt = {"A": "Aferida", "R": "Referida", "E": "Estimada"}[origem_altura]
    partes.append(f"ALT: {formatar_numero_pt(altura, 2)} m ({origem_altura_txt})")
    peso = _numero(dados.get("peso_kg"), "Peso", minimo=0.000001)
    origem_peso_txt = {"A": "Aferido", "R": "Referido", "E": "Estimado"}[origem_peso]
    peso_txt = f"PESO: {formatar_numero_pt(peso, 1)} kg ({origem_peso_txt}"
    if dados.get("peso_corrigido"):
        peso_txt += "; corrigido"
    partes.append(peso_txt + ")")
    imc = calcular_imc(peso, altura)
    classificacao = str(dados.get("imc_class") or "classificação pendente")
    return f"**Antropometria {data}:** " + "; ".join(partes) + f"; IMC: {formatar_numero_pt(imc, 1)} kg/m² ({classificacao})."


def indicadores_renais_automaticos(registro):
    """Deriva sinais de triagem para DRC sem inferir diagnósticos de medidas isoladas."""
    registro = dict(registro or {})
    saida = {
        "risco_desnutricao": None,
        "indicador_baixa_massa_muscular": None,
        "fragilidade_sarcopenia": None,
        "catabolismo": None,
        "mensagens": [],
    }
    if not registro.get("drc"):
        return saida

    def ler_objeto(valor):
        if isinstance(valor, dict):
            return valor
        try:
            return json.loads(valor or "{}") if isinstance(valor, str) else {}
        except (TypeError, ValueError):
            return {}

    nrs = ler_objeto(registro.get("nrs2002_json"))
    if nrs.get("completo") is True:
        try:
            escore = float(str(nrs.get("escore")).replace(",", ".")) if nrs.get("escore") not in (None, "") else None
        except (TypeError, ValueError):
            escore = None
        if escore is not None:
            saida["risco_desnutricao"] = escore >= 3
            if escore >= 3:
                saida["mensagens"].append(
                    f"Risco nutricional: triagem NRS-2002 positiva ({escore:g} pontos; ≥3). "
                    "Indica risco e requer avaliação; não confirma desnutrição."
                )
            else:
                saida["mensagens"].append(
                    f"Triagem NRS-2002: {escore:g} ponto(s), sem positividade nesta avaliação; "
                    "isso não exclui desnutrição."
                )
        elif nrs.get("grau") == "triagem_negativa":
            saida["risco_desnutricao"] = False
            saida["mensagens"].append(
                "Triagem NRS-2002 inicial negativa; manter acompanhamento conforme evolução clínica."
            )
        else:
            saida["mensagens"].append(
                "Risco nutricional: NRS-2002 incompleto ou indisponível; não classificado automaticamente."
            )
    else:
        saida["mensagens"].append(
            "Risco nutricional: NRS-2002 incompleto ou indisponível; não classificado automaticamente."
        )

    if registro.get("antropometria_nao_realizada"):
        saida["mensagens"].append(
            "Indicador muscular: não calculado porque a antropometria não foi realizada nesta avaliação."
        )
    else:
        try:
            idade = float(str(registro.get("idade_anos") or "").replace(",", "."))
            pp = float(str(registro.get("pp_cm") or "").replace(",", "."))
        except (TypeError, ValueError):
            idade = pp = None
        avaliacao = ler_objeto(registro.get("avaliacao_json"))
        dados_av = avaliacao.get("dados") or {}
        edema = str(dados_av.get("edema") or "").strip().casefold()
        edema_presente = bool(edema and edema not in ("ausente", "não", "nao", "none", "0"))
        if idade is not None and idade >= 65 and pp is not None:
            if edema_presente:
                saida["mensagens"].append(
                    "Indicador muscular: perímetro da panturrilha não interpretado pelo limiar de triagem "
                    "devido a edema registrado."
                )
            elif pp < 31:
                saida["indicador_baixa_massa_muscular"] = True
                saida["mensagens"].append(
                    f"Indicador muscular: PP {formatar_numero_pt(pp, 1)} cm (<31 cm) sugere possível "
                    "baixa massa muscular em pessoa idosa. É sinal de triagem, não confirma sarcopenia; "
                    "complementar com avaliação de força e confirmação de massa muscular."
                )
            else:
                saida["indicador_baixa_massa_muscular"] = False
                saida["mensagens"].append(
                    f"Indicador muscular: PP {formatar_numero_pt(pp, 1)} cm, não abaixo do limiar de "
                    "31 cm usado como sinal de triagem em idosos. Isso não exclui sarcopenia."
                )
        else:
            saida["mensagens"].append(
                "Indicador muscular: não classificado pelo limiar de panturrilha, aplicável à triagem "
                "de pessoas idosas com medida disponível."
            )
    saida["mensagens"].append(
        "Catabolismo: não inferido automaticamente por peso, IMC ou circunferências; exige avaliação "
        "da condição clínica, inflamação e estabilidade metabólica."
    )
    return saida


def _fmt_numero_evolucao(valor):
    return formatar_numero_pt(_numero(valor, "Incremento diário", minimo=0.000001))

def _pontuar_texto_evolucao(valor):
    """Garante pontuação terminal nos textos livres sem alterar a pontuação interna."""
    texto = str(valor or "").strip()
    if not texto:
        return ""
    partes = []
    for linha in texto.splitlines():
        linha = linha.strip()
        if not linha:
            continue
        if linha[-1] not in ".!?…":
            linha += "."
        partes.append(linha)
    return " ".join(partes)


def gerar_evolucao(dados):
    """Gera a evolução clínica a partir dos dados estruturados."""
    fontes_usadas = dados.get("_fontes_usadas")
    if not isinstance(fontes_usadas, list):
        fontes_usadas = []
    referencias_adicionais = dados.get("_referencias_adicionais")
    if not isinstance(referencias_adicionais, dict):
        referencias_adicionais = {}
    incluir_referencias = dados.get("_incluir_referencias", True)
    antropometria = dict(dados["antropometria"])
    nrs = dados.get("nrs2002_json") or {}
    nrs_classificacao = nrs.get("rotulo") or dados.get("nrs2002_classificacao")
    nrs_valido = bool(nrs_classificacao and str(nrs_classificacao).strip().casefold() not in ("não classificado", "nao classificado"))
    classe_imc = str(antropometria.get("imc_class") or "").strip()
    if classe_imc and classe_imc.casefold() != "classificação pendente" and "glim" not in classe_imc.casefold():
        try:
            idade_imc = float(antropometria.get("idade_anos"))
            meses_adicionais = float(antropometria.get("idade_meses") or 0)
            idade_meses_imc = int(idade_imc * 12 + max(0, meses_adicionais))
        except (TypeError, ValueError):
            idade_imc = None
            idade_meses_imc = None
        if idade_imc is not None:
            if idade_imc >= 60:
                criterio = str(antropometria.get("criterio_idoso") or dados.get("criterio_idoso") or "lipschitz").casefold()
                fonte_imc = "opas2001" if criterio == "opas" else "lipschitz1994"
            elif idade_imc >= 19:
                fonte_imc = "who2000"
            elif idade_meses_imc is not None and idade_meses_imc <= 60:
                fonte_imc = "who2006"
            else:
                fonte_imc = "who2007"
            classe_imc += _citar_fonte(fontes_usadas, fonte_imc)
            antropometria["imc_class"] = classe_imc
    citacao_nrs = _citar_fonte(fontes_usadas, "nrs2002") if nrs_valido else ""
    linhas = [formatar_antropometria(antropometria)]
    if nrs_valido:
        linhas.append("**Triagem NRS-2002:** " + str(nrs_classificacao) + citacao_nrs)
    avaliacao = dados.get("avaliacao_json") or {}
    if isinstance(avaliacao, str):
        try:
            avaliacao = json.loads(avaliacao)
        except (TypeError, ValueError):
            avaliacao = {}
    classe_avaliacao = str(avaliacao.get("classe") or "").strip() if isinstance(avaliacao, dict) else ""
    if "glim" in classe_avaliacao.casefold():
        citacao_glim = _citar_fonte(fontes_usadas, "glim2019") + _citar_fonte(fontes_usadas, "glim2025")
        linhas.append("**Avaliação nutricional:** " + classe_avaliacao + citacao_glim)
    tipo_diabetes = str(dados.get("tipo_diabetes") or "").strip().casefold().replace(" ", "")
    if tipo_diabetes in ("tipo1", "tipo2"):
        linhas.append("**Diabetes mellitus:** " + ("Tipo 1" if tipo_diabetes == "tipo1" else "Tipo 2") + ".")
    metas = dados.get("metas")
    if metas:
        texto_metas = (
            f"Kcal/dia: {formatar_numero_pt(metas['kcal_dia'])} kcal "
            f"({formatar_numero_pt(metas['kcal_kg'], 1)} kcal/kg); "
            f"PTN/dia: {formatar_numero_pt(metas['proteina_g_dia'], 1)} g "
            f"({formatar_numero_pt(metas['proteina_g_kg'], 1)} g/kg)."
        )
        metodo_texto = str(metas.get("metodo") or "") + " " + str(metas.get("descricao_metodo") or "")
        metodo_normalizado = metodo_texto.casefold()
        fonte_metodo = (
            "dri2023" if "dri 2023" in metodo_normalizado or "dri2023" in metodo_normalizado
            else "mifflin1990" if "mifflin" in metodo_normalizado
            else None
        )
        if metas.get("metodo"):
            texto_metas += " Método energético: " + str(metas["metodo"]) + "."
        if fonte_metodo:
            citacao_metodo = _citar_fonte(fontes_usadas, fonte_metodo)
            if citacao_metodo.strip() not in texto_metas:
                texto_metas += citacao_metodo
        if metas.get("descricao_metodo"):
            texto_metas += " " + str(metas["descricao_metodo"])
        linhas.append("**Metas nutricionais:** " + texto_metas)

    meta_hidrica = dados.get("meta_hidrica") or {}
    if isinstance(meta_hidrica, str):
        try:
            meta_hidrica = json.loads(meta_hidrica or "{}")
        except (TypeError, ValueError):
            meta_hidrica = {}
    if not isinstance(meta_hidrica, dict):
        meta_hidrica = {}
    volume_hidrico = dados.get("meta_hidrica_ml_dia")
    if volume_hidrico in (None, ""):
        volume_hidrico = meta_hidrica.get("meta_ml_dia")
    if volume_hidrico in (None, "") and isinstance(metas, dict):
        volume_hidrico = metas.get("hidrica_ml_dia")
    if volume_hidrico not in (None, ""):
        volume_hidrico = _numero(volume_hidrico, "Meta hídrica", minimo=0.000001)
        texto_hidrico = f"{formatar_numero_pt(volume_hidrico)} mL/dia"
        fator_hidrico = meta_hidrica.get("fator_ml_kg")
        peso_hidrico = meta_hidrica.get("peso_considerado_kg") or antropometria.get("peso_kg")
        if fator_hidrico not in (None, "") and peso_hidrico not in (None, ""):
            texto_hidrico += (
                f" ({formatar_numero_pt(fator_hidrico, 1)} mL/kg/dia × "
                f"{formatar_numero_pt(peso_hidrico, 1)} kg de peso nutricional corrigido)"
            )
        elif meta_hidrica.get("metodo"):
            texto_hidrico += " (" + str(meta_hidrica["metodo"]) + ")"
        referencia_hidrica = str(meta_hidrica.get("referencia") or "").strip()
        metodo_hidrico = str(meta_hidrica.get("metodo") or "")
        eh_referencia_ebserh = (
            "HU-UFGD/EBSERH" in referencia_hidrica
            and "PRT.EMTN.001" in referencia_hidrica
            and "mL/kg/dia" in metodo_hidrico
        )
        if eh_referencia_ebserh:
            texto_hidrico += _citar_referencia_adicional(
                fontes_usadas, referencia_hidrica,
                referencias_adicionais,
            )
        linhas.append("**Meta hídrica:** " + texto_hidrico + ".")
        if referencia_hidrica and not eh_referencia_ebserh:
            linhas.append("**Referência da meta hídrica:** " + referencia_hidrica)

    caracteristicas_nutricionais = dados.get("caracteristicas_nutricionais") or []
    renal = dados.get("avaliacao_renal") or {}
    if caracteristicas_nutricionais:
        blocos_recomendacoes = []
        for item in caracteristicas_nutricionais:
            sigla = str(item.get("sigla") or "").strip()
            nome = str(item.get("nome") or "").strip()
            if not sigla and not nome:
                continue
            # A DRC é detalhada uma única vez no bloco renal (estágio, TFGe, albuminúria e diálise).
            if sigla.upper() == "DRC" and renal:
                continue
            titulo = f"{sigla} — {nome}".strip(" —")
            faixa_etaria = item.get("faixa_etaria")
            if faixa_etaria:
                titulo += f" ({faixa_etaria})"
            partes_recomendacao = [titulo + ":"]
            valores = item.get("valores") or {}
            if valores:
                partes_recomendacao.append(
                    "Valores de referência: " + "; ".join(
                        f"{rotulo}: {valor}" for rotulo, valor in valores.items()
                    ) + "."
                )
            mensagem = str(item.get("mensagem") or item.get("legenda") or "").strip()
            if mensagem:
                partes_recomendacao.append(mensagem)
            citacao = str(item.get("citacao") or "").strip()
            marcador = _citar_referencia_adicional(
                fontes_usadas, item.get("referencia_abnt"), referencias_adicionais
            )
            if citacao:
                partes_recomendacao.append(f"Fonte: {citacao}{marcador}.")
            elif marcador:
                partes_recomendacao.append(f"Fonte{marcador}.")
            blocos_recomendacoes.append("\n".join(partes_recomendacao))
        if blocos_recomendacoes:
            linhas.append(
                "**Recomendações nutricionais por condição clínica:**\n"
                + "\n\n".join(blocos_recomendacoes)
            )

    if renal:
            partes_renais = [str(renal.get("condicao_renal") or "Condição renal não definida")]
            if renal.get("tfge_ml_min_173") is not None:
                partes_renais.append(
                    f"TFGe: {formatar_numero_pt(renal['tfge_ml_min_173'], 1)} mL/min/1,73 m²"
                    + (f" ({renal['faixa_tfge']})" if renal.get("faixa_tfge") else ""))
            if renal.get("estagio"):
                partes_renais.append(f"estágio G calculado pela TFGe: {renal['estagio']}")
            elif renal.get("estagio_informado"):
                partes_renais.append(
                    f"estágio informado manualmente: {renal['estagio_informado']} "
                    "(pendente de confirmação pela TFGe do laudo)"
                )
            if renal.get("albuminuria_mg_g") is not None:
                albuminuria_txt = formatar_numero_pt(renal["albuminuria_mg_g"], 1)
                categoria = renal.get("categoria_albuminuria")
                partes_renais.append(
                    f"albuminúria: {albuminuria_txt} mg/g" + (f" ({categoria})" if categoria else ""))
            elif renal.get("categoria_albuminuria"):
                partes_renais.append(f"albuminúria: {renal['categoria_albuminuria']}")
            if renal.get("dialise") == "nao":
                modalidade_renal = renal.get("modalidade_tratamento")
                if modalidade_renal == "conservador":
                    partes_renais.append("tratamento conservador, sem diálise")
                elif modalidade_renal in (None, "", "nao_informada"):
                    # A ausência de diálise pode ser registrada sem presumir
                    # tratamento conservador ou qualquer outra modalidade.
                    partes_renais.append("sem terapia dialítica registrada")
                    partes_renais.append("modalidade de tratamento não informada")
            elif renal.get("dialise") in ("hemodialise", "peritoneal"):
                modalidade = "hemodiálise" if renal["dialise"] == "hemodialise" else "diálise peritoneal"
                detalhe_dialise = modalidade
                if renal.get("frequencia_dialise_semana") is not None:
                    detalhe_dialise += f", {formatar_numero_pt(renal['frequencia_dialise_semana'], 1)} sessões/semana"
                if renal.get("duracao_dialise_horas") is not None:
                    detalhe_dialise += f", {formatar_numero_pt(renal['duracao_dialise_horas'], 1)} h/sessão"
                if renal.get("inicio_dialise"):
                    detalhe_dialise += f", início em {renal['inicio_dialise']}"
                partes_renais.append(detalhe_dialise)
            estabilidade_rotulo = {
                "estavel": "estável", "instavel": "instável",
                "nao_informada": "não informada",
            }.get(renal.get("estabilidade_metabolica"))
            if estabilidade_rotulo:
                partes_renais.append(f"estabilidade metabólica: {estabilidade_rotulo}")
            if renal.get("risco_desnutricao") is True:
                partes_renais.append(
                    "triagem NRS-2002 positiva para risco nutricional; não equivale a diagnóstico de desnutrição"
                )
            elif renal.get("risco_desnutricao") is False:
                partes_renais.append(
                    "NRS-2002 sem positividade nesta triagem; isso não exclui desnutrição"
                )
            if renal.get("indicador_baixa_massa_muscular") is True:
                citacoes_musculo = (
                    _citar_fonte(fontes_usadas, "ewgsop2_2019")
                    + _citar_fonte(fontes_usadas, "anzssfr_2022")
                )
                partes_renais.append(
                    "PP abaixo do limiar de triagem em pessoa idosa: possível baixa massa muscular; "
                    "não confirma sarcopenia. Complementar com força e confirmação de massa muscular"
                    + citacoes_musculo
                )
            elif renal.get("indicador_baixa_massa_muscular") is False:
                partes_renais.append(
                    "PP não abaixo do limiar de triagem para idosos; isso não exclui sarcopenia"
                )
            for chave, rotulo in (
                ("catabolismo", "catabolismo"),
                ("risco_desnutricao", "risco de desnutrição"),
                ("fragilidade_sarcopenia", "fragilidade/sarcopenia"),
            ):
                # Exibir somente avaliações explicitamente registradas; nenhum dado ausente
                # é convertido em "não" ou em diagnóstico automático.
                valor = renal.get(chave)
                if valor is True:
                    partes_renais.append(f"{rotulo}: sim")
                elif valor is False:
                    partes_renais.append(f"{rotulo}: não")
            if renal.get("catabolismo") is None:
                partes_renais.append(
                    "catabolismo: não inferido por antropometria isolada; avaliar condição clínica e inflamação"
                )
            linhas.append("**Avaliação renal:** " + "; ".join(partes_renais) + ".")
            recomendacao_renal = renal.get("recomendacao_proteica") or {}
            if recomendacao_renal.get("texto"):
                texto_recomendacao = recomendacao_renal["texto"]
                if recomendacao_renal.get("status") == "referencia":
                    chave_ref = (
                        "kdigo2024" if renal.get("referencia") == "KDIGO 2024"
                        else "kdoqi2020" if renal.get("referencia") == "KDOQI 2020"
                        else None
                    )
                    if chave_ref:
                        texto_recomendacao += _citar_fonte(fontes_usadas, chave_ref)
                if recomendacao_renal.get("g_kg_dia") is not None:
                    texto_recomendacao += f" Referência: {recomendacao_renal['g_kg_dia']} g/kg/dia"
                    if recomendacao_renal.get("g_dia") is not None:
                        gdia = recomendacao_renal["g_dia"]
                        gdia_txt = formatar_numero_pt(gdia, 1) if isinstance(gdia, (int, float)) else str(gdia)
                        texto_recomendacao += f" ({gdia_txt} g/dia)"
                    texto_recomendacao += "."
                linhas.append("**Referência proteica renal (não substitui a meta prescrita):** " + texto_recomendacao)
            if renal.get("avisos"):
                linhas.append("**Observações renais:** " + " ".join(renal["avisos"]))
            exames = renal.get("exames_apoio") or {}
            exames_txt = []
            for chave, rotulo, unidade in (("creatinina", "creatinina", "mg/dL"),
                                           ("ureia", "ureia", "mg/dL"),
                                           ("albumina_serica", "albumina sérica", "g/dL")):
                if exames.get(chave) not in (None, ""):
                    exames_txt.append(f"{rotulo}: {exames[chave]} {unidade}")
            if exames_txt:
                linhas.append("**Exames renais de apoio:** " + "; ".join(exames_txt) + ".")

    via = str(dados.get("via") or "").strip().casefold()
    enteral = via == "enteral"
    oferta = dados.get("oferta")
    if enteral and metas and oferta and oferta.get("kcal_dia") is not None and oferta.get("proteina_g_dia") is not None:
        adeq = calcular_adequacao(oferta["kcal_dia"], oferta["proteina_g_dia"],
                                  metas["kcal_dia"], metas["proteina_g_dia"])
        linhas.append("**Adequação da meta:** " +
            f"Kcal/dia: {formatar_numero_pt(adeq['kcal_dia'])} kcal ({formatar_numero_pt(adeq['adequacao_kcal_pct'], 1)}% de adequação); " +
            f"PTN/dia: {formatar_numero_pt(adeq['proteina_g_dia'], 1)} g ({formatar_numero_pt(adeq['adequacao_proteina_pct'], 1)}% de adequação).")
    administracao_real = dados.get("administracao_real") or {}
    if enteral and administracao_real:
        volume_real = administracao_real.get("volume_administrado_ml")
        pendentes = administracao_real.get("administracoes_pendentes") or []
        dieta_real = dados.get("dieta_enteral") or {}
        if volume_real is not None and metas and dieta_real.get("kcal_100") is not None and dieta_real.get("ptn_100") is not None:
            kcal_real = float(volume_real) * float(dieta_real["kcal_100"]) / 100
            ptn_real = float(volume_real) * float(dieta_real["ptn_100"]) / 100
            adeq_real = calcular_adequacao(kcal_real, ptn_real, metas["kcal_dia"], metas["proteina_g_dia"])
            linhas.append(
                "**Administração enteral real registrada:** "
                f"{formatar_numero_pt(volume_real)} mL administrados; "
                f"{formatar_numero_pt(kcal_real, 1)} kcal e {formatar_numero_pt(ptn_real, 1)} g de PTN; "
                f"adequação real: {formatar_numero_pt(adeq_real['adequacao_kcal_pct'], 1)}% kcal e "
                f"{formatar_numero_pt(adeq_real['adequacao_proteina_pct'], 1)}% PTN."
            )
        elif volume_real is not None:
            linhas.append(
                f"**Administração enteral real registrada:** {formatar_numero_pt(volume_real)} mL; "
                "energia/proteína reais não calculáveis por ausência de composição completa da fórmula."
            )
        if pendentes:
            linhas.append(
                f"**Administração enteral pendente de conferência:** {len(pendentes)} evento(s) sem volume final "
                "ou atravessando a meia-noite."
            )

    if dados.get("dva") is True:
        linhas.append("**DVA (Drogas vasoativas):** Sim.")
    linhas.append(f"**Via de alimentação:** {'Enteral' if enteral else 'Oral' if via == 'oral' else dados.get('via') or 'não informada'}.")
    if enteral:
        tne, selecionados = classificar_tne(dados.get("tne_motivos") or [])
        linhas.append(f"**TNE:** {tne}" + (f" ({' e '.join(selecionados)})." if selecionados else "."))
        dieta = dados.get("dieta_enteral") or {}
        if dieta.get("nome") and dieta.get("volume_por_etapa_ml") is not None and dieta.get("etapas") is not None:
            volume_etapa = _numero(dieta["volume_por_etapa_ml"], "Volume por etapa")
            etapas = int(_numero(dieta["etapas"], "Etapas", minimo=1))
            volume_total = volume_etapa * etapas
            linhas.append("**Dieta enteral registrada:** " +
                f"{dieta['nome']} — {formatar_numero_pt(volume_etapa, 1)} mL/etapa × {etapas} etapas, " +
                f"totalizando {formatar_numero_pt(volume_total)} mL/dia.")
        progressao = dados.get("progressao_enteral") or {}
        bomba = dados.get("bomba") or {}
        if progressao.get("autorizada") and progressao.get("plano", {}).get("ativa"):
            atual = _numero(progressao["volume_atual_ml"], "Volume atual")
            meta = _numero(progressao["volume_meta_ml"], "Volume-meta")
            incremento_registrado = (
                progressao.get("incremento_diario_ml")
                if progressao.get("incremento_diario_informado") else None
            )
            incremento_txt = (
                f"Incremento previsto registrado: {_fmt_numero_evolucao(incremento_registrado)} mL/dia; "
                if incremento_registrado not in (None, "") else ""
            )
            prazo = progressao["plano"].get("dias_estimados")
            detalhe = f" Previsão matemática: {prazo} dia(s)." if prazo is not None else ""
            linhas.append("**Planejamento de progressão enteral registrado:** " +
                f"Oferta de referência: {formatar_numero_pt(atual)} mL/dia; " +
                incremento_txt +
                f"volume-meta definido: {formatar_numero_pt(meta)} mL/dia.{detalhe} "
                "Este planejamento não confirma que os volumes foram administrados ou que a progressão foi executada.")
        administracao = dados.get("administracao_enteral") or {}
        if administracao:
            if administracao.get("usa_bomba"):
                taxa_txt = f"velocidade da bomba: {formatar_numero_pt(administracao['velocidade_bomba_ml_h'], 1)} mL/h"
            else:
                taxa_txt = (f"gotejamento estimado: {formatar_numero_pt(administracao['gotejamento_gotas_min'], 1)} gotas/min "
                            f"(equipo de {formatar_numero_pt(administracao['fator_gotas_ml'], 1)} gotas/mL)")
            volume_atual = administracao.get("volume_etapas_atual_ml")
            diferenca_volume = (administracao["volume_total_ml"] - volume_atual
                                if volume_atual is not None else None)
            contexto_volume = ""
            if diferenca_volume is not None and abs(diferenca_volume) > 0.1:
                contexto_volume = (
                    f" Oferta atualmente cadastrada: {formatar_numero_pt(volume_atual)} mL/dia; "
                    f"diferença até o volume-meta: {formatar_numero_pt(diferenca_volume)} mL/dia."
                )
            linhas.append("**Administração da dieta fechada — planejamento do volume-meta:** " +
                f"{formatar_numero_pt(administracao['volume_total_ml'])} mL em {formatar_numero_pt(administracao['duracao_horas'], 1)} h; " +
                f"{taxa_txt}; {formatar_numero_pt(administracao['energia_total_kcal'])} kcal no período " +
                f"({formatar_numero_pt(administracao['energia_kcal_h'], 1)} kcal/h)." +
                contexto_volume +
                " Estimativa matemática para o volume-meta; não altera a prescrição atual. Validar volume, velocidade e tolerância clinicamente.")
        if bomba.get("usa_bomba") and not administracao and oferta and oferta.get("volume_total_ml") is not None and oferta.get("volume_meta_ml") is not None:
            aviso = aviso_bomba(oferta["volume_total_ml"], oferta["volume_meta_ml"], True,
                                bomba.get("taxa_estimativa_ml_h", 10))
            if aviso:
                linhas.append("**Estimativa de bomba:** " + aviso["texto"])
    elif via == "oral":
        tno = dados.get("tno")
        if tno:
            if tno not in TNO_PERCENTUAIS:
                raise ValueError("Classificação TNO inválida.")
            linhas.append(f"**TNO:** {tno} ({TNO_PERCENTUAIS[tno]}% de consumo estimado).")
        porcao = dados.get("porcao_oral_ml")
        if dados.get("porcao_oral_autorizada") and porcao not in (None, ""):
            linhas.append(f"**Porção oral autorizada pelo nutricionista:** {formatar_numero_pt(_numero(porcao, 'Porção oral'))} mL.")
    if via == "oral" and dados.get("dieta_oral"):
        dieta = dados["dieta_oral"]
        consistencia = dieta.get("consistencia")
        if consistencia == "Líq/Past":
            consistencia = "Líquida pastosa"
        itens = [consistencia] if consistencia else []
        caracteristicas = [str(x) for x in dieta.get("caracteristicas", []) if x]
        # Com o catálogo novo, as características já aparecem na seção própria com
        # legenda e referência; não repetir as mesmas siglas na linha da dieta oral.
        if dados.get("caracteristicas_nutricionais"):
            caracteristicas = []
        if itens or caracteristicas:
            if len(caracteristicas) > 1:
                caracteristicas_txt = ", ".join(caracteristicas[:-1]) + " e " + caracteristicas[-1]
            else:
                caracteristicas_txt = ", ".join(caracteristicas)
            complemento = "p. " + caracteristicas_txt if caracteristicas_txt else ""
            linhas.append("**Dieta oral ofertada:** " + ", ".join(itens + ([complemento] if complemento else [])) + ".")
    if dados.get("suplementacao"):
        itens = []
        for s in dados["suplementacao"]:
            qtd = _numero(s.get("quantidade"), "Quantidade", minimo=0.000001)
            etapas = int(_numero(s.get("etapas"), "Etapas", minimo=1))
            itens.append(f"{s['nome']} — {formatar_numero_pt(qtd, 1)} {s['unidade']}/etapa × {etapas} etapas")
        linhas.append("**Suplementação:** " + " + ".join(itens) + ".")
    if dados.get("observacoes"):
        observacoes = _pontuar_texto_evolucao(dados["observacoes"])
        if observacoes:
            linhas.append("**Observações:** " + observacoes)
    if dados.get("conduta"):
        conduta = _pontuar_texto_evolucao(dados["conduta"])
        if conduta:
            linhas.append("**Conduta:** " + conduta)
    if dados.get("alergias_intolerancias"):
        alergias = _pontuar_texto_evolucao(dados["alergias_intolerancias"])
        if alergias:
            linhas.append("**Alergias e intolerâncias:** " + alergias)
    if dados.get("estagiarios"):
        nomes = dados["estagiarios"] if isinstance(dados["estagiarios"], (list, tuple)) else [dados["estagiarios"]]
        linhas.append("**Estagiário:** " + ", ".join(str(x) for x in nomes) + ".")
    if dados.get("nutricionistas"):
        nomes = dados["nutricionistas"] if isinstance(dados["nutricionistas"], (list, tuple)) else [dados["nutricionistas"]]
        linhas.append("**Nutricionista responsável:** " + "; ".join(str(x) for x in nomes) + ".")
    if dados.get("copeiras"):
        nomes = dados["copeiras"] if isinstance(dados["copeiras"], (list, tuple)) else [dados["copeiras"]]
        linhas.append("**Equipe de copa:** " + "; ".join(str(x) for x in nomes) + ".")
    texto_final = "\n\n".join(linhas)
    if incluir_referencias and fontes_usadas:
        texto_final += _formatar_referencias(
            fontes_usadas, referencias_adicionais
        )
    return texto_final



HIERARQUIA_CONSISTENCIA_ORAL = {
    "Livre": 0,
    "Branda": 1,
    "Pastosa": 2,
    "Líq/Past": 3,
    "Líquida": 4,
}


def _comparar_dieta_oral_com_dia_anterior(registro, anterior, data_iso):
    if not isinstance(anterior, dict):
        return None
    id_atual = str(registro.get("id_paciente") or "").strip()
    id_anterior = str(anterior.get("id_paciente") or "").strip()
    if not id_atual or id_atual != id_anterior:
        return None
    try:
        data_atual = date.fromisoformat(str(data_iso or registro.get("data"))[:10])
        data_anterior = date.fromisoformat(str(anterior.get("data"))[:10])
    except (TypeError, ValueError):
        return None
    if data_anterior != data_atual - timedelta(days=1):
        return None

    via_atual = str(registro.get("via") or "").casefold()
    via_anterior = str(anterior.get("via") or "").casefold()
    oral_atual = "oral" in via_atual
    oral_anterior = "oral" in via_anterior
    atual = str(registro.get("consistencia") or "").strip()
    anterior_consistencia = str(anterior.get("consistencia") or "").strip()
    nomes = {"Líq/Past": "Líquida pastosa"}
    atual_txt = nomes.get(atual, atual)
    anterior_txt = nomes.get(anterior_consistencia, anterior_consistencia)

    if oral_anterior and not oral_atual:
        if "enteral" in via_atual:
            return "Comparação com o dia anterior: dieta oral suspensa no registro atual; via enteral registrada."
        if "zero" in via_atual:
            return "Comparação com o dia anterior: dieta oral suspensa no registro atual; zero dieta registrada."
        return "Comparação com o dia anterior: a dieta oral deixou de constar no registro atual."
    if oral_atual and not oral_anterior:
        if atual_txt:
            return f"Comparação com o dia anterior: retorno à via oral registrado; consistência atual: {atual_txt}."
        return "Comparação com o dia anterior: retorno à via oral registrado."
    if not (oral_atual and oral_anterior) or not atual_txt or not anterior_txt:
        return None
    if atual_txt.casefold() == anterior_txt.casefold():
        return f"Dieta oral mantida em relação ao dia anterior: {atual_txt}."
    hierarquia = {
        "líquida": 0, "líquida pastosa": 1, "pastosa": 2,
        "branda": 3, "livre": 4,
    }
    chave_atual = atual_txt.casefold()
    chave_anterior = anterior_txt.casefold()
    if chave_atual in hierarquia and chave_anterior in hierarquia:
        if hierarquia[chave_atual] > hierarquia[chave_anterior]:
            classificacao = "evolução da consistência"
        else:
            classificacao = "regressão da consistência"
        return f"Dieta oral: {anterior_txt} → {atual_txt} ({classificacao})."
    return f"Dieta oral alterada de {anterior_txt} para {atual_txt}; direção não classificada."


HIERARQUIA_CONSISTENCIA_ORAL = {
    "Livre": 0,
    "Branda": 1,
    "Pastosa": 2,
    "Líq/Past": 3,
    "Líquida": 4,
}

def comparar_dieta_oral(registro_atual, registro_anterior):
    """Compara a via/consistência oral do mesmo paciente em dias consecutivos.

    A ordem é explícita e baseada nas opções de consistência do mapa. Quando
    uma combinação não estiver cadastrada, descreve a mudança sem classificar
    sua direção.
    """
    atual = dict(registro_atual or {})
    anterior = dict(registro_anterior or {})
    via_atual = str(atual.get("via") or "").strip().casefold()
    via_anterior = str(anterior.get("via") or "").strip().casefold()
    consistencia_atual = str(atual.get("consistencia") or "").strip()
    consistencia_anterior = str(anterior.get("consistencia") or "").strip()

    if via_anterior == "oral" and via_atual in ("enteral", "zero"):
        destino = "dieta enteral" if via_atual == "enteral" else "zero dieta"
        return f"Dieta oral suspensa; mudança registrada para {destino}."
    if via_atual == "oral" and via_anterior and via_anterior != "oral":
        atual_txt = consistencia_atual or "não informada"
        return f"Retorno à via oral; consistência atual: {atual_txt}."
    if via_atual != "oral" or via_anterior != "oral":
        return None
    if not consistencia_atual or not consistencia_anterior:
        return None
    if consistencia_atual == consistencia_anterior:
        return f"Dieta oral mantida: {consistencia_atual}."
    anterior_nivel = HIERARQUIA_CONSISTENCIA_ORAL.get(consistencia_anterior)
    atual_nivel = HIERARQUIA_CONSISTENCIA_ORAL.get(consistencia_atual)
    if anterior_nivel is None or atual_nivel is None:
        return (
            f"Dieta oral: {consistencia_anterior} → {consistencia_atual} "
            "(mudança de consistência; direção não classificada)."
        )
    if atual_nivel < anterior_nivel:
        classificacao = "evolução da consistência"
    elif atual_nivel > anterior_nivel:
        classificacao = "regressão da consistência"
    else:
        classificacao = "manutenção da consistência"
    return f"Dieta oral: {consistencia_anterior} → {consistencia_atual} ({classificacao})."

def comparar_volume_enteral_real(administracao_atual, administracao_anterior,
                                  id_formula_atual, id_formula_anterior):
    """Compara somente volumes realmente administrados, completos e da mesma fórmula."""
    atual = dict(administracao_atual or {})
    anterior = dict(administracao_anterior or {})
    if not atual or not anterior:
        return None
    if id_formula_atual in (None, "") or id_formula_anterior in (None, ""):
        return None
    if str(id_formula_atual) != str(id_formula_anterior):
        return "Houve alteração da fórmula enteral; os volumes administrados não são comparáveis."
    if not atual.get("volume_calculavel") or not anterior.get("volume_calculavel"):
        return None
    try:
        volume_anterior = float(anterior.get("volume_administrado_ml"))
        volume_atual = float(atual.get("volume_administrado_ml"))
    except (TypeError, ValueError):
        return None
    if not all(isfinite(x) and x > 0 for x in (volume_anterior, volume_atual)):
        return None
    if volume_atual > volume_anterior:
        classificacao = "progressão da dieta enteral"
    elif volume_atual < volume_anterior:
        classificacao = "regressão da dieta enteral"
    else:
        classificacao = "manutenção do volume administrado"
    return (
        f"Volume efetivamente administrado na mesma fórmula: "
        f"{formatar_numero_pt(volume_anterior)} mL no dia anterior e "
        f"{formatar_numero_pt(volume_atual)} mL no dia atual "
        f"({classificacao})."
    )

def gerar_evolucao_mapa(registro, *, data_iso=None, leito_codigo=None, peso_corrigido=None,
                        imc_class=None, metodo_energetico=None, descricao_metodo=None,
                        condicoes_nomes=None, caracteristicas_recomendacoes=None,
                        historico_anterior=None, registro_anterior=None,
                        administracao_real=None, administracao_anterior_real=None,
                        criterio_idoso=None, tne_motivos=None):
    """Monta resumo automático do registro do Mapa para revisão/cópia no prontuário.

    Não infere diagnóstico, DVA, administração real ou conduta clínica que não
    estejam registrados. O texto gerado deve ser revisado pelo nutricionista.
    """
    r = dict(registro or {})

    def carregar_json(chave):
        valor = r.get(chave)
        if isinstance(valor, dict):
            return valor
        try:
            return json.loads(valor or "{}") if isinstance(valor, str) else {}
        except (TypeError, ValueError):
            return {}

    antropometria_nao_realizada = bool(r.get("antropometria_nao_realizada"))
    peso_original = r.get("peso_kg")
    peso = (
        None if antropometria_nao_realizada
        else peso_corrigido if peso_corrigido not in (None, "") else peso_original
    )
    altura_cm = None if antropometria_nao_realizada else r.get("altura_cm")
    antropometria = {
        "data": datetime.strptime(str(data_iso or r.get("data") or date.today().isoformat())[:10],
                                  "%Y-%m-%d").strftime("%d/%m/%Y"),
        "idade_anos": r.get("idade_anos"),
        "idade_meses": r.get("idade_meses"),
        "peso_kg": peso,
        "peso_origem": r.get("peso_origem"),
        "peso_corrigido": (
            peso is not None and peso_original is not None
            and abs(float(peso) - float(peso_original)) > 0.01
        ),
        "altura_cm": altura_cm,
        "altura_origem": r.get("altura_origem"),
        "nao_realizada": bool(r.get("antropometria_nao_realizada")),
        "motivo_nao_realizada": r.get("motivo_antropometria_nao_realizada"),
        "aj_cm": r.get("aj_cm"),
        "pp_cm": r.get("pp_cm"),
        "pb_cm": r.get("pb_cm"),
        "imc_class": imc_class or r.get("imc_class") or "",
        "criterio_idoso": criterio_idoso or r.get("criterio_idoso") or "lipschitz",
    }
    metas = None
    linhas_extra = []
    tipo_dieta_legada = str(r.get("tipo_dieta") or "").strip()
    tipos_base_legados = {
        "", "outra", "geral", "geral / livre", "livre", "branda",
        "pastosa", "líq/past", "liq/past", "líquida pastosa",
        "liquida pastosa", "líquida", "liquida", "líquida completa",
        "líquida restrita", "enteral", "mista", "zero", "jejum",
    }
    if tipo_dieta_legada and tipo_dieta_legada.casefold() not in tipos_base_legados:
        linhas_extra.append(
            "Restrição dietética registrada anteriormente: " + tipo_dieta_legada + "."
        )
    fontes_usadas = []
    referencias_adicionais = {}
    classe_imc_atual = str(imc_class or r.get("imc_class") or "").strip()
    if classe_imc_atual and "glim" not in classe_imc_atual.casefold():
        try:
            idade_ref = float(r.get("idade_anos"))
            meses_ref = float(r.get("idade_meses") or 0)
        except (TypeError, ValueError):
            idade_ref = None
            meses_ref = 0
        if idade_ref is not None:
            if idade_ref >= 60:
                criterio_ref = str(criterio_idoso or r.get("criterio_idoso") or "lipschitz").casefold()
                chave_ref_imc = "opas2001" if criterio_ref == "opas" else "lipschitz1994"
            elif idade_ref >= 19:
                chave_ref_imc = "who2000"
            else:
                chave_ref_imc = "who2006" if idade_ref * 12 + meses_ref <= 60 else "who2007"
            _citar_fonte(fontes_usadas, chave_ref_imc)
    kcal = r.get("meta_kcal")
    proteina = r.get("meta_proteina_g")
    kcal_num = _numero(kcal, "Meta energética", minimo=0.000001) if kcal not in (None, "") else None
    ptn_num = _numero(proteina, "Meta proteica", minimo=0.000001) if proteina not in (None, "") else None
    peso_ref = _numero(peso, "Peso considerado nas metas", minimo=0.000001) if peso not in (None, "") else None
    if peso_ref is not None and kcal_num is not None and ptn_num is not None:
        metas = {
            "kcal_dia": kcal_num,
            "kcal_kg": kcal_num / peso_ref,
            "proteina_g_dia": ptn_num,
            "proteina_g_kg": ptn_num / peso_ref,
            "metodo": metodo_energetico or r.get("meta_kcal_metodo") or "Meta manual",
            "descricao_metodo": descricao_metodo or "",
        }
    else:
        if kcal_num is not None:
            linhas_extra.append(
                f"Meta energética prescrita: {formatar_numero_pt(kcal_num)} kcal/dia"
                + (f" ({formatar_numero_pt(kcal_num / peso_ref, 1)} kcal/kg)" if peso_ref else "")
            )
            if metodo_energetico or r.get("meta_kcal_metodo"):
                linhas_extra.append("Método energético: " + str(metodo_energetico or r.get("meta_kcal_metodo")))
            if descricao_metodo:
                linhas_extra.append(str(descricao_metodo))
        if ptn_num is not None:
            linhas_extra.append(
                f"Meta proteica prescrita: {formatar_numero_pt(ptn_num, 1)} g/dia"
                + (f" ({formatar_numero_pt(ptn_num / peso_ref, 1)} g/kg)" if peso_ref else "")
            )

    metodo_texto = str(metodo_energetico or r.get("meta_kcal_metodo") or descricao_metodo or "")
    metodo_casefold = metodo_texto.casefold()
    if "dri 2023" in metodo_casefold or "dri/eer 2023" in metodo_casefold or "dri2023" in metodo_casefold:
        citacao = _citar_fonte(fontes_usadas, "dri2023")
        if metas:
            if citacao.strip() not in str(metas.get("metodo") or ""):
                metas["metodo"] = str(metas.get("metodo") or "DRI 2023 (EER)") + citacao
            if metas.get("descricao_metodo") and citacao.strip() not in str(metas["descricao_metodo"]):
                metas["descricao_metodo"] = str(metas["descricao_metodo"]).rstrip() + citacao
        else:
            linhas_extra = [
                (linha + citacao if (linha.startswith("Método energético:") or "DRI 2023" in linha or "EER" in linha)
                 and citacao.strip() not in linha else linha)
                for linha in linhas_extra
            ]
    elif "mifflin" in metodo_casefold:
        citacao = _citar_fonte(fontes_usadas, "mifflin1990")
        if metas and metas.get("metodo") and citacao.strip() not in str(metas["metodo"]):
            metas["metodo"] = str(metas["metodo"]) + citacao
        elif not metas:
            linhas_extra = [linha + citacao if "mifflin" in linha.casefold() and citacao.strip() not in linha else linha
                            for linha in linhas_extra]
    elif "harris" in metodo_casefold:
        citacao = _citar_fonte(fontes_usadas, "harris1919")
        if metas and metas.get("metodo") and citacao.strip() not in str(metas["metodo"]):
            metas["metodo"] = str(metas["metodo"]) + citacao
        else:
            linhas_extra = [linha + citacao if "harris" in linha.casefold() and citacao.strip() not in linha else linha
                            for linha in linhas_extra]
    elif "cunningham" in metodo_casefold:
        citacao = _citar_fonte(fontes_usadas, "cunningham1980")
        if metas and metas.get("metodo") and citacao.strip() not in str(metas["metodo"]):
            metas["metodo"] = str(metas["metodo"]) + citacao
        else:
            linhas_extra = [linha + citacao if "cunningham" in linha.casefold() and citacao.strip() not in linha else linha
                            for linha in linhas_extra]
    elif "bolso" in metodo_casefold or "kcal/kg" in metodo_casefold:
        citacao = _citar_fonte(fontes_usadas, "espen_hospital2021")
        if metas and metas.get("metodo") and citacao.strip() not in str(metas["metodo"]):
            metas["metodo"] = str(metas["metodo"]) + citacao
        linhas_extra = [
            linha + citacao if ("fórmula de bolso" in linha.casefold() or "calorias por kg" in linha.casefold())
            and citacao.strip() not in linha else linha
            for linha in linhas_extra
        ]
    via = str(r.get("via") or "")
    registro_anterior = registro_anterior or historico_anterior
    comparacao_dieta_oral = _comparar_dieta_oral_com_dia_anterior(
        r, registro_anterior, data_iso or r.get("data")
    )
    if comparacao_dieta_oral:
        linhas_extra.append(comparacao_dieta_oral)

    id_formula_atual = None
    id_formula_anterior = None
    if via.strip().casefold() == "enteral":
        formulas_atuais = [
            item for item in (r.get("suplementos") or [])
            if str(item.get("unidade") or "").strip().casefold() == "ml"
            and item.get("qtd_dia") not in (None, "")
        ]
        if len(formulas_atuais) == 1:
            id_formula_atual = formulas_atuais[0].get("id_suplemento")
    if registro_anterior and str(registro_anterior.get("via") or "").strip().casefold() == "enteral":
        formulas_anteriores = [
            item for item in (registro_anterior.get("suplementos") or [])
            if str(item.get("unidade") or "").strip().casefold() == "ml"
            and item.get("qtd_dia") not in (None, "")
        ]
        if len(formulas_anteriores) == 1:
            id_formula_anterior = formulas_anteriores[0].get("id_suplemento")
    comparacao_volume = comparar_volume_enteral_real(
        administracao_real, administracao_anterior_real,
        id_formula_atual, id_formula_anterior,
    ) if via.strip().casefold() == "enteral" else None
    if comparacao_volume:
        linhas_extra.append(comparacao_volume)
    data_formatada = antropometria["data"]
    caracteristicas = [str(x) for x in (condicoes_nomes or []) if x]
    caracteristicas_mapa = (
        ("dm", "Diabetes mellitus"), ("has", "Hipertensão arterial"),
        ("laxativa", "Dieta laxativa"), ("constipante", "Dieta constipante"),
        ("drc", "Doença renal crônica"), ("itu", "Infecção do trato urinário"),
    )
    if caracteristicas_recomendacoes is None:
        for campo, rotulo in caracteristicas_mapa:
            if r.get(campo):
                caracteristicas.append(rotulo)
    else:
        for item in caracteristicas_recomendacoes:
            if item.get("nome"):
                caracteristicas.append(str(item["nome"]))
    dieta_oral = {
        "consistencia": r.get("consistencia"),
    }
    escalas = carregar_json("escalas_visita_json")
    avaliacao = carregar_json("avaliacao_json")
    dados_av = avaliacao.get("dados") or {}
    meta_hidrica = avaliacao.get("meta_hidrica") or {}
    if not isinstance(meta_hidrica, dict):
        meta_hidrica = {}
    achados = []
    identificacao = []
    if r.get("nome_paciente"):
        identificacao.append("Paciente: " + str(r["nome_paciente"]))
    if leito_codigo not in (None, ""):
        identificacao.append("Leito: " + str(leito_codigo))
    identificacao.append("Data: " + data_formatada)
    if caracteristicas and caracteristicas_recomendacoes is None:
        achados.append("Características/restrições: " + ", ".join(dict.fromkeys(caracteristicas)))
    if r.get("condicoes") and not condicoes_nomes:
        achados.append("Outras condições: " + str(r["condicoes"]))
    if dados_av.get("edema"):
        achados.append("Edema: " + str(dados_av["edema"]))
    if dados_av.get("ascite"):
        achados.append("Ascite: " + str(dados_av["ascite"]))
    amputacoes = dados_av.get("amputacoes") or {}
    amputacoes_ativas = [f"{k}: {v}" for k, v in amputacoes.items() if str(v) not in ("0", "", "None")]
    if amputacoes_ativas:
        achados.append("Amputação (quantidade por nível): " + "; ".join(amputacoes_ativas))
    if r.get("fi_estado") == "P":
        achados.append(
            "Função intestinal: presente"
            + (f", {formatar_numero_pt(r.get('fi_freq'))}x/dia" if r.get("fi_freq") not in (None, "") else "")
        )
    elif r.get("fi_estado") == "A":
        achados.append(
            "Função intestinal: ausente"
            + (f" há {r.get('fi_dias_ausente')} dia(s)" if r.get("fi_dias_ausente") not in (None, "") else "")
        )
    if r.get("obs_sim"):
        achados.append("Preferências: " + str(r["obs_sim"]).strip())
    if r.get("obs_nao"):
        achados.append("Aversões: " + str(r["obs_nao"]).strip())
    if r.get("alergias_intolerancias"):
        achados.append("Alergias e intolerâncias: " + str(r["alergias_intolerancias"]).strip())
    if escalas.get("aceitacao"):
        achados.append("Aceitação alimentar observada: " + str(escalas["aceitacao"]))
    if escalas.get("bristol"):
        achados.append("Escala de Bristol: " + str(escalas["bristol"]))
    if escalas.get("urina"):
        achados.append("Coloração da urina: " + str(escalas["urina"]))

    from suplementos_planejamento import (
        calcular_previsao_metas_enteral, prever_volumes_enteral,
        ml_equivalente_faltante,
    )

    suplementos = []
    suplementos_textos = []
    data_referencia = data_iso or r.get("data") or date.today().isoformat()
    for item in r.get("suplementos") or []:
        nome = str(item.get("nome") or "Suplemento não identificado").strip()
        unidade = str(item.get("unidade") or "unidade").strip().lower()
        preparacoes = item.get("preparacoes") or []
        refeicoes = item.get("refeicoes") or [p.get("refeicao") for p in preparacoes if p.get("refeicao")]
        gramas_por_medida = item.get("gramas_por_medida")
        rotulo_medida = str(item.get("rotulo_medida") or "medida").strip()
        doses = []
        referencias_volume_faltante = []
        for prep in preparacoes:
            dose = _numero(prep.get("dose"), "Dose", minimo=0.000001)
            if unidade == "g" and gramas_por_medida not in (None, ""):
                medida = _numero(gramas_por_medida, "Gramas por medida", minimo=0.000001)
                quantidade_medidas = dose / medida
                medida_txt = formatar_numero_pt(quantidade_medidas, 2).rstrip("0").rstrip(",")
                plural = "medida" if abs(quantidade_medidas - 1) < 0.01 else "medidas"
                dose_txt = f"{medida_txt} {plural} ({formatar_numero_pt(dose, 1)} g)"
            else:
                dose_txt = f"{formatar_numero_pt(dose, 1)} {'g' if unidade == 'g' else 'mL' if unidade == 'ml' else unidade}"
            refeicao = str(prep.get("refeicao") or "").strip()
            rotulo_refeicao = {
                "desjejum": "desjejum", "colacao": "colação", "colação": "colação",
                "almoco": "almoço", "almoço": "almoço", "lanche": "lanche da tarde",
                "jantar": "jantar", "ceia": "ceia",
            }.get(refeicao.casefold(), refeicao.casefold())
            doses.append((dose_txt, rotulo_refeicao))
            if unidade == "g":
                volume_faltante = ml_equivalente_faltante(
                    dose, item.get("dose_ref"), item.get("unidade_dose_ref"),
                    item.get("volume_final_ref_ml"),
                )
                if volume_faltante is not None and volume_faltante > 0:
                    referencias_volume_faltante.append(
                        f"no preparo de {rotulo_refeicao or 'refeição não identificada'}, "
                        f"faltam {formatar_numero_pt(volume_faltante, 1)} mL de volume final "
                        f"equivalente para alcançar a dose técnica de "
                        f"{formatar_numero_pt(_numero(item.get('dose_ref'), 'Dose de referência'), 1)} g"
                    )
        locais = {
            "desjejum": "no desjejum", "colacao": "na colação", "colação": "na colação",
            "almoco": "no almoço", "almoço": "no almoço", "lanche": "no lanche da tarde",
            "lanche da tarde": "no lanche da tarde", "jantar": "no jantar", "ceia": "na ceia",
        }
        preparo = ", batido com frutas" if item.get("batido_fruta") and via.casefold() != "enteral" else ""
        prefixo = "Dieta enteral" if via.casefold() == "enteral" else "Suplemento"
        if doses:
            if len({dose for dose, _ in doses}) == 1:
                lugares = [locais.get(ref.casefold(), f"na {ref}") for _, ref in doses if ref]
                descricao_item = f"{doses[0][0]} de {nome}{preparo}"
                if lugares:
                    descricao_item += ", " + " e ".join(lugares)
            else:
                partes_dose = []
                for dose_txt, ref in doses:
                    local = locais.get(ref.casefold(), f"na {ref}") if ref else ""
                    partes_dose.append(f"{dose_txt} de {nome}{preparo}" + (f", {local}" if local else ""))
                descricao_item = " e ".join(partes_dose)
        else:
            qtd_dia = item.get("qtd_dia")
            if qtd_dia in (None, ""):
                continue
            qtd = _numero(qtd_dia, "Quantidade diária", minimo=0.000001)
            if unidade == "g" and gramas_por_medida not in (None, ""):
                medida = _numero(gramas_por_medida, "Gramas por medida", minimo=0.000001)
                quantidade_medidas = qtd / medida
                plural = "medida" if abs(quantidade_medidas - 1) < 0.01 else "medidas"
                medida_txt = formatar_numero_pt(quantidade_medidas, 2).rstrip("0").rstrip(",")
                dose_resumo = f"{medida_txt} {plural} ({formatar_numero_pt(qtd, 1)} g/dia)"
            else:
                dose_resumo = f"{formatar_numero_pt(qtd, 1)} {'g/dia' if unidade == 'g' else 'mL/dia' if unidade == 'ml' else unidade + '/dia'}"
            descricao_item = f"{dose_resumo} de {nome}{preparo}"
            if refeicoes:
                lugares = [locais.get(str(ref).casefold(), f"na {ref}") for ref in refeicoes]
                descricao_item += ", " + " e ".join(lugares)
        texto_item = f"{prefixo}: {descricao_item}"
        qtd_nutricional = item.get("qtd_dia")
        if qtd_nutricional in (None, "") and preparacoes:
            qtd_nutricional = sum(_numero(p.get("dose"), "Dose", minimo=0) for p in preparacoes)
        try:
            qtd_nutricional = _numero(qtd_nutricional, "Quantidade diária", minimo=0.000001)
        except (TypeError, ValueError):
            qtd_nutricional = None
        kcal_100, ptn_100 = item.get("kcal_100"), item.get("ptn_100")
        if qtd_nutricional is not None and unidade in ("g", "ml"):
            partes_aporte = []
            if kcal_100 not in (None, "") and kcal_num:
                aporte_kcal = _numero(kcal_100, "Energia da ficha") * qtd_nutricional / 100
                partes_aporte.append(f"{formatar_numero_pt(aporte_kcal / kcal_num * 100, 1)}% das necessidades energéticas")
            if ptn_100 not in (None, "") and ptn_num:
                aporte_ptn = _numero(ptn_100, "Proteína da ficha") * qtd_nutricional / 100
                partes_aporte.append(f"{formatar_numero_pt(aporte_ptn / ptn_num * 100, 1)}% das necessidades proteicas")
            if partes_aporte:
                texto_item += ". Fornecendo " + " e ".join(partes_aporte)
        if via.casefold() != "enteral" and qtd_nutricional is not None:
            etapas = max(1, len(preparacoes) or len(refeicoes) or 1)
            suplementos.append({
                "nome": nome,
                "quantidade": qtd_nutricional / etapas,
                "unidade": unidade,
                "etapas": etapas,
            })
        suplementos_textos.append(texto_item + ".")
        if referencias_volume_faltante:
            suplementos_textos.append(
                "Referência técnica de preparo: "
                + "; ".join(referencias_volume_faltante)
                + ". O volume informado corresponde ao volume final equivalente da preparação, "
                  "não a água adicional."
            )

        motivo_regressao = str(item.get("motivo_regressao") or "").strip()
        volume_anterior, volume_atual = item.get("volume_anterior_ml"), item.get("ml_oferta")
        if via.casefold() == "enteral" and motivo_regressao and volume_anterior not in (None, "") and volume_atual not in (None, ""):
            suplementos_textos.append(
                "Houve regressão da dieta enteral ofertada de "
                f"{formatar_numero_pt(_numero(volume_anterior, 'Volume anterior'))} mL para "
                f"{formatar_numero_pt(_numero(volume_atual, 'Volume atual'))} mL "
                f"(redução de {formatar_numero_pt(max(0, _numero(volume_anterior, 'Volume anterior') - _numero(volume_atual, 'Volume atual')))} mL), "
                f"devido ao seguinte motivo: {motivo_regressao}."
            )
        motivo_substituicao = str(item.get("motivo_substituicao") or "").strip()
        suplemento_anterior = str(item.get("suplemento_anterior") or "").strip()
        if via.casefold() == "enteral" and motivo_substituicao and suplemento_anterior:
            suplementos_textos.append(
                f"Foi realizada substituição da dieta enteral {suplemento_anterior} por {nome}, devido ao seguinte motivo: {motivo_substituicao}."
            )

    if via.casefold() == "enteral":
        autorizados = [s for s in (r.get("suplementos") or []) if s.get("progressao_autorizada")]
        if autorizados:
            previsoes = [prever_volumes_enteral(s, data_referencia) for s in autorizados]
            previsoes = [p for p in previsoes if p]
            if previsoes:
                total_atual = sum(p["volume_atual_ml_dia"] for p in previsoes)
                total_amanha = sum(p["volume_amanha_ml_dia"] for p in previsoes)
                total_depois = sum(p["volume_depois_amanha_ml_dia"] for p in previsoes)
                total_faltante = sum(p["faltam_ml_dia"] for p in previsoes)
                suplementos_textos.append(
                    "Previsão de oferta enteral: "
                    f"{formatar_numero_pt(total_amanha)} mL no dia seguinte e "
                    f"{formatar_numero_pt(total_depois)} mL no segundo dia seguinte; "
                    f"faltam {formatar_numero_pt(total_faltante)} mL/dia para atingir os volumes-meta "
                    f"(oferta atual projetada: {formatar_numero_pt(total_atual)} mL/dia)."
                )
            metas_previstas = calcular_previsao_metas_enteral(r.get("suplementos") or [], kcal_num, ptn_num, data_referencia)
            if metas_previstas:
                dias_kcal = metas_previstas.get("dias_kcal")
                dias_proteina = metas_previstas.get("dias_proteina")
                if dias_kcal is not None and dias_proteina is not None and dias_kcal == dias_proteina:
                    dias = dias_kcal
                    plural = "dia" if dias == 1 else "dias"
                    data_meta = metas_previstas["datas"]["dias_kcal"]
                    if dias == 0:
                        texto_previsao = f"As metas energéticas e proteicas já estão adequadas ({data_meta})."
                    else:
                        texto_previsao = f"Previsão de adequação às metas energéticas e proteicas em {dias} {plural} ({data_meta})."
                    suplementos_textos.append(texto_previsao)
                else:
                    partes_previsao = []
                    for chave, rotulo in (("dias_kcal", "energéticas"), ("dias_proteina", "proteicas")):
                        dias = metas_previstas.get(chave)
                        if dias is not None:
                            if dias == 0:
                                partes_previsao.append(f"metas {rotulo} já atingidas ({metas_previstas['datas'][chave]})")
                            else:
                                plural = "dia" if dias == 1 else "dias"
                                partes_previsao.append(f"metas {rotulo} em {dias} {plural} ({metas_previstas['datas'][chave]})")
                    if partes_previsao:
                        suplementos_textos.append("Previsão de adequação: " + " e ".join(partes_previsao) + ".")

    nrs = carregar_json("nrs2002_json")
    if nrs.get("rotulo") or r.get("nrs2002_classificacao"):
        citacao_nrs = _citar_fonte(fontes_usadas, "nrs2002")
        linhas_extra.append(
            "Triagem NRS-2002: " + str(nrs.get("rotulo") or r.get("nrs2002_classificacao")) + citacao_nrs
        )
    indicadores_renais = indicadores_renais_automaticos(r)
    if r.get("drc"):
        if indicadores_renais.get("risco_desnutricao") is not None or nrs.get("grau"):
            _citar_fonte(fontes_usadas, "nrs2002")
        if indicadores_renais.get("indicador_baixa_massa_muscular") is True:
            _citar_fonte(fontes_usadas, "ewgsop2_2019")
            _citar_fonte(fontes_usadas, "anzssfr_2022")
        linhas_extra.extend(indicadores_renais.get("mensagens") or [])
    try:
        idade_anos = float(r.get("idade_anos")) if r.get("idade_anos") not in (None, "") else None
        if idade_anos is not None and (not isfinite(idade_anos) or idade_anos < 0):
            idade_anos = None
    except (TypeError, ValueError):
        idade_anos = None
    pediatria_oms = carregar_json("pediatria_oms_json")
    imc_oms_pediatria = (pediatria_oms.get("resultados") or {}).get("imc_idade") or {}
    imc_oms_pediatria_calculado = imc_oms_pediatria.get("status") in ("calculado", "ok")
    if (not antropometria.get("nao_realizada") and avaliacao.get("classe")
            and not imc_oms_pediatria_calculado):
        classe_avaliacao = str(avaliacao["classe"])
        if "glim" in classe_avaliacao.casefold():
            citacao_glim_2019 = _citar_fonte(fontes_usadas, "glim2019")
            citacao_glim_2025 = _citar_fonte(fontes_usadas, "glim2025")
            citacoes = citacao_glim_2019 + citacao_glim_2025
        else:
            citacoes = ""
            if idade_anos is not None:
                if idade_anos >= 60:
                    chave_imc = "opas2001" if str(criterio_idoso or r.get("criterio_idoso") or "lipschitz").casefold() == "opas" else "lipschitz1994"
                elif idade_anos >= 19:
                    chave_imc = "who2000"
                else:
                    meses = idade_anos * 12 + float(r.get("idade_meses") or 0)
                    chave_imc = "who2006" if meses <= 60 else "who2007"
                citacoes = _citar_fonte(fontes_usadas, chave_imc)
        linhas_extra.append("Avaliação antropométrica: " + classe_avaliacao + citacoes)
    def _tem_resultado_oms(valor):
        if isinstance(valor, dict):
            if str(valor.get("status") or "").casefold() in ("calculado", "ok"):
                return True
            return any(_tem_resultado_oms(v) for v in valor.values())
        if isinstance(valor, list):
            return any(_tem_resultado_oms(v) for v in valor)
        return False
    if not antropometria.get("nao_realizada") and pediatria_oms and _tem_resultado_oms(pediatria_oms):
        idade_meses_total = None
        meses_json = pediatria_oms.get("idade_meses_completos") or pediatria_oms.get("idade_meses")
        if meses_json not in (None, ""):
            try:
                idade_meses_total = int(float(meses_json))
            except (TypeError, ValueError):
                idade_meses_total = None
        if idade_meses_total is None and idade_anos is not None:
            try:
                meses_adicionais = float(r.get("idade_meses") or 0)
                idade_meses_total = int(idade_anos * 12 + max(0, meses_adicionais))
            except (TypeError, ValueError):
                idade_meses_total = None
        referencia_oms = "who2006" if idade_meses_total is not None and idade_meses_total <= 60 else "who2007" if idade_meses_total is not None and idade_meses_total <= 228 else None
        if referencia_oms:
            citacao_oms = _citar_fonte(fontes_usadas, referencia_oms)
            ano_oms = "2006" if referencia_oms == "who2006" else "2007"
            # Mantém apenas a indicação da fonte, sem repetir que a classificação foi calculada.
            linhas_extra.append("Fonte: referência OMS " + ano_oms + citacao_oms + ".")
    if r.get("data_reavaliacao"):
        linhas_extra.append("Próxima reavaliação: " + str(r["data_reavaliacao"]))
    if r.get("meta_fibras_g") not in (None, ""):
        linhas_extra.append("Meta de fibras: " + formatar_numero_pt(r["meta_fibras_g"], 1) + " g/dia")

    texto = "\n".join(identificacao) + "\n\n" + gerar_evolucao({
        "antropometria": antropometria,
        "metas": metas,
        "meta_hidrica": meta_hidrica,
        "meta_hidrica_ml_dia": r.get("meta_hidrica_ml"),
        "caracteristicas_nutricionais": caracteristicas_recomendacoes or [],
        "via": via,
        "tne_motivos": list(tne_motivos if tne_motivos is not None else (carregar_json("evolucao").get("tne_motivos") or [])),
        "tipo_diabetes": r.get("tipo_dm"),
        "modalidade_drc": r.get("modalidade_drc"),
        **({"dva": bool(int(r["dva"]))} if r.get("dva") not in (None, "") else {}),
        "dieta_oral": dieta_oral,
        "suplementacao": suplementos,
        "observacoes": " ".join(_pontuar_texto_evolucao(item) for item in achados) if achados else None,
        "conduta": None,
        "_fontes_usadas": fontes_usadas,
        "_referencias_adicionais": referencias_adicionais,
        "_incluir_referencias": False,
    })
    if suplementos_textos:
        texto += "\n\n" + "\n".join(suplementos_textos)
    if linhas_extra:
        texto += "\n\n" + "\n".join(linhas_extra)
    texto += _formatar_referencias(fontes_usadas, referencias_adicionais)
    return texto.replace("**", "")

def _data_iso(valor):
    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(valor), formato).date()
        except (TypeError, ValueError):
            pass
    return None


def gerar_alertas_mapa(linhas, data_referencia=None):
    """Agrupa evolução enteral, ausência de progressão e oferta abaixo da meta."""
    data_ref = _data_iso(data_referencia) or date.today()
    grupos = {"evoluiram": [], "nao_evoluiram": [], "abaixo_meta": []}
    for linha in linhas or []:
        registro = linha.get("registro") or {}
        if str(registro.get("via") or "").casefold() != "enteral":
            continue
        evo = registro.get("evolucao") or {}
        if evo.get("status_evolucao") != "fechada" and not evo.get("fechada"):
            grupos["nao_evoluiram"].append({
                "id_leito": registro.get("id_leito"), "leito": (linha.get("leito") or {}).get("codigo", ""),
                "nome": registro.get("nome_paciente", ""), "motivo": "evolução ainda não fechada",
                "volume_atual_ml": None, "volume_meta_ml": None,
            })
            continue
        dieta = evo.get("dieta_enteral") or {}
        progressao = evo.get("progressao_enteral") or {}
        etapas = int(dieta.get("etapas") or 1)
        volume_inicial_etapa = dieta.get("volume_por_etapa_ml")
        if volume_inicial_etapa in (None, ""):
            volume_inicial = None
        else:
            volume_inicial = float(volume_inicial_etapa) * etapas
        plan = progressao.get("plano") or {}
        passos = plan.get("passos") or []
        inicio = _data_iso(evo.get("data_evolucao") or registro.get("data")) or data_ref
        dias = max(0, (data_ref - inicio).days)
        anterior = volume_inicial
        atual = volume_inicial
        if progressao.get("autorizada") and passos:
            if dias:
                atual = float(passos[min(dias - 1, len(passos) - 1)]["volume_total_ml"])
                if dias > 1:
                    anterior = float(passos[min(dias - 2, len(passos) - 1)]["volume_total_ml"])
            incremento = max(0.0, atual - (anterior if anterior is not None else atual))
            if incremento > 0:
                grupos["evoluiram"].append({
                    "id_leito": registro.get("id_leito"), "leito": (linha.get("leito") or {}).get("codigo", ""),
                    "nome": registro.get("nome_paciente", ""), "volume_anterior_ml": anterior,
                    "volume_atual_ml": atual, "volume_meta_ml": progressao.get("volume_meta_ml"),
                    "incremento_ml": incremento,
                })
            else:
                if atual is not None and progressao.get("volume_meta_ml") and atual >= float(progressao["volume_meta_ml"]):
                    motivo = "meta atingida"
                elif plan.get("volume_limite_ml") is not None and progressao.get("volume_meta_ml") and float(plan["volume_limite_ml"]) < float(progressao["volume_meta_ml"]):
                    motivo = "volume máximo configurado atingido"
                else:
                    motivo = "sem aumento previsto para a data"
                grupos["nao_evoluiram"].append({
                    "id_leito": registro.get("id_leito"), "leito": (linha.get("leito") or {}).get("codigo", ""),
                    "nome": registro.get("nome_paciente", ""), "motivo": motivo,
                    "volume_atual_ml": atual, "volume_meta_ml": progressao.get("volume_meta_ml"),
                })
        else:
            motivo = progressao.get("motivo") or (
                "aguarda autorização do nutricionista" if progressao.get("solicitada") else "progressão não programada")
            grupos["nao_evoluiram"].append({
                "id_leito": registro.get("id_leito"), "leito": (linha.get("leito") or {}).get("codigo", ""),
                "nome": registro.get("nome_paciente", ""), "motivo": motivo,
                "volume_atual_ml": volume_inicial, "volume_meta_ml": progressao.get("volume_meta_ml"),
            })
        oferta = evo.get("oferta") or {}
        meta = evo.get("metas") or {}
        kcal_100 = dieta.get("kcal_100") or oferta.get("kcal_100ml")
        ptn_100 = dieta.get("ptn_100") or oferta.get("proteina_100ml")
        if atual is None:
            atual = oferta.get("volume_total_ml")
        if atual is not None and kcal_100 not in (None, 0) and meta.get("kcal_dia"):
            kcal_atual = float(atual) * float(kcal_100) / 100
            meta_kcal = float(meta["kcal_dia"])
            adequacao = kcal_atual / meta_kcal * 100
            ptn_atual = float(atual) * float(ptn_100) / 100 if ptn_100 else None
            adequacao_ptn = (ptn_atual / float(meta["proteina_g_dia"]) * 100
                             if ptn_atual is not None and meta.get("proteina_g_dia") else None)
            for grupo in ("evoluiram", "nao_evoluiram"):
                for alerta in grupos[grupo]:
                    if alerta.get("id_leito") == registro.get("id_leito") and alerta.get("nome") == registro.get("nome_paciente"):
                        alerta["adequacao_kcal_pct"] = adequacao
                        alerta["adequacao_proteina_pct"] = adequacao_ptn
            if kcal_atual < meta_kcal:
                deficit = meta_kcal - kcal_atual
                volume_adicional = deficit / (float(kcal_100) / 100)
                grupos["abaixo_meta"].append({
                    "id_leito": registro.get("id_leito"), "leito": (linha.get("leito") or {}).get("codigo", ""),
                    "nome": registro.get("nome_paciente", ""), "kcal_atual": kcal_atual,
                    "meta_kcal": meta_kcal, "adequacao_kcal_pct": adequacao,
                    "deficit_kcal": deficit, "volume_adicional_ml": volume_adicional,
                    "proteina_atual_g": ptn_atual, "meta_proteina_g": meta.get("proteina_g_dia"),
                })
    return grupos
