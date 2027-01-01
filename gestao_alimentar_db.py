# -*- coding: utf-8 -*-
"""Persistência e regras de negócio da Gestão alimentar (Fichas técnicas).

A tabela TBCA é abastecida automaticamente quando o pacote local contém o catálogo
autorizado em dados/tbca_2024.csv.gz. A importação de planilha permanece disponível
para atualização manual. Produtos/preços/saldos são sincronizados do banco mobile.
"""
from __future__ import annotations

import os
import csv
import gzip
import hashlib
import json
import math
import re
import sqlite3
import threading

import db_service
import caminhos_app
import perf_monitor
import sys
import unicodedata
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path


_CACHE_CHECKSUM_LOCK = threading.RLock()
_CACHE_CHECKSUM_ARQUIVOS = {}
_LIMITE_CACHE_CHECKSUM = 32


def _checksum_arquivo_cacheado(arquivo):
    """Calcula SHA-256 uma vez por versão física do arquivo durante a sessão."""
    caminho = Path(arquivo).expanduser().resolve()
    stat = caminho.stat()
    assinatura = (
        int(getattr(stat, "st_dev", 0)),
        int(getattr(stat, "st_ino", 0)),
        int(stat.st_size),
        int(stat.st_mtime_ns),
    )
    chave = str(caminho)
    with _CACHE_CHECKSUM_LOCK:
        existente = _CACHE_CHECKSUM_ARQUIVOS.get(chave)
        if existente and existente[0] == assinatura:
            _CACHE_CHECKSUM_ARQUIVOS.pop(chave, None)
            _CACHE_CHECKSUM_ARQUIVOS[chave] = existente
            return existente[1]

    digest = hashlib.sha256()
    with caminho.open("rb") as bruto:
        for bloco in iter(lambda: bruto.read(1024 * 1024), b""):
            digest.update(bloco)
    checksum = digest.hexdigest()

    # Só memoriza se a assinatura não mudou durante a leitura; evita associar
    # o hash de uma substituição concorrente à versão anterior do arquivo.
    stat_final = caminho.stat()
    assinatura_final = (
        int(getattr(stat_final, "st_dev", 0)),
        int(getattr(stat_final, "st_ino", 0)),
        int(stat_final.st_size),
        int(stat_final.st_mtime_ns),
    )
    if assinatura_final == assinatura:
        with _CACHE_CHECKSUM_LOCK:
            _CACHE_CHECKSUM_ARQUIVOS.pop(chave, None)
            while len(_CACHE_CHECKSUM_ARQUIVOS) >= _LIMITE_CACHE_CHECKSUM:
                _CACHE_CHECKSUM_ARQUIVOS.pop(next(iter(_CACHE_CHECKSUM_ARQUIVOS)))
            _CACHE_CHECKSUM_ARQUIVOS[chave] = (assinatura, checksum)
    return checksum


def _limpar_cache_checksum_tbca():
    """Libera apenas metadados de checksum em memória, sem alterar catálogos."""
    with _CACHE_CHECKSUM_LOCK:
        _CACHE_CHECKSUM_ARQUIVOS.clear()


TABELA_TBCA = "GA_TBCA_Alimentos"
TABELA_PRODUTOS = "GA_Produtos_Almox"
TABELA_FICHAS = "GA_Fichas"
TABELA_INGREDIENTES = "GA_Ficha_Ingredientes"
VERSAO_EXTRAS_TBCA = "1"

