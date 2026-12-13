# ADR-0008 — Catálogo de características nutricionais e classificação renal no PEP

- **Estado:** proposta implementada em branch, aguardando CI e homologação clínica.
- **Data:** 13/12/2026
- **Escopo:** Mapa Nutricional, evolução nutricional (PEP), acervo bibliográfico e exportações.

## Contexto

As marcações DM, HAS, LAX, CON e DRC eram definidas em uma lista fixa. Não havia cadastro editável de legendas, faixas etárias, valores de referência opcionais nem referências associadas a cada faixa. A avaliação renal já existia no PEP, mas era exibida independentemente da marcação DRC e repetia a pergunta “DRC confirmada?” mesmo quando o Mapa já registrava a condição.

Também era necessário diferenciar infecção do trato urinário de características dietéticas, sem inventar valores nutricionais específicos que as diretrizes não estabelecem.

## Decisão

1. Criar o catálogo persistente \`Mapa_Caracteristicas_Nutricionais\` e a tabela \`Mapa_Caracteristicas_Faixas\`. Cada característica guarda código, sigla, nome, legenda geral, vínculo legado opcional, ordem e estado ativo. Cada faixa armazena idade mínima/máxima, citação curta, legenda, referência ABNT, URL e pares min/máx/unidade opcionais para energia, proteína, carboidratos e fibras.
2. Manter DM, HAS, LAX, CON e DRC ligados às colunas existentes. Adicionar ITU em coluna própria. Características futuras usam \`caracteristicas_json\`. As migrações são aditivas; o seed usa inserções idempotentes e não substitui alterações realizadas pelo profissional.
3. Em Configurações clínicas, oferecer operação “Adicionar característica” ou “Editar característica”, seleção da característica existente e formulário com faixas etárias múltiplas. Código e sigla de características ligadas a colunas legadas não podem ser alterados; características personalizadas podem ser renomeadas.
4. O Mapa apresenta as características ativas e mantém as selecionadas em registros. A resolução de faixa usa idade em anos mais meses complementares. Sem faixa para a idade informada, a evolução exibe uma mensagem de lacuna, em vez de escolher a faixa mais próxima.
5. A evolução e o PEP exibem valores e legendas como apoio à avaliação. O catálogo não escreve nas metas do paciente nem transforma recomendações qualitativas em metas numéricas. Campos sem sustentação documental permanecem vazios.
6. Se DM e DRC estiverem selecionadas simultaneamente, a faixa proteica geral de DM é ocultada, direcionando a revisão para a classificação renal.
7. O PEP só cria a seção KDIGO/KDOQI quando DRC está marcada no Mapa. A seção fica depois das características nutricionais e antes da etapa de observações. O campo duplicado “DRC confirmada?” é removido; os dados já registrados são mantidos no objeto \`avaliacao_renal\`.
8. A classificação renal parte da DRC já marcada no Mapa e pergunta apenas se existe LRA associada; reúne estágio G, TFGe, albuminúria, modalidade dialítica, frequência, duração, início, estabilidade metabólica, catabolismo, risco de desnutrição, fragilidade/sarcopenia e exames de apoio. A evolução apresenta os dados em um bloco renal único.
9. O acervo bibliográfico reúne as referências cadastradas por faixa etária. A exportação inclui a coluna ITU e características personalizadas no campo de características adicionais; os gráficos agrupam ITU com condições clínicas e mantêm LAX/CON como características dietéticas.

## Regras clínicas do seed inicial

- **DM1:** a referência SBD consultada é aplicada à população de DM1; a referência de fibra é 14 g/1.000 kcal/dia. Não preencher uma meta universal de kcal/kg ou proteína/kg.
- **DM2 adulto:** a faixa de proteína de 1,0–1,5 g/kg/dia só aparece como referência para função renal preservada. Carboidratos e energia permanecem individualizados.
- **HAS:** exibir padrão DASH e sódio abaixo de 2 g/dia (menos de 5 g de sal/dia); potássio não é ampliado automaticamente na presença de DRC ou hipercalemia.
- **DRC:** não publicar uma meta proteica por idade sem classificar o contexto. O PEP distingue estágio e modalidade; 0,8 g/kg/dia só se aplica à referência KDIGO para adultos G3–G5 estáveis em tratamento conservador, não em diálise, LRA ou instabilidade metabólica. Crianças não devem ter proteína restringida e precisam de aporte que acompanhe o crescimento.
- **ITU:** não existe meta universal de kcal, proteína, carboidratos ou fibras específica para ITU. A orientação da EAU sobre maior ingestão hídrica é limitada à prevenção de recorrência em mulheres pré-menopáusicas com baixa ingestão hídrica basal; não é tratamento da infecção aguda. A ESPEN é usada apenas como referência geral de nutrição hospitalar, não como diretriz específica de ITU.

## Consequências

- As telas e exportações mantêm compatibilidade com registros antigos.
- O catálogo pode crescer sem novas colunas para cada característica personalizada; siglas personalizadas são preservadas em JSON e entram na evolução e exportação.
- Mudanças nas faixas não modificam registros anteriores, metas já prescritas ou documentos fechados.
- A edição de referências e legendas exige atualização da documentação e revisão clínica.
- A equipe precisa validar a adequação local das recomendações e a classificação renal antes de uso assistencial.

## Verificação

Os testes da branch cobrem seed idempotente, faixas e limites de idade, lacunas, edição, conflito de faixas, combinação DM+DRC, ITU, referências, exportação e posição/condicionalidade do bloco renal. CI Windows/Linux e builds desktop/Android ainda precisam concluir antes de merge.


### Aditivo — recorte de idade para orientação geriátrica no DM

A orientação de 30 kcal/kg/dia e proteína ≥1 g/kg/dia exibida a partir de 65 anos vem da ESPEN para geriatria em geral, não de um estudo/guia específico do diabetes. A SBD define a população idosa brasileira a partir de 60 anos e ressalta a heterogeneidade funcional, fragilidade e sarcopenia, sem estabelecer nesta página uma meta universal de kcal/kg ou proteína/kg. Por isso:
- 60–64 anos: legenda SBD, sem números universais.
- 65 anos ou mais: valores-guia ESPEN, individualizados conforme estado nutricional, atividade, doença e tolerância.
- DM+DRC: ocultar a referência proteica geral geriátrica e usar a avaliação renal específica após classificação, sem aplicar automaticamente 1 g/kg/dia.
