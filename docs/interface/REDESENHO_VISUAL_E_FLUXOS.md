# Redesenho visual e fluxos orientados a tarefas

## Objetivo

Reduzir o esforço para localizar uma função e entender o próximo passo, mantendo os módulos, registros, cálculos, permissões e regras de negócio existentes.

O redesenho usa três níveis de orientação:

1. **Área:** Clínica, Acompanhamento nutricional ou Gestão alimentar.
2. **Tarefa:** cadastrar, consultar, registrar, revisar, programar ou acompanhar.
3. **Estado:** conectado/desconectado, rascunho/publicado, pendente/concluído, vazio/com dados.

A interface deve explicar o que fazer sem transformar estimativas em fatos ou registros operacionais em dados clínicos.

## Padrões visuais compartilhados

O módulo `tema.py` concentra a paleta clara/escura, família tipográfica, raios, alturas de controles e componentes reutilizáveis:

- `tema.fonte()`: tipografia consistente, com fallback compatível com testes sem janela Tk.
- `tema.cartao()`: superfície, contorno e cantos padronizados.
- `tema.cabecalho_pagina()`: título, subtítulo e ação principal.
- `tema.botao()`: variantes primária, secundária e de destaque.

As tabelas ttk acompanham a mesma paleta e recebem cabeçalhos e linhas com altura mais confortável. O estado selecionado deve continuar distinguível no modo claro e escuro.

## Navegação desktop

A barra lateral mantém o acesso aos módulos existentes e acrescenta **Visão geral** como ponto de entrada opcional. A tela inicial do sistema continua oferecendo a escolha entre as três grandes áreas; a visão geral fica disponível quando a pessoa precisa mudar de contexto ou localizar uma tarefa.

A página Visão geral reúne:

- Gestão clínica: pacientes e catálogo de exames.
- Acompanhamento nutricional: mapa, gráficos e suplementos.
- Gestão alimentar: almoxarifado, fichas/consumo e acesso ao mobile/copa.
- Fluxo sugerido de trabalho alimentar, do estoque à programação.
- Acesso direto às configurações.

Os atalhos chamam os mesmos métodos de navegação já usados pelo menu, sem criar funções paralelas.

## Almoxarifado desktop

A página inicial oferece três ações frequentes: cadastrar item, consultar TBCA e registrar entrada/saída.

Na aba Itens, o guia resume os campos de cadastro e o vínculo nutricional. Na aba Movimentações, a legenda esclarece:

- Entrada aumenta o saldo.
- Consumo registra a retirada destinada à refeição.
- Perda registra descarte.
- Ajuste corrige o saldo; a orientação da tela pede que o motivo seja descrito em Observação.

Pedido de reposição e recebimento continuam sendo etapas diferentes. O saldo só é atualizado no recebimento.

## Gestão alimentar desktop

A tela principal orienta a sequência:

1. Conferir itens, unidades e estoque.
2. Consultar a TBCA e associar alimentos quando houver correspondência.
3. Cadastrar fichas técnicas.
4. Montar cardápios por data e refeição.
5. Conferir a programação prevista de insumos.
6. Comparar os movimentos observados.

A ficha técnica mantém quatro etapas (identificação, ingredientes, preparo/fotos e revisão). O cardápio mantém seu fluxo guiado. As etapas explicam os campos sem automatizar decisões clínicas ou de produção.

**Distinção obrigatória:** programação representa necessidade prevista; movimentos de retirada e devolução representam registros operacionais. Nenhum dos dois, isoladamente, comprova o consumo efetivo de um alimento.

## Mobile e web por perfil

A faixa de orientação rápida mostra apenas ações que também estão presentes nas abas efetivamente liberadas para o perfil:

| Perfil | Percurso principal |
|---|---|
| Administrador | Painel, menu, estoques, cadastros e orientações |
| Nutricionista | Painel, mapa, refeições e avisos |
| Copa | Menu publicado, mapa do setor, refeições e estoque |
| Estoque da cozinha | Menu, estoque e orientações |
| Almoxarifado | Estoque e orientações |

A faixa é um atalho, não uma nova permissão. Ela não expõe telas de outro perfil, não altera a API e desaparece das ações que não estejam disponíveis na sessão atual.

## Acessibilidade e adaptação

- Áreas de toque e campos devem manter altura confortável em telas pequenas.
- A navegação horizontal do mobile pode rolar sem quebrar os nomes das abas.
- O estado ativo precisa ser distinguível por mais de uma pista visual.
- O conteúdo deve continuar legível em aparência clara e escura.
- Animações decorativas respeitam `prefers-reduced-motion`.
- Textos de ajuda devem ser curtos e próximos da tarefa a que se referem.
- Estados vazios devem orientar o próximo passo; não devem ser apresentados como falha quando a ausência de dados for normal.

## Critérios para as próximas telas

Antes de redesenhar cada módulo, identificar a tarefa mais comum, os estados possíveis, as permissões e os erros de entrada. A tela deve apresentar primeiro a ação principal, depois as alternativas e, por último, detalhes menos frequentes.

Não se deve:

- Remover funções para simplificar a tela.
- Alterar cálculos, referências clínicas ou valores de estoque em uma mudança visual.
- esconder mensagens de erro ou estados de sincronização.
- Reinterpretar dados ausentes como zero, normal ou concluído.
- Exibir dados clínicos em áreas de perfis operacionais de refeição.

## Validação

Mudanças em interface devem passar por:

1. Testes de contrato dos componentes e conteúdos de orientação.
2. Testes de regressão de navegação e fluxos existentes.
3. Suíte completa em Windows e Linux.
4. Compilação e smoke tests Android/mobile.
5. Revisão de modo claro/escuro e de tamanhos de tela antes de liberar a integração.
