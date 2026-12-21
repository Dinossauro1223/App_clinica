# -*- coding: utf-8 -*-
"""Modelos editáveis de conduta e aplicações individuais no Mapa Nutricional.

O catálogo começa vazio. Cada aplicação guarda uma cópia do título, texto e
anexo do modelo naquele momento, preservando o histórico quando o modelo muda.
As sugestões clínicas automáticas de condutas de alta continuam no módulo
condutas_alta.py e não são substituídas por este catálogo.
"""
from __future__ import annotations

import mimetypes
import os
import sqlite3
import unicodedata
from contextlib import closing
from datetime import datetime

import mapa_db as mdb


MAX_ANEXO_BYTES = 25 * 1024 * 1024
MODOS_DOCUMENTO = ("editavel", "congelado")
EXTENSOES_PERMITIDAS = {
    ".pdf", ".doc", ".docx", ".odt", ".rtf", ".txt", ".csv",
    ".xls", ".xlsx", ".ppt", ".pptx", ".png", ".jpg", ".jpeg",
}


class ErroCondutasPaciente(ValueError):
    """Erro de validação ou de persistência das condutas personalizadas."""


def _agora(agora=None):
    if agora is None:
        return datetime.now().astimezone().isoformat(timespec="seconds")
    if isinstance(agora, datetime):
        return agora.isoformat(timespec="seconds")
    return str(agora)


def _conectar(db_path):
    c = mdb.conectar(db_path)
    c.row_factory = sqlite3.Row
    return c


def _validar_anexo(nome, mime, dados, modo="editavel"):
    nome = (nome or "").strip()
    modo = str(modo or "editavel").strip().lower()
    if modo not in MODOS_DOCUMENTO:
        raise ErroCondutasPaciente("Escolha se o documento da conduta será editável ou congelado.")
    if dados is None:
        if nome or mime:
            raise ErroCondutasPaciente("O nome e o tipo do arquivo precisam acompanhar o conteúdo do anexo.")
        return None, None, None, modo
    try:
        dados = bytes(dados)
    except (TypeError, ValueError):
        raise ErroCondutasPaciente("O arquivo anexado não pôde ser lido.")
    if not nome:
        raise ErroCondutasPaciente("Informe o nome do arquivo anexado.")
    extensao = os.path.splitext(nome)[1].lower()
    if extensao not in EXTENSOES_PERMITIDAS:
        raise ErroCondutasPaciente(
            "Tipo de arquivo não permitido. Anexe PDF, DOC/DOCX, ODT, RTF, TXT, "
            "CSV, XLS/XLSX, PPT/PPTX ou imagem PNG/JPG."
        )
    if len(dados) > MAX_ANEXO_BYTES:
        raise ErroCondutasPaciente("O anexo ultrapassa o limite de 25 MB.")
    mime = (mime or mimetypes.guess_type(nome)[0] or "application/octet-stream").strip()
    extensao = os.path.splitext(nome)[1].lower()
    if extensao in {".png", ".jpg", ".jpeg"} and modo == "editavel":
        raise ErroCondutasPaciente(
            "Imagens não possuem texto editável. Cadastre esse anexo como documento congelado."
        )
    return os.path.basename(nome), mime, sqlite3.Binary(dados), modo


def listar_modelos(db_path, *, incluir_inativos=False):
    """Lista títulos disponíveis sem carregar o conteúdo binário dos anexos."""
    sql = ("SELECT id_conduta, titulo, texto, arquivo_nome, arquivo_mime, arquivo_modo, ativo, "
           "criado_em, atualizado_em FROM Mapa_Condutas_Modelos")
    if not incluir_inativos:
        sql += " WHERE ativo=1"
    sql += " ORDER BY titulo COLLATE NOCASE, id_conduta"
    try:
        with closing(_conectar(db_path)) as c:
            return [dict(r) for r in c.execute(sql)]
    except sqlite3.OperationalError as exc:
        if "Mapa_Condutas_Modelos" in str(exc):
            raise ErroCondutasPaciente(
                "O banco ainda não recebeu a atualização do catálogo de condutas. "
                "Feche e abra o NutriLab atualizado."
            ) from exc
        raise


