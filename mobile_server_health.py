"""Health-check HTTP estrito para confirmar que a API NutriLab Mobile está pronta."""
import hashlib
import http.client
import json
import time
from pathlib import Path
from urllib.parse import urlsplit


def database_identity(path):
    """Identificador não reversível para validar que servidor e desktop apontam ao mesmo DB."""
    resolved = str(Path(path).resolve()).casefold()
    return hashlib.sha256(resolved.encode("utf-8")).hexdigest()


def check_server_health(url, timeout=0.5, expected_db=None):
    """Valida a API por conexão direta; nunca encaminha loopback a um proxy do ambiente."""
    conexao = None
    try:
        destino = urlsplit(url)
        if destino.scheme.lower() != "http" or not destino.hostname:
            return False
        if destino.username or destino.password:
            return False
        caminho = destino.path or "/"
        if destino.query:
            caminho += "?" + destino.query
        conexao = http.client.HTTPConnection(
            destino.hostname, destino.port or 80, timeout=timeout
        )
        conexao.request(
            "GET", caminho,
            headers={"Accept": "application/json", "Cache-Control": "no-cache"},
        )
        resposta = conexao.getresponse()
        if resposta.status != 200:
            resposta.read()
            return False
        data = json.loads(resposta.read().decode("utf-8"))
        return (
            data.get("status") == "ok"
            and data.get("database") == "ready"
            and (expected_db is None or data.get("database_id") == database_identity(expected_db))
        )
    except (http.client.HTTPException, OSError, ValueError, json.JSONDecodeError):
        return False
    finally:
        if conexao is not None:
            conexao.close()


def wait_for_server_health(url, timeout=3.0, interval=0.15, expected_db=None):
    """Aguarda a API ficar saudável, sem exceder o prazo total aproximado."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        remaining = deadline - time.monotonic()
        if remaining < 0:
            return False
        if check_server_health(
            url, timeout=min(0.5, max(0.05, remaining)), expected_db=expected_db
        ):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(interval, remaining))
