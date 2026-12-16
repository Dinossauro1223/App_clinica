# Contrato público de capacidades da API operacional

**Introduzido em:** 15/12/2026  
**Endpoint:** GET /api/capabilities  
**Autenticação:** não exige login  
**Contrato do documento:** nutrilab.api.capabilities, schema_version 1

## Finalidade

Permitir que Desktop, APK e frontend consultem metadados técnicos do servidor antes de iniciar uma sincronização. O endpoint é uma primeira etapa da negociação de compatibilidade; ele não autentica o cliente, não concede permissões e ainda não aplica bloqueio de versão.

## Estado atual

A resposta declara suporte à API legada (/api) e à API v1 (/api/v1). A v1 é, nesta etapa, um adaptador de caminhos: remove o prefixo /api/v1 e encaminha a solicitação ao mesmo handler que atende /api. Assim, regras de autorização, validação, payloads e respostas permanecem idênticos. O servidor responde com X-Nutrilab-Api-Version: v1 ou legacy. Versões não implementadas, como /api/v2, recebem HTTP 426. A versão do cliente e sua compatibilidade mínima ainda não são negociadas nem bloqueadas.

A versão do documento de capacidades (schema_version 1), a versão do snapshot administrativo (resource_schemas.admin_export.version 4), a versão do APK e a versão futura da API são dimensões distintas.

## Exemplo de resposta

```json
{
  "schema": "nutrilab.api.capabilities",
  "schema_version": 1,
  "service": "nutrilab.operational",
  "api": {
    "supported_versions": ["legacy", "v1"],
    "legacy": {
      "base_path": "/api",
      "status": "supported_during_migration"
    },
    "v1": {
      "base_path": "/api/v1",
      "status": "supported_via_compatibility_adapter",
      "same_semantics_as_legacy": true
    },
    "versioned_routes": "/api/v1"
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
      "route": "/api/v1/admin/exportar",
      "legacy_route": "/api/admin/exportar",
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
| api.supported_versions | Versões de caminho atendidas pelo servidor: legado e adaptador v1. |
| api.legacy | Base path e situação de suporte temporário das rotas existentes. |
| api.v1 | Prefixo versionado que encaminha para os mesmos handlers legados; não duplica regras de negócio. |
| api.versioned_routes | Prefixo das rotas versionadas disponíveis. |
| client_compatibility.version_negotiation | Indica se o servidor compara versões do cliente e aplica política de compatibilidade. Atualmente não. |
| client_compatibility.minimum_client_versions | Reservado para a matriz mínima por plataforma; permanece null até existir política implementada e testada. |
| features.post_idempotency | O servidor aceita X-Nutrilab-Operation-Id nos POSTs compatíveis e conserva a resposta para reenvio idêntico. |
| features.stable_server_identity | Existe identidade persistente do servidor, também retornada por /api/status. Não é prova criptográfica nem substitui TLS/VPN/autenticação. |
| features.health_check | Existe GET /health para prontidão local. |
| resource_schemas.admin_export | Descreve a exportação administrativa atual em v1 e preserva o caminho legado; exige perfil autorizado e não torna seu número uma versão geral da API. |

## Regras para clientes

1. Tratar a resposta como informação de capacidade, nunca como autorização.
2. Continuar usando somente rotas documentadas e autorizadas para o perfil autenticado.
3. Todas as rotas /api existentes também podem ser chamadas sob /api/v1 com os mesmos payloads e regras. A especificação [openapi-operacional-v1.yaml](openapi-operacional-v1.yaml) documenta somente a primeira fatia (capacidades, login, sessão, mapa, correções e exportação administrativa); não representa cobertura completa.
4. Não assumir que versões de APK/desktop precisam coincidir: a matriz mínima ainda não é aplicada e será introduzida em etapa posterior.
5. Em falha do endpoint, clientes legados podem continuar usando o fluxo atual; não descartar fila offline nem bloquear gravações já suportadas.
6. Não incluir dados de paciente, credenciais, tokens, IPs ou dados pessoais nesta resposta.

## Testes

tests/test_mobile_api_capabilities.py verifica acesso sem login, paridade entre /api e /api/v1, cabeçalho de versão, login e leitura autenticada, rejeição de v2 com HTTP 426, idempotência compartilhada entre aliases, atualização do APK sob v1 e ausência de dados sensíveis.

## Próximas etapas

- Acrescentar cabeçalhos padronizados de identificação/versionamento do cliente.
- Expandir a OpenAPI operacional para refeições, estoque, almoxarifado, cozinha, suplementos, orientações e administração restante, com esquemas e regras de autorização.
- Publicar a matriz de versões mínimas/suportadas somente quando ela for aplicada e coberta por testes.

## Sincronização administrativa do mapa desktop

A API v1 também oferece `POST /api/v1/admin/desktop/mapa/sincronizar`, documentado na OpenAPI operacional. É uma rota exclusiva do administrador: recebe o nome do setor, data e linhas identificadas pelo código do leito; o servidor garante o setor/leitos, aplica o snapshot completo com comparação de timestamps, registra a origem desktop e cria um aviso para a Copa quando houve atualização.

Essa operação é diferente de `POST /api/v1/mapa`, usada pelo fluxo operacional de mapa e propostas. O cliente desktop ainda deve consultar o resultado e marcar cada leito como sincronizado somente depois de comparar a assinatura recebida com o conteúdo enviado. O endpoint não elimina a necessidade da fila durável do desktop nem implementa sincronização incremental por cursor.

## Sincronização do catálogo de suplementos do desktop

A rota autenticada `POST /api/v1/admin/desktop/suplementos/sincronizar` permite ao desktop enviar o catálogo ativo da base clínica para o servidor. Requer perfil administrador e usa os mesmos IDs de suplemento, preservando os vínculos das prescrições já armazenadas nos registros do mapa.

O servidor valida todos os itens antes de substituir o catálogo; uma entrada inválida mantém o catálogo anterior. O lote aceita até 5000 itens, rejeita IDs duplicados e valores fora dos limites. Uma lista vazia só é aceita com `confirmar_catalogo_vazio=true`, para impedir que um envio incompleto apague o catálogo ativo por acidente.

Para operações POST, o cliente deve gerar um identificador estável e enviá-lo em `X-Nutrilab-Operation-Id`; o reenvio com o mesmo identificador e conteúdo retorna a confirmação anterior. A resposta não contém dados de pacientes.

## Outbox local do desktop

A fila durável de operações HTTP do desktop está documentada em [DESKTOP_HTTP_OUTBOX.md](DESKTOP_HTTP_OUTBOX.md). Ela persiste o identificador e o payload antes do POST, mantém a mesma identidade em reenvios incertos e apaga o payload pendente após confirmação ou rejeição. Esta PR entrega a infraestrutura e os testes; a integração com a tela e os fluxos de envio será ativada gradualmente em etapas próprias.
