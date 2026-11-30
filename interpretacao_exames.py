"""Interpretação estruturada de exames laboratoriais.

Os intervalos do laudo informado pelo laboratório têm prioridade sobre o catálogo.
As bandas dos catálogos são classificações educativas e não substituem avaliação clínica.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", texto.lower())


def numero_opcional(valor):
    if valor is None or str(valor).strip() == "":
        return None
    if isinstance(valor, bool):
        raise ValueError("Valor de referência inválido.")
    try:
        numero = float(str(valor).strip().replace(",", "."))
    except (TypeError, ValueError) as exc:
        raise ValueError("Informe um valor numérico válido.") from exc
    return numero


def carregar_catalogo_exame(pasta, id_exame):
    """Carrega metadados e bandas do JSON versionado do exame."""
    pasta = Path(pasta)
    alvo = _normalizar(id_exame)
    if not pasta.is_dir() or not alvo:
        return {}
    for caminho in sorted(pasta.rglob("*.json")):
        if _normalizar(caminho.stem) != alvo:
            continue
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return dados if isinstance(dados, dict) else {}
    return {}


def classificar_resultado(valor, *, ref_min=None, ref_max=None, bandas=None,
                          referencia_personalizada=False):
    """Classifica por intervalo do laudo quando informado; senão usa bandas do catálogo."""
    numero = numero_opcional(valor)
    if numero is None:
        return "Sem resultado"
    minimo = numero_opcional(ref_min)
    maximo = numero_opcional(ref_max)
    if minimo is not None and maximo is not None and minimo > maximo:
        raise ValueError("O limite mínimo não pode ser maior que o máximo.")
    if referencia_personalizada and (minimo is not None or maximo is not None):
        if minimo is not None and numero < minimo:
            return "Baixo"
        if maximo is not None and numero > maximo:
            return "Elevado"
        return "Dentro da referência"
    for banda in bandas or ():
        teto = numero_opcional(banda.get("valor_max"))
        rotulo = (banda.get("rotulo") or banda.get("rotulo_tecnico")
                  or banda.get("classificacao_simplificada") or "Sem classificação")
        if teto is None:
            return str(rotulo)
        if numero <= teto if banda.get("inclusivo", True) else numero < teto:
            return str(rotulo)
    if minimo is not None and numero < minimo:
        return "Baixo"
    if maximo is not None and numero > maximo:
        return "Elevado"
    if minimo is not None or maximo is not None:
        return "Dentro da referência"
    return "Sem referência"


# Faixas e classificações históricas transcritas do protótipo enviado.
# São exibidas como referência histórica, não como intervalo universal nem como substituto do laudo.
REFERENCIAS_HISTORICAS_PROTOTIPO = {
    "EXM-GLICEMIA-DE-JEJUM": "Normal < 100 mg/dL | Pré-diabetes: 100–125 | Diabetes ≥ 126; o protótipo também sinalizava baixo < 70.",
    "EXM-HBA1C": "Normal < 5,7% | Pré-diabetes: 5,7–6,4% | Diabetes ≥ 6,5%.",
    "EXM-HOMA-IR": "Normal < 2,7 (ponto de corte do protótipo).",
    "EXM-TOTG-2H": "Normal < 140 mg/dL | Intolerância: 140–199 | Diabetes ≥ 200.",
    "EXM-FRUTOSAMINA": "Referência: 170–285 µmol/L; abaixo = baixo, acima = elevado.",
    "EXM-COLESTEROL-TOTAL": "Desejável < 190 mg/dL.",
    "EXM-LDL-COLESTEROL": "Meta variável conforme risco cardiovascular (protótipo: alvo < 40 a < 115 mg/dL).",
    "EXM-HDL-COLESTEROL": "Baixo < 40 mg/dL | Limítrofe 40–59 | Ótimo ≥ 60.",
    "EXM-TRIGLICERIDEOS": "Normal em jejum < 150 mg/dL.",
    "EXM-NAO-HDL-C": "Meta: cerca de 30 mg/dL acima da meta de LDL (conforme risco).",
    "EXM-APOLIPOPROTEINA-B": "Alvo < 100 mg/dL, dependente do risco cardiovascular.",
    "EXM-TSH": "Faixa usual 0,3–4,2 µUI/mL | faixa ideal citada no protótipo: 1,0–3,0.",
    "EXM-T4-LIVRE": "Faixa usual 0,7–1,9 ng/dL | faixa ideal citada: 1,2–1,4.",
    "EXM-T3-TOTAL-LIVRE": "T3 total: 80–180 ng/dL.",
    "EXM-ANTI-TPO": "Negativo/ideal < 35 UI/mL.",
    "EXM-HEMOGLOBINA": "Mulheres > 12 g/dL | Homens > 13 g/dL; limites superiores citados: 15,5 e 17,5.",
    "EXM-VCM": "82–98 fL.",
    "EXM-RDW": "11–14%.",
    "EXM-HCM": "26–34 pg.",
    "EXM-ALT-TGP": "Homens < 41 U/L | Mulheres < 31 U/L.",
    "EXM-AST-TGO": "Homens < 38 U/L | Mulheres < 32 U/L.",
    "EXM-BILIRRUBINA": "0,2–1,2 mg/dL.",
    "EXM-UREIA": "20–40 mg/dL.",
    "EXM-CREATININA-SERICA": "0,6–1,3 mg/dL.",
    "EXM-CISTATINA-C": "0,5–1,0 mg/L em adultos.",
}


def referencia_historica_prototipo(id_exame):
    alvo = _normalizar(id_exame)
    for codigo, texto in REFERENCIAS_HISTORICAS_PROTOTIPO.items():
        if _normalizar(codigo) == alvo:
            return texto
    return ""


# Regras de recomendações específicas recuperadas do NutriLab Pro enviado pelo usuário.
# São sugestões de investigação para revisão profissional, nunca pedidos automáticos.
RECOMENDACOES_LEGADO = {
    "glicemia_jejum": {
        "nome": "Glicemia de Jejum",
        "status": {"Elevado": ("Glicemia elevada — pré-diabetes ou diabetes estabelecido.", ["Hemoglobina Glicada (HbA1c)", "TOTG 75g (2h)", "HOMA-IR", "Insulina de Jejum", "Perfil Lipídico Completo", "Microalbuminúria"]),
                   "Limítrofe": ("Zona de pré-diabetes. Investigar resistência insulínica.", ["HbA1c", "TOTG 75g (2h)", "HOMA-IR", "Insulina de Jejum"]),
                   "Baixo": ("Hipoglicemia de jejum. Investigar causas hormonais.", ["Insulina de Jejum", "Peptídeo C", "Cortisol"]) }},
    "hba1c": {"nome": "Hemoglobina Glicada (HbA1c)", "status": {
        "Elevado": ("Controle glicêmico acima do ponto de corte do catálogo; correlacionar com o contexto clínico.", ["Glicemia de Jejum", "TOTG (2h)", "HOMA-IR", "Microalbuminúria", "Creatinina Sérica", "Perfil Lipídico"]),
        "Limítrofe": ("HbA1c em zona de pré-diabetes.", ["Glicemia de Jejum", "TOTG 75g (2h)", "HOMA-IR", "Frutosamina"])}},
    "homa_ir": {"nome": "HOMA-IR", "status": {"Elevado": ("Possível resistência insulínica; investigar síndrome metabólica e SOP quando houver suspeita clínica.", ["Insulina de Jejum", "Glicemia de Jejum", "HbA1c", "Perfil Lipídico Completo", "TSH"])}},
    "totg": {"nome": "TOTG (2h)", "status": {"Elevado": ("Resultado acima do ponto de corte; confirmar interpretação conforme protocolo e contexto.", ["HbA1c", "Glicemia de Jejum", "HOMA-IR", "Insulina de Jejum"]),
        "Limítrofe": ("Tolerância diminuída à glicose.", ["HbA1c", "HOMA-IR", "Glicemia de Jejum"])}},
    "frutosamina": {"nome": "Frutosamina", "status": {"Elevado": ("Hiperglicemia recente; correlacionar com albumina e controle glicêmico.", ["Glicemia de Jejum", "HbA1c"]),
        "Baixo": ("Possível alteração de proteínas séricas; avaliar estado nutricional e contexto hepático.", ["Albumina Sérica", "Proteínas Totais e Frações"])}},
    "ct": {"nome": "Colesterol Total", "status": {"Elevado": ("Colesterol total acima do desejável; estratificar risco cardiovascular.", ["LDL-c", "HDL-c", "Triglicerídeos", "Não-HDL-c", "Apolipoproteína B", "TSH", "Glicemia de Jejum"])}},
    "ldl": {"nome": "LDL-c", "status": {"Elevado": ("LDL elevado; interpretar conforme meta individual e risco cardiovascular.", ["Apolipoproteína B (ApoB)", "Não-HDL-c", "Lipoproteína(a) – Lp(a)", "Triglicerídeos", "TSH", "Glicemia de Jejum"]),
        "Limítrofe": ("LDL limítrofe; avaliar risco cardiovascular global.", ["ApoB", "Não-HDL-c", "Lp(a)", "Glicemia de Jejum", "TSH"])}},
    "hdl": {"nome": "HDL-c", "status": {"Baixo": ("HDL baixo; avaliar perfil lipídico e risco cardiovascular global.", ["Triglicérides", "LDL-c", "Não-HDL-c", "Glicemia de Jejum", "HOMA-IR", "TSH"]),
        "Limítrofe": ("HDL em faixa intermediária; monitorar perfil lipídico.", ["Triglicérides", "LDL-c", "HOMA-IR"])}},
    "tg": {"nome": "Triglicerídeos", "status": {"Elevado": ("Triglicerídeos elevados; avaliar causas secundárias e risco metabólico.", ["HDL-c", "Glicemia de Jejum", "HbA1c", "HOMA-IR", "TSH", "Ácido Úrico", "Apolipoproteína B"]),
        "Limítrofe": ("Triglicerídeos limítrofes.", ["HDL-c", "Glicemia de Jejum", "HOMA-IR", "TSH"])}},
    "nao_hdl": {"nome": "Não-HDL-c", "status": {"Elevado": ("Não-HDL elevado; avaliar lipoproteínas aterogênicas e meta conforme risco.", ["Apolipoproteína B", "LDL-c", "Triglicerídeos", "Lipoproteína(a)"])}},
    "apob": {"nome": "Apolipoproteína B", "status": {"Elevado": ("ApoB elevada; avaliar número de partículas aterogênicas.", ["LDL-c", "Não-HDL-c", "Lipoproteína(a)", "Triglicerídeos"])}},
    "tsh": {"nome": "TSH", "status": {"Elevado": ("TSH elevado; investigar função tireoidiana conforme contexto.", ["T4 Livre", "T3 Total", "Anti-TPO", "Anti-Tireoglobulina (Anti-Tg)", "Perfil Lipídico"]),
        "Baixo": ("TSH baixo; investigar função tireoidiana conforme contexto.", ["T4 Livre", "T3 Total/Livre", "Anti-TPO", "TRAb"])}},
    "t4_livre": {"nome": "T4 Livre", "status": {"Elevado": ("T4 livre elevado; correlacionar com TSH e quadro clínico.", ["TSH", "T3 Total/Livre", "Anti-TPO", "TRAb"]),
        "Baixo": ("T4 livre baixo; correlacionar com TSH e quadro clínico.", ["TSH", "T3 Total", "Anti-TPO", "Anti-Tireoglobulina"])}},
    "t3_total": {"nome": "T3 Total/Livre", "status": {"Elevado": ("T3 elevado; correlacionar com TSH e T4 livre.", ["TSH", "T4 Livre", "Anti-TPO", "TRAb"]),
        "Baixo": ("T3 baixo; avaliar contexto clínico e doença sistêmica.", ["TSH", "T4 Livre", "Anti-TPO"])}},
    "anti_tpo": {"nome": "Anti-TPO", "status": {"Elevado": ("Anti-TPO positivo; avaliar possível autoimunidade tireoidiana.", ["TSH", "T4 Livre", "T3 Total", "Anti-Tireoglobulina (Anti-Tg)", "USG de Tireoide (se indicada)"])}},
    "hemoglobina": {"nome": "Hemoglobina", "status": {"Baixo": ("Hemoglobina baixa; investigar etiologia da anemia.", ["VCM", "HCM", "RDW", "Ferritina", "Ferro Sérico", "TIBC/Transferrina", "Vitamina B12", "Ácido Fólico", "Reticulócitos"]),
        "Elevado": ("Hemoglobina elevada; correlacionar com hidratação e hemograma.", ["Hematócrito", "Eritropoietina (EPO)", "Gasometria Venosa"])}},
    "vcm": {"nome": "VCM", "status": {"Baixo": ("Microcitose; investigar deficiência de ferro e outras causas.", ["HCM", "RDW", "Ferritina", "Ferro Sérico", "TIBC", "Eletroforese de Hemoglobina"]),
        "Elevado": ("Macrocitose; investigar B12, folato e outras causas.", ["Vitamina B12", "Ácido Fólico", "TSH", "Reticulócitos"])}},
    "rdw": {"nome": "RDW", "status": {"Elevado": ("RDW elevado; correlacionar com hemograma e estado nutricional.", ["Ferritina", "Ferro Sérico", "Vitamina B12", "Ácido Fólico", "VCM", "HCM", "Reticulócitos"])}},
    "hcm": {"nome": "HCM", "status": {"Baixo": ("HCM baixo; investigar hipocromia e deficiência de ferro.", ["Ferritina", "Ferro Sérico", "TIBC", "VCM", "RDW"])}},
    "alt": {"nome": "ALT (TGP)", "status": {"Elevado": ("ALT elevada; avaliar padrão de lesão hepática e causas secundárias.", ["AST (TGO)", "GGT", "Fosfatase Alcalina (FA)", "Bilirrubina Total e Frações", "Albumina", "Tempo de Protrombina (TP)", "USG Abdominal (se indicada)"])}},
    "ast": {"nome": "AST (TGO)", "status": {"Elevado": ("AST elevada; considerar origem hepática, muscular e outras causas.", ["ALT (TGP)", "GGT", "CK/CPK", "Bilirrubina Total", "Fosfatase Alcalina", "Albumina"])}},
    "bilirrubina": {"nome": "Bilirrubina", "status": {"Elevado": ("Bilirrubina elevada; avaliar frações e correlacionar com função hepática/hemólise.", ["Bilirrubina Direta e Indireta", "ALT", "AST", "GGT", "Fosfatase Alcalina", "Hemograma Completo", "LDH"])}},
    "ureia": {"nome": "Ureia", "status": {"Elevado": ("Ureia elevada; correlacionar com hidratação, ingestão proteica e função renal.", ["Creatinina Sérica", "Cistatina C", "TFG estimada", "Microalbuminúria/Proteinúria", "Eletrólitos (Na, K, Ca)"]),
        "Baixo": ("Ureia baixa; avaliar ingestão proteica e função hepática no contexto clínico.", ["Albumina Sérica", "Proteínas Totais e Frações", "Função Hepática Completa"])}},
    "creatinina": {"nome": "Creatinina Sérica", "status": {"Elevado": ("Creatinina elevada; avaliar filtração glomerular e tendência.", ["Cistatina C", "TFG estimada (CKD-EPI)", "Ureia", "Microalbuminúria/Proteinúria 24h", "Eletrólitos", "Ácido Úrico"]),
        "Baixo": ("Creatinina baixa; correlacionar com massa muscular e estado nutricional.", ["Albumina Sérica", "Composição Corporal (DEXA ou bioimpedância)"])}},
    "cistatina_c": {"nome": "Cistatina C", "status": {"Elevado": ("Cistatina C elevada; avaliar filtração glomerular e contexto clínico.", ["Creatinina Sérica", "TFG estimada", "Microalbuminúria", "Ureia", "Eletrólitos", "USG Renal (se indicada)"])}},
}


def recomendacoes_legado(id_exame, status):
    """Retorna a recomendação histórica para o exame e a classificação informada."""
    chave = _normalizar(id_exame)
    # IDs internos são convertidos para os identificadores curtos do protótipo legado.
    aliases = {
        "exmglicemiadejejum": "glicemia_jejum", "exmhba1c": "hba1c",
        "exmhoma ir": "homa_ir", "exmhomair": "homa_ir", "exmtotg2h": "totg",
        "exmfrutosamina": "frutosamina", "exmcolesteroltotal": "ct",
        "exmldlcolesterol": "ldl", "exmhdlcolesterol": "hdl",
        "exmtriglicerideos": "tg", "exmnaohdlc": "nao_hdl",
        "exmapolipoproteinab": "apob", "exmtsh": "tsh", "exmt4livre": "t4_livre",
        "exmt3totallivre": "t3_total", "exmhemoglobina": "hemoglobina",
        "exmvcm": "vcm", "exmrdw": "rdw", "exmhcm": "hcm",
        "exmalttgp": "alt", "exmasttgo": "ast",
        "exmbilirrubina": "bilirrubina", "exmureia": "ureia",
        "exmcreatininaserica": "creatinina", "exmcistatinac": "cistatina_c",
        "exmanti tpo": "anti_tpo", "exmantitpo": "anti_tpo",
    }
    codigo = aliases.get(chave, chave)
    regra = RECOMENDACOES_LEGADO.get(codigo)
    if not regra:
        return None
    estados = regra["status"]
    return estados.get(status) or estados.get("Limítrofe") if status == "Limítrofe" else estados.get(status)


def recomendacoes_catalogo(nome_exame, caminho_regras):
    """Retorna relações e justificativas do catálogo institucional de exames."""
    caminho = Path(caminho_regras)
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"exames": [], "justificativas": []}
    alvo = _normalizar(nome_exame)
    for item in dados.get("exames", []):
        if _normalizar(item.get("exame")) == alvo:
            return {
                "exames": list(item.get("complementares_na_lista") or []),
                "justificativas": list(item.get("regras") or []),
            }
    return {"exames": [], "justificativas": []}


def referencias_legado():
    """Referências bibliográficas copiadas do protótipo NutriLab Pro."""
    return [
        ("ADA 2024", "AMERICAN DIABETES ASSOCIATION. 2. Classification and Diagnosis of Diabetes: Standards of Medical Care in Diabetes 2024. Diabetes Care, v. 47, n. Supplement_1, p. S20–S42, 2024."),
        ("SBD 2023", "DIRETRIZES da Sociedade Brasileira de Diabetes 2023. São Paulo: Sociedade Brasileira de Diabetes, 2023. Disponível em: https://diretriz.diabetes.org.br. Acesso em: 03 maio 2026."),
        ("Failace & Fernandes, 2015", "FAILACE, R.; FERNANDES, F. Hemograma: manual de interpretação. 6. ed. Porto Alegre: Artmed, 2015."),
        ("Faludi et al., 2017", "FALUDI, A. A. et al. Atualização da Diretriz Brasileira de Dislipidemias e Prevenção da Aterosclerose – 2017. Arquivos Brasileiros de Cardiologia, v. 109, n. 2, supl. 1, p. 1–76, 2017."),
        ("Motta, 2009", "MOTTA, V. T. Bioquímica Clínica para o Laboratório: princípios e interpretações. 5. ed. Rio de Janeiro: MedBook, 2009."),
        ("SBPC/ML, 2018", "SOCIEDADE BRASILEIRA DE PATOLOGIA CLÍNICA/MEDICINA LABORATORIAL (SBPC/ML). Recomendações da SBPC/ML: fatores pré-analíticos e interferentes em ensaios laboratoriais. 1. ed. Barueri: Manole, 2018."),
        ("Williamson & Snyder, 2016", "WILLIAMSON, Mary A.; SNYDER, L. Michael. Wallach: interpretação de exames laboratoriais. 10. ed. Rio de Janeiro: Guanabara Koogan, 2016."),
    ]
