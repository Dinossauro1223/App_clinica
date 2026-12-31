# -*- coding: utf-8 -*-
"""Banco de dados do Mapa Nutricional (SQLite, mesmo clinica.db do programa).

Sem dependência de interface gráfica. Todas as funções recebem o caminho do banco.
Datas são gravadas em ISO (AAAA-MM-DD); use iso_para_br/data_br_para_iso na interface.
"""
import calendar
import os
import json
import re
import sqlite3
import unicodedata
import uuid

import db_service
import perf_monitor
from contextlib import closing
from datetime import datetime, date, timedelta

import nutri_calculos as nc
import suplementos_calculos as sc

# ----------------------------------------------------------------- listas fixas
VIAS = ["Oral", "Enteral", "Zero"]
CONSISTENCIAS = ["Livre", "Branda", "Pastosa", "Líq/Past", "Líquida"]
# (campo no banco, sigla impressa, nome completo)
CARACTERISTICAS = [
    ("dm", "DM", "Diabetes mellitus"),
    ("has", "HAS", "Hipertensão arterial"),
    ("laxativa", "Lax.", "Laxativa"),
    ("constipante", "Const.", "Constipante"),
    ("drc", "DRC", "Doença renal crônica"),
    ("itu", "ITU", "Infecção do trato urinário"),
]
# Doenças relatadas que alimentam as condutas de alta (condutas_alta.py). Ficam FORA de CARACTERISTICAS de propósito:
# aquela lista define as colunas do impresso/Excel/gráficos do mapa. (código, nome completo)
CONDICOES = [
    ("resp", "Doença respiratória"),
    ("tb", "Tuberculose"),
]
MODULOS_PADRAO = [
    "Fórmula completa",
    "Fórmula para diabetes",
    "Fórmula enteral",
    "Fórmula enteral e oral",
    "Módulo oral/enteral",
    "Módulo de proteínas",
    "Módulo de aminoácidos",
    "Módulo de carboidratos",
    "Módulo de lipídeos",
    "Módulo de fibras",
    "Módulo probiótico/simbiótico",
    "Módulo de vitaminas e minerais",
    "Espessante",
    "Outro",
]
NOTA_SEED = "Classificação inicial sugerida; confirmar com a ficha técnica."
# Candidatos adicionais confirmados no catálogo oficial da Abbott Brasil. São criados sem
# composição numérica: a ficha técnica específica da apresentação deve ser cadastrada antes
# de qualquer cálculo. Fonte: https://www.abbottbrasil.com.br/produtos/para-profissionais/nutricao.html
SUPLEMENTOS_COMPLEMENTARES = [
    ("Ensure", "Fórmula completa"),
    ("Ensure Protein", "Fórmula completa"),
    ("Ensure Plus Advance", "Fórmula completa"),
    ("Ensure Advance HMB", "Fórmula completa"),
    ("Glucerna", "Fórmula enteral e oral"),
    ("Glucerna SR", "Fórmula enteral e oral"),
    ("Glucerna 1.5 kcal", "Fórmula para diabetes"),
    ("PediaSure Complete", "Fórmula completa"),
]
# Fórmulas cuja indicação para administração por sonda está descrita pelo fabricante.
# Três fórmulas permanecem sem composição; quatro têm os valores por 100 mL transcritos
# das respectivas tabelas oficiais. Nenhum valor é estimado por produto semelhante.
SUPLEMENTOS_ENTERAIS_COMPLEMENTARES = [
    ("Nutrison Energy 1.5", "Fórmula enteral", 149, 6, 5.8, 18, 134,
     "https://danonenutricia.com.br/produtos/details/nutrison-energy-15"),
    ("Nutrison Energy MF 1.5", "Fórmula enteral", None, None, None, None, None,
     "https://danonenutricia.com.br/produtos/details/nutrison_energry_mf_15"),
    ("Nutrison Protein Plus Energy", "Fórmula enteral", 150, 7.5, 5.8, 17, 100,
     "https://danonenutricia.com.br/produtos/details/Nutrison-protein-plus-energy"),
    ("Nutrison advanced Diason", "Fórmula enteral", 102, 4.3, 4.2, 11, 100,
     "https://danonenutricia.com.br/produtos/details/nutrison-advanced-diason"),
    ("Nutrison advanced Cubison", "Fórmula enteral", 103, 5.5, 3.3, 13, 100,
     "https://danonenutricia.com.br/produtos/details/nutrison-advanced-cubison"),
    ("Nutrison Protein Plus Multi Fiber", "Fórmula enteral", None, None, None, None, None,
     "https://danonenutricia.com.br/produtos/adultos/alimentacao-por-sonda"),
    ("Nutrison Soya 800G", "Fórmula enteral", None, None, None, None, None,
     "https://danonenutricia.com.br/produtos/adultos/alimentacao-por-sonda"),
]
SUPLEMENTOS_DUAS_VIAS_COMPLEMENTARES = [
    ("Nutri R 2.0", "Fórmula enteral e oral", 200, 3.3, 6.7, 32, 131,
     "https://danonenutricia.com.br/produtos/details/nutri-R-2-0"),
    ("Nutri Enteral Soya", "Fórmula enteral e oral", 120, 4.4, 4, 17, 55,
     "https://danonenutricia.com.br/produtos/details/nutri-enteral-soya"),
    ("NUTRI FIBER 1.5", "Fórmula enteral e oral", None, None, None, None, None,
     "https://danonenutricia.com.br/produtos/details/nutri-fiber"),
    ("NUTRI HWHEY X", "Módulo oral/enteral", None, None, None, None, None,
     "https://danonenutricia.com.br/produtos/adultos/alimentacao-por-sonda"),
]
SETORES_PADRAO = (
    # grupo, nome, sigla, primeiro leito, último leito
    ("Internos", "Operação", "OP", 1, 9),
    ("Internos", "Clínica médica", "CM", 16, 33),
    ("Internos", "Psiquiatria", "PSI", 46, 48),
    ("Internos", "Isolamento", "ISO", 1, 2),
    ("Externos", "Sala vermelha Adulto", "SVA", 1, 3),
    ("Externos", "Sala de observação adulto", "SAU", 4, 9),
    ("Externos", "Sala vermelha Pediatria", "SVP", 1, 2),
    ("Externos", "Observação da Pediatria", "PED", 1, 3),
)

SUPLEMENTOS_INICIAIS = [
    ("Fresubin", "Fórmula completa"),
    ("Thopic Soya 1,5 kcal/ml", "Fórmula completa"),
    ("Glutamina", "Módulo de aminoácidos"),
    ("Nutrison Energy", "Fórmula completa"),
    ("Simbioflora", "Módulo probiótico/simbiótico"),
    ("Diamax IG", "Fórmula para diabetes"),
]

