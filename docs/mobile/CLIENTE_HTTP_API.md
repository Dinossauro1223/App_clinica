# Cliente HTTP para a API operacional

**Módulo:** `mobile/api_client.py`  
**Contrato:** API operacional v1 (`/api/v1`)  
**Dependências:** biblioteca padrão do Python

## Objetivo desta etapa

Disponibilizar uma camada HTTP reutilizável para que desktop e ferramentas técnicas possam conversar com o servidor pelo contrato público, sem importar funções internas de `mobile.servidor` nem abrir o banco SQLite operacional.

Esta biblioteca fornece a sessão HTTP reutilizável, mas não armazena credenciais e não troca sozinha a sincronização da tela. O serviço `mobile/desktop_http_sync.py` já usa esse cliente para enviar catálogo e snapshots do mapa por HTTP; a conexão da tela desktop e o recebimento/revisão das alterações continuam em etapas próprias.

## Uso básico

```python
from mobile.api_client import ClienteAPI

api = ClienteAPI(
    "http://127.0.0.1:8765",
    timeout=5,
    cliente="desktop",
    versao_cliente="1.4.0",  # opcional; não é a versão da API
)

capacidades = api.capacidades()  # GET /api/v1/capabilities
sessao = api.login("usuario", senha)  # POST /api/v1/login
usuario = api.usuario_atual()  # GET /api/v1/eu, com Bearer token
api.encerrar_sessao()  # descarta o token local
```

As rotas informadas ao cliente são relativas à raiz v1: `api.get("eu")`, `api.post("mapa", dados)`. O módulo não oferece caminho para acessar diretamente o banco do servidor.

## Segurança e comportamento

- O token recebido no login fica somente no atributo privado da instância, em memória. Não é gravado em arquivo, banco, configuração ou log.
- `encerrar_sessao()` descarta o token local. A sessão remota continua submetida à expiração e às regras do servidor.
- Senhas e tokens não são incluídos nas mensagens de exceção geradas pelo cliente.
- O cliente não repete POSTs automaticamente. Para operações mutáveis, o chamador deve gerar um identificador estável e reutilizá-lo no reenvio por meio de `operation_id`.
- O cliente aceita somente HTTP(S), a origem do servidor e rotas da API v1. Não aceita credenciais embutidas na URL, query string na origem nem caminhos externos.
- O cliente não substitui TLS, VPN, controle de rede, autenticação ou autorização do servidor. Para tráfego fora do próprio computador, usar uma conexão protegida pela infraestrutura de rede aprovada pelo hospital.
- O cliente envia `X-Nutrilab-Client` e, quando conhecida, `X-Nutrilab-Client-Version`. Nesta etapa o servidor ainda não usa esses cabeçalhos para autenticação, autorização ou negociação; são metadados preparatórios, não credenciais nem permissões.

## Tratamento de erros

- `ErroAPI`: resposta HTTP recusada; expõe `status`, `mensagem` e o objeto JSON de erro.
- `ErroTransporte`: falha de conexão ou timeout.
- `ErroRespostaAPI`: resposta recebida sem JSON válido.
- `ValueError`: entrada local inválida, rota não permitida ou corpo acima do limite HTTP de 900 KB.

## Escopo não migrado

A sincronização automática, leitura de propostas, aprovação/recusa, publicação do mapa, importação de refeições/estoque e operações administrativas ainda utilizam a integração local atual. Elas não devem ser trocadas por chamadas HTTP até que a autenticação interativa do desktop, permissões por operação, idempotência, conflitos e fluxo offline estejam cobertos por testes de ponta a ponta.

## Testes

`tests/test_mobile_api_client.py` cobre formação de URLs v1, identificação do cliente, login e uso do Bearer token, descarte de sessão, idempotência explícita, limites de payload, validação de origem/rota e tradução de erros. Os testes usam respostas simuladas e não dependem de aparelho, rede externa ou servidor em execução.


## Primeira integração de mapa e catálogo

`mobile/desktop_http_sync.py` recebe uma instância autenticada do cliente e executa o envio do catálogo ativo e do mapa completo por setor. Antes do POST, grava o payload e o `operation_id` em `Mobile_HTTP_Operacoes`; quando a resposta se perde, o reenvio reutiliza a mesma identidade. Após o POST, consulta novamente o mapa por HTTP e só atualiza `Mobile_Visto`/`Mobile_Enviado` quando a assinatura recebida corresponde ao estado enviado. O envio do mapa usa `POST /api/v1/admin/desktop/mapa/sincronizar`, e o catálogo usa `POST /api/v1/admin/desktop/suplementos/sincronizar`.

