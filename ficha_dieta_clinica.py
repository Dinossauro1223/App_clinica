# -*- coding: utf-8 -*-
"""Modelo, persistência e documentos da ficha clínica de dieta."""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import tempfile
import unicodedata
from datetime import date, datetime
from threading import RLock
from pathlib import Path

import gestao_alimentar_db as ga

TABELA_DIETAS = "Clinica_Fichas_Dieta"
TABELA_PREPARACOES = "Clinica_Preparacoes_Dieta"
MACROS = ("kcal", "proteina", "carboidrato", "lipidio")
_DB_INICIALIZADOS = set()
_INIT_LOCK = RLock()

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {TABELA_DIETAS} (
    id_ficha_dieta INTEGER PRIMARY KEY AUTOINCREMENT,
    id_paciente INTEGER,
    paciente_nome TEXT NOT NULL,
    data_atendimento TEXT NOT NULL,
    dados_json TEXT NOT NULL DEFAULT '{{}}',
    refeicoes_json TEXT NOT NULL DEFAULT '[]',
    combinados_json TEXT NOT NULL DEFAULT '[]',
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_clinica_dieta_paciente
    ON {TABELA_DIETAS}(id_paciente,data_atendimento);
CREATE TABLE IF NOT EXISTS {TABELA_PREPARACOES} (
    id_preparacao INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    categoria TEXT,
    rendimento REAL NOT NULL CHECK(rendimento>0),
    rendimento_texto TEXT,
    descricao TEXT,
    modo_preparo TEXT,
    ingredientes_json TEXT NOT NULL,
    nutrientes_json TEXT NOT NULL,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_clinica_preparacao_nome
    ON {TABELA_PREPARACOES}(nome COLLATE NOCASE);
"""


class ErroFichaDieta(ValueError):
    """Erro de validação da ficha clínica de dieta."""

EXAMES_REFERENCIAS = {
    "hemoglobina": (
        "Resultado abaixo do intervalo pode ser compatível com anemia. Correlacionar com índices hematimétricos, "
        "ferritina, saturação de transferrina, vitamina B12/folato e contexto clínico. Os pontos de corte dependem "
        "de idade, sexo e gestação; esta sugestão não estabelece diagnóstico.",
        "OMS. Guideline on haemoglobin cutoffs to define anaemia in individuals and populations. 2024.",
        "https://www.who.int/publications/i/item/9789240088542",
    ),
    "ferritina": (
        "Alterações podem refletir estoques de ferro, mas a ferritina também se eleva na inflamação. Correlacionar "
        "com hemograma, saturação de transferrina e marcadores inflamatórios (PCR/AGP), considerando idade e gestação.",
        "OMS. WHO guideline on use of ferritin concentrations to assess iron status in individuals and populations. 2020.",
        "https://www.who.int/tools/elena/interventions/ferritin-concentrations",
    ),
    "hemoglobina glicada": (
        "A HbA1c reflete a exposição glicêmica média de aproximadamente 2–3 meses. Anemia, variantes de hemoglobina, "
        "gestação e alterações da sobrevida eritrocitária podem interferir na relação entre HbA1c e glicemia; correlacionar "
        "com glicemias e método laboratorial padronizado.",
        "ADA. Standards of Care in Diabetes—2026, seções 2 e 6.",
        "https://diabetesjournals.org/care/issue/49/Supplement_1",
    ),
    "albumina": (
        "Albumina baixa pode acompanhar inflamação e doença aguda/crônica. Não deve ser usada isoladamente como "
        "marcador de desnutrição, proteína corporal total ou massa muscular; interpretar junto ao quadro inflamatório "
        "e clínico.",
        "Evans et al. The Use of Visceral Proteins as Nutrition Markers: An ASPEN Position Paper. 2021.",
        "https://doi.org/10.1002/ncp.10588",
    ),
    "pre albumina": (
        "Pré-albumina baixa pode acompanhar inflamação e doença aguda/crônica. Não deve ser usada isoladamente como "
        "marcador de desnutrição ou massa muscular; interpretar junto ao quadro inflamatório e clínico.",
        "Evans et al. The Use of Visceral Proteins as Nutrition Markers: An ASPEN Position Paper. 2021.",
        "https://doi.org/10.1002/ncp.10588",
    ),
    "albuminuria": (
        "Albuminúria acima do intervalo deve ser interpretada em conjunto com a TFG estimada e o contexto clínico. "
        "Um achado isolado deve ser confirmado; a classificação de DRC exige avaliação de cronicidade por pelo menos "
        "3 meses.",
        "KDIGO. 2024 Clinical Practice Guideline for the Evaluation and Management of CKD.",
        "https://kdigo.org/guidelines/ckd-evaluation-and-management/",
    ),
    "glicose": (
        "A interpretação depende das condições de coleta: jejum, glicemia casual, teste oral de tolerância ou horário "
        "após refeição. Correlacionar com sintomas e HbA1c; critérios diagnósticos e confirmação dependem do contexto "
        "clínico e do método laboratorial.",
        "ADA. Standards of Care in Diabetes—2026, seção 2 (diagnóstico e classificação).",
        "https://diabetesjournals.org/care/article/49/Supplement_1/S27/163926/2-Diagnosis-and-Classification-of-Diab",
    ),
    "creatinina": (
        "Uma alteração isolada da creatinina não confirma doença renal crônica. Correlacionar com estimativa da TFG, "
        "albuminúria, massa muscular, histórico e medidas repetidas; a cronicidade requer evidências por pelo menos "
        "3 meses.",
        "KDIGO. 2024 Clinical Practice Guideline for the Evaluation and Management of CKD.",
        "https://kdigo.org/guidelines/ckd-evaluation-and-management/",
    ),
    "taxa de filtracao glomerular": (
        "TFG estimada reduzida em uma única medição não confirma cronicidade. Reavaliar tendência, albuminúria e "
        "contexto clínico; a definição de DRC exige evidência de cronicidade por pelo menos 3 meses.",
        "KDIGO. 2024 Clinical Practice Guideline for the Evaluation and Management of CKD.",
        "https://kdigo.org/guidelines/ckd-evaluation-and-management/",
    ),
    "egfr": (
        "TFG estimada reduzida em uma única medição não confirma cronicidade. Reavaliar tendência, albuminúria e "
        "contexto clínico; a definição de DRC exige evidência de cronicidade por pelo menos 3 meses.",
        "KDIGO. 2024 Clinical Practice Guideline for the Evaluation and Management of CKD.",
        "https://kdigo.org/guidelines/ckd-evaluation-and-management/",
    ),
}


def _chave_exame(nome):
    texto = unicodedata.normalize("NFKD", str(nome or "").strip().lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


def sugestao_implicacao_exame(nome, classificacao):
    """Sugere observação breve e referenciada para analitos com fonte cadastrada."""
    status = str(classificacao or "").lower()
    if not (status.startswith("abaixo") or status.startswith("acima")):
        return None
    chave = _chave_exame(nome)
    aliases = (
        (("hemoglobina glicada", "hba1c", "a1c"), "hemoglobina glicada"),
        (("pre albumina", "transtirretina"), "pre albumina"),
        (("albuminuria", "microalbuminuria", "albumina urinaria",
          "relacao albumina creatinina", "acr urinario"), "albuminuria"),
        (("glicose", "glicemia", "glucose"), "glicose"),
        (("albumina",), "albumina"),
        (("ferritina",), "ferritina"),
        (("hemoglobina", "hb "), "hemoglobina"),
        (("creatinina",), "creatinina"),
        (("taxa de filtracao glomerular", "tfge", "egfr"), "taxa de filtracao glomerular"),
    )
    for nomes, canonico in aliases:
        if not any(alias in chave for alias in nomes):
            continue
        # A observação precisa corresponder à direção da alteração, sem extrapolar
        # resultados cujo contexto/intervalo não está coberto pela referência.
        if canonico == "hemoglobina" and not status.startswith("abaixo"):
            return None
        if canonico in {"hemoglobina glicada", "glicose", "creatinina"} and not status.startswith("acima"):
            return None
        if canonico in {"albumina", "pre albumina"} and not status.startswith("abaixo"):
            return None
        if canonico == "albuminuria" and not status.startswith("acima"):
            return None
        if canonico == "taxa de filtracao glomerular" and not status.startswith("abaixo"):
            return None
        texto, referencia, url = EXAMES_REFERENCIAS[canonico]
        return {"implicacoes": texto, "fonte": referencia + " " + url}
    return None


def _agora():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _json(valor):
    return json.dumps(valor if valor is not None else {}, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False)


def _ler_json(valor, padrao):
    try:
        resultado = json.loads(valor or "")
    except (TypeError, ValueError):
        return padrao
    return resultado if isinstance(resultado, type(padrao)) else padrao


def _numero(valor):
    if valor in (None, ""):
        return None
    try:
        numero = float(str(valor).strip().replace(".", "").replace(",", ".")
                       if isinstance(valor, str) and "," in valor else valor)
    except (TypeError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


def _data_iso(valor):
    texto = str(valor or "").strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(texto[:10], formato).date().isoformat()
        except (TypeError, ValueError):
            continue
    raise ErroFichaDieta("Informe a data de atendimento no formato DD/MM/AAAA.")


def inicializar(db_path):
    """Cria as tabelas clínicas sem modificar estoque, fichas da cozinha ou cadastros existentes."""
    chave = os.path.normcase(os.path.abspath(os.fspath(db_path)))
    with _INIT_LOCK:
        if chave in _DB_INICIALIZADOS and os.path.isfile(db_path):
            return
        ga.inicializar(db_path)
        conn = ga.conectar(db_path)
        try:
            conn.executescript(_SCHEMA)
            conn.commit()
        finally:
            conn.close()
        _DB_INICIALIZADOS.add(chave)


def listar_pacientes(db_path, termo=""):
    """Pesquisa todo o cadastro central sem o limite antigo de 300 pacientes."""
    inicializar(db_path)
    termo = str(termo or "").strip()
    conn = ga.conectar(db_path)
    try:
        if termo:
            padrao = "%" + termo + "%"
            rows = conn.execute(
                """SELECT id_paciente,nome,data_nascimento,sexo
                   FROM Pacientes
                   WHERE nome LIKE ? COLLATE NOCASE
                      OR CAST(id_paciente AS TEXT) LIKE ?
                   ORDER BY nome COLLATE NOCASE,id_paciente""",
                (padrao, padrao),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT id_paciente,nome,data_nascimento,sexo
                   FROM Pacientes ORDER BY nome COLLATE NOCASE,id_paciente"""
            ).fetchall()
        return [
            {"id_paciente": int(row[0]), "nome": row[1] or "",
             "data_nascimento": row[2] or "", "sexo": row[3] or ""}
            for row in rows
        ]
    finally:
        conn.close()


def pesquisar_tbca(db_path, termo="", limite=60):
    inicializar(db_path)
    return ga.buscar_alimentos_tbca_resumo(db_path, termo, limite)


def classificar_exame(valor, limite_inferior=None, limite_superior=None):
    """Classifica apenas contra os limites explícitos do laudo; nunca presume faixa universal."""
    numero = _numero(valor)
    minimo = _numero(limite_inferior)
    maximo = _numero(limite_superior)
    if numero is None:
        return "Valor inválido ou ausente"
    if minimo is None and maximo is None:
        return "Sem intervalo de referência"
    if minimo is not None and maximo is not None and minimo > maximo:
        return "Intervalo inválido"
    if minimo is not None and numero < minimo:
        return "Abaixo do intervalo informado"
    if maximo is not None and numero > maximo:
        return "Acima do intervalo informado"
    return "Dentro do intervalo informado"


def _buscar_alimento_tbca(conn, tbca_id):
    colunas = ", ".join(ga.NUTRIENTES)
    return conn.execute(
        f"SELECT id_tbca,alimento,{colunas} FROM {ga.TABELA_TBCA} WHERE id_tbca=?",
        (str(tbca_id),),
    ).fetchone()


def salvar_preparacao(db_path, nome, categoria, rendimento, ingredientes,
                       descricao="", modo_preparo="", rendimento_texto="", id_preparacao=None):
    """Salva receita clínica usando exclusivamente TBCA; não cria nem consulta item do Almoxarifado."""
    inicializar(db_path)
    nome = str(nome or "").strip()
    rendimento_n = _numero(rendimento)
    if not nome:
        raise ErroFichaDieta("Informe o nome da preparação.")
    if rendimento_n is None or rendimento_n <= 0:
        raise ErroFichaDieta("Informe um rendimento maior que zero.")
    if not isinstance(ingredientes, list) or not ingredientes:
        raise ErroFichaDieta("Adicione ao menos um ingrediente da TBCA.")
    conn = ga.conectar(db_path)
    preparados = []
    try:
        totais = {campo: 0.0 for campo in ga.NUTRIENTES}
        ausentes = {campo: 0 for campo in ga.NUTRIENTES}
        for ordem, item in enumerate(ingredientes, 1):
            if not isinstance(item, dict):
                raise ErroFichaDieta("Ingrediente inválido.")
            tbca_id = str(item.get("tbca_id") or "").strip()
            quantidade = _numero(item.get("quantidade_g"))
            if not tbca_id or quantidade is None or quantidade <= 0:
                raise ErroFichaDieta("Cada ingrediente precisa ter um alimento TBCA e quantidade em gramas maior que zero.")
            alimento = _buscar_alimento_tbca(conn, tbca_id)
            if alimento is None:
                raise ErroFichaDieta(f"O alimento TBCA {tbca_id} não foi encontrado.")
            registro = dict(alimento)
            preparado = {
                "ordem": ordem, "tbca_id": tbca_id,
                "nome": registro["alimento"], "quantidade_g": quantidade,
                "medida_caseira": str(item.get("medida_caseira") or "").strip(),
                "observacao": str(item.get("observacao") or "").strip(),
            }
            preparado["nutrientes_por_100g"] = {
                campo: registro.get(campo) for campo in ga.NUTRIENTES
            }
            for campo in ga.NUTRIENTES:
                valor = _numero(registro.get(campo))
                if valor is None:
                    ausentes[campo] += 1
                else:
                    totais[campo] += valor * quantidade / 100.0
            preparados.append(preparado)
        por_porcao = {
            campo: (totais[campo] / rendimento_n if ausentes[campo] == 0 else None)
            for campo in ga.NUTRIENTES
        }
        nutrientes = {
            "total_lote": {campo: (totais[campo] if ausentes[campo] == 0 else None)
                           for campo in ga.NUTRIENTES},
            "por_porcao": por_porcao,
            "ingredientes_sem_composicao": {
                campo: ausentes[campo] for campo in ga.NUTRIENTES if ausentes[campo]
            },
            "fonte": "TBCA (registro e ID preservados no momento do cadastro)",
        }
        agora = _agora()
        if id_preparacao is None:
            cur = conn.execute(
                f"""INSERT INTO {TABELA_PREPARACOES}
                    (nome,categoria,rendimento,rendimento_texto,descricao,modo_preparo,
                     ingredientes_json,nutrientes_json,criado_em,atualizado_em)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (nome, categoria, rendimento_n, str(rendimento_texto or "").strip(),
                 str(descricao or "").strip(), str(modo_preparo or "").strip(),
                 _json(preparados), _json(nutrientes), agora, agora),
            )
            id_preparacao = int(cur.lastrowid)
        else:
            cur = conn.execute(
                f"""UPDATE {TABELA_PREPARACOES} SET nome=?,categoria=?,rendimento=?,
                    rendimento_texto=?,descricao=?,modo_preparo=?,ingredientes_json=?,
                    nutrientes_json=?,atualizado_em=? WHERE id_preparacao=? AND ativo=1""",
                (nome, categoria, rendimento_n, str(rendimento_texto or "").strip(),
                 str(descricao or "").strip(), str(modo_preparo or "").strip(),
                 _json(preparados), _json(nutrientes), agora, int(id_preparacao)),
            )
            if cur.rowcount != 1:
                raise ErroFichaDieta("Preparação clínica não encontrada ou inativa.")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return obter_preparacao(db_path, "clinica", id_preparacao)


def listar_preparacoes(db_path, termo=""):
    """Une fichas já cadastradas na Gestão alimentar e receitas próprias da Clínica."""
    inicializar(db_path)
    chave = str(termo or "").strip().casefold()
    resultado = []
    for item in ga.listar_fichas_resumo(db_path):
        if not chave or chave in str(item.get("nome") or "").casefold():
            resultado.append({
                "origem": "gestao_alimentar", "id": int(item["id_ficha"]),
                "nome": item["nome"], "categoria": item.get("categoria") or "",
                "rendimento": item.get("porcoes"),
            })
    conn = ga.conectar(db_path)
    try:
        rows = conn.execute(
            f"SELECT id_preparacao,nome,categoria,rendimento FROM {TABELA_PREPARACOES} "
            "WHERE ativo=1 ORDER BY nome COLLATE NOCASE"
        ).fetchall()
        for row in rows:
            if not chave or chave in str(row["nome"] or "").casefold():
                resultado.append({
                    "origem": "clinica", "id": int(row["id_preparacao"]),
                    "nome": row["nome"], "categoria": row["categoria"] or "",
                    "rendimento": row["rendimento"],
                })
    finally:
        conn.close()
    resultado.sort(key=lambda x: (str(x["nome"]).casefold(), x["origem"]))
    return resultado


def obter_preparacao(db_path, origem, identificador):
    """Retorna snapshot nutricional e ingredientes, sem preço ou campos de estoque."""
    origem = str(origem or "").strip().lower()
    if origem == "gestao_alimentar":
        calculo = ga.calcular_ficha(db_path, int(identificador))
        ficha = calculo["ficha"]
        nutrientes = calculo["nutrientes_per_capita"]
        faltantes = calculo.get("nutrientes_faltantes") or {}
        macro = {
            campo: (
                None if int(faltantes.get(campo) or 0) > 0
                else _numero(nutrientes.get(campo))
            )
            for campo in MACROS
        }
        ingredientes = []
        for item in calculo["linhas"]:
            ingredientes.append({
                "nome": item.get("nome") or item.get("alimento_tbca") or "Ingrediente",
                "tbca_id": item.get("tbca_id"),
                "quantidade": item.get("qtd_per_capita"),
                "unidade": item.get("unidade") or "g",
                "medida_caseira": item.get("medida_caseira") or "",
            })
        return {
            "origem": origem, "id": int(identificador), "nome": ficha["nome"],
            "categoria": ficha.get("categoria") or "",
            "rendimento": ficha.get("porcoes") or 1,
            "rendimento_texto": f'{ficha.get("porcoes") or 1:g} porção(ões)',
            "descricao": ficha.get("descricao") or "",
            "modo_preparo": ficha.get("modo_preparo") or "",
            "etapas_preparo": ficha.get("etapas_preparo") or [],
            "ingredientes": ingredientes,
            "nutrientes_por_porcao": macro,
            "nutrientes_incompletos": [
                campo for campo in MACROS if macro.get(campo) is None
            ],
        }
    if origem != "clinica":
        raise ErroFichaDieta("Origem da preparação inválida.")
    conn = ga.conectar(db_path)
    try:
        row = conn.execute(
            f"SELECT * FROM {TABELA_PREPARACOES} WHERE id_preparacao=? AND ativo=1",
            (int(identificador),),
        ).fetchone()
        if row is None:
            raise ErroFichaDieta("Preparação clínica não encontrada.")
        dados = dict(row)
    finally:
        conn.close()
    ingredientes = _ler_json(dados.get("ingredientes_json"), [])
    nutrientes = _ler_json(dados.get("nutrientes_json"), {})
    por_porcao = nutrientes.get("por_porcao") or {}
    return {
        "origem": origem, "id": int(identificador), "nome": dados["nome"],
        "categoria": dados.get("categoria") or "",
        "rendimento": dados.get("rendimento") or 1,
        "rendimento_texto": dados.get("rendimento_texto") or "",
        "descricao": dados.get("descricao") or "",
        "modo_preparo": dados.get("modo_preparo") or "",
        "ingredientes": ingredientes,
        "nutrientes_por_porcao": {campo: _numero(por_porcao.get(campo)) for campo in MACROS},
        "nutrientes_incompletos": [
            campo for campo in MACROS if _numero(por_porcao.get(campo)) is None
        ],
    }


def comparar_substituicao(principal, alternativa):
    """Compara energia e macronutrientes por porção; não substitui avaliação profissional."""
    base = (principal or {}).get("nutrientes_por_porcao") or {}
    alt = (alternativa or {}).get("nutrientes_por_porcao") or {}
    resultado = {}
    for campo in MACROS:
        a, b = _numero(base.get(campo)), _numero(alt.get(campo))
        resultado[campo] = None if a in (None, 0) or b is None else round((b - a) / a * 100, 1)
    return resultado


def salvar_ficha_dieta(db_path, dados, id_ficha_dieta=None):
    inicializar(db_path)
    dados = dict(dados or {})
    nome = str(dados.get("paciente_nome") or "").strip()
    if not nome:
        raise ErroFichaDieta("Selecione ou informe o nome completo do paciente.")
    data_atendimento = _data_iso(dados.get("data_atendimento"))
    refeicoes = dados.get("refeicoes") or []
    if not isinstance(refeicoes, list):
        raise ErroFichaDieta("A lista de refeições está inválida.")
    refeicoes_salvar = []
    for ordem, refeicao in enumerate(refeicoes, 1):
        refeicao = dict(refeicao or {})
        preparacoes = refeicao.get("preparacoes") or []
        principais = [p for p in preparacoes if (p or {}).get("papel") == "principal"]
        substituicoes = [p for p in preparacoes if (p or {}).get("papel") == "substituicao"]
        if len(substituicoes) > 2:
            raise ErroFichaDieta("Cada refeição pode ter no máximo duas substituições.")
        if len(principais) > 1:
            raise ErroFichaDieta("Cada refeição deve ter apenas uma preparação principal.")
        preparacoes_validadas = []
        for item_preparacao in preparacoes:
            item_preparacao = dict(item_preparacao or {})
            quantidade = _numero(item_preparacao.get("quantidade_porcoes", 1))
            if quantidade is None or quantidade <= 0:
                raise ErroFichaDieta("A quantidade de porções de cada preparação deve ser maior que zero.")
            item_preparacao["quantidade_porcoes"] = quantidade
            preparacoes_validadas.append(item_preparacao)
        refeicoes_salvar.append({
            **refeicao, "ordem": ordem,
            "nome": str(refeicao.get("nome") or f"Refeição {ordem}").strip(),
            "horario": str(refeicao.get("horario") or "").strip(),
            "preparacoes": preparacoes_validadas,
        })
    try:
        id_paciente = int(dados["id_paciente"]) if dados.get("id_paciente") not in (None, "") else None
    except (TypeError, ValueError):
        raise ErroFichaDieta("Paciente selecionado inválido.")
    agora = _agora()
    conn = ga.conectar(db_path)
    try:
        # O primeiro atendimento também cria o cadastro central; não é necessário
        # desviar o profissional para uma tela antiga de cadastro de pacientes.
        if id_paciente is None:
            identificacao = ((dados.get("anamnese") or {}).get("identificacao") or {})
            nascimento = str(identificacao.get("data_nascimento") or "").strip()
            if not nascimento:
                raise ErroFichaDieta(
                    "Informe a data de nascimento para cadastrar um novo paciente."
                )
            normalizado = None
            for formato in ("%Y-%m-%d", "%d/%m/%Y"):
                try:
                    normalizado = datetime.strptime(nascimento[:10], formato).date().isoformat()
                    break
                except ValueError:
                    continue
            if normalizado is None:
                raise ErroFichaDieta("Informe a data de nascimento no formato DD/MM/AAAA.")
            nascimento = normalizado
            sexo_informado = str(identificacao.get("genero") or "").strip()
            sexo = {
                "feminino": "F", "mulher": "F",
                "masculino": "M", "homem": "M",
            }.get(sexo_informado.casefold(), sexo_informado or None)
            cur_paciente = conn.execute(
                "INSERT INTO Pacientes (nome,data_nascimento,sexo) VALUES(?,?,?)",
                (nome, nascimento, sexo),
            )
            id_paciente = int(cur_paciente.lastrowid)
            dados["id_paciente"] = id_paciente
        else:
            encontrado = conn.execute(
                "SELECT 1 FROM Pacientes WHERE id_paciente=?", (id_paciente,)
            ).fetchone()
            if not encontrado:
                # Compatibilidade com fichas antigas já vinculadas a um ID,
                # mas cujo cadastro central ainda não foi materializado.
                identificacao = ((dados.get("anamnese") or {}).get("identificacao") or {})
                nascimento = str(identificacao.get("data_nascimento") or "").strip() or None
                if nascimento:
                    normalizado = None
                    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
                        try:
                            normalizado = datetime.strptime(nascimento[:10], formato).date().isoformat()
                            break
                        except ValueError:
                            continue
                    if normalizado is None:
                        raise ErroFichaDieta("Informe a data de nascimento no formato DD/MM/AAAA.")
                    nascimento = normalizado
                sexo = str(identificacao.get("genero") or "").strip() or None
                conn.execute(
                    "INSERT INTO Pacientes (id_paciente,nome,data_nascimento,sexo) VALUES(?,?,?,?)",
                    (id_paciente, nome, nascimento, sexo),
                )
        if id_ficha_dieta is None:
            cur = conn.execute(
                f"""INSERT INTO {TABELA_DIETAS}
                    (id_paciente,paciente_nome,data_atendimento,dados_json,refeicoes_json,
                     combinados_json,criado_em,atualizado_em)
                    VALUES(?,?,?,?,?,?,?,?)""",
                (id_paciente, nome, data_atendimento, _json(dados.get("anamnese") or {}),
                 _json(refeicoes_salvar), _json(dados.get("combinados") or []), agora, agora),
            )
            id_ficha_dieta = int(cur.lastrowid)
        else:
            cur = conn.execute(
                f"""UPDATE {TABELA_DIETAS} SET id_paciente=?,paciente_nome=?,
                    data_atendimento=?,dados_json=?,refeicoes_json=?,combinados_json=?,
                    atualizado_em=? WHERE id_ficha_dieta=?""",
                (id_paciente, nome, data_atendimento, _json(dados.get("anamnese") or {}),
                 _json(refeicoes_salvar), _json(dados.get("combinados") or []), agora,
                 int(id_ficha_dieta)),
            )
            if cur.rowcount != 1:
                raise ErroFichaDieta("Ficha de dieta não encontrada.")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return int(id_ficha_dieta)


def obter_ficha_dieta(db_path, id_ficha_dieta):
    inicializar(db_path)
    conn = ga.conectar(db_path)
    try:
        row = conn.execute(
            f"SELECT * FROM {TABELA_DIETAS} WHERE id_ficha_dieta=?",
            (int(id_ficha_dieta),),
        ).fetchone()
        if row is None:
            return None
        dados = dict(row)
    finally:
        conn.close()
    return {
        "id_ficha_dieta": int(dados["id_ficha_dieta"]),
        "id_paciente": dados.get("id_paciente"),
        "paciente_nome": dados["paciente_nome"],
        "data_atendimento": dados["data_atendimento"],
        "anamnese": _ler_json(dados.get("dados_json"), {}),
        "refeicoes": _ler_json(dados.get("refeicoes_json"), []),
        "combinados": _ler_json(dados.get("combinados_json"), []),
        "criado_em": dados.get("criado_em"),
        "atualizado_em": dados.get("atualizado_em"),
    }


def listar_fichas_dieta(db_path, id_paciente, termo=""):
    """Lista todas as versões de ficha do paciente, sem atualizar ou sobrescrever registros."""
    inicializar(db_path)
    conn = ga.conectar(db_path)
    try:
        sql = f"""SELECT id_ficha_dieta,id_paciente,paciente_nome,data_atendimento,
                         dados_json,criado_em,atualizado_em
                  FROM {TABELA_DIETAS} WHERE id_paciente=?"""
        args = [int(id_paciente)]
        termo = str(termo or "").strip()
        if termo:
            sql += " AND (paciente_nome LIKE ? COLLATE NOCASE OR CAST(id_ficha_dieta AS TEXT) LIKE ?)"
            args.extend(("%" + termo + "%", "%" + termo + "%"))
        sql += " ORDER BY data_atendimento DESC,criado_em DESC,id_ficha_dieta DESC"
        rows = conn.execute(sql, args).fetchall()
        resultado = []
        for row in rows:
            anamnese = _ler_json(row["dados_json"], {})
            identificacao = anamnese.get("identificacao") or {}
            hora = str(identificacao.get("hora_atendimento") or "").strip()
            if not hora:
                try:
                    hora = datetime.fromisoformat(str(row["criado_em"])).strftime("%H:%M")
                except (TypeError, ValueError):
                    hora = "—"
            resultado.append({
                "id_ficha_dieta": int(row["id_ficha_dieta"]),
                "id_paciente": row["id_paciente"],
                "paciente_nome": row["paciente_nome"],
                "data_atendimento": row["data_atendimento"],
                "hora_atendimento": hora,
                "criado_em": row["criado_em"],
                "atualizado_em": row["atualizado_em"],
            })
        return resultado
    finally:
        conn.close()


def _texto(valor, padrao="Não informado"):
    texto = str(valor or "").strip()
    return texto if texto else padrao


def _formatar_valor_anamnese(valor):
    if valor is None or valor == "":
        return None
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    if isinstance(valor, (list, tuple)):
        return ", ".join(str(item) for item in valor) if valor else "Nenhum registrado"
    if isinstance(valor, dict):
        if "percentual_gordura" in valor and "massa_livre_gordura_kg" in valor:
            return (
                f"Gordura corporal estimada: {float(valor['percentual_gordura']):.1f}% "
                f"({float(valor.get('massa_gorda_kg') or 0):.1f} kg); "
                f"massa livre de gordura: {float(valor['massa_livre_gordura_kg']):.1f} kg. "
                f"Método: {valor.get('metodo') or 'não informado'}."
            )
        if "tipo" in valor and len(valor) == 1:
            return "Diabetes mellitus: " + str(valor.get("tipo") or "")
        if "modalidade" in valor:
            partes_renais = ["DRC — modalidade: " + str(valor["modalidade"])]
            if valor.get("estagio"):
                partes_renais.append("Estágio: " + str(valor["estagio"]))
            if valor.get("tfge_ml_min_173") not in (None, ""):
                partes_renais.append(
                    "TFGe: " + str(valor["tfge_ml_min_173"]) + " mL/min/1,73 m²"
                )
            return "; ".join(partes_renais)
        if "diabetes" in valor or "drc" in valor:
            partes = []
            diabetes = valor.get("diabetes") or {}
            renal = valor.get("drc") or {}
            if diabetes.get("tipo"):
                partes.append("Diabetes mellitus: " + str(diabetes["tipo"]))
            if renal.get("modalidade"):
                partes.append("DRC — modalidade: " + str(renal["modalidade"]))
            if renal.get("estagio"):
                partes.append("Estágio: " + str(renal["estagio"]))
            if renal.get("tfge_ml_min_173"):
                partes.append("TFGe: " + str(renal["tfge_ml_min_173"]) + " mL/min/1,73 m²")
            return "; ".join(partes) if partes else None
        return json.dumps(valor, ensure_ascii=False, sort_keys=True)
    return str(valor)


def _preparacao_principal(refeicao):
    return next((p for p in (refeicao.get("preparacoes") or [])
                 if (p or {}).get("papel") == "principal"), None)


def _resumo_dieta(dados):
    linhas = []
    total_kcal = 0.0
    macros = {"proteina": 0.0, "carboidrato": 0.0, "lipidio": 0.0}
    faltam_kcal = False
    preparacoes = {}
    calorias_refeicoes = []
    for refeicao in dados.get("refeicoes") or []:
        principal = _preparacao_principal(refeicao)
        nome = str(refeicao.get("nome") or "Refeição")
        kcal = None
        if principal:
            receita = principal.get("receita") or {}
            nutrientes = receita.get("nutrientes_por_porcao") or {}
            qtd = _numero(principal.get("quantidade_porcoes")) or 1.0
            kcal_base = _numero(nutrientes.get("kcal"))
            if kcal_base is None:
                faltam_kcal = True
            else:
                kcal = kcal_base * qtd
                total_kcal += kcal
            for campo in macros:
                valor = _numero(nutrientes.get(campo))
                if valor is None:
                    macros[campo] = None
                elif macros[campo] is not None:
                    macros[campo] += valor * qtd
            chave = (receita.get("origem"), receita.get("id"), receita.get("nome"))
            preparacoes[chave] = receita
        else:
            # Refeição incluída no plano sem preparação principal ainda não tem energia/macros.
            faltam_kcal = True
            for campo in macros:
                macros[campo] = None
        calorias_refeicoes.append((nome, kcal))
        for item in refeicao.get("preparacoes") or []:
            receita = (item or {}).get("receita") or {}
            chave = (receita.get("origem"), receita.get("id"), receita.get("nome"))
            if receita.get("nome"):
                preparacoes[chave] = receita
    return {
        "kcal_dia": None if faltam_kcal else total_kcal,
        "macros_dia": macros,
        "kcal_por_refeicao": calorias_refeicoes,
        "preparacoes": list(preparacoes.values()),
    }


def _criar_graficos(dados, pasta):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    resumo = _resumo_dieta(dados)
    caminhos = {}
    nomes = [x[0] for x in resumo["kcal_por_refeicao"]]
    pares_validos = [(nome, valor) for nome, valor in resumo["kcal_por_refeicao"] if valor is not None]
    fig, ax = plt.subplots(figsize=(8.0, 3.6))
    if pares_validos:
        ax.bar([x[0] for x in pares_validos], [x[1] for x in pares_validos])
        ax.tick_params(axis="x", rotation=25, labelsize=8)
        ax.set_ylabel("kcal")
        ax.set_title("Energia diária proposta por refeição")
        ax.grid(axis="y", alpha=0.25)
        if len(pares_validos) < len(nomes):
            ax.text(
                0.99, 0.98, "Refeições sem cálculo não aparecem no gráfico",
                ha="right", va="top", transform=ax.transAxes, fontsize=8
            )
    else:
        ax.text(0.5, 0.5, "Energia não calculada: selecione preparações e confira a TBCA",
                ha="center", va="center", transform=ax.transAxes)
        ax.set_title("Energia diária proposta por refeição")
        ax.set_axis_off()
    fig.tight_layout()
    caminhos["dia"] = str(Path(pasta) / "energia_dia.png")
    fig.savefig(caminhos["dia"], dpi=150)
    plt.close(fig)

    for indice, receita in enumerate(resumo["preparacoes"], 1):
        nutrientes = receita.get("nutrientes_por_porcao") or {}
        rotulos = ["Proteína", "Carboidrato", "Lipídios"]
        campos = ["proteina", "carboidrato", "lipidio"]
        valores = [_numero(nutrientes.get(campo)) for campo in campos]
        fig, ax = plt.subplots(figsize=(6.2, 3.0))
        ax.set_title("Macronutrientes — " + _texto(receita.get("nome"), "Preparação"))
        if any(valor is None for valor in valores):
            ax.text(0.5, 0.5, "Composição nutricional incompleta na TBCA",
                    ha="center", va="center", transform=ax.transAxes)
            ax.set_axis_off()
        else:
            ax.bar(rotulos, valores)
            ax.set_ylabel("g por porção")
            ax.grid(axis="y", alpha=0.25)
        fig.tight_layout()
        caminho = str(Path(pasta) / f"macros_{indice}.png")
        fig.savefig(caminho, dpi=150)
        plt.close(fig)
        caminhos[(receita.get("origem"), receita.get("id"), receita.get("nome"))] = caminho
    return caminhos, resumo


def _texto_receita(preparacao):
    if not preparacao:
        return "Não definida"
    receita = preparacao.get("receita") or {}
    nome = _texto(receita.get("nome"))
    quantidade = _numero(preparacao.get("quantidade_porcoes"))
    if quantidade is not None:
        unidade = "porção" if quantidade == 1 else "porções"
        nome += f" ({quantidade:g} {unidade})"
    return nome


def exportar_docx(db_path, id_ficha_dieta, destino):
    from docx import Document
    from docx.shared import Inches, Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT

    dados = obter_ficha_dieta(db_path, id_ficha_dieta)
    if not dados:
        raise ErroFichaDieta("Ficha de dieta não encontrada.")
    destino = Path(destino).expanduser().resolve()
    destino.parent.mkdir(parents=True, exist_ok=True)
    documento = Document()
    secao = documento.sections[0]
    secao.top_margin = Inches(0.55)
    secao.bottom_margin = Inches(0.55)
    secao.left_margin = Inches(0.55)
    secao.right_margin = Inches(0.55)
    estilo = documento.styles["Normal"]
    estilo.font.name = "Arial"
    estilo.font.size = Pt(9)

    p = documento.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(dados["paciente_nome"].upper())
    r.bold = True
    r.font.name = "Arial"
    r.font.size = Pt(16)
    p = documento.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    anamnese = dados.get("anamnese") or {}
    identificacao = anamnese.get("identificacao") or {}
    hora_atendimento = str(identificacao.get("hora_atendimento") or "").strip()
    texto_data = "Data do atendimento: " + date.fromisoformat(dados["data_atendimento"]).strftime("%d/%m/%Y")
    if hora_atendimento:
        texto_data += " · Horário: " + hora_atendimento
    p.add_run(texto_data)
    p = documento.add_paragraph()
    p.paragraph_format.space_after = Pt(10)
    p.add_run("Nutricionista responsável: __________________________________________________")
    p = documento.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("DIETA PROPOSTA")
    r.bold = True
    r.font.size = Pt(13)

    tabela = documento.add_table(rows=1, cols=4)
    tabela.style = "Table Grid"
    tabela.alignment = WD_TABLE_ALIGNMENT.CENTER
    titulos = ("Refeição / horário", "Preparação do paciente", "Substituição 1", "Substituição 2")
    for celula, rotulo in zip(tabela.rows[0].cells, titulos):
        celula.text = rotulo
        celula.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        for run in celula.paragraphs[0].runs:
            run.bold = True
    for refeicao in dados.get("refeicoes") or []:
        linha = tabela.add_row().cells
        linha[0].text = _texto(refeicao.get("nome")) + "\n" + _texto(refeicao.get("horario"), "Horário não definido")
        preparacoes = refeicao.get("preparacoes") or []
        principal = next((x for x in preparacoes if x.get("papel") == "principal"), None)
        substituicoes = [x for x in preparacoes if x.get("papel") == "substituicao"][:2]
        linha[1].text = _texto_receita(principal)
        linha[2].text = _texto_receita(substituicoes[0] if substituicoes else None)
        linha[3].text = _texto_receita(substituicoes[1] if len(substituicoes) > 1 else None)
        for celula in linha:
            celula.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER

    combinados = [str(x or "").strip() for x in dados.get("combinados") or [] if str(x or "").strip()]
    if combinados:
        p = documento.add_paragraph()
        p.paragraph_format.space_before = Pt(10)
        r = p.add_run("COMBINADOS")
        r.bold = True
        r.font.size = Pt(12)
        for indice, combinado in enumerate(combinados, 1):
            p = documento.add_paragraph(f"{indice}º {combinado}")
            p.paragraph_format.space_after = Pt(5)

    resumo = _resumo_dieta(dados)
    anamnese = dados.get("anamnese") or {}
    exames = anamnese.get("exames") or []
    medicamentos = anamnese.get("medicamentos") or []
    historico = anamnese.get("historico_doencas") or []
    familiar = anamnese.get("historico_familiar") or []
    with tempfile.TemporaryDirectory(prefix="nutrilab_dieta_") as pasta:
        graficos, resumo = _criar_graficos(dados, pasta)
        documento.add_page_break()
        documento.add_heading("FICHAS DAS PREPARAÇÕES", level=1)
        for indice, receita in enumerate(resumo["preparacoes"], 1):
            documento.add_heading(f'{indice}. {_texto(receita.get("nome"))}', level=2)
            documento.add_paragraph("Rendimento esperado: " + _texto(receita.get("rendimento_texto")))
            documento.add_paragraph("Descrição: " + _texto(receita.get("descricao"), "Não informada"))
            documento.add_heading("Ingredientes", level=3)
            ingredientes = receita.get("ingredientes") or []
            tab = documento.add_table(rows=1, cols=3)
            tab.style = "Table Grid"
            for cell, text in zip(tab.rows[0].cells, ("Ingrediente", "Quantidade", "Medida caseira")):
                cell.text = text
            for item in ingredientes:
                cells = tab.add_row().cells
                qtd = item.get("quantidade_g")
                if qtd is None:
                    qtd = item.get("quantidade")
                unidade = item.get("unidade") or ("g" if item.get("quantidade_g") is not None else "")
                cells[0].text = _texto(item.get("nome"))
                cells[1].text = (f"{qtd:g} {unidade}" if isinstance(qtd, (int, float)) else _texto(qtd))
                cells[2].text = _texto(item.get("medida_caseira"))
            documento.add_heading("Modo de preparo", level=3)
            modo = receita.get("modo_preparo") or ""
            if receita.get("etapas_preparo"):
                modo = "\n".join(
                    f'{etapa.get("ordem")}. {etapa.get("instrucao")}'
                    for etapa in receita["etapas_preparo"]
                )
            documento.add_paragraph(_texto(modo))
            macros = receita.get("nutrientes_por_porcao") or {}
            documento.add_paragraph(
                "Por porção: " + " | ".join(
                    f'{rotulo}: {_texto(macros.get(chave), "não calculado")}{unidade}'
                    for chave, rotulo, unidade in (
                        ("kcal", "Energia", " kcal"), ("proteina", "Proteínas", " g"),
                        ("carboidrato", "Carboidratos", " g"), ("lipidio", "Lipídios", " g"),
                    )
                )
            )
            caminho = graficos.get((receita.get("origem"), receita.get("id"), receita.get("nome")))
            if caminho and Path(caminho).is_file():
                documento.add_picture(caminho, width=Inches(5.0))
        documento.add_page_break()
        p = documento.add_paragraph()
        r = p.add_run("ANAMNESE E AVALIAÇÃO NUTRICIONAL")
        r.bold = True
        r.font.size = Pt(13)
        secoes = [
            ("Identificação e antropometria", anamnese.get("identificacao") or {}),
            ("Condições socioeconômicas e estrutura domiciliar", anamnese.get("social") or {}),
            ("Escalas clínicas", anamnese.get("escalas") or {}),
            ("Metas nutricionais", anamnese.get("metas") or {}),
            ("Detalhamento de DM e DRC", anamnese.get("condicoes_especificas") or {}),
        ]
        for titulo, campos in secoes:
            if not campos:
                continue
            documento.add_heading(titulo, level=2)
            for chave, valor in campos.items():
                valor_formatado = _formatar_valor_anamnese(valor)
                if valor_formatado is not None:
                    documento.add_paragraph(
                        f"{str(chave).replace('_', ' ').capitalize()}: {valor_formatado}"
                    )
        if exames:
            documento.add_heading("Exames laboratoriais", level=2)
            tab = documento.add_table(rows=1, cols=5)
            tab.style = "Table Grid"
            for cell, text in zip(tab.rows[0].cells, ("Exame", "Resultado", "Referência", "Classificação", "Implicações / fonte")):
                cell.text = text
            for exame in exames:
                cells = tab.add_row().cells
                cells[0].text = _texto(exame.get("nome"))
                cells[1].text = _texto(exame.get("valor")) + " " + str(exame.get("unidade") or "")
                cells[2].text = _texto(exame.get("referencia"))
                cells[3].text = _texto(exame.get("classificacao"))
                cells[4].text = _texto(exame.get("implicacoes"), "") + (
                    ("\nFonte: " + str(exame.get("fonte"))) if exame.get("fonte") else "")
        if medicamentos:
            documento.add_heading("Medicamentos em uso", level=2)
            tab_meds = documento.add_table(rows=1, cols=5)
            tab_meds.style = "Table Grid"
            for cell, rotulo in zip(
                tab_meds.rows[0].cells,
                ("Medicamento", "Dose", "Via", "Frequência/horário", "Indicação")
            ):
                cell.text = rotulo
            for medicamento in medicamentos:
                cells = tab_meds.add_row().cells
                for cell, chave in zip(cells, ("nome", "dose", "via", "frequencia", "indicacao")):
                    cell.text = _texto(medicamento.get(chave), "—")
        if historico or familiar:
            documento.add_heading("Histórico de doenças", level=2)
            documento.add_paragraph("Relatadas pelo paciente: " + (", ".join(historico) if historico else "Não informado"))
            documento.add_paragraph("Histórico familiar: " + (", ".join(familiar) if familiar else "Não informado"))
        documento.add_heading("Recordatório alimentar de 24 horas", level=2)
        for refeicao in dados.get("refeicoes") or []:
            if refeicao.get("recordatorio"):
                documento.add_paragraph(
                    f'{_texto(refeicao.get("nome"))} ({_texto(refeicao.get("horario"))}): {refeicao["recordatorio"]}'
                )
        documento.add_heading("Energia diária proposta", level=2)
        if resumo["kcal_dia"] is None:
            documento.add_paragraph("Cálculo energético incompleto: há preparações sem composição disponível na TBCA.")
        else:
            documento.add_paragraph(f'Total estimado das preparações principais: {resumo["kcal_dia"]:.1f} kcal/dia.')
        documento.add_picture(graficos["dia"], width=Inches(6.2))

    documento.save(destino)
    return str(destino)


def _pdf_seguro(texto):
    texto = str(texto or "")
    substituicoes = {"—": "-", "–": "-", "•": "-", "º": "o", "×": "x", "µ": "u", "²": "2"}
    for origem, destino in substituicoes.items():
        texto = texto.replace(origem, destino)
    return texto.encode("latin-1", "replace").decode("latin-1")


def _pdf_largura_total_util(pdf):
    """Largura imprimível real da página, independente da posição atual do cursor."""
    return max(1.0, float(pdf.w - pdf.l_margin - pdf.r_margin))


def _pdf_cell_largura_total(pdf, altura, texto, **opcoes):
    """Desenha uma linha na largura útil total, sempre reiniciando na margem esquerda."""
    pdf.set_x(pdf.l_margin)
    pdf.cell(_pdf_largura_total_util(pdf), altura, texto, **opcoes)


def _pdf_multicell_largura_total(pdf, altura, texto, **opcoes):
    """Desenha texto multilinha na largura útil total, evitando largura zero no cursor."""
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(_pdf_largura_total_util(pdf), altura, texto, **opcoes)


def _quebrar_pdf(pdf, texto, largura):
    palavras = _pdf_seguro(texto).split()
    linhas, atual = [], ""
    for palavra in palavras:
        teste = (atual + " " + palavra).strip()
        if atual and pdf.get_string_width(teste) > largura - 2:
            linhas.append(atual)
            atual = palavra
        else:
            atual = teste
    linhas.append(atual or " ")
    return linhas


def _pdf_linha_tabela(pdf, valores, larguras, altura_linha=5):
    x0, y0 = pdf.l_margin, pdf.get_y()
    quebradas = [_quebrar_pdf(pdf, valor, largura) for valor, largura in zip(valores, larguras)]
    altura = max(len(linhas) for linhas in quebradas) * altura_linha + 2
    if y0 + altura > pdf.page_break_trigger:
        pdf.add_page()
        y0 = pdf.get_y()
        x0 = pdf.l_margin
    x = x0
    for largura, linhas in zip(larguras, quebradas):
        pdf.rect(x, y0, largura, altura)
        pdf.set_xy(x + 1, y0 + 1)
        pdf.multi_cell(largura - 2, altura_linha, "\n".join(linhas), border=0)
        x += largura
    pdf.set_xy(x0, y0 + altura)


def exportar_pdf(db_path, id_ficha_dieta, destino):
    from fpdf import FPDF

    dados = obter_ficha_dieta(db_path, id_ficha_dieta)
    if not dados:
        raise ErroFichaDieta("Ficha de dieta não encontrada.")
    destino = Path(destino).expanduser().resolve()
    destino.parent.mkdir(parents=True, exist_ok=True)
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_margins(15, 12, 15)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_title("Ficha de dieta - " + dados["paciente_nome"])
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    _pdf_multicell_largura_total(pdf, 8, _pdf_seguro(dados["paciente_nome"].upper()), align="C")
    pdf.set_font("Helvetica", "", 10)
    anamnese = dados.get("anamnese") or {}
    identificacao = anamnese.get("identificacao") or {}
    texto_data = "Data do atendimento: " + date.fromisoformat(dados["data_atendimento"]).strftime("%d/%m/%Y")
    hora_atendimento = str(identificacao.get("hora_atendimento") or "").strip()
    if hora_atendimento:
        texto_data += " | Horario: " + hora_atendimento
    _pdf_cell_largura_total(pdf, 7, _pdf_seguro(texto_data), ln=1, align="C")
    pdf.ln(3)
    _pdf_cell_largura_total(pdf, 7, _pdf_seguro("Nutricionista responsavel: __________________________________________"), ln=1)
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 13)
    _pdf_cell_largura_total(pdf, 8, "DIETA PROPOSTA", ln=1, align="C")
    larguras = [36, 48, 48, 48]
    pdf.set_font("Helvetica", "B", 8)
    _pdf_linha_tabela(pdf, ["Refeicao / horario", "Preparacao do paciente", "Substituicao 1", "Substituicao 2"], larguras)
    pdf.set_font("Helvetica", "", 8)
    for refeicao in dados.get("refeicoes") or []:
        preparacoes = refeicao.get("preparacoes") or []
        principal = next((x for x in preparacoes if x.get("papel") == "principal"), None)
        subs = [x for x in preparacoes if x.get("papel") == "substituicao"][:2]
        _pdf_linha_tabela(pdf, [
            _texto(refeicao.get("nome")) + "\n" + _texto(refeicao.get("horario"), "Horario nao definido"),
            _texto_receita(principal), _texto_receita(subs[0] if subs else None),
            _texto_receita(subs[1] if len(subs) > 1 else None),
        ], larguras)
    combinados = [str(x or "").strip() for x in dados.get("combinados") or [] if str(x or "").strip()]
    if combinados:
        pdf.ln(4)
        pdf.set_font("Helvetica", "B", 11)
        _pdf_cell_largura_total(pdf, 7, "COMBINADOS", ln=1)
        pdf.set_font("Helvetica", "", 9)
        for i, combinado in enumerate(combinados, 1):
            _pdf_multicell_largura_total(pdf, 5, _pdf_seguro(f"{i}o {combinado}"))
            pdf.ln(1)

    resumo = _resumo_dieta(dados)
    with tempfile.TemporaryDirectory(prefix="nutrilab_dieta_pdf_") as pasta:
        graficos, resumo = _criar_graficos(dados, pasta)
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 13)
        _pdf_cell_largura_total(pdf, 8, "FICHAS DAS PREPARACOES", ln=1)
        for indice, receita in enumerate(resumo["preparacoes"], 1):
            pdf.ln(4)
            pdf.set_font("Helvetica", "B", 11)
            _pdf_multicell_largura_total(pdf, 6, _pdf_seguro(f'{indice}. {_texto(receita.get("nome"))}'))
            pdf.set_font("Helvetica", "", 9)
            _pdf_multicell_largura_total(pdf, 5, _pdf_seguro("Rendimento esperado: " + _texto(receita.get("rendimento_texto"))))
            ingredientes = receita.get("ingredientes") or []
            pdf.set_font("Helvetica", "B", 9)
            _pdf_cell_largura_total(pdf, 6, "Ingredientes", ln=1)
            pdf.set_font("Helvetica", "", 8)
            for item in ingredientes:
                quantidade = item.get("quantidade_g")
                unidade = "g"
                if quantidade is None:
                    quantidade, unidade = item.get("quantidade"), item.get("unidade") or ""
                _pdf_multicell_largura_total(pdf, 4, _pdf_seguro(
                    f'{_texto(item.get("nome"))}: {_texto(quantidade)} {unidade} | '
                    f'Medida caseira: {_texto(item.get("medida_caseira"))}'
                ))
            pdf.set_font("Helvetica", "B", 9)
            _pdf_cell_largura_total(pdf, 6, "Modo de preparo", ln=1)
            pdf.set_font("Helvetica", "", 8)
            modo = receita.get("modo_preparo") or ""
            if receita.get("etapas_preparo"):
                modo = "\n".join(str(x.get("instrucao") or "") for x in receita["etapas_preparo"])
            _pdf_multicell_largura_total(pdf, 4, _pdf_seguro(_texto(modo)))
            nutrientes = receita.get("nutrientes_por_porcao") or {}
            pdf.ln(1)
            _pdf_multicell_largura_total(pdf, 4, _pdf_seguro(
                "Por porcao: Energia " + _texto(nutrientes.get("kcal"), "nao calculada") + " kcal | Proteina " +
                _texto(nutrientes.get("proteina"), "nao calculada") + " g | Carboidratos " +
                _texto(nutrientes.get("carboidrato"), "nao calculados") + " g | Lipidios " +
                _texto(nutrientes.get("lipidio"), "nao calculados") + " g"
            ))
            caminho = graficos.get((receita.get("origem"), receita.get("id"), receita.get("nome")))
            if caminho and Path(caminho).is_file():
                pdf.image(caminho, w=125)
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 13)
        _pdf_cell_largura_total(pdf, 8, "ANAMNESE E AVALIACAO NUTRICIONAL", ln=1)
        pdf.set_font("Helvetica", "", 9)
        anamnese = dados.get("anamnese") or {}
        for titulo, campos in (
            ("Identificacao e antropometria", anamnese.get("identificacao") or {}),
            ("Condicoes socioeconomicas", anamnese.get("social") or {}),
            ("Escalas clinicas", anamnese.get("escalas") or {}),
            ("Metas nutricionais", anamnese.get("metas") or {}),
            ("Detalhamento de DM e DRC", anamnese.get("condicoes_especificas") or {}),
        ):
            if not campos:
                continue
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 10)
            _pdf_cell_largura_total(pdf, 6, _pdf_seguro(titulo), ln=1)
            pdf.set_font("Helvetica", "", 8)
            for chave, valor in campos.items():
                valor_formatado = _formatar_valor_anamnese(valor)
                if valor_formatado is not None:
                    # Reposiciona na margem esquerda: o cursor pode permanecer
                    # no limite direito após uma célula de largura automática.
                    _pdf_multicell_largura_total(
                        pdf, 4, _pdf_seguro(
                            f"{str(chave).replace('_', ' ').capitalize()}: {valor_formatado}"
                        )
                    )
        exames = anamnese.get("exames") or []
        medicamentos = anamnese.get("medicamentos") or []
        if exames:
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 10)
            _pdf_cell_largura_total(pdf, 6, "Exames laboratoriais", ln=1)
            pdf.set_font("Helvetica", "", 8)
            for exame in exames:
                _pdf_multicell_largura_total(pdf, 4, _pdf_seguro(
                    f'{_texto(exame.get("nome"))}: {_texto(exame.get("valor"))} {exame.get("unidade") or ""} | '
                    f'Referencia: {_texto(exame.get("referencia"))} | {_texto(exame.get("classificacao"))}. '
                    f'{exame.get("implicacoes") or ""} Fonte: {exame.get("fonte") or "Nao informada"}'
                ))
        if medicamentos:
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 10)
            _pdf_cell_largura_total(pdf, 6, "Medicamentos em uso", ln=1)
            pdf.set_font("Helvetica", "", 8)
            for medicamento in medicamentos:
                partes = [
                    f'{rotulo}: {medicamento.get(chave) or "—"}'
                    for chave, rotulo in (
                        ("nome", "Medicamento"), ("dose", "Dose"),
                        ("via", "Via"), ("frequencia", "Frequencia"),
                        ("indicacao", "Indicacao")
                    )
                ]
                _pdf_multicell_largura_total(pdf, 4, _pdf_seguro(" | ".join(partes)))
        for titulo, chave in (("Historico de doencas relatadas", "historico_doencas"),
                              ("Historico familiar", "historico_familiar")):
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 10)
            _pdf_cell_largura_total(pdf, 6, titulo, ln=1)
            pdf.set_font("Helvetica", "", 8)
            _pdf_multicell_largura_total(pdf, 4, _pdf_seguro(", ".join(anamnese.get(chave) or []) or "Nao informado"))
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 10)
        _pdf_cell_largura_total(pdf, 6, "Energia diaria proposta", ln=1)
        pdf.set_font("Helvetica", "", 9)
        valor_kcal = "calculo incompleto" if resumo["kcal_dia"] is None else f'{resumo["kcal_dia"]:.1f} kcal/dia'
        _pdf_multicell_largura_total(pdf, 5, _pdf_seguro("Energia das preparacoes principais: " + valor_kcal))
        pdf.image(graficos["dia"], w=175)

    pdf.output(str(destino))
    return str(destino)
