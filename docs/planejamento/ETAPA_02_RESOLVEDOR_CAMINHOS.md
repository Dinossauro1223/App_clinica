# Etapa 2 — Resolvedor central de caminhos

**Base:** `main` após PR #248.  
**Escopo:** centralizar somente a localização de código, recursos, instalação e logs.  
**Não altera:** diretório persistente do banco, anexos, backups, sincronização mobile, URLs HTTP, regras clínicas ou estrutura física dos módulos.

## Contrato

O módulo `caminhos_app.py` define:

- `raiz_codigo()`: procura a raiz por marcadores do repositório a partir do próprio arquivo; ignora o CWD.
- `raiz_recursos()` / `caminho_recurso(...)`: recursos somente leitura; no PyInstaller usam `sys._MEIPASS`.
- `raiz_instalacao()` / `caminho_instalacao(...)`: diretório do executável ou raiz do fonte; nunca apontam para `_MEIPASS`.
- `diretorio_logs()`: tenta `logs/` ao lado da instalação e usa `%TEMP%/NutriLab/logs` quando não houver permissão.

O caminho persistente dos dados continua sob responsabilidade exclusiva de `db_service.diretorio_dados()` e `db_service.caminho_banco()`. Essa separação impede que arquivos graváveis sejam colocados por engano dentro de `_internal`.

## Integrações feitas nesta etapa

- `main.py`: mantém `get_base_path()` e `_diretorio_logs()` como wrappers compatíveis.
- `db_service.py`: delega somente a raiz da aplicação à camada comum; a escolha de banco e dados permanece no serviço de banco.
- `tela_boas_vindas.py`: usa a mesma raiz de recursos.
- `condutas_alta.py`: resolve o catálogo pela raiz de recursos quando não recebe uma base explícita.
- `pediatria_oms.py`: resolve o JSON OMS na raiz de recursos.
- `gestao_alimentar_db.py`: usa raízes de recurso e instalação para procurar a TBCA local, preservando a prioridade de caminho explícito e variável de ambiente.

## Testes

`tests/test_caminhos_app.py` cobre execução a partir de outro CWD, caminho de projeto com espaços/acentos, modo fonte, `_MEIPASS`, pasta de instalação, separação entre leitura e instalação, proteção contra travessia de diretórios e fallback de logs.

A movimentação de módulos, assets, catálogos e scripts permanece para etapas posteriores, depois de este contrato passar no CI Windows/Linux e nos builds desktop/mobile.