NUTRIENTES = (
    "kcal", "proteina", "carboidrato", "lipidio", "saturados", "polinsaturados",
    "monoinsaturados", "trans", "colesterol", "fibra", "sodio", "ferro",
    "vitamina_c", "folato", "umidade", "selenio", "cobre", "potassio",
    "fosforo", "magnesio", "vitamina_d", "tiamina", "riboflavina", "niacina",
    "vitamina_b6", "vitamina_e", "zinco", "calcio", "vitamina_a_re", "vitamina_a_rae", "vitamina_b12",
)

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {TABELA_TBCA} (
    id_tbca TEXT PRIMARY KEY,
    tipo TEXT,
    npu REAL,
    fc_referencia REAL,
    fc_menucontrol TEXT,
    medida_caseira TEXT,
    per_capita TEXT,
    alimento TEXT NOT NULL,
    {', '.join(c + ' REAL' for c in NUTRIENTES)},
    nutrientes_adicionais_json TEXT NOT NULL DEFAULT '{{}}',
    fonte TEXT NOT NULL DEFAULT 'TBCA (2024)',
    importado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ga_tbca_alimento ON {TABELA_TBCA}(alimento);
CREATE INDEX IF NOT EXISTS idx_ga_tbca_alimento_nocase ON {TABELA_TBCA}(alimento COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS GA_TBCA_Nutrientes_Extras (
    campo TEXT PRIMARY KEY,
    rotulo TEXT NOT NULL,
    unidade TEXT,
    ordem INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS {TABELA_PRODUTOS} (
    id_mobile INTEGER PRIMARY KEY,
    id_item_desktop INTEGER,
    nome TEXT NOT NULL,
    unidade_estoque TEXT,
    preco_unitario REAL,
    embalagem_qtd REAL,
    embalagem_un TEXT,
    tbca_id TEXT,
    tipo_item TEXT NOT NULL DEFAULT 'insumo',
    estoque_qtd REAL,
    estoque_data TEXT,
    sincronizado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ga_produto_nome ON {TABELA_PRODUTOS}(nome);
CREATE TABLE IF NOT EXISTS Almox_Composicao_Nutricional(
 id_item INTEGER PRIMARY KEY,
 marca TEXT,fonte TEXT NOT NULL DEFAULT 'Rótulo da embalagem',
 porcao_qtd REAL NOT NULL CHECK(porcao_qtd>0),
 porcao_un TEXT NOT NULL CHECK(porcao_un IN('g','ml')),
 {', '.join(c + ' REAL' for c in NUTRIENTES)},
 atualizado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS {TABELA_FICHAS} (
    id_ficha INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    categoria TEXT,
    publico TEXT NOT NULL DEFAULT 'revisar' CHECK(publico IN ('paciente_sem_sal','funcionario_normal','revisar')),
    porcoes REAL NOT NULL DEFAULT 1 CHECK(porcoes > 0),
    descricao TEXT,
    modo_preparo TEXT,
    ativa INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ga_ficha_nome ON {TABELA_FICHAS}(nome);
CREATE TABLE IF NOT EXISTS GA_Ficha_Etapas (
 id_etapa INTEGER PRIMARY KEY AUTOINCREMENT,
 id_ficha INTEGER NOT NULL REFERENCES {TABELA_FICHAS}(id_ficha) ON DELETE CASCADE,
 ordem INTEGER NOT NULL, instrucao TEXT NOT NULL, UNIQUE(id_ficha,ordem)
);
CREATE TABLE IF NOT EXISTS GA_Ficha_Imagens (
 id_imagem INTEGER PRIMARY KEY AUTOINCREMENT,
 id_ficha INTEGER NOT NULL REFERENCES {TABELA_FICHAS}(id_ficha) ON DELETE CASCADE,
 tipo TEXT NOT NULL CHECK(tipo IN ('porcao_individual','recipiente_cheio')),
 mime_type TEXT NOT NULL CHECK(mime_type IN ('image/jpeg','image/png','image/webp')),
 conteudo BLOB NOT NULL,
 tamanho_bytes INTEGER NOT NULL CHECK(tamanho_bytes>0 AND tamanho_bytes<=5242880),
 sha256 TEXT NOT NULL, atualizado_em TEXT NOT NULL, UNIQUE(id_ficha,tipo)
);
CREATE TABLE IF NOT EXISTS {TABELA_INGREDIENTES} (
    id_ingrediente INTEGER PRIMARY KEY AUTOINCREMENT,
    id_ficha INTEGER NOT NULL REFERENCES {TABELA_FICHAS}(id_ficha) ON DELETE CASCADE,
    ordem INTEGER NOT NULL DEFAULT 0,
    tbca_id TEXT,
    nome TEXT NOT NULL,
    id_produto_mobile INTEGER,
    unidade TEXT NOT NULL DEFAULT 'g',
    qtd_per_capita REAL NOT NULL CHECK(qtd_per_capita > 0),
    fator_correcao REAL NOT NULL DEFAULT 1 CHECK(fator_correcao > 0),
    medida_caseira TEXT,
    densidade_g_ml REAL,
    npu REAL,
    observacao TEXT,
    preco_unitario_manual REAL
);
CREATE INDEX IF NOT EXISTS idx_ga_ingredientes_ficha ON {TABELA_INGREDIENTES}(id_ficha, ordem);
CREATE TABLE IF NOT EXISTS GA_Preparacoes_Dia (
 id_preparacao_dia INTEGER PRIMARY KEY AUTOINCREMENT,
 data TEXT NOT NULL,
 refeicao TEXT NOT NULL,
 nome TEXT NOT NULL,
 categoria TEXT,
 porcoes_previstas REAL,
 id_ficha INTEGER REFERENCES GA_Fichas(id_ficha),
 ativa INTEGER NOT NULL DEFAULT 1,
 criado_em TEXT NOT NULL,
 atualizado_em TEXT NOT NULL,
 UNIQUE(data, refeicao, nome)
);
CREATE INDEX IF NOT EXISTS idx_ga_preparacoes_dia_data ON GA_Preparacoes_Dia(data, refeicao, ativa);
CREATE TABLE IF NOT EXISTS GA_Consumo_Alocacoes (
 id_alocacao INTEGER PRIMARY KEY AUTOINCREMENT,
 data_movimento TEXT NOT NULL,
 id_movimento_mobile INTEGER NOT NULL,
 id_item_mobile INTEGER,
 id_preparacao_dia INTEGER,
 data_preparacao TEXT,
 refeicao_snapshot TEXT,
 preparacao_nome_snapshot TEXT NOT NULL,
 porcoes_previstas_snapshot REAL,
 tipo_destino TEXT NOT NULL CHECK(tipo_destino IN ('preparacao','uso_geral','perda')),
 quantidade REAL NOT NULL CHECK(quantidade > 0),
 unidade TEXT NOT NULL,
 valor_unitario_snapshot REAL,
 custo_snapshot REAL,
 origem_preco_snapshot TEXT,
 revisao INTEGER NOT NULL DEFAULT 1,
 ativa INTEGER NOT NULL DEFAULT 1,
 usuario TEXT,
 observacao TEXT,
 criado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ga_alocacoes_movimento ON GA_Consumo_Alocacoes(data_movimento, id_movimento_mobile, ativa);
CREATE INDEX IF NOT EXISTS idx_ga_alocacoes_preparacao ON GA_Consumo_Alocacoes(data_preparacao, refeicao_snapshot, preparacao_nome_snapshot, ativa);
CREATE TABLE IF NOT EXISTS GA_Producao_Preparacao (
 id_registro INTEGER PRIMARY KEY AUTOINCREMENT,
 id_preparacao_dia INTEGER NOT NULL REFERENCES GA_Preparacoes_Dia(id_preparacao_dia),
 data TEXT NOT NULL,
 refeicao TEXT NOT NULL,
 id_ficha INTEGER,
 nome_preparacao_snapshot TEXT NOT NULL,
 categoria_snapshot TEXT,
 porcoes_planejadas REAL NOT NULL CHECK(porcoes_planejadas >= 0),
 porcoes_produzidas REAL CHECK(porcoes_produzidas >= 0),
 porcoes_faltantes REAL NOT NULL DEFAULT 0 CHECK(porcoes_faltantes >= 0),
 faltou_preparacao INTEGER NOT NULL DEFAULT 0 CHECK(faltou_preparacao IN (0,1)),
 peso_por_porcao_g REAL CHECK(peso_por_porcao_g > 0),
 observacao TEXT,
 usuario TEXT,
 criado_em TEXT NOT NULL,
 atualizado_em TEXT NOT NULL,
 UNIQUE(id_preparacao_dia, data)
);
CREATE TABLE IF NOT EXISTS GA_Producao_Cubas (
 id_cuba INTEGER PRIMARY KEY AUTOINCREMENT,
 id_registro INTEGER NOT NULL REFERENCES GA_Producao_Preparacao(id_registro) ON DELETE CASCADE,
 identificacao TEXT NOT NULL,
 peso_desperdicio_kg REAL NOT NULL DEFAULT 0 CHECK(peso_desperdicio_kg >= 0),
 peso_sobra_kg REAL NOT NULL DEFAULT 0 CHECK(peso_sobra_kg >= 0),
 observacao TEXT,
 ordem INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ga_producao_data ON GA_Producao_Preparacao(data, refeicao);
CREATE INDEX IF NOT EXISTS idx_ga_producao_cubas_registro ON GA_Producao_Cubas(id_registro, ordem);

CREATE TABLE IF NOT EXISTS GA_Cache_Relatorio_Refeicoes (
    inicio TEXT NOT NULL,
    fim TEXT NOT NULL,
    dados_json TEXT NOT NULL,
    atualizado_em TEXT NOT NULL,
    PRIMARY KEY(inicio,fim)
);

"""


def _agora():
    return datetime.now().astimezone().isoformat(timespec="seconds")



def salvar_cache_relatorio_refeicoes(db_path, inicio, fim, dados):
    """Persiste no banco desktop a última consulta HTTP de serviços/custos/refeições."""
    bruto = json.dumps(dados, ensure_ascii=False, separators=(",", ":"))
    conn = conectar(db_path)
    try:
        conn.execute(
            """INSERT INTO GA_Cache_Relatorio_Refeicoes(
                   inicio,fim,dados_json,atualizado_em
               ) VALUES(?,?,?,?)
               ON CONFLICT(inicio,fim) DO UPDATE SET
                   dados_json=excluded.dados_json,
                   atualizado_em=excluded.atualizado_em""",
            (str(inicio), str(fim), bruto, _agora()),
        )
        conn.commit()
    finally:
        conn.close()


def obter_cache_relatorio_refeicoes(db_path, inicio, fim):
    """Retorna somente o cache local do mesmo intervalo, sem consultar o servidor."""
    conn = conectar(db_path)
    try:
        row = conn.execute(
            """SELECT dados_json,atualizado_em
               FROM GA_Cache_Relatorio_Refeicoes WHERE inicio=? AND fim=?""",
            (str(inicio), str(fim)),
        ).fetchone()
        if not row:
            return None
        try:
            dados = json.loads(row["dados_json"])
        except (TypeError, ValueError):
            return None
        if not isinstance(dados, dict):
            return None
        dados["cache_atualizado_em"] = row["atualizado_em"]
        return dados
    finally:
        conn.close()


def conectar(db_path):
    """Usa a fábrica central mantendo FK e timeout de 15 s deste módulo."""
    conn = db_service.conectar(db_path, timeout=15, foreign_keys=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


@contextmanager
def _conexao(db_path):
    """Contexto transacional que também fecha a conexão SQLite ao sair."""
    conn = conectar(db_path)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


@perf_monitor.medir_funcao()
def inicializar(db_path):
    """Cria o esquema da função de modo idempotente, sem alterar tabelas clínicas."""
    os.makedirs(os.path.dirname(os.path.abspath(str(db_path))), exist_ok=True)
    with _conexao(db_path) as conn:
        conn.executescript(_SCHEMA)
        colunas_tbca = {r[1] for r in conn.execute(f"PRAGMA table_info({TABELA_TBCA})")}
        if "nutrientes_adicionais_json" not in colunas_tbca:
            conn.execute(f"ALTER TABLE {TABELA_TBCA} ADD COLUMN nutrientes_adicionais_json TEXT NOT NULL DEFAULT '{{}}'")
        # Metadados do catálogo ficam no mesmo banco e são sempre criados,
        # inclusive quando o arquivo TBCA nativo não estiver instalado.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS GA_TBCA_Metadata (
                chave TEXT PRIMARY KEY,
                valor TEXT NOT NULL,
                atualizado_em TEXT NOT NULL
            )
        """)
        colunas_fichas = {r[1] for r in conn.execute(f"PRAGMA table_info({TABELA_FICHAS})")}
        if "modo_preparo" not in colunas_fichas:
            conn.execute(f"ALTER TABLE {TABELA_FICHAS} ADD COLUMN modo_preparo TEXT")
        if "publico" not in colunas_fichas:
            conn.execute(f"ALTER TABLE {TABELA_FICHAS} ADD COLUMN publico TEXT NOT NULL DEFAULT 'revisar' CHECK(publico IN ('paciente_sem_sal','funcionario_normal','revisar'))")
        colunas_ingredientes = {r[1] for r in conn.execute(f"PRAGMA table_info({TABELA_INGREDIENTES})")}
        if "preco_unitario_manual" not in colunas_ingredientes:
            conn.execute(f"ALTER TABLE {TABELA_INGREDIENTES} ADD COLUMN preco_unitario_manual REAL")
        colunas_produtos = {r[1] for r in conn.execute(f"PRAGMA table_info({TABELA_PRODUTOS})")}
        if "tbca_id" not in colunas_produtos:
            conn.execute(f"ALTER TABLE {TABELA_PRODUTOS} ADD COLUMN tbca_id TEXT")
        if "tipo_item" not in colunas_produtos:
            conn.execute(f"ALTER TABLE {TABELA_PRODUTOS} ADD COLUMN tipo_item TEXT NOT NULL DEFAULT 'insumo'")
        if "id_item_desktop" not in colunas_produtos:
            conn.execute(f"ALTER TABLE {TABELA_PRODUTOS} ADD COLUMN id_item_desktop INTEGER")
        colunas_preparacoes = {r[1] for r in conn.execute("PRAGMA table_info(GA_Preparacoes_Dia)")}
        if "categoria" not in colunas_preparacoes:
            conn.execute("ALTER TABLE GA_Preparacoes_Dia ADD COLUMN categoria TEXT")
        colunas_producao = {r[1] for r in conn.execute("PRAGMA table_info(GA_Producao_Preparacao)")}
        if "categoria_snapshot" not in colunas_producao:
            conn.execute("ALTER TABLE GA_Producao_Preparacao ADD COLUMN categoria_snapshot TEXT")
    # Carrega o catálogo local sem depender de importação manual. A rotina só inclui
    # IDs ausentes e mantém correções/importações já existentes no banco.
    carregar_tbca_nativa(db_path)
    # Se o pacote não trouxer o CSV nativo, usa a planilha Excel local autorizada.
    carregar_tbca_excel_local(db_path)


def _normalizar_cabecalho(valor):
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch)).lower()
    return "".join(ch for ch in texto if ch.isalnum())


def _numero(valor):
    if valor is None or valor == "":
        return None
    if isinstance(valor, (int, float)):
        numero = float(valor)
        return numero if math.isfinite(numero) else None
    texto = str(valor).strip().replace("R$", "").replace(" ", "")
    if not texto:
        return None
    if "," in texto and "." in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif "," in texto:
        texto = texto.replace(",", ".")
    try:
        numero = float(texto)
        return numero if math.isfinite(numero) else None
    except (TypeError, ValueError):
        return None


_CABECALHOS_TBCA = {
    # Chaves já normalizadas: acentos, espaços, parênteses e unidades são removidos.
    "id": "id_tbca", "tipo": "tipo", "npu": "npu",
    "fatordecorrecaofcalimentospercapita1997": "fc_referencia",
    "fcmenucontrolcom": "fc_menucontrol", "medidacaseiramd": "medida_caseira",
    "percapita": "per_capita", "alimento": "alimento",
    "kcal": "kcal", "proteina": "proteina", "carboidrato": "carboidrato",
    "lipidio": "lipidio", "acidosgraxossaturados": "saturados",
    "acidosgraxospolinsaturados": "polinsaturados",
    "acidosgraxosmonoinsaturados": "monoinsaturados",
    "acidosgraxostrans": "trans", "colesterol": "colesterol",
    "fibraalimentar": "fibra", "sodio": "sodio", "ferro": "ferro",
    "vitaminac": "vitamina_c", "equivalentedefolato": "folato",
    "umidadeg": "umidade", "selenio": "selenio", "cobre": "cobre",
    "potassio": "potassio", "fosforo": "fosforo", "magnesio": "magnesio",
    "vitaminad": "vitamina_d", "tiamina": "tiamina", "riboflavina": "riboflavina",
    "niacina": "niacina", "vitaminab6": "vitamina_b6",
    "alfa0tocoferolvitaminae": "vitamina_e", "zinco": "zinco",
    "calcio": "calcio", "vitaminaare": "vitamina_a_re",
    "vitaminaarae": "vitamina_a_rae", "vitaminab12": "vitamina_b12",
}


def _unidade_cabecalho_nutricional(rotulo):
    texto = str(rotulo or "")
    encontrado = re.search(r"[\(\[]\s*(kcal|kj|mg|mcg|µg|μg|g|ml|%)\s*(?:/\s*100\s*g)?\s*[\)\]]", texto, re.IGNORECASE)
    if not encontrado:
        return None
    unidade = encontrado.group(1).lower()
    return {"µg": "mcg", "μg": "mcg", "ml": "mL"}.get(unidade, unidade)


def _detectar_nutrientes_adicionais(cabecalhos, indice_alimento=None):
    """Identifica colunas numéricas adicionais após ALIMENTO, preservando o nome original."""
    cabecalhos = list(cabecalhos or [])
    if indice_alimento is None:
        indice_alimento = next(
            (i for i, valor in enumerate(cabecalhos)
             if _normalizar_cabecalho(valor) == "alimento"),
            -1,
        )
    if indice_alimento < 0:
        return []
    extras = []
    usados = set()
    ignorar = {"fonte", "importadoem", "nutrientesadicionaisjson", "observacao", "observacoes"}
    nutrientes_fixos = {_normalizar_cabecalho(campo) for campo in NUTRIENTES}
    for indice in range(indice_alimento + 1, len(cabecalhos)):
        rotulo = str(cabecalhos[indice] or "").strip()
        normalizado = _normalizar_cabecalho(rotulo)
        if (not normalizado or normalizado in _CABECALHOS_TBCA
                or normalizado in nutrientes_fixos or normalizado in ignorar):
            continue
        base = "extra_" + normalizado
        campo = base
        sufixo = 2
        while campo in usados:
            campo = f"{base}_{sufixo}"
            sufixo += 1
        usados.add(campo)
        extras.append({
            "indice": indice,
            "campo": campo,
            "rotulo": rotulo,
            "unidade": _unidade_cabecalho_nutricional(rotulo),
            "ordem": indice,
        })
    return extras


def _registrar_nutrientes_adicionais(conn, extras):
    if not extras:
        return
    conn.executemany(
        """INSERT INTO GA_TBCA_Nutrientes_Extras(campo,rotulo,unidade,ordem)
           VALUES(?,?,?,?)
           ON CONFLICT(campo) DO UPDATE SET
             rotulo=excluded.rotulo,
             unidade=COALESCE(excluded.unidade,GA_TBCA_Nutrientes_Extras.unidade),
             ordem=MIN(GA_TBCA_Nutrientes_Extras.ordem,excluded.ordem)""",
        [(x["campo"], x["rotulo"], x["unidade"], x["ordem"]) for x in extras],
    )


def _ler_nutrientes_adicionais_json(texto):
    try:
        valor = json.loads(texto or "{}")
    except (TypeError, ValueError):
        return {}
    return valor if isinstance(valor, dict) else {}


def _valor_extra_nutricional(valor):
    """Guarda números como números e preserva textos não numéricos como 'tr'."""
    numero = _numero(valor)
    if numero is not None:
        return numero
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto or None


# Catálogo autorizado instalado localmente. O arquivo não é versionado no repositório
# público; o instalador/compilação o inclui quando estiver presente no diretório dados.
ARQUIVO_TBCA_NATIVA = "tbca_2024.csv.gz"
VAR_TBCA_NATIVA = "NUTRILAB_TBCA_PATH"
_CAMPOS_TBCA_NATIVA = [
    "id_tbca", "tipo", "npu", "fc_referencia", "fc_menucontrol",
    "medida_caseira", "per_capita", "alimento", *NUTRIENTES,
]
_CAMPOS_TBCA_TEXTO = {
    "id_tbca", "tipo", "fc_menucontrol", "medida_caseira", "per_capita", "alimento",
}


def _localizar_tbca_nativa(caminho_arquivo=None):
    """Localiza primeiro um caminho explícito e depois o asset do pacote."""
    if caminho_arquivo:
        return Path(caminho_arquivo).expanduser()
    configurado = os.environ.get(VAR_TBCA_NATIVA)
    if configurado:
        return Path(configurado).expanduser()

    candidatos = [
        caminhos_app.caminho_recurso("dados", ARQUIVO_TBCA_NATIVA),
        caminhos_app.caminho_instalacao("dados", ARQUIVO_TBCA_NATIVA),
    ]
    for candidato in candidatos:
        if candidato.is_file():
            return candidato
    return None


def caminho_tbca_nativa(caminho_arquivo=None):
    """Retorna o caminho do catálogo local instalado, ou None quando ausente."""
    arquivo = _localizar_tbca_nativa(caminho_arquivo)
    return str(arquivo) if arquivo is not None and arquivo.is_file() else None


def carregar_tbca_nativa(db_path, caminho_arquivo=None):
    """Importa o CSV local comprimido sem sobrescrever IDs já cadastrados.

    O checksum evita reler o catálogo a cada abertura. Se o arquivo for atualizado,
    apenas IDs ainda ausentes são acrescentados; a importação manual Excel continua
    sendo a forma explícita de atualizar registros existentes.
    """
    arquivo = _localizar_tbca_nativa(caminho_arquivo)
    if arquivo is None or not arquivo.is_file():
        return 0

    checksum = _checksum_arquivo_cacheado(arquivo)

    with _conexao(db_path) as conn:
        metadado = conn.execute(
            "SELECT valor FROM GA_TBCA_Metadata WHERE chave='asset_sha256'"
        ).fetchone()
        versao_extras = conn.execute(
            "SELECT valor FROM GA_TBCA_Metadata WHERE chave='asset_extras_version'"
        ).fetchone()
        total_atual = int(conn.execute(f"SELECT COUNT(*) FROM {TABELA_TBCA}").fetchone()[0])
        if (metadado and metadado["valor"] == checksum and total_atual
                and versao_extras and versao_extras["valor"] == VERSAO_EXTRAS_TBCA):
            return 0

        abre = gzip.open if arquivo.suffix.lower() == ".gz" else open
        with abre(arquivo, "rt", encoding="utf-8-sig", newline="") as fonte:
            leitor = csv.DictReader(fonte)
            cabecalhos_originais = list(leitor.fieldnames or ())
            cabecalhos = set(cabecalhos_originais)
            if not {"id_tbca", "alimento"}.issubset(cabecalhos):
                raise ValueError(
                    "O catálogo TBCA nativo precisa conter as colunas id_tbca e alimento."
                )

            extras = _detectar_nutrientes_adicionais(
                cabecalhos_originais, cabecalhos_originais.index("alimento")
            )
            colunas_importadas = [*_CAMPOS_TBCA_NATIVA, "nutrientes_adicionais_json"]
            colunas = ",".join(colunas_importadas) + ",fonte,importado_em"
            placeholders = ",".join("?" for _ in range(len(colunas_importadas) + 2))
            sql = (
                f"INSERT INTO {TABELA_TBCA} ({colunas}) VALUES ({placeholders}) "
                "ON CONFLICT(id_tbca) DO UPDATE SET "
                "nutrientes_adicionais_json=excluded.nutrientes_adicionais_json"
            )
            _registrar_nutrientes_adicionais(conn, extras)
            importado_em = datetime.now().astimezone().isoformat(timespec="seconds")
            lote = []
            for linha in leitor:
                identificador = str(linha.get("id_tbca") or "").strip()
                alimento = str(linha.get("alimento") or "").strip()
                if not identificador or not alimento:
                    continue
                valores = []
                for campo in _CAMPOS_TBCA_NATIVA:
                    bruto = linha.get(campo)
                    if campo in _CAMPOS_TBCA_TEXTO:
                        valores.append(str(bruto).strip() if bruto not in (None, "") else None)
                    else:
                        valores.append(_numero(bruto))
                nutrientes_adicionais = {
                    extra["campo"]: _valor_extra_nutricional(linha.get(cabecalhos_originais[extra["indice"]]))
                    for extra in extras
                }
                valores.append(json.dumps(nutrientes_adicionais, ensure_ascii=False, separators=(",", ":")))
                lote.append(tuple(valores) + ("TBCA (2024)", importado_em))
                if len(lote) >= 500:
                    conn.executemany(sql, lote)
                    lote.clear()
            if lote:
                conn.executemany(sql, lote)

        depois = int(conn.execute(f"SELECT COUNT(*) FROM {TABELA_TBCA}").fetchone()[0])
        novos = depois - total_atual
        conn.execute(
            "INSERT INTO GA_TBCA_Metadata(chave,valor,atualizado_em) VALUES('asset_sha256',?,?) "
            "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor,atualizado_em=excluded.atualizado_em",
            (checksum, importado_em),
        )
        conn.execute(
            "INSERT INTO GA_TBCA_Metadata(chave,valor,atualizado_em) VALUES('asset_registros_novos',?,?) "
            "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor,atualizado_em=excluded.atualizado_em",
            (str(novos), importado_em),
        )
        conn.execute(
            "INSERT INTO GA_TBCA_Metadata(chave,valor,atualizado_em) VALUES('asset_extras_version',?,?) "
            "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor,atualizado_em=excluded.atualizado_em",
            (VERSAO_EXTRAS_TBCA, importado_em),
        )
        return novos



def _localizar_tbca_excel(caminho_arquivo=None):
    """Localiza a planilha TBCA instalada localmente, sem embuti-la no repositório."""
    if caminho_arquivo:
        return Path(caminho_arquivo).expanduser()
    configurado = os.environ.get("NUTRILAB_TBCA_XLSX")
    if configurado:
        return Path(configurado).expanduser()
    candidatos = [
        Path(__file__).resolve().parent / "dados" / "TBCA 2024.xlsx",
        Path(__file__).resolve().parent / "dados" / "tbca_2024.xlsx",
    ]
    pasta_interna = getattr(sys, "_MEIPASS", None)
    if pasta_interna:
        candidatos.extend([
            Path(pasta_interna) / "dados" / "TBCA 2024.xlsx",
            Path(pasta_interna) / "dados" / "tbca_2024.xlsx",
        ])
    candidatos.extend([
        Path(sys.executable).resolve().parent / "dados" / "TBCA 2024.xlsx",
        Path(sys.executable).resolve().parent / "dados" / "tbca_2024.xlsx",
    ])
    return next((p for p in candidatos if p.is_file()), None)


def _atualizar_nutrientes_adicionais_tbca_excel(db_path, caminho_xlsx, nome_aba="TBCA (2024)"):
    """Preenche apenas os campos extras em bancos antigos, preservando valores fixos editados."""
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("A importação da TBCA requer openpyxl.") from exc
    livro = load_workbook(caminho_xlsx, read_only=True, data_only=True)
    try:
        if nome_aba not in livro.sheetnames:
            raise ValueError("A planilha não contém a aba '%s'." % nome_aba)
        aba = livro[nome_aba]
        cabecalhos = list(next(aba.iter_rows(min_row=1, max_row=1, values_only=True)))
        indices = {
            campo: i for i, valor in enumerate(cabecalhos)
            if (campo := _CABECALHOS_TBCA.get(_normalizar_cabecalho(valor)))
        }
        if "id_tbca" not in indices or "alimento" not in indices:
            raise ValueError("A aba TBCA precisa ter as colunas ID e ALIMENTO.")
        extras = _detectar_nutrientes_adicionais(cabecalhos, indices["alimento"])
        importados = 0
        conn = conectar(db_path)
        try:
            _registrar_nutrientes_adicionais(conn, extras)
            for linha in aba.iter_rows(min_row=2, values_only=True):
                identificador = linha[indices["id_tbca"]] if indices["id_tbca"] < len(linha) else None
                if identificador in (None, ""):
                    continue
                dados = {
                    extra["campo"]: _valor_extra_nutricional(linha[extra["indice"]])
                    if extra["indice"] < len(linha) else None
                    for extra in extras
                }
                cursor = conn.execute(
                    f"UPDATE {TABELA_TBCA} SET nutrientes_adicionais_json=? WHERE id_tbca=?",
                    (json.dumps(dados, ensure_ascii=False, separators=(",", ":")), str(identificador).strip()),
                )
                importados += max(0, cursor.rowcount)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return importados
    finally:
        livro.close()


def carregar_tbca_excel_local(db_path, caminho_arquivo=None):
    """Importa a planilha local e reprocessa colunas adicionais em bancos anteriores."""
    if caminho_tbca_nativa():
        return 0
    arquivo = _localizar_tbca_excel(caminho_arquivo)
    if arquivo is None or not arquivo.is_file():
        return 0
    checksum = _checksum_arquivo_cacheado(arquivo)
    with _conexao(db_path) as conn:
        metadado = conn.execute(
            "SELECT valor FROM GA_TBCA_Metadata WHERE chave='excel_sha256'"
        ).fetchone()
        versao_extras = conn.execute(
            "SELECT valor FROM GA_TBCA_Metadata WHERE chave='excel_extras_version'"
        ).fetchone()
        total = int(conn.execute(f"SELECT COUNT(*) FROM {TABELA_TBCA}").fetchone()[0])
        mesmo_arquivo = bool(metadado and metadado["valor"] == checksum and total)
        if (mesmo_arquivo and versao_extras
                and versao_extras["valor"] == VERSAO_EXTRAS_TBCA):
            return 0
    if mesmo_arquivo:
        importados = _atualizar_nutrientes_adicionais_tbca_excel(db_path, str(arquivo))
    else:
        importados = importar_tbca_excel(db_path, str(arquivo), nome_aba="TBCA (2024)")
    with _conexao(db_path) as conn:
        agora = _agora()
        for chave, valor in (("excel_sha256", checksum), ("excel_extras_version", VERSAO_EXTRAS_TBCA)):
            conn.execute(
                "INSERT INTO GA_TBCA_Metadata(chave,valor,atualizado_em) VALUES(?,?,?) "
                "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor,atualizado_em=excluded.atualizado_em",
                (chave, valor, agora),
            )
    return importados




def importar_tbca_excel(db_path, caminho_xlsx, nome_aba="TBCA (2024)"):
    """Importa a aba de composição TBCA; requer openpyxl (já previsto no requirements)."""
    if not os.path.isfile(caminho_xlsx):
        raise FileNotFoundError(caminho_xlsx)
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - depende do ambiente de instalação
        raise RuntimeError("A importação da TBCA requer openpyxl. Instale as dependências do NutriLab.") from exc

    livro = load_workbook(caminho_xlsx, read_only=True, data_only=True)
    try:
        if nome_aba not in livro.sheetnames:
            raise ValueError("A planilha não contém a aba '%s'. Abas encontradas: %s" %
                             (nome_aba, ", ".join(livro.sheetnames)))
        aba = livro[nome_aba]
        cabecalhos_originais = list(next(aba.iter_rows(min_row=1, max_row=1, values_only=True)))
        cabecalhos = [_normalizar_cabecalho(v) for v in cabecalhos_originais]
        indices = {}
        for i, cab in enumerate(cabecalhos):
            campo = _CABECALHOS_TBCA.get(cab)
            if campo:
                indices[campo] = i
        if "id_tbca" not in indices or "alimento" not in indices:
            raise ValueError("A aba TBCA precisa ter as colunas ID e ALIMENTO.")

        extras = _detectar_nutrientes_adicionais(cabecalhos_originais, indices["alimento"])
        campos = ["id_tbca", "tipo", "npu", "fc_referencia", "fc_menucontrol", "medida_caseira",
                  "per_capita", "alimento", *NUTRIENTES, "nutrientes_adicionais_json"]
        colunas_sql = ",".join(campos) + ",fonte,importado_em"
        placeholders = ",".join("?" for _ in range(len(campos) + 2))
        updates = ",".join(f"{c}=excluded.{c}" for c in campos if c != "id_tbca") + ",fonte=excluded.fonte,importado_em=excluded.importado_em"
        sql = f"INSERT INTO {TABELA_TBCA} ({colunas_sql}) VALUES ({placeholders}) ON CONFLICT(id_tbca) DO UPDATE SET {updates}"
        momento = _agora()
        lote, importados = [], 0
        conn = conectar(db_path)
        _registrar_nutrientes_adicionais(conn, extras)
        try:
            for linha in aba.iter_rows(min_row=2, values_only=True):
                identificador = linha[indices["id_tbca"]] if indices["id_tbca"] < len(linha) else None
                alimento = linha[indices["alimento"]] if indices["alimento"] < len(linha) else None
                if identificador in (None, "") or alimento in (None, ""):
                    continue
                valores = []
                for campo in campos[:-1]:
                    idx = indices.get(campo)
                    bruto = linha[idx] if idx is not None and idx < len(linha) else None
                    if campo in ("id_tbca", "tipo", "fc_menucontrol", "medida_caseira", "per_capita", "alimento"):
                        valores.append(str(bruto).strip() if bruto is not None else None)
                    else:
                        valores.append(_numero(bruto))
                nutrientes_adicionais = {
                    extra["campo"]: _valor_extra_nutricional(linha[extra["indice"]])
                    if extra["indice"] < len(linha) else None
                    for extra in extras
                }
                valores.append(json.dumps(nutrientes_adicionais, ensure_ascii=False, separators=(",", ":")))
                lote.append(tuple(valores) + ("TBCA (2024)", momento))
                if len(lote) >= 500:
                    conn.executemany(sql, lote)
                    importados += len(lote)
                    lote.clear()
            if lote:
                conn.executemany(sql, lote)
                importados += len(lote)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return importados
    finally:
        livro.close()


@perf_monitor.medir_funcao()
def listar_alimentos(db_path, termo="", limite=60):
    termo = (termo or "").strip()
    with _conexao(db_path) as conn:
        campos = "id_tbca,tipo,npu,fc_referencia,medida_caseira,per_capita,alimento," + ",".join(NUTRIENTES) + ",nutrientes_adicionais_json"
        if termo:
            # A busca da TBCA é por prefixo: ao digitar "arroz", lista todos os alimentos
            # cujo nome começa com "arroz", sem misturar ocorrências no meio do nome.
            prefixo = termo.replace("%", "\\%").replace("_", "\\_") + "%"
            rows = conn.execute(
                f"SELECT {campos} FROM {TABELA_TBCA} "
                "WHERE alimento LIKE ? ESCAPE '\\' COLLATE NOCASE OR id_tbca=? "
                "ORDER BY CASE WHEN alimento LIKE ? ESCAPE '\\' COLLATE NOCASE THEN 0 ELSE 1 END, "
                "alimento COLLATE NOCASE LIMIT ?",
                (prefixo, termo, prefixo, max(1, min(int(limite), 10000)))
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT {campos} FROM {TABELA_TBCA} ORDER BY alimento LIMIT ?",
                (max(1, min(int(limite), 10000)),)
            ).fetchall()
        metadados = [dict(r) for r in conn.execute(
            "SELECT campo,rotulo,unidade,ordem FROM GA_TBCA_Nutrientes_Extras ORDER BY ordem,campo"
        )]
        resultado = []
        for linha in rows:
            item = dict(linha)
            adicionais = _ler_nutrientes_adicionais_json(item.pop("nutrientes_adicionais_json", "{}"))
            item["nutrientes_adicionais"] = [
                {**meta, "valor": adicionais.get(meta["campo"])}
                for meta in metadados
            ]
            resultado.append(item)
        return resultado


@perf_monitor.medir_funcao()
def buscar_alimentos_tbca_resumo(db_path, termo="", limite=60):
    """Busca campos suficientes para a lista visual, sem decodificar nutrientes extras."""
    termo = (termo or "").strip()
    limite = max(1, min(int(limite), 10000))
    campos = "id_tbca,alimento,kcal,proteina,carboidrato,lipidio"
    with _conexao(db_path) as conn:
        if termo:
            termo_escapado = termo.replace("%", "\\%").replace("_", "\\_")
            prefixo = termo_escapado + "%"
            trecho = "%" + termo_escapado + "%"
            rows = conn.execute(
                f"SELECT {campos} FROM {TABELA_TBCA} "
                "WHERE alimento LIKE ? ESCAPE '\\' COLLATE NOCASE OR id_tbca=? "
                "ORDER BY CASE WHEN alimento LIKE ? ESCAPE '\\' COLLATE NOCASE THEN 0 ELSE 1 END, "
                "alimento COLLATE NOCASE LIMIT ?",
                (trecho, termo, prefixo, limite),
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT {campos} FROM {TABELA_TBCA} ORDER BY alimento COLLATE NOCASE LIMIT ?",
                (limite,),
            ).fetchall()
        return [dict(row) for row in rows]


def contar_alimentos(db_path):
    with _conexao(db_path) as conn:
        return int(conn.execute(f"SELECT COUNT(*) FROM {TABELA_TBCA}").fetchone()[0])


def sincronizar_produtos_almox(db_path, linhas_mobile):
    """Atualiza o espelho local dos produtos e saldos do estoque almoxarifado."""
    agora = _agora()
    sql = f"""INSERT INTO {TABELA_PRODUTOS}
        (id_mobile,id_item_desktop,nome,unidade_estoque,preco_unitario,embalagem_qtd,embalagem_un,tbca_id,tipo_item,estoque_qtd,estoque_data,sincronizado_em)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id_mobile) DO UPDATE SET
        id_item_desktop=excluded.id_item_desktop,nome=excluded.nome,unidade_estoque=excluded.unidade_estoque,preco_unitario=excluded.preco_unitario,
        embalagem_qtd=excluded.embalagem_qtd,embalagem_un=excluded.embalagem_un,tbca_id=excluded.tbca_id,
        tipo_item=excluded.tipo_item,estoque_qtd=excluded.estoque_qtd,estoque_data=excluded.estoque_data,sincronizado_em=excluded.sincronizado_em"""
    normalizados = []
    for item in linhas_mobile or []:
        iid = item.get("id_item", item.get("id"))
        nome = str(item.get("nome") or "").strip()
        if iid is None or not nome:
            continue
        id_desktop = item.get("id_item_desktop")
        normalizados.append((int(iid), int(id_desktop) if id_desktop is not None else None, nome,
                             item.get("unidade"), _numero(item.get("preco_unitario")),
                             _numero(item.get("embalagem_qtd")), item.get("embalagem_un"), item.get("tbca_id"),
                             str(item.get("tipo_item") or "insumo"), _numero(item.get("qtd")), item.get("data_base"), agora))
    with _conexao(db_path) as conn:
        conn.executemany(sql, normalizados)
    return len(normalizados)


def _sql_produtos_almox():
    """Consulta completa usada por editores e cálculos nutricionais."""
    return (
        f"SELECT p.*,t.alimento AS tbca_alimento,"
        "n.marca AS rotulo_marca,n.fonte AS rotulo_fonte,"
        "n.porcao_qtd AS rotulo_porcao_qtd,n.porcao_un AS rotulo_porcao_un,"
        + ",".join(f"n.{campo} AS rotulo_{campo}" for campo in NUTRIENTES)
        + f" FROM {TABELA_PRODUTOS} p "
        + f"LEFT JOIN {TABELA_TBCA} t ON t.id_tbca=p.tbca_id "
        + "LEFT JOIN Almox_Composicao_Nutricional n ON n.id_item=COALESCE(p.id_item_desktop,p.id_mobile) "
    )


@perf_monitor.medir_funcao()
def listar_produtos_almox(db_path, termo=""):
    with _conexao(db_path) as conn:
        sql = _sql_produtos_almox()
        if termo:
            rows = conn.execute(sql + "WHERE p.nome LIKE ? ORDER BY p.nome", (f"%{termo}%",)).fetchall()
        else:
            rows = conn.execute(sql + "ORDER BY p.nome").fetchall()
        return [dict(r) for r in rows]


@perf_monitor.medir_funcao()
def obter_produto_almox(db_path, id_mobile):
    """Busca um produto específico sem carregar todo o catálogo sincronizado."""
    with _conexao(db_path) as conn:
        linha = conn.execute(_sql_produtos_almox() + "WHERE p.id_mobile=?", (int(id_mobile),)).fetchone()
        return dict(linha) if linha is not None else None


@perf_monitor.medir_funcao()
def listar_produtos_almox_resumo(db_path, termo=""):
    """Lista apenas os campos exibidos na tabela, sem juntar a composição nutricional."""
    sql = (
        f"SELECT p.id_mobile,p.nome,p.unidade_estoque,p.preco_unitario,"
        f"p.embalagem_qtd,p.embalagem_un,p.tbca_id,p.estoque_qtd,p.estoque_data,"
        f"t.alimento AS tbca_alimento FROM {TABELA_PRODUTOS} p "
        f"LEFT JOIN {TABELA_TBCA} t ON t.id_tbca=p.tbca_id "
    )
    with _conexao(db_path) as conn:
        if termo:
            rows = conn.execute(sql + "WHERE p.nome LIKE ? ORDER BY p.nome", (f"%{termo}%",)).fetchall()
        else:
            rows = conn.execute(sql + "ORDER BY p.nome").fetchall()
        return [dict(r) for r in rows]


@perf_monitor.medir_funcao()
def listar_fichas(db_path, incluir_inativas=False):
    filtro = "" if incluir_inativas else "WHERE ativa=1"
    with _conexao(db_path) as conn:
        rows = conn.execute(f"SELECT * FROM {TABELA_FICHAS} {filtro} ORDER BY nome COLLATE NOCASE").fetchall()
        return [dict(r) for r in rows]


@perf_monitor.medir_funcao()
def listar_fichas_resumo(db_path, incluir_inativas=False):
    """Lista apenas os campos da tabela de fichas; a composição é consultada ao selecionar."""
    filtro = "" if incluir_inativas else "WHERE ativa=1"
    with _conexao(db_path) as conn:
        rows = conn.execute(
            f"SELECT id_ficha,nome,publico,porcoes FROM {TABELA_FICHAS} {filtro} "
            "ORDER BY nome COLLATE NOCASE"
        ).fetchall()
        return [dict(r) for r in rows]


def obter_ficha(db_path, id_ficha):
    with _conexao(db_path) as conn:
        ficha = conn.execute(f"SELECT * FROM {TABELA_FICHAS} WHERE id_ficha=?", (int(id_ficha),)).fetchone()
        if not ficha:
            return None
        itens = conn.execute(
            f"SELECT i.*, t.alimento AS alimento_tbca, p.nome AS nome_produto,p.tipo_item AS tipo_produto, "
            f"EXISTS(SELECT 1 FROM Almox_Composicao_Nutricional n WHERE n.id_item=COALESCE(p.id_item_desktop,p.id_mobile)) AS produto_com_rotulo "
            f"FROM {TABELA_INGREDIENTES} i LEFT JOIN {TABELA_TBCA} t ON t.id_tbca=i.tbca_id "
            f"LEFT JOIN {TABELA_PRODUTOS} p ON p.id_mobile=i.id_produto_mobile "
            "WHERE i.id_ficha=? ORDER BY i.ordem,i.id_ingrediente", (int(id_ficha),)
        ).fetchall()
        etapas = conn.execute(
            "SELECT ordem,instrucao FROM GA_Ficha_Etapas WHERE id_ficha=? ORDER BY ordem", (int(id_ficha),)
        ).fetchall()
        imagens = conn.execute(
            "SELECT tipo,mime_type,tamanho_bytes,sha256,atualizado_em FROM GA_Ficha_Imagens "
            "WHERE id_ficha=? ORDER BY tipo", (int(id_ficha),)
        ).fetchall()
        return {**dict(ficha), "ingredientes": [dict(r) for r in itens],
                "etapas_preparo": [dict(r) for r in etapas],
                "imagens": [dict(r) for r in imagens]}


def _validar_imagem_ficha(conteudo):
    if not isinstance(conteudo, (bytes, bytearray, memoryview)):
        raise ValueError("A imagem precisa ser enviada como bytes.")
    dados = bytes(conteudo)
    if not dados:
        raise ValueError("O arquivo de imagem está vazio.")
    if len(dados) > 5 * 1024 * 1024:
        raise ValueError("Cada imagem deve ter no máximo 5 MB.")
    if dados.startswith(b"\x89PNG\r\n\x1a\n"):
        mime, formato = "image/png", "PNG"
    elif dados.startswith(b"\xff\xd8\xff"):
        mime, formato = "image/jpeg", "JPEG"
    elif len(dados) >= 12 and dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        mime, formato = "image/webp", "WEBP"
    else:
        raise ValueError("Formato de imagem não permitido. Use JPEG, PNG ou WebP.")

    # A assinatura identifica o formato, mas não garante que o arquivo esteja íntegro.
    import hashlib
    import io
    import warnings
    try:
        from PIL import Image
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(dados)) as imagem:
                if imagem.format != formato:
                    raise ValueError("A assinatura e o formato interno da imagem não correspondem.")
                largura, altura = imagem.size
                if (largura < 1 or altura < 1 or largura > 12000 or altura > 12000
                        or largura * altura > 40000000):
                    raise ValueError("As dimensões da imagem excedem o limite permitido.")
                imagem.verify()
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Arquivo de imagem inválido ou corrompido.") from exc
    return dados, mime, hashlib.sha256(dados).hexdigest()


def salvar_conteudo_visual_ficha(db_path, id_ficha, modo_preparo="", etapas=None, imagens=None):
    """Salva instruções e fotos sem caminhos locais; chave omitida preserva foto."""
    id_ficha = int(id_ficha)
    modo = str(modo_preparo or "").strip()
    if len(modo) > 20000:
        raise ValueError("O modo de preparo deve ter no máximo 20.000 caracteres.")
    etapas_ok = []
    for item in (etapas or []):
        texto = str(item.get("instrucao", "") if isinstance(item, dict) else item).strip()
        if not texto:
            continue
        if len(texto) > 2000:
            raise ValueError("Cada etapa deve ter no máximo 2.000 caracteres.")
        etapas_ok.append(texto)
    if len(etapas_ok) > 100:
        raise ValueError("A ficha pode ter no máximo 100 etapas de preparo.")
    permitidos = {"porcao_individual", "recipiente_cheio"}
    fotos = {}
    for tipo, conteudo in (imagens or {}).items():
        if tipo not in permitidos:
            raise ValueError("Tipo de imagem inválido: %s" % tipo)
        fotos[tipo] = None if conteudo is None else _validar_imagem_ficha(conteudo)
    agora = _agora()
    with _conexao(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            cur = conn.execute(
                f"UPDATE {TABELA_FICHAS} SET modo_preparo=?,atualizado_em=? WHERE id_ficha=? AND ativa=1",
                (modo or None, agora, id_ficha))
            if cur.rowcount != 1:
                raise ValueError("Ficha não encontrada ou inativa.")
            conn.execute("DELETE FROM GA_Ficha_Etapas WHERE id_ficha=?", (id_ficha,))
            conn.executemany(
                "INSERT INTO GA_Ficha_Etapas(id_ficha,ordem,instrucao) VALUES(?,?,?)",
                [(id_ficha,n,texto) for n,texto in enumerate(etapas_ok,1)])
            for tipo, foto in fotos.items():
                if foto is None:
                    conn.execute("DELETE FROM GA_Ficha_Imagens WHERE id_ficha=? AND tipo=?", (id_ficha,tipo))
                    continue
                dados,mime,sha = foto
                conn.execute(
                    "INSERT INTO GA_Ficha_Imagens(id_ficha,tipo,mime_type,conteudo,tamanho_bytes,sha256,atualizado_em) "
                    "VALUES(?,?,?,?,?,?,?) ON CONFLICT(id_ficha,tipo) DO UPDATE SET "
                    "mime_type=excluded.mime_type,conteudo=excluded.conteudo,tamanho_bytes=excluded.tamanho_bytes,"
                    "sha256=excluded.sha256,atualizado_em=excluded.atualizado_em",
                    (id_ficha,tipo,mime,sqlite3.Binary(dados),len(dados),sha,agora))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return obter_ficha(db_path,id_ficha)


def obter_imagem_ficha(db_path, id_ficha, tipo):
    """Retorna os bytes da imagem; obter_ficha retorna somente metadados."""
    if tipo not in {"porcao_individual","recipiente_cheio"}:
        raise ValueError("Tipo de imagem inválido.")
    with _conexao(db_path) as conn:
        row=conn.execute(
            "SELECT mime_type,conteudo,tamanho_bytes,sha256 FROM GA_Ficha_Imagens WHERE id_ficha=? AND tipo=?",
            (int(id_ficha),tipo)).fetchone()
        return dict(row) if row else None


def _eh_sal_adicionado(valor):
    chave = _chave_alimento_demo(valor)
    return chave in {
        "sal", "salrefinado", "saliodado", "saldecozinha", "saldegrosso",
        "salmarinho", "salrosa", "sallight", "salrefinadoiodado", "cloretodesodio",
        "saldegema", "saldeflor",
    }


def salvar_ficha(db_path, nome, categoria, porcoes, ingredientes, descricao="", id_ficha=None,
                 publico="paciente_sem_sal"):
    nome = str(nome or "").strip()
    porcoes = _numero(porcoes)
    if not nome:
        raise ValueError("Informe o nome da preparação.")
    if porcoes is None or porcoes <= 0:
        raise ValueError("O número de porções precisa ser maior que zero.")
    publico = str(publico or "revisar").strip().lower()
    if publico not in {"paciente_sem_sal", "funcionario_normal", "revisar"}:
        raise ValueError("Classificação da ficha inválida.")
    if not ingredientes and publico != "revisar":
        raise ValueError("Adicione pelo menos um ingrediente à ficha.")
    ingredientes = ingredientes or []
    preparados = []
    for ordem, item in enumerate(ingredientes, 1):
        nome_item = str(item.get("nome") or "").strip()
        qtd = _numero(item.get("qtd_per_capita"))
        fc = _numero(item.get("fator_correcao", 1))
        if not nome_item or qtd is None or qtd <= 0:
            raise ValueError("Cada ingrediente precisa ter nome e quantidade per capita maior que zero.")
        if fc is None or fc <= 0:
            raise ValueError("O fator de correção deve ser maior que zero.")
        unidade = str(item.get("unidade") or "g").strip().lower()
        if unidade not in {"g", "kg", "mg", "ml", "l", "un"}:
            raise ValueError("Unidade não suportada: %s. Use g, kg, mg, ml, L ou un." % unidade)
        preco_manual = _numero(item.get("preco_unitario_manual"))
        if preco_manual is not None and preco_manual < 0:
            raise ValueError("O preço manual não pode ser negativo.")
        preparados.append((ordem, item.get("tbca_id"), nome_item, item.get("id_produto_mobile"), unidade,
                           qtd, fc, item.get("medida_caseira"), _numero(item.get("densidade_g_ml")),
                           _numero(item.get("npu")), preco_manual, item.get("observacao")))
    agora = _agora()
    with _conexao(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if id_ficha is None:
                cur = conn.execute(
                    f"INSERT INTO {TABELA_FICHAS}(nome,categoria,publico,porcoes,descricao,criado_em,atualizado_em) VALUES(?,?,?,?,?,?,?)",
                    (nome, categoria, publico, porcoes, descricao, agora, agora)
                )
                id_ficha = cur.lastrowid
            else:
                cur = conn.execute(
                    f"UPDATE {TABELA_FICHAS} SET nome=?,categoria=?,publico=?,porcoes=?,descricao=?,atualizado_em=? WHERE id_ficha=? AND ativa=1",
                    (nome, categoria, publico, porcoes, descricao, agora, int(id_ficha))
                )
                if cur.rowcount != 1:
                    raise ValueError("Ficha não encontrada ou inativa.")
                conn.execute(f"DELETE FROM {TABELA_INGREDIENTES} WHERE id_ficha=?", (int(id_ficha),))
            for linha in preparados:
                _ordem, tbca_id, nome_ingrediente, id_produto, *_resto = linha
                if publico == "paciente_sem_sal":
                    nomes_verificar = [nome_ingrediente]
                    if tbca_id:
                        alimento_tbca = conn.execute(
                            f"SELECT alimento FROM {TABELA_TBCA} WHERE id_tbca=?", (str(tbca_id),)
                        ).fetchone()
                        if alimento_tbca:
                            nomes_verificar.append(alimento_tbca["alimento"])
                    if id_produto is not None:
                        produto_nome = conn.execute(
                            f"SELECT nome FROM {TABELA_PRODUTOS} WHERE id_mobile=?", (int(id_produto),)
                        ).fetchone()
                        if produto_nome:
                            nomes_verificar.append(produto_nome["nome"])
                    if any(_eh_sal_adicionado(nome) for nome in nomes_verificar):
                        raise ValueError("Ficha de paciente (sem sal) não pode conter sal adicionado como ingrediente.")
                if tbca_id and id_produto is not None:
                    produto = conn.execute(
                        f"SELECT tbca_id FROM {TABELA_PRODUTOS} WHERE id_mobile=?", (int(id_produto),)
                    ).fetchone()
                    if not produto or str(produto["tbca_id"] or "") != str(tbca_id):
                        raise ValueError("O produto do Almoxarifado não está vinculado ao mesmo ID TBCA selecionado para o ingrediente.")
            conn.executemany(
                f"INSERT INTO {TABELA_INGREDIENTES}(id_ficha,ordem,tbca_id,nome,id_produto_mobile,unidade,qtd_per_capita,fator_correcao,medida_caseira,densidade_g_ml,npu,preco_unitario_manual,observacao) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(int(id_ficha), *x) for x in preparados]
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return int(id_ficha)


def inativar_ficha(db_path, id_ficha):
    with _conexao(db_path) as conn:
        cur = conn.execute(f"UPDATE {TABELA_FICHAS} SET ativa=0,atualizado_em=? WHERE id_ficha=?", (_agora(), int(id_ficha)))
        return cur.rowcount == 1


_UNIDADES_BASE = {
    "g": ("massa", 1.0), "kg": ("massa", 1000.0), "mg": ("massa", 0.001),
    "ml": ("volume", 1.0), "l": ("volume", 1000.0), "un": ("unidade", 1.0),
}


def _para_base(quantidade, unidade):
    regra = _UNIDADES_BASE.get(str(unidade or "").strip().lower())
    if regra is None:
        return None, None
    return regra[0], float(quantidade) * regra[1]


def calcular_ficha(db_path, id_ficha):
    ficha = obter_ficha(db_path, id_ficha)
    if not ficha:
        raise ValueError("Ficha não encontrada.")
    porcoes = float(ficha["porcoes"])
    with _conexao(db_path) as conn:
        nutrientes_adicionais = [dict(r) for r in conn.execute(
            "SELECT campo,rotulo,unidade,ordem FROM GA_TBCA_Nutrientes_Extras ORDER BY ordem,campo"
        )]
    campos_adicionais = [x["campo"] for x in nutrientes_adicionais]
    linhas, totais_nutri = [], {n: 0.0 for n in NUTRIENTES}
    totais_nutri.update({campo: 0.0 for campo in campos_adicionais})
    nutrientes_faltantes = {n: 0 for n in NUTRIENTES}
    nutrientes_faltantes.update({campo: 0 for campo in campos_adicionais})
    custo_parcial = 0.0
    custos_faltantes = 0
    estoque_faltante = 0
    estoque_incompleto = 0
    vinculos_tbca_incompativeis = 0
    custos_almox = 0
    custos_manuais = 0

    for item in ficha["ingredientes"]:
        qtd_pc = float(item["qtd_per_capita"])
        fc = float(item["fator_correcao"] or 1)
        qtd_liquida_total = qtd_pc * porcoes
        qtd_bruta_total = qtd_liquida_total * fc
        dimensao_item, qtd_pc_base = _para_base(qtd_pc, item["unidade"])
        _, qtd_bruta_base = _para_base(qtd_bruta_total, item["unidade"])
        if dimensao_item is None:
            raise ValueError("Unidade inválida na ficha: %s" % item["unidade"])

        # Primeiro usa a TBCA; quando não há correspondência válida, tenta o rótulo
        # do produto selecionado no Almoxarifado. O rótulo é armazenado por porção declarada.
        gramas_pc = None
        if dimensao_item == "massa":
            gramas_pc = qtd_pc_base
        elif dimensao_item == "volume" and item["densidade_g_ml"] not in (None, 0):
            gramas_pc = qtd_pc_base * float(item["densidade_g_ml"])

        produto = None
        rotulo = None
        if item.get("id_produto_mobile") is not None:
            with _conexao(db_path) as conn:
                produto_row = conn.execute(
                    f"SELECT * FROM {TABELA_PRODUTOS} WHERE id_mobile=?",
                    (item["id_produto_mobile"],)
                ).fetchone()
            produto = dict(produto_row) if produto_row else None
            id_item_desktop = (produto or {}).get("id_item_desktop") or item["id_produto_mobile"]
            with _conexao(db_path) as conn:
                rotulo_row = conn.execute(
                    "SELECT * FROM Almox_Composicao_Nutricional WHERE id_item=?",
                    (id_item_desktop,)
                ).fetchone()
            rotulo = dict(rotulo_row) if rotulo_row else None

        dados_tbca = {n: None for n in NUTRIENTES}
        dados_tbca_adicionais = {campo: None for campo in campos_adicionais}
        fator_nutricional = None
        origem_composicao = None
        if item.get("tbca_id"):
            with _conexao(db_path) as conn:
                registro = conn.execute(
                    f"SELECT {','.join(NUTRIENTES)},nutrientes_adicionais_json "
                    f"FROM {TABELA_TBCA} WHERE id_tbca=?",
                    (item["tbca_id"],)
                ).fetchone()
            if registro and gramas_pc is not None:
                registro_dict = dict(registro)
                dados_tbca = {n: registro_dict.get(n) for n in NUTRIENTES}
                extras_registro = _ler_nutrientes_adicionais_json(
                    registro_dict.get("nutrientes_adicionais_json")
                )
                dados_tbca_adicionais = {
                    campo: extras_registro.get(campo) for campo in campos_adicionais
                }
                fator_nutricional = gramas_pc / 100.0
                origem_composicao = "TBCA"

        if fator_nutricional is None and rotulo:
            dimensao_rotulo, porcao_base = _para_base(rotulo.get("porcao_qtd"), rotulo.get("porcao_un"))
            if dimensao_rotulo == dimensao_item and porcao_base:
                fator_nutricional = qtd_pc_base / porcao_base
                dados_tbca = {n: rotulo.get(n) for n in NUTRIENTES}
                origem_composicao = "Rótulo da embalagem"

        dados_linha = {}
        for nutriente in NUTRIENTES:
            valor = dados_tbca.get(nutriente)
            if fator_nutricional is None or valor is None:
                nutrientes_faltantes[nutriente] += 1
                dados_linha[nutriente] = None
            else:
                contribuicao = fator_nutricional * float(valor)
                totais_nutri[nutriente] += contribuicao
                dados_linha[nutriente] = contribuicao
        for campo in campos_adicionais:
            valor = dados_tbca_adicionais.get(campo)
            valor_numerico = _numero(valor)
            if fator_nutricional is None or valor_numerico is None:
                nutrientes_faltantes[campo] += 1
                dados_linha[campo] = None
            else:
                contribuicao = fator_nutricional * valor_numerico
                totais_nutri[campo] += contribuicao
                dados_linha[campo] = contribuicao

        vinculo_tbca_compativel = True
        if produto and item.get("tbca_id") and str(produto.get("tbca_id") or "") != str(item.get("tbca_id")):
            vinculo_tbca_compativel = False
            vinculos_tbca_incompativeis += 1
            produto = None

        custo_linha = None
        origem_custo_linha = None
        estoque_disp_base = None
        status_estoque = None
        preco_manual = _numero(item.get("preco_unitario_manual"))
        if produto:
            if produto.get("embalagem_qtd") not in (None, 0):
                dimensao_emb, conteudo_base = _para_base(produto["embalagem_qtd"], produto.get("embalagem_un"))
                if dimensao_emb == dimensao_item and conteudo_base:
                    if produto.get("estoque_qtd") is not None:
                        estoque_disp_base = float(produto["estoque_qtd"]) * conteudo_base
                        status_estoque = estoque_disp_base + 1e-9 >= qtd_bruta_base
                        if not status_estoque:
                            estoque_faltante += 1
                    else:
                        estoque_incompleto += 1
                else:
                    estoque_incompleto += 1
            else:
                estoque_incompleto += 1
            # Quando há preço sincronizado, ele prevalece para manter a ficha ligada ao custo do estoque.
            if (produto.get("embalagem_qtd") not in (None, 0)
                    and produto.get("preco_unitario") is not None):
                dimensao_emb, conteudo_base = _para_base(produto["embalagem_qtd"], produto.get("embalagem_un"))
                if dimensao_emb == dimensao_item and conteudo_base:
                    custo_linha = (qtd_bruta_base / conteudo_base) * float(produto["preco_unitario"])
                    origem_custo_linha = "almoxarifado"
            if custo_linha is None and preco_manual is not None:
                custo_linha = qtd_bruta_total * preco_manual
                origem_custo_linha = "manual"
            if custo_linha is None:
                custos_faltantes += 1
        else:
            estoque_incompleto += 1
            if preco_manual is not None:
                custo_linha = qtd_bruta_total * preco_manual
                origem_custo_linha = "manual"
            else:
                custos_faltantes += 1
        if origem_custo_linha == "almoxarifado":
            custos_almox += 1
        elif origem_custo_linha == "manual":
            custos_manuais += 1
        if custo_linha is not None:
            custo_parcial += custo_linha

        linhas.append({
            **dict(item), "qtd_liquida_total": qtd_liquida_total, "qtd_bruta_total": qtd_bruta_total,
            "qtd_bruta_base": qtd_bruta_base, "custo_total": custo_linha,
            "custo_per_capita": (custo_linha / porcoes) if custo_linha is not None else None,
            "estoque_disponivel_base": estoque_disp_base, "estoque_suficiente": status_estoque,
            "vinculo_tbca_compativel": vinculo_tbca_compativel,
            "origem_custo_linha": origem_custo_linha,
            "nutrientes_per_capita": dados_linha,
            "origem_composicao": origem_composicao,
        })

    return {
        "ficha": ficha, "linhas": linhas, "porcoes": porcoes,
        "custo_parcial_total": custo_parcial,
        "custo_total": custo_parcial if custos_faltantes == 0 else None,
        "custo_por_porcao": custo_parcial / porcoes if custos_faltantes == 0 else None,
        "custos_faltantes": custos_faltantes,
        "estoque_insuficiente": estoque_faltante,
        "estoque_incompleto": estoque_incompleto,
        "vinculos_tbca_incompativeis": vinculos_tbca_incompativeis,
        "custos_almox": custos_almox, "custos_manuais": custos_manuais,
        "origem_custo_ficha": ("incompleto" if custos_faltantes else "misto" if custos_almox and custos_manuais
                               else "almoxarifado" if custos_almox else "manual" if custos_manuais else "sem preço"),
        "nutrientes_per_capita": totais_nutri,
        "nutrientes_total": {n: v * porcoes for n, v in totais_nutri.items()},
        "nutrientes_faltantes": nutrientes_faltantes,
        "nutrientes_adicionais": nutrientes_adicionais,
    }


def calcular_adequacao_oral(db_path, fichas_consumidas, meta_kcal, meta_proteina):
    """Soma a alimentação oral por ficha/porções e calcula o complemento que cabe à suplementação.

    fichas_consumidas: sequência de {id_ficha, porcoes}. Cada porção corresponde a uma porção
    individual da ficha técnica. Não estima nutrientes quando algum ingrediente está sem TBCA,
    sem densidade necessária ou sem composição do nutriente solicitado.
    """
    meta_kcal = _numero(meta_kcal)
    meta_proteina = _numero(meta_proteina)
    if meta_kcal is None or meta_kcal <= 0 or meta_proteina is None or meta_proteina <= 0:
        raise ValueError("Informe metas energética e proteica positivas.")
    if not isinstance(fichas_consumidas, (list, tuple)):
        raise ValueError("Informe a lista de fichas consumidas.")
    totais = {"kcal": 0.0, "proteina": 0.0}
    faltantes = {"kcal": 0, "proteina": 0}
    detalhes = []
    for item in fichas_consumidas:
        if not isinstance(item, dict):
            raise ValueError("Cada ficha consumida precisa informar id_ficha e porções.")
        quantidade = _numero(item.get("porcoes", 1))
        if quantidade is None or quantidade < 0:
            raise ValueError("A quantidade de porções não pode ser negativa.")
        if quantidade == 0:
            continue
        calculo = calcular_ficha(db_path, item.get("id_ficha"))
        if calculo["ficha"].get("publico") != "paciente_sem_sal":
            raise ValueError(
                f"A ficha '{calculo['ficha']['nome']}' não está classificada como paciente (sem sal); "
                "revise o público e os ingredientes antes de calcular a adequação oral."
            )
        nutr = calculo["nutrientes_per_capita"]
        ausentes = dict(calculo["nutrientes_faltantes"])
        vinculos_incompativeis = sum(1 for linha in calculo["linhas"]
                                     if not linha.get("vinculo_tbca_compativel", True))
        if vinculos_incompativeis:
            for chave in ("kcal", "proteina"):
                ausentes[chave] = int(ausentes.get(chave, 0)) + vinculos_incompativeis
        for chave in ("kcal", "proteina"):
            if ausentes.get(chave, 0):
                faltantes[chave] += ausentes[chave]
            else:
                totais[chave] += float(nutr[chave]) * quantidade
        detalhes.append({"id_ficha": int(item["id_ficha"]), "nome": calculo["ficha"]["nome"],
                         "porcoes": quantidade, "kcal": nutr["kcal"], "proteina": nutr["proteina"],
                         "vinculos_tbca_incompativeis": vinculos_incompativeis})
    resultado = {}
    for chave, meta in (("kcal", meta_kcal), ("proteina", meta_proteina)):
        valor = totais[chave] if faltantes[chave] == 0 else None
        resultado[chave] = {
            "oferta_alimentacao": valor,
            "percentual_meta": (valor / meta * 100.0) if valor is not None else None,
            "meta_restante_suplementacao": max(0.0, meta - valor) if valor is not None else None,
            "excedente_alimentacao": max(0.0, valor - meta) if valor is not None else None,
            "completo": faltantes[chave] == 0,
            "ingredientes_sem_composicao": faltantes[chave],
        }
    return {"energia": resultado["kcal"], "proteina": resultado["proteina"],
            "fichas": detalhes, "observacao": (
                "O complemento da suplementação é calculado sobre a meta após contabilizar a alimentação oral. "
                "Quando faltar composição TBCA ou do rótulo, ou conversão de unidade, a adequação fica indisponível; não há estimativa."
            )}


def _chave_alimento_demo(valor):
    texto = unicodedata.normalize("NFKD", str(valor or "").casefold())
    return "".join(ch for ch in texto if not unicodedata.combining(ch) and ch.isalnum())


def criar_fichas_modelo_almoco(db_path):
    """Cria fichas demonstrativas usando somente a TBCA; o produto do Almox é opcional.

    As quantidades são exemplos editáveis por porção, para homologação da rotina. Não são
    prescrição nem ficha oficial do hospital. Quando houver um único produto real já
    sincronizado com o mesmo código TBCA, a ficha também recebe esse vínculo; caso contrário,
    a composição nutricional continua disponível pela TBCA e custo/estoque ficam pendentes.
    Cada versão de paciente omite sal; a versão de funcionário/acompanhante inclui sal.
    """
    aliases = {
        "arroz": ("arroz tipo 1 cru", "arroz polido cru", "arroz branco cru"),
        "feijao": ("feijao carioca cru", "feijao carioca tipo 1 cru"),
        "frango": ("frango peito sem pele cru", "peito de frango sem pele cru"),
        "abobora": ("abobora cabotia crua", "abobora cabotia"),
        "alface": ("alface crespa crua", "alface lisa crua"),
        "tomate": ("tomate com semente cru", "tomate cru"),
        "cebola": ("cebola crua",),
        "alho": ("alho cru",),
        "oleo": ("oleo de soja", "oleo soja"),
        "sal": ("sal refinado", "sal de cozinha"),
    }
    alimentos = listar_alimentos(db_path, limite=10000)
    por_alias = {}
    for chave, opcoes in aliases.items():
        escolhido = None
        for opcao in opcoes:  # A ordem da lista define a preferência; nomes duplicados continuam ambíguos.
            alvo = _chave_alimento_demo(opcao)
            encontrados = [a for a in alimentos if _chave_alimento_demo(a.get("alimento")) == alvo]
            if len(encontrados) == 1:
                escolhido = encontrados[0]
                break
            if len(encontrados) > 1:
                break
        por_alias[chave] = escolhido
    produtos = listar_produtos_almox(db_path)
    produtos_por_tbca = {}
    for produto in produtos:
        codigo = str(produto.get("tbca_id") or "").strip()
        if codigo:
            produtos_por_tbca.setdefault(codigo, []).append(produto)
    produto_por_tbca = {codigo: itens[0] for codigo, itens in produtos_por_tbca.items() if len(itens) == 1}

    receitas = [
        ("Arroz branco", "Acompanhamento",
         [("arroz", 60), ("alho", 1), ("oleo", 3), ("sal", 0.3)],
         "Lavar o arroz; refogar alho no óleo, acrescentar o arroz e água; cozinhar até ficar macio."),
        ("Feijão carioca", "Acompanhamento",
         [("feijao", 45), ("alho", 1), ("cebola", 5), ("oleo", 2), ("sal", 0.3)],
         "Selecionar e lavar o feijão; cozinhar em água; preparar o refogado e incorporar ao feijão."),
        ("Frango ensopado", "Prato principal",
         [("frango", 100), ("tomate", 20), ("cebola", 10), ("alho", 1), ("oleo", 3), ("sal", 0.3)],
         "Higienizar e porcionar o frango; refogar os temperos; cozinhar até atingir cocção completa."),
        ("Abóbora refogada", "Guarnição",
         [("abobora", 80), ("cebola", 5), ("oleo", 2), ("sal", 0.2)],
         "Higienizar e cortar a abóbora; refogar a cebola e cozinhar até obter textura macia."),
        ("Salada de alface e tomate", "Salada",
         [("alface", 30), ("tomate", 30), ("sal", 0.1)],
         "Higienizar, sanitizar conforme protocolo institucional, escorrer e cortar os vegetais."),
    ]
    existentes = {str(f["nome"]).casefold() for f in listar_fichas_resumo(db_path)}
    criadas, pendencias_tbca, pendencias_almox, ignoradas = [], set(), set(), []
    variantes = (("Paciente — sem sal", "paciente_sem_sal"),
                 ("Funcionário/acompanhante — normal", "funcionario_normal"))
    for nome_base, categoria, itens_base, preparo in receitas:
        for sufixo, publico in variantes:
            nome_ficha = f"{nome_base} ({sufixo})"
            if nome_ficha.casefold() in existentes:
                ignoradas.append(nome_ficha)
                continue
            itens = [(k, qtd) for k, qtd in itens_base if not (k == "sal" and publico == "paciente_sem_sal")]
            ingredientes, faltantes_tbca = [], []
            tem_produto_sem_vinculo = False
            for chave, qtd in itens:
                alimento = por_alias.get(chave)
                if not alimento:
                    faltantes_tbca.append("TBCA: " + chave)
                    continue
                produto = produto_por_tbca.get(str(alimento["id_tbca"]))
                if not produto:
                    # Não criar item ou saldo fictício no Almoxarifado: o vínculo de estoque
                    # só existe quando um produto real já foi sincronizado.
                    pendencias_almox.add(str(alimento["alimento"]))
                    tem_produto_sem_vinculo = True
                ingredientes.append({
                    "nome": alimento["alimento"], "tbca_id": alimento["id_tbca"],
                    "id_produto_mobile": int(produto["id_mobile"]) if produto else None,
                    "unidade": "g",
                    "qtd_per_capita": qtd, "fator_correcao": alimento.get("fc_referencia") or 1,
                    "npu": alimento.get("npu"),
                })
            if faltantes_tbca:
                pendencias_tbca.update(faltantes_tbca)
                continue
            descricao = (
                "MODELO DEMONSTRATIVO PARA HOMOLOGAÇÃO. Quantidades per capita iniciais e modo de preparo "
                "devem ser revisados pela Nutrição conforme padrão do hospital, rendimento, FC, porcionamento "
                "e compras locais. Não utilizar como ficha oficial sem validação."
            )
            if tem_produto_sem_vinculo:
                descricao += (
                    " A composição nutricional foi vinculada diretamente à TBCA. Não foi criado produto "
                    "fictício no Almoxarifado; custo e disponibilidade de estoque permanecem pendentes "
                    "até existir um produto real com o mesmo código TBCA."
                )
            ficha_id = salvar_ficha(db_path, nome_ficha, categoria, 50, ingredientes,
                                    descricao=descricao, publico=publico)
            salvar_conteudo_visual_ficha(
                db_path, ficha_id, modo_preparo=preparo,
                etapas=[preparo, "Conferir rendimento real, peso da porção e custo após a produção."]
            )
            criadas.append(nome_ficha)
            existentes.add(nome_ficha.casefold())
    return {
        "criados": len(criadas),
        "fichas": criadas,
        "ignoradas_existentes": ignoradas,
        "pendencias_vinculo": sorted(pendencias_tbca),
        "pendencias_almoxarifado": sorted(pendencias_almox),
    }



CODIGOS_FICHAS_MODELO_DIETA_ORAL_TBCA = (
    # Seis preparações identificadas na aba "Construção da ficha" do Excel enviado.
    "C0007B", "C0020B", "C0015B", "C0020L", "C0021L", "C0002D",
    "C0018A", "C0030D", "C0001T", "C0165B", "C0018B", "C0010B",
    "C0145H", "C0775B", "C0116A", "C0098F", "C0100B", "C0035B",
    "C0779B", "C0075B", "C0059G", "C0054G", "C0087B", "C0011D",
    "C0053D", "C0062K", "C0044G", "C0038C", "C0007K",
    # Registros compostos da própria TBCA usados apenas nos modelos de outras refeições.
    "C0055L", "C0006C", "C0110G",
)


def criar_fichas_modelo_dieta_oral_tbca(db_path):
    """Cria fichas rastreáveis à planilha TBCA 2024 e a itens homônimos do Almoxarifado.

    As quantidades são usadas somente quando a coluna "Manual / per capita" da
    planilha contém um número. Preparações sem quantidade ou com ingredientes
    ausentes são cadastradas como "revisar" e nunca entram no cálculo automático
    do aporte oral. Modelos extras usam registros preparados da TBCA e porções
    explicitamente hipotéticas, para testar as seis refeições no software.
    """
    receitas = [
        {
            "nome": "DEMONSTRAÇÃO TBCA 2024 — Salada crua de acelga, cenoura e beterraba",
            "categoria": "Salada",
            "publico": "revisar",
            "porcoes": 140,
            "itens": [],
            "pendencias": (
                "A coluna de quantidade per capita não tem valores numéricos para acelga, cenoura, "
                "beterraba, sal e azeite/vinagre. Não preencher por estimativa automática. "
                "A ficha ficará fora do cálculo até que o nutricionista informe as quantidades."
            ),
            "preparo": (
                "Higienizar e sanitizar folhosos e raízes; descascar e ralar cenoura e beterraba; "
                "cortar acelga em tiras finas; preparar o molho e montar pouco antes da distribuição. "
                "Etapas resumidas da planilha enviada; confirmar tempos, sanitizante e temperatura segundo o POP vigente."
            ),
        },
        {
            "nome": "DEMONSTRAÇÃO TBCA 2024 — Arroz branco com cenoura e feijão carioca com charque",
            "categoria": "Acompanhamento",
            "publico": "revisar",
            "porcoes": 140,
            "itens": [
                ("C0018A", 50.0, 1.00, 0.6, None),
                ("C0020B", 17.8571428571, 1.18, 0.6, None),
                ("C0001T", 50.0, 1.09, 0.6, None),
                ("C0165B", 14.2857142857, 1.35, 0.6, None),
                ("C0018B", 3.5714285714, 1.08, 0.6, "FC 1,08 copiado da coluna de referência; o valor isolado da planilha está ausente."),
                ("C0010B", 1.7857142857, 1.18, 0.6, None),
                ("C0020L", 0.7142857143, 1.00, 0.0, None),
                ("C0145H", 150.0, 1.00, 0.6, None),
                ("C0775B", 1.0714285714, 1.35, 0.6, None),
            ],
            "pendencias": (
                "A planilha não informa quantidade per capita para o óleo de soja. O charque é mencionado "
                "no nome e no modo de preparo, mas não existe linha de ingrediente nem ID TBCA para ele. "
                "Não foi criada quantidade fictícia nem vínculo para charque. O sal está mantido nesta ficha "
                "de revisão, que não é elegível para paciente sem sal."
            ),
            "preparo": (
                "Preparar o arroz com cenoura; cozinhar o feijão com abóbora, cebola, alho e coentro. "
                "A planilha menciona charque, porém omite o ingrediente na lista: completar a ficha antes de homologar."
            ),
        },
        {
            "nome": "DEMONSTRAÇÃO TBCA 2024 — Lasanha de frango",
            "categoria": "Prato principal",
            "publico": "paciente_sem_sal",
            "porcoes": 140,
            "itens": [
                ("C0116A", 24.2857142857, 1.00, 0.6, None),
                ("C0098F", 128.2142857143, 1.00, 0.75,
                 "A planilha informa que não encontrou FC no livro e usa 1,00 no campo isolado; revisar para custo/estoque."),
                ("C0100B", 6.4285714286, 1.00, 0.5,
                 "FC manual igual a 1,00 conforme campo isolado; revisar FC e a origem do produto industrializado."),
                ("C0035B", 42.8571428571, 1.33, 0.5, None),
                ("C0779B", 0.5357142857, 1.00, 0.5, None),
                ("C0075B", 0.5357142857, 1.52, 0.5, None),
                ("C0030D", 0.7142857143, 1.00, 0.0, None),
                ("C0145H", 26.7857142857, 1.00, 0.0, None),
                ("C0018B", 10.35, 1.08, 0.5,
                 "FC 1,08 copiado da coluna de referência; o valor isolado da planilha está ausente."),
                ("C0010B", 1.00, 1.18, 0.5, None),
                ("C0059G", 30.0, 1.00, 0.75, None),
                ("C0054G", 2.4285714286, 1.00, None,
                 "FC/NPU foram definidos como manuais na planilha; FC 1,00 é provisório para não inventar perdas."),
                ("C0145H", 1.4285714286, 1.00, 0.0, None),
            ],
            "pendencias": (
                "Modelo sem sal adicionado: as duas linhas de sal da planilha foram omitidas desta versão para paciente. "
                "As quantidades per capita numéricas foram preservadas. FC/NPU manuais ou ausentes estão anotados "
                "no ingrediente; podem alterar custo, estoque e NPU, mas o cálculo de kcal/proteína usa a composição TBCA."
            ),
            "preparo": (
                "Preparar o molho com tomate, frango, cebola, alho e ervas; montar camadas com massa e muçarela; "
                "usar o mingau de amido de milho indicado na ficha. Não adicionar sal na versão para paciente sem sal. "
                "Conferir rendimento e porcionamento final."
            ),
        },
        {
            "nome": "DEMONSTRAÇÃO TBCA 2024 — Farofa d'água",
            "categoria": "Guarnição",
            "publico": "paciente_sem_sal",
            "porcoes": 140,
            "itens": [
                ("C0087B", 28.5714285714, 1.00, 0.5, None),
                ("C0018B", 2.1428571429, 1.08, 0.5, None),
                ("C0011D", 0.3571428571, 1.00, None,
                 "FC e NPU foram definidos como manuais na planilha; FC 1,00 provisório, revisar perdas."),
                ("C0010B", 0.3047857143, 1.18, 0.5, None),
                ("C0030D", 0.1523571429, 1.00, 0.0, None),
                ("C0775B", 0.3571428571, 1.35, 0.5, None),
                ("C0053D", 1.7857142857, 1.00, 0.0, None),
                ("C0145H", 14.2857142857, 1.00, 0.0, None),
                ("C0021L", 0.1142857143, 1.20, 0.0, None),
            ],
            "pendencias": (
                "Versão demonstrativa sem sal adicionado: a linha de sal refinado da planilha foi omitida. "
                "O FC/NPU da margarina está manual/sem valor válido; FC 1,00 é provisório e deve ser revisado "
                "antes de usar custo ou quantitativo de compra."
            ),
            "preparo": (
                "Refogar cebola e alho na margarina e nos óleos; adicionar a farinha aos poucos, umedecer com água "
                "e vinagre e finalizar com coentro. Não adicionar sal na versão para paciente sem sal."
            ),
        },
        {
            "nome": "DEMONSTRAÇÃO TBCA 2024 — Mousse de limão",
            "categoria": "Sobremesa",
            "publico": "paciente_sem_sal",
            "porcoes": 140,
            "itens": [
                ("C0062K", 14.5714285714, 1.00, None,
                 "Preparação TBCA pronta; o NPU/FC foi definido como manual na planilha."),
                ("C0044G", 54.5, 1.00, 0.75, None),
            ],
            "pendencias": (
                "As quantidades per capita numéricas foram preservadas. O registro TBCA da mistura de mousse "
                "é uma preparação pronta; seus ingredientes internos não estão discriminados na planilha."
            ),
            "preparo": "Preparar a mistura de mousse com leite integral UHT e manter sob refrigeração, seguindo o fabricante.",
        },
        {
            "nome": "DEMONSTRAÇÃO TBCA 2024 — Suco de laranja",
            "categoria": "Suco",
            "publico": "revisar",
            "porcoes": 140,
            "itens": [
                ("C0038C", 60.0, 2.48, 0.0,
                 "FC 2,48 está no campo isolado da planilha; revisar pois é divergente do FC de referência."),
                ("C0007K", 12.0, 1.00, 0.0, None),
            ],
            "pendencias": (
                "A planilha não informa a quantidade de água (linha 'restante'). Esta ficha fica em revisão "
                "e não entra na adequação diária até que o volume de água seja definido."
            ),
            "preparo": "Diluir o suco de laranja em água e açúcar conforme ficha original; a quantidade de água está pendente.",
        },
        {
            "nome": "DEMONSTRAÇÃO TBCA 2024 — Desjejum: lanche brasileiro com leite e pão francês",
            "categoria": "Desjejum",
            "publico": "paciente_sem_sal",
            "porcoes": 140,
            "itens": [("C0055L", 100.0, 1.00, None,
                       "Registro composto TBCA pronto; 100 g é porção hipotética de teste, não está na planilha de fichas.")],
            "pendencias": "Modelo complementar, não presente como ficha na planilha enviada. Porção de 100 g apenas para homologação do cálculo.",
            "preparo": "Servir a preparação composta da TBCA na porção definida para o teste. Confirmar porcionamento local antes do uso.",
        },
        {
            "nome": "DEMONSTRAÇÃO TBCA 2024 — Colação: banana",
            "categoria": "Colação",
            "publico": "paciente_sem_sal",
            "porcoes": 140,
            "itens": [("C0006C", 80.0, 1.00, 0.5,
                       "Porção de 80 g adotada como hipótese de teste; revisar FC e porção real.")],
            "pendencias": "Modelo complementar, não presente como ficha na planilha enviada. Porção de 80 g é uma hipótese de teste.",
            "preparo": "Higienizar e servir banana in natura na porção de teste.",
        },
        {
            "nome": "DEMONSTRAÇÃO TBCA 2024 — Lanche: iogurte natural com aveia",
            "categoria": "Lanche",
            "publico": "paciente_sem_sal",
            "porcoes": 140,
            "itens": [("C0110G", 100.0, 1.00, None,
                       "Registro composto TBCA pronto; 100 g é porção hipotética de teste, não está na planilha de fichas.")],
            "pendencias": "Modelo complementar, não presente como ficha na planilha enviada. Porção de 100 g é uma hipótese de teste.",
            "preparo": "Servir a preparação composta da TBCA na porção de teste. Confirmar porcionamento local antes do uso.",
        },
        {
            "nome": "DEMONSTRAÇÃO TBCA 2024 — Ceia: leite integral UHT",
            "categoria": "Ceia",
            "publico": "paciente_sem_sal",
            "porcoes": 140,
            "itens": [("C0044G", 200.0, 1.00, 0.75,
                       "Porção de 200 g adotada como hipótese de teste; confirmar porcionamento local.")],
            "pendencias": "Modelo complementar, não presente como ficha na planilha enviada. Porção de 200 g é uma hipótese de teste.",
            "preparo": "Servir leite integral UHT na porção individual definida para a demonstração.",
        },
    ]

    # O jantar reutiliza fichas completas do almoço somente para exercitar o fluxo
    # por refeição; a planilha original não fornece uma ficha separada de jantar.
    jantar_lasanha = dict(receitas[2])
    jantar_lasanha["nome"] = "DEMONSTRAÇÃO TBCA 2024 — Jantar: lasanha de frango (modelo repetido)"
    jantar_lasanha["descricao_extra"] = (
        "Repetição hipotética da ficha de lasanha do almoço para teste do fluxo jantar; "
        "a planilha enviada não contém uma ficha separada de jantar."
    )
    jantar_farofa = dict(receitas[3])
    jantar_farofa["nome"] = "DEMONSTRAÇÃO TBCA 2024 — Jantar: farofa d'água (modelo repetido)"
    jantar_farofa["descricao_extra"] = (
        "Repetição hipotética da ficha de farofa do almoço para teste do fluxo jantar; "
        "a planilha enviada não contém uma ficha separada de jantar."
    )
    receitas.extend((jantar_lasanha, jantar_farofa))

    codigos = sorted(CODIGOS_FICHAS_MODELO_DIETA_ORAL_TBCA)
    codigos_das_receitas = {
        item[0] for receita in receitas for item in receita["itens"]
    }
    if not codigos_das_receitas.issubset(set(codigos)):
        raise RuntimeError("A lista de códigos TBCA da demonstração diverge das fichas técnicas.")

    alimentos = {}
    produtos = {}
    pendencias_vinculo = []
    produtos_almox = listar_produtos_almox(db_path)
    for codigo in codigos:
        encontrados = [
            x for x in listar_alimentos(db_path, codigo, limite=5)
            if str(x.get("id_tbca")) == codigo
        ]
        if len(encontrados) != 1:
            pendencias_vinculo.append("TBCA: " + codigo)
        else:
            alimentos[codigo] = encontrados[0]
        candidatos = [
            x for x in produtos_almox
            if str(x.get("tbca_id") or "") == codigo
            and str(x.get("nome") or "").startswith("DEMONSTRAÇÃO — ")
        ]
        if len(candidatos) != 1:
            pendencias_vinculo.append("Almoxarifado demo: " + codigo)
        else:
            produtos[codigo] = candidatos[0]
    if pendencias_vinculo:
        return {
            "criados": 0, "fichas": [], "ignoradas_existentes": [],
            "pendencias_vinculo": sorted(set(pendencias_vinculo)),
            "pendencias_revisao": [],
        }

    existentes = {str(f["nome"]).casefold(): f for f in listar_fichas_resumo(db_path)}
    criadas, ignoradas, resultado_fichas, pendencias_revisao = [], [], [], []
    for receita in receitas:
        nome = receita["nome"]
        existente = existentes.get(nome.casefold())
        if existente:
            ficha_id = int(existente["id_ficha"])
            ignoradas.append(nome)
        else:
            ingredientes = []
            for codigo, quantidade, fc, npu, observacao in receita["itens"]:
                alimento = alimentos[codigo]
                produto = produtos[codigo]
                ingredientes.append({
                    "nome": alimento["alimento"],
                    "tbca_id": codigo,
                    "id_produto_mobile": int(produto["id_mobile"]),
                    "unidade": "g",
                    "qtd_per_capita": quantidade,
                    "fator_correcao": fc,
                    "npu": npu if npu is not None else _numero(alimento.get("npu")),
                    "medida_caseira": alimento.get("medida_caseira"),
                    "densidade_g_ml": None,
                    "observacao": observacao,
                })
            descricao_partes = [
                "Modelo demonstrativo baseado na planilha TBCA 2024 enviada pelo usuário. "
                "Os nutrientes são recalculados pelo NutriLab a partir dos códigos TBCA vinculados.",
                receita.get("pendencias") or "",
                receita.get("descricao_extra") or "",
            ]
            descricao = " ".join(x for x in descricao_partes if x)
            ficha_id = salvar_ficha(
                db_path, nome, receita["categoria"], receita["porcoes"], ingredientes,
                descricao=descricao, publico=receita["publico"],
            )
            salvar_conteudo_visual_ficha(
                db_path, ficha_id, modo_preparo=receita["preparo"],
                etapas=[
                    receita["preparo"],
                    "Conferir rendimento, peso final da porção e fatores de correção.",
                    "Revisar os vínculos entre o produto do Almoxarifado e o código TBCA antes da homologação.",
                ],
            )
            criadas.append(nome)
        ficha_persistida = obter_ficha(db_path, ficha_id)
        resumo = {
            "id_ficha": ficha_id,
            "nome": nome,
            "categoria": ficha_persistida.get("categoria") or receita["categoria"],
            "publico": ficha_persistida.get("publico") or receita["publico"],
            "itens": len(ficha_persistida.get("ingredientes") or []),
        }
        resultado_fichas.append(resumo)
        if resumo["publico"] == "revisar":
            pendencias_revisao.append(f"{nome}: {receita.get('pendencias') or 'conferir ficha'}")
    return {
        "criados": len(criadas),
        "fichas": resultado_fichas,
        "ignoradas_existentes": ignoradas,
        "pendencias_vinculo": [],
        "pendencias_revisao": pendencias_revisao,
    }


def criar_cardapio_modelo_dieta_oral_tbca(db_path, data):
    """Cria cardápio de homologação nas seis refeições com porções assumidas declaradas."""
    resultado = criar_fichas_modelo_dieta_oral_tbca(db_path)
    if resultado["pendencias_vinculo"]:
        return {**resultado, "cardapio_salvo": False, "data": str(data)}
    por_nome = {x["nome"]: x for x in resultado["fichas"]}
    nomes = {
        "desjejum": "DEMONSTRAÇÃO TBCA 2024 — Desjejum: lanche brasileiro com leite e pão francês",
        "colacao": "DEMONSTRAÇÃO TBCA 2024 — Colação: banana",
        "lasanha": "DEMONSTRAÇÃO TBCA 2024 — Lasanha de frango",
        "farofa": "DEMONSTRAÇÃO TBCA 2024 — Farofa d'água",
        "mousse": "DEMONSTRAÇÃO TBCA 2024 — Mousse de limão",
        "lanche": "DEMONSTRAÇÃO TBCA 2024 — Lanche: iogurte natural com aveia",
        "jantar_lasanha": "DEMONSTRAÇÃO TBCA 2024 — Jantar: lasanha de frango (modelo repetido)",
        "jantar_farofa": "DEMONSTRAÇÃO TBCA 2024 — Jantar: farofa d'água (modelo repetido)",
        "ceia": "DEMONSTRAÇÃO TBCA 2024 — Ceia: leite integral UHT",
    }
    porcoes_por_refeicao = {
        "desjejum": [("desjejum", "geral")],
        "colacao": [("colacao", "geral")],
        "almoco": [("lasanha", "prato_principal"), ("farofa", "acompanhamento"),
                   ("mousse", "sobremesa")],
        "lanche": [("lanche", "geral")],
        "jantar": [("jantar_lasanha", "prato_principal"), ("jantar_farofa", "acompanhamento")],
        "ceia": [("ceia", "geral")],
    }
    preparacoes_total = 0
    for refeicao, itens in porcoes_por_refeicao.items():
        preparacoes = []
        for chave, categoria in itens:
            resumo = por_nome[nomes[chave]]
            if resumo["publico"] != "paciente_sem_sal":
                raise ValueError(
                    f"A preparação {resumo['nome']} está classificada como revisão e não pode entrar no cardápio de pacientes."
                )
            preparacoes.append({
                "nome": resumo["nome"],
                "id_ficha": int(resumo["id_ficha"]),
                "categoria": categoria,
                "porcoes_previstas": 1,
            })
        preparacoes_total += salvar_preparacoes_dia(db_path, data, refeicao, preparacoes)
    return {
        **resultado,
        "cardapio_salvo": True,
        "data": _data_iso(data),
        "preparacoes": preparacoes_total,
        "refeicoes": list(porcoes_por_refeicao),
        "premissas": [
            "Desjejum, colação, lanche e ceia usam registros preparados/frutas da TBCA com porções de demonstração editáveis.",
            "O jantar repete lasanha e farofa do almoço apenas para testar o fluxo; a planilha original não traz ficha própria de jantar.",
            "Salada, acompanhamento com charque e suco ficam fora do cardápio até resolver quantidades/ingredientes ausentes.",
        ],
    }


# --------------------------------------------------------- consumo observado
_REFEICOES_CONSUMO = {"desjejum", "colacao", "almoco", "lanche", "jantar", "ceia"}
_CATEGORIAS_REFEICOES_PRINCIPAIS = {"salada", "entrada", "prato_principal", "acompanhamento", "sobremesa", "suco_fruta"}
_CATEGORIAS_REFEICOES_MENORES = {"geral"}
_CATEGORIAS_POR_REFEICAO = {
    "almoco": _CATEGORIAS_REFEICOES_PRINCIPAIS, "jantar": _CATEGORIAS_REFEICOES_PRINCIPAIS,
    "desjejum": _CATEGORIAS_REFEICOES_MENORES, "colacao": _CATEGORIAS_REFEICOES_MENORES,
    "lanche": _CATEGORIAS_REFEICOES_MENORES, "ceia": _CATEGORIAS_REFEICOES_MENORES,
}
_TIPOS_ALOCACAO = {"preparacao", "uso_geral", "perda"}


def _data_iso(valor, campo="data"):
    from datetime import datetime
    texto = str(valor or "").strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(texto[:10], formato).date().isoformat()
        except (TypeError, ValueError):
            continue
    raise ValueError("Informe %s no formato DD/MM/AAAA." % campo)


def _normalizar_categoria_refeicao(refeicao, categoria):
    """Valida a categoria de apresentação permitida para o tipo de refeição."""
    if categoria in (None, ""):
        return None  # compatibilidade com cardápios antigos ainda sem classificação
    categoria = str(categoria).strip().lower().replace(" ", "_").replace("/", "_")
    aliases = {"saladas": "salada", "acompanhamentos": "acompanhamento", "sobremesas": "sobremesa",
               "suco": "suco_fruta", "fruta": "suco_fruta", "sucos_frutas": "suco_fruta"}
    categoria = aliases.get(categoria, categoria)
    if categoria not in _CATEGORIAS_POR_REFEICAO[refeicao]:
        raise ValueError("Categoria não permitida para esta refeição.")
    return categoria


def salvar_preparacoes_dia(db_path, data, refeicao, preparacoes):
    """Registra o cardápio esperado sem exigir que as fichas técnicas já estejam prontas."""
    data = _data_iso(data)
    refeicao = str(refeicao or "").strip().lower()
    if refeicao not in _REFEICOES_CONSUMO:
        raise ValueError("Selecione uma refeição válida.")
    if not isinstance(preparacoes, (list, tuple)):
        raise ValueError("A lista de preparações precisa ser informada.")

    preparados, vistos = [], set()
    for item in preparacoes:
        if isinstance(item, str):
            item = {"nome": item}
        nome = str(item.get("nome") or "").strip()
        chave = nome.casefold()
        if not nome or chave in vistos:
            continue
        vistos.add(chave)
        porcoes = _numero(item.get("porcoes_previstas"))
        if porcoes is not None and porcoes <= 0:
            raise ValueError("As porções previstas precisam ser maiores que zero.")
        categoria = _normalizar_categoria_refeicao(refeicao, item.get("categoria"))
        ficha_id = item.get("id_ficha")
        if ficha_id not in (None, ""):
            ficha_id = int(ficha_id)
        else:
            ficha_id = None
        preparados.append((nome, porcoes, ficha_id, categoria))

    agora = _agora()
    with _conexao(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if any(x[2] is not None and not conn.execute(
                f"SELECT 1 FROM {TABELA_FICHAS} WHERE id_ficha=? AND ativa=1", (x[2],)
            ).fetchone() for x in preparados):
                raise ValueError("Uma das fichas vinculadas não existe ou está inativa.")
            conn.execute(
                "UPDATE GA_Preparacoes_Dia SET ativa=0, atualizado_em=? WHERE data=? AND refeicao=?",
                (agora, data, refeicao)
            )
            for nome, porcoes, ficha_id, categoria in preparados:
                conn.execute("""INSERT INTO GA_Preparacoes_Dia
                    (data,refeicao,nome,categoria,porcoes_previstas,id_ficha,ativa,criado_em,atualizado_em)
                    VALUES(?,?,?,?,?,?,1,?,?)
                    ON CONFLICT(data,refeicao,nome) DO UPDATE SET
                    categoria=excluded.categoria,porcoes_previstas=excluded.porcoes_previstas,
                    id_ficha=excluded.id_ficha,ativa=1,atualizado_em=excluded.atualizado_em""",
                    (data, refeicao, nome, categoria, porcoes, ficha_id, agora, agora))
        except Exception:
            conn.rollback()
            raise
    return len(preparados)


@perf_monitor.medir_funcao()
def listar_preparacoes_dia(db_path, data, refeicao=None):
    data = _data_iso(data)
    sql = f"""SELECT p.*,f.nome AS nome_ficha
        FROM GA_Preparacoes_Dia p LEFT JOIN {TABELA_FICHAS} f ON f.id_ficha=p.id_ficha
        WHERE p.data=? AND p.ativa=1"""
    args = [data]
    if refeicao:
        refeicao = str(refeicao).strip().lower()
        if refeicao not in _REFEICOES_CONSUMO:
            raise ValueError("Selecione uma refeição válida.")
        sql += " AND p.refeicao=?"
        args.append(refeicao)
    sql += """ ORDER BY CASE p.refeicao WHEN 'desjejum' THEN 1 WHEN 'colacao' THEN 2
        WHEN 'almoco' THEN 3 WHEN 'lanche' THEN 4 WHEN 'jantar' THEN 5 ELSE 6 END,
        p.nome COLLATE NOCASE"""
    with _conexao(db_path) as conn:
        return [dict(r) for r in conn.execute(sql, args)]




@perf_monitor.medir_funcao()
def calcular_necessidades_cardapio(db_path, data):
    """Consolida insumos brutos para o cardápio, escalando fichas por porções planejadas.

    A quantidade de cada ingrediente na ficha é per capita (uma porção). O rendimento
    cadastrado na ficha representa quantas porções a receita-base produz; o fator de
    escala converte esse rendimento para as porções planejadas no cardápio. O FC já é
    aplicado em qtd_bruta_base. Este cálculo não baixa estoque nem registra consumo.
    """
    data = _data_iso(data)
    preparacoes_dia = listar_preparacoes_dia(db_path, data)
    agregados = {}
    pendencias = []
    preparacoes = []
    preparacoes_validas = 0

    for preparo in preparacoes_dia:
        item_preparo = {
            "id_preparacao_dia": preparo.get("id_preparacao_dia"),
            "refeicao": preparo.get("refeicao"),
            "nome": preparo.get("nome"),
            "nome_ficha": preparo.get("nome_ficha"),
            "id_ficha": preparo.get("id_ficha"),
            "porcoes_previstas": preparo.get("porcoes_previstas"),
            "situacao": "Calculado",
        }
        ficha_id = preparo.get("id_ficha")
        porcoes = _numero(preparo.get("porcoes_previstas"))
        if not ficha_id:
            item_preparo["situacao"] = "Sem ficha técnica"
            pendencias.append(f"{preparo.get('nome')}: vincule uma ficha técnica")
            preparacoes.append(item_preparo)
            continue
        if porcoes is None or porcoes <= 0:
            item_preparo["situacao"] = "Porções não informadas"
            pendencias.append(f"{preparo.get('nome')}: informe as porções previstas")
            preparacoes.append(item_preparo)
            continue

        try:
            calculo = calcular_ficha(db_path, int(ficha_id))
            rendimento = float(calculo.get("porcoes") or 0)
            if rendimento <= 0:
                raise ValueError("A ficha técnica não possui rendimento válido.")
            escala = float(porcoes) / rendimento
            for linha in calculo.get("linhas") or []:
                unidade_original = str(linha.get("unidade") or "").strip().lower()
                unidade_base = (
                    "g" if unidade_original in {"g", "kg", "mg"} else
                    "ml" if unidade_original in {"ml", "l"} else "un"
                )
                id_produto = linha.get("id_produto_mobile")
                nome_ingrediente = str(
                    linha.get("nome_produto") or linha.get("nome") or "Ingrediente sem nome"
                ).strip()
                chave = (
                    ("produto", int(id_produto), unidade_base)
                    if id_produto is not None else
                    ("sem-vinculo", nome_ingrediente.casefold(), unidade_base)
                )
                quantidade = float(linha.get("qtd_bruta_base") or 0) * escala
                custo_linha = linha.get("custo_total")
                custo_escalado = float(custo_linha) * escala if custo_linha is not None else None
                item = agregados.setdefault(chave, {
                    "id_produto_mobile": id_produto,
                    "nome": nome_ingrediente,
                    "unidade_base": unidade_base,
                    "qtd_necessaria": 0.0,
                    "estoque_disponivel_base": linha.get("estoque_disponivel_base"),
                    "custo_estimado": 0.0,
                    "custo_completo": True,
                    "origens": set(),
                    "preparacoes": set(),
                    "sem_vinculo_almox": id_produto is None,
                })
                item["qtd_necessaria"] += quantidade
                if item["estoque_disponivel_base"] is None and linha.get("estoque_disponivel_base") is not None:
                    item["estoque_disponivel_base"] = linha.get("estoque_disponivel_base")
                if custo_escalado is None:
                    item["custo_completo"] = False
                else:
                    item["custo_estimado"] += custo_escalado
                if linha.get("origem_composicao"):
                    item["origens"].add(str(linha["origem_composicao"]))
                item["preparacoes"].add(str(preparo.get("nome") or ""))
            item_preparo["situacao"] = "Calculado"
            item_preparo["rendimento_ficha"] = rendimento
            item_preparo["fator_escala"] = escala
            preparacoes_validas += 1
        except Exception as exc:
            item_preparo["situacao"] = "Erro no cálculo"
            pendencias.append(f"{preparo.get('nome')}: {exc}")
        preparacoes.append(item_preparo)

    itens = []
    for item in sorted(agregados.values(), key=lambda x: x["nome"].casefold()):
        item["origens"] = sorted(item["origens"])
        item["preparacoes"] = sorted(x for x in item["preparacoes"] if x)
        deficit = None
        if item["estoque_disponivel_base"] is not None:
            deficit = max(0.0, item["qtd_necessaria"] - float(item["estoque_disponivel_base"]))
        item["deficit_previsto"] = deficit
        if not item["custo_completo"]:
            item["custo_estimado"] = None
        itens.append(item)

    return {
        "data": data,
        "preparacoes": preparacoes,
        "itens": itens,
        "pendencias": pendencias,
        "preparacoes_validas": preparacoes_validas,
    }


def salvar_registro_producao(db_path, id_preparacao_dia, data, refeicao, porcoes_planejadas,
                             porcoes_produzidas=None, porcoes_faltantes=0, faltou_preparacao=False,
                             peso_por_porcao_g=None, cubas=None, observacao="", usuario=""):
    """Registra resultado real da preparação e perdas/sobras por cuba, sem alterar estoque."""
    data = _data_iso(data)
    refeicao = str(refeicao or "").strip().lower()
    if refeicao not in _REFEICOES_CONSUMO:
        raise ValueError("Selecione uma refeição válida.")
    planejadas = _numero(porcoes_planejadas)
    produzidas = _numero(porcoes_produzidas) if porcoes_produzidas not in (None, "") else None
    faltantes = _numero(porcoes_faltantes)
    peso_porcao = _numero(peso_por_porcao_g) if peso_por_porcao_g not in (None, "") else None
    if planejadas is None or planejadas < 0 or (produzidas is not None and produzidas < 0):
        raise ValueError("Porções planejadas e produzidas não podem ser negativas.")
    if faltantes is None or faltantes < 0:
        raise ValueError("Porções faltantes não podem ser negativas.")
    if peso_porcao is not None and peso_porcao <= 0:
        raise ValueError("O peso por porção deve ser maior que zero.")
    itens = []
    for ordem, cuba in enumerate(cubas or [], 1):
        identificacao = str(cuba.get("identificacao") or "").strip()
        desperdicio = _numero(cuba.get("peso_desperdicio_kg", 0))
        sobra = _numero(cuba.get("peso_sobra_kg", 0))
        if not identificacao or desperdicio is None or sobra is None or desperdicio < 0 or sobra < 0:
            raise ValueError("Cada cuba precisa de identificação e pesos válidos, iguais ou maiores que zero.")
        itens.append((identificacao, desperdicio, sobra, str(cuba.get("observacao") or ""), ordem))
    agora = _agora()
    with _conexao(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        prep = conn.execute(
            "SELECT p.*, f.nome AS nome_ficha FROM GA_Preparacoes_Dia p "
            "LEFT JOIN GA_Fichas f ON f.id_ficha=p.id_ficha "
            "WHERE p.id_preparacao_dia=? AND p.data=? AND p.refeicao=? AND p.ativa=1",
            (int(id_preparacao_dia), data, refeicao)
        ).fetchone()
        if not prep:
            raise ValueError("Preparação não encontrada no menu ativo dessa data e refeição.")
        nome = prep["nome_ficha"] or prep["nome"]
        existente = conn.execute(
            "SELECT id_registro FROM GA_Producao_Preparacao WHERE id_preparacao_dia=? AND data=?",
            (int(id_preparacao_dia), data)
        ).fetchone()
        if existente:
            rid = existente["id_registro"]
            conn.execute("""UPDATE GA_Producao_Preparacao SET refeicao=?,id_ficha=?,nome_preparacao_snapshot=?,categoria_snapshot=?,
                porcoes_planejadas=?,porcoes_produzidas=?,porcoes_faltantes=?,faltou_preparacao=?,
                peso_por_porcao_g=?,observacao=?,usuario=?,atualizado_em=? WHERE id_registro=?""",
                (refeicao, prep["id_ficha"], nome, prep["categoria"], planejadas, produzidas, faltantes,
                 int(bool(faltou_preparacao)), peso_porcao, str(observacao or ""), str(usuario or ""), agora, rid))
            conn.execute("DELETE FROM GA_Producao_Cubas WHERE id_registro=?", (rid,))
        else:
            cur = conn.execute("""INSERT INTO GA_Producao_Preparacao(
                id_preparacao_dia,data,refeicao,id_ficha,nome_preparacao_snapshot,categoria_snapshot,porcoes_planejadas,
                porcoes_produzidas,porcoes_faltantes,faltou_preparacao,peso_por_porcao_g,observacao,usuario,
                criado_em,atualizado_em) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (int(id_preparacao_dia), data, refeicao, prep["id_ficha"], nome, prep["categoria"], planejadas, produzidas,
                 faltantes, int(bool(faltou_preparacao)), peso_porcao, str(observacao or ""),
                 str(usuario or ""), agora, agora))
            rid = cur.lastrowid
        conn.executemany("""INSERT INTO GA_Producao_Cubas(
            id_registro,identificacao,peso_desperdicio_kg,peso_sobra_kg,observacao,ordem)
            VALUES(?,?,?,?,?,?)""", [(rid, *item) for item in itens])
    return obter_registro_producao(db_path, rid)


def obter_registro_producao(db_path, id_registro):
    with _conexao(db_path) as conn:
        row = conn.execute("SELECT * FROM GA_Producao_Preparacao WHERE id_registro=?",
                           (int(id_registro),)).fetchone()
        if not row:
            return None
        cubas = conn.execute("SELECT * FROM GA_Producao_Cubas WHERE id_registro=? ORDER BY ordem,id_cuba",
                             (int(id_registro),)).fetchall()
        return {**dict(row), "cubas": [dict(c) for c in cubas]}


def listar_registros_producao(db_path, inicio, fim, id_ficha=None):
    inicio, fim = _data_iso(inicio, "data inicial"), _data_iso(fim, "data final")
    if fim < inicio:
        raise ValueError("A data final deve ser igual ou posterior à inicial.")
    sql = "SELECT * FROM GA_Producao_Preparacao WHERE data BETWEEN ? AND ?"
    args = [inicio, fim]
    if id_ficha is not None:
        sql += " AND id_ficha=?"
        args.append(int(id_ficha))
    sql += " ORDER BY data,refeicao,nome_preparacao_snapshot"
    with _conexao(db_path) as conn:
        return [dict(r) for r in conn.execute(sql, args)]



def _colunas_mobile_movimentos(conn):
    return {r[1] for r in conn.execute("PRAGMA table_info(Mobile_Movimentos)")}


@perf_monitor.medir_funcao()
def listar_movimentos_cozinha(db_path, inicio, fim):
    """Lista retiradas Almoxarifado → Cozinha e devoluções Cozinha → Almoxarifado, sem duplicar Cozinha → Copa."""
    inicio, fim = _data_iso(inicio, "data inicial"), _data_iso(fim, "data final")
    if fim < inicio:
        raise ValueError("A data final deve ser igual ou posterior à inicial.")
    with _conexao(db_path) as conn:
        existe = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Mobile_Movimentos'"
        ).fetchone()
        if not existe:
            return []
        cols = _colunas_mobile_movimentos(conn)
        id_item = "m.id_item_mobile" if "id_item_mobile" in cols else "NULL"
        preco_mov = "m.valor_unitario_snapshot" if "valor_unitario_snapshot" in cols else "NULL"
        custo_mov = "m.custo_snapshot" if "custo_snapshot" in cols else "NULL"
        por_usuario = "m.por_usuario" if "por_usuario" in cols else "NULL"
        observacao = "m.observacao" if "observacao" in cols else "NULL"
        rows = conn.execute(f"""SELECT m.data,m.id_mobile,m.hora,m.origem,m.destino,m.item,m.unidade,
                    {observacao} AS observacao,
                    CASE WHEN lower(m.origem)='cozinha' AND lower(m.destino)='almox' THEN -m.qtd ELSE m.qtd END AS qtd,
                    m.divergente,{id_item} AS id_item_mobile,{por_usuario} AS por_usuario,
                    COALESCE({preco_mov},p.preco_unitario) AS preco_unitario_snapshot,
                    CASE WHEN {preco_mov} IS NOT NULL THEN 'historico'
                         WHEN p.preco_unitario IS NOT NULL THEN 'atual_estimado' ELSE 'pendente' END AS origem_preco,
                    CASE WHEN lower(m.origem)='cozinha' AND lower(m.destino)='almox'
                         THEN -COALESCE({custo_mov},m.qtd*COALESCE({preco_mov},p.preco_unitario))
                         ELSE COALESCE({custo_mov},m.qtd*COALESCE({preco_mov},p.preco_unitario)) END AS custo_retirada,
                    COALESCE((SELECT SUM(a.quantidade) FROM GA_Consumo_Alocacoes a
                      WHERE a.data_movimento=m.data AND a.id_movimento_mobile=m.id_mobile AND a.ativa=1),0) AS qtd_alocada,
                    COALESCE((SELECT SUM(a.quantidade) FROM GA_Consumo_Alocacoes a
                      WHERE a.data_movimento=m.data AND a.id_movimento_mobile=m.id_mobile AND a.ativa=1
                        AND a.tipo_destino='preparacao'),0) AS qtd_alocada_preparacao,
                    COALESCE((SELECT SUM(a.custo_snapshot) FROM GA_Consumo_Alocacoes a
                      WHERE a.data_movimento=m.data AND a.id_movimento_mobile=m.id_mobile AND a.ativa=1),0) AS custo_alocado,
                    COALESCE((SELECT SUM(CASE WHEN a.custo_snapshot IS NULL THEN 1 ELSE 0 END)
                      FROM GA_Consumo_Alocacoes a
                      WHERE a.data_movimento=m.data AND a.id_movimento_mobile=m.id_mobile AND a.ativa=1),0)
                      AS custos_alocados_faltantes
                FROM Mobile_Movimentos m
                LEFT JOIN {TABELA_PRODUTOS} p ON
                    (p.id_mobile={id_item}) OR ({id_item} IS NULL AND lower(p.nome)=lower(m.item)
                    AND lower(COALESCE(p.unidade_estoque,''))=lower(COALESCE(m.unidade,'')))
                WHERE m.data BETWEEN ? AND ? AND (
                    (lower(m.origem)='almox' AND lower(m.destino)='cozinha') OR
                    (lower(m.origem)='cozinha' AND lower(m.destino)='almox'))
                ORDER BY m.data DESC,m.hora DESC,m.id_mobile DESC""", (inicio, fim)).fetchall()
        resultado = []
        for row in rows:
            item = dict(row)
            item["qtd_disponivel_para_alocar"] = max(
                0.0, float(item["qtd"] or 0) - float(item["qtd_alocada"] or 0)
            )
            item["qtd_devolvida"] = 0.0
            item["qtd_devolvida_alocada"] = 0.0
            item["qtd_devolvida_preparacao"] = 0.0
            item["devolucao_sobre_alocada"] = 0.0
            item["custo_retirada"] = (
                float(item["custo_retirada"]) if item["custo_retirada"] is not None else None
            )
            item["custo_alocado"] = (
                None if item["custos_alocados_faltantes"] else float(item["custo_alocado"])
            )
            resultado.append(item)

        # A devolução consome primeiro o saldo ainda não destinado da retirada anterior.
        # Assim, 20 g devolvidos de uma retirada de 100 g deixam só 80 g disponíveis
        # para a preparação original; uma nova retirada poderá ser destinada à refeição seguinte.
        anteriores_por_item = {}
        cronologico = sorted(resultado, key=lambda x: (x["data"], x["hora"], int(x["id_mobile"])))
        for movimento in cronologico:
            chave_item = (movimento.get("id_item_mobile"), movimento["item"], movimento["unidade"])
            quantidade = float(movimento["qtd"] or 0)
            if quantidade > 0:
                anteriores_por_item.setdefault(chave_item, []).append(movimento)
            elif quantidade < 0:
                restante = abs(quantidade)
                for retirada in reversed(anteriores_por_item.get(chave_item, [])):
                    disponivel = float(retirada["qtd_disponivel_para_alocar"] or 0)
                    aplicado = min(restante, disponivel)
                    if aplicado > 0:
                        retirada["qtd_disponivel_para_alocar"] = max(0.0, disponivel - aplicado)
                        retirada["qtd_devolvida"] += aplicado
                        restante -= aplicado
                    if restante > 1e-8:
                        alocado = max(0.0, float(retirada["qtd_alocada"] or 0) - float(retirada["qtd_devolvida_alocada"] or 0))
                        aplicado_alocado = min(restante, alocado)
                        if aplicado_alocado > 0:
                            retirada["qtd_devolvida_alocada"] += aplicado_alocado
                            alocado_prep = max(0.0, float(retirada.get("qtd_alocada_preparacao") or 0)
                                               - float(retirada.get("qtd_devolvida_preparacao") or 0))
                            retirada["qtd_devolvida_preparacao"] += min(aplicado_alocado, alocado_prep)
                            restante -= aplicado_alocado
                    if restante <= 1e-8:
                        break
                movimento["devolucao_sobre_alocada"] = restante
        return resultado


def salvar_alocacoes_retirada(db_path, data, id_movimento_mobile, alocacoes, usuario=None):
    """Distribui a retirada por preparação, uso geral ou perda; revisões anteriores ficam no histórico."""
    data = _data_iso(data, "data do movimento")
    if not isinstance(alocacoes, (list, tuple)):
        raise ValueError("Informe as destinações da retirada.")
    movimentos_periodo = listar_movimentos_cozinha(db_path, "0001-01-01", "9999-12-31")
    referencia = next((x for x in movimentos_periodo
                       if x["data"] == data and int(x["id_mobile"]) == int(id_movimento_mobile)), None)
    limite_liquido = None
    if referencia is not None:
        limite_liquido = max(0.0, float(referencia["qtd"] or 0)
                             - float(referencia.get("qtd_devolvida") or 0)
                             - float(referencia.get("qtd_devolvida_alocada") or 0))
    with _conexao(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Mobile_Movimentos'"
            ).fetchone():
                raise ValueError("O histórico mobile ainda não foi importado.")
            cols = _colunas_mobile_movimentos(conn)
            mov = conn.execute(
                "SELECT * FROM Mobile_Movimentos WHERE data=? AND id_mobile=?",
                (data, int(id_movimento_mobile))
            ).fetchone()
            if not mov:
                raise ValueError("Retirada mobile não encontrada.")
            if str(mov["origem"]).lower() != "almox" or str(mov["destino"]).lower() != "cozinha":
                raise ValueError("Somente retiradas do almoxarifado para a cozinha podem ser distribuídas aqui.")

            qtd_mov = float(mov["qtd"] or 0)
            id_item = mov["id_item_mobile"] if "id_item_mobile" in cols else None
            preco = mov["valor_unitario_snapshot"] if "valor_unitario_snapshot" in cols else None
            origem_preco = "historico" if preco is not None else None
            if preco is None and id_item is not None:
                produto = conn.execute(
                    f"SELECT preco_unitario FROM {TABELA_PRODUTOS} WHERE id_mobile=?", (id_item,)
                ).fetchone()
                preco = produto["preco_unitario"] if produto else None
                if preco is not None:
                    origem_preco = "atual_estimado"
            if preco is None:
                produto = conn.execute(
                    f"SELECT preco_unitario FROM {TABELA_PRODUTOS} WHERE lower(nome)=lower(?) "
                    "AND lower(COALESCE(unidade_estoque,''))=lower(COALESCE(?,''))",
                    (mov["item"], mov["unidade"])
                ).fetchone()
                preco = produto["preco_unitario"] if produto else None
                if preco is not None:
                    origem_preco = "atual_estimado"
            preco = float(preco) if preco is not None else None

            preparados, total = [], 0.0
            for item in alocacoes:
                tipo = str(item.get("tipo_destino") or "preparacao").strip().lower()
                if tipo not in _TIPOS_ALOCACAO:
                    raise ValueError("Tipo de destinação inválido.")
                quantidade = _numero(item.get("quantidade"))
                if quantidade is None or quantidade <= 0:
                    raise ValueError("Cada destinação precisa de quantidade maior que zero.")
                pid = item.get("id_preparacao_dia")
                nome, data_prep, refeicao, porcoes = None, None, None, None
                if tipo == "preparacao":
                    if pid in (None, ""):
                        raise ValueError("Selecione a preparação de destino.")
                    prep = conn.execute(
                        "SELECT * FROM GA_Preparacoes_Dia WHERE id_preparacao_dia=? AND ativa=1",
                        (int(pid),)
                    ).fetchone()
                    if not prep:
                        raise ValueError("A preparação selecionada não existe ou foi inativada.")
                    if prep["id_ficha"] is not None:
                        pendentes_ficha = conn.execute(
                            f"SELECT COUNT(*) FROM {TABELA_INGREDIENTES} i "
                            f"LEFT JOIN {TABELA_PRODUTOS} p ON p.id_mobile=i.id_produto_mobile "
                            "WHERE i.id_ficha=? AND (i.id_produto_mobile IS NULL OR p.id_mobile IS NULL "
                            "OR (i.tbca_id IS NOT NULL AND p.tbca_id IS NOT i.tbca_id))",
                            (int(prep["id_ficha"]),)
                        ).fetchone()[0]
                        if pendentes_ficha:
                            raise ValueError(
                                f"A ficha técnica possui {int(pendentes_ficha)} ingrediente(s) sem vínculo válido "
                                "com o Almoxarifado. Vincule todos os ingredientes antes de alocar retiradas."
                            )
                        id_item_vinculado = id_item
                        if id_item_vinculado is None:
                            candidatos = conn.execute(
                                f"SELECT id_mobile FROM {TABELA_PRODUTOS} WHERE lower(nome)=lower(?) "
                                "AND lower(COALESCE(unidade_estoque,''))=lower(COALESCE(?,''))",
                                (mov["item"], mov["unidade"])
                            ).fetchall()
                            if len(candidatos) == 1:
                                id_item_vinculado = candidatos[0]["id_mobile"]
                        if id_item_vinculado is None or not conn.execute(
                            f"SELECT 1 FROM {TABELA_INGREDIENTES} i JOIN {TABELA_PRODUTOS} p "
                            "ON p.id_mobile=i.id_produto_mobile WHERE i.id_ficha=? AND i.id_produto_mobile=? "
                            "AND (i.tbca_id IS NULL OR p.tbca_id=i.tbca_id) LIMIT 1",
                            (int(prep["id_ficha"]), int(id_item_vinculado))
                        ).fetchone():
                            raise ValueError(
                                "O ingrediente retirado não está vinculado à ficha técnica desta preparação. "
                                "Vincule o alimento TBCA ao produto correto do Almoxarifado antes de alocar o consumo."
                            )
                        id_item = id_item_vinculado
                    nome, data_prep, refeicao, porcoes = (
                        prep["nome"], prep["data"], prep["refeicao"], prep["porcoes_previstas"]
                    )
                    pid = int(pid)
                else:
                    pid = None
                    nome = "Uso geral / não identificado" if tipo == "uso_geral" else "Perda"
                total += quantidade
                preparados.append((pid, nome, data_prep, refeicao, porcoes, tipo, quantidade))
            quantidade_permitida = qtd_mov if limite_liquido is None else limite_liquido
            if total > quantidade_permitida + 1e-8:
                raise ValueError(
                    "A soma das destinações excede a quantidade disponível após devoluções (%s %s)." %
                    (quantidade_permitida, mov["unidade"])
                )

            revisao = conn.execute(
                "SELECT COALESCE(MAX(revisao),0)+1 FROM GA_Consumo_Alocacoes "
                "WHERE data_movimento=? AND id_movimento_mobile=?",
                (data, int(id_movimento_mobile))
            ).fetchone()[0]
            conn.execute(
                "UPDATE GA_Consumo_Alocacoes SET ativa=0 WHERE data_movimento=? AND id_movimento_mobile=? AND ativa=1",
                (data, int(id_movimento_mobile))
            )
            agora = _agora()
            for pid, nome, data_prep, refeicao, porcoes, tipo, quantidade in preparados:
                custo = quantidade * preco if preco is not None else None
                conn.execute("""INSERT INTO GA_Consumo_Alocacoes
                    (data_movimento,id_movimento_mobile,id_item_mobile,id_preparacao_dia,data_preparacao,
                     refeicao_snapshot,preparacao_nome_snapshot,porcoes_previstas_snapshot,tipo_destino,
                     quantidade,unidade,valor_unitario_snapshot,custo_snapshot,origem_preco_snapshot,revisao,ativa,usuario,criado_em)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
                    (data, int(id_movimento_mobile), id_item, pid, data_prep, refeicao, nome, porcoes,
                     tipo, quantidade, mov["unidade"], preco, custo, origem_preco, revisao, usuario, agora))
            conn.commit()
            alocada = sum(x[-1] for x in preparados)
            return {"revisao": int(revisao), "alocada": alocada, "pendente": max(0.0, qtd_mov-alocada)}
        except Exception:
            conn.rollback()
            raise



def gerar_rascunhos_por_horario(db_path, data, movimentos, janelas):
    """Aloca retiradas sem destinação quando horário identifica uma única refeição e cria fichas preliminares."""
    data = _data_iso(data)
    preparacoes = listar_preparacoes_dia(db_path, data)
    por_refeicao = {}
    for prep in preparacoes:
        por_refeicao.setdefault(str(prep["refeicao"]).lower(), []).append(prep)

    def corresponde(hora, janela):
        if not hora or not janela:
            return False
        try:
            h = datetime.strptime(str(hora).strip()[:5], "%H:%M").time()
            abre = datetime.strptime(str(janela.get("abre") or "").strip()[:5], "%H:%M").time()
            fecha = datetime.strptime(str(janela.get("fecha") or "").strip()[:5], "%H:%M").time()
        except (TypeError, ValueError):
            return False
        return abre <= h <= fecha if abre <= fecha else (h >= abre or h <= fecha)

    relatorio = {
        "alocadas": 0, "rascunhos": 0, "sem_horario": 0,
        "horario_ambiguo": 0, "sem_preparacao": 0, "varias_preparacoes": 0,
        "ja_alocadas": 0, "sem_porcoes": 0, "erros": [],
    }
    for mov in movimentos:
        restante = float(mov.get("qtd_disponivel_para_alocar") or 0)
        if restante <= 0 or float(mov.get("qtd_alocada") or 0) > 0:
            relatorio["ja_alocadas"] += 1
            continue
        matches = [ref for ref, janela in (janelas or {}).items() if corresponde(mov.get("hora"), janela)]
        if len(matches) == 0:
            relatorio["sem_horario"] += 1
            continue
        if len(matches) > 1:
            relatorio["horario_ambiguo"] += 1
            continue
        opcoes = por_refeicao.get(matches[0], [])
        if not opcoes:
            relatorio["sem_preparacao"] += 1
            continue
        if len(opcoes) != 1:
            relatorio["varias_preparacoes"] += 1
            continue
        prep = opcoes[0]
        try:
            salvar_alocacoes_retirada(
                db_path, data, mov["id_mobile"],
                [{"tipo_destino": "preparacao",
                  "id_preparacao_dia": prep["id_preparacao_dia"],
                  "quantidade": restante}],
                usuario="Automático por horário",
            )
            relatorio["alocadas"] += 1
        except Exception as exc:
            relatorio["erros"].append("Movimento %s: %s" % (mov.get("id_mobile"), exc))

    alimentos = {str(a["id_tbca"]): a for a in listar_alimentos(db_path, limite=10000)}
    for prep in preparacoes:
        if prep.get("id_ficha"):
            continue
        porcoes = _numero(prep.get("porcoes_previstas"))
        if porcoes is None or porcoes <= 0:
            relatorio["sem_porcoes"] += 1
            continue
        with _conexao(db_path) as conn:
            itens = [dict(r) for r in conn.execute(
                f"""SELECT a.id_item_mobile,SUM(a.quantidade) AS qtd_estoque,
                           COALESCE(p.nome,m.item) AS nome,p.embalagem_qtd,p.embalagem_un,p.tbca_id
                    FROM GA_Consumo_Alocacoes a
                    JOIN Mobile_Movimentos m
                      ON m.data=a.data_movimento AND m.id_mobile=a.id_movimento_mobile
                    LEFT JOIN {TABELA_PRODUTOS} p ON p.id_mobile=a.id_item_mobile
                    WHERE a.id_preparacao_dia=? AND a.data_movimento=?
                      AND a.ativa=1 AND a.tipo_destino='preparacao'
                    GROUP BY a.id_item_mobile,p.nome,m.item,p.embalagem_qtd,p.embalagem_un,p.tbca_id
                    ORDER BY nome COLLATE NOCASE""",
                (prep["id_preparacao_dia"], data))]
        ingredientes = []
        for item in itens:
            qtd_estoque = _numero(item.get("qtd_estoque"))
            if qtd_estoque is None or qtd_estoque <= 0:
                continue
            conteudo = _numero(item.get("embalagem_qtd"))
            unidade = str(item.get("embalagem_un") or "").strip().lower()
            if conteudo is not None and conteudo > 0 and unidade in {"g", "ml", "un"}:
                quantidade_total = qtd_estoque * conteudo
            else:
                quantidade_total, unidade = qtd_estoque, "un"
            alimento = alimentos.get(str(item.get("tbca_id") or ""))
            fc = _numero(alimento.get("fc_referencia")) if alimento else None
            if fc is None or fc <= 0:
                fc = 1.0
            ingredientes.append({
                "tbca_id": item.get("tbca_id"),
                "nome": item.get("nome") or "Insumo sem nome",
                "id_produto_mobile": item.get("id_item_mobile"),
                "unidade": unidade,
                "qtd_per_capita": quantidade_total / porcoes,
                "fator_correcao": fc,
                "medida_caseira": alimento.get("medida_caseira") if alimento else None,
                "npu": _numero(alimento.get("npu")) if alimento else None,
                "observacao": ("Quantidade calculada a partir das retiradas do almoxarifado; revisar."
                               if not alimento else "Rascunho automático por horário; revisar antes de validar."),
            })
        if not ingredientes:
            continue
        descricao = (
            "RASCUNHO AUTOMÁTICO — gerado a partir das retiradas do almoxarifado para a cozinha em %s. "
            "A associação por refeição usou os horários configurados no mobile. Revise ingredientes, "
            "quantidades, unidades, fatores de correção e vínculos TBCA antes de aprovar."
        ) % data
        try:
            id_ficha = salvar_ficha(
                db_path, prep["nome"], "Rascunho automático", porcoes,
                ingredientes, descricao=descricao,
            )
            with _conexao(db_path) as conn:
                atualizado = conn.execute(
                    "UPDATE GA_Preparacoes_Dia SET id_ficha=?,atualizado_em=? "
                    "WHERE id_preparacao_dia=? AND id_ficha IS NULL",
                    (id_ficha, _agora(), prep["id_preparacao_dia"]),
                ).rowcount
            if atualizado:
                relatorio["rascunhos"] += 1
            else:
                inativar_ficha(db_path, id_ficha)
        except Exception as exc:
            relatorio["erros"].append("Preparação %s: %s" % (prep.get("nome"), exc))
    return relatorio

def listar_alocacoes_retirada(db_path, data, id_movimento_mobile, incluir_revisoes=False):
    """Lista destinações de uma retirada; por padrão retorna somente a revisão ativa."""
    data = _data_iso(data, "data do movimento")
    sql = """SELECT a.*,COALESCE(p.nome,a.preparacao_nome_snapshot) AS preparacao
        FROM GA_Consumo_Alocacoes a
        LEFT JOIN GA_Preparacoes_Dia p ON p.id_preparacao_dia=a.id_preparacao_dia
        WHERE a.data_movimento=? AND a.id_movimento_mobile=?"""
    if not incluir_revisoes:
        sql += " AND a.ativa=1"
    sql += " ORDER BY a.revisao,a.id_alocacao"
    with _conexao(db_path) as conn:
        return [dict(r) for r in conn.execute(sql, (data, int(id_movimento_mobile)))]


@perf_monitor.medir_funcao()
def resumo_consumo_observado(db_path, inicio, fim):
    """Apresenta retiradas por ingrediente, pendências de destinação e médias por preparação."""
    from datetime import date
    inicio, fim = _data_iso(inicio, "data inicial"), _data_iso(fim, "data final")
    if fim < inicio:
        raise ValueError("A data final deve ser igual ou posterior à inicial.")
    dias_periodo = (date.fromisoformat(fim) - date.fromisoformat(inicio)).days + 1
    movimentos = listar_movimentos_cozinha(db_path, inicio, fim)
    por_item = {}
    for mov in movimentos:
        chave = (mov.get("id_item_mobile"), mov["item"], mov["unidade"])
        item = por_item.setdefault(chave, {
            "id_item_mobile":mov.get("id_item_mobile"),"item":mov["item"],"unidade":mov["unidade"],
            "total_retirado":0.0,"movimentos":0,"dias":set(),"custo_total":0.0,"preco_completo":True,
            "total_alocado":0.0,"total_pendente":0.0,"custo_alocado":0.0,"custo_alocado_completo":True,
            "precos_historicos":0,"precos_estimados":0
        })
        quantidade = float(mov["qtd"] or 0)
        item["total_retirado"] += quantidade
        item["movimentos"] += 1
        if quantidade > 0:
            item["dias"].add(mov["data"])
        if mov.get("custo_retirada") is None:
            item["preco_completo"] = False
        else:
            item["custo_total"] += float(mov["custo_retirada"])
        if mov.get("origem_preco") == "historico":
            item["precos_historicos"] += 1
        elif mov.get("origem_preco") == "atual_estimado":
            item["precos_estimados"] += 1
        devolvida_alocada = float(mov.get("qtd_devolvida_alocada") or 0)
        alocado_liquido = max(0.0, float(mov["qtd_alocada"] or 0) - devolvida_alocada)
        item["total_alocado"] += alocado_liquido
        item["total_pendente"] += float(mov["qtd_disponivel_para_alocar"] or 0)
        if mov.get("custos_alocados_faltantes", 0) or (
            float(mov["qtd_alocada"] or 0) > 1e-8 and mov.get("custo_alocado") is None
        ) or (devolvida_alocada > 1e-8 and mov.get("preco_unitario_snapshot") is None):
            item["custo_alocado_completo"] = False
        elif mov.get("custo_alocado") is not None:
            preco_devolvido = float(mov.get("preco_unitario_snapshot") or 0)
            item["custo_alocado"] += max(0.0, float(mov["custo_alocado"]) - devolvida_alocada * preco_devolvido)
    itens = []
    for item in por_item.values():
        dias = sorted(item["dias"])
        intervalo = ((date.fromisoformat(dias[-1])-date.fromisoformat(dias[0])).days/(len(dias)-1)) if len(dias)>1 else None
        itens.append({
            "id_item_mobile":item["id_item_mobile"],"item":item["item"],"unidade":item["unidade"],
            "total_retirado":item["total_retirado"],"movimentos":item["movimentos"],"dias_com_retirada":len(dias),
            "media_diaria_periodo":item["total_retirado"]/dias_periodo,
            "media_dia_com_retirada":item["total_retirado"]/len(dias) if dias else 0,
            "intervalo_medio_dias":intervalo,
            "custo_total":item["custo_total"] if item["preco_completo"] else None,
            "precos_historicos":item["precos_historicos"],"precos_estimados":item["precos_estimados"],
            "total_alocado":item["total_alocado"],"total_pendente":item["total_pendente"],
            "custo_alocado":item["custo_alocado"] if item["custo_alocado_completo"] else None
        })
    itens.sort(key=lambda x:x["item"].casefold())

    # Mantém cada retirada separada para que uma devolução possa estornar a alocação
    # mais recente daquela retirada antes de agregar por preparação.
    execucoes = {}
    with _conexao(db_path) as conn:
        rows_raw = conn.execute("""SELECT a.data_movimento,a.id_movimento_mobile,a.id_preparacao_dia,
                    a.data_preparacao,a.refeicao_snapshot,a.preparacao_nome_snapshot,
                    a.id_item_mobile,a.unidade,SUM(a.quantidade) AS quantidade,
                    SUM(a.custo_snapshot) AS custo,
                    SUM(CASE WHEN a.custo_snapshot IS NULL THEN 1 ELSE 0 END) AS custos_faltantes,
                    SUM(CASE WHEN a.origem_preco_snapshot='atual_estimado' THEN 1 ELSE 0 END) AS custos_estimados,
                    SUM(CASE WHEN a.origem_preco_snapshot='historico' THEN 1 ELSE 0 END) AS custos_historicos,
                    MAX(a.porcoes_previstas_snapshot) AS porcoes_previstas,
                    COALESCE(p.nome, MAX(a.preparacao_nome_snapshot)) AS nome_item
                FROM GA_Consumo_Alocacoes a
                LEFT JOIN GA_Produtos_Almox p ON p.id_mobile=a.id_item_mobile
                WHERE a.ativa=1 AND a.tipo_destino='preparacao'
                  AND a.data_movimento BETWEEN ? AND ?
                GROUP BY a.data_movimento,a.id_movimento_mobile,a.id_preparacao_dia,a.data_preparacao,
                         a.refeicao_snapshot,a.preparacao_nome_snapshot,a.id_item_mobile,a.unidade
                ORDER BY a.data_preparacao,a.refeicao_snapshot,a.preparacao_nome_snapshot,nome_item""",
            (inicio, fim)).fetchall()
    linhas_alocadas = [dict(x) for x in rows_raw]
    devolucoes_por_movimento = {
        (m["data"], int(m["id_mobile"])): float(m.get("qtd_devolvida_preparacao") or 0)
        for m in movimentos if float(m.get("qtd_devolvida_preparacao") or 0) > 1e-8
    }
    for chave_movimento, quantidade_devolvida in devolucoes_por_movimento.items():
        candidatas = [r for r in linhas_alocadas
                      if r["data_movimento"] == chave_movimento[0]
                      and int(r["id_movimento_mobile"]) == chave_movimento[1]]
        candidatas.sort(key=lambda r: (r["data_preparacao"], r["refeicao_snapshot"] or "",
                                       r["preparacao_nome_snapshot"] or ""), reverse=True)
        restante = quantidade_devolvida
        for r in candidatas:
            quantidade_original = float(r["quantidade"] or 0)
            aplicada = min(restante, quantidade_original)
            if aplicada <= 0:
                continue
            if not r["custos_faltantes"] and r["custo"] is not None and quantidade_original > 0:
                r["custo"] = max(0.0, float(r["custo"]) - float(r["custo"]) / quantidade_original * aplicada)
            else:
                r["custos_faltantes"] = max(1, int(r["custos_faltantes"] or 0))
            r["quantidade"] = max(0.0, quantidade_original - aplicada)
            restante -= aplicada
            if restante <= 1e-8:
                break
    agrupadas = {}
    for r in linhas_alocadas:
        quantidade = float(r["quantidade"] or 0)
        if quantidade <= 1e-8:
            continue
        chave = (r["id_preparacao_dia"],r["data_preparacao"],r["refeicao_snapshot"],r["preparacao_nome_snapshot"],
                 r["id_item_mobile"],r["unidade"])
        destino = agrupadas.setdefault(chave, {
            "id_preparacao_dia":r["id_preparacao_dia"],"data_preparacao":r["data_preparacao"],"refeicao_snapshot":r["refeicao_snapshot"],
            "preparacao_nome_snapshot":r["preparacao_nome_snapshot"],"id_item_mobile":r["id_item_mobile"],
            "unidade":r["unidade"],"quantidade":0.0,"custo":0.0,"custos_faltantes":0,
            "custos_estimados":0,"custos_historicos":0,
            "porcoes_previstas":r["porcoes_previstas"],"nome_item":r["nome_item"]
        })
        destino["quantidade"] += quantidade
        destino["custos_faltantes"] += int(r["custos_faltantes"] or 0)
        destino["custos_estimados"] += int(r["custos_estimados"] or 0)
        destino["custos_historicos"] += int(r["custos_historicos"] or 0)
        if r["custo"] is not None:
            destino["custo"] += float(r["custo"])
        if r["porcoes_previstas"] not in (None, 0):
            destino["porcoes_previstas"] = max(float(destino["porcoes_previstas"] or 0),
                                                 float(r["porcoes_previstas"]))
    rows = list(agrupadas.values())
    agregado = {}
    por_execucao = []
    for row in rows:
        r = dict(row)
        q = float(r["quantidade"] or 0)
        exec_key = (r["data_preparacao"],r["refeicao_snapshot"],r["preparacao_nome_snapshot"],
                    r["id_item_mobile"],r["unidade"])
        por_execucao.append({
            "id_preparacao_dia":r["id_preparacao_dia"],"data":r["data_preparacao"],"refeicao":r["refeicao_snapshot"],
            "preparacao":r["preparacao_nome_snapshot"],
            "id_item_mobile":r["id_item_mobile"],"item":r["nome_item"] or ("Item #%s" % r["id_item_mobile"]),
            "quantidade":q,"unidade":r["unidade"],
            "custo":None if r["custos_faltantes"] else float(r["custo"] or 0),
            "custos_estimados":int(r.get("custos_estimados") or 0),
            "custos_historicos":int(r.get("custos_historicos") or 0),
            "porcoes_previstas":float(r["porcoes_previstas"]) if r["porcoes_previstas"] else None
        })
        key=(r["refeicao_snapshot"],r["preparacao_nome_snapshot"],r["id_item_mobile"],r["unidade"])
        a=agregado.setdefault(key,{
            "refeicao":key[0],"preparacao":key[1],"id_item_mobile":key[2],
            "item":r["nome_item"] or ("Item #%s" % r["id_item_mobile"]),
            "unidade":key[3],"quantidade_total":0.0,"custo_total":0.0,
            "custo_completo":True,"execucoes":0,"porcoes_previstas_total":0.0,
            "porcoes_conhecidas":0,"datas":[]
        })
        a["quantidade_total"]+=q
        a["execucoes"]+=1
        a["datas"].append(r["data_preparacao"])
        if r["custos_faltantes"]:
            a["custo_completo"]=False
        else:
            a["custo_total"]+=float(r["custo"] or 0)
        if r["porcoes_previstas"] not in (None,0):
            a["porcoes_previstas_total"]+=float(r["porcoes_previstas"])
            a["porcoes_conhecidas"]+=1
    por_preparacao=[]
    for a in agregado.values():
        por_preparacao.append({
            "refeicao":a["refeicao"],"preparacao":a["preparacao"],
            "id_item_mobile":a["id_item_mobile"],"item":a["item"],"unidade":a["unidade"],
            "quantidade_total":a["quantidade_total"],"execucoes":a["execucoes"],
            "media_por_execucao":a["quantidade_total"]/a["execucoes"] if a["execucoes"] else 0,
            "porcoes_previstas_total":a["porcoes_previstas_total"] if a["porcoes_conhecidas"]==a["execucoes"] else None,
            "media_por_porcao_prevista":(a["quantidade_total"]/a["porcoes_previstas_total"])
                if a["porcoes_conhecidas"]==a["execucoes"] and a["porcoes_previstas_total"]>0 else None,
            "custo_total":a["custo_total"] if a["custo_completo"] else None,
            "datas":sorted(set(a["datas"]))
        })
    por_preparacao.sort(key=lambda x:(x["preparacao"].casefold(),x["refeicao"] or "",x["item"].casefold()))
    with _conexao(db_path) as conn:
        producoes = [dict(r) for r in conn.execute(
            "SELECT id_preparacao_dia,data,refeicao,id_ficha,nome_preparacao_snapshot,porcoes_planejadas,porcoes_produzidas "
            "FROM GA_Producao_Preparacao WHERE data BETWEEN ? AND ?", (inicio, fim))]
    with _conexao(db_path) as conn:
        pendencias_por_ficha = {int(r["id_ficha"]): int(r["pendentes"]) for r in conn.execute(
            f"SELECT i.id_ficha,COUNT(*) AS pendentes FROM {TABELA_INGREDIENTES} i "
            f"LEFT JOIN {TABELA_PRODUTOS} p ON p.id_mobile=i.id_produto_mobile "
            "AND (i.tbca_id IS NULL OR p.tbca_id=i.tbca_id) "
            "WHERE i.id_ficha IN (SELECT DISTINCT id_ficha FROM GA_Producao_Preparacao "
            "WHERE data BETWEEN ? AND ? AND id_ficha IS NOT NULL) AND p.id_mobile IS NULL "
            "GROUP BY i.id_ficha", (inicio, fim)) }
    custo_execucoes = {}
    for p in producoes:
        chave = (int(p["id_preparacao_dia"]), p["data"])
        pendentes = pendencias_por_ficha.get(int(p["id_ficha"]), 0) if p["id_ficha"] is not None else 0
        custo_execucoes[chave] = {"id_preparacao_dia": int(p["id_preparacao_dia"]), "data": p["data"],
            "refeicao": p["refeicao"], "preparacao": p["nome_preparacao_snapshot"], "id_ficha": p["id_ficha"],
            "porcoes_planejadas": p["porcoes_planejadas"], "porcoes_produzidas": p["porcoes_produzidas"],
            "custo_total": 0.0, "custo_completo": pendentes == 0, "linhas_alocadas": 0, "ingredientes": set(),
            "precos_estimados": 0, "precos_historicos": 0, "ingredientes_sem_vinculo": pendentes}
    for linha in por_execucao:
        pid = linha.get("id_preparacao_dia")
        chave = (int(pid), linha["data"]) if pid is not None else (None, linha["data"], linha["refeicao"], linha["preparacao"])
        execucao = custo_execucoes.setdefault(chave, {"id_preparacao_dia": pid, "data": linha["data"],
            "refeicao": linha["refeicao"], "preparacao": linha["preparacao"], "id_ficha": None,
            "porcoes_planejadas": linha.get("porcoes_previstas"), "porcoes_produzidas": None,
            "custo_total": 0.0, "custo_completo": True, "linhas_alocadas": 0, "ingredientes": set(),
            "precos_estimados": 0, "precos_historicos": 0, "ingredientes_sem_vinculo": 0})
        execucao["linhas_alocadas"] += 1
        execucao["ingredientes"].add(linha["item"])
        execucao["precos_estimados"] += int(linha.get("custos_estimados") or 0)
        execucao["precos_historicos"] += int(linha.get("custos_historicos") or 0)
        if linha["custo"] is None:
            execucao["custo_completo"] = False
        else:
            execucao["custo_total"] += float(linha["custo"])
    custo_real_por_preparacao = []
    for e in custo_execucoes.values():
        custo = e["custo_total"] if e["linhas_alocadas"] and e["custo_completo"] else None
        produzidas = _numero(e["porcoes_produzidas"])
        estimados = int(e["precos_estimados"] or 0)
        historicos = int(e["precos_historicos"] or 0)
        origem_custo = ("incompleto" if custo is None else "misto" if estimados and historicos
                        else "estimado" if estimados else "histórico" if historicos else "sem snapshot")
        custo_por_porcao = (custo / produzidas) if custo is not None and produzidas and produzidas > 0 else None
        custo_real_por_preparacao.append({**{k:v for k,v in e.items() if k not in {"custo_completo","ingredientes"}},
            "custo_total": custo, "origem_custo": origem_custo,
            "custo_por_porcao_real": custo_por_porcao if origem_custo == "histórico" else None,
            "custo_por_porcao_estimado": custo_por_porcao if origem_custo in {"estimado","misto"} else None,
            "quantidade_ingredientes_alocados": len(e["ingredientes"]),
            "ingredientes_sem_vinculo": int(e.get("ingredientes_sem_vinculo") or 0),
            "ingredientes": sorted(e["ingredientes"], key=str.casefold)})
    custo_real_por_preparacao.sort(key=lambda x:(x["data"],x["refeicao"],x["preparacao"].casefold()))
    return {"inicio":inicio,"fim":fim,"dias_periodo":dias_periodo,"itens":itens,
            "por_preparacao":por_preparacao,"por_execucao":por_execucao,
            "custo_real_por_preparacao":custo_real_por_preparacao,"movimentos":len(movimentos),
            "movimentos_pendentes":sum(1 for m in movimentos if m["qtd_disponivel_para_alocar"]>1e-8)}
