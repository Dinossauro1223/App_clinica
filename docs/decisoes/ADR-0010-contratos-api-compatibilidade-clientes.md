# ADR-0010 — Contratos HTTP versionados e compatibilidade independente entre clientes

- **Estado:** Aceita como direção para implementação incremental; nenhum endpoint ou fluxo de produção é alterado por esta decisão.
- **Data:** 15/12/2026 (America/Fortaleza)
- **Escopo:** API operacional, Desktop, interface mobile/APK, servidor e sincronização.
- **Complementa:** ADR-0003 (arquitetura multiusuário preliminar), ADR-0004 (serviço local de banco) e ADR-0009 (arquivamento institucional, documento específico).
- **Auditoria:** [ARQUITETURA_COMPATIBILIDADE_VERSOES.md](../mobile/ARQUITETURA_COMPATIBILIDADE_VERSOES.md)

## Contexto observado

1. O mobile usa HTTP nas rotas /api/; elas não têm versão global do contrato nem endpoint de capacidades.
2. O APK tem versão própria e o servidor anuncia atualização por /api/mobile/update. Isso não informa quais versões de API ou esquemas de dados são aceitos.
3. /api/admin/exportar devolve esquema: 4; esse número pertence ao snapshot, não à API inteira.
4. O desktop consulta /api/status, mas depois chama integracao_mobile.sincronizar_automaticamente(), que acessa diretamente o SQLite operacional.
5. integracao_mobile.py importa mobile.servidor e verifica funções internas. Reorganizar esse módulo pode quebrar o desktop mesmo que o HTTP mobile continue funcionando.
6. Já existem fila offline, X-Nutrilab-Operation-Id, tabela de resultados idempotentes e testes HTTP/offline. Esses mecanismos devem ser preservados e evoluídos.
7. /v1/fechamentos é exclusivo do arquivamento diário; não é API operacional de mapa, refeições, estoque ou suplementos.

## Decisão

### 1. Independência entre versões

- Desktop, APK, frontend web e servidor terão versões, publicação e atualização separadas.
- A versão do cliente não substitui a versão da API.
- Atualizar o executável desktop não exigirá atualização simultânea dos APKs.
- O servidor operacional terá ciclo próprio de execução, configuração e atualização. Durante a transição, a inicialização pelo desktop pode continuar como compatibilidade, não como arquitetura final.

### 2. API operacional versionada

- A nova interface canônica será /api/v1/....
- As rotas atuais /api/... permanecerão como fachada legada durante a migração dos APKs e do desktop.
- Ambas chamarão os mesmos serviços de domínio, sem duplicar regras ou validações.
- A OpenAPI operacional será separada da especificação de arquivamento docs/arquivamento/openapi.yaml.

### 3. Versões independentes

O protocolo separará versão do cliente (desktop/APK/web), versão principal da API (compatibilidade HTTP), versão do esquema de cada recurso (DTO/snapshot) e versão do servidor (release para suporte).

Mudanças aditivas, opcionais e sem alteração semântica podem permanecer na mesma versão principal. Remover/renomear campos, mudar semântica, unidade ou obrigatoriedade exige nova versão principal ou novo esquema de recurso e adaptador explícito.

### 4. Capacidades e negociação

Adicionar endpoint GET /api/capabilities sem autenticação, limitado a metadados técnicos sem dados sensíveis. A resposta informará versões de API, limites de cliente por plataforma, esquemas de recursos e capacidades habilitadas.

Padronizar metadados de cliente/plataforma, versão do cliente e versão de API solicitada. A identidade autenticada do dispositivo será acrescentada com o fluxo de registro/revogação. Esses metadados nunca substituem autenticação, autorização ou validação.

### 5. Compatibilidade retroativa

- Preservar rotas legadas até todos os clientes suportados estarem migrados e a retirada ser precedida por medição de uso, aviso, testes e rollback.
- Não remover rota automaticamente por idade ou por atualização de desktop.
- Cliente que solicitar versão não suportada receberá resposta estruturada; o servidor não tentará interpretar parcialmente o payload.
- Publicar e testar matriz de versões suportadas.

### 6. Banco e sincronização

