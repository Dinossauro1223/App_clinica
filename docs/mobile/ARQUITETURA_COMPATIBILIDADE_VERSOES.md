# Auditoria — compatibilidade de versões entre desktop, mobile e servidor

- Data: 15/12/2026 (America/Fortaleza)
- Branch: docs/mobile-api-compatibilidade-auditoria-2026-12-15
- Base examinada: main em 1c2257d78c374dee7d44ca836a3f558e805a5335
- Escopo: comunicação operacional entre desktop, página/APK mobile e servidor.
- Status: auditoria documental concluída; implementação de runtime será feita em PRs seguintes.

## 1. Conclusão executiva

O mobile já utiliza HTTP para falar com o servidor, mas a independência de versões ainda não está garantida. A integração automática do desktop consulta GET /api/status por HTTP e, em seguida, volta ao caminho local: resolve o arquivo mobile.db e chama integracao_mobile.sincronizar_automaticamente(). O módulo integracao_mobile.py importa diretamente mobile.servidor, executa migrações e acessa o SQLite operacional.

Portanto, a fronteira HTTP atualmente protege o acesso dos celulares, mas ainda não é a fronteira comum entre todos os clientes. Atualizações internas no módulo do servidor podem afetar o desktop e a integração mesmo quando as rotas usadas pelo mobile continuam funcionando.

A primeira implementação deve estabelecer contratos estáveis, acrescentar negociação de capacidades e manter uma ponte de compatibilidade. Em seguida, o desktop será migrado gradualmente para um cliente HTTP. Não removeremos o caminho legado antes de provar que todos os fluxos utilizados pelo desktop têm endpoints equivalentes.

## 2. Componentes observados

| Componente | Implementação observada | Consequência |
|---|---|---|
| Desktop | Python/CustomTkinter; inicia o servidor mobile no fluxo atual e agenda sincronização periódica. | A versão do desktop está acoplada ao módulo Python do servidor. |
| Servidor operacional | mobile/servidor.py, HTTP com biblioteca padrão do Python, porta 8765. | As rotas operacionais usam /api/... sem versão geral do contrato. |
| Interface mobile | mobile/static/index.html, servida pelo servidor e adaptada por perfil. | Clientes web/mobile usam HTTP. |
| APK Android | Casca WebView; carrega a interface servida pelo servidor e mantém recursos locais de contingência. | versionName/versionCode identificam o APK, não a versão do contrato HTTP. |
| Banco operacional mobile | SQLite mobile.db, aberto pelo processo servidor e também diretamente pelo desktop no mesmo computador. | A integração direta impede separação real do serviço. |
| Banco clínico desktop | Banco local do desktop, separado do banco operacional mobile. | A sincronização exige conversão e revisão entre modelos; não é cópia de tabelas. |
| Arquivamento institucional | API independente para POST /v1/fechamentos, descrita em docs/arquivamento/openapi.yaml. | É pacote documental diário, não sincronização operacional. |

## 3. Fluxos atuais

### 3.1 Mobile → servidor

- O cliente web/APK usa POST /api/login e rotas HTTP autenticadas em /api/....
- O servidor aplica autenticação e permissões por perfil, valida e grava no banco operacional.
- O cliente offline mantém snapshots e fila local; operações POST da fila usam X-Nutrilab-Operation-Id.
- O servidor mantém operacoes_idempotentes: compara a impressão digital do pedido e devolve a resposta previamente registrada em caso de reenvio. Reutilizar o ID com conteúdo diferente gera HTTP 409.
- GET /api/status informa disponibilidade, rede e identidade do servidor, mas não anuncia versão do contrato, janela de compatibilidade nem recursos disponíveis.

### 3.2 Desktop → servidor

O caminho de sincronização periódica em main.py:
1. Consulta http://127.0.0.1:8765/api/status para verificar se o servidor responde.
2. Resolve o caminho do banco com integracao_mobile.caminho_mobile_db().
3. Chama integracao_mobile.sincronizar_automaticamente(banco_desktop, banco_mobile, data).

