# Etapa 3B1 — Referências OMS pediátricas

**Base:** main após a integração da PR #250.
**Escopo:** mover somente os dois arquivos OMS versionados, sem alterar conteúdo clínico ou valores de referência.

## Localização canônica

Os arquivos passam a ficar em `data/references/oms/`:
- `oms_lms_pediatricos.csv`: parâmetros oficiais L, M e S.
- `oms_classificacoes_pediatricas.json`: metadados de cobertura e regras de classificação.

O CSV foi movido como o mesmo blob Git, sem regravação, conversão de delimitador ou normalização numérica. O JSON teve apenas as referências textuais aos caminhos atualizadas. Curvas, faixas etárias, parâmetros, classificações e pontos de corte permanecem inalterados.

## Compatibilidade mobile

O arquivo `mobile/static/oms_lms_pediatricos.csv` continua no mesmo local e com o mesmo nome/URL usado pelo servidor mobile. Ele já era byte a byte idêntico ao CSV original; agora é sincronizado a partir de `data/references/oms/oms_lms_pediatricos.csv` pelo mecanismo SHA-256 de `tools/sync_mobile_assets.py`.

A cópia estática é preservada para o servidor LAN e para os usos offline. Não foram alteradas rotas HTTP nem a interface mobile.

## Empacotamento e testes

O PyInstaller e o ZIP Windows passam a incluir:
- `_internal/data/references/oms/oms_lms_pediatricos.csv`
- `_internal/data/references/oms/oms_classificacoes_pediatricas.json`

O contrato do verificador de ZIP, testes pediátricos, sincronizador, configuração de build e documentação foram atualizados. Um teste adicional valida que `TabelaReferenciaOMS.carregar_padrao` encontra a tabela na nova estrutura.

## Limites

- Nenhum parâmetro LMS, ponto de corte, faixa, rótulo ou fórmula foi alterado.
- O arquivo opcional `oms_imc_idade_lms.csv`, que não existe na árvore atual, não foi criado.
- O arquivo estático OMS do mobile e sua URL foram preservados.
- Não houve alteração de banco de dados, schema, seeds ou regras clínicas.