def obter_modelo(db_path, id_conduta):
    try:
        with closing(_conectar(db_path)) as c:
            row = c.execute(
                "SELECT * FROM Mapa_Condutas_Modelos WHERE id_conduta=?", (int(id_conduta),)
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if "Mapa_Condutas_Modelos" in str(exc):
            raise ErroCondutasPaciente("O catálogo de condutas ainda não foi criado. Atualize o NutriLab.") from exc
        raise
    return dict(row) if row else None


def salvar_modelo(db_path, titulo, texto="", *, id_conduta=None, arquivo_nome=None,
                  arquivo_mime=None, arquivo_conteudo=None, arquivo_modo="editavel", agora=None):
    """Cria ou edita um tipo de conduta; anexo é opcional e fica armazenado no banco."""
    titulo = " ".join(str(titulo or "").split())
    texto = str(texto or "").strip()
    if not titulo:
        raise ErroCondutasPaciente("Informe o título da conduta.")
    if len(titulo) > 120:
        raise ErroCondutasPaciente("O título deve ter no máximo 120 caracteres.")
    if len(texto) > 100_000:
        raise ErroCondutasPaciente("O texto da conduta ultrapassa o limite de 100.000 caracteres.")
    arquivo_nome, arquivo_mime, arquivo_conteudo, arquivo_modo = _validar_anexo(
        arquivo_nome, arquivo_mime, arquivo_conteudo, arquivo_modo
    )
    quando = _agora(agora)
    try:
        with closing(_conectar(db_path)) as c:
            if id_conduta is None:
                cur = c.execute(
                    "INSERT INTO Mapa_Condutas_Modelos "
                    "(titulo, texto, arquivo_nome, arquivo_mime, arquivo_conteudo, arquivo_modo, ativo, criado_em, atualizado_em) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
                    (titulo, texto, arquivo_nome, arquivo_mime, arquivo_conteudo, arquivo_modo, quando, quando),
                )
                novo = int(cur.lastrowid)
            else:
                novo = int(id_conduta)
                cur = c.execute(
                    "UPDATE Mapa_Condutas_Modelos SET titulo=?, texto=?, arquivo_nome=?, arquivo_mime=?, "
                    "arquivo_conteudo=?, arquivo_modo=?, atualizado_em=? WHERE id_conduta=? AND ativo=1",
                    (titulo, texto, arquivo_nome, arquivo_mime, arquivo_conteudo, arquivo_modo, quando, novo),
                )
                if not cur.rowcount:
                    raise ErroCondutasPaciente("Esta conduta não existe ou já foi arquivada.")
            c.commit()
            return novo
    except sqlite3.IntegrityError as exc:
        if "titulo" in str(exc).lower() or "unique" in str(exc).lower():
            raise ErroCondutasPaciente("Já existe uma conduta cadastrada com esse título.") from exc
        raise


def arquivar_modelo(db_path, id_conduta, *, agora=None):
    """Retira o modelo do menu sem apagar aplicações e anexos do histórico."""
    with closing(_conectar(db_path)) as c:
        cur = c.execute(
            "UPDATE Mapa_Condutas_Modelos SET ativo=0, atualizado_em=? "
            "WHERE id_conduta=? AND ativo=1",
            (_agora(agora), int(id_conduta)),
        )
        c.commit()
        return bool(cur.rowcount)


def aplicar_conduta(db_path, id_registro, id_paciente, id_conduta, *, por=None, agora=None):
    """Aplica ao registro atual e congela uma cópia integral do modelo."""
    id_registro, id_paciente, id_conduta = int(id_registro), int(id_paciente), int(id_conduta)
    quando = _agora(agora)
    try:
        with closing(_conectar(db_path)) as c:
            registro = c.execute(
                "SELECT id_paciente FROM Mapa_Registros WHERE id_registro=?", (id_registro,)
            ).fetchone()
            if not registro or registro["id_paciente"] is None:
                raise ErroCondutasPaciente("O registro selecionado não está vinculado a um paciente cadastrado.")
            if int(registro["id_paciente"]) != id_paciente:
                raise ErroCondutasPaciente("O paciente mudou neste leito. Atualize o mapa antes de aplicar a conduta.")
            modelo = c.execute(
                "SELECT * FROM Mapa_Condutas_Modelos WHERE id_conduta=? AND ativo=1", (id_conduta,)
            ).fetchone()
            if not modelo:
                raise ErroCondutasPaciente("Selecione uma conduta ativa do catálogo.")
            cur = c.execute(
                "INSERT INTO Mapa_Condutas_Aplicadas "
                "(id_registro, id_paciente, id_conduta, titulo_snapshot, texto_snapshot, "
                "arquivo_nome_snapshot, arquivo_mime_snapshot, arquivo_conteudo_snapshot, arquivo_modo_snapshot, "
                "aplicado_em, aplicado_por) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (id_registro, id_paciente, id_conduta, modelo["titulo"], modelo["texto"],
                 modelo["arquivo_nome"], modelo["arquivo_mime"], modelo["arquivo_conteudo"],
                 modelo["arquivo_modo"] or "editavel", quando, str(por or "").strip() or None),
            )
            c.commit()
            return int(cur.lastrowid)
    except sqlite3.IntegrityError as exc:
        detalhe = str(exc).casefold()
        if "unique" in detalhe or "já registrada e imutável" in detalhe:
            raise ErroCondutasPaciente("Esta conduta já foi aplicada ao registro atual.") from exc
        raise