A sincronização de dados não utiliza a API HTTP. Em integracao_mobile.py:
- há importação direta de mobile.servidor;
- _abrir_mobile() verifica funções internas como migrar, publicar, decidir, linhas_mapa e exportar;
- o código abre o mesmo mobile.db, executa DDL/migrações e chama funções internas;
- se as funções internas esperadas não existirem, a integração informa que o servidor está desatualizado e orienta aplicar outro pacote.

Essa verificação por nomes de funções é acoplamento de implementação, não negociação de protocolo.

### 3.3 Versões e contratos existentes

- mobile/version.properties e mobile/android/version.properties identificam a versão do APK (versionName 1.0.3 e versionCode 30000002 na base auditada).
- GET /api/mobile/update informa versão, tamanho e SHA-256 do APK. Isso controla distribuição do pacote Android, não compatibilidade das rotas.
- GET /api/admin/exportar?data=... retorna esquema: 4. Esse número é a versão do formato de exportação, não uma versão global da API.
- A exportação atual inclui snapshot completo de mapa por setor, inclusive leitos vazios, conforme a função exportar().
- Não há contrato geral de versão/negociação de cliente e capacidades.
- A OpenAPI existente documenta apenas arquivamento; não documenta a API operacional mobile completa.

## 4. Funcionalidades a preservar

A migração não deve remover nem simplificar:
- perfis, autorização e regras aplicadas no servidor;
- fila offline e cache local protegido no Android;
- idempotência por operação e rejeição de reutilização com conteúdo diferente;
- snapshots de mapa, estoque, refeições, menu do dia, suplementos e itens;
- publicação do mapa pela Nutrição/Administração e avisos aos setores;
- propostas de correção da Copa e revisão humana no desktop;
- regras de movimentação de estoque e autoria;
- separação entre banco clínico desktop e banco operacional mobile.

A fila offline do dispositivo não substitui a sincronização do desktop. São clientes distintos e ambos precisam de confirmação individual das operações.

## 5. Lacunas que impedem a independência

| Lacuna | Evidência | Trabalho |
|---|---|---|
| Sem versão global da API | Rotas /api/...; /api/status não declara versão contratual. | Versão principal e endpoint de capacidades. |
| Desktop acoplado ao código | Importação mobile.servidor e verificações hasattr em _abrir_mobile(). | Cliente HTTP e contratos documentados. |
| Desktop e servidor co-localizados | integracao_mobile.py abre diretamente mobile.db. | Servidor como processo independente; clientes acessam API. |
| Sem negociação de capacidades | Não há matriz de versões e recursos. | Publicar capacidades e limites de suporte. |
| OpenAPI operacional incompleta | A OpenAPI disponível é exclusiva do arquivamento. | Especificação operacional e testes de contrato. |
| Versões misturadas | APK, esquema de exportação e servidor não têm política comum. | Versionar API, DTOs e clientes separadamente. |
| Conflitos heterogêneos | Existem propostas/revisões; plano registra pendências de cursor/histórico e conflitos completos. | Revisões e conflitos por entidade/campo. |
| Desktop realiza outras operações diretas | Integração também administra catálogo, pedidos, movimentos e aprovações. | Inventariar operações e criar endpoints equivalentes antes de migrar cada fluxo. |

## 6. Arquitetura-alvo

O servidor operacional será o ponto único de entrada para os clientes. Desktop, Copa, Cozinha e Almoxarifado poderão ter versões diferentes; cada cliente declara plataforma/versão, consulta capacidades e usa contratos de dados versionados.

    Desktop ─────────────────┐
    Mobile Copa ─────────────┤
    Mobile Cozinha ──────────┼── API operacional versionada
    Mobile Almoxarifado ─────┘             │
                                           ▼
                               Servidor operacional NutriLab
                               - autenticação e autorização
                               - contratos/DTOs versionados
                               - validação das regras
                               - idempotência e auditoria
                               - revisões/cursor de sincronização
                                           │
                                           ▼
                               Banco gerido exclusivamente pelo serviço

    Arquivamento institucional diário: serviço e API distintos.

