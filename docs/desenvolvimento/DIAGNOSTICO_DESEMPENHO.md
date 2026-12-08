# Diagnóstico de desempenho do NutriLab

## Monitoramento opcional

O módulo `perf_monitor.py` coleta métricas agregadas em memória. Por padrão fica desativado.

Para ativar no Windows antes de iniciar o programa:

```bat
set NUTRILAB_PERF_MONITOR=1
python main.py
```

Para desativar, feche o programa ou execute `set NUTRILAB_PERF_MONITOR=0` antes de iniciá-lo novamente.

## Métricas disponíveis nesta etapa

- `sqlite.conectar`: duração da abertura de conexões SQLite através de `db_service.conectar`.
- `ui.worker.<nome>`: duração total do trabalho executado em segundo plano, sem incluir a espera do callback na fila do Tk.
- `mapa_ui.MapaUI.mostrar_mapa`: tempo de construção da tela principal do mapa.
- `mapa_ui.MapaUI._atualizar_painel_alertas`: tempo de atualização dos grupos de alertas.
- `mapa_ui.FormRegistro.__init__`: tempo de abertura/construção do formulário de edição do leito.
- Métodos de recálculo do formulário: metas energética/proteica/hídrica, NRS-2002, avaliação nutricional, suplementos, oferta e evolução automática.

## Cache de imagens clínicas

O módulo image_cache.py mantém um cache LRU de até 32 MiB para imagens RGB locais usadas repetidamente no desktop. A chave considera caminho, data de modificação e tamanho do arquivo; alterações nas imagens substituídas invalidam a entrada anterior. Cada chamada devolve uma cópia independente, para que redimensionamentos e desenhos não modifiquem a imagem armazenada. Arquivos maiores que o limite não são retidos. O cache é aplicado às escalas clínicas abertas pelo formulário de leito e às ilustrações de antropometria reutilizadas pelo módulo de ilustrações.

O módulo também oferece `medir(nome)` para instrumentar blocos adicionais e `snapshot()` para consultar os agregados durante uma sessão. As funções de consulta `mapa_db.listar_leitos`, `mapa_db.obter_registro` e `mapa_db.mapa_do_dia` também são medidas. Cada agregado contém quantidade, erros, duração total, média e máximo.

## Privacidade e impacto

O monitor não registra SQL, parâmetros, caminhos, nomes de pacientes, dados clínicos, resultados de operações ou credenciais. Mantém no máximo 128 rótulos técnicos e não grava arquivos. Com a variável desativada, não acumula métricas nem executa sincronização de dados.

## Limites

Esta primeira etapa cria a instrumentação básica; ela não substitui uma medição de ponta a ponta das telas nem representa, por si só, uma otimização de velocidade. Os próximos gargalos devem ser identificados com dados sintéticos e medições reproduzíveis antes de alterar renderização, consultas, cache ou concorrência.


## Índices de consulta do Mapa

O schema do Mapa passa a criar dois índices compostos, de forma idempotente e aditiva:

- `ix_mapa_reg_data_id`: ordenação/consulta cronológica dos registros do mapa.
- `ix_mapa_reg_leito_data`: busca do último registro de um leito e consulta por data/leito.

A criação ocorre junto à inicialização existente com `CREATE INDEX IF NOT EXISTS`; não remove índices antigos, não altera registros e não exige migração destrutiva. O teste de banco confere o plano de consulta com `EXPLAIN QUERY PLAN` para a busca do último registro por leito.


## Atualização incremental da tabela do Mapa

A rotina de atualização do mapa agora compara os IDs de leitos já presentes com os registros obtidos no refresh. Ela atualiza valores e tags das linhas existentes, insere somente leitos novos, remove apenas os que deixaram de pertencer à visualização e reposiciona itens apenas quando a ordem mudou. A seleção atual é mantida enquanto o leito continuar ocupado e visível. Isso reduz a reconstrução de itens do Tk em navegações de data/refresh e evita perder a seleção durante atualizações.

## Consulta do estado atual por leito

`mapa_db.mapa_do_dia` agora classifica os registros no SQLite com funções de janela e retorna somente o registro mais recente de cada leito para a data solicitada. A consulta preserva o desempate por `data` e `id_registro`, o corte por alta e a regra atual dos leitos desativados. Somente depois desse filtro o programa carrega suplementos e evolução nutricional, em vez de carregar dados associados de todo o histórico. O histórico persistido permanece intacto.


## Almoxarifado e Gestão Alimentar

