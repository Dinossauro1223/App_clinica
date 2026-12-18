"""Consulta padronizada do estado e compatibilidade do servidor operacional."""
from dataclasses import dataclass
import re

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
