"""Instalação não destrutiva de versões do servidor mobile fora da pasta desktop."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import zipfile

from mobile.server_metadata import SERVICE_ID


SCHEMA = "nutrilab.mobile-server-package"
SCHEMA_VERSION = 1
NOME_PACOTE = "NutriLab-Servidor.zip"
EXECUTAVEL = "NutriLabServidor.exe"
MAX_ARQUIVOS_PACOTE = 10000
MAX_MANIFESTO_BYTES = 4 * 1024 * 1024
MAX_ARQUIVO_BYTES = 512 * 1024 * 1024
MAX_PACOTE_BYTES = 1024 * 1024 * 1024
_PADRAO_VERSAO = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


class ErroPacoteServidor(ValueError):
    """Pacote standalone inválido ou incompatível."""


def diretorio_instalacao(db_path: str | Path) -> Path:
    """Mantém as versões do serviço ao lado do banco mobile, fora do desktop."""
    return Path(db_path).expanduser().resolve().parent / "servidor_mobile"


def _versao_numerica(valor):
    if not isinstance(valor, str):
        return None
    match = _PADRAO_VERSAO.fullmatch(valor.strip())
    return tuple(int(parte) for parte in match.groups()) if match else None


def _membro_seguro(nome: str) -> bool:
    if not isinstance(nome, str) or not nome or "\\" in nome or ":" in nome:
        return False
    caminho = PurePosixPath(nome)
    return (
        not caminho.is_absolute()
        and all(parte not in ("", ".", "..") for parte in caminho.parts)
    )


def _sha256_bytes(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def _validar_manifesto(manifesto):
    if not isinstance(manifesto, dict):
        raise ErroPacoteServidor("O manifesto do servidor não é um objeto.")
    if manifesto.get("schema") != SCHEMA or manifesto.get("schema_version") != SCHEMA_VERSION:
        raise ErroPacoteServidor("Versão de manifesto do servidor não suportada.")
    if manifesto.get("service") != SERVICE_ID:
        raise ErroPacoteServidor("O pacote não pertence ao serviço operacional NutriLab.")
    versao = manifesto.get("server_version")
    if _versao_numerica(versao) is None:
        raise ErroPacoteServidor("Versão semântica inválida no manifesto do servidor.")
    if manifesto.get("executable") != EXECUTAVEL:
        raise ErroPacoteServidor("O manifesto aponta para um executável não reconhecido.")
    health_schema = manifesto.get("health_schema_version")
    if not isinstance(health_schema, int) or isinstance(health_schema, bool) or health_schema < 2:
        raise ErroPacoteServidor("Contrato de health-check do servidor não suportado.")
    versoes_api = manifesto.get("api_versions")
    if not isinstance(versoes_api, list) or "v1" not in versoes_api:
        raise ErroPacoteServidor("O servidor standalone não anuncia suporte à API v1.")
    build = manifesto.get("server_build")
    if not isinstance(build, str) or not re.fullmatch(r"[A-Za-z0-9._+-]{1,80}", build):
        raise ErroPacoteServidor("Identificador de build inválido no manifesto do servidor.")
    arquivos = manifesto.get("files")
    if not isinstance(arquivos, dict) or EXECUTAVEL not in arquivos:
        raise ErroPacoteServidor("A lista de arquivos do pacote está incompleta.")
    nomes_normalizados = set()
    for nome, digest in arquivos.items():
        if not _membro_seguro(nome):
            raise ErroPacoteServidor("Caminho inseguro no manifesto: %r" % nome)
        normalizado = PurePosixPath(nome).as_posix().casefold()
        if normalizado in nomes_normalizados:
            raise ErroPacoteServidor("Caminhos duplicados após normalização no manifesto: %s." % nome)
        nomes_normalizados.add(normalizado)
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ErroPacoteServidor("Hash SHA-256 inválido para %s." % nome)
    return manifesto


def _ler_manifesto_diretorio(pasta: Path, verificar_hashes=True):
    caminho = pasta / "manifest.json"
    if not caminho.is_file():
        raise ErroPacoteServidor("Manifesto ausente na instalação do servidor.")
    try:
        manifesto = _validar_manifesto(json.loads(caminho.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ErroPacoteServidor("Não foi possível ler o manifesto instalado.") from exc
    if verificar_hashes:
        for nome, esperado in manifesto["files"].items():
            arquivo = pasta.joinpath(*PurePosixPath(nome).parts)
            if not arquivo.is_file():
                raise ErroPacoteServidor("Arquivo ausente na instalação: %s." % nome)
            digest = hashlib.sha256()
            with arquivo.open("rb") as origem:
                for bloco in iter(lambda: origem.read(1024 * 1024), b""):
                    digest.update(bloco)
            if digest.hexdigest() != esperado:
                raise ErroPacoteServidor("Hash divergente na instalação: %s." % nome)
    return manifesto


def _validar_zip(arquivo_zip: Path):
    try:
        pacote = zipfile.ZipFile(arquivo_zip, "r")
    except (OSError, zipfile.BadZipFile) as exc:
        raise ErroPacoteServidor("O arquivo do servidor não é um ZIP válido.") from exc
    with pacote:
        membros = pacote.infolist()
        if len(membros) > MAX_ARQUIVOS_PACOTE:
            raise ErroPacoteServidor("O pacote contém arquivos demais.")
        if sum(membro.file_size for membro in membros) > MAX_PACOTE_BYTES:
            raise ErroPacoteServidor("O tamanho descompactado do pacote excede o limite permitido.")
        if any(membro.file_size > MAX_ARQUIVO_BYTES for membro in membros):
            raise ErroPacoteServidor("Um arquivo do pacote excede o limite permitido.")
        nomes = [membro.filename for membro in membros]
        if len(nomes) != len(set(nomes)):
            raise ErroPacoteServidor("O ZIP contém nomes de arquivo duplicados.")
        nomes_normalizados = set()
        for membro in membros:
            nome = membro.filename.rstrip("/") if membro.is_dir() else membro.filename
            if not _membro_seguro(nome):
                raise ErroPacoteServidor("Caminho inseguro dentro do ZIP: %r." % membro.filename)
            normalizado = PurePosixPath(nome).as_posix().casefold()
            if normalizado in nomes_normalizados:
                raise ErroPacoteServidor(
                    "O ZIP contém caminhos que colidem em sistemas sem distinção de maiúsculas/minúsculas: %s."
                    % membro.filename
                )
            nomes_normalizados.add(normalizado)
            modo = (membro.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(modo):
                raise ErroPacoteServidor("O ZIP não pode instalar links simbólicos.")
        if nomes.count("manifest.json") != 1:
            raise ErroPacoteServidor("O ZIP precisa conter um único manifest.json.")
        try:
            membro_manifesto = pacote.getinfo("manifest.json")
            if membro_manifesto.file_size > MAX_MANIFESTO_BYTES:
                raise ErroPacoteServidor("O manifesto excede o limite permitido.")
            manifesto = _validar_manifesto(json.loads(pacote.read("manifest.json").decode("utf-8")))
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError) as exc:
            raise ErroPacoteServidor("O manifesto dentro do ZIP está inválido.") from exc
        arquivos_zip = {nome for nome in nomes if nome != "manifest.json" and not nome.endswith("/")}
        if arquivos_zip != set(manifesto["files"]):
            raise ErroPacoteServidor("Os arquivos do ZIP não correspondem à lista do manifesto.")
        for nome, esperado in manifesto["files"].items():
            digest = hashlib.sha256()
            with pacote.open(nome, "r") as origem:
                for bloco in iter(lambda: origem.read(1024 * 1024), b""):
                    digest.update(bloco)
            if digest.hexdigest() != esperado:
                raise ErroPacoteServidor("Hash SHA-256 divergente no pacote: %s." % nome)
        return manifesto


def instalar_pacote_servidor(arquivo_zip: str | Path, db_path: str | Path) -> Path:
    """Instala uma versão imutável em uma pasta versionada, sem substituir versões."""
    arquivo_zip = Path(arquivo_zip).expanduser().resolve()
    manifesto = _validar_zip(arquivo_zip)
    raiz = diretorio_instalacao(db_path)
    versoes = raiz / "versions"
    versoes.mkdir(parents=True, exist_ok=True)
    versao = manifesto["server_version"]
    destino = versoes / versao

    if destino.exists():
        instalado = _ler_manifesto_diretorio(destino)
        mesma_build = (
            instalado["server_version"] == manifesto["server_version"]
            and instalado.get("server_build") == manifesto.get("server_build")
            and instalado["files"] == manifesto["files"]
        )
        if mesma_build:
            return destino / EXECUTAVEL
        raise FileExistsError(
            "A versão %s já está instalada com outro build ou conteúdo. "
            "Aumente NUTRILAB_SERVER_VERSION para publicar a nova versão."
            % versao
        )

    temporario = Path(tempfile.mkdtemp(prefix=".%s-install-" % versao, dir=str(versoes)))
    try:
        with zipfile.ZipFile(arquivo_zip, "r") as pacote:
            for membro in pacote.infolist():
                if membro.filename == "manifest.json":
                    continue
                nome = membro.filename.rstrip("/")
                if membro.is_dir():
                    (temporario / Path(*PurePosixPath(nome).parts)).mkdir(
                        parents=True, exist_ok=True
                    )
                    continue
                destino_arquivo = temporario.joinpath(*PurePosixPath(nome).parts)
                destino_arquivo.parent.mkdir(parents=True, exist_ok=True)
                with pacote.open(membro, "r") as origem, destino_arquivo.open("wb") as saida:
                    shutil.copyfileobj(origem, saida)
            (temporario / "manifest.json").write_text(
                json.dumps(manifesto, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        _ler_manifesto_diretorio(temporario, verificar_hashes=True)
        try:
            os.replace(temporario, destino)
        except FileExistsError:
            # Outra instância desktop pode instalar a mesma versão simultaneamente.
            _ler_manifesto_diretorio(destino, verificar_hashes=True)
    finally:
        if temporario.exists():
            shutil.rmtree(temporario, ignore_errors=True)
    executavel = destino / EXECUTAVEL
    if not executavel.is_file():
        raise ErroPacoteServidor("O pacote instalado não contém o executável do servidor.")
    return executavel


def listar_servidores_instalados(db_path: str | Path):
    """Lista instalações íntegras, ordenadas por versão semântica crescente."""
    raiz = diretorio_instalacao(db_path) / "versions"
    if not raiz.is_dir():
        return []
    encontrados = []
    for pasta in raiz.iterdir():
        if not pasta.is_dir():
            continue
        try:
            manifesto = _ler_manifesto_diretorio(pasta, verificar_hashes=True)
        except (OSError, ErroPacoteServidor):
            continue
        executavel = pasta / EXECUTAVEL
        encontrados.append({
            "versao": manifesto["server_version"],
            "build": manifesto.get("server_build", "unknown"),
            "executavel": executavel,
            "ordem": _versao_numerica(manifesto["server_version"]),
        })
    return sorted(encontrados, key=lambda item: item["ordem"])



def obter_servidor_anterior(
    db_path: str | Path, executavel_atual: str | Path
) -> Path | None:
    """Retorna a versão íntegra imediatamente anterior à que falhou, sem instalar/remover nada."""
    atual = Path(executavel_atual).expanduser().resolve()
    instalacoes = listar_servidores_instalados(db_path)
    item_atual = next(
        (item for item in instalacoes if item["executavel"].resolve() == atual),
        None,
    )
    if item_atual is None:
        return None
    anteriores = [
        item for item in instalacoes
        if item["ordem"] < item_atual["ordem"]
    ]
    return anteriores[-1]["executavel"] if anteriores else None


def _localizar_zip_embutido(base_recursos: str | Path) -> Path | None:
    base = Path(base_recursos).expanduser()
    candidatos = (
        base / "compartilhamento" / NOME_PACOTE,
        base / "Distribuicao" / NOME_PACOTE,
    )
    return next((caminho for caminho in candidatos if caminho.is_file()), None)


def obter_servidor_para_iniciar(db_path: str | Path, base_recursos: str | Path) -> Path | None:
    """Instala o bundle embutido se preciso e retorna a maior versão válida disponível.

    Chame somente quando não houver um servidor respondendo em /health. Uma
    instalação nova nunca encerra ou substitui o processo que estiver em execução.
    """
    instalacoes = listar_servidores_instalados(db_path)
    pacote = _localizar_zip_embutido(base_recursos)
    if pacote is not None:
        try:
            instalar_pacote_servidor(pacote, db_path)
        except FileExistsError:
            # Mesmo número de versão com conteúdo/build diferente é erro de
            # release: nunca escolher silenciosamente uma instalação anterior.
            raise
        except (OSError, ErroPacoteServidor, zipfile.BadZipFile):
            if not instalacoes:
                raise
        instalacoes = listar_servidores_instalados(db_path)
    return instalacoes[-1]["executavel"] if instalacoes else None


def metadados_servidor_instalado(executavel: str | Path) -> dict:
    """Retorna versão/build do manifesto associado ao executável instalado."""
    executavel = Path(executavel).expanduser().resolve()
    if executavel.name != EXECUTAVEL:
        raise ErroPacoteServidor("Executável standalone não reconhecido.")
    manifesto = _ler_manifesto_diretorio(executavel.parent, verificar_hashes=True)
    return {
        "server_version": manifesto["server_version"],
        "server_build": manifesto.get("server_build", "unknown"),
    }
