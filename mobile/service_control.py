"""Estado e credencial de controle local do processo servidor mobile."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time


SCHEMA = "nutrilab.operational-service-control"
SCHEMA_VERSION = 1
NOME_ARQUIVO = "service.json"


def identidade_banco(path: str | Path) -> str:
    resolvido = str(Path(path).expanduser().resolve()).casefold()
    return hashlib.sha256(resolvido.encode("utf-8")).hexdigest()


def diretorio_controle(db_path: str | Path, raiz: str | Path | None = None) -> Path:
    """Usa diretório privado do usuário atual; desktop e servidor compartilham a mesma raiz."""
    if raiz is not None:
        base = Path(raiz).expanduser()
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        base = base / "NutriLab"
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
        base = base / "nutrilab"
    return base / "servidor_mobile" / identidade_banco(db_path)


def caminho_arquivo_controle(db_path: str | Path, raiz: str | Path | None = None) -> Path:
    return diretorio_controle(db_path, raiz) / NOME_ARQUIVO


def _validar_metadados(dados):
    if not isinstance(dados, dict):
        raise ValueError("Arquivo de controle não contém um objeto JSON.")
    if dados.get("schema") != SCHEMA or dados.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Versão do arquivo de controle não suportada.")
    pid = dados.get("pid")
    porta = dados.get("port")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        raise ValueError("PID inválido no arquivo de controle.")
    if not isinstance(porta, int) or isinstance(porta, bool) or not 1 <= porta <= 65535:
        raise ValueError("Porta inválida no arquivo de controle.")
    if not isinstance(dados.get("database_id"), str) or not re.fullmatch(
        r"[0-9a-f]{64}", dados["database_id"]
    ):
        raise ValueError("Identidade do banco inválida no arquivo de controle.")
    token = dados.get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{40,100}", token):
        raise ValueError("Credencial de controle inválida.")
    if not isinstance(dados.get("server_version"), str):
        raise ValueError("Versão do servidor ausente no arquivo de controle.")
    if not isinstance(dados.get("server_build"), str):
        raise ValueError("Build do servidor ausente no arquivo de controle.")
    return dados


def ler_arquivo_controle(
    db_path: str | Path, raiz: str | Path | None = None
) -> dict | None:
    caminho = caminho_arquivo_controle(db_path, raiz)
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Não foi possível ler o estado local do servidor.") from exc
    dados = _validar_metadados(dados)
    if dados["database_id"] != identidade_banco(db_path):
        raise ValueError("O arquivo de controle pertence a outro banco.")
    return dados


def registrar_arquivo_controle(
    db_path: str | Path,
    porta: int,
    database_id: str,
    server_version: str,
    server_build: str,
    raiz: str | Path | None = None,
) -> tuple[Path, dict]:
    """Publica arquivo local por troca atômica e com acesso restrito ao usuário."""
    if database_id != identidade_banco(db_path):
        raise ValueError("A identidade informada não corresponde ao banco do servidor.")
    if not isinstance(porta, int) or isinstance(porta, bool) or not 1 <= porta <= 65535:
        raise ValueError("Porta inválida para registro do servidor.")
    token = secrets.token_urlsafe(32)
    dados = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "pid": os.getpid(),
        "port": porta,
        "database_id": database_id,
        "server_version": str(server_version),
        "server_build": str(server_build),
        "started_at": time.time(),
        "token": token,
    }
    _validar_metadados(dados)

    pasta = diretorio_controle(db_path, raiz)
    pasta.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            pasta.chmod(0o700)
        except OSError:
            pass

    destino = pasta / NOME_ARQUIVO
    fd, nome_temporario = tempfile.mkstemp(prefix=".service-", suffix=".tmp", dir=str(pasta))
    temporario = Path(nome_temporario)
    try:
        if os.name != "nt":
            os.chmod(temporario, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False, separators=(",", ":"))
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(temporario, destino)
    finally:
        try:
            temporario.unlink()
        except FileNotFoundError:
            pass
    return destino, dados


def limpar_arquivo_controle(
    db_path: str | Path,
    pid: int,
    token: str,
    raiz: str | Path | None = None,
) -> bool:
    """Remove apenas o registro que ainda pertence exatamente a esta instância."""
    caminho = caminho_arquivo_controle(db_path, raiz)
    try:
        atual = ler_arquivo_controle(db_path, raiz)
    except ValueError:
        return False
    if atual is None:
        return False
    if atual["pid"] != pid or not hmac.compare_digest(atual["token"], str(token)):
        return False
    try:
        caminho.unlink()
        return True
    except FileNotFoundError:
        return False
