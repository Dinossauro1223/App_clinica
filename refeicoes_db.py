# -*- coding: utf-8 -*-
"""Regras e histórico imutável de refeições servidas por público.

O registro de serviço preserva paciente/leito, horário e custo como snapshots.
Alterações posteriores no mapa ou no cadastro de preços não reescrevem o passado.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
from datetime import date, datetime, time

PUBLICOS = ("paciente", "funcionario", "acompanhante")
REFEICOES = ("desjejum", "colacao", "almoco", "lanche", "jantar", "ceia")


class _ConexaoFechavel(sqlite3.Connection):
    """Fecha também o handle ao sair de um bloco 'with'."""

    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


def conectar(db_path):
    os.makedirs(os.path.dirname(os.path.abspath(str(db_path))), exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15, factory=_ConexaoFechavel)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


def inicializar(db_path):
    with conectar(db_path) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS Refeicoes_Janelas (
            publico TEXT NOT NULL CHECK(publico IN ('paciente','funcionario')),
            refeicao TEXT NOT NULL,
            inicio TEXT NOT NULL,
            fim TEXT NOT NULL,
            atualizado_em TEXT NOT NULL,
            PRIMARY KEY(publico, refeicao)
        );
        CREATE TABLE IF NOT EXISTS Refeicoes_Precos (
            publico TEXT NOT NULL CHECK(publico IN ('paciente','funcionario','acompanhante')),
            refeicao TEXT NOT NULL,
            valor_unitario REAL NOT NULL CHECK(valor_unitario >= 0),
            atualizado_em TEXT NOT NULL,
            PRIMARY KEY(publico, refeicao)
        );
        CREATE TABLE IF NOT EXISTS Refeicoes_Autorizacoes_Acompanhante (
            id_autorizacao INTEGER PRIMARY KEY AUTOINCREMENT,
            id_paciente TEXT NOT NULL,
            nome_paciente_snapshot TEXT NOT NULL,
            leito_snapshot TEXT NOT NULL,
            quantidade_acompanhantes INTEGER NOT NULL CHECK(quantidade_acompanhantes > 0),
            refeicoes_json TEXT NOT NULL,
            justificativa TEXT NOT NULL,
            autorizado_por TEXT NOT NULL,
            registrado_por TEXT,
            inicio_vigencia TEXT NOT NULL,
            fim_vigencia TEXT,
            situacao TEXT NOT NULL DEFAULT 'ativa'
                CHECK(situacao IN ('ativa','encerrada','cancelada')),
            criado_em TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_ref_autorizacao_paciente
            ON Refeicoes_Autorizacoes_Acompanhante(id_paciente, situacao, inicio_vigencia);
        CREATE TABLE IF NOT EXISTS Refeicoes_Servidas (
            id_servico INTEGER PRIMARY KEY AUTOINCREMENT,
            servido_em TEXT NOT NULL,
            data_refeicao TEXT NOT NULL,
            refeicao TEXT NOT NULL,
            publico TEXT NOT NULL CHECK(publico IN ('paciente','funcionario','acompanhante')),
            destinatario_id TEXT,
            destinatario_nome_snapshot TEXT NOT NULL,
            id_paciente TEXT,
            nome_paciente_snapshot TEXT,
            leito_snapshot TEXT,
            quantidade REAL NOT NULL CHECK(quantidade > 0),
            unidade TEXT NOT NULL DEFAULT 'porcao',
            valor_unitario_snapshot REAL,
            custo_total_snapshot REAL,
            categoria_custo TEXT NOT NULL CHECK(categoria_custo IN ('pacientes','funcionarios','acompanhantes')),
            id_autorizacao_acompanhante INTEGER,
            usuario_registro TEXT,
            observacao TEXT,
            criado_em TEXT NOT NULL,
            FOREIGN KEY(id_autorizacao_acompanhante)
                REFERENCES Refeicoes_Autorizacoes_Acompanhante(id_autorizacao)
        );
        CREATE INDEX IF NOT EXISTS idx_ref_serv_instant
            ON Refeicoes_Servidas(servido_em, publico, refeicao);
        CREATE INDEX IF NOT EXISTS idx_ref_serv_paciente
            ON Refeicoes_Servidas(id_paciente, data_refeicao);
        CREATE TABLE IF NOT EXISTS Refeicoes_Paciente_Dia (
            id_status INTEGER PRIMARY KEY AUTOINCREMENT,
            id_paciente TEXT NOT NULL,
            id_episodio TEXT NOT NULL DEFAULT '',
            data_refeicao TEXT NOT NULL,
            refeicao TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN
                ('ofertada','consumida','nao_realizada','nao_ofertada','pendente','fora_periodo')),
            oferta_confirmada INTEGER CHECK(oferta_confirmada IN (0,1) OR oferta_confirmada IS NULL),
            consumo_percentual REAL CHECK(consumo_percentual BETWEEN 0 AND 100 OR consumo_percentual IS NULL),
            observacao TEXT,
            nome_paciente_snapshot TEXT NOT NULL,
            leito_snapshot TEXT,
            setor_snapshot TEXT,
            usuario_registro TEXT,
            criado_em TEXT NOT NULL,
            atualizado_em TEXT NOT NULL,
            UNIQUE(id_paciente,id_episodio,data_refeicao,refeicao)
        );
        CREATE INDEX IF NOT EXISTS idx_ref_paciente_dia
            ON Refeicoes_Paciente_Dia(id_paciente,data_refeicao);
        CREATE TABLE IF NOT EXISTS Refeicoes_Paciente_Dia_Historico (
            id_historico INTEGER PRIMARY KEY AUTOINCREMENT,
            id_status INTEGER,
            id_paciente TEXT NOT NULL,
            id_episodio TEXT NOT NULL,
            data_refeicao TEXT NOT NULL,
            refeicao TEXT NOT NULL,
            antes_json TEXT,
            depois_json TEXT NOT NULL,
            usuario_registro TEXT,
            alterado_em TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS Refeicoes_Permanencias_Paciente (
            id_permanencia INTEGER PRIMARY KEY AUTOINCREMENT,
            id_paciente TEXT NOT NULL,
            id_episodio TEXT NOT NULL,
            inicio_em TEXT NOT NULL,
            fim_em TEXT,
            nome_paciente_snapshot TEXT NOT NULL,
            setor_snapshot TEXT,
            usuario_registro TEXT,
            criado_em TEXT NOT NULL,
            atualizado_em TEXT NOT NULL,
            UNIQUE(id_paciente,id_episodio)
        );
        CREATE TABLE IF NOT EXISTS Refeicoes_Permanencias_Historico (
            id_historico INTEGER PRIMARY KEY AUTOINCREMENT,
            id_permanencia INTEGER,
            id_paciente TEXT NOT NULL,
            id_episodio TEXT NOT NULL,
            antes_json TEXT,
            depois_json TEXT NOT NULL,
            usuario_registro TEXT,
            alterado_em TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS trg_refeicoes_permanencia_hist_sem_update
        BEFORE UPDATE ON Refeicoes_Permanencias_Historico
        BEGIN
            SELECT RAISE(ABORT, 'O histórico de permanências é imutável.');
        END;
        CREATE TRIGGER IF NOT EXISTS trg_refeicoes_permanencia_hist_sem_delete
        BEFORE DELETE ON Refeicoes_Permanencias_Historico
        BEGIN
            SELECT RAISE(ABORT, 'O histórico de permanências é imutável.');
        END;
        CREATE TRIGGER IF NOT EXISTS trg_refeicoes_status_hist_sem_update
        BEFORE UPDATE ON Refeicoes_Paciente_Dia_Historico
        BEGIN
            SELECT RAISE(ABORT, 'O histórico de alterações das refeições é imutável.');
        END;
        CREATE TRIGGER IF NOT EXISTS trg_refeicoes_status_hist_sem_delete
        BEFORE DELETE ON Refeicoes_Paciente_Dia_Historico
        BEGIN
            SELECT RAISE(ABORT, 'O histórico de alterações das refeições é imutável.');
        END;
        CREATE TRIGGER IF NOT EXISTS trg_refeicoes_servidas_sem_update
        BEFORE UPDATE ON Refeicoes_Servidas
        BEGIN
            SELECT RAISE(ABORT, 'O histórico de refeições servidas é imutável.');
        END;
        CREATE TRIGGER IF NOT EXISTS trg_refeicoes_servidas_sem_delete
        BEFORE DELETE ON Refeicoes_Servidas
        BEGIN
            SELECT RAISE(ABORT, 'O histórico de refeições servidas é imutável.');
        END;
        """)
        colunas = {r[1] for r in conn.execute("PRAGMA table_info(Refeicoes_Autorizacoes_Acompanhante)")}
        if "registrado_por" not in colunas:
            conn.execute("ALTER TABLE Refeicoes_Autorizacoes_Acompanhante ADD COLUMN registrado_por TEXT")


