# Intercâmbio XLSX NutriLab — contrato v1

## Objetivo

Permitir que um XLSX exportado pelo NutriLab seja validado e importado em outra
instalação, com escolha explícita da data, setores, leitos, categorias,
pacientes e suplementos de destino. IDs autoincrementais da instalação de
origem nunca são reutilizados como IDs locais.

## Conteúdo do arquivo

O contrato técnico atual usa a versão 2. Os JSONs de leito e registro são
divididos em fragmentos de até 32.000 caracteres por célula, distribuídos em
linhas técnicas sequenciais com índice e contagem. O leitor recompõe e valida
os fragmentos antes de gerar a prévia. Arquivos da versão 1, que armazenavam
cada JSON em uma única célula, continuam aceitos para importação.

A planilha mantém a aba principal legível e adiciona a aba técnica
`_NutriLab_Intercambio`, marcada como `veryHidden`, com:

- identificação do contrato `nutrilab.mapa.interchange` e versão do esquema;
- data de origem, instante da exportação e contagem de registros;
- IDs de origem de setor, leito e registro, usados somente como referências;
- JSON integral dos leitos e registros exportados.

A propriedade `veryHidden` evita edição acidental, mas não oferece criptografia
nem controle de acesso. O XLSX contém dados clínicos e deve ser protegido como
qualquer outro arquivo de prontuário.

## Validação e prévia

1. A leitura aceita somente `.xlsx` e valida integridade CRC de todos os componentes ZIP, duplicidades de nomes,
   componentes criptografados, estrutura OOXML mínima, macros, vínculos
   externos, tamanho e versão do contrato.
2. O manifesto exige data ISO estrita, contagem inteira dentro do limite e
   semântica explícita de IDs somente de origem. Cada linha precisa corresponder
   à data do manifesto e os IDs de setor, leito e registro precisam coincidir
   com os respectivos objetos JSON; divergências são rejeitadas antes da prévia.
2. A prévia não grava no banco (`writes_performed=0`). Exige data de destino
   válida e mapeamento explícito de setores, leitos e categorias/módulos.
3. O leito escolhido precisa pertencer ao setor de destino selecionado.
4. A interface apresenta pendências e permite resolver os vínculos de
   pacientes e suplementos antes de habilitar a gravação.
5. Pacientes devem ser associados explicitamente a um paciente local ou
   marcados para criação. Não existe associação automática somente pelo nome.
6. Cada suplemento deve ser vinculado ao catálogo local ou preservado como
   snapshot sem vínculo local. Refeições e preparações são preservadas.

## Gravação transacional

A ação de confirmação:

1. exige identificação do operador e confirmação explícita;
2. inicia transação SQLite com `BEGIN IMMEDIATE`;
3. valida novamente a prévia, a data única do lote, os destinos e os vínculos;
4. aborta o lote se houver destino repetido no próprio arquivo ou registro
   existente na mesma combinação data/leito;
5. cria backup consistente do banco com a API de backup do SQLite;
6. grava pacientes novos, registros, snapshots de suplementos e evolução
   nutricional na mesma transação;
7. verifica violações de chave estrangeira associadas às linhas criadas pelo
   lote; inconsistências legadas não relacionadas não bloqueiam a importação;
8. grava fingerprint idempotente, operador, data/hora, backup e resumo na
   tabela `Mapa_Importacoes_XLSX`;
9. confirma tudo em um único `commit`. Qualquer erro provoca `rollback`.

A política atual para conflito é abortar o lote inteiro. Não há sobrescrita de
registros existentes. O backup é mantido mesmo se a transação for revertida,
para permitir investigação.

## Auditoria e proteção de dados

A auditoria registra fingerprint, origem/setor, data de destino, operador,
instante da importação, caminho do backup e resumo. O fingerprint inclui o
conteúdo importável e as decisões de mapeamento, impedindo reexecução idêntica
com decisões alteradas. O caminho do backup é uma referência local do servidor;
não deve ser compartilhado fora do ambiente autorizado.

O arquivo XLSX e os backups contêm informações clínicas. Devem permanecer no
servidor do próprio hospital ou em armazenamento autorizado pela instituição,
com permissões de acesso, cópias de segurança e política de retenção adequadas.
A aba oculta não substitui esses controles.

## Interface

No mapa desktop, o botão **Importar XLSX** abre a seleção do arquivo e a
prévia. Depois de resolvidas as pendências, a interface solicita as decisões
de paciente e suplemento, identifica o operador e pede confirmação antes da
gravação. Após sucesso, o mapa é recarregado para a data importada e o resumo
apresenta a quantidade de registros e o caminho do backup.

Se a atualização visual do mapa falhar depois do commit, a interface informa
que a importação foi concluída e que somente a atualização da tela falhou; não
indica incorretamente que os dados foram revertidos.

## Limites conhecidos da versão

- O contrato técnico é específico para arquivos exportados pelo NutriLab na
  versão reconhecida; planilhas antigas ou editadas manualmente não recebem
  inferências automáticas.
- Conflitos data/leito são sempre abortados; não existe modo de sobrescrita.
- A integridade referencial é verificada para as linhas recém-importadas. A
  importação não tenta corrigir inconsistências preexistentes no banco.
- O backup e a auditoria são locais ao servidor que executa a importação.


### Proteção durante a validação do contêiner ZIP

Os limites de tamanho descompactado, razão de compactação e quantidade de componentes são verificados usando o diretório central ZIP antes da leitura integral dos componentes para conferência CRC. Isso impede que a própria verificação de integridade descompacte conteúdo acima dos limites definidos. O pacote aceita no máximo 20.000 componentes ZIP.
