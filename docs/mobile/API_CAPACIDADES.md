# Contrato público de capacidades da API operacional

**Introduzido em:** 15/12/2026  
**Endpoint:** GET /api/capabilities  
**Autenticação:** não exige login  
**Contrato do documento:** nutrilab.api.capabilities, schema_version 1

## Finalidade

Permitir que Desktop, APK e frontend consultem metadados técnicos do servidor antes de iniciar uma sincronização. O endpoint é uma primeira etapa da negociação de compatibilidade; ele não autentica o cliente, não concede permissões e ainda não aplica bloqueio de versão.

## Estado atual

A resposta declara somente a API legada, sob /api. Não anuncia /api/v1 como suportada porque as rotas versionadas ainda não foram implementadas. Também declara expressamente que a negociação de versão do cliente ainda não é aplicada pelo servidor.

A versão do documento de capacidades (schema_version 1), a versão do snapshot administrativo (resource_schemas.admin_export.version 4), a versão do APK e a versão futura da API são dimensões distintas.

## Exemplo de resposta

```json
{
  "schema": "nutrilab.api.capabilities",
  "schema_version": 1,
  "service": "nutrilab.operational",
  "api": {
    "supported_versions": ["legacy"],
    "legacy": {
      "base_path": "/api",
      "status": "supported_during_migration"
    },
    "versioned_routes": "not_yet_available"
  },
  "client_compatibility": {
    "version_negotiation": "not_enforced",
    "minimum_client_versions": null
  },
  "features": {
    "post_idempotency": true,
    "stable_server_identity": true,
    "health_check": true
  },
  "resource_schemas": {
    "admin_export": {
      "version": 4,
      "route": "/api/admin/exportar",
      "requires_admin": true,
      "map_snapshot": "complete_for_requested_day"
    }
  }
}
```

## Semântica dos campos

| Campo | Significado |
|---|---|
| schema / schema_version | Identifica e versiona este documento de capacidades. Não é a versão da API operacional. |
| api.supported_versions | Versões efetivamente atendidas pelo servidor. Neste momento, apenas o contrato legado. |
| api.legacy | Base path e situação de suporte temporário das rotas existentes. |
| api.versioned_routes | Informa que rotas versionadas ainda não estão disponíveis; não inferir suporte a v1. |
| client_compatibility.version_negotiation | Indica se o servidor compara versões do cliente e aplica política de compatibilidade. Atualmente não. |
| client_compatibility.minimum_client_versions | Reservado para a matriz mínima por plataforma; permanece null até existir política implementada e testada. |
| features.post_idempotency | O servidor aceita X-Nutrilab-Operation-Id nos POSTs compatíveis e conserva a resposta para reenvio idêntico. |
| features.stable_server_identity | Existe identidade persistente do servidor, também retornada por /api/status. Não é prova criptográfica nem substitui TLS/VPN/autenticação. |
| features.health_check | Existe GET /health para prontidão local. |
| resource_schemas.admin_export | Descreve a exportação administrativa atual; exige perfil autorizado e não torna seu número uma versão geral da API. |

## Regras para clientes

1. Tratar a resposta como informação de capacidade, nunca como autorização.
2. Continuar usando somente rotas documentadas e autorizadas para o perfil autenticado.
3. Não assumir que uma rota versionada existe enquanto ela não aparecer em supported_versions e no contrato OpenAPI.
4. Não assumir que versões de APK/desktop precisam coincidir: a matriz mínima ainda não é aplicada e será introduzida em etapa posterior.
5. Em falha do endpoint, clientes legados podem continuar usando o fluxo atual; não descartar fila offline nem bloquear gravações já suportadas.
6. Não incluir dados de paciente, credenciais, tokens, IPs ou dados pessoais nesta resposta.

## Testes

tests/test_mobile_api_capabilities.py verifica acesso sem login, estrutura do documento, ausência de anúncio prematuro da v1, capacidades efetivamente existentes e ausência de campos de usuários, pacientes, tokens e rede.

## Próximas etapas

- Acrescentar cabeçalhos padronizados de identificação/versionamento do cliente.
- Implementar contrato OpenAPI operacional e rotas /api/v1 com adaptadores para /api.
- Publicar a matriz de versões mínimas/suportadas somente quando ela for aplicada e coberta por testes.
