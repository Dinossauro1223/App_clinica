# Consumo observado da cozinha e construção de fichas

## Objetivo

Organizar as retiradas de ingredientes do almoxarifado para a cozinha, permitir sua associação às preparações esperadas e produzir médias e custos observacionais que possam orientar a construção/revisão das fichas técnicas já cadastradas na Gestão alimentar.

## Fluxo de dados

1. **Cadastro do produto:** nome, unidade de estoque, categoria, validade, preço por unidade e conteúdo da embalagem podem ser mantidos no desktop e publicados no catálogo mobile. Categorias não padrão e validades preenchidas no mobile podem ser importadas pelo botão **Importar categoria/validade do mobile**; campos vazios não apagam dados do desktop. O desktop mantém espelho do produto na tabela `GA_Produtos_Almox`.
2. **Movimentação:** cada transferência ou devolução mobile guarda data/hora, origem/destino, ID do item, quantidade, usuário, observação opcional e preço/custo snapshot.
3. **Importação:** o desktop importa um intervalo da base mobile para `Mobile_Movimentos`, mantendo `(data,id_mobile)` como chave única. A importação é idempotente.
4. **Preparações esperadas:** a aba Consumo observado permite cadastrar o que a cozinha espera preparar para cada dia/refeição, número previsto de porções e vínculo a uma ficha técnica. Preparações sem ficha ainda podem existir como rascunho, mas não entram no cálculo nutricional da alimentação oral.
5. **Destinação:** uma retirada Almoxarifado → Cozinha pode ser repartida entre preparações, uso geral/não identificado e perda. Quando a preparação tem ficha vinculada, o produto retirado precisa constar entre os ingredientes da ficha; se o ingrediente tem código TBCA, o produto do estoque precisa manter o mesmo código. A soma das destinações não pode exceder a retirada. Cada substituição cria uma revisão; versões anteriores são inativadas, mas preservadas.
6. **Produção real:** a tela registra porções efetivamente produzidas. O relatório cruza essas porções com os custos das retiradas alocadas à preparação e calcula custo por porção produzida quando os dados são completos.
7. **Análise:** o relatório apresenta totais, médias por dia corrido e por dia com retirada, intervalo médio entre retiradas, itens sem destinação, consumo alocado por preparação e custo por porção produzida.

## Regras para não contar duas vezes

- Transferências `almox` → `cozinha` entram como retirada original de ingredientes.
- Devoluções `cozinha` → `almox` entram com quantidade e custo negativos na apuração líquida. Exemplo: retirada de 100 g e devolução de 20 g = 80 g líquidos.
- A devolução reduz primeiro o saldo ainda não destinado da retirada original. Se a quantidade já tiver sido alocada, o relatório desconta a devolução da alocação mais recente e do custo correspondente; a tela sinaliza quando a alocação existente precisa de revisão.
- Transferências `cozinha` → `copa` continuam no histórico geral, mas não entram novamente no total retirado do almoxarifado.
- A chave de movimento é `(data,id_mobile)`; reimportar um período não cria nova retirada.
- Os IDs de item e movimento não são descartados na integração.
- Unidades diferentes permanecem distintas. Não há conversão automática entre pacote, unidade, kg, g, litro ou ml sem equivalência cadastrada/confirmada.

## Custos e preços

O mobile grava preço unitário/custo snapshot quando o item tem preço cadastrado no momento da transferência. Cada alocação guarda o preço/custo utilizado na sua revisão. A alteração do preço atual não deve reescrever snapshots históricos.

Movimentos antigos sem preço snapshot:
- continuam sem preço histórico na origem;
- a visualização pode mostrar preço atual como estimativa, com o rótulo **Atual***;
- o custo estimado não é apresentado como custo histórico comprovado.

## Retirada versus consumo efetivo

A análise calcula **retirada líquida após devoluções** e permite associar retiradas positivas às preparações, mas não declara que tudo o que saiu do almoxarifado foi consumido. Uma parte pode permanecer no estoque da cozinha, ser transferida para a copa ou se perder.

Para apurar consumo efetivo em uma etapa posterior, ainda será necessário conferir estoque físico inicial/final por ingrediente e período, registrando entradas, transferências, devoluções e perdas. Sem essas informações o programa mantém a quantidade como retirada observada/alocada, não como consumo confirmado.

## Fichas observacionais

A média por preparação será calculada com base nas quantidades destinadas a ela em diferentes execuções. Quando as porções previstas forem informadas, o sistema apresenta quantidade por porção prevista. Esse resultado é uma **estimativa observacional**: não substitui pesagem, rendimento final, fator de correção, per capita líquido/bruto nem validação pela Nutrição.