### 6.1 Versionamento em camadas

Separar explicitamente:
1. Versão do cliente: desktop, APK ou frontend web. Não define a versão da API.
2. Versão principal da API: contratos HTTP incompatíveis; primeira linha canônica em /api/v1/....
3. Versão do esquema de cada recurso: DTO/snapshot de mapa, estoque, refeição, suplemento etc.
4. Versão do servidor: release implantada, informativa para suporte, não condição rígida de compatibilidade.

Mudanças aditivas, opcionais e sem mudança semântica podem permanecer na mesma versão principal. Remover/renomear campos, mudar semântica, unidade ou obrigatoriedade exige novo contrato principal ou de recurso e adaptador explícito.

### 6.2 Negociação de capacidades

Criar GET /api/capabilities, sem autenticação e sem dados clínicos/sensíveis. A resposta declara identificador do serviço, versão do documento de capacidades, versões de API suportadas, limites de cliente por plataforma, release do servidor, hora do servidor, recursos disponíveis, esquemas aceitos/produzidos e avisos de descontinuação.

Cada cliente enviará tipo/plataforma, versão do cliente e versão de API solicitada. A identidade autenticada do dispositivo será acrescentada com o fluxo de registro/revogação. Metadados não concedem permissão: autenticação, autorização e validação continuam obrigatórias.

### 6.3 Compatibilidade legada

- Preservar /api/... como fachada legada, encaminhando para os mesmos serviços de domínio das rotas versionadas.
- Não manter duas implementações de regra de negócio.
- Não remover rota legada sem medir uso, identificar clientes, publicar aviso de descontinuação, executar testes e aprovar rollback.
- APK já instalado continua usando rotas atuais durante a migração.
- Migrar desktop módulo por módulo; fluxo antigo permanece enquanto não existir cobertura HTTP completa.

### 6.4 Sincronização, idempotência e conflitos

Cada alteração enfileirada deve ter identificador único de operação, cliente/dispositivo, usuário autenticado, data/hora, versão-base e tipo de operação, conforme a entidade. O servidor confirma a operação e fornece revisão resultante. A sincronização incremental utiliza cursor/revisão durável, não apenas relógios locais.

- Reenvio idêntico retorna confirmação anterior; mesmo ID com conteúdo diferente retorna conflito.
- A fila só marca concluída uma operação individualmente confirmada.
- Movimentações de estoque são eventos auditáveis, não simples saldos sobrescrevíveis.
- Conflitos clínicos ou de identidade de paciente exigem revisão autorizada.
- Campos independentes só podem ser mesclados quando a regra do recurso permitir e a operação for auditada.
- Até a migração do backend clínico da Fase 3, o desktop continua aplicando localmente apenas propostas autorizadas recebidas pela API.

### 6.5 Banco e implantação

- Nenhum cliente remoto abre o SQLite do servidor.
- Somente o processo do serviço acessa diretamente seu armazenamento.
- O SQLite operacional pode permanecer no computador hospitalar durante a transição; isso não exige migrar imediatamente para PostgreSQL.
- A extração do serviço e seu ciclo de atualização serão separados do executável desktop.
- A futura troca para banco cliente/servidor segue Fase 3/ADR-0003 e exige migração, backup e restauração em ambiente sintético.

## 7. Sequência de implementação em PRs