- O servidor será o único processo que abre diretamente o armazenamento operacional.
- Desktop e mobile enviarão/receberão dados por HTTP; nenhum cliente remoto acessará SQLite como arquivo.
- SQLite operacional pode permanecer local ao host durante a transição. A adoção de PostgreSQL ou outro banco cliente/servidor continua sob Fase 3/ADR-0003; esta ADR não escolhe tecnologia nem migra dados reais.
- Operações offline terão IDs idempotentes, origem/dispositivo, usuário, versão-base e confirmação individual.
- Sincronização incremental usará cursor/revisão do servidor. Conflitos clínicos e alterações de identidade/paciente exigem revisão autorizada; movimentos de estoque são eventos auditáveis.
- Não aplicar "última gravação vence" indiscriminadamente.

### 7. Segurança

TLS/VPN conforme política institucional, RBAC/default-deny, autenticação individual, identidade e revogação de dispositivos, auditoria sem conteúdo clínico em logs, proteção das filas/cache e backup/restore testado são requisitos de implantação. Compatibilidade entre versões não amplia permissões da Copa, Cozinha ou Almoxarifado.

## Alternativas consideradas

| Alternativa | Avaliação |
|---|---|
| Atualizar desktop e todos os APKs juntos | Rejeitada: mantém o acoplamento e exige instalação simultânea. |
| Adicionar /api/v1 sem migrar desktop | Insuficiente: desktop continuaria importando módulo e abrindo SQLite. |
| Remover imediatamente /api | Rejeitada: quebraria APKs instalados. |
| Abrir SQLite remoto/em pasta de rede | Rejeitada: contraria ADR-0003 e não é acesso multiusuário seguro. |
| Usar /v1/fechamentos para sincronização | Rejeitada: recebe pacote diário, não operações interativas. |
| Reescrever servidor e banco numa PR | Rejeitada: regressão e rollback difíceis. |

## Plano de migração

1. Auditoria e decisão (esta PR).
2. Endpoint público de capacidades e testes (PR #323 integrada); negociação mínima de versão de cliente continua pendente.
3. Adaptador de caminhos /api/v1 para handlers legados, cabeçalho X-Nutrilab-Api-Version, HTTP 426 para versões não suportadas e testes de paridade, idempotência e permissões (PR #324 em validação). A OpenAPI operacional completa será publicada em etapa própria.
4. Cliente HTTP desktop; primeiro mapa, publicação, exportação e revisão de propostas, com bancos sintéticos separados.
5. Catálogo, pedidos, movimentos, suplementos e estoque; criar endpoints ausentes antes de migrar cada chamador.
6. Cursor/revisões, fila desktop, identidade de dispositivos e conflitos por entidade.
7. Separar processo e ciclo de atualização do servidor do pacote desktop.
8. Retirada gradual de imports diretos e aliases após confirmar a migração dos clientes suportados.

## Consequências

**Positivas:** clientes atualizados em momentos diferentes; mudanças internas do desktop deixam de exigir conhecimento de funções privadas do servidor; contratos ficam documentados e testáveis; APKs antigos têm caminho de continuidade.

**Custos e riscos:** inventariar e criar rotas para operações hoje feitas diretamente no banco; cliente HTTP desktop com autenticação/timeouts/erros; manutenção temporária da fachada legada; serviço independente exige instalação, supervisão, backup e atualização; conflitos precisam de política por domínio.

## Critérios de aceite globais

- APKs e desktop de versões distintas funcionam no mesmo servidor dentro da matriz anunciada.
- Cliente antigo continua passando pelos aliases durante migração.
- Desktop migrado não abre diretamente o SQLite operacional.
- Reenvio da mesma operação não duplica dados; ID com payload diferente é rejeitado.
- Permissões são aplicadas no servidor, inclusive em chamadas diretas.
- Falha de rede mantém operações pendentes.
- Conflitos clínicos e eventos de estoque não são sobrescritos silenciosamente.
- CI Windows/Linux, build Android e E2E com bancos sintéticos aprovados antes de merge.
- Nenhuma migração usa dados reais nem move banco do hospital sem plano e processo institucional.

## Pendências para implantação

A escolha final do backend/banco, certificados, hospedagem, identidade, retenção, dispositivos, backup e restauração depende da Fase 3 e da infraestrutura hospitalar. Esta ADR define a compatibilidade e migração incremental; não autoriza exposição pública nem migração de produção.