def listar_aplicadas(db_path, id_registro=None, *, id_paciente=None):
    """Lista o histórico do paciente ou de um registro, sem carregar anexos de outros pacientes."""
    if id_registro is None and id_paciente is None:
        raise ErroCondutasPaciente("Informe o paciente ou o registro para consultar as condutas aplicadas.")
    filtros, parametros = [], []
    if id_registro is not None:
        filtros.append("A.id_registro=?")
        parametros.append(int(id_registro))
    if id_paciente is not None:
        filtros.append("A.id_paciente=?")
        parametros.append(int(id_paciente))
    sql = (
        "SELECT A.id_aplicacao, A.id_registro, A.id_paciente, A.id_conduta, A.titulo_snapshot, "
        "A.texto_snapshot, A.arquivo_nome_snapshot, A.arquivo_mime_snapshot, A.arquivo_modo_snapshot, A.aplicado_em, A.aplicado_por, "
        "R.data AS data_registro, L.codigo AS leito_codigo, S.nome AS setor_nome "
        "FROM Mapa_Condutas_Aplicadas A "
        "LEFT JOIN Mapa_Registros R ON R.id_registro=A.id_registro "
        "LEFT JOIN Mapa_Leitos L ON L.id_leito=R.id_leito "
        "LEFT JOIN Mapa_Setores S ON S.id_setor=L.id_setor "
        "WHERE " + " AND ".join(filtros) +
        " ORDER BY A.aplicado_em DESC, A.id_aplicacao DESC"
    )
    try:
        with closing(_conectar(db_path)) as c:
            return [dict(r) for r in c.execute(sql, parametros)]
    except sqlite3.OperationalError as exc:
        if "Mapa_Condutas_Aplicadas" in str(exc):
            raise ErroCondutasPaciente("O histórico de aplicações de condutas ainda não foi criado. Atualize o NutriLab.") from exc
        raise


