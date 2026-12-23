"""Health-check HTTP estrito para confirmar que a API NutriLab Mobile está pronta."""
import errno
import hashlib
import http.client
import json
import socket
import time
from pathlib import Path
from urllib.parse import urlsplit


class ErroHealthServidor(Exception):
    """Falha classificada ao consultar o endpoint público de saúde."""

    def __init__(self, estado, mensagem):
        super().__init__(mensagem)
        self.estado = str(estado)


def database_identity(path):
    """Identificador não reversível para validar que servidor e desktop apontam ao mesmo DB."""
    resolved = str(Path(path).resolve()).casefold()
    return hashlib.sha256(resolved.encode("utf-8")).hexdigest()


def porta_local_disponivel(host, porta):
    """Confirma por bind exclusivo se a porta pode ser usada localmente.

    Um timeout no health-check não prova que existe outro servidor. O bind
    exclusivo diferencia uma porta livre de um listener desconhecido sem
    encerrar nem interferir em qualquer processo.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        exclusivo = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusivo is not None:
            sock.setsockopt(socket.SOL_SOCKET, exclusivo, 1)
        sock.bind((str(host), int(porta)))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def obter_health_servidor(url, timeout=0.5):
    """Lê o documento de saúde sem proxy e preserva a classe da falha de conexão."""
    conexao = None
    try:
        destino = urlsplit(url)
        if destino.scheme.lower() != "http" or not destino.hostname:
            raise ErroHealthServidor("invalid_url", "A URL do health-check é inválida.")
        if destino.username or destino.password:
            raise ErroHealthServidor("invalid_url", "A URL do health-check não pode conter credenciais.")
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
        corpo = resposta.read()
        if resposta.status != 200:
            raise ErroHealthServidor(
                "unavailable", "O servidor respondeu HTTP %s." % resposta.status
            )
        try:
            data = json.loads(corpo.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ErroHealthServidor(
                "invalid_response", "O servidor retornou um health-check inválido."
            ) from exc
        if not isinstance(data, dict):
            raise ErroHealthServidor(
                "invalid_response", "O documento de saúde não é um objeto JSON."
            )
        return data
    except ErroHealthServidor:
        raise
    except (TimeoutError, http.client.HTTPException) as exc:
        raise ErroHealthServidor("unavailable", "O health-check não respondeu no prazo.") from exc
    except OSError as exc:
        # Windows pode expor WSAECONNREFUSED (10061) como OSError genérico,
        # enquanto POSIX usa errno.ECONNREFUSED. Ambos significam porta sem listener.
        if (
            isinstance(exc, ConnectionRefusedError)
            or getattr(exc, "winerror", None) == 10061
            or getattr(exc, "errno", None) in (errno.ECONNREFUSED, 10061)
        ):
            raise ErroHealthServidor(
                "stopped", "Não há serviço escutando neste endereço."
            ) from exc
        raise ErroHealthServidor("unavailable", "Não foi possível alcançar o servidor.") from exc
    except ValueError as exc:
        raise ErroHealthServidor("invalid_url", "A URL do health-check é inválida.") from exc
    finally:
        if conexao is not None:
            conexao.close()


def check_server_health(
    url,
    timeout=0.5,
    expected_db=None,
    expected_version=None,
    expected_build=None,
):
    """Valida prontidão, banco e, quando informados, versão/build do processo."""
    try:
        data = obter_health_servidor(url, timeout=timeout)
        return (
            data.get("status") == "ok"
            and data.get("database") == "ready"
            and (expected_db is None or data.get("database_id") == database_identity(expected_db))
            and (expected_version is None or data.get("server_version") == expected_version)
            and (expected_build is None or data.get("server_build") == expected_build)
        )
    except ErroHealthServidor:
        return False


def wait_for_server_health(
    url,
    timeout=3.0,
    interval=0.15,
    expected_db=None,
    expected_version=None,
    expected_build=None,
):
    """Aguarda API, banco e identidade esperada do servidor dentro do prazo."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        remaining = deadline - time.monotonic()
        if remaining < 0:
            return False
        if check_server_health(
            url,
            timeout=min(0.5, max(0.05, remaining)),
            expected_db=expected_db,
            expected_version=expected_version,
            expected_build=expected_build,
        ):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(interval, remaining))