# Denominações extraídas do inventário das planilhas de cálculo. São candidatos,
# não fichas validadas: o inventário não relaciona cada nome a uma apresentação
# nem a uma aba individual. Não consolidar grafias/variantes automaticamente.
CANDIDATOS_SUPLEMENTOS_PLANILHAS = (
    "Diason 1.0", "Diason E. HP", "Diason Energy HP",
    "Diben 1.5 (SF)", "Diben 1,5 (SF)",
    "Fresubin HP Energy", "Fresubin 2 kcal HP", "Fresubin Original Fb",
    "Fresubin Original Fibre",
    "Isosource 1.5", "Isosource Soya",
    "Novasource GC", "Novasource HP", "Nov. Proline (SF)",
    "Novasource Proline (SF)", "Nov. Senior (SA)", "Nov. Senior (SF)",
    "Novasource Senior",
    "Nutri Enteral 1.2", "Nutri Enteral Soya", "Nutri R 2.0",
    "Nutro Premium PF 1.5",
    "Nutrison 1.0", "Nutrison PP Energy", "Nutrison Protein Plus Energy",
    "Peptamen HN", "Peptamen Intense", "Peptisorb", "Survimed",
    "Trophic Basic",
)
FONTE_CANDIDATOS_SUPLEMENTOS = (
    "CÁLCULOS ESTIMATIVA DE PESO E ESTATURA.xlsx",
    "Inventário §5 — lista consolidada das abas de dieta; o inventário não associa "
    "cada denominação a uma aba específica.",
    "docs/referencias/INVENTARIO_PLANILHAS_E_MODELOS.md#5-planilha-de-calculos",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS Mapa_Config (chave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS Mapa_Setores (
    id_setor INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL UNIQUE, ativo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS Mapa_Leitos (
    id_leito INTEGER PRIMARY KEY AUTOINCREMENT, id_setor INTEGER NOT NULL, codigo TEXT NOT NULL,
    ordem INTEGER DEFAULT 0, ativo INTEGER DEFAULT 1, UNIQUE(id_setor, codigo));
CREATE TABLE IF NOT EXISTS Mapa_Liberacoes (
    data TEXT NOT NULL, id_leito INTEGER NOT NULL, atualizado_em TEXT NOT NULL, por TEXT, motivo TEXT,
    PRIMARY KEY(data, id_leito));
CREATE TABLE IF NOT EXISTS Mapa_Modulos (
    id_modulo INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL UNIQUE, ordem INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS Mapa_Suplementos (
    id_suplemento INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, modulo TEXT, preco REAL,
    emb_qtd REAL, emb_un TEXT DEFAULT 'ml', kcal_100 REAL, ptn_100 REAL, lip_100 REAL,
    carb_100 REAL, sod_100 REAL, observacao TEXT, ativo INTEGER DEFAULT 1,
    osmolaridade_ref REAL, fibra_g_100 REAL, tipo_fibra TEXT, descricao_fibra TEXT, fonte_fibra TEXT, unidade_osmolaridade TEXT DEFAULT 'mOsm/L', dose_ref REAL,
    unidade_dose_ref TEXT, volume_final_ref_ml REAL, agua_recomendada_ml REAL, fonte_osmolaridade TEXT,
    classificacao_nutricional TEXT, grau_hidrolise TEXT, proteinas_hidrolisadas TEXT,
    fonte_classificacao TEXT, tipo_formula TEXT, gramas_por_medida REAL, rotulo_medida TEXT,
    fabricante TEXT, apresentacao TEXT, fonte_ficha TEXT, url_ficha TEXT,
    consultado_em TEXT, versao_ficha TEXT, preco_fonte TEXT, preco_vigente_em TEXT);
CREATE TABLE IF NOT EXISTS Mapa_Suplemento_Candidatos (
    id_candidato INTEGER PRIMARY KEY AUTOINCREMENT,
    nome_origem TEXT NOT NULL COLLATE NOCASE,
    fonte_documento TEXT NOT NULL,
    local_origem TEXT NOT NULL,
    referencia_origem TEXT NOT NULL,
    situacao TEXT NOT NULL DEFAULT 'pendente',
    id_suplemento INTEGER,
    motivo_resolucao TEXT,
    resolvido_em TEXT,
    FOREIGN KEY (id_suplemento) REFERENCES Mapa_Suplementos(id_suplemento) ON DELETE SET NULL,
    UNIQUE (nome_origem, referencia_origem));
CREATE TABLE IF NOT EXISTS Mapa_Registros (
    id_registro INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL, id_leito INTEGER NOT NULL,
    id_paciente INTEGER, nome_paciente TEXT NOT NULL, acompanhante INTEGER DEFAULT 0,
    sexo TEXT, cor TEXT, idade_anos INTEGER, idade_meses INTEGER,
    aj_cm REAL, pp_cm REAL, pb_cm REAL,
    aj_origem TEXT, pp_origem TEXT, pb_origem TEXT,
    altura_cm REAL, altura_origem TEXT, altura_metodo TEXT,
    antropometria_nao_realizada INTEGER NOT NULL DEFAULT 0,
    motivo_antropometria_nao_realizada TEXT,
    peso_kg REAL, peso_origem TEXT, peso_metodo TEXT, peso_medido_em TEXT,
    imc REAL, imc_class TEXT, data_reavaliacao TEXT, via TEXT, dva INTEGER, tipo_dieta TEXT, meta_kcal REAL, meta_kcal_metodo TEXT, meta_kcal_fator REAL, meta_kcal_percentual_gordura REAL, dri_pal TEXT, dri_condicao_reprodutiva TEXT, dri_semanas_gestacao REAL, dri_imc_pre_gestacional TEXT, dri_meses_posparto INTEGER, dri_tipo_amamentacao TEXT, meta_proteina_g REAL, meta_fibras_g REAL, meta_hidrica_ml REAL,
    dm INTEGER DEFAULT 0, tipo_dm TEXT, has INTEGER DEFAULT 0, laxativa INTEGER DEFAULT 0,
    constipante INTEGER DEFAULT 0, drc INTEGER DEFAULT 0, modalidade_drc TEXT, condicoes TEXT, consistencia TEXT,
    obs_sim TEXT, obs_nao TEXT, alergias_intolerancias TEXT, fi_estado TEXT, fi_freq REAL, fi_dias_ausente INTEGER,
    nrs2002_json TEXT, nrs2002_classificacao TEXT,
    avaliacao_json TEXT, avaliacao_classificacao TEXT, pediatria_oms_json TEXT, escalas_visita_json TEXT,
    itu INTEGER NOT NULL DEFAULT 0, caracteristicas_json TEXT NOT NULL DEFAULT '[]',
    criado_em TEXT, atualizado_em TEXT, alta_em TEXT, alta_por TEXT, alta_motivo TEXT, UNIQUE(data, id_leito));
CREATE TABLE IF NOT EXISTS Mapa_Registro_Suplementos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, id_registro INTEGER NOT NULL, id_suplemento INTEGER,
    nome TEXT NOT NULL, modulo TEXT, qtd_dia REAL, unidade TEXT,
    ml_oferta REAL, volume_inicial_ml REAL, meta_ml_oferta REAL, incremento_diario_ml REAL, data_inicio_evolucao TEXT,
    agua_ml REAL, refeicoes_json TEXT DEFAULT '[]', preparacoes_json TEXT DEFAULT '[]', batido_fruta INTEGER DEFAULT 0,
    kcal_100 REAL, ptn_100 REAL, lip_100 REAL, carb_100 REAL, sod_100 REAL,
    ficha_observacao TEXT, ficha_snapshot_em TEXT,
    osmolaridade_ref REAL, unidade_osmolaridade TEXT, dose_ref REAL, unidade_dose_ref TEXT,
    volume_final_ref_ml REAL, agua_recomendada_ml REAL, fonte_osmolaridade TEXT,
    classificacao_nutricional TEXT, grau_hidrolise TEXT, proteinas_hidrolisadas TEXT,
    fonte_classificacao TEXT, tipo_formula TEXT, fibra_g_100 REAL, tipo_fibra TEXT, descricao_fibra TEXT, fonte_fibra TEXT,
    gramas_por_medida REAL, rotulo_medida TEXT,
    fabricante_snapshot TEXT, apresentacao_snapshot TEXT, preco_embalagem_snapshot REAL,
    emb_qtd_snapshot REAL, emb_un_snapshot TEXT, fonte_ficha_snapshot TEXT, url_ficha_snapshot TEXT,
    consultado_em_snapshot TEXT, versao_ficha_snapshot TEXT, preco_fonte_snapshot TEXT,
    preco_vigente_em_snapshot TEXT,
    progressao_autorizada INTEGER DEFAULT 0,
    volume_anterior_ml REAL, motivo_regressao TEXT, motivo_substituicao TEXT, suplemento_anterior TEXT);
CREATE TABLE IF NOT EXISTS Mapa_Evolucao_Dados (
    id_registro INTEGER PRIMARY KEY REFERENCES Mapa_Registros(id_registro) ON DELETE CASCADE,
    dados_json TEXT NOT NULL, criado_em TEXT NOT NULL, atualizado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS Mapa_Caracteristicas_Nutricionais (
    id_caracteristica INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo TEXT NOT NULL UNIQUE,
    sigla TEXT NOT NULL UNIQUE,
    nome TEXT NOT NULL,
    legenda TEXT NOT NULL DEFAULT '',
    campo_legado TEXT UNIQUE,
    ordem INTEGER NOT NULL DEFAULT 999,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT,
    atualizado_em TEXT
);
CREATE TABLE IF NOT EXISTS Mapa_Caracteristicas_Faixas (
    id_faixa INTEGER PRIMARY KEY AUTOINCREMENT,
    id_caracteristica INTEGER NOT NULL REFERENCES Mapa_Caracteristicas_Nutricionais(id_caracteristica),
    idade_min_anos REAL NOT NULL,
    idade_max_anos REAL NOT NULL,
    referencia_citacao TEXT NOT NULL,
    referencia_abnt TEXT NOT NULL,
    referencia_url TEXT NOT NULL,
    legenda TEXT NOT NULL DEFAULT '',
    kcal_min REAL, kcal_max REAL, kcal_unidade TEXT DEFAULT 'kcal/kg/dia',
    proteina_min REAL, proteina_max REAL, proteina_unidade TEXT DEFAULT 'g/kg/dia',
    carboidrato_min REAL, carboidrato_max REAL, carboidrato_unidade TEXT DEFAULT 'g/dia',
    fibras_min REAL, fibras_max REAL, fibras_unidade TEXT DEFAULT 'g/dia',
    ordem INTEGER NOT NULL DEFAULT 0,
    UNIQUE(id_caracteristica, idade_min_anos, idade_max_anos)
);
CREATE INDEX IF NOT EXISTS ix_mapa_reg_data ON Mapa_Registros(data);
CREATE INDEX IF NOT EXISTS ix_mapa_reg_data_id ON Mapa_Registros(data DESC, id_registro DESC);
CREATE INDEX IF NOT EXISTS ix_mapa_reg_leito_data ON Mapa_Registros(id_leito, data DESC, id_registro DESC);
CREATE INDEX IF NOT EXISTS ix_mapa_reg_pac ON Mapa_Registros(id_paciente);
CREATE INDEX IF NOT EXISTS ix_mapa_regsup_reg ON Mapa_Registro_Suplementos(id_registro);
"""

_CAMPOS_REG = [
    "id_paciente", "nome_paciente", "acompanhante", "sexo", "cor", "idade_anos", "idade_meses",
    "aj_cm", "pp_cm", "pb_cm", "aj_origem", "pp_origem", "pb_origem",
    "altura_cm", "altura_origem", "altura_metodo",
    "antropometria_nao_realizada", "motivo_antropometria_nao_realizada",
    "peso_kg", "peso_origem", "peso_metodo", "peso_medido_em", "imc", "imc_class", "data_reavaliacao", "via", "dva", "tipo_dieta", "meta_kcal", "meta_kcal_metodo", "meta_kcal_fator", "meta_kcal_percentual_gordura", "dri_pal", "dri_condicao_reprodutiva", "dri_semanas_gestacao", "dri_imc_pre_gestacional", "dri_meses_posparto", "dri_tipo_amamentacao", "meta_proteina_g", "meta_fibras_g", "meta_hidrica_ml",
    "dm", "tipo_dm", "has", "laxativa", "constipante", "drc", "modalidade_drc", "itu", "caracteristicas_json",
    "condicoes", "consistencia", "obs_sim", "obs_nao", "alergias_intolerancias",
    "fi_estado", "fi_freq", "fi_dias_ausente",
    "nrs2002_json", "nrs2002_classificacao", "avaliacao_json", "avaliacao_classificacao", "pediatria_oms_json",
    "escalas_visita_json",
    "alta_em", "alta_por", "alta_motivo",
]

# --------------------------------------------------------------------- utilidades


def conectar(db_path):
    """Usa a fábrica comum sem mudar o padrão legado de chaves estrangeiras."""
    conn = db_service.conectar(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def data_br_para_iso(txt):
    """'25/10/2026' -> '2026-10-25'. Vazio -> None. Inválido -> ValueError."""
    if txt is None or not str(txt).strip():
        return None
    return datetime.strptime(str(txt).strip(), "%d/%m/%Y").date().isoformat()


def iso_para_br(iso):
    if not iso:
        return ""
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return str(iso)


def _agora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _rows(cur):
    return [dict(r) for r in cur.fetchall()]


# ---------------------------------------------------------------- características nutricionais configuráveis

CARACTERISTICAS_NUTRICIONAIS_PADRAO = (
    ("dm", "DM", "Diabetes mellitus", "dm", "A legenda varia conforme a faixa etária. As recomendações de proteína para DM2 pressupõem função renal preservada; a quantidade de carboidratos deve ser individualizada.", 10),
    ("has", "HAS", "Hipertensão arterial", "has", "Priorizar padrão alimentar tipo DASH e controle de sódio. Aumentar potássio não é recomendação automática em DRC ou hipercalemia.", 20),
    ("laxativa", "LAX", "Dieta laxativa", "laxativa", "Característica dietética. Ajustar fibras e líquidos conforme causa, tolerância, via de alimentação e contraindicações.", 30),
    ("constipante", "CON", "Dieta constipante", "constipante", "Característica dietética. A adequação depende da causa da diarreia, hidratação, tolerância e condição clínica.", 40),
    ("drc", "DRC", "Doença renal crônica", "drc", "Não usar uma única meta para todos os estágios. Diferenciar tratamento conservador, diálise, lesão renal aguda, estabilidade metabólica e crescimento pediátrico.", 50),
    ("itu", "ITU", "Infecção do trato urinário", "itu", "Não há prescrição universal de kcal, proteína, carboidratos ou fibras específica para ITU. Hidratação adicional é discutida apenas em grupos selecionados para prevenção de recorrência.", 60),
)

def _seed_caracteristicas_nutricionais(conn):
    """Seed aditivo: nunca sobrescreve nome, legenda, referências ou faixas editadas."""
    for codigo, sigla, nome, campo_legado, legenda, ordem in CARACTERISTICAS_NUTRICIONAIS_PADRAO:
        conn.execute(
            """INSERT OR IGNORE INTO Mapa_Caracteristicas_Nutricionais
               (codigo,sigla,nome,legenda,campo_legado,ordem,ativo,criado_em,atualizado_em)
               VALUES (?,?,?,?,?,?,1,?,?)""",
            (codigo,sigla,nome,legenda,campo_legado,ordem,_agora(),_agora()),
        )
    chave_seed = "seed_caracteristicas_nutricionais_v1"
    if conn.execute("SELECT 1 FROM Mapa_Config WHERE chave=?", (chave_seed,)).fetchone():
        return
    por_codigo = {
        item["codigo"]: item for item in _rows(conn.execute(
            "SELECT * FROM Mapa_Caracteristicas_Nutricionais"
        ))
    }
    sbd_dm1_abnt = (
        "CAMPOS, Tarcila Ferraz de et al. Terapia nutricional no diabetes tipo 1. Diretriz Oficial da "
        "Sociedade Brasileira de Diabetes. 2024. DOI: 10.29327/5412848.2024-4."
    )
    sbd_dm2_abnt = (
        "SOCIEDADE BRASILEIRA DE DIABETES. Terapia nutricional no pré-diabetes e no diabetes mellitus tipo 2. "
        "Diretriz Oficial da Sociedade Brasileira de Diabetes: edição 2026. São Paulo: SBD, 2026."
    )
    has_abnt = (
        "BRANDÃO, Andréa Araujo et al. Diretriz Brasileira de Hipertensão Arterial – 2025. "
        "Arquivos Brasileiros de Cardiologia, v. 122, n. 9, e20250624, 2025. DOI: 10.36660/abc.20250624."
    )
    kdigo_abnt = (
        "KIDNEY DISEASE: IMPROVING GLOBAL OUTCOMES (KDIGO) CKD WORK GROUP. KDIGO 2024 Clinical Practice "
        "Guideline for the Evaluation and Management of Chronic Kidney Disease. Kidney International, "
        "v. 105, n. 4S, p. S117-S314, 2024."
    )
    espen_abnt = (
        "THIBAULT, R. et al. ESPEN guideline on hospital nutrition. Clinical Nutrition, "
        "v. 40, n. 12, p. 5684-5709, 2021. DOI: 10.1016/j.clnu.2021.09.039."
    )
    eau_abnt = (
        "EUROPEAN ASSOCIATION OF UROLOGY. EAU Guidelines on Urological Infections. Arnhem: EAU, 2026. Limited update of the 2025 guideline."
    )
    sbd_idoso_abnt = (
        "MOURA, Fabio et al. O paciente idoso com diabetes. Diretriz Oficial da Sociedade Brasileira de "
        "Diabetes: edição 2026. Posicionamento conjunto com a Sociedade Brasileira de Geriatria e Gerontologia. "
        "DOI: 10.29327/5660187.2025-13."
    )
    espen_geriatria_abnt = (
        "VOLKERT, Dorothee et al. ESPEN practical guideline: Clinical nutrition and hydration in geriatrics. "
        "Clinical Nutrition, v. 41, p. 958-989, 2022. DOI: 10.1016/j.clnu.2022.01.024."
    )
    defaults = {
        "dm": [
            {
                "min": 0, "max": 17, "citacao": "(SBD, 2024)",
                "abnt": sbd_dm1_abnt, "url": "https://diretriz.diabetes.org.br/terapia-nutricional-no-diabetes-tipo-1/",
                "legenda": (
                    "Em DM1, a SBD recomenda individualizar carboidratos e utilizar contagem de carboidratos; "
                    "fibras: mínimo de 14 g/1.000 kcal/dia (recomendação para DM1). A característica DM do Mapa não diferencia o tipo; "
                    "confirme DM1 antes de aplicar este valor e não o extrapole para DM2. Não definir kcal/kg ou proteína/kg "
                    "somente pelo diagnóstico: considerar crescimento, puberdade, ingestão, insulinoterapia e avaliação pediátrica."
                ),
                "fibras": (14, None, "g/1000 kcal"),
            },
            {
                "min": 18, "max": 59, "citacao": "(SBD, 2026)",
                "abnt": sbd_dm2_abnt, "url": "https://diretriz.diabetes.org.br/terapia-nutricional-no-diabetes-mellitus-tipo-2/",
                "legenda": (
                    "Esta referência é específica para adultos com DM2; a característica DM do Mapa não diferencia o tipo, portanto confirme DM2. "
                    "Com função renal preservada, a SBD recomenda proteína entre 1,0–1,5 g/kg/dia. "
                    "Para adultos com DM2, recomenda fibras de 14 g/1.000 kcal, com mínimo de 25 g/dia. "
                    "A quantidade/proporção de carboidratos deve ser individualizada. Não há valor universal de kcal/kg/dia. "
                    "Na presença de DRC, a faixa proteica de DM2 não deve ser aplicada automaticamente: usar a avaliação renal específica."
                ),
                "proteina": (1.0, 1.5, "g/kg/dia"), "fibras": (14, None, "g/1000 kcal"),
            },
            {
                "min": 60, "max": 64, "citacao": "(SBD, 2026)",
                "abnt": sbd_idoso_abnt + " " + sbd_dm2_abnt,
                "url": "https://diretriz.diabetes.org.br/o-paciente-idoso-com-diabetes/",
                "legenda": (
                    "A SBD e a Sociedade Brasileira de Geriatria e Gerontologia destacam a heterogeneidade da pessoa idosa com diabetes, "
                    "incluindo fragilidade, sarcopenia e capacidade funcional. Para adultos com DM2, a SBD recomenda fibras de 14 g/1.000 kcal, "
                    "com mínimo de 25 g/dia. Para 60–64 anos, não foi definida aqui uma faixa universal de kcal/kg ou proteína/kg: "
                    "individualize conforme estado nutricional, função renal, ingestão e capacidade funcional."
                ),
                "fibras": (14, None, "g/1000 kcal"),
            },
            {
                "min": 65, "max": 120, "citacao": "(SBD, 2026; ESPEN, 2022)",
                "abnt": sbd_dm2_abnt + " " + sbd_idoso_abnt + " " + espen_geriatria_abnt,
                "url": "https://www.espen.org/files/ESPEN-Guidelines/ESPEN_practical_guideline_Clinical_nutrition_and_hydration_in_geriatrics.pdf",
                "legenda": (
                    "A referência numérica é da ESPEN para pessoas idosas em geral, não é uma meta específica do diabetes: "
                    "30 kcal/kg/dia é um valor-guia, ajustado ao estado nutricional, atividade, doença e tolerância; proteína deve ser "
                    "pelo menos 1,0 g/kg/dia, também individualizada. Adultos com DM2 também devem atingir 14 g de fibras/1.000 kcal, mínimo de 25 g/dia (SBD 2026). A SBD ressalta avaliar fragilidade, sarcopenia e capacidade funcional. "
                    "Em DRC, a referência proteica geral é ocultada e deve ser conciliada com estágio, estabilidade e modalidade renal."
                ),
                "kcal": (30, 30, "kcal/kg/dia"),
                "proteina": (1.0, None, "g/kg/dia"), "fibras": (14, None, "g/1000 kcal"),
            },
        ],
        "has": [
            {
                "min": 18, "max": 120, "citacao": "(SBC; SBH; SBN, 2025)",
                "abnt": has_abnt, "url": "https://doi.org/10.36660/abc.20250624",
                "legenda": (
                    "A Diretriz Brasileira de Hipertensão recomenda padrão DASH e sódio abaixo de 2 g/dia "
                    "(equivalente a menos de 5 g de sal/dia). Não define metas universais de kcal, proteína, carboidratos ou fibras por kg. "
                    "O aumento de potássio não deve ser aplicado automaticamente em DRC ou hipercalemia."
                ),
            },
        ],
        "drc": [
            {
                "min": 0, "max": 17, "citacao": "(KDIGO, 2024)",
                "abnt": kdigo_abnt, "url": "https://kdigo.org/wp-content/uploads/2024/03/KDIGO-2024-CKD-Guideline.pdf",
                "legenda": (
                    "Em crianças com DRC, a KDIGO orienta não restringir proteína; energia e proteína devem alcançar a faixa superior "
                    "das necessidades normais para crianças saudáveis, considerando crescimento. A diretriz não fornece um único valor "
                    "pediátrico universal em g/kg para todas as idades e estágios."
                ),
            },
            {
                "min": 18, "max": 120, "citacao": "(KDIGO, 2024)",
                "abnt": kdigo_abnt, "url": "https://kdigo.org/wp-content/uploads/2024/03/KDIGO-2024-CKD-Guideline.pdf",
                "legenda": (
                    "A referência de 0,8 g/kg/dia é para adultos com DRC G3–G5 em tratamento conservador, clinicamente estáveis. "
                    "Não usar como alvo em hemodiálise/diálise peritoneal, lesão renal aguda ou instabilidade metabólica. "
                    "A KDIGO recomenda evitar ingestão acima de 1,3 g/kg/dia em adultos com DRC sob risco de progressão. "
                    "A meta energética, potássio, fósforo, sódio e líquidos depende da avaliação clínica e da nefrologia."
                ),
            },
        ],
        "itu": [
            {
                "min": 0, "max": 17, "citacao": "(EAU, 2026)",
                "abnt": eau_abnt, "url": "https://uroweb.org/guidelines/urological-infections/chapter/the-guideline",
                "legenda": (
                    "Não há recomendação pediátrica universal de kcal/kg, proteína/kg, carboidratos ou fibras específica para ITU. "
                    "Tratar a infecção conforme avaliação médica e manter alimentação/hidratação apropriadas à idade e à condição clínica."
                ),
            },
            {
                "min": 18, "max": 120, "citacao": "(EAU, 2026; ESPEN, 2021)",
                "abnt": eau_abnt + " " + espen_abnt,
                "url": "https://uroweb.org/guidelines/urological-infections/chapter/the-guideline",
                "legenda": (
                    "Não existe dieta específica nem faixa universal de kcal, proteína, carboidratos ou fibras para tratar ITU. "
                    "A ESPEN orienta que a dieta hospitalar seja definida pelo risco nutricional: dieta padrão para pacientes sem/baixo risco "
                    "que não necessitam dieta especial; dieta hospitalar enriquecida em energia e proteína quando há alto risco ou desnutrição. "
                    "Isso não é uma prescrição específica para ITU. A EAU 2026 permite aconselhar maior ingestão hídrica como prevenção de "
                    "cistite recorrente em mulheres pré-menopáusicas, sobretudo quando a ingestão habitual de líquidos é baixa (<1,5 L/dia). "
                    "Não é tratamento da ITU aguda nem orientação para todos os pacientes. Não aumentar líquidos automaticamente em DRC, "
                    "insuficiência cardíaca, hiponatremia ou quando houver restrição hídrica."
                ),
            },
        ],
    }
    for codigo, itens in defaults.items():
        caracteristica = por_codigo.get(codigo)
        if not caracteristica:
            continue
        existe = conn.execute(
            "SELECT COUNT(*) FROM Mapa_Caracteristicas_Faixas WHERE id_caracteristica=?",
            (caracteristica["id_caracteristica"],),
        ).fetchone()[0]
        if existe:
            continue
        for ordem, item in enumerate(itens):
            kcal = item.get("kcal", (None, None, "kcal/kg/dia"))
            proteina = item.get("proteina", (None, None, "g/kg/dia"))
            fibras = item.get("fibras", (None, None, "g/dia"))
            conn.execute(
                """INSERT INTO Mapa_Caracteristicas_Faixas (
                    id_caracteristica,idade_min_anos,idade_max_anos,referencia_citacao,
                    referencia_abnt,referencia_url,legenda,
                    kcal_min,kcal_max,kcal_unidade,
                    proteina_min,proteina_max,proteina_unidade,
                    carboidrato_min,carboidrato_max,carboidrato_unidade,
                    fibras_min,fibras_max,fibras_unidade,ordem
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    caracteristica["id_caracteristica"], item["min"], item["max"],
                    item["citacao"], item["abnt"], item["url"], item["legenda"],
                    kcal[0], kcal[1], kcal[2],
                    proteina[0], proteina[1], proteina[2],
                    None, None, "g/dia",
                    fibras[0], fibras[1], fibras[2], ordem,
                ),
            )

    conn.execute("INSERT INTO Mapa_Config (chave, valor) VALUES (?, '1')", (chave_seed,))



def _migrar_energia_geriatrica_seed(conn):
    """Corrige apenas a faixa ESPEN padrão que versões anteriores semearam sem kcal."""
    chave = "migracao_caracteristicas_espen_kcal_v1"
    if conn.execute("SELECT 1 FROM Mapa_Config WHERE chave=?", (chave,)).fetchone():
        return
    conn.execute(
        """UPDATE Mapa_Caracteristicas_Faixas
           SET kcal_min=30, kcal_max=30, kcal_unidade='kcal/kg/dia'
           WHERE id_caracteristica=(
               SELECT id_caracteristica FROM Mapa_Caracteristicas_Nutricionais WHERE codigo='dm'
           )
             AND idade_min_anos=65 AND idade_max_anos=120
             AND referencia_citacao='(SBD, 2026; ESPEN, 2022)'
             AND referencia_abnt LIKE '%ESPEN practical guideline: Clinical nutrition and hydration in geriatrics%'
             AND referencia_url LIKE '%ESPEN_practical_guideline_Clinical_nutrition_and_hydration_in_geriatrics.pdf'
             AND legenda LIKE '%30 kcal/kg/dia é um valor-guia%'
             AND kcal_min IS NULL AND kcal_max IS NULL"""
    )
    conn.execute("INSERT INTO Mapa_Config (chave, valor) VALUES (?, '1')", (chave,))


def listar_caracteristicas_nutricionais(db_path, apenas_ativas=True):
    """Lista o catálogo com sigla legada ou personalizada; sem carregar dados do paciente."""
    filtro = " WHERE ativo=1" if apenas_ativas else ""
    with closing(conectar(db_path)) as c:
        return _rows(c.execute(
            "SELECT * FROM Mapa_Caracteristicas_Nutricionais" + filtro + " ORDER BY ordem, sigla"
        ))


def listar_faixas_caracteristica(db_path, id_caracteristica):
    with closing(conectar(db_path)) as c:
        return _rows(c.execute(
            """SELECT * FROM Mapa_Caracteristicas_Faixas
               WHERE id_caracteristica=? ORDER BY idade_min_anos, idade_max_anos, ordem""",
            (int(id_caracteristica),),
        ))


def _normalizar_faixas_caracteristica(faixas):
    normalizadas = []
    campos = (
        ("kcal_min", "kcal_max", "kcal_unidade", "kcal/kg/dia"),
        ("proteina_min", "proteina_max", "proteina_unidade", "g/kg/dia"),
        ("carboidrato_min", "carboidrato_max", "carboidrato_unidade", "g/dia"),
        ("fibras_min", "fibras_max", "fibras_unidade", "g/dia"),
    )
    for indice, item in enumerate(faixas or []):
        d = dict(item or {})
        minimo_idade = nc.parse_num(d.get("idade_min_anos"))
        maximo_idade = nc.parse_num(d.get("idade_max_anos"))
        if minimo_idade is None or maximo_idade is None or minimo_idade < 0 or maximo_idade > 120 or minimo_idade > maximo_idade:
            raise ValueError("Cada faixa etária precisa ter limites entre 0 e 120 anos, com idade inicial menor ou igual à final.")
        citacao = (d.get("referencia_citacao") or "").strip()
        abnt = (d.get("referencia_abnt") or "").strip()
        url = (d.get("referencia_url") or "").strip()
        legenda = (d.get("legenda") or "").strip()
        if not citacao or not abnt or not url:
            raise ValueError("Cada faixa etária precisa de citação curta, referência ABNT completa e link da fonte.")
        if not (url.startswith("https://") or url.startswith("http://")):
            raise ValueError("O link da referência deve começar com http:// ou https://.")
        valores = {
            "idade_min_anos": minimo_idade, "idade_max_anos": maximo_idade,
            "referencia_citacao": citacao, "referencia_abnt": abnt,
            "referencia_url": url, "legenda": legenda, "ordem": indice,
        }
        for min_c, max_c, un_c, unidade_padrao in campos:
            minimo = nc.parse_num(d.get(min_c))
            maximo = nc.parse_num(d.get(max_c))
            for rotulo, valor in ((min_c, minimo), (max_c, maximo)):
                bruto = d.get(rotulo)
                if bruto not in (None, "") and (valor is None or valor < 0):
                    raise ValueError(f"Valor inválido em {rotulo}; use número maior ou igual a zero.")
            if minimo is not None and maximo is not None and minimo > maximo:
                raise ValueError(f"O valor mínimo de {min_c} não pode ser maior que o máximo.")
            valores[min_c] = minimo
            valores[max_c] = maximo
            valores[un_c] = (d.get(un_c) or unidade_padrao).strip()
        normalizadas.append(valores)
    normalizadas.sort(key=lambda x: (x["idade_min_anos"], x["idade_max_anos"]))
    for anterior, atual in zip(normalizadas, normalizadas[1:]):
        if atual["idade_min_anos"] <= anterior["idade_max_anos"]:
            raise ValueError(
                f"As faixas etárias se sobrepõem: {anterior['idade_min_anos']:g}–{anterior['idade_max_anos']:g} e "
                f"{atual['idade_min_anos']:g}–{atual['idade_max_anos']:g} anos."
            )
    return normalizadas


def salvar_caracteristica_nutricional(db_path, dados, faixas):
    """Cria ou atualiza uma característica; não exclui registros clínicos antigos."""
    d = dict(dados or {})
    codigo = (d.get("codigo") or "").strip().lower()
    sigla = (d.get("sigla") or "").strip().upper()
    nome = (d.get("nome") or "").strip()
    legenda = (d.get("legenda") or "").strip()
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,29}", codigo):
        raise ValueError("Use um código interno com letras minúsculas, números ou sublinhado (ex.: ituv).")
    if not re.fullmatch(r"[A-Z0-9]{2,8}", sigla):
        raise ValueError("A sigla deve ter de 2 a 8 caracteres alfanuméricos.")
    if not nome:
        raise ValueError("Informe o nome da característica.")
    if not legenda:
        raise ValueError("Informe uma legenda geral para esta característica.")
    faixas_norm = _normalizar_faixas_caracteristica(faixas)
    id_caracteristica = d.get("id_caracteristica")
    with closing(conectar(db_path)) as c:
        existente = None
        if id_caracteristica:
            existente = c.execute(
                "SELECT * FROM Mapa_Caracteristicas_Nutricionais WHERE id_caracteristica=?",
                (int(id_caracteristica),),
            ).fetchone()
            if not existente:
                raise ValueError("A característica selecionada não existe mais.")
            if codigo != existente["codigo"]:
                raise ValueError(
                    "O código interno não pode ser alterado após a criação, para preservar os registros históricos. "
                    "Edite a sigla, o nome, a legenda e as faixas etárias."
                )
            if existente["campo_legado"] and sigla != existente["sigla"]:
                raise ValueError("A sigla das características legadas do Mapa não pode ser alterada.")
        else:
            if d.get("campo_legado"):
                raise ValueError("Não é possível criar uma segunda característica ligada a um campo legado.")
        campo_legado = existente["campo_legado"] if existente else None
        ordem = int(d.get("ordem") or (existente["ordem"] if existente else 999))
        ativo = int(bool(d.get("ativo", 1)))
        try:
            if existente:
                if campo_legado:
                    c.execute(
                        """UPDATE Mapa_Caracteristicas_Nutricionais
                           SET nome=?,legenda=?,ordem=?,ativo=?,atualizado_em=?
                           WHERE id_caracteristica=?""",
                        (nome, legenda, ordem, ativo, _agora(), int(id_caracteristica)),
                    )
                else:
                    c.execute(
                        """UPDATE Mapa_Caracteristicas_Nutricionais
                           SET codigo=?,sigla=?,nome=?,legenda=?,ordem=?,ativo=?,atualizado_em=?
                           WHERE id_caracteristica=?""",
                        (codigo, sigla, nome, legenda, ordem, ativo, _agora(), int(id_caracteristica)),
                    )
                c.execute("DELETE FROM Mapa_Caracteristicas_Faixas WHERE id_caracteristica=?",
                          (int(id_caracteristica),))
            else:
                cur = c.execute(
                    """INSERT INTO Mapa_Caracteristicas_Nutricionais
                       (codigo,sigla,nome,legenda,campo_legado,ordem,ativo,criado_em,atualizado_em)
                       VALUES (?,?,?,?,NULL,?,?,?,?)""",
                    (codigo,sigla,nome,legenda,ordem,ativo,_agora(),_agora()),
                )
                id_caracteristica = cur.lastrowid
            for faixa in faixas_norm:
                c.execute(
                    """INSERT INTO Mapa_Caracteristicas_Faixas (
                        id_caracteristica,idade_min_anos,idade_max_anos,referencia_citacao,
                        referencia_abnt,referencia_url,legenda,
                        kcal_min,kcal_max,kcal_unidade,
                        proteina_min,proteina_max,proteina_unidade,
                        carboidrato_min,carboidrato_max,carboidrato_unidade,
                        fibras_min,fibras_max,fibras_unidade,ordem
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        int(id_caracteristica), faixa["idade_min_anos"], faixa["idade_max_anos"],
                        faixa["referencia_citacao"], faixa["referencia_abnt"], faixa["referencia_url"],
                        faixa["legenda"], faixa["kcal_min"], faixa["kcal_max"], faixa["kcal_unidade"],
                        faixa["proteina_min"], faixa["proteina_max"], faixa["proteina_unidade"],
                        faixa["carboidrato_min"], faixa["carboidrato_max"], faixa["carboidrato_unidade"],
                        faixa["fibras_min"], faixa["fibras_max"], faixa["fibras_unidade"], faixa["ordem"],
                    ),
                )
            c.commit()
        except sqlite3.IntegrityError as exc:
            c.rollback()
            raise ValueError("Já existe uma característica com esse código ou sigla.") from exc
    return int(id_caracteristica)


def listar_referencias_caracteristicas(db_path):
    with closing(conectar(db_path)) as c:
        return _rows(c.execute(
            """SELECT DISTINCT F.referencia_abnt AS referencia,
                              ('Recomendação para ' || C.sigla) AS uso,
                              F.referencia_url AS url
               FROM Mapa_Caracteristicas_Faixas F
               JOIN Mapa_Caracteristicas_Nutricionais C USING (id_caracteristica)
               WHERE C.ativo=1 AND F.referencia_abnt<>'' AND F.referencia_url<>''
               ORDER BY F.referencia_abnt"""
        ))


def caracteristicas_selecionadas(db_path, registro):
    """Resolve as siglas selecionadas no registro, inclusive as salvas em versões anteriores."""
    r = dict(registro or {})
    custom = r.get("caracteristicas_json") or []
    if isinstance(custom, str):
        try:
            custom = json.loads(custom or "[]")
        except (TypeError, ValueError):
            custom = []
    selecionadas = set(str(c).strip().lower() for c in custom if str(c).strip())
    with closing(conectar(db_path)) as c:
        catalogo = _rows(c.execute(
            "SELECT * FROM Mapa_Caracteristicas_Nutricionais ORDER BY ordem,sigla"
        ))
        por_id = {item["id_caracteristica"]: item for item in catalogo}
        ids = [item["id_caracteristica"] for item in catalogo
               if ((item.get("campo_legado") and bool(r.get(item["campo_legado"])))
                   or item["codigo"] in selecionadas)]
        faixas = {}
        if ids:
            placeholders = ",".join("?" for _ in ids)
            for faixa in _rows(c.execute(
                f"SELECT * FROM Mapa_Caracteristicas_Faixas WHERE id_caracteristica IN ({placeholders}) "
                "ORDER BY idade_min_anos,idade_max_anos,ordem", ids
            )):
                faixas.setdefault(faixa["id_caracteristica"], []).append(faixa)
    idade_anos = nc.parse_num(r.get("idade_anos"))
    idade_meses = nc.parse_num(r.get("idade_meses"))
    # O campo idade_anos representa anos completos. Meses só complementam
    # quando o registro ainda não possui a idade em anos (ex.: lactentes).
    idade = idade_anos if idade_anos is not None else (
        idade_meses / 12 if idade_meses is not None else None
    )
    saida = []
    for id_item in ids:
        item = dict(por_id[id_item])
        opcoes = faixas.get(id_item, [])
        faixa = next((
            f for f in opcoes
            if idade is not None and f["idade_min_anos"] <= idade <= f["idade_max_anos"]
        ), None)
        item["idade_paciente_anos"] = idade
        item["faixa"] = dict(faixa) if faixa else None
        saida.append(item)
    return saida


def recomendacoes_caracteristicas(db_path, registro):
    """Retorna recomendações por idade e subtipo clínico, sem gravar metas."""
    registro = dict(registro or {})
    resolvidas = caracteristicas_selecionadas(db_path, registro)
    drc_marcada = any(item.get("codigo") == "drc" for item in resolvidas)
    tipo_dm = str(registro.get("tipo_dm") or "").strip().casefold().replace(" ", "")
    recomendacoes = []
    for item in resolvidas:
        faixa = item.get("faixa")
        idade = item.get("idade_paciente_anos")
        if item.get("codigo") == "dm":
            if tipo_dm == "gestacional":
                abnt_dmg = (
                    "AMERICAN DIABETES ASSOCIATION PROFESSIONAL PRACTICE COMMITTEE FOR DIABETES. "
                    "15. Management of Diabetes in Pregnancy: Standards of Care in Diabetes—2027. "
                    "Diabetes Care, v. 50, Supplement 1, p. S362–S382, 2027. DOI: 10.2337/dc27-S015."
                )
                recomendacoes.append({
                    "sigla": "DMG", "nome": "Diabetes mellitus gestacional",
                    "idade_paciente_anos": idade, "faixa_etaria": "Gestação",
                    "mensagem": (
                        "Distribuir carboidratos ao longo do dia, priorizar alimentos in natura e fibras "
                        "e monitorar a glicemia; evitar restrição severa de carboidratos. "
                        "Mínimos na gestação: 175 g de carboidratos, 71 g de proteínas e 28 g de fibras/dia; "
                        "individualizar energia e ganho ponderal."
                    ),
                    "citacao": "(ADA, 2027)", "referencia_abnt": abnt_dmg,
                    "referencia_url": "https://doi.org/10.2337/dc27-S015",
                    "legenda": "Terapia nutricional individualizada para diabetes gestacional.",
                    "valores": {
                        "Carboidratos": "≥ 175 g/dia",
                        "Proteínas": "≥ 71 g/dia",
                        "Fibras": "28 g/dia",
                    },
                })
                continue
            if tipo_dm not in ("tipo1", "tipo2"):
                recomendacoes.append({
                    "sigla": item["sigla"], "nome": item["nome"],
                    "idade_paciente_anos": idade, "faixa_etaria": None,
                    "mensagem": "Selecione o subtipo de diabetes para exibir a orientação correspondente.",
                    "citacao": None, "referencia_abnt": None, "referencia_url": None,
                    "legenda": item.get("legenda") or "", "valores": {},
                })
                continue
            if tipo_dm == "tipo1":
                abnt_dm1 = (
                    "CAMPOS, Tarcila Ferraz de et al. Terapia nutricional no diabetes tipo 1. "
                    "Diretriz Oficial da Sociedade Brasileira de Diabetes: edição 2026. "
                    "Última revisão em 28 maio 2024. DOI: 10.29327/5412848.2024-4."
                )
                recomendacoes.append({
                    "sigla": "DM1", "nome": "Diabetes mellitus tipo 1",
                    "idade_paciente_anos": idade, "faixa_etaria": None,
                    "mensagem": (
                        "Individualizar carboidratos e sincronizar a alimentação com a insulinoterapia; "
                        "priorizar fontes ricas em fibras."
                    ),
                    "citacao": "(SBD, ed. 2026; revisão 2024)",
                    "referencia_abnt": abnt_dm1,
                    "referencia_url": "https://diretriz.diabetes.org.br/terapia-nutricional-no-diabetes-tipo-1/",
                    "legenda": "Recomendação específica para DM1; carboidratos devem ser individualizados e integrados à insulinoterapia.",
                    "valores": {},
                })
                continue
            if tipo_dm == "tipo2" and idade is not None and idade < 18:
                abnt_dm2 = (
                    "SOCIEDADE BRASILEIRA DE DIABETES. Terapia nutricional no pré-diabetes e no diabetes mellitus tipo 2. "
                    "Diretriz Oficial da Sociedade Brasileira de Diabetes. DOI: 10.29327/5238993.2023-8."
                )
                recomendacoes.append({
                    "sigla": "DM2", "nome": "Diabetes mellitus tipo 2",
                    "idade_paciente_anos": idade, "faixa_etaria": None,
                    "mensagem": (
                        "Em pediatria, individualizar o plano e as metas com a equipe de diabetes pediátrico; "
                        "não extrapolar valores de adultos."
                    ),
                    "citacao": None, "referencia_abnt": abnt_dm2,
                    "referencia_url": "https://diretriz.diabetes.org.br/terapia-nutricional-no-pre-diabetes-e-no-diabetes-mellitus-tipo-2/",
                    "legenda": "Sem faixa numérica pediátrica automática para DM2 neste catálogo.",
                    "valores": {},
                })
                continue
        if item.get("codigo") == "drc":
            modalidade = str(registro.get("modalidade_drc") or "").strip().casefold()
            rotulos_modalidade = {
                "conservador": "tratamento conservador, sem diálise",
                "hemodialise": "hemodiálise",
                "peritoneal": "diálise peritoneal",
            }
            if modalidade in rotulos_modalidade:
                item["legenda"] = (
                    str(item.get("legenda") or "").rstrip()
                    + f" Modalidade registrada: {rotulos_modalidade[modalidade]}."
                )
            elif modalidade == "nao_informada":
                item["legenda"] = (
                    str(item.get("legenda") or "").rstrip()
                    + " Modalidade de tratamento não informada: confirmar se está em tratamento conservador, "
                    "hemodiálise ou diálise peritoneal antes de aplicar condutas específicas."
                )
        if not faixa:
            orientacoes_sem_faixa = {
                "has": {
                    "mensagem": (
                        "Priorizar padrão DASH; limitar sódio a menos de 2 g/dia e "
                        "individualizar potássio conforme TFGe e potassemia."
                    ),
                    "citacao": "(Diretriz Brasileira de Hipertensão, 2025)",
                    "referencia_abnt": (
                        "BRANDÃO, Andréa Araujo et al. Diretriz Brasileira de Hipertensão Arterial – 2025. "
                        "Arquivos Brasileiros de Cardiologia, v. 122, n. 9, e20250624, 2025. "
                        "DOI: 10.36660/abc.20250624."
                    ),
                    "referencia_url": "https://doi.org/10.36660/abc.20250624",
                },
                "laxativa": {
                    "mensagem": (
                        "Orientação geral: ajustar fibras e líquidos conforme causa, tolerância e contraindicações."
                    ),
                },
                "constipante": {
                    "mensagem": "Ajustar fibras e líquidos à causa da diarreia e ao estado de hidratação.",
                },
                "drc": {
                    "mensagem": (
                        "Individualizar energia e proteína conforme estágio, TFGe, albuminúria e modalidade de tratamento."
                    ),
                    "citacao": "(KDIGO, 2024)",
                    "referencia_abnt": (
                        "KIDNEY DISEASE: IMPROVING GLOBAL OUTCOMES (KDIGO) CKD WORK GROUP. "
                        "KDIGO 2024 Clinical Practice Guideline for the Evaluation and Management of Chronic Kidney Disease. "
                        "Kidney International, v. 105, n. 4S, p. S117-S314, 2024."
                    ),
                    "referencia_url": "https://kdigo.org/guidelines/ckd-evaluation-and-management/",
                },
                "itu": {
                    "mensagem": (
                        "Na prevenção de recorrência de cistite (cistite recorrente), maior ingestão de água "
                        "pode ser considerada em mulheres pré-menopáusicas com baixa ingestão. "
                        "Não é tratamento da ITU aguda. (ESPEN, 2021)"
                    ),
                    "citacao": "(EAU, 2026; ESPEN, 2021)",
                    "referencia_abnt": (
                        "EUROPEAN ASSOCIATION OF UROLOGY. EAU Guidelines on Urological Infections. Arnhem: EAU, 2026. "
                        "THIBAULT, R. et al. ESPEN guideline on hospital nutrition. Clinical Nutrition, "
                        "v. 40, n. 12, p. 5684-5709, 2021. DOI: 10.1016/j.clnu.2021.09.039."
                    ),
                    "referencia_url": "https://uroweb.org/guidelines/urological-infections",
                },
                "dm": {
                    "mensagem": (
                        "Distribuir carboidratos ao longo do dia, priorizar alimentos in natura e fibras "
                        "e individualizar as metas conforme o tratamento."
                    ),
                },
            }
            dados_recomendacao = orientacoes_sem_faixa.get(item.get("codigo"), {})
            mensagem = dados_recomendacao.get(
                "mensagem", "Individualizar conforme idade e condição clínica."
            )
            recomendacoes.append({
                "sigla": item["sigla"], "nome": item["nome"],
                "idade_paciente_anos": item["idade_paciente_anos"],
                "faixa_etaria": None, "mensagem": mensagem,
                "citacao": dados_recomendacao.get("citacao"),
                "referencia_abnt": dados_recomendacao.get("referencia_abnt"),
                "referencia_url": dados_recomendacao.get("referencia_url"),
                "legenda": item.get("legenda") or "",
                "valores": {},
            })
            continue
        idade_txt = f'{faixa["idade_min_anos"]:g}–{faixa["idade_max_anos"]:g} anos'
        valores = {}
        for chave, rotulo in (
            ("kcal", "Energia"), ("proteina", "Proteína"),
            ("carboidrato", "Carboidratos"), ("fibras", "Fibras"),
        ):
            # Em presença de DRC, não exibir a faixa proteica geral do DM:
            # a avaliação renal específica é exibida no PEP e depende de estágio/modalidade.
            if drc_marcada and item["codigo"] == "dm" and chave == "proteina":
                continue
            minimo, maximo = faixa.get(f"{chave}_min"), faixa.get(f"{chave}_max")
            if minimo is None and maximo is None:
                continue
            if minimo is not None and maximo is not None:
                intervalo = f"{minimo:g}" if minimo == maximo else f"{minimo:g}–{maximo:g}"
                valor = f"{intervalo} {faixa.get(f'{chave}_unidade') or ''}".strip()
            elif minimo is not None:
                valor = f"≥ {minimo:g} {faixa.get(f'{chave}_unidade') or ''}".strip()
            else:
                valor = f"≤ {maximo:g} {faixa.get(f'{chave}_unidade') or ''}".strip()
            valores[rotulo] = valor
        legendas = []
        if item.get("legenda"):
            legendas.append("Orientação geral: " + str(item["legenda"]))
        if faixa.get("legenda"):
            legendas.append("Orientação da faixa etária: " + str(faixa["legenda"]))
        mensagem = " ".join(legendas)
        orientacoes_resumidas = {
            "has": "Priorizar padrão DASH; limitar sódio a menos de 2 g/dia; individualizar potássio conforme TFGe e potassemia.",
            "laxativa": "Ajustar fibras e líquidos conforme causa, tolerância e contraindicações.",
            "constipante": "Adaptar fibras e líquidos à causa da diarreia e ao estado de hidratação.",
            "drc": "Individualizar energia e proteína conforme estágio, TFGe, albuminúria e modalidade de tratamento.",
            "itu": (
                "Na prevenção de cistite recorrente (prevenção de recorrência), maior ingestão de água "
                "pode ser considerada em mulheres pré-menopáusicas com baixa ingestão. "
                "Não é tratamento da ITU aguda. (ESPEN, 2021)"
            ),
        }
        if item.get("codigo") in orientacoes_resumidas:
            mensagem = orientacoes_resumidas[item["codigo"]]
        elif item.get("codigo") == "dm" and idade is not None and idade >= 65:
            mensagem = (
                "Em idosos, 30 kcal/kg/dia e ≥1 g proteína/kg/dia são referências geriátricas; "
                "proteína não é uma meta específica do diabetes."
            )
        elif item.get("codigo") == "dm":
            mensagem = (
                "Distribuir carboidratos ao longo do dia, priorizar alimentos in natura e fibras "
                "e individualizar as metas conforme o tratamento."
            )
        if drc_marcada and item["codigo"] == "dm":
            mensagem = mensagem.replace(
                "Com função renal preservada, a SBD recomenda proteína entre 1,0–1,5 g/kg/dia.",
                "A faixa de proteína da SBD para função renal preservada foi omitida devido à DRC marcada."
            )
            mensagem = mensagem.replace(
                "proteína deve ser pelo menos 1,0 g/kg/dia, também individualizada.",
                "a referência proteica geral da ESPEN para idosos foi omitida devido à DRC marcada."
            )
            mensagem = (mensagem + " " if mensagem else "") + (
                "A faixa geral de proteína para diabetes ou envelhecimento foi omitida devido à DRC marcada. "
                "Use a avaliação renal específica após classificar estágio, TFGe, albuminúria e modalidade de tratamento."
            )
        recomendacoes.append({
            "sigla": item["sigla"], "nome": item["nome"],
            "idade_paciente_anos": item["idade_paciente_anos"],
            "faixa_etaria": idade_txt, "mensagem": mensagem,
            "citacao": faixa.get("referencia_citacao"), "referencia_abnt": faixa.get("referencia_abnt"),
            "referencia_url": faixa.get("referencia_url"), "legenda": item.get("legenda") or "",
            "valores": valores,
        })
    return recomendacoes


# --------------------------------------------------------------------- inicialização


def inicializar(db_path):
    """Cria as tabelas do Mapa (se faltarem) e semeia setor, módulos e suplementos iniciais."""
    with closing(conectar(db_path)) as c:
        c.executescript(_SCHEMA)
        # Bancos criados antes das condutas de alta não têm a coluna `condicoes` (CREATE IF NOT EXISTS não a adiciona).
        colunas_setor = {r["name"] for r in c.execute("PRAGMA table_info(Mapa_Setores)")}
        for nome, tipo in (("sigla", "TEXT"), ("grupo", "TEXT DEFAULT 'Outros'"),
                           ("ordem_apresentacao", "INTEGER DEFAULT 999")):
            if nome not in colunas_setor:
                c.execute(f"ALTER TABLE Mapa_Setores ADD COLUMN {nome} {tipo}")
        colunas = {r["name"] for r in c.execute("PRAGMA table_info(Mapa_Registros)")}
        for nome, tipo in (
            ("antropometria_nao_realizada", "INTEGER NOT NULL DEFAULT 0"),
            ("motivo_antropometria_nao_realizada", "TEXT"),
            ("itu", "INTEGER NOT NULL DEFAULT 0"),
            ("caracteristicas_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("alergias_intolerancias", "TEXT"),
        ):
            if nome not in colunas:
                c.execute(f"ALTER TABLE Mapa_Registros ADD COLUMN {nome} {tipo}")
        for nome in ("aj_origem", "pp_origem", "pb_origem"):
            if nome not in colunas:
                c.execute(f"ALTER TABLE Mapa_Registros ADD COLUMN {nome} TEXT")
        if "condicoes" not in colunas:
            c.execute("ALTER TABLE Mapa_Registros ADD COLUMN condicoes TEXT")
        for nome, tipo in (
            ("nrs2002_json", "TEXT"), ("nrs2002_classificacao", "TEXT"),
            ("avaliacao_json", "TEXT"), ("avaliacao_classificacao", "TEXT"),
            ("pediatria_oms_json", "TEXT"), ("escalas_visita_json", "TEXT"),
        ):
            if nome not in colunas:
                c.execute(f"ALTER TABLE Mapa_Registros ADD COLUMN {nome} {tipo}")
        for nome, tipo in (("meta_kcal", "REAL"), ("meta_kcal_metodo", "TEXT"), ("meta_kcal_fator", "REAL"),
                           ("meta_kcal_percentual_gordura", "REAL"), ("dri_pal", "TEXT"),
                           ("dri_condicao_reprodutiva", "TEXT"), ("dri_semanas_gestacao", "REAL"),
                           ("dri_imc_pre_gestacional", "TEXT"), ("dri_meses_posparto", "INTEGER"),
                           ("dri_tipo_amamentacao", "TEXT"), ("meta_proteina_g", "REAL"),
                           ("meta_fibras_g", "REAL"), ("meta_hidrica_ml", "REAL"),
                           ("dva", "INTEGER"), ("tipo_dieta", "TEXT"), ("peso_medido_em", "TEXT"),
                           ("tipo_dm", "TEXT"), ("modalidade_drc", "TEXT")):
            if nome not in colunas:
                c.execute(f"ALTER TABLE Mapa_Registros ADD COLUMN {nome} {tipo}")
        for nome, tipo in (("alta_em", "TEXT"), ("alta_por", "TEXT"), ("alta_motivo", "TEXT")):
            if nome not in colunas:
                c.execute(f"ALTER TABLE Mapa_Registros ADD COLUMN {nome} {tipo}")
        colunas_catalogo = {r["name"] for r in c.execute("PRAGMA table_info(Mapa_Suplementos)")}
        for nome, tipo in (("osmolaridade_ref", "REAL"), ("fibra_g_100", "REAL"), ("tipo_fibra", "TEXT"), ("descricao_fibra", "TEXT"), ("fonte_fibra", "TEXT"), ("unidade_osmolaridade", "TEXT DEFAULT 'mOsm/L'"),
                           ("dose_ref", "REAL"), ("unidade_dose_ref", "TEXT"),
                           ("volume_final_ref_ml", "REAL"), ("agua_recomendada_ml", "REAL"),
                           ("fonte_osmolaridade", "TEXT"), ("classificacao_nutricional", "TEXT"),
                           ("grau_hidrolise", "TEXT"), ("proteinas_hidrolisadas", "TEXT"),
                           ("fonte_classificacao", "TEXT"), ("tipo_formula", "TEXT"),
                           ("gramas_por_medida", "REAL"), ("rotulo_medida", "TEXT"),
                           ("fabricante", "TEXT"), ("apresentacao", "TEXT"), ("fonte_ficha", "TEXT"),
                           ("url_ficha", "TEXT"), ("consultado_em", "TEXT"), ("versao_ficha", "TEXT"),
                           ("preco_fonte", "TEXT"), ("preco_vigente_em", "TEXT")):
            if nome not in colunas_catalogo:
                c.execute(f"ALTER TABLE Mapa_Suplementos ADD COLUMN {nome} {tipo}")
        colunas_sup = {r["name"] for r in c.execute("PRAGMA table_info(Mapa_Registro_Suplementos)")}
        for nome, tipo in (("volume_inicial_ml", "REAL"), ("meta_ml_oferta", "REAL"),
                           ("incremento_diario_ml", "REAL"), ("data_inicio_evolucao", "TEXT"),
                           ("ml_oferta", "REAL"), ("agua_ml", "REAL"),
                           ("refeicoes_json", "TEXT DEFAULT '[]'"), ("preparacoes_json", "TEXT DEFAULT '[]'"), ("batido_fruta", "INTEGER DEFAULT 0"),
                           ("kcal_100", "REAL"), ("ptn_100", "REAL"), ("lip_100", "REAL"),
                           ("carb_100", "REAL"), ("sod_100", "REAL"), ("ficha_observacao", "TEXT"),
                           ("ficha_snapshot_em", "TEXT"), ("osmolaridade_ref", "REAL"),
                           ("unidade_osmolaridade", "TEXT"), ("dose_ref", "REAL"),
                           ("unidade_dose_ref", "TEXT"), ("volume_final_ref_ml", "REAL"),
                           ("agua_recomendada_ml", "REAL"), ("fonte_osmolaridade", "TEXT"),
                           ("classificacao_nutricional", "TEXT"), ("grau_hidrolise", "TEXT"),
                           ("proteinas_hidrolisadas", "TEXT"), ("fonte_classificacao", "TEXT"),
                           ("tipo_formula", "TEXT"), ("fibra_g_100", "REAL"), ("tipo_fibra", "TEXT"),
                           ("descricao_fibra", "TEXT"), ("fonte_fibra", "TEXT"),
                           ("gramas_por_medida", "REAL"), ("rotulo_medida", "TEXT"),
                           ("progressao_autorizada", "INTEGER DEFAULT 0"), ("volume_anterior_ml", "REAL"),
                           ("motivo_regressao", "TEXT"), ("motivo_substituicao", "TEXT"),
                           ("suplemento_anterior", "TEXT"),
                           ("fabricante_snapshot", "TEXT"), ("apresentacao_snapshot", "TEXT"),
                           ("preco_embalagem_snapshot", "REAL"), ("emb_qtd_snapshot", "REAL"),
                           ("emb_un_snapshot", "TEXT"), ("fonte_ficha_snapshot", "TEXT"),
                           ("url_ficha_snapshot", "TEXT"), ("consultado_em_snapshot", "TEXT"),
                           ("versao_ficha_snapshot", "TEXT"), ("preco_fonte_snapshot", "TEXT"),
                           ("preco_vigente_em_snapshot", "TEXT")):
            if nome not in colunas_sup:
                c.execute(f"ALTER TABLE Mapa_Registro_Suplementos ADD COLUMN {nome} {tipo}")
        # Pacientes pertence ao programa principal; garante existência em bancos novos.
        c.execute("""CREATE TABLE IF NOT EXISTS Pacientes (
            id_paciente INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL,
            data_nascimento TEXT, sexo TEXT)""")
        # Cadastro inicial dos setores reais: migração aditiva, idempotente e sem apagar
        # setores/leitos já utilizados. A ordem pode ser personalizada depois pelo usuário.
        seed_setores = c.execute("SELECT valor FROM Mapa_Config WHERE chave='seed_mapa_setores_v1'").fetchone()
        if not seed_setores:
            for ordem, (grupo, nome, sigla, inicio, fim) in enumerate(SETORES_PADRAO):
                setor = c.execute("SELECT id_setor FROM Mapa_Setores WHERE nome=?", (nome,)).fetchone()
                if setor:
                    id_setor = setor["id_setor"]
                    c.execute("UPDATE Mapa_Setores SET sigla=?, grupo=?, ordem_apresentacao=? "
                              "WHERE id_setor=? AND (sigla IS NULL OR sigla='' OR grupo IS NULL OR grupo='Outros')",
                              (sigla, grupo, ordem, id_setor))
                else:
                    cur = c.execute("INSERT INTO Mapa_Setores (nome, sigla, grupo, ordem_apresentacao) "
                                    "VALUES (?,?,?,?)", (nome, sigla, grupo, ordem))
                    id_setor = cur.lastrowid
                for numero in range(inicio, fim + 1):
                    codigo = str(numero)
                    existe = c.execute("SELECT 1 FROM Mapa_Leitos WHERE id_setor=? AND codigo=?",
                                       (id_setor, codigo)).fetchone()
                    if not existe:
                        c.execute("INSERT INTO Mapa_Leitos (id_setor, codigo, ordem, ativo) "
                                  "VALUES (?,?,?,1)", (id_setor, codigo, numero - inicio))
            # O antigo setor genérico vazio não deve poluir a lista inicial; se tiver leitos,
            # permanece ativo para preservar o histórico existente.
            c.execute("UPDATE Mapa_Setores SET ativo=0 WHERE nome='Setor geral' AND NOT EXISTS "
                      "(SELECT 1 FROM Mapa_Leitos L WHERE L.id_setor=Mapa_Setores.id_setor)")
            outros = _rows(c.execute("SELECT id_setor FROM Mapa_Setores WHERE grupo='Outros' "
                                     "ORDER BY ordem_apresentacao, nome"))
            for pos, item in enumerate(outros, start=1000):
                c.execute("UPDATE Mapa_Setores SET ordem_apresentacao=? WHERE id_setor=?",
                          (pos, item["id_setor"]))
            c.execute("INSERT INTO Mapa_Config (chave, valor) VALUES ('seed_mapa_setores_v1', '1')")
        if c.execute("SELECT COUNT(*) FROM Mapa_Setores").fetchone()[0] == 0:
            c.execute("INSERT INTO Mapa_Setores (nome, grupo, ordem_apresentacao) VALUES (?, 'Outros', 1000)",
                      ("Setor geral",))
        if c.execute("SELECT COUNT(*) FROM Mapa_Modulos").fetchone()[0] == 0:
            for i, nome in enumerate(MODULOS_PADRAO):
                c.execute("INSERT INTO Mapa_Modulos (nome, ordem) VALUES (?, ?)", (nome, i))
        else:
            # Evoluções do catálogo adicionam módulos sem apagar nem reordenar os existentes.
            for nome in MODULOS_PADRAO:
                if not c.execute("SELECT 1 FROM Mapa_Modulos WHERE nome=?", (nome,)).fetchone():
                    ordem = c.execute("SELECT COALESCE(MAX(ordem), -1) + 1 FROM Mapa_Modulos").fetchone()[0]
                    c.execute("INSERT INTO Mapa_Modulos (nome, ordem) VALUES (?, ?)", (nome, ordem))
        ja = c.execute("SELECT valor FROM Mapa_Config WHERE chave='seed_suplementos'").fetchone()
        if not ja:
            if c.execute("SELECT COUNT(*) FROM Mapa_Suplementos").fetchone()[0] == 0:
                for nome, modulo in SUPLEMENTOS_INICIAIS:
                    c.execute(
                        "INSERT INTO Mapa_Suplementos (nome, modulo, observacao) VALUES (?, ?, ?)",
                        (nome, modulo, NOTA_SEED))
            c.execute("INSERT INTO Mapa_Config (chave, valor) VALUES ('seed_suplementos', '1')")
        # Seed aditivo e idempotente: não sobrescreve fichas já cadastradas pelo serviço.
        versao = c.execute("SELECT valor FROM Mapa_Config WHERE chave='seed_suplementos_catalogo_v2'").fetchone()
        if not versao:
            fonte = ("Produto identificado no catálogo oficial Abbott Brasil. Ficha técnica da apresentação "
                     "não cadastrada; preencher composição e porção a partir do rótulo/ficha vigente antes "
                     "de calcular. https://www.abbottbrasil.com.br/produtos/para-profissionais/nutricao.html")
            for nome, modulo in SUPLEMENTOS_COMPLEMENTARES:
                existe = c.execute("SELECT 1 FROM Mapa_Suplementos WHERE LOWER(nome)=LOWER(?)", (nome,)).fetchone()
                if not existe:
                    c.execute("INSERT INTO Mapa_Suplementos (nome, modulo, observacao) VALUES (?,?,?)",
                              (nome, modulo, fonte))
            for nome, modulo, kcal, ptn, lip, carb, sod, url in SUPLEMENTOS_ENTERAIS_COMPLEMENTARES:
                existe = c.execute("SELECT 1 FROM Mapa_Suplementos WHERE LOWER(nome)=LOWER(?)", (nome,)).fetchone()
                if not existe:
                    observacao = ("Fonte oficial do fabricante. Composição por 100 mL transcrita da ficha/rótulo vigente."
                                  if kcal is not None else
                                  "Produto identificado como fórmula para nutrição enteral pelo fabricante; ficha nutricional específica pendente.")
                    observacao += " " + url
                    c.execute("""INSERT INTO Mapa_Suplementos
                                 (nome, modulo, kcal_100, ptn_100, lip_100, carb_100, sod_100, observacao)
                                 VALUES (?,?,?,?,?,?,?,?)""",
                              (nome, modulo, kcal, ptn, lip, carb, sod, observacao))
            c.execute("INSERT INTO Mapa_Config (chave, valor) VALUES ('seed_suplementos_catalogo_v2', '1')")
        # Corrige apenas a composição antiga conhecida da ficha Nutrison Energy 1.5.
        # Se o profissional já cadastrou outros valores, eles são preservados.
        versao_v3 = c.execute("SELECT valor FROM Mapa_Config WHERE chave='seed_suplementos_catalogo_v3'").fetchone()
        if not versao_v3:
            antiga = c.execute("""SELECT id_suplemento FROM Mapa_Suplementos
                                  WHERE nome='Nutrison Energy 1.5' AND
                                  kcal_100=151 AND ptn_100=6 AND lip_100=5.6 AND carb_100=19 AND sod_100=128""").fetchone()
            if antiga:
                c.execute("""UPDATE Mapa_Suplementos SET kcal_100=149, ptn_100=6, lip_100=5.8,
                             carb_100=18, sod_100=134, observacao=?
                             WHERE id_suplemento=?""",
                          ("Fonte oficial do fabricante. Composição por 100 mL atualizada conforme ficha vigente. "
                           "https://danonenutricia.com.br/produtos/details/nutrison-energy-15",
                           antiga["id_suplemento"]))
            c.execute("INSERT INTO Mapa_Config (chave, valor) VALUES ('seed_suplementos_catalogo_v3', '1')")
        versao_v4 = c.execute("SELECT valor FROM Mapa_Config WHERE chave='seed_suplementos_catalogo_v4'").fetchone()
        if not versao_v4:
            # Glucerna tem indicação registrada para uso oral e enteral; preserva módulos editados.
            for nome in ("Glucerna", "Glucerna SR"):
                c.execute("UPDATE Mapa_Suplementos SET modulo='Fórmula enteral e oral' "
                          "WHERE nome=? AND modulo='Fórmula para diabetes'", (nome,))
            for nome, modulo, kcal, ptn, lip, carb, sod, url in SUPLEMENTOS_DUAS_VIAS_COMPLEMENTARES:
                existe = c.execute("SELECT 1 FROM Mapa_Suplementos WHERE LOWER(nome)=LOWER(?)", (nome,)).fetchone()
                if not existe:
                    observacao = ("Fonte oficial do fabricante. Composição por 100 mL transcrita da ficha vigente."
                                  if kcal is not None else
                                  "Produto identificado pelo fabricante para uso oral e enteral; ficha nutricional específica pendente.")
                    observacao += " " + url
                    c.execute("""INSERT INTO Mapa_Suplementos
                                 (nome, modulo, kcal_100, ptn_100, lip_100, carb_100, sod_100, observacao)
                                 VALUES (?,?,?,?,?,?,?,?)""",
                              (nome, modulo, kcal, ptn, lip, carb, sod, observacao))
            c.execute("INSERT INTO Mapa_Config (chave, valor) VALUES ('seed_suplementos_catalogo_v4', '1')")
        fonte_doc, local_doc, referencia_doc = FONTE_CANDIDATOS_SUPLEMENTOS
        for nome_origem in CANDIDATOS_SUPLEMENTOS_PLANILHAS:
            c.execute(
                """INSERT OR IGNORE INTO Mapa_Suplemento_Candidatos
                   (nome_origem, fonte_documento, local_origem, referencia_origem)
                   VALUES (?, ?, ?, ?)""",
                (nome_origem, fonte_doc, local_doc, referencia_doc),
            )
        _seed_caracteristicas_nutricionais(c)
        _migrar_energia_geriatrica_seed(c)
        c.commit()


def obter_config(db_path, chave, padrao=None):
    with closing(conectar(db_path)) as c:
        r = c.execute("SELECT valor FROM Mapa_Config WHERE chave=?", (chave,)).fetchone()
    return r["valor"] if r else padrao


def salvar_config(db_path, chave, valor):
    with closing(conectar(db_path)) as c:
        c.execute("INSERT INTO Mapa_Config (chave, valor) VALUES (?, ?) "
                  "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (chave, str(valor)))
        c.commit()


# ------------------------------------------------------------------ setores e leitos


def listar_setores(db_path, apenas_ativos=True):
    with closing(conectar(db_path)) as c:
        q = ("SELECT * FROM Mapa_Setores" + (" WHERE ativo=1" if apenas_ativos else "")
             + " ORDER BY CASE grupo WHEN 'Internos' THEN 0 WHEN 'Externos' THEN 1 ELSE 2 END, "
               "ordem_apresentacao, nome")
        return _rows(c.execute(q))


def alterar_ordem_setor(db_path, id_setor, direcao):
    """Move setor para cima (-1) ou para baixo (+1) dentro do mesmo grupo."""
    if direcao not in (-1, 1):
        raise ValueError("Direção inválida.")
    with closing(conectar(db_path)) as c:
        atual = c.execute("SELECT id_setor, grupo, ordem_apresentacao FROM Mapa_Setores WHERE id_setor=?",
                          (id_setor,)).fetchone()
        if not atual:
            return False
        grupo = atual["grupo"] or "Outros"
        itens = _rows(c.execute(
            "SELECT id_setor, ordem_apresentacao FROM Mapa_Setores WHERE ativo=1 AND COALESCE(grupo,'Outros')=? "
            "ORDER BY ordem_apresentacao, nome", (grupo,)))
        pos = next(i for i, item in enumerate(itens) if item["id_setor"] == id_setor)
        destino = pos + direcao
        if destino < 0 or destino >= len(itens):
            return False
        outro = itens[destino]
        c.execute("UPDATE Mapa_Setores SET ordem_apresentacao=? WHERE id_setor=?",
                  (outro["ordem_apresentacao"], id_setor))
        c.execute("UPDATE Mapa_Setores SET ordem_apresentacao=? WHERE id_setor=?",
                  (atual["ordem_apresentacao"], outro["id_setor"]))
        c.commit()
        return True



def reordenar_leitos(db_path, id_setor, ids_ordenados):
    """Persiste a sequência dos leitos de um único setor, sem permitir transferências entre setores."""
    try:
        setor_id = int(id_setor)
        ids = [int(valor) for valor in ids_ordenados]
    except (TypeError, ValueError):
        raise ValueError("A ordem dos leitos contém identificadores inválidos.")
    if len(ids) != len(set(ids)):
        raise ValueError("Um leito não pode aparecer mais de uma vez na nova ordem.")
    with closing(conectar(db_path)) as c:
        atuais = [int(r["id_leito"]) for r in c.execute(
            "SELECT id_leito FROM Mapa_Leitos WHERE id_setor=? AND ativo=1 ORDER BY ordem, id_leito",
            (setor_id,),
        )]
        if not atuais:
            raise ValueError("O setor selecionado não possui leitos ativos.")
        if set(ids) != set(atuais) or len(ids) != len(atuais):
            raise ValueError("A nova ordem precisa conter exatamente os leitos ativos do mesmo setor.")
        c.executemany(
            "UPDATE Mapa_Leitos SET ordem=? WHERE id_leito=? AND id_setor=? AND ativo=1",
            ((posicao, id_leito, setor_id) for posicao, id_leito in enumerate(ids)),
        )
        c.commit()
    return True


def rotulo_setor(setor):
    """Rótulo amigável com sigla, mantendo o nome canônico para persistência."""
    nome = setor.get("nome", "")
    sigla = setor.get("sigla")
    return f"{nome} - {sigla}" if sigla else nome


def criar_setor(db_path, nome):
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("Informe o nome do setor.")
    with closing(conectar(db_path)) as c:
        ordem = c.execute("SELECT COALESCE(MAX(ordem_apresentacao), 999) + 1 "
                          "FROM Mapa_Setores WHERE COALESCE(grupo,'Outros')='Outros'").fetchone()[0]
        try:
            cur = c.execute("INSERT INTO Mapa_Setores (nome, grupo, ordem_apresentacao) VALUES (?, 'Outros', ?)",
                            (nome, ordem))
        except sqlite3.IntegrityError:
            raise ValueError("Já existe um setor com esse nome.")
        c.commit()
        return cur.lastrowid


@perf_monitor.medir_funcao()
def listar_leitos(db_path, id_setor=None, apenas_ativos=True):
    sql = ("SELECT L.*, S.nome AS setor FROM Mapa_Leitos L JOIN Mapa_Setores S "
           "ON S.id_setor = L.id_setor WHERE 1=1")
    par = []
    if id_setor:
        sql += " AND L.id_setor=?"
        par.append(id_setor)
    if apenas_ativos:
        sql += " AND L.ativo=1"
    sql += (" ORDER BY CASE S.grupo WHEN 'Internos' THEN 0 WHEN 'Externos' THEN 1 ELSE 2 END, "
            "S.ordem_apresentacao, S.nome, L.ordem, CAST(L.codigo AS INTEGER), L.codigo")
    with closing(conectar(db_path)) as c:
        return _rows(c.execute(sql, par))


def criar_leito(db_path, id_setor, codigo):
    codigo = (codigo or "").strip()
    if not codigo:
        raise ValueError("Informe o código do leito.")
    with closing(conectar(db_path)) as c:
        ordem = c.execute("SELECT COALESCE(MAX(ordem), 0) + 1 FROM Mapa_Leitos WHERE id_setor=?",
                          (id_setor,)).fetchone()[0]
        try:
            cur = c.execute("INSERT INTO Mapa_Leitos (id_setor, codigo, ordem) VALUES (?, ?, ?)",
                            (id_setor, codigo, ordem))
        except sqlite3.IntegrityError:
            raise ValueError(f"O leito '{codigo}' já existe neste setor.")
        c.commit()
        return cur.lastrowid


def criar_leitos_sequencia(db_path, id_setor, prefixo, inicio, fim, largura=2):
    """Cria leitos prefixo+número (ex.: 'L', 1..10 -> L01..L10). Devolve quantos foram criados."""
    if fim < inicio or fim - inicio > 500:
        raise ValueError("Intervalo inválido (máximo de 500 leitos por vez).")
    criados = 0
    for n in range(inicio, fim + 1):
        try:
            criar_leito(db_path, id_setor, f"{prefixo}{str(n).zfill(largura)}")
            criados += 1
        except ValueError:
            pass  # já existia
    return criados


def criar_leitos_intervalos(db_path, id_setor, intervalos):
    """Cria vários intervalos numéricos no mesmo setor, preservando códigos existentes.

    Cada faixa aceita até 500 leitos. As faixas podem ser descontínuas, por exemplo
    [(10, 15), (33, 46)]. Toda a operação é validada antes da gravação e executada
    em uma única transação.
    """
    normalizados = []
    for indice, faixa in enumerate(intervalos or [], 1):
        try:
            inicio_bruto, fim_bruto = faixa
            inicio_num = nc.parse_num(inicio_bruto)
            fim_num = nc.parse_num(fim_bruto)
            if (
                inicio_num is None or fim_num is None
                or not float(inicio_num).is_integer()
                or not float(fim_num).is_integer()
            ):
                raise ValueError
            inicio, fim = int(inicio_num), int(fim_num)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"Intervalo {indice} inválido; informe início e fim como números inteiros.")
        if inicio < 1 or fim < inicio:
            raise ValueError(f"Intervalo {indice} inválido; os números devem ser positivos e crescentes.")
        if fim - inicio + 1 > 500:
            raise ValueError(f"Intervalo {indice} ultrapassa o limite de 500 leitos.")
        normalizados.append((inicio, fim))
    if not normalizados:
        raise ValueError("Informe pelo menos um intervalo de leitos.")

    criados = 0
    with closing(conectar(db_path)) as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute(
            "SELECT 1 FROM Mapa_Setores WHERE id_setor=?", (id_setor,)
        ).fetchone():
            c.rollback()
            raise ValueError("O setor selecionado não existe mais.")
        ordem = c.execute(
            "SELECT COALESCE(MAX(ordem), 0) + 1 FROM Mapa_Leitos WHERE id_setor=?",
            (id_setor,),
        ).fetchone()[0]
        for inicio, fim in normalizados:
            for numero in range(inicio, fim + 1):
                codigo = str(numero)
                existe = c.execute(
                    "SELECT 1 FROM Mapa_Leitos WHERE id_setor=? AND codigo=?",
                    (id_setor, codigo),
                ).fetchone()
                if existe:
                    continue
                c.execute(
                    "INSERT INTO Mapa_Leitos (id_setor, codigo, ordem, ativo) VALUES (?, ?, ?, 1)",
                    (id_setor, codigo, ordem),
                )
                ordem += 1
                criados += 1
        c.commit()
    return criados


def alterar_leito_ativo(db_path, id_leito, ativo):
    with closing(conectar(db_path)) as c:
        c.execute("UPDATE Mapa_Leitos SET ativo=? WHERE id_leito=?", (1 if ativo else 0, id_leito))
        c.commit()


def remover_leito(db_path, id_leito):
    """Exclui leitos sem histórico; arquiva os usados sem alterar dados clínicos.

    Um leito com histórico só pode ser arquivado depois que seu último registro
    tiver alta. A numeração antiga permanece vinculada aos registros históricos.
    Retorna True quando a linha de cadastro é excluída fisicamente e False
    quando é apenas arquivada.
    """
    with closing(conectar(db_path)) as c:
        ultimo = c.execute(
            "SELECT id_registro, alta_em FROM Mapa_Registros "
            "WHERE id_leito=? ORDER BY data DESC, id_registro DESC LIMIT 1",
            (id_leito,),
        ).fetchone()
        if ultimo:
            if not ultimo["alta_em"]:
                raise ValueError(
                    "Este leito ainda possui um paciente sem alta registrada. "
                    "Transfira o paciente para o novo leito ou registre a alta antes de arquivar."
                )
            c.execute("UPDATE Mapa_Leitos SET ativo=0 WHERE id_leito=?", (id_leito,))
            c.commit()
            return False
        c.execute("DELETE FROM Mapa_Liberacoes WHERE id_leito=?", (id_leito,))
        c.execute("DELETE FROM Mapa_Leitos WHERE id_leito=?", (id_leito,))
        c.commit()
        return True


# ------------------------------------------------------------- módulos e suplementos


def listar_modulos(db_path):
    with closing(conectar(db_path)) as c:
        return [r["nome"] for r in c.execute("SELECT nome FROM Mapa_Modulos ORDER BY ordem, nome")]


def _chave_modulo(nome):
    """Normaliza espaços e caixa Unicode para comparar nomes em português."""
    return unicodedata.normalize("NFKC", str(nome or "")).strip().casefold()


def _buscar_modulo_equivalente(conexao, nome, excluir_id=None):
    """Localiza módulo equivalente sem depender do LOWER() limitado do SQLite."""
    chave = _chave_modulo(nome)
    if not chave:
        return None
    for modulo in conexao.execute("SELECT id_modulo, nome FROM Mapa_Modulos"):
        if excluir_id is not None and modulo["id_modulo"] == excluir_id:
            continue
        if _chave_modulo(modulo["nome"]) == chave:
            return modulo
    return None


def garantir_modulo(db_path, nome):
    """Garante a categoria no catálogo e retorna o nome canônico já cadastrado."""
    nome = (nome or "").strip()
    if not nome:
        return None
    with closing(conectar(db_path)) as c:
        existente = _buscar_modulo_equivalente(c, nome)
        if existente:
            return existente["nome"]
        ordem = c.execute("SELECT COALESCE(MAX(ordem), 0) + 1 FROM Mapa_Modulos").fetchone()[0]
        c.execute("INSERT INTO Mapa_Modulos (nome, ordem) VALUES (?, ?)", (nome, ordem))
        c.commit()
        return nome


def adicionar_modulo(db_path, nome):
    """Adiciona uma categoria ao catálogo, rejeitando nomes vazios ou repetidos."""
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("Informe o nome do módulo.")
    with closing(conectar(db_path)) as c:
        existente = _buscar_modulo_equivalente(c, nome)
        if existente:
            raise ValueError("Já existe um módulo com esse nome.")
        ordem = c.execute("SELECT COALESCE(MAX(ordem), -1) + 1 FROM Mapa_Modulos").fetchone()[0]
        c.execute("INSERT INTO Mapa_Modulos (nome, ordem) VALUES (?, ?)", (nome, ordem))
        c.commit()
    return nome


def renomear_modulo(db_path, nome_atual, novo_nome):
    """Renomeia a categoria e atualiza o catálogo sem alterar snapshots históricos."""
    nome_atual = (nome_atual or "").strip()
    novo_nome = (novo_nome or "").strip()
    if not nome_atual:
        raise ValueError("Selecione o módulo que deseja renomear.")
    if not novo_nome:
        raise ValueError("Informe o novo nome do módulo.")
    with closing(conectar(db_path)) as c:
        atual = c.execute(
            "SELECT id_modulo, nome FROM Mapa_Modulos WHERE nome=?", (nome_atual,)
        ).fetchone()
        if not atual:
            raise ValueError("O módulo selecionado não existe mais. Atualize a lista e tente novamente.")
        if atual["nome"] == novo_nome:
            return atual["nome"]
        duplicado = _buscar_modulo_equivalente(c, novo_nome, excluir_id=atual["id_modulo"])
        if duplicado:
            raise ValueError("Já existe outro módulo com esse nome.")
        nome_cadastrado = atual["nome"]
        c.execute("UPDATE Mapa_Modulos SET nome=? WHERE id_modulo=?", (novo_nome, atual["id_modulo"]))
        c.execute("UPDATE Mapa_Suplementos SET modulo=? WHERE modulo=?", (novo_nome, nome_cadastrado))
        c.commit()
    return novo_nome


def listar_suplementos(db_path, apenas_ativos=True, modulo=None):
    sql = "SELECT * FROM Mapa_Suplementos WHERE 1=1"
    par = []
    if apenas_ativos:
        sql += " AND ativo=1"
    if modulo:
        sql += " AND modulo=?"
        par.append(modulo)
    sql += " ORDER BY COALESCE(modulo, ''), nome"
    with closing(conectar(db_path)) as c:
        return _rows(c.execute(sql, par))


def suplemento_tem_dados(suplemento):
    """Indica se há dados técnicos/identificadores além do nome e da categoria sugerida.

    Notas automáticas de seed/cadastro pendente não contam como ficha técnica.
    O registro permanece no banco; a interface usa este critério para não exibir
    itens que ainda não podem ser administrados.
    """
    item = dict(suplemento or {})
    campos_numericos = (
        "preco", "emb_qtd", "kcal_100", "ptn_100", "lip_100", "carb_100",
        "sod_100", "osmolaridade_ref", "dose_ref", "volume_final_ref_ml",
        "agua_recomendada_ml", "fibra_g_100", "gramas_por_medida",
    )
    if any(item.get(campo) not in (None, "") for campo in campos_numericos):
        return True

    campos_textuais = (
        "fabricante", "apresentacao", "fonte_ficha", "url_ficha",
        "consultado_em", "versao_ficha", "preco_fonte", "preco_vigente_em",
        "rotulo_medida", "fonte_osmolaridade", "proteinas_hidrolisadas",
        "fonte_classificacao", "descricao_fibra", "fonte_fibra",
    )
    if any(str(item.get(campo) or "").strip() for campo in campos_textuais):
        return True

    observacao = str(item.get("observacao") or "").strip()
    observacoes_automaticas = (
        "Classificação inicial sugerida;",
        "Produto identificado no catálogo oficial",
        "Produto identificado como fórmula para nutrição enteral",
        "Produto identificado pelo fabricante para uso oral e enteral",
        "Cadastro criado a partir de denominação",
    )
    return bool(observacao and not observacao.startswith(observacoes_automaticas))


def listar_candidatos_suplementos(db_path):
    """Lista denominações de planilha sem presumir identidade ou composição."""
    with closing(conectar(db_path)) as c:
        return _rows(c.execute(
            """SELECT C.*, S.nome AS nome_vinculado
               FROM Mapa_Suplemento_Candidatos C
               LEFT JOIN Mapa_Suplementos S ON S.id_suplemento=C.id_suplemento
               ORDER BY CASE C.situacao WHEN 'pendente' THEN 0 ELSE 1 END,
                        C.nome_origem COLLATE NOCASE, C.nome_origem"""
        ))


def listar_aliases_suplemento(db_path, id_suplemento):
    """Retorna nomes de origem vinculados manualmente a um cadastro."""
    with closing(conectar(db_path)) as c:
        return _rows(c.execute(
            """SELECT nome_origem, fonte_documento, local_origem, referencia_origem,
                      motivo_resolucao, resolvido_em
               FROM Mapa_Suplemento_Candidatos
               WHERE id_suplemento=? AND situacao='alias_vinculado'
               ORDER BY nome_origem COLLATE NOCASE""",
            (id_suplemento,),
        ))


def criar_suplemento_pendente_por_candidato(db_path, id_candidato):
    """Cria cadastro inativo e vazio a partir de um nome de planilha revisado."""
    with closing(conectar(db_path)) as c:
        c.execute("BEGIN IMMEDIATE")
        candidato = c.execute(
            "SELECT * FROM Mapa_Suplemento_Candidatos WHERE id_candidato=?",
            (id_candidato,),
        ).fetchone()
        if not candidato:
            raise ValueError("Candidato não encontrado.")
        if candidato["situacao"] != "pendente":
            raise ValueError("Este candidato já foi revisado.")
        existente = c.execute(
            "SELECT id_suplemento FROM Mapa_Suplementos WHERE LOWER(TRIM(nome))=LOWER(TRIM(?))",
            (candidato["nome_origem"],),
        ).fetchone()
        if existente:
            raise ValueError(
                "Já existe um cadastro com este nome. Vincule o candidato ao cadastro existente "
                "somente após confirmar que fabricante e apresentação correspondem."
            )
        observacao = (
            "Cadastro criado a partir de denominação transcrita do inventário de planilhas. "
            "Ficha técnica, fabricante, apresentação, embalagem, composição e preço pendentes; "
            "manter inativo até conferência documental."
        )
        cursor = c.execute(
            """INSERT INTO Mapa_Suplementos
               (nome, modulo, ativo, observacao, classificacao_nutricional)
               VALUES (?, 'Outro', 0, ?, 'nao_informado')""",
            (candidato["nome_origem"], observacao),
        )
        id_suplemento = cursor.lastrowid
        c.execute(
            """UPDATE Mapa_Suplemento_Candidatos
               SET situacao='ficha_pendente', id_suplemento=?,
                   motivo_resolucao='Cadastro criado como ficha pendente.',
                   resolvido_em=CURRENT_TIMESTAMP
               WHERE id_candidato=?""",
            (id_suplemento, id_candidato),
        )
        c.commit()
        return id_suplemento


def vincular_candidato_suplemento(db_path, id_candidato, id_suplemento):
    """Vincula explicitamente uma denominação de planilha como alias do cadastro."""
    with closing(conectar(db_path)) as c:
        c.execute("BEGIN IMMEDIATE")
        candidato = c.execute(
            "SELECT * FROM Mapa_Suplemento_Candidatos WHERE id_candidato=?",
            (id_candidato,),
        ).fetchone()
        produto = c.execute(
            "SELECT id_suplemento FROM Mapa_Suplementos WHERE id_suplemento=?",
            (id_suplemento,),
        ).fetchone()
        if not candidato:
            raise ValueError("Candidato não encontrado.")
        if not produto:
            raise ValueError("Cadastro de suplemento não encontrado.")
        if candidato["situacao"] != "pendente":
            if candidato["situacao"] == "alias_vinculado" and candidato["id_suplemento"] == id_suplemento:
                return id_suplemento
            raise ValueError("Este candidato já foi revisado e não pode ser vinculado novamente.")
        c.execute(
            """UPDATE Mapa_Suplemento_Candidatos
               SET situacao='alias_vinculado', id_suplemento=?,
                   motivo_resolucao='Vínculo manual confirmado no catálogo.',
                   resolvido_em=CURRENT_TIMESTAMP
               WHERE id_candidato=?""",
            (id_suplemento, id_candidato),
        )
        c.commit()
        return id_suplemento


_NUM_SUP = ["preco", "emb_qtd", "kcal_100", "ptn_100", "lip_100", "carb_100", "sod_100",
            "osmolaridade_ref", "dose_ref", "volume_final_ref_ml", "agua_recomendada_ml", "fibra_g_100", "gramas_por_medida"]


def _data_ficha_iso(valor, campo):
    """Normaliza datas de procedência para ISO sem aceitar datas ambíguas."""
    texto = str(valor or "").strip()
    if not texto:
        return None
    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(texto, formato).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"'{campo}' deve estar em AAAA-MM-DD ou DD/MM/AAAA.")


def salvar_suplemento(db_path, d):
    """Insere (sem id_suplemento) ou atualiza. Números aceitam vírgula. Retorna o id.

    Em edições parciais, campos técnicos não enviados preservam o valor cadastrado.
    """
    d = dict(d)
    if d.get("id_suplemento"):
        with closing(conectar(db_path)) as consulta:
            existente = consulta.execute(
                "SELECT * FROM Mapa_Suplementos WHERE id_suplemento=?",
                (d["id_suplemento"],)).fetchone()
        if existente:
            d = {**dict(existente), **d}
    nome = (d.get("nome") or "").strip()
    if not nome:
        raise ValueError("Informe o nome do suplemento.")
    modulo = (d.get("modulo") or "").strip() or "Outro"
    valores = {}
    for k in _NUM_SUP:
        txt = d.get(k)
        v = nc.parse_num(txt)
        if txt not in (None, "") and v is None:
            raise ValueError(f"Valor inválido em '{k}'.")
        if v is not None and v < 0:
            raise ValueError(f"'{k}' não pode ser negativo.")
        valores[k] = v
    unidade_osm = (d.get("unidade_osmolaridade") or "mOsm/L").strip()
    if unidade_osm not in ("mOsm/L", "mOsm/kg"):
        raise ValueError("Unidade de osmolaridade inválida.")
    unidade_dose = (d.get("unidade_dose_ref") or "").strip().lower() or None
    if unidade_dose not in (None, "ml", "g"):
        raise ValueError("Unidade da dose de referência inválida.")
    if valores["dose_ref"] is not None and not unidade_dose:
        raise ValueError("Informe a unidade da dose de referência.")
    fonte_osm = (d.get("fonte_osmolaridade") or "").strip() or None
    fabricante = (d.get("fabricante") or "").strip() or None
    apresentacao = (d.get("apresentacao") or "").strip() or None
    fonte_ficha = (d.get("fonte_ficha") or "").strip() or None
    url_ficha = (d.get("url_ficha") or "").strip() or None
    if url_ficha and not re.match(r"^https?://", url_ficha, flags=re.IGNORECASE):
        raise ValueError("A URL da ficha técnica deve começar com http:// ou https://.")
    consultado_em = _data_ficha_iso(d.get("consultado_em"), "Data de consulta da ficha")
    versao_ficha = (d.get("versao_ficha") or "").strip() or None
    preco_fonte = (d.get("preco_fonte") or "").strip() or None
    preco_vigente_em = _data_ficha_iso(d.get("preco_vigente_em"), "Data de vigência do preço")
    classificacao = (d.get("classificacao_nutricional") or "nao_informado").strip()
    if classificacao not in ("polimerica", "oligomerica", "elementar", "modulo_nutriente", "formula_especifica", "nao_informado"):
        raise ValueError("Classificação nutricional inválida.")
    hidrolise = (d.get("grau_hidrolise") or "nao_informado").strip()
    if hidrolise not in ("proteina_intacta", "parcialmente_hidrolisada", "extensamente_hidrolisada", "aminoacidos_livres", "mista", "nao_informado"):
        raise ValueError("Grau de hidrólise inválido.")
    tipo_formula = (d.get("tipo_formula") or "nao_informado").strip()
    if tipo_formula not in ("fechada", "aberta", "nao_informado"):
        raise ValueError("Tipo de fórmula inválido.")
    proteinas_hidrolisadas = (d.get("proteinas_hidrolisadas") or "").strip() or None
    fonte_classificacao = (d.get("fonte_classificacao") or "").strip() or None
    tipo_fibra = (d.get("tipo_fibra") or "nao_informado").strip()
    if tipo_fibra not in ("soluvel", "insoluvel", "mista", "prebiotica", "outra", "nao_informado"):
        raise ValueError("Tipo de fibra inválido.")
    descricao_fibra = (d.get("descricao_fibra") or "").strip() or None
    fonte_fibra = (d.get("fonte_fibra") or "").strip() or None
    un = (d.get("emb_un") or "ml").strip().lower()
    if un not in ("ml", "g"):
        raise ValueError("A unidade da embalagem deve ser ml ou g.")
    if valores["gramas_por_medida"] is not None and un != "g":
        raise ValueError("A referência de gramas por medida só pode ser usada em suplementos cadastrados em gramas.")
    if valores["gramas_por_medida"] is not None and valores["gramas_por_medida"] <= 0:
        raise ValueError("A gramatura por medida deve ser maior que zero.")
    if valores["dose_ref"] is not None and unidade_dose != un:
        raise ValueError("A unidade da dose de referência deve corresponder à unidade do suplemento (g ou ml).")
    modulo = garantir_modulo(db_path, modulo) or modulo
    with closing(conectar(db_path)) as c:
        base = (nome, modulo, valores["preco"], valores["emb_qtd"], un, valores["kcal_100"],
                valores["ptn_100"], valores["lip_100"], valores["carb_100"], valores["sod_100"],
                (d.get("observacao") or "").strip(), valores["osmolaridade_ref"], unidade_osm,
                valores["dose_ref"], unidade_dose, valores["volume_final_ref_ml"],
                valores["agua_recomendada_ml"], fonte_osm, classificacao, hidrolise,
                proteinas_hidrolisadas, fonte_classificacao, tipo_formula, valores["fibra_g_100"],
                tipo_fibra, descricao_fibra, fonte_fibra, valores["gramas_por_medida"],
                (d.get("rotulo_medida") or "").strip() or None,
                fabricante, apresentacao, fonte_ficha, url_ficha, consultado_em, versao_ficha,
                preco_fonte, preco_vigente_em)
        if d.get("id_suplemento"):
            c.execute("""UPDATE Mapa_Suplementos SET nome=?, modulo=?, preco=?, emb_qtd=?, emb_un=?,
                         kcal_100=?, ptn_100=?, lip_100=?, carb_100=?, sod_100=?, observacao=?,
                         osmolaridade_ref=?, unidade_osmolaridade=?, dose_ref=?, unidade_dose_ref=?,
                         volume_final_ref_ml=?, agua_recomendada_ml=?, fonte_osmolaridade=?, classificacao_nutricional=?,
                         grau_hidrolise=?, proteinas_hidrolisadas=?, fonte_classificacao=?, tipo_formula=?,
                         fibra_g_100=?, tipo_fibra=?, descricao_fibra=?, fonte_fibra=?,
                         gramas_por_medida=?, rotulo_medida=?, fabricante=?, apresentacao=?,
                         fonte_ficha=?, url_ficha=?, consultado_em=?, versao_ficha=?,
                         preco_fonte=?, preco_vigente_em=?
                         WHERE id_suplemento=?""", base + (d["id_suplemento"],))
            novo = d["id_suplemento"]
        else:
            cur = c.execute("""INSERT INTO Mapa_Suplementos (nome, modulo, preco, emb_qtd, emb_un, kcal_100,
                               ptn_100, lip_100, carb_100, sod_100, observacao, osmolaridade_ref,
                               unidade_osmolaridade, dose_ref, unidade_dose_ref, volume_final_ref_ml,
                               agua_recomendada_ml, fonte_osmolaridade, classificacao_nutricional, grau_hidrolise, proteinas_hidrolisadas,
                               fonte_classificacao, tipo_formula, fibra_g_100, tipo_fibra, descricao_fibra, fonte_fibra,
                               gramas_por_medida, rotulo_medida, fabricante, apresentacao, fonte_ficha,
                               url_ficha, consultado_em, versao_ficha, preco_fonte, preco_vigente_em)
                               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            base)
            novo = cur.lastrowid
        c.commit()
        return novo


def alterar_suplemento_ativo(db_path, id_suplemento, ativo):
    with closing(conectar(db_path)) as c:
        c.execute("UPDATE Mapa_Suplementos SET ativo=? WHERE id_suplemento=?",
                  (1 if ativo else 0, id_suplemento))
        c.commit()


def remover_suplemento(db_path, id_suplemento):
    """Exclui apenas cadastros sem uso nem alias; senão desativa e preserva os vínculos."""
    with closing(conectar(db_path)) as c:
        usado = c.execute("SELECT COUNT(*) FROM Mapa_Registro_Suplementos WHERE id_suplemento=?",
                          (id_suplemento,)).fetchone()[0]
        referenciado_por_candidato = c.execute(
            "SELECT COUNT(*) FROM Mapa_Suplemento_Candidatos WHERE id_suplemento=?",
            (id_suplemento,),
        ).fetchone()[0]
        if usado or referenciado_por_candidato:
            c.execute("UPDATE Mapa_Suplementos SET ativo=0 WHERE id_suplemento=?", (id_suplemento,))
            c.commit()
            return False
        c.execute("DELETE FROM Mapa_Suplementos WHERE id_suplemento=?", (id_suplemento,))
        c.commit()
        return True


# ------------------------------------------------------------------- registros


def codigos_condicoes(valor):
    """Lista de códigos de condições a partir de 'resp,tb', lista/tupla ou None (sem validar nem reordenar)."""
    if not valor:
        return []
    partes = valor.split(",") if isinstance(valor, str) else list(valor)
    vistos = []
    for p in partes:
        p = str(p).strip().lower()
        if p and p not in vistos:
            vistos.append(p)
    return vistos


def normalizar_condicoes(valor):
    """'resp,tb' na ordem canonica de CONDICOES (códigos desconhecidos vão ao final, para a validação apontar)."""
    ordem = [c for c, _ in CONDICOES]
    cods = codigos_condicoes(valor)
    cods.sort(key=lambda c: (ordem.index(c) if c in ordem else len(ordem), c))
    return ",".join(cods) or None


def nomes_condicoes(valor):
    """Nomes completos das condições marcadas (ex.: ['Doença respiratória', 'Tuberculose'])."""
    nomes = dict(CONDICOES)
    return [nomes[c] for c in codigos_condicoes(valor) if c in nomes]


def completar_registro(reg, criterio_idoso="lipschitz", lms=None):
    """Calcula IMC e classificação usando o peso corrigido quando a avaliação o fornece."""
    reg["condicoes"] = normalizar_condicoes(reg.get("condicoes"))
    peso_para_imc = reg.get("peso_kg")
    try:
        avaliacao_salva = reg.get("avaliacao_json") or {}
        if isinstance(avaliacao_salva, str):
            avaliacao_salva = json.loads(avaliacao_salva or "{}")
        if isinstance(avaliacao_salva, dict):
            resultado_avaliacao = avaliacao_salva.get("resultado") or {}
            if isinstance(resultado_avaliacao, dict):
                if resultado_avaliacao.get("amputacao_valida") is False:
                    peso_para_imc = None
                else:
                    peso_corrigido = nc.parse_num(resultado_avaliacao.get("ajustado"))
                    if peso_corrigido is None:
                        peso_corrigido = nc.parse_num(avaliacao_salva.get("peso_ajustado"))
                    if peso_corrigido is not None and peso_corrigido > 0:
                        peso_para_imc = peso_corrigido
    except (TypeError, ValueError, AttributeError):
        pass
    imc = nc.calcular_imc(peso_para_imc, reg.get("altura_cm"))
    reg["imc"] = round(imc, 1) if imc is not None else None
    if imc is None or reg.get("idade_anos") is None:
        reg["imc_class"] = ""
    elif reg.get("idade_anos") < 20:
        try:
            oms = json.loads(reg.get("pediatria_oms_json") or "{}")
        except (TypeError, ValueError):
            oms = {}
        imc_oms = (oms.get("resultados") or {}).get("imc_idade") or {}
        if imc_oms.get("status") == "calculado":
            reg["imc_class"] = imc_oms.get("classificacao") or "OMS calculado"
        elif imc_oms.get("status") == "fora_faixa":
            reg["imc_class"] = "OMS fora da faixa"
        else:
            reg["imc_class"] = "OMS pendente"
    else:
        cl = nc.classificar_imc(imc, reg["idade_anos"], reg.get("sexo"), reg.get("idade_meses") or 0,
                                criterio_idoso, lms)
        reg["imc_class"] = nc.texto_classificacao(cl)
    return reg


def validar_registro(reg):
    """Lista de mensagens de erro (vazia = ok)."""
    erros = []
    if not (reg.get("nome_paciente") or "").strip():
        erros.append("Informe o nome do paciente.")
    if not reg.get("id_leito"):
        erros.append("Leito não definido.")
    limites = [("idade_anos", "Idade", 0, 120), ("aj_cm", "AJ", 20, 90), ("pp_cm", "PP", 10, 80),
               ("pb_cm", "PB", 5, 80), ("altura_cm", "Altura", 30, 250), ("peso_kg", "Peso", 1, 400)]
    for campo, rot, lo, hi in limites:
        v = reg.get(campo)
        if v is not None and not lo <= v <= hi:
            erros.append(f"{rot} fora do intervalo plausível ({lo} a {hi}).")
    for campo, rot in (("altura_origem", "a altura"), ("peso_origem", "o peso")):
        if reg.get(campo) not in (None, "", "E", "A", "I", "R", "F"):
            erros.append(f"Origem inválida para {rot}.")
    for campo, rot in (("aj_origem", "AJ"), ("pp_origem", "PP"), ("pb_origem", "PB")):
        if reg.get(campo) not in (None, "", "A", "I"):
            erros.append(f"Origem inválida para {rot}.")
    if reg.get("antropometria_nao_realizada") and not str(
        reg.get("motivo_antropometria_nao_realizada") or ""
    ).strip():
        erros.append("Informe o motivo de não ter sido possível realizar a antropometria.")
    if reg.get("via") not in (None, "") + tuple(VIAS):
        erros.append("Via de administração inválida.")
    for campo, rotulo in (("meta_kcal", "Meta energética"), ("meta_proteina_g", "Meta proteica"),
                          ("meta_fibras_g", "Meta de fibras"), ("meta_hidrica_ml", "Meta hídrica")):
        bruto = reg.get(campo)
        valor = nc.parse_num(bruto)
        if bruto not in (None, "") and (valor is None or valor <= 0):
            erros.append(f"{rotulo} deve ser maior que zero.")
        if campo == "meta_hidrica_ml" and valor is not None and valor > 20000:
            erros.append("Meta hídrica acima de 20.000 mL/dia: confira a unidade e o valor informado.")
    if reg.get("consistencia") not in (None, "") + tuple(CONSISTENCIAS):
        erros.append("Consistência inválida.")
    desconhecidas = [c for c in codigos_condicoes(reg.get("condicoes")) if c not in dict(CONDICOES)]
    if desconhecidas:
        erros.append("Doença relatada inválida: " + ", ".join(desconhecidas) + ".")
    if reg.get("fi_estado") == "A" and reg.get("fi_dias_ausente") is not None and reg["fi_dias_ausente"] < 0:
        erros.append("Dias de ausência da função intestinal inválidos.")
    return erros


def _paciente_do_registro(c, reg):
    """Garante um paciente em Pacientes e devolve o id (não vincula por nome automaticamente)."""
    if reg.get("id_paciente"):
        return reg["id_paciente"]
    sexo = {"H": "Masculino", "M": "Feminino"}.get(reg.get("sexo"), "")
    cur = c.execute("INSERT INTO Pacientes (nome, data_nascimento, sexo) VALUES (?, ?, ?)",
                    (reg["nome_paciente"].strip(), "", sexo))
    return cur.lastrowid


def salvar_registro(db_path, reg, criterio_idoso="lipschitz", lms=None):
    """Grava (ou atualiza) o registro de um leito num dia. `reg` precisa de data (ISO) e id_leito.
    Retorna o id_registro."""
    if not reg.get("data"):
        raise ValueError("Data do registro ausente.")
    reg = dict(reg)
    campos_informados = set(reg)
    completar_registro(reg, criterio_idoso, lms)
    reg.setdefault("itu", 0)
    bruto_caracteristicas = reg.get("caracteristicas_json")
    if bruto_caracteristicas in (None, ""):
        lista_caracteristicas = []
    elif isinstance(bruto_caracteristicas, str):
        try:
            lista_caracteristicas = json.loads(bruto_caracteristicas)
        except ValueError as exc:
            raise ValueError("A lista de características nutricionais está em formato inválido.") from exc
    elif isinstance(bruto_caracteristicas, (list, tuple, set)):
        lista_caracteristicas = list(bruto_caracteristicas)
    else:
        raise ValueError("A lista de características nutricionais precisa ser uma lista de códigos.")
    if not isinstance(lista_caracteristicas, list) or any(
        not isinstance(codigo, str) or not codigo.strip() for codigo in lista_caracteristicas
    ):
        raise ValueError("A lista de características nutricionais contém códigos inválidos.")
    reg["caracteristicas_json"] = json.dumps(
        list(dict.fromkeys(codigo.strip() for codigo in lista_caracteristicas)),
        ensure_ascii=False,
    )
    valor_nao_realizada = reg.get("antropometria_nao_realizada")
    reg["antropometria_nao_realizada"] = int(
        valor_nao_realizada is True
        or valor_nao_realizada == 1
        or str(valor_nao_realizada or "").strip().casefold() in {"1", "true", "sim"}
    )
    if not reg["antropometria_nao_realizada"]:
        reg["motivo_antropometria_nao_realizada"] = None
    erros = validar_registro(reg)
    if erros:
        raise ValueError("\n".join(erros))
    with closing(conectar(db_path)) as c:
        existente = c.execute(
            "SELECT id_registro,id_paciente,nome_paciente,itu,caracteristicas_json,alergias_intolerancias,"
            "tipo_dm,modalidade_drc,meta_kcal_fator,meta_kcal_percentual_gordura "
            "FROM Mapa_Registros WHERE data=? AND id_leito=?",
            (reg["data"], reg["id_leito"]),
        ).fetchone()
        if existente:
            # Importações antigas podem não conhecer estes campos. Ausência no payload
            # significa preservar a seleção atual, não desmarcar a condição.
            if "itu" not in campos_informados:
                reg["itu"] = existente["itu"] or 0
            if "caracteristicas_json" not in campos_informados:
                reg["caracteristicas_json"] = existente["caracteristicas_json"] or "[]"
            if "alergias_intolerancias" not in campos_informados:
                reg["alergias_intolerancias"] = existente["alergias_intolerancias"]
            # Clientes móveis antigos não conhecem os seletores adicionados depois
            # e, portanto, não devem apagar as escolhas feitas no desktop.
            for campo in ("tipo_dm", "modalidade_drc", "meta_kcal_fator", "meta_kcal_percentual_gordura"):
                if campo not in campos_informados:
                    reg[campo] = existente[campo]
        # Normaliza flags legadas e a nova ITU para inteiros previsíveis no SQLite.
        for campo in ("dm", "has", "laxativa", "constipante", "drc", "itu"):
            reg[campo] = int(bool(reg.get(campo)))
        # Regravar o mesmo leito/dia com o mesmo nome mantém o paciente (não cria duplicata).
        if (not reg.get("id_paciente") and existente and existente["id_paciente"]
                and (existente["nome_paciente"] or "").strip().lower() == reg["nome_paciente"].strip().lower()):
            reg["id_paciente"] = existente["id_paciente"]
        reg["id_paciente"] = _paciente_do_registro(c, reg)
        valores = [reg.get(k) for k in _CAMPOS_REG]
        if existente:
            id_reg = existente["id_registro"]
            sets = ", ".join(f"{k}=?" for k in _CAMPOS_REG)
            c.execute(f"UPDATE Mapa_Registros SET {sets}, atualizado_em=? WHERE id_registro=?",
                      valores + [_agora(), id_reg])
        else:
            cols = ", ".join(["data", "id_leito"] + _CAMPOS_REG + ["criado_em", "atualizado_em"])
            marc = ", ".join("?" * (2 + len(_CAMPOS_REG) + 2))
            cur = c.execute(f"INSERT INTO Mapa_Registros ({cols}) VALUES ({marc})",
                            [reg["data"], reg["id_leito"]] + valores + [_agora(), _agora()])
            id_reg = cur.lastrowid
        # Uma evolução pertence ao paciente do registro, não apenas ao leito/data.
        # Ao substituir o paciente no mesmo leito/dia, descarta a evolução anterior
        # para impedir que dados clínicos sejam exibidos para outra pessoa.
        if existente and existente["id_paciente"] != reg.get("id_paciente"):
            c.execute("DELETE FROM Mapa_Evolucao_Dados WHERE id_registro=?", (id_reg,))
        c.execute("DELETE FROM Mapa_Liberacoes WHERE data=? AND id_leito=?", (reg["data"], reg["id_leito"]))
        c.execute("DELETE FROM Mapa_Registro_Suplementos WHERE id_registro=?", (id_reg,))
        for s in reg.get("suplementos") or []:
            ficha = None
            if s.get("id_suplemento"):
                ficha = c.execute("SELECT kcal_100,ptn_100,lip_100,carb_100,sod_100,observacao, "
                                  "osmolaridade_ref,unidade_osmolaridade,dose_ref,unidade_dose_ref, "
                                  "volume_final_ref_ml,agua_recomendada_ml,fonte_osmolaridade, "
                                  "classificacao_nutricional,grau_hidrolise,proteinas_hidrolisadas,fonte_classificacao,tipo_formula,"
                                  "fibra_g_100,tipo_fibra,descricao_fibra,fonte_fibra,gramas_por_medida,rotulo_medida,"
                                  "preco,emb_qtd,emb_un,fabricante,apresentacao,fonte_ficha,url_ficha,"
                                  "consultado_em,versao_ficha,preco_fonte,preco_vigente_em "
                                  "FROM Mapa_Suplementos WHERE id_suplemento=?", (s["id_suplemento"],)).fetchone()
            campos_ficha = ("kcal_100", "ptn_100", "lip_100", "carb_100", "sod_100")
            valores_ficha = [s[campo] if campo in s else (ficha[campo] if ficha else None)
                             for campo in campos_ficha]
            observacao_ficha = s.get("ficha_observacao") if "ficha_observacao" in s else (ficha["observacao"] if ficha else None)
            campos_osm = ("osmolaridade_ref", "unidade_osmolaridade", "dose_ref", "unidade_dose_ref",
                          "volume_final_ref_ml", "agua_recomendada_ml", "fonte_osmolaridade", "classificacao_nutricional",
                          "grau_hidrolise", "proteinas_hidrolisadas", "fonte_classificacao", "tipo_formula",
                          "fibra_g_100", "tipo_fibra", "descricao_fibra", "fonte_fibra", "gramas_por_medida", "rotulo_medida")
            valores_osm = [s[campo] if campo in s else (ficha[campo] if ficha else None) for campo in campos_osm]
            campos_catalogo_snapshot = (
                ("fabricante", "fabricante_snapshot"),
                ("apresentacao", "apresentacao_snapshot"),
                ("preco", "preco_embalagem_snapshot"),
                ("emb_qtd", "emb_qtd_snapshot"),
                ("emb_un", "emb_un_snapshot"),
                ("fonte_ficha", "fonte_ficha_snapshot"),
                ("url_ficha", "url_ficha_snapshot"),
                ("consultado_em", "consultado_em_snapshot"),
                ("versao_ficha", "versao_ficha_snapshot"),
                ("preco_fonte", "preco_fonte_snapshot"),
                ("preco_vigente_em", "preco_vigente_em_snapshot"),
            )
            valores_catalogo_snapshot = [
                s[snapshot] if snapshot in s else (
                    s[catalogo] if catalogo in s else (ficha[catalogo] if ficha else None)
                )
                for catalogo, snapshot in campos_catalogo_snapshot
            ]
            if len(valores_catalogo_snapshot) > 4:
                # A unidade da embalagem é canônica (mL/g); não converte unidades.
                unidade_pacote = valores_catalogo_snapshot[4]
                valores_catalogo_snapshot[4] = str(unidade_pacote or "").strip().lower() or None
            snapshot_em = s.get("ficha_snapshot_em") or (
                _agora() if any(v is not None for v in valores_ficha + valores_osm + valores_catalogo_snapshot) else None
            )
            c.execute("""INSERT INTO Mapa_Registro_Suplementos
                         (id_registro, id_suplemento, nome, modulo, qtd_dia, unidade, ml_oferta,
                          volume_inicial_ml, meta_ml_oferta, incremento_diario_ml, data_inicio_evolucao, agua_ml,
                          refeicoes_json, preparacoes_json, batido_fruta, kcal_100, ptn_100, lip_100, carb_100, sod_100,
                          ficha_observacao, ficha_snapshot_em, osmolaridade_ref, unidade_osmolaridade,
                          dose_ref, unidade_dose_ref, volume_final_ref_ml, agua_recomendada_ml, fonte_osmolaridade, classificacao_nutricional,
                          grau_hidrolise, proteinas_hidrolisadas, fonte_classificacao, tipo_formula,
                          fibra_g_100, tipo_fibra, descricao_fibra, fonte_fibra,
                          gramas_por_medida, rotulo_medida, fabricante_snapshot, apresentacao_snapshot,
                          preco_embalagem_snapshot, emb_qtd_snapshot, emb_un_snapshot, fonte_ficha_snapshot,
                          url_ficha_snapshot, consultado_em_snapshot, versao_ficha_snapshot, preco_fonte_snapshot,
                          preco_vigente_em_snapshot, progressao_autorizada, volume_anterior_ml,
                          motivo_regressao, motivo_substituicao, suplemento_anterior)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (id_reg, s.get("id_suplemento"), s["nome"], s.get("modulo"), s.get("qtd_dia"),
                       s.get("unidade"), s.get("ml_oferta"), s.get("volume_inicial_ml"),
                       s.get("meta_ml_oferta"), s.get("incremento_diario_ml"), s.get("data_inicio_evolucao"), s.get("agua_ml"),
                       json.dumps(s.get("refeicoes") or [], ensure_ascii=False),
                       json.dumps(s.get("preparacoes") or [], ensure_ascii=False), int(bool(s.get("batido_fruta"))),
                       *valores_ficha, observacao_ficha, snapshot_em, *valores_osm, *valores_catalogo_snapshot,
                       int(bool(s.get("progressao_autorizada"))), s.get("volume_anterior_ml"),
                       s.get("motivo_regressao"), s.get("motivo_substituicao"), s.get("suplemento_anterior")))
        dados_evolucao = reg.get("evolucao_json")
        if dados_evolucao not in (None, ""):
            try:
                objeto_evolucao = json.loads(dados_evolucao) if isinstance(dados_evolucao, str) else dados_evolucao
                if not isinstance(objeto_evolucao, dict):
                    raise ValueError("Dados da evolução devem formar um objeto.")
                json_evolucao = json.dumps(objeto_evolucao, ensure_ascii=False, sort_keys=True, allow_nan=False)
            except (TypeError, ValueError) as erro:
                raise ValueError(f"Dados estruturados da evolução inválidos: {erro}") from erro
            c.execute(
                "INSERT INTO Mapa_Evolucao_Dados (id_registro, dados_json, criado_em, atualizado_em) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id_registro) DO UPDATE SET dados_json=excluded.dados_json, atualizado_em=excluded.atualizado_em",
                (id_reg, json_evolucao, _agora(), _agora()),
            )
        elif "evolucao_json" in reg:
            c.execute("DELETE FROM Mapa_Evolucao_Dados WHERE id_registro=?", (id_reg,))
        c.commit()
        return id_reg


def _anexar_suplementos(c, registros):
    if not registros:
        return registros
    ids = [r["id_registro"] for r in registros]
    por_reg = {i: [] for i in ids}
    marcas = ",".join("?" * len(ids))
    for s in c.execute(f"SELECT * FROM Mapa_Registro_Suplementos WHERE id_registro IN ({marcas}) ORDER BY id", ids):
        item = dict(s)
        try:
            item["refeicoes"] = json.loads(item.get("refeicoes_json") or "[]")
            item["preparacoes"] = json.loads(item.get("preparacoes_json") or "[]")
        except (TypeError, ValueError):
            item["refeicoes"] = []
            item["preparacoes"] = []
        por_reg[s["id_registro"]].append(item)
    for r in registros:
        r["suplementos"] = por_reg[r["id_registro"]]
    return registros


def _anexar_evolucao(c, registros):
    if not registros:
        return registros
    ids = [r["id_registro"] for r in registros]
    marcas = ",".join("?" * len(ids))
    dados = {r["id_registro"]: r["dados_json"] for r in c.execute(
        f"SELECT id_registro, dados_json FROM Mapa_Evolucao_Dados WHERE id_registro IN ({marcas})", ids)}
    for r in registros:
        bruto = dados.get(r["id_registro"])
        try:
            r["evolucao"] = json.loads(bruto) if bruto else {}
        except (TypeError, ValueError):
            r["evolucao"] = {}
        r["evolucao_json"] = bruto
    return registros


def salvar_dados_evolucao(db_path, id_registro, dados):
    """Persiste somente a versão vigente da evolução daquele registro/data do mapa.

    Mapa_Evolucao_Dados usa id_registro como chave primária; portanto, uma nova
    evolução no mesmo leito e dia substitui a anterior no mapa do dia, sem criar
    uma segunda evolução visível naquele dia. O histórico clínico PEP permanece
    separado para auditoria e histórico longitudinal.
    """
    if isinstance(id_registro, bool) or not isinstance(id_registro, int) or id_registro < 1:
        raise ValueError("Registro clínico inválido.")
    if not isinstance(dados, dict):
        raise ValueError("Dados da evolução devem formar um objeto.")
    bruto = json.dumps(dados, ensure_ascii=False, sort_keys=True, allow_nan=False)
    agora = _agora()
    with closing(conectar(db_path)) as c:
        existe = c.execute("SELECT 1 FROM Mapa_Registros WHERE id_registro=?", (id_registro,)).fetchone()
        if not existe:
            raise ValueError("Registro clínico não encontrado.")
        c.execute(
            "INSERT INTO Mapa_Evolucao_Dados (id_registro, dados_json, criado_em, atualizado_em) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id_registro) DO UPDATE SET dados_json=excluded.dados_json, atualizado_em=excluded.atualizado_em",
            (id_registro, bruto, agora, agora),
        )
        c.commit()


_SEL_REG = ("SELECT R.*, L.codigo AS leito_codigo, L.id_setor AS id_setor, S.nome AS setor, "
            "S.sigla AS sigla_setor, S.grupo AS grupo_setor, S.ordem_apresentacao AS ordem_setor, L.ativo AS leito_ativo "
            "FROM Mapa_Registros R JOIN Mapa_Leitos L ON L.id_leito = R.id_leito "
            "JOIN Mapa_Setores S ON S.id_setor = L.id_setor ")


@perf_monitor.medir_funcao()
def obter_registro(db_path, data_iso, id_leito):
    with closing(conectar(db_path)) as c:
        rows = _rows(c.execute(_SEL_REG + "WHERE R.data=? AND R.id_leito=?", (data_iso, id_leito)))
        return _anexar_evolucao(c, _anexar_suplementos(c, rows))[0] if rows else None


def obter_registro_paciente_data(db_path, id_paciente, data_iso):
    """Retorna o registro mais recentemente atualizado do paciente naquela data.

    A busca usa o identificador estável do paciente, nunca leito ou nome.
    Em caso de múltiplos registros no mesmo dia (transferência), escolhe a
    última atualização e desempata pelo identificador do registro.
    """
    if id_paciente in (None, "") or not data_iso:
        return None
    with closing(conectar(db_path)) as c:
        row = c.execute(
            "SELECT id_registro FROM Mapa_Registros "
            "WHERE id_paciente=? AND data=? "
            "ORDER BY COALESCE(atualizado_em, criado_em, '') DESC, id_registro DESC LIMIT 1",
            (id_paciente, str(data_iso)[:10]),
        ).fetchone()
        if not row:
            return None
        rows = _rows(c.execute(_SEL_REG + "WHERE R.id_registro=?", (row["id_registro"],)))
        if not rows:
            return None
        return _anexar_evolucao(c, _anexar_suplementos(c, rows))[0]


def remover_registro(db_path, id_registro):
    """Remove o registro do dia, mas cria um tombstone para impedir a herança automática do paciente."""
    with closing(conectar(db_path)) as c:
        r = c.execute("SELECT data,id_leito FROM Mapa_Registros WHERE id_registro=?", (id_registro,)).fetchone()
        if not r:
            return
        agora = _agora()
        c.execute("DELETE FROM Mapa_Registro_Suplementos WHERE id_registro=?", (id_registro,))
        c.execute("DELETE FROM Mapa_Evolucao_Dados WHERE id_registro=?", (id_registro,))
        c.execute("DELETE FROM Mapa_Registros WHERE id_registro=?", (id_registro,))
        c.execute("INSERT INTO Mapa_Liberacoes(data,id_leito,atualizado_em,por,motivo) VALUES(?,?,?,?,?) "
                  "ON CONFLICT(data,id_leito) DO UPDATE SET atualizado_em=excluded.atualizado_em,por=excluded.por,motivo=excluded.motivo",
                  (r["data"], r["id_leito"], agora, os.environ.get("USERNAME") or os.environ.get("USER") or "usuário local",
                   "remoção manual do mapa"))
        c.commit()


def registrar_alta(db_path, reg, por=None, motivo=None, quando=None):
    """Marca a alta sem apagar o histórico do paciente."""
    if not reg or not reg.get("id_registro"):
        raise ValueError("Registro do paciente não encontrado.")
    quando = quando or _agora()
    with closing(conectar(db_path)) as c:
        c.execute("UPDATE Mapa_Registros SET alta_em=?, alta_por=?, alta_motivo=?, atualizado_em=? WHERE id_registro=?",
                  (quando, por or "usuário local", (motivo or "").strip() or None, quando, reg["id_registro"]))
        c.commit()
    return quando


def identificador_instancia_banco(db_path):
    """Identificador estável do arquivo de banco; evita reutilizar IDs entre bases independentes."""
    chave = "nutrilab_instancia_banco"
    with closing(conectar(db_path)) as c:
        atual = c.execute("SELECT valor FROM Mapa_Config WHERE chave=?", (chave,)).fetchone()
        if atual and atual["valor"]:
            return str(atual["valor"])
        c.execute(
            "INSERT OR IGNORE INTO Mapa_Config(chave, valor) VALUES(?, ?)",
            (chave, uuid.uuid4().hex),
        )
        atual = c.execute("SELECT valor FROM Mapa_Config WHERE chave=?", (chave,)).fetchone()
        c.commit()
        if not atual or not atual["valor"]:
            raise RuntimeError("Não foi possível identificar a base de dados.")
        return str(atual["valor"])


def exportar_registro_portavel(db_path, data_registro_iso, id_leito, data_mapa_iso=None):
    """Gera JSON portátil do registro visível de um leito para copiar entre computadores."""
    try:
        datetime.strptime(str(data_registro_iso), "%Y-%m-%d")
        id_leito = int(id_leito)
    except (TypeError, ValueError):
        raise ValueError("Leito ou data de origem inválidos.")
    registro = obter_registro(db_path, str(data_registro_iso), id_leito)
    if not registro:
        raise ValueError("Não existe registro de paciente no leito selecionado.")
    campos = {campo: registro.get(campo) for campo in _CAMPOS_REG}
    # O registro importado representa uma ocupação ativa no destino.
    campos["alta_em"] = None
    campos["alta_por"] = None
    campos["alta_motivo"] = None
    suplementos = []
    for suplemento in registro.get("suplementos") or []:
        if not isinstance(suplemento, dict) or not str(suplemento.get("nome") or "").strip():
            raise ValueError("Há um suplemento inválido no registro selecionado.")
        item = dict(suplemento)
        item.pop("id", None)
        item.pop("id_registro", None)
        suplementos.append(item)
    pacote = {
        "formato": "nutrilab.registro-leito",
        "versao": 1,
        "operacao": "copiar",
        "id_instancia": identificador_instancia_banco(db_path),
        "origem": {
            "id_leito": id_leito,
            "data_registro": str(registro.get("data") or data_registro_iso),
            "data_mapa": str(data_mapa_iso or data_registro_iso),
            "leito": str(registro.get("leito_codigo") or ""),
            "setor": str(registro.get("setor") or ""),
        },
        "registro": {
            "campos": campos,
            "suplementos": suplementos,
            "evolucao_json": registro.get("evolucao_json"),
        },
    }
    try:
        return json.dumps(pacote, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as erro:
        raise ValueError(f"Não foi possível preparar os dados para transferência: {erro}") from erro


def importar_registro_portavel(db_path, pacote, id_leito_destino, data_destino_iso, substituir=False):
    """Importa um JSON portátil para o leito/data escolhidos, sem cruzar IDs de bancos distintos."""
    if isinstance(pacote, str):
        if len(pacote) > 10 * 1024 * 1024:
            raise ValueError("O conteúdo da área de transferência excede o limite de 10 MB.")
        try:
            pacote = json.loads(pacote)
        except (TypeError, ValueError) as erro:
            raise ValueError("A área de transferência não contém um registro NutriLab válido.") from erro
    if not isinstance(pacote, dict) or pacote.get("formato") != "nutrilab.registro-leito":
        raise ValueError("A área de transferência não contém um registro NutriLab válido.")
    if pacote.get("versao") != 1:
        raise ValueError("A versão dos dados copiados não é compatível com esta versão do NutriLab.")
    if pacote.get("operacao", "copiar") not in {"copiar", "mover"}:
        raise ValueError("O tipo de operação do registro copiado é inválido.")
    origem = pacote.get("origem")
    if not isinstance(origem, dict):
        raise ValueError("Os dados de origem do registro estão incompletos.")
    try:
        destino_data = str(data_destino_iso)
        datetime.strptime(destino_data, "%Y-%m-%d")
        if isinstance(id_leito_destino, bool):
            raise ValueError
        destino_leito = int(id_leito_destino)
    except (TypeError, ValueError):
        raise ValueError("Leito ou data de destino inválidos.")
    registro_pacote = pacote.get("registro")
    if not isinstance(registro_pacote, dict):
        raise ValueError("O registro copiado está incompleto.")
    campos = registro_pacote.get("campos")
    suplementos = registro_pacote.get("suplementos", [])
    if not isinstance(campos, dict) or not isinstance(suplementos, list):
        raise ValueError("Os dados clínicos copiados estão em formato inválido.")
    nome = str(campos.get("nome_paciente") or "").strip()
    if not nome:
        raise ValueError("O registro copiado não contém o nome do paciente.")
    with closing(conectar(db_path)) as c:
        leito = c.execute(
            "SELECT id_leito FROM Mapa_Leitos WHERE id_leito=? AND ativo=1",
            (destino_leito,),
        ).fetchone()
        if not leito:
            raise ValueError("O leito de destino não existe ou está inativo.")
        existente = c.execute(
            "SELECT id_registro, alta_em, alta_motivo FROM Mapa_Registros WHERE data=? AND id_leito=?",
            (destino_data, destino_leito),
        ).fetchone()
    mesma_instancia = (
        bool(pacote.get("id_instancia"))
        and pacote.get("id_instancia") == identificador_instancia_banco(db_path)
    )
    # Se o recorte foi feito neste mesmo banco e o usuário colar novamente no
    # próprio leito, reativa o registro original em vez de exigir substituição manual.
    restaurando_origem = bool(
        existente
        and mesma_instancia
        and pacote.get("operacao") == "mover"
        and origem.get("id_leito") == destino_leito
        and existente["alta_motivo"] == "transferência interna por Ctrl+X"
        and existente["alta_em"]
    )
    if existente and not (substituir or restaurando_origem):
        raise ValueError("O leito de destino já possui um registro nesta data. Confirme a substituição.")
    dados = {campo: campos.get(campo) for campo in _CAMPOS_REG}
    if not mesma_instancia:
        # IDs de paciente e de suplemento só têm significado dentro da base de origem.
        dados["id_paciente"] = None
    dados["alta_em"] = None
    dados["alta_por"] = None
    dados["alta_motivo"] = None
    suplementos_limpos = []
    for suplemento in suplementos:
        if not isinstance(suplemento, dict) or not str(suplemento.get("nome") or "").strip():
            raise ValueError("O pacote contém um suplemento inválido.")
        item = dict(suplemento)
        item.pop("id", None)
        item.pop("id_registro", None)
        if not mesma_instancia:
            item["id_suplemento"] = None
        suplementos_limpos.append(item)
    evolucao_json = registro_pacote.get("evolucao_json")
    if evolucao_json not in (None, ""):
        try:
            evolucao = json.loads(evolucao_json) if isinstance(evolucao_json, str) else evolucao_json
            if not isinstance(evolucao, dict):
                raise ValueError("A evolução precisa ser um objeto.")
            json.dumps(evolucao, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError) as erro:
            raise ValueError(f"A evolução copiada é inválida: {erro}") from erro
    dados.update({
        "data": destino_data,
        "id_leito": destino_leito,
        "suplementos": suplementos_limpos,
        "evolucao_json": evolucao_json,
    })
    return salvar_registro(db_path, dados)


def resumo_altas(db_path, ano, mes, id_setor=None):
    ini = date(ano, mes, 1).isoformat()
    fim = date(ano, mes, calendar.monthrange(ano, mes)[1]).isoformat()
    with closing(conectar(db_path)) as c:
        par = [ini + " 00:00:00", fim + " 23:59:59"]
        sql = """SELECT substr(alta_em,1,10) AS data, COUNT(*) AS total
                 FROM Mapa_Registros R JOIN Mapa_Leitos L ON L.id_leito=R.id_leito
                 WHERE alta_em IS NOT NULL AND alta_em BETWEEN ? AND ?"""
        if id_setor:
            sql += " AND L.id_setor=?"
            par.append(id_setor)
        sql += " GROUP BY substr(alta_em,1,10) ORDER BY data"
        return _rows(c.execute(sql, par))


def ultimo_registro_leito(db_path, id_leito, data_iso):
    """Último estado físico do leito, incluindo alta ou liberação manual para sincronização."""
    with closing(conectar(db_path)) as c:
        rows = _rows(c.execute(_SEL_REG + "WHERE R.id_leito=? AND R.data<=? ORDER BY R.data DESC, R.id_registro DESC LIMIT 1",
                               (id_leito, data_iso)))
        reg = _anexar_evolucao(c, _anexar_suplementos(c, rows))[0] if rows else None
        lib = c.execute("SELECT * FROM Mapa_Liberacoes WHERE id_leito=? AND data=?", (id_leito, data_iso)).fetchone()
        if lib and (not reg or reg["data"] < data_iso):
            return {"id_leito": id_leito, "data": data_iso, "atualizado_em": lib["atualizado_em"], "alta_em": lib["atualizado_em"]}
        return reg


def _suplementos_operacionais_copa(registro, dados):
    """Aplica automaticamente à escala mobile as doses por etapa fechadas na evolução."""
    originais = [dict(s) for s in (registro.get("suplementos") or [])]
    prescricoes = dados.get("suplementacao") or []
    ordem = {"desjejum": 0, "lanche da manhã": 1, "colação": 1, "almoço": 2,
             "lanche da tarde": 3, "jantar": 4, "ceia": 5}
    for prescricao in prescricoes:
        nome = str(prescricao.get("nome") or "").strip().casefold()
        item = next((s for s in originais if str(s.get("nome") or "").strip().casefold() == nome), None)
        if not item:
            continue
        try:
            dose = float(prescricao.get("quantidade") or 0)
            etapas = int(prescricao.get("etapas") or 0)
        except (TypeError, ValueError):
            continue
        if dose <= 0 or etapas <= 0:
            continue
        preparacoes = [dict(p) for p in (item.get("preparacoes") or [])]
        preparacoes.sort(key=lambda p: ordem.get(str(p.get("refeicao") or "").strip().casefold(), 99))
        if not preparacoes:
            refeicoes = list(item.get("refeicoes") or [])
            # Registro legado conhece as refeições, mas não informa a água por preparo.
            # Não repartir nem presumir zero a partir de um total diário antigo.
            preparacoes = [{"refeicao": r, "dose": dose, "agua_adicionada_ml": None,
                            "agua_separada_ml": None, "horario": None} for r in refeicoes]
        preparacoes = preparacoes[:etapas]
        if not preparacoes:
            continue
        for preparacao in preparacoes:
            preparacao["dose"] = dose
        item["preparacoes"] = preparacoes
        item["refeicoes"] = [p["refeicao"] for p in preparacoes]
        item["qtd_dia"] = round(sum(float(p.get("dose") or 0) for p in preparacoes), 4)
        agua_misturada = sc.somar_agua_preparacoes(preparacoes, "agua_adicionada_ml")
        agua_separada = sc.somar_agua_preparacoes(preparacoes, "agua_separada_ml")
        if agua_misturada is not None:
            item["agua_ml"] = agua_misturada
        if agua_separada is not None:
            item["agua_separada_ml"] = agua_separada
        item["ml_oferta"] = dose
        item["unidade"] = prescricao.get("unidade") or item.get("unidade") or "ml"
    return originais


def dados_operacionais_copa(registro, data_destino=None):
    """Extrai instruções operacionais apenas de evolução fechada e autorizada."""
    if not registro:
        return {}
    dados = registro.get("evolucao") or {}
    if dados.get("status_evolucao") != "fechada" and not dados.get("fechada"):
        return {}
    suplementos_operacionais = _suplementos_operacionais_copa(registro, dados)
    complemento = {"suplementos": suplementos_operacionais} if suplementos_operacionais else {}
    via = str(registro.get("via") or "").casefold()
    if via == "oral":
        if dados.get("porcao_oral_autorizada") and dados.get("porcao_oral_ml") not in (None, ""):
            porcao = int(float(dados["porcao_oral_ml"]))
            return {**complemento, "via": "Oral", "porcao_oral_ml": porcao,
                    "instrucao": f"Porção: {porcao} mL"}
        return complemento
    if via != "enteral":
        return complemento
    dieta = dados.get("dieta_enteral") or {}
    if not dieta.get("nome") or dieta.get("volume_por_etapa_ml") in (None, ""):
        return complemento
    etapas = int(dieta.get("etapas") or 1)
    volume_total = float(dieta["volume_por_etapa_ml"]) * etapas
    progressao = dados.get("progressao_enteral") or {}
    volumes_refeicoes = dict(progressao.get("volumes_refeicoes_ml") or {})
    percentual_meta = None
    if progressao.get("autorizada") and progressao.get("plano", {}).get("passos"):
        inicio_bruto = dados.get("data_evolucao") or registro["data"]
        inicio = datetime.strptime(inicio_bruto, "%Y-%m-%d").date()
        destino = datetime.strptime(data_destino or registro["data"], "%Y-%m-%d").date()
        dias = max(0, (destino - inicio).days)
        passos = progressao["plano"]["passos"]
        if dias:
            passo = passos[min(dias - 1, len(passos) - 1)]
            volume_total = float(passo["volume_total_ml"])
            if passo.get("volumes_refeicoes_ml"):
                volumes_refeicoes = dict(passo["volumes_refeicoes_ml"])
            percentual_meta = passo.get("percentual_meta")
    if volumes_refeicoes:
        ordem = ("almoco", "jantar", "desjejum", "colacao", "lanche", "ceia")
        rotulos = {"almoco": "Almoço", "jantar": "Jantar", "desjejum": "Desjejum",
                   "colacao": "Colação", "lanche": "Lanche da tarde", "ceia": "Ceia"}
        volumes_refeicoes = {k: float(volumes_refeicoes[k]) for k in ordem
                             if k in volumes_refeicoes and float(volumes_refeicoes[k]) > 0}
        volume_total = sum(volumes_refeicoes.values())
        volumes_etapas = [int(round(volumes_refeicoes[k])) for k in volumes_refeicoes]
        etapas = len(volumes_etapas) or etapas
        volume_medio = volume_total / etapas
        detalhe = " · ".join(f"{rotulos[k]} {int(round(v))}mL" for k, v in volumes_refeicoes.items())
        total_inteiro = int(round(volume_total))
        instrucao = f"{str(dieta['nome'])[:16]} · {detalhe} · {total_inteiro}mL/d"
    else:
        total_inteiro = int(round(volume_total))
        base, resto = divmod(total_inteiro, etapas)
        volumes_etapas = [base + 1] * resto + [base] * (etapas - resto)
        volume_medio = volume_total / etapas
        if len(set(volumes_etapas)) <= 1:
            detalhe = f"{volumes_etapas[0]}mL/etapa x{etapas}"
        else:
            detalhe = f"{volumes_etapas[0]}mL x{resto} + {base}mL x{etapas-resto}"
        nome_curto = str(dieta["nome"])[:16]
        instrucao = f"{nome_curto} {detalhe}={total_inteiro}mL/d"
    return {**complemento, "via": "Enteral", "formula": dieta["nome"], "volume_por_etapa_ml": volume_medio,
            "volumes_etapas_ml": volumes_etapas, "volumes_refeicoes_ml": volumes_refeicoes,
            "percentual_meta": percentual_meta, "etapas": etapas,
            "volume_total_ml": volume_total, "instrucao": instrucao}


@perf_monitor.medir_funcao()
def mapa_do_dia(db_path, data_iso, id_setor=None):
    """Lista o estado de cada leito, enriquecendo apenas o registro mais recente."""
    with closing(conectar(db_path)) as c:
        filtro = ""
        parametros = [data_iso, data_iso]
        if id_setor:
            filtro = " AND L.id_setor=?"
            parametros.append(id_setor)
        consulta = (
            "WITH RegistrosClassificados AS ("
            " SELECT R.id_registro, "
            " ROW_NUMBER() OVER (PARTITION BY R.id_leito ORDER BY R.data DESC, R.id_registro DESC) AS posicao, "
            " MAX(CASE WHEN R.data<>? THEN 1 ELSE 0 END) OVER (PARTITION BY R.id_leito) AS tem_registro_outro_dia "
            " FROM Mapa_Registros R JOIN Mapa_Leitos L ON L.id_leito=R.id_leito "
            " WHERE R.data<=?" + filtro + ") "
            + _SEL_REG.replace("SELECT R.*,", "SELECT R.*, RC.tem_registro_outro_dia,")
            + "JOIN RegistrosClassificados RC ON RC.id_registro=R.id_registro "
            "WHERE RC.posicao=1 ORDER BY R.data DESC, R.id_registro DESC"
        )
        candidatos = _rows(c.execute(consulta, parametros))
        registros_visiveis = []
        for registro in candidatos:
            if registro.get("leito_ativo") == 0 and registro.get("tem_registro_outro_dia"):
                continue
            alta = registro.get("alta_em") or ""
            if alta and alta[:10] <= data_iso:
                continue
            registro.pop("tem_registro_outro_dia", None)
            registros_visiveis.append(registro)
        _anexar_evolucao(c, _anexar_suplementos(c, registros_visiveis))
        por_leito = {}
        for registro in registros_visiveis:
            registro = dict(registro)
            registro["data_exibicao"] = data_iso
            registro["dados_copa"] = dados_operacionais_copa(registro, data_iso)
            por_leito[registro["id_leito"]] = registro
        liberacoes = _rows(c.execute("SELECT * FROM Mapa_Liberacoes WHERE data=?", (data_iso,)))
        for liberacao in liberacoes:
            atual = por_leito.get(liberacao["id_leito"])
            if atual is None or atual.get("data") != data_iso:
                por_leito[liberacao["id_leito"]] = None
        if por_leito:
            ids = ",".join(str(i) for i in por_leito)
            q = (
                "SELECT L.*, S.nome AS setor, S.sigla AS sigla_setor, S.grupo AS grupo_setor, "
                "S.ordem_apresentacao AS ordem_setor FROM Mapa_Leitos L "
                "JOIN Mapa_Setores S ON S.id_setor=L.id_setor "
                f"WHERE (L.ativo=1 OR L.id_leito IN ({ids}))"
            )
        else:
            q = (
                "SELECT L.*, S.nome AS setor, S.sigla AS sigla_setor, S.grupo AS grupo_setor, "
                "S.ordem_apresentacao AS ordem_setor FROM Mapa_Leitos L "
                "JOIN Mapa_Setores S ON S.id_setor=L.id_setor WHERE L.ativo=1"
            )
        parametros_leitos = []
        if id_setor:
            q += " AND L.id_setor=?"
            parametros_leitos.append(id_setor)
        q += (
            " ORDER BY CASE S.grupo WHEN 'Internos' THEN 0 WHEN 'Externos' THEN 1 ELSE 2 END, "
            "S.ordem_apresentacao, S.nome, L.ordem, CAST(L.codigo AS INTEGER), L.codigo"
        )
        leitos = _rows(c.execute(q, parametros_leitos))
    return [{"leito": leito, "registro": por_leito.get(leito["id_leito"])} for leito in leitos]


def ultima_data_com_registros(db_path, antes_de_iso=None, id_setor=None):
    sql = "SELECT MAX(R.data) AS d FROM Mapa_Registros R JOIN Mapa_Leitos L ON L.id_leito = R.id_leito WHERE 1=1"
    par = []
    if antes_de_iso:
        sql += " AND R.data < ?"
        par.append(antes_de_iso)
    if id_setor:
        sql += " AND L.id_setor = ?"
        par.append(id_setor)
    with closing(conectar(db_path)) as c:
        r = c.execute(sql, par).fetchone()
    return r["d"] if r and r["d"] else None


def copiar_mapa(db_path, origem_iso, destino_iso, id_setor=None):
    """Copia os registros de `origem` para `destino` nos leitos que ainda não têm registro
    no destino. Mantém o vínculo do paciente. Retorna quantos foram copiados."""
    copiados = 0
    with closing(conectar(db_path)) as c:
        par = [origem_iso]
        filtro = ""
        if id_setor:
            filtro = " AND L.id_setor=?"
            par.append(id_setor)
        regs = _rows(c.execute(_SEL_REG + "WHERE R.data=?" + filtro, par))
        _anexar_evolucao(c, _anexar_suplementos(c, regs))
        for r in regs:
            if c.execute("SELECT 1 FROM Mapa_Registros WHERE data=? AND id_leito=?",
                         (destino_iso, r["id_leito"])).fetchone():
                continue
            cols = ", ".join(["data", "id_leito"] + _CAMPOS_REG + ["criado_em", "atualizado_em"])
            marc = ", ".join("?" * (2 + len(_CAMPOS_REG) + 2))
            cur = c.execute(f"INSERT INTO Mapa_Registros ({cols}) VALUES ({marc})",
                            [destino_iso, r["id_leito"]] + [r.get(k) for k in _CAMPOS_REG] + [_agora(), _agora()])
            if r.get("evolucao"):
                c.execute(
                    "INSERT INTO Mapa_Evolucao_Dados (id_registro, dados_json, criado_em, atualizado_em) VALUES (?, ?, ?, ?)",
                    (cur.lastrowid, json.dumps(r["evolucao"], ensure_ascii=False, sort_keys=True), _agora(), _agora()),
                )
            for s in r["suplementos"]:
                c.execute("""INSERT INTO Mapa_Registro_Suplementos
                             (id_registro, id_suplemento, nome, modulo, qtd_dia, unidade, ml_oferta, volume_inicial_ml,
                              meta_ml_oferta, incremento_diario_ml, data_inicio_evolucao, agua_ml,
                              refeicoes_json, preparacoes_json, batido_fruta, kcal_100, ptn_100, lip_100, carb_100, sod_100,
                              ficha_observacao, ficha_snapshot_em, osmolaridade_ref, unidade_osmolaridade, dose_ref,
                              unidade_dose_ref, volume_final_ref_ml, agua_recomendada_ml, fonte_osmolaridade,
                              classificacao_nutricional, grau_hidrolise, proteinas_hidrolisadas,
                              fonte_classificacao, tipo_formula, fibra_g_100, tipo_fibra, descricao_fibra, fonte_fibra,
                              gramas_por_medida, rotulo_medida, fabricante_snapshot, apresentacao_snapshot,
                              preco_embalagem_snapshot, emb_qtd_snapshot, emb_un_snapshot, fonte_ficha_snapshot,
                              url_ficha_snapshot, consultado_em_snapshot, versao_ficha_snapshot, preco_fonte_snapshot,
                              preco_vigente_em_snapshot, progressao_autorizada, volume_anterior_ml,
                              motivo_regressao, motivo_substituicao, suplemento_anterior)
                             VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (cur.lastrowid, s.get("id_suplemento"), s["nome"], s.get("modulo"), s["qtd_dia"],
                           s["unidade"], s.get("ml_oferta"), s.get("volume_inicial_ml"), s.get("meta_ml_oferta"),
                           s.get("incremento_diario_ml"), s.get("data_inicio_evolucao"), s.get("agua_ml"),
                           json.dumps(s.get("refeicoes") or [], ensure_ascii=False),
                           json.dumps(s.get("preparacoes") or [], ensure_ascii=False), int(bool(s.get("batido_fruta"))),
                           s.get("kcal_100"), s.get("ptn_100"), s.get("lip_100"), s.get("carb_100"), s.get("sod_100"),
                           s.get("ficha_observacao"), s.get("ficha_snapshot_em"), s.get("osmolaridade_ref"),
                           s.get("unidade_osmolaridade"), s.get("dose_ref"), s.get("unidade_dose_ref"),
                           s.get("volume_final_ref_ml"), s.get("agua_recomendada_ml"), s.get("fonte_osmolaridade"),
                           s.get("classificacao_nutricional"), s.get("grau_hidrolise"),
                           s.get("proteinas_hidrolisadas"), s.get("fonte_classificacao"), s.get("tipo_formula"),
                           s.get("fibra_g_100"), s.get("tipo_fibra"), s.get("descricao_fibra"), s.get("fonte_fibra"),
                           s.get("gramas_por_medida"), s.get("rotulo_medida"),
                           s.get("fabricante_snapshot"), s.get("apresentacao_snapshot"),
                           s.get("preco_embalagem_snapshot"), s.get("emb_qtd_snapshot"), s.get("emb_un_snapshot"),
                           s.get("fonte_ficha_snapshot"), s.get("url_ficha_snapshot"),
                           s.get("consultado_em_snapshot"), s.get("versao_ficha_snapshot"),
                           s.get("preco_fonte_snapshot"), s.get("preco_vigente_em_snapshot"),
                           int(bool(s.get("progressao_autorizada"))), s.get("volume_anterior_ml"),
                           s.get("motivo_regressao"), s.get("motivo_substituicao"),
                           s.get("suplemento_anterior")))
            copiados += 1
        c.commit()
    return copiados


def historico_paciente(db_path, id_paciente=None, nome=None):
    """Registros do paciente (mais recentes primeiro). Sem id, procura pelo nome exato.

    No mesmo dia (troca de leito) vem primeiro o registro criado por último (`id_registro` maior)."""
    with closing(conectar(db_path)) as c:
        if id_paciente:
            rows = _rows(c.execute(_SEL_REG + "WHERE R.id_paciente=? ORDER BY R.data DESC, R.id_registro DESC",
                                   (id_paciente,)))
        else:
            rows = _rows(c.execute(_SEL_REG + "WHERE LOWER(R.nome_paciente)=LOWER(?) "
                                   "ORDER BY R.data DESC, R.id_registro DESC", ((nome or "").strip(),)))
        return _anexar_evolucao(c, _anexar_suplementos(c, rows))


def _motivo_indica_transferencia_interna(motivo):
    """Reconhece a baixa técnica usada ao mover um paciente entre leitos."""
    texto = unicodedata.normalize("NFKD", str(motivo or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c)).casefold()
    return "transferencia interna" in texto


def _agrupar_internacoes(registros):
    """Agrupa registros diários em episódios, sem contar transferências como readmissões."""
    por_data = {}
    for registro in registros or []:
        try:
            data = date.fromisoformat(str(registro.get("data") or "")[:10])
        except (TypeError, ValueError):
            continue
        item = dict(registro)
        try:
            bruto = item.get("dados_json")
            item["_evolucao"] = json.loads(bruto) if bruto else {}
        except (TypeError, ValueError):
            item["_evolucao"] = {}
        por_data.setdefault(data, []).append(item)

    episodios = []
    anterior_data = None
    alta_hospitalar_anterior = False
    atual = None
    for data in sorted(por_data):
        dia = sorted(por_data[data], key=lambda r: int(r.get("id_registro") or 0))
        nova_internacao = atual is None
        if anterior_data is not None:
            intervalo = (data - anterior_data).days
            nova_internacao = intervalo > 1 or (intervalo > 0 and alta_hospitalar_anterior)
        if nova_internacao:
            atual = {"data_inicio": data.isoformat(), "data_fim": data.isoformat(), "_registros": []}
            episodios.append(atual)
        atual["data_fim"] = data.isoformat()
        atual["_registros"].extend(dia)

        altas = [r for r in dia if r.get("alta_em")]
        alta_mais_recente = max(
            altas,
            key=lambda r: (str(r.get("alta_em") or ""), int(r.get("id_registro") or 0)),
            default=None,
        )
        alta_hospitalar_anterior = bool(
            alta_mais_recente and not _motivo_indica_transferencia_interna(alta_mais_recente.get("alta_motivo"))
        )
        anterior_data = data

    resultado = []
    for episodio in episodios:
        registros_ep = episodio.pop("_registros")
        diagnostico = ""
        leitos = []
        alta_real = None
        for registro in registros_ep:
            texto = str((registro.get("_evolucao") or {}).get("diagnostico_internacao") or "").strip()
            if texto and not diagnostico:
                diagnostico = texto
            sigla = str(registro.get("sigla_setor") or "").strip()
            setor = str(registro.get("setor") or "").strip()
            codigo = str(registro.get("leito_codigo") or "").strip()
            local = f"{sigla or setor} {codigo}".strip() if (sigla or setor or codigo) else ""
            if local and local not in leitos:
                leitos.append(local)
            if registro.get("alta_em") and not _motivo_indica_transferencia_interna(registro.get("alta_motivo")):
                if alta_real is None or str(registro["alta_em"]) > str(alta_real):
                    alta_real = registro["alta_em"]
        episodio["diagnostico"] = diagnostico or None
        episodio["leitos"] = leitos
        episodio["leitos_texto"] = ", ".join(leitos)
        episodio["alta_em"] = alta_real
        episodio["registros_dia"] = len({r.get("data") for r in registros_ep})
        resultado.append(episodio)
    return list(reversed(resultado))


def _consultar_registros_internacoes(db_path, ids_pacientes):
    ids = list(dict.fromkeys(
        int(valor) for valor in (ids_pacientes or [])
        if not isinstance(valor, bool) and str(valor).strip().isdigit() and int(valor) > 0
    ))
    if not ids:
        return {}
    marcadores = ",".join("?" for _ in ids)
    with closing(conectar(db_path)) as c:
        rows = _rows(c.execute(
            "SELECT R.id_registro, R.id_paciente, R.data, R.alta_em, R.alta_motivo, "
            "L.codigo AS leito_codigo, S.nome AS setor, S.sigla AS sigla_setor, "
            "E.dados_json AS dados_json "
            "FROM Mapa_Registros R "
            "LEFT JOIN Mapa_Leitos L ON L.id_leito=R.id_leito "
            "LEFT JOIN Mapa_Setores S ON S.id_setor=L.id_setor "
            "LEFT JOIN Mapa_Evolucao_Dados E ON E.id_registro=R.id_registro "
            f"WHERE R.id_paciente IN ({marcadores}) "
            "ORDER BY R.id_paciente, R.data, R.id_registro",
            ids,
        ))
    por_paciente = {}
    for row in rows:
        por_paciente.setdefault(int(row["id_paciente"]), []).append(row)
    return por_paciente


def historico_internacoes_paciente(db_path, id_paciente):
    """Lista internações do paciente, da mais recente à mais antiga."""
    if isinstance(id_paciente, bool) or not str(id_paciente or "").strip().isdigit():
        return []
    registros = _consultar_registros_internacoes(db_path, [int(id_paciente)])
    return _agrupar_internacoes(registros.get(int(id_paciente), []))


def resumos_internacoes_pacientes(db_path, ids_pacientes):
    """Resumo em lote para a busca de cadastrados, evitando uma consulta por paciente."""
    registros = _consultar_registros_internacoes(db_path, ids_pacientes)
    resumos = {}
    for id_paciente, itens in registros.items():
        episodios = _agrupar_internacoes(itens)
        ultimo = episodios[0] if episodios else {}
        resumos[id_paciente] = {
            "total_internacoes": len(episodios),
            "diagnostico_ultima_internacao": ultimo.get("diagnostico"),
            "data_ultima_internacao": ultimo.get("data_inicio"),
        }
    return resumos


def historico_pesos_recentes(db_path, data_referencia, id_paciente=None, nome=None, dias=90):
    """Retorna somente data/peso recentes para a sugestão de perda ponderal da NRS.

    Evita carregar suplementos e evoluções de todo o histórico a cada recálculo da sidebar.
    """
    try:
        referencia = date.fromisoformat(str(data_referencia)[:10])
    except (TypeError, ValueError):
        referencia = date.today()
    inicio = (referencia - timedelta(days=max(1, int(dias)))).isoformat()
    fim = referencia.isoformat()
    filtro = "R.id_paciente=?" if id_paciente else "LOWER(R.nome_paciente)=LOWER(?)"
    valor = id_paciente if id_paciente else (nome or "").strip()
    if not valor:
        return []
    with closing(conectar(db_path)) as c:
        rows = c.execute(
            "SELECT R.data, R.peso_kg FROM Mapa_Registros R "
            f"WHERE {filtro} AND R.data>=? AND R.data<? "
            "ORDER BY R.data DESC, R.id_registro DESC",
            (valor, inicio, fim),
        ).fetchall()
    return [dict(row) for row in rows]


def registros_do_mes(db_path, ano, mes, id_setor=None):
    ini = date(ano, mes, 1).isoformat()
    fim = date(ano + (mes == 12), 1 if mes == 12 else mes + 1, 1).isoformat()
    par = [ini, fim]
    filtro = ""
    if id_setor:
        filtro = " AND L.id_setor=?"
        par.append(id_setor)
    with closing(conectar(db_path)) as c:
        rows = _rows(c.execute(_SEL_REG + "WHERE R.data >= ? AND R.data < ?" + filtro + " ORDER BY R.data", par))
        return _anexar_evolucao(c, _anexar_suplementos(c, rows))


def meses_com_dados(db_path):
    """[(ano, mes)] com registros, do mais recente ao mais antigo."""
    with closing(conectar(db_path)) as c:
        rows = c.execute("SELECT DISTINCT substr(data, 1, 7) AS ym FROM Mapa_Registros ORDER BY ym DESC").fetchall()
    return [(int(r["ym"][:4]), int(r["ym"][5:7])) for r in rows]


def obter_paciente(db_path, id_paciente):
    """Retorna cadastro básico e data de nascimento do paciente vinculado."""
    if not id_paciente:
        return None
    with closing(conectar(db_path)) as c:
        row = c.execute(
            "SELECT id_paciente, nome, data_nascimento, sexo FROM Pacientes WHERE id_paciente=?",
            (id_paciente,)).fetchone()
        return dict(row) if row else None


def listar_pacientes(db_path, filtro=""):
    with closing(conectar(db_path)) as c:
        like = f"%{filtro.strip()}%"
        return _rows(c.execute(
            "SELECT id_paciente, nome, data_nascimento, sexo FROM Pacientes "
            "WHERE nome LIKE ? ORDER BY nome LIMIT 300", (like,)))


def dias_do_mes(ano, mes):
    return calendar.monthrange(ano, mes)[1]


def ultimo_registro_paciente(db_path, id_paciente, data_limite=None, excluir_id_registro=None):
    """Busca o registro clínico mais recente por ID estável, nunca por nome/leito.

    Considera todos os setores e leitos. O registro atual pode ser excluído para
    recuperar apenas um episódio anterior do mesmo paciente.
    """
    if not id_paciente:
        return None
    parametros = [id_paciente]
    filtro_data = ""
    if data_limite:
        filtro_data = " AND R.data<=?"
        parametros.append(str(data_limite)[:10])
    filtro_exclusao = ""
    if excluir_id_registro not in (None, ""):
        filtro_exclusao = " AND R.id_registro<>?"
        parametros.append(int(excluir_id_registro))
    with closing(conectar(db_path)) as c:
        rows = _rows(c.execute(
            _SEL_REG + "WHERE R.id_paciente=?" + filtro_data + filtro_exclusao +
            " ORDER BY R.data DESC, R.id_registro DESC LIMIT 1",
            parametros,
        ))
        if not rows:
            return None
        return _anexar_evolucao(c, _anexar_suplementos(c, rows))[0]


def registro_paciente_em_data(db_path, id_paciente, data_iso):
    """Recupera o último registro do paciente em uma data exata, sem associar por leito/nome."""
    if not id_paciente:
        return None
    try:
        data = date.fromisoformat(str(data_iso)[:10]).isoformat()
    except (TypeError, ValueError):
        return None
    with closing(conectar(db_path)) as c:
        rows = _rows(c.execute(
            _SEL_REG + "WHERE R.id_paciente=? AND R.data=? "
            "ORDER BY R.id_registro DESC LIMIT 1",
            (id_paciente, data),
        ))
        if not rows:
            return None
        return _anexar_evolucao(c, _anexar_suplementos(c, rows))[0]
