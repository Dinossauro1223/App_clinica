# Etapa 3B1 — Referências oficiais OMS

**Base:** `main` após a PR #250 (`642e0ae1382f3800edb9bc938d5f04016cd68cb8`).  
**Escopo:** mover apenas os dois arquivos versionados de referência pediátrica OMS para `data/references/oms/`.

## Arquivos movidos sem alterar bytes

- `dados/oms_lms_pediatricos.csv` → `data/references/oms/oms_lms_pediatricos.csv`
- `dados/oms_classificacoes_pediatricas.json` → `data/references/oms/oms_classificacoes_pediatricas.json`

O CSV continua sendo a tabela de parâmetros L/M/S; o JSON continua contendo metadados, limites e pontos de corte. A movimentação não altera dados, fórmulas, faixas, sexo, idade, interpolação ou classificação clínica.

## Compatibilidade preservada

- `pediatria_oms.py` prioriza `data/references/oms/` e mantém leitura de `dados/` como fallback para instalações antigas.
- `mobile/static/oms_lms_pediatricos.csv` continua existindo para a API mobile. A origem canônica passa a ser o CSV em `data/references/oms/`; o sincronizador acrescenta esse sétimo par e valida/copia por SHA-256.
- A referência opcional `dados/oms_imc_idade_lms.csv` não existe na árvore versionada. Ela não foi criada, movida nem promovida a requisito; seu carregador opcional permanece inalterado.
- Banco persistente, dados de pacientes, anexos, backups, planilha TBCA local e diretório gravável não são tocados.

## Contratos atualizados

O PyInstaller, a verificação do ZIP Windows, os workflows, os testes OMS e a documentação apontam para o novo caminho. A compilação Android continua usando a cópia estática servida pelo servidor, sem mudar rotas ou nomes de arquivos mobile.
