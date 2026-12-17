"""Metadados públicos de versão do serviço operacional NutriLab."""
import os
import re


SERVICE_ID = "nutrilab.operational"
def _texto_versao():
    valor = str(os.environ.get("NUTRILAB_SERVER_VERSION") or "1.0.0").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", valor):
        return "0.0.0"
    return valor


SERVER_VERSION = _texto_versao()
HEALTH_SCHEMA_VERSION = 2
SUPPORTED_API_VERSIONS = ("legacy", "v1")


def _texto_build():
    valor = str(
        os.environ.get("NUTRILAB_SERVER_BUILD")
        or os.environ.get("GITHUB_SHA")
        or "development"
    ).strip()
    if not re.fullmatch(r"[A-Za-z0-9._+-]{1,80}", valor):
        return "unknown"
    return valor


def metadados_health():
    """Retorna somente metadados técnicos, sem dados clínicos ou credenciais."""
    return {
        "service": SERVICE_ID,
        "health_schema_version": HEALTH_SCHEMA_VERSION,
        "server_version": SERVER_VERSION,
        "server_build": _texto_build(),
        "api_versions": list(SUPPORTED_API_VERSIONS),
    }