| PR | Escopo | Critério de avanço |
|---|---|---|
| 1 — auditoria e decisão | Este documento e ADR-0010; sem mudança de runtime. | Dependências e sequência registradas. |
| 2 — capacidades iniciais | GET /api/capabilities público, estrutura versionada, documentação e testes; preserva /api e não divulga dados sensíveis (PR #323 integrada). | Integrado. A negociação mínima da versão do cliente e os metadados de identificação permanecem pendentes. |
| 3 — adaptador de API v1 | Prefixo /api/v1 encaminha para os mesmos handlers; inclui cabeçalho de versão, rejeição HTTP 426 para versões não implementadas e testes de paridade/idempotência/permissão (PR #324 em validação). OpenAPI operacional completa fica em etapa subsequente. | Mesmas regras de autorização e resultados para cliente legado e v1; sem duplicar domínio. |
| 4 — cliente HTTP desktop | Cliente comum; migrar mapa, publicação, exportação e revisão de propostas. | Testes E2E com bancos sintéticos separados; sem acesso direto no fluxo migrado. |
| 5 — catálogo e estoque | Migrar catálogo, pedidos, saldo, movimentos e suplementos; criar endpoints ausentes. | Fluxos migrados deixam de abrir mobile.db diretamente. |
| 6 — sincronização robusta | Cursor/revisões, fila desktop, dispositivo e conflitos por entidade. | Interrupção/reenvio não duplica nem descarta operações. |
| 7 — servidor independente | Separar processo, execução e atualização do pacote desktop. | Atualizar desktop não interrompe nem atualiza o servidor acidentalmente. |
| 8 — retirada gradual do legado | Medir uso e retirar importações/aliases após migrar clientes suportados. | Matriz de compatibilidade e rollback aprovados. |

A ordem pode ser refinada pelo inventário de chamadas. Schema do banco e contratos HTTP não serão alterados juntos sem migração e testes correspondentes.

## 8. Matriz mínima de testes

| Cliente | Servidor | Resultado |
|---|---|---|
| APK legado | servidor novo | Rotas legadas continuam durante a janela de compatibilidade. |
| APK novo | servidor compatível | API v1 e recursos anunciados funcionam. |
| Desktop legado | servidor novo | Fluxo anterior continua durante a transição. |
| Desktop novo | servidor compatível | Usa HTTP, sem abrir banco operacional diretamente. |
| APK e desktop em versões distintas | mesmo servidor | Operações autorizadas funcionam sem exigir versões iguais. |
| API principal não suportada | servidor | Erro estruturado; sem interpretar parcialmente o payload. |
| Cliente offline por período prolongado | servidor recuperado | Reenvia sem duplicar; conflitos ficam visíveis. |
| Dois clientes alteram a mesma entidade | servidor | Conflito identificado pela revisão-base. |
| Perfil sem permissão | qualquer versão | API nega chamada direta não autorizada. |

CI Windows/Linux, build Android e E2E com bancos sintéticos são critérios de cada PR afetada. Homologação em aparelhos físicos será necessária antes da liberação operacional.

## 9. Segurança e limites de liberação

A API atual utiliza HTTP em rede privada/Tailscale e sessões em memória. Isso não equivale a TLS nem resolve o ciclo de vida independente do servidor. Antes de exposição externa ou liberação multiestação, implantar TLS/VPN conforme política institucional, autenticação/autorização robustas, revogação de dispositivos, limitação de requisições, auditoria, backup e restauração.

Dados de pacientes, antropometria, diagnóstico, evolução, tokens, senhas e bancos reais não serão usados em testes ou logs. Versionamento não amplia permissões da Copa, Cozinha ou Almoxarifado.

## 10. Verificação desta auditoria

PR documental; nenhum arquivo Python, banco, endpoint ou APK é alterado. A inspeção abrangeu main.py, integracao_mobile.py, mobile/servidor.py, mobile/static/index.html, propriedades de versão Android, documentos de integração/sincronização, OpenAPI de arquivamento, ADRs e testes mobile/offline/HTTP E2E.

Nenhum teste automatizado foi executado localmente nesta PR documental. O CI da PR será acompanhado e seu resultado será registrado na entrega. A primeira PR de runtime terá testes novos e de regressão antes de ser considerada concluída.