def _agora():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def instante_registro_data(instante):
    return instante.date().isoformat()


def _validar_publico(publico, permitir_acompanhante=True):
    if publico not in (PUBLICOS if permitir_acompanhante else PUBLICOS[:2]):
        raise ValueError("Público inválido.")


def _validar_refeicao(refeicao):
    if refeicao not in REFEICOES:
        raise ValueError("Refeição inválida.")


def _hora(valor, campo):
    try:
        return time.fromisoformat(str(valor))
    except (TypeError, ValueError):
        raise ValueError(f"Informe {campo} no formato HH:MM.") from None


def salvar_janela(db_path, publico, refeicao, inicio, fim):
    """Salva janela local configurada; não cria horários padrão."""
    _validar_publico(publico, permitir_acompanhante=False)
    _validar_refeicao(refeicao)
    ini, final = _hora(inicio, "início"), _hora(fim, "fim")
    if ini == final:
        raise ValueError("O início e o fim da janela não podem ser iguais.")
    agora = _agora()
    with conectar(db_path) as conn:
        conn.execute("""
            INSERT INTO Refeicoes_Janelas(publico,refeicao,inicio,fim,atualizado_em)
            VALUES(?,?,?,?,?)
            ON CONFLICT(publico,refeicao) DO UPDATE SET
                inicio=excluded.inicio,fim=excluded.fim,atualizado_em=excluded.atualizado_em
        """, (publico, refeicao, ini.strftime("%H:%M"), final.strftime("%H:%M"), agora))


