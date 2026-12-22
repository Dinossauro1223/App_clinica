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
from mobile import service_control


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


def precisa_preparar_banco_no_desktop(
    db_path: str | Path, servidor_standalone: bool
) -> bool:
    """Usa bootstrap desktop apenas para banco novo ou servidor legado.

    Em bancos existentes, o pacote standalone é responsável por aplicar o
    próprio esquema/migrações. O desktop só prepara um arquivo novo para manter
    a entrega da senha inicial pela interface já existente.
    """
    if not servidor_standalone:
        return True
    caminho = Path(db_path).expanduser()
    try:
        return not caminho.is_file() or caminho.stat().st_size <= 0
    except OSError:
        # Falha fechada: não presumir que um banco inacessível esteja pronto.
        return True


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
    pasta = Path(pasta)
    if pasta.is_symlink() or not pasta.is_dir():
        raise ErroPacoteServidor("A pasta da instalação não é um diretório local válido.")
    raiz_real = pasta.resolve()
    caminho = pasta / "manifest.json"
    if caminho.is_symlink() or not caminho.is_file():
        raise ErroPacoteServidor("Manifesto ausente ou inseguro na instalação do servidor.")
    try:
        manifesto = _validar_manifesto(json.loads(caminho.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ErroPacoteServidor("Não foi possível ler o manifesto instalado.") from exc
    if verificar_hashes:
        for nome, esperado in manifesto["files"].items():
            arquivo = pasta.joinpath(*PurePosixPath(nome).parts)
            if arquivo.is_symlink() or not arquivo.is_file():
                raise ErroPacoteServidor("Arquivo ausente ou inseguro na instalação: %s." % nome)
            try:
                arquivo.resolve().relative_to(raiz_real)
            except ValueError as exc:
                raise ErroPacoteServidor("Arquivo fora da pasta da instalação: %s." % nome) from exc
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
            "A versão de servidor %s já está instalada com outro build ou conteúdo. "
            "Instalações publicadas são imutáveis. Para atualizar o SERVIDOR, "
            "publique uma nova NUTRILAB_SERVER_VERSION; atualizar o desktop não exige "
            "reinstalar nem recriar o servidor."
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
    if raiz.is_symlink() or not raiz.is_dir():
        return []
    encontrados = []
    raiz_real = raiz.resolve()
    for pasta in raiz.iterdir():
        if pasta.is_symlink() or not pasta.is_dir():
            continue
        try:
            pasta.resolve().relative_to(raiz_real)
        except ValueError:
            continue
        try:
            manifesto = _ler_manifesto_diretorio(pasta, verificar_hashes=True)
        except (OSError, ErroPacoteServidor):
            continue
        if manifesto["server_version"] != pasta.name:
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


def _identidade_servidor_ativo(db_path: str | Path, url_health: str):
    """Exige health-check, banco e arquivo de controle que identifiquem a mesma instância."""
    from urllib.parse import urlsplit
    import mobile_server_manager

    destino = urlsplit(str(url_health))
    if (
        destino.scheme.lower() != "http"
        or not destino.hostname
        or destino.username
        or destino.password
        or (destino.path or "/") != "/health"
        or destino.query
    ):
        raise ErroPacoteServidor("A identificação do servidor ativo exige URL local /health.")
    try:
        import ipaddress
        endereco = ipaddress.ip_address(destino.hostname)
        loopback = endereco.is_loopback
    except ValueError:
        loopback = destino.hostname.lower() == "localhost"
    if not loopback:
        raise ErroPacoteServidor("A limpeza de versões só consulta o servidor por loopback.")

    status = mobile_server_manager.consultar_status_servidor(
        str(url_health), expected_db=db_path, timeout=1.0
    )
    if status.estado != "ready" or not status.versao or not status.build:
        raise ErroPacoteServidor(
            "A limpeza foi bloqueada: o health-check não confirmou um servidor versionado "
            "e compatível com este banco (%s)." % status.estado
        )
    try:
        controle = service_control.ler_arquivo_controle(db_path)
    except (OSError, ValueError) as exc:
        raise ErroPacoteServidor(
            "A limpeza foi bloqueada: o arquivo local de controle não pôde ser validado."
        ) from exc
    if controle is None:
        raise ErroPacoteServidor(
            "A limpeza foi bloqueada: não existe arquivo de controle local para o servidor ativo."
        )
    porta = destino.port or 80
    if (
        controle["port"] != porta
        or controle["database_id"] != service_control.identidade_banco(db_path)
        or controle["server_version"] != status.versao
        or controle["server_build"] != status.build
    ):
        raise ErroPacoteServidor(
            "A limpeza foi bloqueada: health-check e arquivo de controle identificam "
            "instâncias diferentes."
        )
    return {
        "versao": status.versao,
        "build": status.build,
        "porta": porta,
        "pid": controle["pid"],
    }


def planejar_limpeza_servidores_antigos(
    db_path: str | Path,
    url_health: str = "http://127.0.0.1:8765/health",
    manter_ultimas: int = 3,
) -> dict:
    """Gera prévia não destrutiva; preserva a versão ativa e as mais recentes.

    A limpeza exige servidor versionado ativo e identificado pelo health-check
    e pelo arquivo de controle local. Mantém no mínimo duas versões recentes
    para que uma delas possa servir de rollback, além da versão em uso.
    """
    if (
        not isinstance(manter_ultimas, int)
        or isinstance(manter_ultimas, bool)
        or manter_ultimas < 2
    ):
        raise ValueError("A retenção precisa preservar pelo menos duas versões recentes.")

    instalacoes = listar_servidores_instalados(db_path)
    if not instalacoes:
        return {
            "status": "sem_instalacoes",
            "ativa": None,
            "retidas": [],
            "remover": [],
            "manter_ultimas": manter_ultimas,
        }
    if len(instalacoes) <= manter_ultimas:
        return {
            "status": "nada_a_limpar",
            "ativa": None,
            "retidas": [
                {"versao": item["versao"], "build": item["build"], "motivo": "entre as mais recentes"}
                for item in reversed(instalacoes)
            ],
            "remover": [],
            "manter_ultimas": manter_ultimas,
        }

    ativa = _identidade_servidor_ativo(db_path, url_health)
    instalacao_ativa = next(
        (
            item for item in instalacoes
            if item["versao"] == ativa["versao"] and item["build"] == ativa["build"]
        ),
        None,
    )
    if instalacao_ativa is None:
        raise ErroPacoteServidor(
            "A versão ativa (%s, build %s) não corresponde a uma instalação íntegra; "
            "nenhuma versão será removida."
            % (ativa["versao"], ativa["build"])
        )

    manter = {}
    recentes = instalacoes[-manter_ultimas:]
    for item in recentes:
        manter[item["versao"]] = {
            "versao": item["versao"],
            "build": item["build"],
            "motivo": "entre as %d versões mais recentes" % manter_ultimas,
        }
    manter[instalacao_ativa["versao"]] = {
        "versao": instalacao_ativa["versao"],
        "build": instalacao_ativa["build"],
        "motivo": (
            manter.get(instalacao_ativa["versao"], {}).get("motivo", "")
            + ("; " if instalacao_ativa["versao"] in manter else "")
            + "versão atualmente ativa"
        ),
    }
    remover = [
        {
            "versao": item["versao"],
            "build": item["build"],
            "diretorio": str(item["executavel"].parent),
        }
        for item in instalacoes
        if item["versao"] not in manter
    ]
    return {
        "status": "pronto",
        "ativa": ativa,
        "retidas": sorted(manter.values(), key=lambda item: _versao_numerica(item["versao"])),
        "remover": remover,
        "manter_ultimas": manter_ultimas,
    }


def limpar_servidores_antigos(
    db_path: str | Path,
    confirmar: bool = False,
    url_health: str = "http://127.0.0.1:8765/health",
    manter_ultimas: int = 3,
    versoes_confirmadas: list[dict] | None = None,
) -> dict:
    """Remove somente versões incluídas na prévia explicitamente confirmada.

    A lista versão/build apresentada ao usuário é obrigatória para excluir.
    O plano é recalculado; qualquer diferença aborta antes da primeira remoção.
    """
    plano = planejar_limpeza_servidores_antigos(db_path, url_health=url_health, manter_ultimas=manter_ultimas)
    if confirmar is not True:
        return plano
    if versoes_confirmadas is None:
        raise ErroPacoteServidor("A limpeza exige a lista exata de versões/builds apresentada na prévia confirmada.")
    if not isinstance(versoes_confirmadas, list):
        raise ValueError("A lista de versões confirmadas precisa ser uma lista.")
    esperadas = []
    for item in versoes_confirmadas:
        if not isinstance(item, dict):
            raise ValueError("Cada versão confirmada precisa informar versão e build.")
        versao, build = item.get("versao"), item.get("build")
        if not isinstance(versao, str) or not versao or not isinstance(build, str) or not build:
            raise ValueError("Versão/build confirmados inválidos.")
        esperadas.append((versao, build))
    atuais = [(item["versao"], item["build"]) for item in plano.get("remover", [])]
    if sorted(esperadas) != sorted(atuais):
        raise ErroPacoteServidor("A lista de versões/builds mudou desde a prévia confirmada. Nenhuma pasta foi removida; gere uma nova prévia.")
    if plano["status"] != "pronto" or not plano["remover"]:
        return {**plano, "removidos": [], "falhas": []}
    raiz = (diretorio_instalacao(db_path) / "versions").resolve()
    removidos, falhas = [], []
    for item in plano["remover"]:
        pasta = Path(item["diretorio"])
        try:
            ativa_atual = _identidade_servidor_ativo(db_path, url_health)
            ativa_planejada = plano.get("ativa") or {}
            if any(ativa_atual[k] != ativa_planejada.get(k) for k in ("versao", "build", "pid", "porta")):
                raise ErroPacoteServidor("A identidade do servidor ativo mudou durante a limpeza; as próximas pastas serão preservadas.")
            if pasta.is_symlink() or pasta.resolve().parent != raiz:
                raise ErroPacoteServidor("A pasta candidata não pertence ao diretório de versões.")
            manifesto = _ler_manifesto_diretorio(pasta, verificar_hashes=True)
            if manifesto["server_version"] != item["versao"] or manifesto.get("server_build", "unknown") != item["build"]:
                raise ErroPacoteServidor("A instalação mudou após a prévia de limpeza.")
            shutil.rmtree(pasta)
            removidos.append({"versao": item["versao"], "build": item["build"]})
        except (OSError, ErroPacoteServidor) as exc:
            mensagem_erro = str(exc).lower()
            falhas.append({"versao": item["versao"], "build": item["build"], "erro": str(exc)})
            if "identidade do servidor ativo mudou" in mensagem_erro or "a limpeza foi bloqueada:" in mensagem_erro:
                break
    return {**plano, "status": "concluido" if not falhas else "parcial", "removidos": removidos, "falhas": falhas}

def _localizar_zip_embutido(base_recursos: str | Path) -> Path | None:
    base = Path(base_recursos).expanduser()
    candidatos = (
        base / "compartilhamento" / NOME_PACOTE,
        base / "Distribuicao" / NOME_PACOTE,
    )
    return next((caminho for caminho in candidatos if caminho.is_file()), None)


def versao_semantica_superior(nova: str, atual: str) -> bool:
    """Compara versões semânticas do servidor sem confundi-las com APK/desktop."""
    ordem_nova = _versao_numerica(nova)
    ordem_atual = _versao_numerica(atual)
    return ordem_nova is not None and ordem_atual is not None and ordem_nova > ordem_atual


def obter_versao_pacote_embutido(base_recursos: str | Path) -> str | None:
    """Lê somente a versão publicada no manifesto do ZIP embutido.

    Não extrai arquivos nem encerra processos. A validação integral de hashes
    continua sendo obrigatória em instalar_pacote_servidor antes da instalação.
    """
    caminho = _localizar_zip_embutido(base_recursos)
    if caminho is None:
        return None
    try:
        with zipfile.ZipFile(caminho, "r") as pacote:
            nomes = pacote.namelist()
            if nomes.count("manifest.json") != 1:
                raise ErroPacoteServidor("O pacote embutido não contém um manifesto único.")
            membro = pacote.getinfo("manifest.json")
            if membro.file_size > MAX_MANIFESTO_BYTES:
                raise ErroPacoteServidor("O manifesto do pacote embutido excede o limite permitido.")
            manifesto = _validar_manifesto(
                json.loads(pacote.read("manifest.json").decode("utf-8"))
            )
    except (OSError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ErroPacoteServidor("Não foi possível ler o manifesto do servidor embutido.") from exc
    return manifesto["server_version"]


def obter_servidor_para_iniciar(db_path: str | Path, base_recursos: str | Path) -> Path | None:
    """Reutiliza uma instalação existente; instala o bundle só quando ele publica servidor mais novo.

    A versão do desktop/build não governa o ciclo de vida do servidor. Um pacote
    embutido com a mesma versão semântica (mesmo que tenha outro commit/build ou
    hashes diferentes) não substitui a instalação persistente. Só uma versão
    semântica do SERVIDOR estritamente maior é candidata a instalação/atualização.

    Chame somente quando não houver um servidor respondendo em /health. Esta
    função nunca encerra nem substitui o processo que estiver em execução.
    """
    instalacoes = listar_servidores_instalados(db_path)
    pacote = _localizar_zip_embutido(base_recursos)
    if pacote is not None:
        try:
            manifesto_embutido = _validar_zip(pacote)
        except (OSError, ErroPacoteServidor, zipfile.BadZipFile):
            if not instalacoes:
                raise
        else:
            ordem_embutida = _versao_numerica(manifesto_embutido["server_version"])
            ordem_instalada = instalacoes[-1]["ordem"] if instalacoes else None

            # Desktop atualizado com o mesmo pacote/mesma versão do servidor:
            # usa a instalação que já está ao lado do banco, sem extrair outra.
            # Uma versão de servidor maior é uma atualização explícita e separada.
            if ordem_instalada is None or ordem_embutida > ordem_instalada:
                try:
                    instalar_pacote_servidor(pacote, db_path)
                except FileExistsError:
                    # Outra instância pode ter instalado o mesmo pacote ao mesmo
                    # tempo. Aceita apenas se a versão concorrente ficou íntegra.
                    concorrentes = listar_servidores_instalados(db_path)
                    if not any(
                        item["versao"] == manifesto_embutido["server_version"]
                        for item in concorrentes
                    ):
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
