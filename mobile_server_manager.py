"""Consulta padronizada do estado e compatibilidade do servidor operacional."""
from dataclasses import dataclass
import http.client
import json
import ipaddress
import re
import time
from urllib.parse import urlsplit

from mobile import service_control
from mobile.server_metadata import SERVICE_ID
from mobile_server_health import ErroHealthServidor, database_identity, obter_health_servidor


_PADRAO_VERSAO = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


@dataclass(frozen=True)
class StatusServidorMobile:
    estado: str
    url: str
    acessivel: bool = False
    versao: str | None = None
    build: str | None = None
    versoes_api: tuple = ()
    banco_compativel: bool | None = None
    detalhe: str = ""

    @property
    def pronto(self):
        return self.estado == "ready"


def _versao_numerica(valor):
    if not isinstance(valor, str):
        return None
    correspondencia = _PADRAO_VERSAO.fullmatch(valor.strip())
    if not correspondencia:
        return None
    return tuple(int(parte) for parte in correspondencia.groups())


def consultar_status_servidor(
    url_health,
    expected_db=None,
    timeout=1.0,
    api_requerida="v1",
    versao_minima=None,
):
    """Consulta /health e distingue serviço parado, legado, incompatível e pronto.

    A função não inicia, encerra ou altera processos. Ela só lê o endpoint de saúde,
    sem usar proxies do ambiente. O caminho antigo continua sendo considerado legado,
    não pronto para gerenciamento versionado.
    """
    try:
        data = obter_health_servidor(url_health, timeout=timeout)
    except ErroHealthServidor as exc:
        return StatusServidorMobile(
            estado=exc.estado,
            url=str(url_health),
            detalhe=str(exc),
        )

    if data.get("status") != "ok" or data.get("database") != "ready":
        return StatusServidorMobile(
            estado="unavailable",
            url=str(url_health),
            acessivel=True,
            detalhe="O servidor respondeu, mas ainda não declarou o banco pronto.",
        )

    banco_compativel = None
    if expected_db is not None:
        banco_compativel = data.get("database_id") == database_identity(expected_db)
        if not banco_compativel:
            return StatusServidorMobile(
                estado="database_mismatch",
                url=str(url_health),
                acessivel=True,
                versao=data.get("server_version"),
                build=data.get("server_build"),
                banco_compativel=False,
                detalhe="O serviço está ativo, mas aponta para outro banco.",
            )

    versao = data.get("server_version")
    build = data.get("server_build")
    health_schema = data.get("health_schema_version")
    versoes_api = data.get("api_versions")
    service = data.get("service")
    if service is None and all(
        data.get(chave) is None
        for chave in ("server_version", "server_build", "health_schema_version", "api_versions")
    ):
        return StatusServidorMobile(
            estado="legacy",
            url=str(url_health),
            acessivel=True,
            banco_compativel=banco_compativel,
            detalhe="Servidor NutriLab antigo, sem metadados de versão; health-check legado validado.",
        )
    if service != SERVICE_ID:
        return StatusServidorMobile(
            estado="foreign_service",
            url=str(url_health),
            acessivel=True,
            versao=versao if isinstance(versao, str) else None,
            build=build if isinstance(build, str) else None,
            banco_compativel=banco_compativel,
            detalhe="O endereço responde, mas não identifica o serviço operacional NutriLab.",
        )
    if (
        not isinstance(health_schema, int)
        or isinstance(health_schema, bool)
        or health_schema < 2
        or not isinstance(versao, str)
        or not isinstance(build, str)
        or not isinstance(versoes_api, list)
    ):
        return StatusServidorMobile(
            estado="legacy",
            url=str(url_health),
            acessivel=True,
            versao=versao if isinstance(versao, str) else None,
            build=build if isinstance(build, str) else None,
            banco_compativel=banco_compativel,
            detalhe="Servidor ativo com contrato de saúde antigo; gerenciamento por versão indisponível.",
        )

    versoes_api_validas = tuple(
        sorted({item for item in versoes_api if isinstance(item, str) and item})
    )
    if api_requerida not in versoes_api_validas:
        return StatusServidorMobile(
            estado="incompatible_api",
            url=str(url_health),
            acessivel=True,
            versao=versao,
            build=build,
            versoes_api=versoes_api_validas,
            banco_compativel=banco_compativel,
            detalhe="O servidor não anuncia a versão de API exigida (%s)." % api_requerida,
        )

    atual = _versao_numerica(versao)
    minima = _versao_numerica(versao_minima) if versao_minima is not None else None
    if atual is None or (versao_minima is not None and minima is None):
        return StatusServidorMobile(
            estado="invalid_version",
            url=str(url_health),
            acessivel=True,
            versao=versao,
            build=build,
            versoes_api=versoes_api_validas,
            banco_compativel=banco_compativel,
            detalhe="A versão do servidor ou a versão mínima configurada é inválida.",
        )
    if minima is not None and atual < minima:
        return StatusServidorMobile(
            estado="outdated",
            url=str(url_health),
            acessivel=True,
            versao=versao,
            build=build,
            versoes_api=versoes_api_validas,
            banco_compativel=banco_compativel,
            detalhe="A versão do servidor é inferior à versão mínima exigida.",
        )

    return StatusServidorMobile(
        estado="ready",
        url=str(url_health),
        acessivel=True,
        versao=versao,
        build=build,
        versoes_api=versoes_api_validas,
        banco_compativel=banco_compativel,
        detalhe="Servidor operacional pronto e compatível com a API solicitada.",
    )



