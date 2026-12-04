# Catálogo TBCA nativo no NutriLab

A Gestão Alimentar já possui a tabela SQLite `GA_TBCA_Alimentos`. Esta atualização faz
com que o aplicativo a abasteça automaticamente quando encontrar o arquivo local
`dados/tbca_2024.csv.gz`; não é mais necessário selecionar/importar a planilha no uso
normal.

## Instalação do arquivo de dados

O arquivo completo não é versionado neste repositório público. A TBCA estabelece
condições próprias de uso e restrições à reprodução/redistribuição. Mantenha o arquivo
em ambiente local e use-o apenas quando houver autorização/licença aplicável.

Para instalar uma cópia autorizada:

1. Converta a aba `TBCA (2024)` para CSV UTF-8 com os cabeçalhos normalizados
   `id_tbca,tipo,npu,fc_referencia,fc_menucontrol,medida_caseira,per_capita,alimento`
   seguidos dos campos de nutrientes usados em `gestao_alimentar_db.NUTRIENTES`.
2. Comprima o CSV com gzip e salve como `dados/tbca_2024.csv.gz`.
3. Gere o banco-modelo ou abra a Gestão Alimentar. O NutriLab cria a tabela e importa
   os IDs ausentes automaticamente. O PyInstaller inclui o arquivo no diretório interno
   do executável quando ele está presente durante a compilação.
4. Em instalações existentes, a próxima abertura da Gestão Alimentar ou do módulo que
   inicializa o espelho alimentar faz o mesmo carregamento sem apagar fichas técnicas.

O caminho pode ser sobrescrito para teste/instalação especial pela variável de ambiente
`NUTRILAB_TBCA_PATH`.

## Comportamento de atualização

- O checksum evita reler o arquivo a cada abertura.
- A importação é transacional: um CSV inválido não deixa metade dos registros gravados.
- A carga nativa usa `INSERT OR IGNORE`: não sobrescreve registros existentes, fichas ou
  vínculos. Um arquivo mais novo acrescenta IDs que ainda não existem.
- A importação manual do Excel permanece disponível na aba Base TBCA para atualização
  deliberada dos registros já cadastrados.
- O banco-modelo continua sem pacientes, consultas, internações ou históricos fictícios.

## Origem e cautela

O catálogo deve manter a identificação da fonte TBCA (2024). Confira as condições atuais
de uso e atribuição diretamente na fonte oficial antes de distribuir qualquer versão do
programa que contenha os dados. Esta documentação não concede autorização para
redistribuição da base.


## Instalação automática a partir da planilha Excel local

Também é possível manter a planilha original autorizada em `dados/TBCA 2024.xlsx`
(ou `dados/tbca_2024.xlsx`). Na ausência do CSV nativo, a inicialização importa
automaticamente a aba `TBCA (2024)` para o banco local. O checksum evita reimportar
a mesma versão a cada abertura e detecta alterações posteriores. Como alternativa,
configure `NUTRILAB_TBCA_XLSX` com o caminho completo da planilha. A planilha permanece
fora do controle de versão; a instalação/distribuição deve respeitar as condições de uso
da TBCA.