- A página inicial do Almoxarifado deixou de chamar duas vezes a montagem da página selecionada.
- A inicialização do schema/catálogo TBCA no módulo do Almoxarifado é feita uma vez por instância da interface; nomes de códigos TBCA consultados ficam em cache em memória e o cache é invalidado depois de uma importação/atualização.
- A lista de itens do Almoxarifado é atualizada incrementalmente durante a pesquisa e a aplicação de filtros: itens existentes são atualizados, itens novos são inseridos e somente os removidos pelo filtro são excluídos. A seleção válida é preservada.
- A medição inclui funções de listagem/consulta da TBCA, produtos do almoxarifado, fichas técnicas, preparações do dia, movimentos de cozinha e resumo de consumo, além dos carregamentos das respectivas telas.
- O schema do Almoxarifado acrescenta índices idempotentes para somar saldo por item e para ordenar movimentos por data/hora, com ou sem filtro por item. Os índices são criados com `IF NOT EXISTS`, sem migração destrutiva nem alteração dos movimentos históricos.


## Consulta resumida da TBCA para tabelas de resultados

As listas de pesquisa da TBCA agora usam `buscar_alimentos_tbca_resumo`, que consulta somente código, nome e os quatro nutrientes exibidos na tabela. Ela não lê nem decodifica o JSON dos nutrientes adicionais. A consulta completa `listar_alimentos` continua sendo usada na abertura da composição nutricional, preservando todos os nutrientes fixos e adicionais quando o usuário solicita os detalhes. Um índice auxiliar com collation `NOCASE` apoia buscas por prefixo sem remover o índice anterior.


## Pesquisa TBCA e listas extensas

As telas TBCA do Almoxarifado e da Gestão Alimentar usam uma consulta resumida para as colunas da lista; a composição completa continua sob demanda. A digitação na busca da Gestão Alimentar é agrupada por um debounce cancelável de 180 ms; Enter e o botão de pesquisa continuam executando a busca diretamente. Quando o widget foi destruído, o callback adiado é descartado.


## Inicialização sob demanda da Gestão Alimentar

A tela principal da Gestão Alimentar cria os sete contêineres de abas, mas monta o conteúdo e consulta os dados de cada aba apenas na primeira abertura. A aba inicial Almoxarifado continua sendo montada na abertura do módulo; fichas, cardápios, programação, TBCA, consumo e refeições servidas são adiados até serem acessados. Os atalhos do passo a passo também chamam o mesmo carregador. A sincronização do catálogo continua automática em segundo plano; quando a aba de produtos ainda não foi aberta, os dados sincronizados são carregados ao abrir essa aba.


## Cache de checksum dos catálogos TBCA

O SHA-256 dos arquivos de catálogo nativo e Excel é reutilizado em memória enquanto caminho, dispositivo/inode, tamanho e data de modificação permanecerem iguais. Ao detectar uma nova assinatura, o checksum é recalculado e a importação verifica novamente os metadados persistidos no banco. O cache é limitado a 32 arquivos e só armazena caminho/assinatura/hash; não retém os dados da planilha nem altera o arquivo de origem.


## Medição de inicialização

O monitor também separa agora a duração da inicialização do schema/catálogo da Gestão Alimentar e do Almoxarifado, a abertura da tela principal de cada módulo e a montagem de cada aba sob demanda. Assim, o diagnóstico consegue distinguir o custo de preparar o banco do custo de construir a interface e carregar as listas.


## Atualização incremental da lista TBCA na Gestão Alimentar

A Treeview dos resultados da TBCA usa o código do alimento como ID estável. Ao refinar a pesquisa, o programa atualiza os resultados que continuam presentes, insere somente os códigos novos e remove apenas os que saíram do filtro; a reordenação ocorre apenas quando necessário. A seleção simultânea de todos os resultados de uma busca permanece igual ao comportamento anterior.


## Controle de concorrência das tarefas da interface

`ui_workers.py` mantém um pool de até 3 trabalhadores daemon, compartilhado pela aplicação. As tarefas são executadas em fila FIFO; o Tk recebe os callbacks pelo `after()` como antes. Isso limita o número de threads simultâneas em operações de rede/SQLite e reduz a criação repetida de threads durante uma sessão. O objeto retornado mantém `join()` e `is_alive()` para compatibilidade com os chamadores atuais. O monitor opcional registra separadamente tempo em fila e tempo de execução, sem armazenar dados clínicos. A fila permanece em memória e não altera a persistência nem o protocolo de sincronização.
