# Integração HTTP do Almoxarifado desktop

**Cliente:** `mobile/desktop_http_almox.py`
**Rotas:** API operacional v1 (`/api/v1/admin/almox/catalogo`, `/api/v1/admin/itens`)
**Autorização:** sessão Administrador mantida em memória pelo desktop.

## Contrato do catálogo

`GET /api/v1/admin/almox/catalogo` retorna ID remoto, nome, unidade, preço, embalagem, código TBCA, categoria, validade, estado ativo e o último saldo histórico do estoque `almox` por item. Cada linha inclui a data e o timestamp do saldo. O endpoint não mistura saldos de Copa ou Cozinha.

As rotas `POST /api/v1/admin/itens` e `POST /api/v1/admin/itens/{id}` criam e atualizam o catálogo compartilhado. A atualização aceita nome, unidade e estado ativo; campos omitidos preservam o valor existente no servidor. Isso permite enviar somente os metadados que mudaram sem apagar preço, validade ou TBCA por omissão.

## Vínculos e idempotência

O desktop mantém a tabela local `Almox_Mobile_Vinculos` com o par `id_item_desktop` / `id_item_mobile`. A associação é persistente, portanto um produto não depende de os dois bancos produzirem o mesmo autoincremento.

Quando não existe vínculo, o serviço tenta identificar correspondência por nome e unidade normalizados. Se houver nomes repetidos ou a mesma descrição com unidade divergente, a sincronização registra erro de revisão, em vez de criar duplicata.

Antes de cada POST, o serviço grava a operação em `Mobile_HTTP_Operacoes`. Se a resposta se perder depois de o servidor gravar o item, a retomada usa o mesmo `X-Nutrilab-Operation-Id`; o endpoint devolve a confirmação anterior e o cliente recupera o ID remoto sem duplicar o produto.

O código TBCA remoto é preservado quando o desktop ainda não registrou uma decisão explícita de vínculo (`tbca_vinculo_definido=0`). Um vínculo manual definido no desktop pode substituir ou remover o vínculo remoto. As unidades de embalagem são canonicalizadas antes do POST no mesmo padrão do servidor: kg/mg para g e L para mL. Isso evita atualizações artificiais após a leitura do catálogo, quando o servidor já converteu a unidade.

## Saldos e Gestão Alimentar

A sincronização de catálogo não publica movimentos nem substitui saldos. Cada estoque continua com seu próprio livro-razão. O endpoint do catálogo oferece somente leitura do último saldo de Almoxarifado; as rotinas de movimentação continuam em etapas HTTP separadas.

Após sincronizar, o serviço atualiza o espelho local de produtos usado pela Gestão Alimentar, mantendo `id_item_desktop` e `tipo_item` para que os vínculos das fichas técnicas não dependam do ID remoto.

A importação de classificação copia categoria/validade para o item desktop apenas quando os valores remotos são específicos e não vazios. A categoria padrão e a validade vazia não apagam dados existentes.

## Interface

Com sessão Administrador HTTP ativa, os botões de sincronização do catálogo, importação de classificação, vínculo TBCA, criação de fichas demonstrativas e saldos consultam a API. Requisições de rede são executadas em segundo plano. Quando não há sessão HTTP, o fluxo SQLite antigo permanece como compatibilidade temporária; erros da API com sessão ativa não acionam fallback silencioso.

## Livro de movimentos via HTTP

A sincronização de entradas, consumo, perdas, ajustes e estornos está descrita em [INTEGRACAO_ALMOX_MOVIMENTOS_HTTP.md](INTEGRACAO_ALMOX_MOVIMENTOS_HTTP.md). O catálogo é sincronizado antes dos eventos; cada movimento usa device_id + ID local e uma operação idempotente. O servidor só aplica o delta quando o saldo atual corresponde ao saldo anterior calculado pelo desktop; divergências permanecem pendentes para conciliação. O registro remoto conserva data/hora original e informa aplicado_em para identificar quando o saldo central foi atualizado.

## Pedidos e recebimentos por HTTP

Os endpoints de pedidos criam um espelho remoto do pedido local sem alterar saldo. A identidade é o dispositivo e o ID do pedido desktop. O recebimento sincroniza o movimento do livro e marca o pedido na mesma transação, preservando quantidade recebida, custo total do lote e responsável. O recebimento usa um `operation_id` próprio no cabeçalho e no corpo; o objeto de movimento conserva outro identificador estável, que pode já ter sido aplicado pela sincronização de Movimentações. Uma resposta perdida pode ser repetida sem duplicar a entrada. Os prazos médios/mínimos/máximos são calculados no servidor somente para pedidos recebidos.

A tela `Reposição` continua gravando primeiro em `almox_reposicao.py` e no livro `Almox_Movimentos` local. Com sessão Administrador HTTP ativa, ela inicia `mobile/desktop_http_almox_orders.py` em segundo plano, mantém uma tabela de IDs remotos e apresenta o estado da sincronização por pedido. O serviço envia o movimento imutável em ordem cronológica antes de confirmar o recebimento; a rota de pedido reconhece um movimento previamente sincronizado e não soma o saldo novamente. Sem sessão ou rede, pedido e recebimento continuam locais, com envio posterior pela ação manual.
