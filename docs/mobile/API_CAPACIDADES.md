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
    },
    "admin_almox_catalog": {
      "version": 1,
      "read_route": "/api/v1/admin/almox/catalogo",
      "legacy_route": "/api/admin/almox/catalogo",
      "requires_admin": true,
      "balance_scope": "almox_only"
    },
    "admin_almox_movements": {
      "version": 1,
      "write_route": "/api/v1/admin/almox/movimentos/sincronizar",
      "read_route": "/api/v1/admin/almox/movimentos",
      "requires_admin": true,
      "identity": "device_id_and_local_movement_id",
      "balance_conflict_http": 409,
      "balance_applied_on": "server_receipt_date"
    },
    "admin_almox_orders": {
      "version": 1,
      "create_route": "/api/v1/admin/almox/pedidos/sincronizar",
      "list_route": "/api/v1/admin/almox/pedidos",
      "receive_route": "/api/v1/admin/almox/pedidos/{id}/receber/sincronizar",
      "prazo_route": "/api/v1/admin/almox/prazos",
      "requires_admin": true,
      "identity": "device_id_and_local_order_id",
      "partial_receipt": true,
      "receipt_movement": "atomic_idempotent_almox_ledger_event"
    }
  }
}
```

## Health-check versionado do servidor

O endpoint público `GET /health` usa o contrato técnico `health_schema_version: 2` e publica `service`, `server_version`, `server_build` e `api_versions`, além do status do banco e de seu identificador não reversível. A versão do servidor é independente da versão do APK e da versão do executável desktop. A versão funcional publicada do servidor fica em `mobile/server_version.properties` (atualmente `1.2.0`); o launcher a lê ao compilar o serviço standalone. O APK possui versionamento Android próprio (`versionName/versionCode`), atualmente `1.0.5`, e não deve ser usado para inferir qual HTML o servidor está entregando. `NUTRILAB_SERVER_BUILD` identifica o build empacotado ou usa o SHA disponibilizado pelo ambiente de build; em execução local sem metadados, aparece como `development`.

O novo módulo `mobile_server_manager.consultar_status_servidor` classifica a resposta como pronta, parada, indisponível, legada, incompatível, desatualizada, serviço externo ou banco divergente. A consulta é somente leitura: não inicia nem encerra processos e não substitui autenticação. O health-check legado continua sendo aceito pelo helper antigo durante a transição, enquanto o gerenciador marca a ausência de metadados como `legacy`.

A versão mínima do servidor só deve ser aplicada por um cliente quando existir requisito funcional explícito; não é derivada da versão do APK nem presumida como igual à versão desktop.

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
| resource_schemas.admin_almox_catalog | Descreve a leitura do catálogo do Almoxarifado; retorna somente o saldo do estoque almox e exige Administrador. |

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

A API v1 também oferece `POST /api/v1/admin/desktop/mapa/sincronizar`, documentado na OpenAPI operacional. É uma rota exclusiva do administrador: recebe o nome do setor, data e linhas identificadas pelo código do leito; o servidor garante o setor/leitos, aplica o snapshot completo com comparação de timestamps, registra a origem desktop e cria um aviso para a Copa somente quando houve atualização. O aviso contém apenas os leitos cujo timestamp foi aceito pelo servidor; leitos reenviados sem mudança são omitidos.

Essa operação é diferente de `POST /api/v1/mapa`, usada pelo fluxo operacional de mapa e propostas. O cliente desktop ainda deve consultar o resultado e marcar cada leito como sincronizado somente depois de comparar a assinatura recebida com o conteúdo enviado. O endpoint não elimina a necessidade da fila durável do desktop nem implementa sincronização incremental por cursor.

## Sincronização do catálogo de suplementos do desktop

A rota autenticada `POST /api/v1/admin/desktop/suplementos/sincronizar` permite ao desktop enviar o catálogo ativo da base clínica para o servidor. Requer perfil administrador e usa os mesmos IDs de suplemento, preservando os vínculos das prescrições já armazenadas nos registros do mapa.

O servidor valida todos os itens antes de substituir o catálogo; uma entrada inválida mantém o catálogo anterior. O lote aceita até 1000 itens e respeita também o limite HTTP de 900 KB por corpo. Rejeita IDs duplicados e valores fora dos limites. Uma lista vazia só é aceita com `confirmar_catalogo_vazio=true`, para impedir que um envio incompleto apague o catálogo ativo por acidente.

Para operações POST, o cliente deve gerar um identificador estável e enviá-lo em `X-Nutrilab-Operation-Id`; o reenvio com o mesmo identificador e conteúdo retorna a confirmação anterior. A resposta não contém dados de pacientes.

## Catálogo do Almoxarifado por HTTP

A capacidade `admin_almox_catalog` descreve esta leitura e informa que os saldos retornados pertencem exclusivamente ao estoque `almox`.

`GET /api/v1/admin/almox/catalogo` retorna o catálogo compartilhado com IDs do servidor, nome, unidade, preço, embalagem, vínculo TBCA, categoria, validade, estado ativo e o último saldo histórico do estoque `almox` por item. Os saldos dos estoques `copa` e `cozinha` não são misturados. A rota exige Administrador.

As rotas `POST /api/v1/admin/itens` e `POST /api/v1/admin/itens/{id}` criam/atualizam o catálogo. A atualização aceita também `nome`, `unidade` e `ativo`; campos omitidos preservam o valor atual. Isso permite que o desktop mantenha seu vínculo persistente entre ID local e ID remoto sem apagar metadados TBCA ou comerciais quando um payload parcial for enviado. POST aceita `X-Nutrilab-Operation-Id` para reenvio idempotente.

## Livro de movimentos do Almoxarifado

A API publica o recurso admin_almox_movements na resposta de capacidades. As rotas de leitura e escrita exigem Administrador. A gravação usa identidade do dispositivo e ID local, idempotência por operation_id e comparação de saldo esperado; divergências respondem HTTP 409 sem alterar o estoque. A data/hora original do evento fica preservada e o saldo central recebe o delta na data de recebimento.

## Pedidos e recebimentos de reposição do Almoxarifado

A API v1 publica o recurso `admin_almox_orders` para sincronizar pedidos criados na base clínica desktop. `POST /api/v1/admin/almox/pedidos/sincronizar` cria o pedido no servidor sem alterar saldo; a identidade é `device_id + id_pedido_desktop` e o POST exige `X-Nutrilab-Operation-Id` igual ao campo `operation_id` do corpo.

O recebimento usa `POST /api/v1/admin/almox/pedidos/{id}/receber/sincronizar`. O payload contém a quantidade efetivamente recebida (que pode ser parcial), o preço unitário ou custo total do lote, responsável e movimento imutável criado no livro local. A API aplica o movimento e marca o pedido recebido na mesma transação. O `operation_id` do recebimento é repetido no cabeçalho e no campo de nível superior do corpo. O objeto `movimento` mantém um `operation_id` próprio, distinto e estável, pois pode ter sido sincronizado antes pela aba Movimentações. Assim, a rota reconhece o mesmo movimento já aplicado e finaliza o pedido sem duplicar o saldo.

`GET /api/v1/admin/almox/pedidos` retorna a quantidade solicitada e recebida, custo do lote, fornecedor, solicitante e estado. `GET /api/v1/admin/almox/prazos` fornece prazo médio, menor e maior por item, calculados apenas sobre pedidos recebidos. Todas essas rotas exigem Administrador. A aba `Reposição` agora mantém os pedidos e recebimentos no banco clínico local e oferece sincronização HTTP quando há sessão Administrador. Os POSTs de criação/recebimento são idempotentes; o movimento pode ter sido enviado antes pela aba Movimentações e é reconhecido pelo identificador próprio. Sem sessão, os registros continuam disponíveis offline e aguardam envio.
