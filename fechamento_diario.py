# -*- coding: utf-8 -*-
"""Snapshot diário versionado do NutriLab.

Este módulo somente lê o banco local. Não fecha registros, não altera dados e
não afirma que o pacote foi arquivado no servidor institucional.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

SCHEMA = "nutrilab.fechamento-diario"
SCHEMA_VERSION = 2
FUSO_PADRAO = "America/Recife"

# Tabelas que representam fatos do dia e suas relações diretas.
# A seleção é tolerante a versões: tabelas/colunas ausentes são omitidas.
DATE_TABLES = {
    "Mapa_Registros": ("clinico", ("data",)),
    "Mapa_Liberacoes": ("clinico", ("data",)),
    "Pep_Evolucoes": ("clinico", ("data_evolucao",)),
    "Pep_Rascunhos": ("clinico", ("data_evolucao",)),
    "Condutas_Alta_Docs": ("clinico", ("criado_em", "atualizado_em", "entregue_em")),
    "Refeicoes_Servidas": ("refeicoes", ("data_refeicao",)),
    "Refeicoes_Paciente_Dia": ("refeicoes", ("data_refeicao",)),
    "Refeicoes_Paciente_Dia_Historico": ("refeicoes", ("data_refeicao",)),
    "Refeicoes_Autorizacoes_Acompanhante": ("refeicoes", ("inicio_vigencia",)),
    "Almox_Movimentos": ("estoque", ("data",)),
    "Almox_Programacoes": ("estoque", ("data",)),
    "GA_Preparacoes_Dia": ("cozinha", ("data",)),
    "GA_Producao_Preparacao": ("cozinha", ("data",)),
    "GA_Consumo_Alocacoes": ("cozinha", ("data_movimento", "data_preparacao")),
}

STATIC_TABLES = {
    "clinico": (
        "Mapa_Config", "Mapa_Setores", "Mapa_Leitos", "Mapa_Modulos",
        "Mapa_Suplementos", "Mapa_Caracteristicas_Nutricionais",
        "Mapa_Caracteristicas_Faixas",
    ),
    "refeicoes": ("Refeicoes_Janelas", "Refeicoes_Precos"),
    "estoque": ("Almox_Itens", "Almox_Composicao_Nutricional"),
    "cozinha": ("GA_Fichas", "GA_Ficha_Etapas", "GA_Ficha_Ingredientes"),
}


class ErroFechamento(ValueError):
    """Falha de validação ao gerar o snapshot diário."""


def _validar_data(valor):
    try:
        return date.fromisoformat(str(valor)).isoformat()
    except (TypeError, ValueError):
        raise ErroFechamento("A data do fechamento deve estar no formato AAAA-MM-DD.") from None


def _identificador(nome):
    """Cita identificadores SQLite obtidos do catálogo interno."""
    return '"' + str(nome).replace('"', '""') + '"'


def _serializar(valor):
    if isinstance(valor, bytes):
        return {"__tipo__": "bytes", "base64": base64.b64encode(valor).decode("ascii"),
                "sha256": hashlib.sha256(valor).hexdigest(), "tamanho": len(valor)}
    if isinstance(valor, float) and not math.isfinite(valor):
        raise ErroFechamento("Valor numérico não finito encontrado no banco.")
    return valor


def _json_canonico(valor):
    return json.dumps(valor, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False, default=_serializar)


def _catalogo_tabelas(conn):
    return {
        row["name"]: row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def _colunas(conn, tabela):
    return {row["name"] for row in conn.execute(
        "PRAGMA table_info(" + _identificador(tabela) + ")"
    )}


def _selecionar_todos(conn, tabela):
    return [dict(row) for row in conn.execute("SELECT * FROM " + _identificador(tabela))]


def _selecionar_ids(conn, tabela, coluna, ids):
    ids = list(dict.fromkeys(x for x in ids if x is not None))
    if not ids or coluna not in _colunas(conn, tabela):
        return []
    placeholders = ",".join("?" for _ in ids)
    sql = ("SELECT * FROM " + _identificador(tabela) + " WHERE "
           + _identificador(coluna) + " IN (" + placeholders + ")")
    return [dict(row) for row in conn.execute(sql, ids)]


    for tabela, (secao, colunas_data) in DATE_TABLES.items():
        if tabela in tabelas:
            linhas = _selecionar_data(conn, tabela, colunas_data, data_iso)
            fatos[tabela] = linhas
            secoes[secao][tabela] = linhas

    # Consultas legadas usam DD/MM/AAAA HH:MM; as novas podem usar ISO.
    consultas = _selecionar_consultas_do_dia(conn, data_iso)
    if consultas:
        fatos["Consultas"] = consultas
        secoes["clinico"]["Consultas"] = consultas

    registros = fatos.get("Mapa_Registros", [])
    evolucoes_pep = fatos.get("Pep_Evolucoes", [])
    rascunhos_pep = fatos.get("Pep_Rascunhos", [])
    documentos_alta = fatos.get("Condutas_Alta_Docs", [])
    ids_registro = _ids(registros, "id_registro")
    ids_evolucao_pep = _ids(evolucoes_pep, "id_evolucao")
    ids_rascunho_pep = _ids(rascunhos_pep, "id_rascunho")
    ids_documento_alta = _ids(documentos_alta, "id_doc")
    ids_consulta = _ids(consultas, "id_consulta")
    ids_paciente = (
        _ids(registros, "id_paciente")
        + _ids(evolucoes_pep, "id_paciente")
        + _ids(rascunhos_pep, "id_paciente")
        + _ids(documentos_alta, "id_paciente")
        + _ids(consultas, "id_paciente")
    )
    ids_paciente = list(dict.fromkeys(ids_paciente))
    ids_leito = _ids(registros, "id_leito")
    ids_movimento = _ids(fatos.get("Almox_Movimentos", []), "id_movimento")
    ids_programacao = _ids(fatos.get("Almox_Programacoes", []), "id_programacao")
    ids_preparacao = _ids(fatos.get("GA_Preparacoes_Dia", []), "id_preparacao_dia")
    ids_producao = _ids(fatos.get("GA_Producao_Preparacao", []), "id_registro")

    relacoes = [
        ("Mapa_Evolucao_Dados", "clinico", "id_registro", ids_registro),
        ("Mapa_Registro_Suplementos", "clinico", "id_registro", ids_registro),
        ("Pacientes", "clinico", "id_paciente", ids_paciente),
        # Evoluções PEP finalizadas: texto, conteúdo estruturado, confirmação e equipe assinante.
        ("Pep_Evolucao_Metadados", "clinico", "id_evolucao", ids_evolucao_pep),
        ("Pep_Evolucao_Equipe", "clinico", "id_evolucao", ids_evolucao_pep),
        # Rascunhos são seção clínica distinta; nunca são apresentados como evolução assinada.
        ("Pep_Rascunho_Historico", "clinico", "id_rascunho", ids_rascunho_pep),
        ("Pep_Rascunho_Equipe", "clinico", "id_rascunho", ids_rascunho_pep),
        # Consultas ambulatoriais e todos os seus dados clínicos dependentes.
        ("Consulta_Dados_Estruturados", "clinico", "id_consulta", ids_consulta),
        ("Consulta_Medicamentos", "clinico", "id_consulta", ids_consulta),
        ("Consulta_Metas", "clinico", "id_consulta", ids_consulta),
        ("Consulta_Triagens", "clinico", "id_consulta", ids_consulta),
        ("Consulta_Recomendacoes", "clinico", "id_consulta", ids_consulta),
        ("Exames_Solicitados", "clinico", "id_consulta", ids_consulta),
        ("Resultados_Exames", "clinico", "id_consulta", ids_consulta),
        ("Resultados_Exames_Referencias", "clinico", "id_consulta", ids_consulta),
        ("Condutas_Alta_Itens", "clinico", "id_doc", ids_documento_alta),
        ("GA_Programacao_Itens", "cozinha", "id_programacao", ids_programacao),
        ("Almox_Programacao_Itens", "estoque", "id_programacao", ids_programacao),
        ("GA_Producao_Cubas", "cozinha", "id_registro", ids_producao),
        ("GA_Ficha_Ingredientes", "cozinha", "id_ficha",
         [r.get("id_ficha") for r in fatos.get("GA_Preparacoes_Dia", [])]),
        ("GA_Ficha_Etapas", "cozinha", "id_ficha",
         [r.get("id_ficha") for r in fatos.get("GA_Preparacoes_Dia", [])]),
        ("GA_Ficha_Imagens", "cozinha", "id_ficha",
         [r.get("id_ficha") for r in fatos.get("GA_Preparacoes_Dia", [])]),
        ("Almox_Historico_Preco", "estoque", "id_item",
         [r.get("id_item") for r in fatos.get("Almox_Movimentos", [])]),
        ("Almox_Composicao_Nutricional", "estoque", "id_item",
         [r.get("id_item") for r in fatos.get("Almox_Movimentos", [])]),
    ]
    # Catálogo de recomendações e de exames são incluídos apenas quando citados pela consulta.
    associacoes = (
        _selecionar_ids(conn, "Consulta_Recomendacoes", "id_consulta", ids_consulta)
        if "Consulta_Recomendacoes" in tabelas else []
    )
    ids_recomendacao = _ids(associacoes, "id_recomendacao")
    ids_exame = (
        _ids(_selecionar_ids(conn, "Exames_Solicitados", "id_consulta", ids_consulta), "id_exame")
        + _ids(_selecionar_ids(conn, "Resultados_Exames", "id_consulta", ids_consulta), "id_exame")
    )
    relacoes.extend([
        ("Recomendacoes_Docs", "clinico", "id_recomendacao", ids_recomendacao),
        ("Exames_Catalogo", "clinico", "id_exame", list(dict.fromkeys(ids_exame))),
    ])
    for tabela, secao, coluna, valores in relacoes:
        if tabela in tabelas:
            secoes[secao][tabela] = _selecionar_ids(conn, tabela, coluna, valores)

    # A biblioteca de recomendações permanece referenciada pelo título e conteúdo descritivo,
    # mas o caminho local do DOCX não é portável nem deve vazar para o servidor institucional.
    for recomendacao in secoes["clinico"].get("Recomendacoes_Docs", []):
        recomendacao.pop("arquivo_relativo", None)

    # Inclui equipe PEP apenas para autores/elaboradores ligados aos registros do dia.
    ids_membro = (
        _ids(secoes["clinico"].get("Pep_Evolucao_Equipe", []), "id_membro")
        + _ids(secoes["clinico"].get("Pep_Rascunho_Equipe", []), "id_membro")
        + _ids(secoes["clinico"].get("Pep_Rascunho_Historico", []), "id_autor")
        + _ids(rascunhos_pep, "id_elaborador")
        + _ids(secoes["clinico"].get("Pep_Evolucao_Metadados", []), "id_elaborador")
    )
    if "Pep_Equipe" in tabelas:
        secoes["clinico"]["Pep_Equipe"] = _selecionar_ids(
            conn, "Pep_Equipe", "id_membro", list(dict.fromkeys(ids_membro))
        )


def _selecionar_consultas_do_dia(conn, data_iso):
    """Filtra Consultas com datas legadas DD/MM/AAAA ou ISO, preservando o texto original."""
    if "Consultas" not in _catalogo_tabelas(conn):
        return []
    if "data_consulta" not in _colunas(conn, "Consultas"):
        return []
    coluna = _identificador("data_consulta")
    valor = "TRIM(CAST(" + coluna + " AS TEXT))"
    dia_normalizado = (
        "CASE "
        "WHEN substr(" + valor + ",5,1)='-' THEN substr(" + valor + ",1,10) "
        "WHEN substr(" + valor + ",3,1)='/' THEN "
        "substr(" + valor + ",7,4)||'-'||substr(" + valor + ",4,2)||'-'||substr(" + valor + ",1,2) "
        "ELSE '' END"
    )
    sql = "SELECT * FROM " + _identificador("Consultas") + " WHERE " + dia_normalizado + "=?"
    return [dict(row) for row in conn.execute(sql, (data_iso,))]


def _ids(registros, campo):
    return [r.get(campo) for r in registros if r.get(campo) is not None]


def _capturar(conn, tabelas, destino, nome, linhas=None):
    if nome not in tabelas:
        return
    destino[nome] = linhas if linhas is not None else _selecionar_todos(conn, nome)


def _montar_secoes(conn, data_iso):
    tabelas = _catalogo_tabelas(conn)
    secoes = {nome: {} for nome in ("clinico", "refeicoes", "cozinha", "estoque", "auditoria")}
    fatos = {}
    for tabela, (secao, colunas_data) in DATE_TABLES.items():
        if tabela in tabelas:
            linhas = _selecionar_data(conn, tabela, colunas_data, data_iso)
            fatos[tabela] = linhas
            secoes[secao][tabela] = linhas

    registros = fatos.get("Mapa_Registros", [])
    ids_registro = _ids(registros, "id_registro")
    ids_paciente = _ids(registros, "id_paciente")
    ids_leito = _ids(registros, "id_leito")
    ids_movimento = _ids(fatos.get("Almox_Movimentos", []), "id_movimento")
    ids_programacao = _ids(fatos.get("Almox_Programacoes", []), "id_programacao")
    ids_preparacao = _ids(fatos.get("GA_Preparacoes_Dia", []), "id_preparacao_dia")
    ids_producao = _ids(fatos.get("GA_Producao_Preparacao", []), "id_registro")

    relacoes = (
        ("Mapa_Evolucao_Dados", "clinico", "id_registro", ids_registro),
        ("Mapa_Registro_Suplementos", "clinico", "id_registro", ids_registro),
        ("Pacientes", "clinico", "id_paciente", ids_paciente),
        ("GA_Programacao_Itens", "cozinha", "id_programacao", ids_programacao),
        ("Almox_Programacao_Itens", "estoque", "id_programacao", ids_programacao),
        ("GA_Producao_Cubas", "cozinha", "id_registro", ids_producao),
        ("GA_Ficha_Ingredientes", "cozinha", "id_ficha",
         [r.get("id_ficha") for r in fatos.get("GA_Preparacoes_Dia", [])]),
        ("GA_Ficha_Etapas", "cozinha", "id_ficha",
         [r.get("id_ficha") for r in fatos.get("GA_Preparacoes_Dia", [])]),
        ("GA_Ficha_Imagens", "cozinha", "id_ficha",
         [r.get("id_ficha") for r in fatos.get("GA_Preparacoes_Dia", [])]),
        ("Almox_Historico_Preco", "estoque", "id_item",
         [r.get("id_item") for r in fatos.get("Almox_Movimentos", [])]),
        ("Almox_Composicao_Nutricional", "estoque", "id_item",
         [r.get("id_item") for r in fatos.get("Almox_Movimentos", [])]),
    )
    for tabela, secao, coluna, valores in relacoes:
        if tabela in tabelas:
            secoes[secao][tabela] = _selecionar_ids(conn, tabela, coluna, valores)

    # Cadastros necessários para interpretar o conteúdo histórico.
    for secao, nomes in STATIC_TABLES.items():
        for tabela in nomes:
            if tabela in tabelas and tabela not in secoes[secao]:
                _capturar(conn, tabelas, secoes[secao], tabela)

    # Registros de auditoria variam entre versões. Captura somente tabelas
    # explicitamente nomeadas como auditoria/log e filtradas pela data.
    for tabela in sorted(tabelas):
        chave = tabela.casefold()
        if "audit" not in chave and "auditoria" not in chave and "log_oper" not in chave:
            continue
        colunas = _colunas(conn, tabela)
        candidatas = tuple(c for c in ("data", "data_hora", "criado_em", "registrado_em",
                                        "alterado_em", "timestamp") if c in colunas)
        if candidatas:
            linhas = _selecionar_data(conn, tabela, candidatas, data_iso)
            if linhas:
                secoes["auditoria"][tabela] = linhas

    # Autorizações vigentes em qualquer momento do dia, mesmo iniciadas antes.
    tabela = "Refeicoes_Autorizacoes_Acompanhante"
    if tabela in tabelas:
        colunas = _colunas(conn, tabela)
        if {"inicio_vigencia", "fim_vigencia"}.issubset(colunas):
            linhas = conn.execute(
                "SELECT * FROM " + _identificador(tabela)
                + " WHERE substr(inicio_vigencia,1,10)<=? AND "
                + "(fim_vigencia IS NULL OR fim_vigencia='' OR substr(fim_vigencia,1,10)>=?)",
                (data_iso, data_iso),
            )
            secoes["refeicoes"][tabela] = [dict(row) for row in linhas]

    # Fatos de permanência que atravessam a data de competência.
    tabela = "Refeicoes_Permanencias_Paciente"
    if tabela in tabelas:
        colunas = _colunas(conn, tabela)
        if {"inicio_em", "fim_em"}.issubset(colunas):
            linhas = conn.execute(
                "SELECT * FROM " + _identificador(tabela)
                + " WHERE substr(inicio_em,1,10)<=? AND "
                + "(fim_em IS NULL OR fim_em='' OR substr(fim_em,1,10)>=?)",
                (data_iso, data_iso),
            )
            secoes["refeicoes"][tabela] = [dict(row) for row in linhas]

    # Mantém somente seções com conteúdo; a estrutura vazia é explícita no manifesto.
    return secoes


def criar_snapshot_diario(db_path, data_iso, *, fuso=FUSO_PADRAO, gerado_em=None):
    """Gera snapshot somente-leitura e consistente para uma data.

    O BEGIN mantém uma única visão transacional do SQLite durante toda a coleta.
    O resultado é JSON serializável e inclui hashes por seção e do documento.
    """
    data_iso = _validar_data(data_iso)
    if not str(fuso).strip():
        raise ErroFechamento("O fuso horário do fechamento deve ser informado.")
    caminho = Path(db_path)
    if not caminho.is_file():
        raise ErroFechamento("Banco de dados local não encontrado.")
    try:
        conn = sqlite3.connect(str(caminho), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")
        secoes = _montar_secoes(conn, data_iso)
        conn.commit()
    except sqlite3.Error as exc:
        try:
            conn.rollback()
        except (UnboundLocalError, sqlite3.Error):
            pass
        raise ErroFechamento("Não foi possível gerar o snapshot do banco local.") from exc
    finally:
        try:
            conn.close()
        except UnboundLocalError:
            pass

    instante = gerado_em or datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        momento = datetime.fromisoformat(instante)
        if momento.utcoffset() is None:
            raise ValueError("fuso ausente")
    except (TypeError, ValueError):
        raise ErroFechamento("O carimbo de geração deve ser ISO 8601 com fuso horário.") from None
    fechamento_id = str(uuid.uuid4())
    contagens = {
        secao: {tabela: len(linhas) for tabela, linhas in sorted(tabelas.items())}
        for secao, tabelas in sorted(secoes.items())
    }
    hashes = {
        secao: hashlib.sha256(_json_canonico(tabelas).encode("utf-8")).hexdigest()
        for secao, tabelas in sorted(secoes.items())
    }
    documento = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "fechamento_id": fechamento_id,
        "data_competencia": data_iso,
        "intervalo": {
            "inicio": data_iso + "T00:00:00",
            "fim_exclusivo": (date.fromisoformat(data_iso) + timedelta(days=1)).isoformat() + "T00:00:00",
        },
        "fuso_horario": fuso,
        "gerado_em": instante,
        "estado": "fechado_localmente",
        "arquivamento_remoto": {"estado": "nao_enviado", "confirmado": False},
        "contagens": contagens,
        "hashes_secoes_sha256": hashes,
        "secoes": secoes,
    }
    canonico = _json_canonico(documento)
    documento["sha256_conteudo"] = hashlib.sha256(canonico.encode("utf-8")).hexdigest()
    return documento


def serializar_snapshot(snapshot):
    """Serializa o JSON canônico sem modificar o objeto recebido."""
    if not isinstance(snapshot, dict) or snapshot.get("schema") != SCHEMA:
        raise ErroFechamento("Snapshot NutriLab inválido.")
    return _json_canonico(snapshot)