def listar_janelas(db_path, publico=None):
    if publico is not None:
        _validar_publico(publico, permitir_acompanhante=False)
    with conectar(db_path) as conn:
        sql = "SELECT * FROM Refeicoes_Janelas"
        args = ()
        if publico:
            sql += " WHERE publico=?"
            args = (publico,)
        sql += " ORDER BY publico, CASE refeicao WHEN 'desjejum' THEN 1 WHEN 'colacao' THEN 2 WHEN 'almoco' THEN 3 WHEN 'lanche' THEN 4 WHEN 'jantar' THEN 5 ELSE 6 END"
        return [dict(r) for r in conn.execute(sql, args)]


def salvar_autorizacao_acompanhante(
    db_path, *, id_paciente, nome_paciente, leito, quantidade,
    refeicoes, justificativa, autorizado_por, registrado_por=None,
    inicio_vigencia=None, fim_vigencia=None
):
    if not str(id_paciente or "").strip():
        raise ValueError("Identifique o paciente relacionado.")
    if not str(nome_paciente or "").strip() or not str(leito or "").strip():
        raise ValueError("Nome do paciente e leito são obrigatórios.")
    try:
        quantidade = int(quantidade)
    except (TypeError, ValueError):
        raise ValueError("Informe a quantidade de acompanhantes.") from None
    if quantidade < 1:
        raise ValueError("A quantidade de acompanhantes deve ser maior que zero.")
    refeicoes = sorted(set(refeicoes or []))
    if not refeicoes:
        raise ValueError("Selecione ao menos uma refeição autorizada.")
    for refeicao in refeicoes:
        _validar_refeicao(refeicao)
    if not str(justificativa or "").strip() or not str(autorizado_por or "").strip():
        raise ValueError("Justificativa e responsável pela autorização são obrigatórios.")
    try:
        inicio = datetime.fromisoformat(inicio_vigencia)
        fim = datetime.fromisoformat(fim_vigencia) if fim_vigencia else None
    except (TypeError, ValueError):
        raise ValueError("Informe a vigência em data e hora válidas.") from None
    if fim and fim <= inicio:
        raise ValueError("O término deve ser posterior ao início.")
    with conectar(db_path) as conn:
        cur = conn.execute("""
            INSERT INTO Refeicoes_Autorizacoes_Acompanhante(
                id_paciente,nome_paciente_snapshot,leito_snapshot,quantidade_acompanhantes,
                refeicoes_json,justificativa,autorizado_por,registrado_por,inicio_vigencia,fim_vigencia,
                situacao,criado_em
            ) VALUES(?,?,?,?,?,?,?,?,?,?,'ativa',?)
        """, (str(id_paciente), str(nome_paciente).strip(), str(leito).strip(), quantidade,
              json.dumps(refeicoes, ensure_ascii=False), justificativa.strip(),
              autorizado_por.strip(), str(registrado_por or "").strip() or None,
              inicio.isoformat(), fim.isoformat() if fim else None, _agora()))
        return cur.lastrowid


def encerrar_autorizacao_acompanhante(db_path, id_autorizacao, situacao="encerrada"):
    if situacao not in ("encerrada", "cancelada"):
        raise ValueError("Situação de encerramento inválida.")
    with conectar(db_path) as conn:
        cur = conn.execute("""
            UPDATE Refeicoes_Autorizacoes_Acompanhante SET situacao=?
            WHERE id_autorizacao=? AND situacao='ativa'
        """, (situacao, int(id_autorizacao)))
        return cur.rowcount == 1


