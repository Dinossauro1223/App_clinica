# Sincronização HTTP do livro de movimentos do Almoxarifado

## Escopo

O desktop envia ao servidor central os movimentos locais de entrada, consumo, perda, ajuste e estorno pela API v1:

- POST /api/v1/admin/almox/movimentos/sincronizar
- GET /api/v1/admin/almox/movimentos

A rota de escrita exige sessão Administrador. O envio não é uma reposição entre estoques: representa o evento original lançado no livro do Almoxarifado. Movimentos de Copa e Cozinha continuam em seus próprios fluxos.

## Identidade e retomada

Cada banco desktop possui um device_id UUID persistido em Mapa_Config. Cada evento é identificado pelo par device_id + id_movimento_desktop. O operation_id é determinístico para esse par e é persistido na Mobile_HTTP_Operacoes antes do POST.

Se a resposta se perder depois de o servidor aplicar o movimento, a retomada utiliza o mesmo operation_id. A unicidade do dispositivo/ID local e a idempotência HTTP evitam duplicar o evento ou o delta no saldo.

O movimento só recebe status confirmada na tabela local Almox_HTTP_Movimentos depois que o servidor retorna o ID remoto e o saldo resultante.

## Proteção contra divergência de saldo

O cliente calcula saldo_antes a partir do livro local, respeitando a ordem cronológica e o ID do movimento. O servidor compara esse número com o saldo atual do Almoxarifado antes de aplicar o delta.

- Quando os valores coincidem, o servidor aplica a entrada/saída e registra o evento.
- Quando não coincidem, responde HTTP 409 e não altera o saldo. A operação permanece pendente como conflito para conferência.
- Um movimento retroativo anterior a outro evento já confirmado no servidor é bloqueado pelo cliente. O servidor também valida a cronologia global entre dispositivos e considera tanto os movimentos HTTP quanto as reposições/transferências do livro genérico; assim, dois eventos posteriores que se anulem no saldo não permitem inserir um registro antigo fora de ordem.
- Estornos são enviados depois do evento original, referenciam seu ID local e só são aceitos uma vez, na quantidade e operação inversas.

A integração não substitui inventário, contagem física ou conciliação de estoque. Na primeira conexão, o saldo remoto precisa estar conciliado com o saldo anterior do livro local; a API não cria um saldo de abertura artificial.

## Data original e data de aplicação central

O servidor preserva data e hora do lançamento local para auditoria. O delta altera o saldo central na data do recebimento (aplicado_em), que pode ser posterior à data original quando o desktop permaneceu offline. Assim, o saldo de disponibilidade central é atualizado na recepção, enquanto a trilha mantém a data real informada pelo desktop.

## Itens e valores

Antes de enviar movimentos, o serviço sincroniza metadados/vínculos do catálogo, mas preserva o preço médio que já está no servidor. Isso evita publicar antecipadamente o preço médio final calculado localmente e ponderar as mesmas compras uma segunda vez. O preço unitário de compra é enviado como snapshot da transação; o servidor atualiza o preço médio central sequencialmente ao aplicar cada evento.

Não há sincronização de movimento por fallback SQLite quando existe uma sessão HTTP ativa. Sem sessão Administrador, o botão solicita conexão e não tenta escrever diretamente no banco operacional remoto.

Movimentos antigos ou gerados por programações podem não possuir responsável. O servidor preserva esse campo como `NULL`; a interface atual continua exigindo responsável nos novos lançamentos manuais de saída.
