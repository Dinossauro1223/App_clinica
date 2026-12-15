# -*- coding: utf-8 -*-
"""Cliente HTTPS para transmissão idempotente dos fechamentos.

HTTP sem TLS é permitido exclusivamente para localhost, destinado ao simulador
de testes. O token institucional deve ser obtido de armazenamento protegido.
"""
from __future__ import annotations
import datetime as dt
import http.client
import ipaddress
import json
import re
import ssl
import uuid
from pathlib import Path
from urllib.parse import urlsplit
import fechamento_fila

class ErroClienteArquivamento(ValueError):
    """Erro de configuração, protocolo ou validação de recibo."""

class ErroRespostaServidor(ErroClienteArquivamento):
    def __init__(self, status, *, recuperavel):
        self.status = status
        self.recuperavel = recuperavel
        super().__init__("servidor_http_" + str(status))

def _url_endpoint(base_url):
    try:
        parsed = urlsplit(str(base_url).strip())
        if parsed.scheme not in ("https", "http") or not parsed.hostname:
            raise ValueError
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError
        host = parsed.hostname.lower()
        local = host == "localhost"
        try:
            local = local or ipaddress.ip_address(host).is_loopback
        except ValueError:
            pass
        if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
            raise ErroClienteArquivamento("HTTP sem TLS só é permitido em localhost.")
        if parsed.port is not None and not (1 <= parsed.port <= 65535):
            raise ValueError
        path = parsed.path.rstrip("/") + "/v1/fechamentos"
        if not path.startswith("/") or "\\" in path:
            raise ValueError
        return parsed, path
    except ErroClienteArquivamento:
        raise
    except (TypeError, ValueError) as exc:
        raise ErroClienteArquivamento("Endereço do servidor de arquivamento inválido.") from exc

def _post_http(base_url, headers, caminho, timeout):
    parsed, path = _url_endpoint(base_url)
    if parsed.scheme == "https":
        conexao = http.client.HTTPSConnection(
            parsed.hostname, parsed.port, timeout=timeout, context=ssl.create_default_context()
        )
    else:
        conexao = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=timeout)
    try:
        tamanho = Path(caminho).stat().st_size
        conexao.putrequest("POST", path)
        conexao.putheader("Content-Type", "application/zip")
        conexao.putheader("Content-Length", str(tamanho))
        for nome, valor in headers.items():
            conexao.putheader(nome, valor)
        conexao.endheaders()
        with open(caminho, "rb") as arquivo:
            while True:
                bloco = arquivo.read(1024 * 1024)
                if not bloco:
                    break
                conexao.send(bloco)
        resposta = conexao.getresponse()
        corpo = resposta.read(65537)
        if len(corpo) > 65536:
            raise ErroClienteArquivamento("Resposta do servidor excede o limite permitido.")
        return resposta.status, dict(resposta.getheaders()), corpo
    finally:
        conexao.close()