def obter_anexo_aplicado(db_path, id_aplicacao, *, id_paciente):
    """Carrega o BLOB somente sob demanda e valida que pertence ao paciente atual."""
    try:
        with closing(_conectar(db_path)) as c:
            row = c.execute(
                "SELECT arquivo_nome_snapshot, arquivo_mime_snapshot, arquivo_conteudo_snapshot, arquivo_modo_snapshot "
                "FROM Mapa_Condutas_Aplicadas WHERE id_aplicacao=? AND id_paciente=?",
                (int(id_aplicacao), int(id_paciente)),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if "Mapa_Condutas_Aplicadas" in str(exc):
            raise ErroCondutasPaciente("O histórico de aplicações ainda não foi criado. Atualize o NutriLab.") from exc
        raise
    if not row or row["arquivo_conteudo_snapshot"] is None:
        raise ErroCondutasPaciente("O documento não está disponível nesta aplicação.")
    return dict(row)


def listar_aplicadas_internacao_atual(db_path, id_registro):
    """Lista documentos aplicados durante a internação que contém o registro informado.

    Registros encerrados por transferência interna permanecem na mesma internação.
    Uma alta hospitalar anterior (alta sem motivo de transferência interna) inicia
    uma nova fronteira e impede que documentos de uma internação antiga sejam
    incorporados ao DOCX da internação atual.
    """
    try:
        id_registro = int(id_registro)
    except (TypeError, ValueError):
        raise ErroCondutasPaciente("Registro clínico inválido para montar o documento de alta.")
    with closing(_conectar(db_path)) as c:
        atual = c.execute(
            "SELECT id_registro, id_paciente, data, criado_em FROM Mapa_Registros WHERE id_registro=?",
            (id_registro,),
        ).fetchone()
        if not atual or atual["id_paciente"] is None:
            raise ErroCondutasPaciente("O registro não está vinculado a um paciente cadastrado.")
        linhas = [dict(r) for r in c.execute(
            "SELECT id_registro, data, criado_em, alta_em, alta_motivo "
            "FROM Mapa_Registros WHERE id_paciente=? ORDER BY data, criado_em, id_registro",
            (atual["id_paciente"],),
        )]
    def transferencia_interna(motivo):
        bruto = str(motivo or "").casefold()
        normalizado = "".join(
            ch for ch in unicodedata.normalize("NFKD", bruto)
            if not unicodedata.combining(ch)
        )
        return "transfer" in normalizado and "intern" in normalizado

    def instante(valor):
        if not valor:
            return None
        bruto = str(valor).strip().replace("Z", "+00:00")
        try:
            momento = datetime.fromisoformat(bruto)
        except ValueError:
            try:
                momento = datetime.strptime(bruto, "%Y-%m-%d %H:%M")
            except ValueError:
                try:
                    momento = datetime.strptime(bruto, "%Y-%m-%d")
                except ValueError:
                    return None
        if momento.tzinfo is not None:
            momento = momento.astimezone().replace(tzinfo=None)
        return momento

    data_atual = str(atual["data"] or "")
    criado_atual = instante(atual["criado_em"])
    altas_anteriores = []
    for linha in linhas:
        alta_em = instante(linha.get("alta_em"))
        data_linha = str(linha.get("data") or "")
        if (
            alta_em is not None
            and not transferencia_interna(linha.get("alta_motivo"))
            and (
                data_linha < data_atual
                or (
                    data_linha == data_atual
                    and criado_atual is not None
                    and alta_em <= criado_atual
                )
            )
        ):
            altas_anteriores.append(linha)

    ultima_alta = max(
        altas_anteriores,
        key=lambda r: (
            str(r.get("data") or ""),
            instante(r.get("alta_em")) or datetime.min,
        ),
        default=None,
    )
    data_ultima_alta = str(ultima_alta.get("data") or "") if ultima_alta else None
    instante_ultima_alta = instante(ultima_alta.get("alta_em")) if ultima_alta else None

    ids_registros = {id_registro}
    for linha in linhas:
        id_linha = int(linha["id_registro"])
        if id_linha == id_registro:
            continue
        data_linha = str(linha.get("data") or "")
        if data_linha > data_atual:
            continue
        if ultima_alta is None or data_linha > data_ultima_alta:
            ids_registros.add(id_linha)
        elif data_linha == data_ultima_alta:
            criado_linha = instante(linha.get("criado_em"))
            if (
                criado_linha is not None
                and instante_ultima_alta is not None
                and criado_linha > instante_ultima_alta
            ):
                ids_registros.add(id_linha)

    aplicadas = listar_aplicadas(db_path, id_paciente=atual["id_paciente"])
    selecionadas = [item for item in aplicadas if int(item["id_registro"]) in ids_registros]
    return sorted(
        selecionadas,
        key=lambda item: (str(item.get("aplicado_em") or ""), int(item["id_aplicacao"])),
    )


def extensao_anexo(nome):
    """Extensão segura para salvar/abrir uma cópia do documento anexado."""
    extensao = os.path.splitext(os.path.basename(str(nome or "")))[1].lower()
    return extensao if extensao in EXTENSOES_PERMITIDAS else ".bin"