A ficha técnica oficial continua sendo mantida no editor existente (`GA_Fichas` / `GA_Ficha_Ingredientes`). Esta etapa não cria uma segunda base de fichas e não aprova automaticamente uma ficha a partir da média.


## Fichas técnicas, TBCA e público

- A planilha TBCA é importada para a tabela local `GA_TBCA_Alimentos`; depois da importação, as consultas usam a base interna do NutriLab, sem precisar abrir a planilha a cada preparação.
- O item do Almoxarifado desktop guarda seu código TBCA no cadastro. Ao usar **Sincronizar catálogo mobile**, o código é publicado no catálogo mobile e no espelho local da Gestão Alimentar; os saldos e movimentos continuam em livros separados. Cada ingrediente da ficha é então associado ao produto pelo ID TBCA. Se houver uma única correspondência, o editor preenche o vínculo automaticamente; se houver mais de uma apresentação, a escolha é manual.
- Ao salvar, o sistema rejeita a associação de um ingrediente TBCA a um produto com código TBCA diferente. A ficha também mostra custo total e custo por porção a partir dos preços e conteúdos de embalagem cadastrados no estoque.
- As fichas são classificadas por público: **paciente — sem sal** ou **funcionário/acompanhante — normal**. A lista usa cores, sem criar uma coluna extra. Fichas antigas sem classificação precisam ser revisadas antes de serem usadas.
- O botão **Gerar exemplos de almoço** cria modelos de arroz branco, feijão carioca, frango ensopado, abóbora refogada e salada, cada um com versão sem sal e versão normal. O botão só cria fichas quando encontra todos os alimentos na TBCA e um produto único correspondente no Almoxarifado.
- As gramagens dos exemplos são demonstrativas e editáveis; rendimento, FC, per capita, técnica de preparo e preços locais devem ser conferidos pela Nutrição antes de uso na produção.

## Adequação da alimentação oral e suplementação

Para paciente com via **Oral** e consistência **Livre**, o Mapa Nutricional soma uma porção individual de cada preparação do cardápio diário cuja ficha esteja classificada como **paciente — sem sal**. O sistema apresenta kcal, proteína e percentual das metas. As metas da suplementação são então calculadas sobre o saldo que falta após essa oferta alimentar, e não sobre a meta total.

Se faltar ficha técnica, classificação, composição TBCA ou houver divergência entre o código TBCA e o produto do Almoxarifado, o cálculo correspondente fica pendente; não se apresenta um percentual parcial como se fosse o total. O valor é a **oferta prevista pelo cardápio**, não uma medição do que o paciente efetivamente ingeriu.

## Custo por porção produzida

O relatório de consumo observado usa as retiradas registradas no estoque mobile e alocadas às preparações. Ele separa preços históricos gravados nesses movimentos de preços atuais usados apenas como estimativa. A sincronização de catálogo não replica saldos nem movimentos entre o Almoxarifado desktop e o estoque mobile. O custo por porção é considerado histórico somente quando todas as alocações têm preço histórico e existe registro de porções efetivamente produzidas. Se algum preço vier do cadastro atual, o valor por porção aparece como estimativa; se faltar preço ou produção, fica indisponível.

A destinação de retiradas e o registro de produção melhoram a apuração, mas ainda não provam consumo físico integral: ingredientes podem permanecer no estoque da cozinha, retornar ao almoxarifado ou virar perda. Para afirmar consumo efetivo, continua necessária a conciliação de estoque físico inicial/final e das perdas/devoluções.

## Arquivos e funções

- `gestao_alimentar_db.py`: `salvar_preparacoes_dia`, `listar_preparacoes_dia`, `listar_movimentos_cozinha`, `salvar_alocacoes_retirada`, `listar_alocacoes_retirada`, `resumo_consumo_observado`.
- `integracao_mobile.py`: `importar_movimentos_cozinha`; o importador existente de estoque também preserva IDs e snapshots.
- `mobile/servidor.py`: categoria, validade, observação e snapshot de preço nas movimentações; devoluções da cozinha para o almoxarifado.
- `gestao_alimentar_ui.py`: aba **Consumo observado**, editor de preparações diárias e janela de destinação.
- `main.py`: menu desktop abre a Gestão alimentar.

## Limites e próxima etapa

O cadastro do cardápio esperado é manual nesta fase; não foi localizado no main atual um calendário estruturado de preparações que possa ser importado automaticamente. A próxima etapa é integrar essa tela à origem institucional do cardápio e acrescentar inventário/conciliação de estoque físico inicial/final, retornos e perdas. Só então serão disponibilizadas médias de consumo efetivo separadas das médias de retirada.