def _validar_recibo(status, headers, body, item):
    if status not in (200, 201):
        raise ErroRespostaServidor(
            status, recuperavel=status in (408, 425, 429) or status >= 500
        )
    content_type = next((v for k, v in headers.items() if k.lower() == "content-type"), "")
    if "application/json" not in content_type.lower():
        raise ErroClienteArquivamento("Tipo de conteúdo do recibo inválido.")
    try:
        recibo = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError) as exc:
        raise ErroClienteArquivamento("Recibo do servidor não é JSON válido.") from exc
    if not isinstance(recibo, dict):
        raise ErroClienteArquivamento("Estrutura do recibo inválida.")
    obrigatorios = {
        "schema", "schema_version", "id_arquivamento", "idempotency_key",
        "fechamento_id", "versao_fechamento", "data_competencia", "sha256", "recebido_em", "estado"
    }
    if not obrigatorios.issubset(recibo):
        raise ErroClienteArquivamento("Recibo incompleto.")
    if recibo["schema"] != "nutrilab.recibo-arquivamento" or recibo["schema_version"] != 1:
        raise ErroClienteArquivamento("Versão do recibo incompatível.")
    try:
        uuid.UUID(str(recibo["id_arquivamento"]))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ErroClienteArquivamento("Identificador institucional inválido.") from exc
    if recibo["idempotency_key"] != item["idempotency_key"]:
        raise ErroClienteArquivamento("Chave de idempotência divergente no recibo.")
    if recibo["fechamento_id"] != item["fechamento_id"]:
        raise ErroClienteArquivamento("Fechamento divergente no recibo.")
    if recibo["data_competencia"] != item["data_competencia"]:
        raise ErroClienteArquivamento("Data divergente no recibo.")
    if type(recibo["versao_fechamento"]) is not int or recibo["versao_fechamento"] != item["versao"]:
        raise ErroClienteArquivamento("Versão do fechamento divergente no recibo.")
    if not isinstance(recibo["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", recibo["sha256"]):
        raise ErroClienteArquivamento("Hash do recibo inválido.")
    if recibo["sha256"] != item["sha256_pacote"]:
        raise ErroClienteArquivamento("Hash do recibo não corresponde ao pacote enviado.")
    if recibo["estado"] != "recebido_validado":
        raise ErroClienteArquivamento("Estado de recebimento não reconhecido.")
    try:
        recebido_em = dt.datetime.fromisoformat(str(recibo["recebido_em"]).replace("Z", "+00:00"))
        if recebido_em.tzinfo is None:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise ErroClienteArquivamento("Data/hora do recibo inválida.") from exc
    return recibo

def _proxima_tentativa(tentativas):
    atraso = min(60 * (2 ** min(max(int(tentativas), 0), 8)), 21600)
    instante = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=atraso)
    return instante.isoformat(timespec="seconds")

def enviar_fechamento(banco_fila, item_id, base_url, token, *, timeout=30, transport=None):
    """Envia um item e só o confirma após validar integralmente o recibo.

    transport é um ponto de injeção exclusivo para testes e recebe
    (base_url, headers, caminho_pacote, timeout), retornando
    (status, headers, corpo_bytes).
    """
    if not isinstance(token, str) or not token.strip():
        raise ErroClienteArquivamento("Token institucional não configurado.")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ErroClienteArquivamento("Tempo limite de conexão inválido.")
    _url_endpoint(base_url)
    item = fechamento_fila.obter_pacote_pendente(banco_fila, item_id)
    registros = fechamento_fila.listar_fila(banco_fila)
    registro = next((r for r in registros if r["id"] == item_id), None)
    if registro is None:
        raise ErroClienteArquivamento("Item da fila não encontrado.")
    fechamento_fila.marcar_envio_iniciado(banco_fila, item_id)
    headers = {
        "Authorization": "Bearer " + token.strip(),
        "Idempotency-Key": item["idempotency_key"],
        "X-Content-SHA256": item["sha256_pacote"],
    }
    try:
        enviar = transport or _post_http
        status, resposta_headers, corpo = enviar(base_url, headers, item["caminho_pacote"], timeout)
        recibo = _validar_recibo(status, resposta_headers, corpo, item)
    except ErroRespostaServidor as exc:
        fechamento_fila.registrar_falha(
            banco_fila, item_id, "HTTP_" + str(exc.status),
            recuperavel=exc.recuperavel,
            proxima_tentativa_em=_proxima_tentativa(registro["tentativas"]) if exc.recuperavel else None,
        )
        raise
    except ErroClienteArquivamento:
        fechamento_fila.registrar_falha(banco_fila, item_id, "RECIBO_INVALIDO", recuperavel=False)
        raise
    except (OSError, TimeoutError, http.client.HTTPException, ssl.SSLError):
        fechamento_fila.registrar_falha(
            banco_fila, item_id, "FALHA_REDE", recuperavel=True,
            proxima_tentativa_em=_proxima_tentativa(registro["tentativas"]),
        )
        raise ErroClienteArquivamento(
            "Não foi possível confirmar a resposta do servidor; o pacote permanece na fila para reenvio idempotente."
        ) from None
    fechamento_fila.confirmar_arquivamento(
        banco_fila, item_id,
        id_arquivamento=recibo["id_arquivamento"],
        sha256_confirmado=recibo["sha256"],
    )
    return {
        "estado": "confirmado",
        "id_arquivamento": recibo["id_arquivamento"],
        "sha256": recibo["sha256"],
        "recebido_em": recibo["recebido_em"],
        "http_status": status,
    }
