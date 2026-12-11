# Etapa 3B3 — Catálogo de exames e regras complementares

**Base:** `main` após PR #253.  
**Escopo:** centralizar os JSON de exames e suas regras complementares, preservando compatibilidade com instalações existentes.

## Movimentações sem alteração de conteúdo
- `exames_internos/` → `data/catalogs/exames/` (71 arquivos JSON)
- `regras_exames_complementares.json` → `data/rules/regras_exames_complementares.json`

## Compatibilidade
- `caminhos_app.caminho_catalogo("exames_internos")` prioriza o novo diretório e mantém fallback legado.
- `caminhos_app.caminho_regra_catalogo()` prioriza a nova localização das regras e mantém fallback legado.
- Interface, interpretação, semente SQLite e setup passam a usar o resolvedor central.
- O SPEC inclui os novos caminhos no pacote Windows.
- Testes cobrem resolução, fallback e leitura da semente no novo diretório.

## Preservação
Os JSON são movimentados pelos mesmos blobs Git; IDs, referências, bandas, nomes e demais conteúdos permanecem byte a byte. Nenhuma recomendação clínica foi reescrita. Não há migração de dados de pacientes nem alteração de esquema do banco.