@dataclass(frozen=True)
class ResultadoParadaServidor:
    estado: str
    encerrado: bool
    versao: str | None = None
    build: str | None = None
    detalhe: str = ""


def parar_servidor_controlado(
    url_health,
    expected_db,
    timeout=15.0,
    raiz_controle=None,
):
    """Solicita parada somente ao serviço local que prova posse do token do processo.

    Não usa taskkill, kill por PID nem encerra processo por aproximação. Um servidor
    legado ou sem arquivo de controle permanece ativo e é informado como não gerenciável.
    """
    try:
        destino = urlsplit(str(url_health))
        if (
            destino.scheme.lower() != "http"
            or not destino.hostname
            or destino.username
            or destino.password
            or (destino.path or "/") != "/health"
            or destino.query
        ):
            return ResultadoParadaServidor(
                "invalid_url", False, detalhe="O controle exige uma URL HTTP local terminada em /health."
            )
        try:
            ip_local = ipaddress.ip_address(destino.hostname)
            loopback = ip_local.is_loopback
        except ValueError:
            loopback = destino.hostname.lower() == "localhost"
        if not loopback:
            return ResultadoParadaServidor(
                "not_loopback", False, detalhe="A parada controlada só pode ser solicitada por loopback."
            )
        porta = destino.port or 80
    except ValueError:
        return ResultadoParadaServidor(
            "invalid_url", False, detalhe="A URL do health-check é inválida."
        )

    status = consultar_status_servidor(
        str(url_health), expected_db=expected_db, timeout=0.8
    )
    if status.estado == "stopped":
        return ResultadoParadaServidor(
            "already_stopped", True, status.versao, status.build,
            "O servidor já estava parado."
        )
    if status.estado not in ("ready", "legacy"):
        return ResultadoParadaServidor(
            status.estado, False, status.versao, status.build,
            status.detalhe or "O servidor não está em condição segura para parada."
        )

    try:
        controle = service_control.ler_arquivo_controle(expected_db, raiz_controle)
    except (OSError, ValueError) as exc:
        return ResultadoParadaServidor(
            "control_invalid", False, status.versao, status.build,
            "O estado local do serviço não pôde ser validado: %s" % exc
        )
    if controle is None:
        return ResultadoParadaServidor(
            "control_unsupported", False, status.versao, status.build,
            "O servidor não publicou credencial de controle local; não será encerrado por PID."
        )
    if controle["port"] != porta or controle["database_id"] != database_identity(expected_db):
        return ResultadoParadaServidor(
            "control_mismatch", False, status.versao, status.build,
            "O registro local não corresponde à porta e ao banco ativos."
        )
    if status.versao is not None and controle["server_version"] != status.versao:
        return ResultadoParadaServidor(
            "control_mismatch", False, status.versao, status.build,
            "A versão do processo não corresponde ao registro local."
        )
    if status.build is not None and controle["server_build"] != status.build:
        return ResultadoParadaServidor(
            "control_mismatch", False, status.versao, status.build,
            "A build do processo não corresponde ao registro local."
        )

    conexao = None
    try:
        conexao = http.client.HTTPConnection(
            destino.hostname, porta, timeout=min(2.0, max(0.2, timeout))
        )
        conexao.request(
            "POST",
            "/_nutrilab/service/stop",
            body=b"",
            headers={
                "Content-Length": "0",
                "Cache-Control": "no-store",
                "X-NutriLab-Service-Token": controle["token"],
            },
        )
        resposta = conexao.getresponse()
        corpo = resposta.read()
        if resposta.status != 202:
            estado = "control_unsupported" if resposta.status in (403, 404, 405) else "stop_rejected"
            return ResultadoParadaServidor(
                estado, False, status.versao, status.build,
                "O servidor recusou a parada controlada (HTTP %d)." % resposta.status
            )
        try:
            confirmacao = json.loads(corpo.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            confirmacao = {}
        if isinstance(confirmacao, dict) and confirmacao.get("status") == "stopped":
            # O endpoint só envia esse estado depois que serve_forever fechou
            # o listener. Não é necessário depender de ECONNREFUSED no Windows.
            service_control.limpar_arquivo_controle(
                expected_db, controle["pid"], controle["token"], raiz_controle
            )
            return ResultadoParadaServidor(
                "stopped", True, controle["server_version"], controle["server_build"],
                "O servidor confirmou o fechamento do listener."
            )
    except (OSError, http.client.HTTPException) as exc:
        return ResultadoParadaServidor(
            "stop_unavailable", False, status.versao, status.build,
            "Não foi possível enviar o comando local de parada: %s" % exc
        )
    finally:
        if conexao is not None:
            conexao.close()

    prazo = time.monotonic() + max(0.5, float(timeout))
    while time.monotonic() < prazo:
        estado_atual = consultar_status_servidor(
            str(url_health), expected_db=expected_db, timeout=0.4
        )
        if estado_atual.estado == "stopped":
            service_control.limpar_arquivo_controle(
                expected_db, controle["pid"], controle["token"], raiz_controle
            )
            return ResultadoParadaServidor(
                "stopped", True, controle["server_version"], controle["server_build"],
                "A parada local autenticada foi concluída."
            )
        if estado_atual.estado in ("unavailable", "invalid_response"):
            # Durante o fechamento o listener pode aceitar uma última conexão
            # e cair antes de o processo limpar seu estado. Aguarda a confirmação
            # de porta fechada; indisponibilidade transitória não autoriza
            # encerrar outro processo nem iniciar uma segunda instância.
            time.sleep(0.1)
            continue
        if estado_atual.estado not in ("ready", "legacy"):
            return ResultadoParadaServidor(
                "unexpected_state", False, estado_atual.versao, estado_atual.build,
                "O health-check mudou para um estado inesperado após o comando de parada: "
                + estado_atual.estado
            )
        time.sleep(0.1)

    return ResultadoParadaServidor(
        "timeout", False, status.versao, status.build,
        "O serviço confirmou o comando, mas continuou respondendo após o prazo."
    )

@dataclass(frozen=True)
class ResultadoAtualizacaoServidor:
    """Resultado da tentativa segura de trocar um servidor mobile ativo."""

    versao_embutida: str | None = None
    atualizacao_requerida: bool = False
    servidor_parado: bool = False
    detalhe: str = ""


def atualizar_servidor_ativo_se_necessario(
    status_atual,
    url_health,
    expected_db,
    base_recursos,
    timeout=15.0,
):
    """Para o servidor ativo somente quando o pacote local publica versão superior.

    A parada continua condicionada ao arquivo de controle local, ao banco esperado
    e ao token privado do processo. Servidores desconhecidos, legados sem versão ou
    sem credencial de controle permanecem ativos; nunca iniciamos outra instância
    sobre uma porta que não foi comprovadamente liberada.
    """
    if getattr(status_atual, "estado", None) != "ready":
        return ResultadoAtualizacaoServidor(
            detalhe="A instância ativa não possui contrato versionado compatível; foi preservada."
        )
    versao_atual = getattr(status_atual, "versao", None)
    if not isinstance(versao_atual, str) or not versao_atual:
        return ResultadoAtualizacaoServidor(
            detalhe="A versão do servidor ativo não pôde ser confirmada; foi preservado."
        )

    try:
        import mobile_server_install

        versao_embutida = mobile_server_install.obter_versao_pacote_embutido(base_recursos)
    except Exception as exc:
        return ResultadoAtualizacaoServidor(
            detalhe="Não foi possível validar a versão do pacote local; servidor ativo preservado: %s" % exc
        )

    if not versao_embutida or not mobile_server_install.versao_semantica_superior(
        versao_embutida, versao_atual
    ):
        return ResultadoAtualizacaoServidor(
            versao_embutida=versao_embutida,
            detalhe="O servidor ativo já está na versão publicada ou em versão superior."
        )

    parada = parar_servidor_controlado(
        url_health,
        expected_db=expected_db,
        timeout=timeout,
    )
    if not parada.encerrado:
        return ResultadoAtualizacaoServidor(
            versao_embutida=versao_embutida,
            atualizacao_requerida=True,
            servidor_parado=False,
            detalhe=(
                "Há uma atualização do servidor (%s), mas a instância ativa (%s) "
                "não comprovou uma parada controlada. Ela foi mantida em execução: %s"
                % (versao_embutida, versao_atual, parada.detalhe)
            ),
        )

    return ResultadoAtualizacaoServidor(
        versao_embutida=versao_embutida,
        atualizacao_requerida=True,
        servidor_parado=True,
        detalhe=(
            "Servidor %s encerrado por parada local autenticada; "
            "a versão %s será instalada e iniciada."
            % (versao_atual, versao_embutida)
        ),
    )

