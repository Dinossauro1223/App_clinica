# -*- coding: utf-8 -*-
"""Anexos de pacientes compartilhados entre o perfil e a ficha clínica.

Os arquivos continuam em arquivos_pacientes/paciente_<id> e os metadados na
tabela legada Arquivos_Paciente, para que anexos antigos permaneçam visíveis.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import db_service


EXTENSOES_PERMITIDAS = {
    ".pdf", ".png", ".jpg", ".jpeg", ".webp",
    ".doc", ".docx", ".xls", ".xlsx", ".txt", ".rtf", ".ppt", ".pptx",
}


def _copiar_arvore_sem_sobrescrever(origem: Path, destino: Path) -> None:
    """Migra anexos legados sem substituir arquivos já presentes no destino."""
    if not origem.is_dir():
        return
    destino.mkdir(parents=True, exist_ok=True)
    for raiz, diretorios, arquivos in os.walk(origem):
        relativo = Path(raiz).relative_to(origem)
        alvo = destino / relativo
        alvo.mkdir(parents=True, exist_ok=True)
        for nome in diretorios:
            (alvo / nome).mkdir(parents=True, exist_ok=True)
        for nome in arquivos:
            origem_arquivo = Path(raiz) / nome
            destino_arquivo = alvo / nome
            if not destino_arquivo.exists() and origem_arquivo.is_file():
                shutil.copy2(origem_arquivo, destino_arquivo)


def diretorio_anexos(base_recursos=None) -> Path:
    """Resolve a pasta persistente equivalente a get_writable_path('arquivos_pacientes')."""
    if not db_service.esta_empacotado():
        raiz = Path(base_recursos) if base_recursos else db_service.raiz_aplicacao()
        destino = raiz / "arquivos_pacientes"
        destino.mkdir(parents=True, exist_ok=True)
        return destino

    destino = db_service.diretorio_dados() / "arquivos_pacientes"
    legado_executavel = Path(sys.executable).resolve().parent / "arquivos_pacientes"
    legado_recursos = (
        Path(base_recursos) if base_recursos else db_service.raiz_aplicacao()
    ) / "arquivos_pacientes"
    destino.mkdir(parents=True, exist_ok=True)
    _copiar_arvore_sem_sobrescrever(legado_executavel, destino)
    if legado_recursos.resolve() != destino.resolve():
        _copiar_arvore_sem_sobrescrever(legado_recursos, destino)
    return destino


def listar_anexos(db_path, id_paciente):
    """Lista os anexos já cadastrados para um paciente, mais recentes primeiro."""
    if id_paciente in (None, ""):
        return []
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """SELECT id_arquivo,nome_arquivo,caminho_arquivo,data_upload
               FROM Arquivos_Paciente
               WHERE id_paciente=? ORDER BY id_arquivo DESC""",
            (int(id_paciente),),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()



def desvincular_anexo(db_path, id_paciente, id_arquivo, base_recursos=None):
    """Remove o vínculo do anexo e apaga apenas a cópia interna sem outras referências.

    O arquivo original escolhido pelo usuário nunca é alterado. Arquivos legados
    armazenados fora da pasta gerenciada do paciente são apenas desvinculados.
    """
    try:
        identificador = int(id_paciente)
        arquivo_id = int(id_arquivo)
    except (TypeError, ValueError):
        raise ValueError("Paciente ou anexo inválido.")
    if identificador < 1 or arquivo_id < 1:
        raise ValueError("Paciente ou anexo inválido.")

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            """SELECT id_arquivo,id_paciente,nome_arquivo,caminho_arquivo,data_upload
               FROM Arquivos_Paciente
               WHERE id_arquivo=? AND id_paciente=?""",
            (arquivo_id, identificador),
        ).fetchone()
        if not row:
            return {"desvinculado": False, "arquivo_excluido": False}

        registro = dict(row)
        caminho = resolver_caminho_anexo(registro, identificador, base_recursos)
        caminho_real = Path(caminho).resolve() if caminho and Path(caminho).is_file() else None

        # Evita excluir uma cópia que ainda esteja associada a outro registro.
        ainda_referenciado = False
        outros = conn.execute(
            """SELECT id_arquivo,nome_arquivo,caminho_arquivo,data_upload
               FROM Arquivos_Paciente
               WHERE id_paciente=? AND id_arquivo<>?""",
            (identificador, arquivo_id),
        ).fetchall()
        if caminho_real:
            for outro in outros:
                caminho_outro = resolver_caminho_anexo(
                    dict(outro), identificador, base_recursos
                )
                if caminho_outro and Path(caminho_outro).resolve() == caminho_real:
                    ainda_referenciado = True
                    break

        pasta_paciente = (
            diretorio_anexos(base_recursos) / f"paciente_{identificador}"
        ).resolve()
        caminho_controlado = False
        if caminho_real:
            try:
                caminho_real.relative_to(pasta_paciente)
                caminho_controlado = caminho_real.is_file()
            except ValueError:
                caminho_controlado = False

        cursor = conn.execute(
            "DELETE FROM Arquivos_Paciente WHERE id_arquivo=? AND id_paciente=?",
            (arquivo_id, identificador),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return {"desvinculado": False, "arquivo_excluido": False}
        conn.commit()

        arquivo_excluido = False
        if caminho_controlado and not ainda_referenciado:
            try:
                caminho_real.unlink()
                arquivo_excluido = True
            except OSError:
                # O vínculo já foi removido; uma falha de permissão não deve
                # recriar o registro nem comprometer os demais anexos.
                arquivo_excluido = False

        return {
            "desvinculado": True,
            "arquivo_excluido": arquivo_excluido,
        }
    finally:
        conn.close()

def anexar_arquivos(db_path, id_paciente, caminhos, base_recursos=None):
    """Copia um ou vários anexos para a pasta persistente e registra-os no banco."""
    try:
        identificador = int(id_paciente)
    except (TypeError, ValueError):
        raise ValueError("Selecione um paciente cadastrado antes de anexar arquivos.")
    if identificador < 1:
        raise ValueError("ID do paciente inválido.")

    fontes = [Path(caminho) for caminho in (caminhos or [])]
    if not fontes:
        return []
    for fonte in fontes:
        if not fonte.is_file():
            raise FileNotFoundError(f"Arquivo não encontrado: {fonte}")
        if fonte.suffix.lower() not in EXTENSOES_PERMITIDAS:
            raise ValueError(f"Formato não permitido para anexos clínicos: {fonte.suffix or fonte.name}")

    conn = sqlite3.connect(str(db_path))
    copiados = []
    registrados = []
    try:
        existe = conn.execute(
            "SELECT 1 FROM Pacientes WHERE id_paciente=?",
            (identificador,),
        ).fetchone()
        if not existe:
            raise ValueError("O paciente selecionado não existe no cadastro.")
        pasta = diretorio_anexos(base_recursos) / f"paciente_{identificador}"
        pasta.mkdir(parents=True, exist_ok=True)
        agora = datetime.now().strftime("%d/%m/%Y %H:%M")
        for fonte in fontes:
            nome = fonte.name
            destino = pasta / nome
            indice = 2
            while destino.exists():
                destino = pasta / f"{fonte.stem} ({indice}){fonte.suffix}"
                indice += 1
            shutil.copy2(fonte, destino)
            copiados.append(destino)
            cursor = conn.execute(
                """INSERT INTO Arquivos_Paciente
                   (id_paciente,nome_arquivo,caminho_arquivo,data_upload)
                   VALUES(?,?,?,?)""",
                (identificador, destino.name, str(destino), agora),
            )
            registrados.append({
                "id_arquivo": int(cursor.lastrowid),
                "nome_arquivo": destino.name,
                "caminho_arquivo": str(destino),
                "data_upload": agora,
            })
        conn.commit()
        return registrados
    except Exception:
        conn.rollback()
        for caminho in copiados:
            try:
                caminho.unlink()
            except OSError:
                pass
        raise
    finally:
        conn.close()


def resolver_caminho_anexo(registro, id_paciente, base_recursos=None):
    """Usa o caminho persistido; se ele mudou, recupera pelo nome na pasta padrão."""
    caminho = Path(str(registro.get("caminho_arquivo") or ""))
    if caminho.is_file():
        return caminho
    if id_paciente in (None, ""):
        return None
    nome = str(registro.get("nome_arquivo") or caminho.name).strip()
    if not nome:
        return None
    alternativo = diretorio_anexos(base_recursos) / f"paciente_{int(id_paciente)}" / nome
    return alternativo if alternativo.is_file() else None


def abrir_anexo(caminho):
    """Abre um documento ou imagem pelo aplicativo padrão do sistema operacional."""
    caminho = Path(caminho)
    if not caminho.is_file():
        raise FileNotFoundError(f"Anexo não encontrado: {caminho}")
    if os.name == "nt":
        os.startfile(str(caminho))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(caminho)])
    else:
        subprocess.Popen(["xdg-open", str(caminho)])
    return caminho