A função de serviço já tem testes HTTP ponta a ponta com banco e servidor sintéticos. A tela do desktop ainda não foi conectada a esse serviço, e a sincronização automática em segundo plano permanece no fluxo legado até que exista uma sessão administrativa interativa na interface.

## Outbox durável do desktop

O módulo `mobile/desktop_http_outbox.py` persiste operações POST antes do envio, mantém o mesmo `X-Nutrilab-Operation-Id` entre tentativas e ordena a fila pela sequência real de inserção do SQLite. O payload é removido da fila ativa após confirmação ou rejeição. Detalhes: [DESKTOP_HTTP_OUTBOX.md](DESKTOP_HTTP_OUTBOX.md).

## Sessão administrativa do desktop

`mobile/desktop_api_session.py` encapsula o login administrativo e a vida útil do cliente HTTP. A classe `SessaoDesktopAPI` consulta as capacidades, exige suporte a v1, autentica e valida que o perfil seja `admin`. O token permanece no objeto `ClienteAPI` em memória e é apagado ao desconectar. O único dado persistido em `Mapa_Config` é a origem HTTP do servidor (`desktop_api_url`); login, senha e token não são gravados. Uma tentativa de reconexão inválida não derruba uma sessão administrativa válida que já esteja ativa.

Os testes usam servidor e banco sintéticos e cobrem login válido, perfil Copa recusado, senha inválida, troca de sessão, logout e ausência de credenciais persistidas.

## Uso pela tela Mobile do desktop

A janela `Mobile (copa)` mantém uma instância de `SessaoDesktopAPI` associada ao objeto principal do aplicativo. O login e o envio são executados por `ui_workers`, fora do thread do Tk. O botão `Enviar mapa completo` primeiro consulta `GET /api/v1/admin/exportar` para calcular propostas e avisar o usuário; somente após a confirmação explícita chama `enviar_mapa_http`. Falha na consulta remota cancela o envio. A sessão não sobrevive ao encerramento completo do aplicativo, pois o token não é persistido.

A tela usa esse serviço nos botões Verificar, Aplicar marcados e Ignorar marcados quando há sessão Administrador HTTP. Sem sessão, preserva o fluxo legado. Comparação PC × Mobile e atividade das copeiras já usam HTTP quando a sessão está ativa. A sincronização automática de 30 segundos também usa HTTP quando a sessão Administrador existe no objeto principal do desktop; sem sessão, permanece o fallback local temporário.

## Recebimento e revisão HTTP

`mobile/desktop_http_receive.py` consulta `GET /api/v1/admin/exportar`, confere esquema 4, importa refeições/estoque/movimentos para caches locais e devolve propostas sem aplicá-las automaticamente. Para correções da Copa, persiste a decisão e a proposta no outbox local, envia `POST /api/v1/nutri/correcoes/{id}` com identificador idempotente e só então conclui a parte local. Um HTTP 404 é reconciliado consultando correções aprovadas/recusadas. Decisão oposta feita em outro painel é conflito; nenhuma alteração local é aplicada.

A interface chama esse serviço em segundo plano quando há sessão Administrador ativa; a revisão humana continua obrigatória. Ver [DESKTOP_HTTP_RECEIVE.md](DESKTOP_HTTP_RECEIVE.md).

## Comparação PC × Mobile

A tela usa `GET /api/v1/admin/exportar?data=...` para buscar o snapshot e resolver o setor remoto quando há sessão Administrador ativa. A consulta é feita em segundo plano e não abre `mobile.db`. O comparativo mostra timestamps e não aplica nem sobrescreve diferenças. Sem sessão, permanece disponível o comparador local legado.

## Atividade das copeiras

A janela `Atividade das copeiras` consulta `GET /api/v1/admin/mapa/atividade` quando há sessão Administrador ativa. Envia `periodo=mes|ano`, `ano` e, no modo mensal, `mes`. O resultado é carregado por `ui_workers`, sem abrir o SQLite operacional do servidor. Sem sessão, permanece o fallback local legado.

## Sincronização automática

`mobile/desktop_http_auto_sync.py` combina `enviar_mapa_http` e `receber_snapshot_http` para a rotina de 30 segundos do `main.py`. Requer uma `SessaoDesktopAPI` autenticada como Administrador. Envia catálogo/mapas por HTTP, recebe snapshots e atualiza caches auxiliares sem aplicar propostas automaticamente. Quando o snapshot já é idêntico ao servidor, não cria novo POST. Sem sessão, o `main.py` mantém o caminho legado temporariamente.

## Contas de acesso e saldos por HTTP