def _janela_permite(conn, publico, refeicao, instante):
    if publico == "acompanhante":
        return True
    row = conn.execute(
        "SELECT inicio,fim FROM Refeicoes_Janelas WHERE publico=? AND refeicao=?",
        (publico, refeicao)
    ).fetchone()
    if not row:
        raise ValueError(f"Configure a janela de {refeicao} para {publico} antes de registrar o serviço.")
    # O servidor já normaliza os horários para America/Recife antes de chamar este módulo.
    hora = instante.time().replace(tzinfo=None)
    ini, fim = _hora(row["inicio"], "início"), _hora(row["fim"], "fim")
    return ini <= hora <= fim if ini < fim else (hora >= ini or hora <= fim)


def registrar_refeicao_servida(
    db_path, *, servido_em, refeicao, publico, destinatario_nome,
    quantidade=1, unidade="porcao", valor_unitario=None,
    destinatario_id=None, id_paciente=None, nome_paciente=None, leito=None,
    id_autorizacao_acompanhante=None, usuario_registro=None, observacao=None
):
    """Grava fato de serviço com snapshots; nunca consulta o ocupante atual do leito."""
    _validar_refeicao(refeicao)
    _validar_publico(publico)
    try:
        instante = datetime.fromisoformat(servido_em)
    except (TypeError, ValueError):
        raise ValueError("Informe a data e hora efetiva em que a refeição foi servida.") from None
    try:
        quantidade = float(quantidade)
    except (TypeError, ValueError):
        raise ValueError("Quantidade inválida.") from None
    if not math.isfinite(quantidade) or quantidade <= 0:
        raise ValueError("A quantidade deve ser maior que zero.")
    if valor_unitario in (None, ""):
        preco = custo = None
    else:
        try:
            preco = float(valor_unitario)
        except (TypeError, ValueError):
            raise ValueError("Valor unitário inválido.") from None
        if not math.isfinite(preco) or preco < 0:
            raise ValueError("Valor unitário inválido.")
        custo = round(preco * quantidade, 6)
    if not str(destinatario_nome or "").strip():
        raise ValueError("Identifique quem recebeu a refeição.")
    if publico == "paciente" and not str(id_paciente or "").strip():
        raise ValueError("O serviço ao paciente exige o identificador do paciente/internação.")
    if publico == "paciente" and (not str(nome_paciente or "").strip() or not str(leito or "").strip()):
        raise ValueError("O serviço ao paciente exige snapshots do nome e do leito.")
    if publico == "acompanhante" and not id_autorizacao_acompanhante:
        raise ValueError("A refeição de acompanhante exige autorização da assistência social.")
    categoria = {"paciente": "pacientes", "funcionario": "funcionarios",
                 "acompanhante": "acompanhantes"}[publico]
    with conectar(db_path) as conn:
        if not _janela_permite(conn, publico, refeicao, instante):
            raise ValueError("O horário informado está fora da janela configurada.")
        if publico == "acompanhante":
            auth = conn.execute("""
                SELECT * FROM Refeicoes_Autorizacoes_Acompanhante
                WHERE id_autorizacao=? AND situacao='ativa'
            """, (int(id_autorizacao_acompanhante),)).fetchone()
            if not auth:
                raise ValueError("Autorização de acompanhante inexistente ou inativa.")
            inicio = datetime.fromisoformat(auth["inicio_vigencia"])
            fim = datetime.fromisoformat(auth["fim_vigencia"]) if auth["fim_vigencia"] else None
            instante_comparacao = instante
            zona = instante.tzinfo or inicio.tzinfo
            if instante_comparacao.tzinfo is None and zona is not None:
                instante_comparacao = instante_comparacao.replace(tzinfo=zona)
            if inicio.tzinfo is None and instante_comparacao.tzinfo is not None:
                inicio = inicio.replace(tzinfo=instante_comparacao.tzinfo)
            if fim is not None and fim.tzinfo is None and instante_comparacao.tzinfo is not None:
                fim = fim.replace(tzinfo=instante_comparacao.tzinfo)
            permitidas = json.loads(auth["refeicoes_json"])
            if str(id_paciente or "") != auth["id_paciente"]:
                raise ValueError("A autorização pertence a outro paciente, não ao leito atual.")
            if refeicao not in permitidas or instante_comparacao < inicio or (fim and instante_comparacao > fim):
                raise ValueError("A refeição ou o horário não está coberto pela autorização.")
            ja_servidas = conn.execute("""
                SELECT COALESCE(SUM(quantidade),0) FROM Refeicoes_Servidas
                WHERE id_autorizacao_acompanhante=? AND data_refeicao=? AND refeicao=?
            """, (int(id_autorizacao_acompanhante), instante_registro_data(instante), refeicao)).fetchone()[0]
            if float(ja_servidas or 0) + quantidade > auth["quantidade_acompanhantes"]:
                raise ValueError("A quantidade total registrada nesta refeição excede a autorização da assistência social.")
            if not str(nome_paciente or "").strip() or not str(leito or "").strip():
                raise ValueError("O serviço do acompanhante exige o paciente e o leito atuais.")
        instante_registro = instante
        cur = conn.execute("""
            INSERT INTO Refeicoes_Servidas(
                servido_em,data_refeicao,refeicao,pubLico,destinatario_id,
                destinatario_nome_snapshot,id_paciente,nome_paciente_snapshot,leito_snapshot,
                quantidade,unidade,valor_unitario_snapshot,custo_total_snapshot,
                categoria_custo,id_autorizacao_acompanhante,usuario_registro,observacao,criado_em
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (instante_registro.isoformat(), instante_registro.date().isoformat(), refeicao, publico,
              str(destinatario_id) if destinatario_id is not None else None,
              str(destinatario_nome).strip(), str(id_paciente) if id_paciente is not None else None,
              nome_paciente, leito, quantidade, str(unidade or "porcao"), preco, custo,
              categoria, id_autorizacao_acompanhante, usuario_registro, observacao, _agora()))
        return cur.lastrowid


def listar_refeicoes_servidas(db_path, inicio, fim, publico=None):
    if publico is not None:
        _validar_publico(publico)
    with conectar(db_path) as conn:
        sql = "SELECT * FROM Refeicoes_Servidas WHERE data_refeicao BETWEEN ? AND ?"
        args = [str(inicio), str(fim)]
        if publico:
            sql += " AND publico=?"
            args.append(publico)
        sql += " ORDER BY servido_em,id_servico"
        return [dict(r) for r in conn.execute(sql, args)]


def resumo_custos(db_path, inicio, fim):
    with conectar(db_path) as conn:
        rows = conn.execute("""
            SELECT categoria_custo,COUNT(*) AS servicos,SUM(quantidade) AS quantidade,
                   SUM(custo_total_snapshot) AS custo
            FROM Refeicoes_Servidas WHERE data_refeicao BETWEEN ? AND ?
            GROUP BY categoria_custo ORDER BY categoria_custo
        """, (str(inicio), str(fim))).fetchall()
    return {r["categoria_custo"]: dict(r) for r in rows}


def listar_autorizacoes_acompanhante(db_path, id_paciente=None, situacao=None):
    """Consulta autorizações sem depender do ocupante atual do leito."""
    sql = "SELECT * FROM Refeicoes_Autorizacoes_Acompanhante WHERE 1=1"
    args = []
    if id_paciente:
        sql += " AND id_paciente=?"
        args.append(str(id_paciente))
    if situacao:
        if situacao not in ("ativa", "encerrada", "cancelada"):
            raise ValueError("Situação de autorização inválida.")
        sql += " AND situacao=?"
        args.append(situacao)
    sql += " ORDER BY criado_em DESC,id_autorizacao DESC"
    with conectar(db_path) as conn:
        saida = []
        for row in conn.execute(sql, args):
            item = dict(row)
            try:
                item["refeicoes"] = json.loads(item.pop("refeicoes_json") or "[]")
            except (TypeError, ValueError):
                item["refeicoes"] = []
            saida.append(item)
        return saida


def remover_janela(db_path, publico, refeicao):
    """Remove uma janela explicitamente; sem janela, o serviço fica bloqueado."""
    _validar_publico(publico, permitir_acompanhante=False)
    _validar_refeicao(refeicao)
    with conectar(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM Refeicoes_Janelas WHERE publico=? AND refeicao=?",
            (publico, refeicao)
        )
        return cur.rowcount == 1


def listar_precos_refeicoes(db_path, publico=None):
    if publico is not None:
        _validar_publico(publico)
    with conectar(db_path) as conn:
        sql = "SELECT * FROM Refeicoes_Precos"
        args = ()
        if publico:
            sql += " WHERE publico=?"
            args = (publico,)
        sql += " ORDER BY publico,refeicao"
        return [dict(r) for r in conn.execute(sql, args)]


def salvar_preco_refeicao(db_path, publico, refeicao, valor_unitario):
    _validar_publico(publico)
    _validar_refeicao(refeicao)
    try:
        valor = float(valor_unitario)
    except (TypeError, ValueError):
        raise ValueError("Informe um valor unitário válido.") from None
    if not math.isfinite(valor) or valor < 0:
        raise ValueError("O valor unitário não pode ser negativo.")
    with conectar(db_path) as conn:
        conn.execute("""
            INSERT INTO Refeicoes_Precos(publico,refeicao,valor_unitario,atualizado_em)
            VALUES(?,?,?,?)
            ON CONFLICT(publico,refeicao) DO UPDATE SET
                valor_unitario=excluded.valor_unitario,atualizado_em=excluded.atualizado_em
        """, (publico, refeicao, valor, _agora()))


def remover_preco_refeicao(db_path, publico, refeicao):
    _validar_publico(publico)
    _validar_refeicao(refeicao)
    with conectar(db_path) as conn:
        cur = conn.execute("DELETE FROM Refeicoes_Precos WHERE publico=? AND refeicao=?",
                           (publico, refeicao))
        return cur.rowcount == 1


STATUS_REFEICAO_DIA = (
    "ofertada", "consumida", "nao_realizada",
    "nao_ofertada", "pendente", "fora_periodo",
)


def _data_iso(valor):
    texto = str(valor or "").strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto[:10], formato).date().isoformat()
        except (TypeError, ValueError):
            continue
    raise ValueError("Informe uma data válida no formato DD/MM/AAAA.") from None


def _instante_iso(valor, campo):
    texto = str(valor or "").strip().replace("Z", "+00:00")
    instante = None
    for formato in ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S",
                    "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            instante = datetime.strptime(texto, formato)
            break
        except (TypeError, ValueError):
            continue
    if instante is None:
        try:
            instante = datetime.fromisoformat(texto)
        except (TypeError, ValueError):
            raise ValueError(f"Informe {campo} em data e hora válidas (DD/MM/AAAA HH:MM).") from None
    return instante.isoformat(timespec="seconds")


def salvar_permanencia_paciente(
    db_path, *, id_paciente, id_episodio, inicio_em, nome_paciente,
    fim_em=None, setor=None, usuario_registro=None
):
    """Registra início e saída de um episódio de internação, sem inferir refeições."""
    paciente = str(id_paciente or "").strip()
    episodio = str(id_episodio or "").strip()
    nome = str(nome_paciente or "").strip()
    if not paciente or not episodio or not nome:
        raise ValueError("Identificador do paciente, episódio e nome são obrigatórios.")
    inicio = _instante_iso(inicio_em, "início da permanência")
    fim = _instante_iso(fim_em, "fim da permanência") if fim_em else None
    dt_inicio = datetime.fromisoformat(inicio)
    dt_fim = datetime.fromisoformat(fim) if fim else None
    if dt_fim and dt_fim <= dt_inicio:
        raise ValueError("A saída/alta deve ocorrer depois do início da permanência.")
    agora = _agora()
    with conectar(db_path) as conn:
        anterior = conn.execute(
            "SELECT * FROM Refeicoes_Permanencias_Paciente WHERE id_paciente=? AND id_episodio=?",
            (paciente, episodio),
        ).fetchone()
        if anterior and all((
            anterior["inicio_em"] == inicio, anterior["fim_em"] == fim,
            anterior["nome_paciente_snapshot"] == nome,
            anterior["setor_snapshot"] == (str(setor or "").strip() or None),
        )):
            return dict(anterior)
        conn.execute("""
            INSERT INTO Refeicoes_Permanencias_Paciente(
                id_paciente,id_episodio,inicio_em,fim_em,nome_paciente_snapshot,
                setor_snapshot,usuario_registro,criado_em,atualizado_em
            ) VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id_paciente,id_episodio) DO UPDATE SET
                inicio_em=excluded.inicio_em,fim_em=excluded.fim_em,
                nome_paciente_snapshot=excluded.nome_paciente_snapshot,
                setor_snapshot=excluded.setor_snapshot,
                usuario_registro=excluded.usuario_registro,atualizado_em=excluded.atualizado_em
        """, (paciente, episodio, inicio, fim, nome, str(setor or "").strip() or None,
              str(usuario_registro or "").strip() or None, agora, agora))
        atual = conn.execute(
            "SELECT * FROM Refeicoes_Permanencias_Paciente WHERE id_paciente=? AND id_episodio=?",
            (paciente, episodio),
        ).fetchone()
        conn.execute("""
            INSERT INTO Refeicoes_Permanencias_Historico(
                id_permanencia,id_paciente,id_episodio,antes_json,depois_json,usuario_registro,alterado_em
            ) VALUES(?,?,?,?,?,?,?)
        """, (atual["id_permanencia"], paciente, episodio,
              json.dumps(dict(anterior) if anterior else None, ensure_ascii=False),
              json.dumps(dict(atual), ensure_ascii=False),
              str(usuario_registro or "").strip() or None, agora))
        return dict(atual)


def obter_permanencia_paciente(db_path, id_paciente, id_episodio):
    with conectar(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM Refeicoes_Permanencias_Paciente WHERE id_paciente=? AND id_episodio=?",
            (str(id_paciente or ""), str(id_episodio or "")),
        ).fetchone()
        return dict(row) if row else None


def salvar_status_refeicao_paciente(
    db_path, *, id_paciente, data_refeicao, refeicao, status,
    nome_paciente, id_episodio="", ofertada=None, consumo_percentual=None,
    observacao=None, leito=None, setor=None, usuario_registro=None
):
    """Cria/atualiza o estado diário por paciente, data, refeição e episódio.

    'ofertada' e 'consumida' são estados distintos. Ausência de registro continua pendente.
    """
    paciente = str(id_paciente or "").strip()
    episodio = str(id_episodio or "").strip()
    nome = str(nome_paciente or "").strip()
    if not paciente or not nome:
        raise ValueError("O registro exige identificador estável e nome do paciente.")
    data = _data_iso(data_refeicao)
    _validar_refeicao(refeicao)
    if status not in STATUS_REFEICAO_DIA:
        raise ValueError("Situação da refeição inválida.")
    if status in ("ofertada", "consumida", "nao_realizada"):
        ofertada = True
    elif status in ("nao_ofertada", "fora_periodo"):
        ofertada = False
    elif ofertada not in (None, True, False, 0, 1):
        raise ValueError("Informe se a refeição foi ofertada.")
    if consumo_percentual in (None, ""):
        consumo = None
    else:
        try:
            consumo = float(consumo_percentual)
        except (TypeError, ValueError):
            raise ValueError("Percentual de consumo inválido.") from None
        if not math.isfinite(consumo) or not 0 <= consumo <= 100:
            raise ValueError("O consumo deve ficar entre 0 e 100%.")
        if status != "consumida":
            raise ValueError("Percentual de consumo só pode ser informado quando o estado é consumida.")
        if consumo <= 0:
            raise ValueError("Consumo de 0% deve ser registrado como não realizada, não como consumida.")
    if status == "consumida" and ofertada is not True:
        raise ValueError("Uma refeição consumida precisa estar registrada como ofertada.")
    agora = _agora()
    oferta = None if ofertada is None else int(bool(ofertada))
    obs = str(observacao or "").strip()[:1000] or None
    usuario = str(usuario_registro or "").strip() or None
    with conectar(db_path) as conn:
        anterior = conn.execute("""
            SELECT * FROM Refeicoes_Paciente_Dia
            WHERE id_paciente=? AND id_episodio=? AND data_refeicao=? AND refeicao=?
        """, (paciente, episodio, data, refeicao)).fetchone()
        if anterior and all((
            anterior["status"] == status,
            anterior["oferta_confirmada"] == oferta,
            anterior["consumo_percentual"] == consumo,
            anterior["observacao"] == obs,
            anterior["nome_paciente_snapshot"] == nome,
            anterior["leito_snapshot"] == (str(leito or "").strip() or None),
            anterior["setor_snapshot"] == (str(setor or "").strip() or None),
        )):
            return dict(anterior)
        conn.execute("""
            INSERT INTO Refeicoes_Paciente_Dia(
                id_paciente,id_episodio,data_refeicao,refeicao,status,oferta_confirmada,
                consumo_percentual,observacao,nome_paciente_snapshot,leito_snapshot,
                setor_snapshot,usuario_registro,criado_em,atualizado_em
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id_paciente,id_episodio,data_refeicao,refeicao) DO UPDATE SET
                status=excluded.status,oferta_confirmada=excluded.oferta_confirmada,
                consumo_percentual=excluded.consumo_percentual,observacao=excluded.observacao,
                nome_paciente_snapshot=excluded.nome_paciente_snapshot,
                leito_snapshot=excluded.leito_snapshot,setor_snapshot=excluded.setor_snapshot,
                usuario_registro=excluded.usuario_registro,atualizado_em=excluded.atualizado_em
        """, (paciente, episodio, data, refeicao, status, oferta, consumo, obs, nome,
              str(leito or "").strip() or None, str(setor or "").strip() or None,
              usuario, agora, agora))
        atual = conn.execute("""
            SELECT * FROM Refeicoes_Paciente_Dia
            WHERE id_paciente=? AND id_episodio=? AND data_refeicao=? AND refeicao=?
        """, (paciente, episodio, data, refeicao)).fetchone()
        conn.execute("""
            INSERT INTO Refeicoes_Paciente_Dia_Historico(
                id_status,id_paciente,id_episodio,data_refeicao,refeicao,
                antes_json,depois_json,usuario_registro,alterado_em
            ) VALUES(?,?,?,?,?,?,?,?,?)
        """, (atual["id_status"], paciente, episodio, data, refeicao,
              json.dumps(dict(anterior) if anterior else None, ensure_ascii=False),
              json.dumps(dict(atual), ensure_ascii=False), usuario, agora))
        return dict(atual)


def listar_status_refeicoes_paciente(db_path, id_paciente, data_refeicao, id_episodio=""):
    paciente = str(id_paciente or "").strip()
    if not paciente:
        return []
    data = _data_iso(data_refeicao)
    with conectar(db_path) as conn:
        rows = conn.execute("""
            SELECT * FROM Refeicoes_Paciente_Dia
            WHERE id_paciente=? AND id_episodio=? AND data_refeicao=?
            ORDER BY CASE refeicao
                WHEN 'desjejum' THEN 1 WHEN 'colacao' THEN 2 WHEN 'almoco' THEN 3
                WHEN 'lanche' THEN 4 WHEN 'jantar' THEN 5 WHEN 'ceia' THEN 6 ELSE 7 END
        """, (paciente, str(id_episodio or "").strip(), data)).fetchall()
        return [dict(row) for row in rows]


def historico_status_refeicoes_paciente(db_path, id_paciente, data_refeicao, id_episodio=""):
    paciente = str(id_paciente or "").strip()
    data = _data_iso(data_refeicao)
    with conectar(db_path) as conn:
        rows = conn.execute("""
            SELECT * FROM Refeicoes_Paciente_Dia_Historico
            WHERE id_paciente=? AND id_episodio=? AND data_refeicao=?
            ORDER BY alterado_em,id_historico
        """, (paciente, str(id_episodio or "").strip(), data)).fetchall()
        return [dict(row) for row in rows]


def listar_permanencias_paciente(db_path, id_paciente):
    paciente = str(id_paciente or "").strip()
    if not paciente:
        return []
    with conectar(db_path) as conn:
        rows = conn.execute("""
            SELECT * FROM Refeicoes_Permanencias_Paciente
            WHERE id_paciente=? ORDER BY inicio_em DESC,id_permanencia DESC
        """, (paciente,)).fetchall()
        return [dict(row) for row in rows]


def listar_status_refeicoes_periodo(db_path, inicio, fim, *, setor=None, refeicao=None, status=None):
    """Lista estados efetivamente registrados, sem converter ausência em zero.

    A consulta é exclusivamente operacional; não transforma status de refeição
    em custo financeiro nem presume consumo integral a partir da oferta.
    """
    data_inicio = _data_iso(inicio)
    data_fim = _data_iso(fim)
    if not data_inicio or not data_fim or data_inicio > data_fim:
        raise ValueError("Informe um intervalo de datas válido.")
    if refeicao:
        _validar_refeicao(refeicao)
    if status and status not in STATUS_REFEICAO_DIA:
        raise ValueError("Situação da refeição inválida.")
    sql = (
        "SELECT * FROM Refeicoes_Paciente_Dia "
        "WHERE data_refeicao BETWEEN ? AND ?"
    )
    args = [data_inicio, data_fim]
    if setor:
        sql += " AND setor_snapshot=?"
        args.append(str(setor))
    if refeicao:
        sql += " AND refeicao=?"
        args.append(refeicao)
    if status:
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY data_refeicao,setor_snapshot,refeicao,nome_paciente_snapshot,id_status"
    with conectar(db_path) as conn:
        return [dict(row) for row in conn.execute(sql, args)]


def resumo_status_refeicoes_periodo(db_path, inicio, fim, *, setor=None, refeicao=None, status=None):
    """Agrega somente registros existentes, mantendo oferta e consumo separados."""
    linhas = listar_status_refeicoes_periodo(
        db_path, inicio, fim, setor=setor, refeicao=refeicao, status=status
    )
    por_situacao = {}
    por_refeicao = {}
    for linha in linhas:
        status = linha["status"]
        refeicao = linha["refeicao"]
        por_situacao[status] = por_situacao.get(status, 0) + 1
        por_refeicao.setdefault(refeicao, {})
        por_refeicao[refeicao][status] = por_refeicao[refeicao].get(status, 0) + 1
    return {
        "total_registros": len(linhas),
        "por_situacao": por_situacao,
        "por_refeicao": por_refeicao,
        "observacao": (
            "Totais representam registros existentes. Ausência de registro não é "
            "contabilizada como não realizada, não ofertada ou consumo zero."
        ),
    }


def listar_status_refeicoes_paciente_data(db_path, id_paciente, data_refeicao):
    paciente = str(id_paciente or "").strip()
    if not paciente:
        return []
    data = _data_iso(data_refeicao)
    with conectar(db_path) as conn:
        rows = conn.execute("""
            SELECT * FROM Refeicoes_Paciente_Dia
            WHERE id_paciente=? AND data_refeicao=?
            ORDER BY atualizado_em DESC,id_status DESC
        """, (paciente, data)).fetchall()
        return [dict(row) for row in rows]