Com sessão Administrador ativa, o módulo da tela consulta `GET /api/v1/admin/usuarios` e cria contas com `POST /api/v1/admin/usuarios`. A sessão Bearer já autentica o administrador; a interface não pede nem persiste outra senha administrativa. A senha digitada é somente a nova senha do usuário e é enviada pelo canal HTTPS/HTTP configurado para a API, sem ser salva no desktop.

A consulta `Saldos por estoque` usa `GET /api/v1/admin/exportar?data=...`, atualiza os caches locais por meio dos mapeamentos existentes e lê a tabela de cache local para a apresentação. Em sessão HTTP ativa não abre o SQLite operacional do servidor. Sem sessão, a interface preserva os caminhos locais legados.

O link do painel web é montado a partir de `desktop_api_url`, não de `localhost` fixo.

## Catálogo do Almoxarifado

O serviço `mobile/desktop_http_almox.py` sincroniza itens do Almoxarifado desktop com `GET /api/v1/admin/almox/catalogo` e as rotas `POST /api/v1/admin/itens`. Os IDs locais e remotos ficam ligados na tabela `Almox_Mobile_Vinculos` do banco desktop. Cada POST é persistido em `Mobile_HTTP_Operacoes` antes do envio; a perda da resposta não gera um segundo item porque a retomada reutiliza o mesmo identificador idempotente.

O endpoint de catálogo informa os metadados TBCA/categoria/validade e o último saldo histórico de `almox`; ele não transfere movimentos nem mistura os estoques de Copa e Cozinha. Consulte [INTEGRACAO_ALMOX_HTTP.md](INTEGRACAO_ALMOX_HTTP.md) para a política de vínculos e conflitos.

## Catálogo e saldos do Almoxarifado

A tela `Almoxarifado` reutiliza a sessão Administrador HTTP para sincronizar itens, vínculos TBCA e classificações. O cliente consulta `GET /api/v1/admin/almox/catalogo`, cria/atualiza itens via `POST /api/v1/admin/itens` e mantém IDs locais/remotos em `Almox_Mobile_Vinculos`. Cada alteração de catálogo passa pela outbox e usa o mesmo `X-Nutrilab-Operation-Id` em tentativas repetidas.

A visualização de saldos consulta `/api/v1/estoque` separadamente para almox, cozinha e copa. O fluxo não envia movimentos nem soma estoques diferentes. A política do catálogo, incluindo TBCA e conflitos de nome/unidade, está em [INTEGRACAO_ALMOX_HTTP.md](INTEGRACAO_ALMOX_HTTP.md).

## Livro de movimentos do Almoxarifado

O serviço mobile/desktop_http_almox_movements.py sincroniza o livro local de entrada, consumo, perda, ajuste e estorno pela API v1. Cada movimento usa um identificador estável do dispositivo e do ID local; a outbox persiste o mesmo operation_id antes do POST. O servidor compara o saldo atual com saldo_antes e responde HTTP 409 sem aplicar o delta se houver divergência. O registro remoto conserva a data/hora original e a data de aplicação central, permitindo reconhecer envios que chegaram após um período offline.

A interface Almoxarifado oferece uma ação manual para enviar os movimentos pendentes em ordem cronológica. Sem sessão Administrador, a ação informa a necessidade de conectar; não grava diretamente no SQLite operacional do servidor.

## Pedidos e recebimentos do Almoxarifado

As rotas administrativas v1 mantêm o espelho dos pedidos de reposição e o recebimento parcial/total. O envio inicial de um pedido não altera estoque: `POST /api/v1/admin/almox/pedidos/sincronizar` usa `device_id + id_pedido_desktop` e exige um `operation_id` estável. O cliente precisa persistir o ID remoto associado ao pedido local.

O recebimento é uma única operação que inclui o movimento local e o pedido remoto: `POST /api/v1/admin/almox/pedidos/{id}/receber/sincronizar`. O servidor aplica o movimento imutável do livro de movimentos e atualiza o pedido na mesma transação. O ID de operação do recebimento é estável e repetido no cabeçalho e no campo de nível superior do corpo. O movimento interno conserva seu próprio `operation_id`, distinto, para que um evento já sincronizado pela aba Movimentações seja reconhecido sem aplicar o saldo novamente. A quantidade efetivamente recebida pode ser parcial e o custo pode ser informado como preço unitário ou custo total do lote.

A aba `Reposição` usa `mobile/desktop_http_almox_orders.py` quando existe sessão Administrador HTTP. Pedidos são gravados localmente e enviados pelo worker; recebimentos são primeiro lançados no livro local e depois sincronizados. A outbox persiste separadamente o ID do pedido, do recebimento e do movimento, permitindo retomada após perda de resposta e reconhecimento de movimentos enviados pela aba Movimentações. A tela mostra o estado remoto por pedido; sem sessão, o registro local continua disponível para uso offline.
