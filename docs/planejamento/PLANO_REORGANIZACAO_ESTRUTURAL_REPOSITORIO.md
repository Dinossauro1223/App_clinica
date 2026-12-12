# Plano de reorganização estrutural do repositório NutriLab

**Tipo desta branch:** planejamento, sem movimentação de arquivos ou alteração de código de produção.  
**Branch:** `docs/plano-organizacao-repositorio`  
**Base prevista:** `main` no momento da criação desta branch.  
**Objetivo:** preparar a limpeza e otimização estrutural a ser executada em etapas, sem quebrar inicialização, imports, banco de dados, servidor mobile, atualização automática ou builds.

---

## 1. Escopo desta etapa

Esta branch deve conter somente este documento. Não serão movidos arquivos, renomeados módulos, alterados imports ou modificados workflows agora. O documento servirá como roteiro para a semana dedicada à reorganização.

A árvore atual contém aproximadamente 640 arquivos. A raiz mistura módulos Python, imagens, scripts de instalação, catálogos clínicos, configurações de empacotamento e documentação. Há também caminhos explícitos em vários lugares: por exemplo, o inicializador procura `app_clinica.spec`, o PyInstaller inclui arquivos de `assets/`, `dados/` e `mobile/`, e a atualização automática reconhece a pasta `Executavel do programa`.

A execução será incremental. Cada grupo de movimentações terá seu próprio conjunto de testes e só será integrado quando os caminhos novos estiverem funcionando. Não será feita uma movimentação massiva de centenas de arquivos em um único commit.

## 2. Estrutura de pastas de destino

Esta é a estrutura-alvo proposta. Ela separa código-fonte, aplicações, recursos visuais, dados de referência, configuração de empacotamento e artefatos gerados.

```text
App_clinica/
├── .claude/                         # Agentes e instruções do ambiente de desenvolvimento
├── .github/
│   └── workflows/                   # CI, builds e publicação
│
├── apps/
│   └── desktop/
│       ├── main.py                  # Entrada principal do desktop
│       └── version.json             # Metadados/versão do desktop
│
├── src/
│   └── nutrilab/
│       ├── __init__.py
│       ├── almoxarifado/             # Estoque, reposição e custos
│       ├── ambulatorial/             # Fluxos ambulatoriais
│       ├── clinical/
│       │   ├── avaliacao/            # Avaliação, cálculos, NRS e antropometria
│       │   ├── monitoramento/        # Enteral, glicemia e pressão arterial
│       │   └── prontuario/           # PEP e evolução
│       ├── condutas/                 # Condutas internas e de alta
│       ├── database/                 # Serviço, esquema, migrações e setup
│       ├── dietetica/                # Gestão alimentar e refeições
│       ├── mapa/                     # Mapa nutricional e exportações
│       ├── mobile_integration/       # Integração desktop/servidor mobile
│       ├── ui/                       # Componentes e infraestrutura visual
│       └── shared/                   # Backup, mídias, atualização e utilitários comuns
│
├── mobile/
│   ├── __init__.py
│   ├── servidor.py                   # Servidor HTTP/API local
│   ├── ip_lan.py
│   ├── static/                       # HTML, JS, CSS e arquivos servidos ao navegador
│   │   └── orientacoes/              # Cópias sincronizadas das imagens de orientação
│   └── android/
│       ├── app/                      # Manifest, Java e recursos nativos Android
│       └── version.properties
│
├── assets/
│   ├── branding/
│   │   └── identidade/               # Identidade visual e componentes SVG
│   ├── images/
│   │   ├── escalas_visita/           # Escalas clínicas visuais
│   │   ├── diluicao_enteral/         # Três imagens-fonte da orientação
│   │   └── tela_inicial/             # Imagens estáticas da tela de abertura
│   └── illustrations/                # Ilustrações gerais não pertencentes à marca
│
├── data/
│   ├── references/
│   │   └── oms/                      # Dados e classificações oficiais da OMS
│   ├── catalogs/
│   │   ├── condutas_alta/
│   │   ├── condutas_internas/
│   │   ├── exames/
│   │   ├── prescricoes/
│   │   └── sintomas/
│   └── rules/                        # Regras e configurações clínicas em JSON
│
├── examples/
│   └── visitas/                      # Mapa e dados demonstrativos sem dados reais
│
├── packaging/
│   ├── desktop/
│   │   ├── app_clinica.spec
│   │   └── hooks/
│   │       └── runtime_update_check.py
│   └── mobile/                       # Configuração e contratos de empacotamento Android
│
├── scripts/
│   ├── windows/                      # Inicialização, atualização e manutenção Windows
│   ├── mobile/                       # Inicialização do servidor mobile
│   ├── build/
│   │   ├── desktop/
│   │   └── mobile/
│   └── repository/                   # Automação de operações do repositório
│
├── build/                            # Exclusivamente artefatos gerados; ignorada pelo Git
│   ├── desktop/
│   │   ├── work/                     # Diretório temporário do PyInstaller
│   │   ├── dist/                     # Saída intermediária do PyInstaller
│   │   └── modelo_banco/             # Banco-modelo limpo gerado para empacotamento
│   ├── mobile/
│   │   └── apk/                      # APK gerado
│   └── release/                      # ZIPs, APKs e manifestos de distribuição
│
├── docs/                             # Documentação funcional e técnica, já categorizada
├── tests/                            # Testes automatizados e contratos
├── tools/
│   ├── build/
│   ├── diagnostics/
│   ├── quality/
│   └── data/
│
├── logs/                             # Logs locais; conteúdo de execução não versionado
├── .gitignore
├── AGENTS.md
├── CLAUDE.md
├── README.md
├── ROADMAP.md
├── requirements.txt
├── requirements-build.txt
└── requirements.lock.txt
```

### Regras da estrutura

- `src/nutrilab/` será o pacote Python principal. Os módulos serão agrupados por domínio, não por tipo de arquivo isolado.
- `apps/desktop/` conterá o ponto de entrada da aplicação desktop e seus metadados. O código reutilizável ficará no pacote `src/nutrilab/`.
- `mobile/` continuará sendo o subsistema web/mobile executado pelo servidor. O conteúdo de `mobile/static/` continuará no caminho de serviço estático para evitar alterações desnecessárias nas URLs.
- `assets/` será a fonte canônica dos recursos visuais compartilhados. Arquivos que precisem existir dentro de `mobile/static/` por exigência do servidor serão cópias sincronizadas e verificadas, não versões editadas manualmente em paralelo.
- `data/` conterá catálogos e referências versionados. Banco de dados real, arquivos de pacientes, credenciais, backups e dados locais nunca serão transferidos para essa pasta nem versionados.
- `packaging/` guardará configurações necessárias para construir os aplicativos. `build/` será reservado às saídas descartáveis geradas pela compilação.
- Os arquivos `README.md`, `AGENTS.md`, `CLAUDE.md`, `ROADMAP.md`, `.gitignore`, os arquivos de dependências e as pastas `.github/` e `.claude/` permanecerão na raiz.

## 3. Inventário de arquivos que serão movidos

### 3.1 Código Python da raiz para `src/nutrilab/`

Os nomes abaixo correspondem aos módulos encontrados na raiz atual. A distribuição proposta é:

| Pasta de destino | Arquivos |
|---|---|
| `src/nutrilab/almoxarifado/` | `almox_db.py`, `almox_reposicao.py`, `almox_ui.py` |
| `src/nutrilab/ambulatorial/` | `ambulatorial.py`, `ambulatorial_ui.py` |
| `src/nutrilab/clinical/avaliacao/` | `avaliacao_nutri.py`, `evolucao_nutricional.py`, `nrs2002.py`, `nutri_calculos.py`, `pediatria_oms.py`, `interpretacao_exames.py`, `pacientes_integridade.py`, `progressao_nutricional.py`, `suplementos_calculos.py` |
| `src/nutrilab/clinical/monitoramento/` | `monitoramento_enteral.py`, `monitoramento_glicemico.py`, `monitoramento_pressao.py` |
| `src/nutrilab/clinical/prontuario/` | `pep_db.py`, `pep_evolucao_db.py`, `pep_evolucao_ui.py` |
| `src/nutrilab/condutas/` | `condutas_alta.py`, `condutas_alta_export.py`, `condutas_alta_ui.py` |
| `src/nutrilab/database/` | `db_esquema_legado.py`, `db_migracoes.py`, `db_service.py`, `setup_db.py` |
| `src/nutrilab/dietetica/` | `gestao_alimentar_db.py`, `gestao_alimentar_ui.py`, `refeicoes_db.py` |
| `src/nutrilab/mapa/` | `mapa_db.py`, `mapa_export.py`, `mapa_graficos.py`, `mapa_ui.py` |
| `src/nutrilab/mobile_integration/` | `integracao_mobile.py`, `mobile_server_health.py`, `mobile_ui.py` |
| `src/nutrilab/ui/` | `atalhos_edicao.py`, `configuracoes_ui.py`, `graficos_layout.py`, `graficos_nativos.py`, `graficos_pintor.py`, `graficos_ui.py`, `ilustracoes.py`, `navegacao_ui.py`, `nrs_ui.py`, `referencias_ui.py`, `tela_boas_vindas.py`, `tema.py`, `ui_motion.py`, `ui_scroll.py`, `ui_workers.py` |
| `src/nutrilab/shared/` | `atualizador.py`, `backup_manager.py`, `midias_usuario.py` |

**Pontos que serão tratados com cuidado:**

- `main.py` será movido para `apps/desktop/main.py`. Um `main.py` pequeno na raiz será mantido temporariamente como ponto de compatibilidade, encaminhando a execução para a nova entrada.
- `base_testes.py` será movido para `tests/support/base_testes.py`, depois de atualizar os imports dos testes que o utilizam.
- `runtime_update_check.py` será movido para `packaging/desktop/hooks/runtime_update_check.py`. O caminho do hook será atualizado no arquivo spec.
- Os módulos serão transformados em pacotes com `__init__.py` quando necessário. Os imports serão convertidos para referências explícitas como `from nutrilab.mapa...`, evitando imports dependentes da posição ou do diretório de execução.
- Não será criado um pacote separado para cada arquivo. A divisão acima é por responsabilidade funcional e poderá ser ajustada se a análise de dependências demonstrar acoplamento que torne uma fronteira inadequada.

### 3.2 Recursos visuais

| Origem atual | Destino proposto |
|---|---|
| `assets/identidade/` e todo o seu conteúdo | `assets/branding/identidade/` |
| `assets/escalas_visita/` e seus arquivos | `assets/images/escalas_visita/` |
| `Etapa 3 misturar.png` | `assets/images/diluicao_enteral/03-misturar.png` |
| `etapa 1 adicionar água.png` | `assets/images/diluicao_enteral/01-medir-agua.png` |
| `etapa 2 adicionar suplemento.png` | `assets/images/diluicao_enteral/02-adicionar-suplemento.png` |
| `welcome_nutrilab.png` | `assets/images/tela_inicial/welcome_nutrilab.png` |

Os três arquivos de orientação já disponíveis em `mobile/static/orientacoes/` serão mantidos nesse caminho durante a transição, pois são servidos pelo site mobile e embutidos no APK. Será criado um processo único de sincronização a partir das imagens canônicas de `assets/images/diluicao_enteral/`. Um teste comparará conteúdo ou hash para impedir que a imagem desktop/web e a imagem mobile fiquem divergentes.

As escalas que hoje aparecem em `mobile/static/` também serão comparadas com as escalas de `assets/images/escalas_visita/`. Quando forem cópias do mesmo recurso, serão sincronizadas pelo mesmo mecanismo; suas URLs atuais serão mantidas até que o servidor e o cliente tenham sido atualizados e validados.

Os arquivos SVG dentro da identidade visual permanecerão juntos em `assets/branding/identidade/`, inclusive os componentes. Não serão excluídos SVGs antigos apenas por parecerem não utilizados: primeiro será feita uma busca de referências no código, no HTML e nos fluxos de geração.

### 3.3 Catálogos, regras e referências

| Origem atual | Destino proposto |
|---|---|
| `dados/oms_classificacoes_pediatricas.json` | `data/references/oms/oms_classificacoes_pediatricas.json` |
| `dados/oms_lms_pediatricos.csv` | `data/references/oms/oms_lms_pediatricos.csv` |
| Toda a pasta `condutas_alta/` | `data/catalogs/condutas_alta/` |
| Toda a pasta `condutas_internas/` | `data/catalogs/condutas_internas/` |
| Toda a pasta `exames_internos/` | `data/catalogs/exames/` |
| Toda a pasta `prescricoes_internas/` | `data/catalogs/prescricoes/` |
| Toda a pasta `sintomas_internos/` | `data/catalogs/sintomas/` |
| `regras_exames_complementares.json` | `data/rules/regras_exames_complementares.json` |

Os arquivos de cada catálogo serão movidos integralmente, preservando seus nomes e conteúdo na primeira etapa. A padronização de nomes, estrutura JSON ou conteúdo clínico será uma tarefa separada, para que a reorganização não altere a interpretação dos dados.

### 3.4 Exemplos e metadados

- Toda a pasta `exemplo_visitas/` será movida para `examples/visitas/`, incluindo `LEIA-ME.txt`, `importar_exemplo.py` e `leitos_demonstracao.json`.
- `desktop/version.json` será movido para `apps/desktop/version.json`.
- O diretório gerado `modelo_banco/` deverá ser produzido em `build/desktop/modelo_banco/`. Ele não é fonte clínica nem banco de pacientes e não deve ser tratado como dado versionado.
- `logs/` permanecerá na raiz durante a primeira reorganização. O caminho de gravação será centralizado posteriormente, sem misturar logs de execução com arquivos-fonte.

### 3.5 Empacotamento e scripts

| Origem atual | Destino proposto |
|---|---|
| `app_clinica.spec` | `packaging/desktop/app_clinica.spec` |
| `Gerar_e_Abrir_NutriLab.bat` | `scripts/windows/Gerar_e_Abrir_NutriLab.bat` |
| `Atualizar_NutriLab.bat` | `scripts/windows/Atualizar_NutriLab.bat` |
| `Criar_Repositorio_GitHub.bat` | `scripts/repository/Criar_Repositorio_GitHub.bat` |
| `mobile/iniciar_servidor.bat` | `scripts/mobile/iniciar_servidor.bat` |
| `mobile/apk/Gerar_APK.bat` | `scripts/build/mobile/Gerar_APK.bat` |
| `mobile/apk/app/` e todo o seu conteúdo Android | `mobile/android/app/` |
| `mobile/version.properties` | `mobile/android/version.properties` |
| `mobile/apk/.gitignore` | `mobile/android/.gitignore` |
| `mobile/apk/LEIA-ME.txt` | `mobile/android/README.md` |
| `mobile/apk/servir_apk.py` | `tools/mobile/servir_apk.py` |
| `tools/atualizar_nutrilab.ps1` | `scripts/windows/atualizar_nutrilab.ps1` |

A pasta `mobile/apk/` será descontinuada como localização de fontes depois que o novo caminho Android estiver sendo utilizado por todos os scripts e workflows.

Os scripts de entrada que o usuário já conhece serão mantidos na raiz como wrappers pequenos e estáveis: `Gerar_e_Abrir_NutriLab.bat`, `Atualizar_NutriLab.bat` e `Criar_Repositorio_GitHub.bat`. O wrapper apenas chamará o script na pasta nova e repassará argumentos e código de saída. Assim, atalhos existentes não quebrarão imediatamente.

### 3.6 Organização interna de `tools/`

Os utilitários de desenvolvimento permanecerão sob `tools/`, mas serão subdivididos:

| Pasta | Arquivos |
|---|---|
| `tools/build/` | `gerar_banco_modelo.py`, `gerar_identidade_visual.py` |
| `tools/build/mobile/` | `build_apk_ci.py` |
| `tools/quality/` | `auditar_repositorio.py` (wrapper em `tools/`), `verificar_ambiente.py`, `verificar_pacote_windows.py`, `smoke_test_windows_exe.py`, `verificar_interface_tk.py` |
| `tools/diagnostics/` | `diagnostico_banco.py`, `capturar_graficos_tk.py`, `medir_desempenho_graficos.py`, `prever_graficos.py` |
| `tools/data/` | `conferir_equacoes_planilha.py` |

`tools/__init__.py` será mantido. O conferidor de equações ficará em `tools/data/`; `tools/conferir_equacoes_planilha.py` continuará como wrapper de compatibilidade para imports e chamadas antigas. O verificador do pacote Windows ficará em `tools/quality/`; `tools/verificar_pacote_windows.py` continuará como wrapper de compatibilidade. O smoke test do executável ficará em `tools/quality/`; `tools/smoke_test_windows_exe.py` continuará como wrapper de compatibilidade. O verificador da interface Tk real ficará em `tools/quality/`; `tools/verificar_interface_tk.py` continuará como wrapper de compatibilidade. Comandos e referências documentais passarão a preferir os caminhos canônicos, sem mudar o comportamento dos utilitários.

## 4. Arquivos dependentes que precisarão ser atualizados

A movimentação só será considerada concluída quando todas as referências aos caminhos antigos tiverem sido revisadas. Esta é a lista inicial dos dependentes identificados pela estrutura atual.

### 4.1 Inicialização, imports e caminhos Python

- `main.py` e todos os módulos que atualmente importam módulos Python diretamente da raiz.
- Imports cruzados entre os módulos listados na seção 3.1.
- `apps/desktop/main.py` e o wrapper temporário da raiz.
- `midias_usuario.py` e os módulos que resolvem caminhos de arquivos.
- `setup_db.py`, `db_service.py`, `db_migracoes.py`, `mapa_db.py`, `pep_db.py` e os módulos que abrem banco ou carregam dados.
- `tela_boas_vindas.py`, `ilustracoes.py` e `tools/gerar_identidade_visual.py`, que dependem dos recursos da identidade visual.
- `runtime_update_check.py`, que atualmente reconhece a pasta de instalação do executável.
- `configuracoes_ui.py`, que localiza a pasta de compartilhamento e a distribuição.
- `atualizador.py`, `backup_manager.py` e qualquer módulo que escreva em diretórios locais.

Será criado um resolvedor central de caminhos, com funções explícitas para localizar raiz do projeto, código empacotado, assets, catálogos, recursos estáticos, pasta gravável do usuário e saídas de build. Nenhum módulo deverá presumir que o diretório de trabalho atual é a raiz do repositório.

### 4.2 Build desktop e PyInstaller

- `packaging/desktop/app_clinica.spec`: caminho de entrada, `pathex`, hook de runtime, assets, imagens, catálogos, dados OMS, servidor mobile e modelo de banco.
- `scripts/windows/Gerar_e_Abrir_NutriLab.bat`: localização do spec, dependências, geradores, testes, APK, saída desktop, logs e manifesto.
- `tools/build/gerar_banco_modelo.py`: caminho de saída do banco-modelo.
- `tools/build/gerar_identidade_visual.py`: entrada SVG e diretório de saída dos arquivos renderizados.
- `tools/quality/verificar_pacote_windows.py`: caminhos internos esperados no ZIP e validação dos arquivos obrigatórios.
- `tools/quality/smoke_test_windows_exe.py`: localização do executável e dos arquivos empacotados.
- `requirements-build.txt` e o comando do PyInstaller continuarão na raiz nesta primeira reorganização, para não alterar o fluxo usual de instalação de dependências.

As saídas ficarão em `build/desktop/`; o diretório temporário e o diretório intermediário do PyInstaller também ficarão sob essa pasta. O local final de instalação já utilizado por versões instaladas será reconhecido durante a transição; sua eventual mudança para dentro de `build/desktop/` só ocorrerá depois de o atualizador aceitar os dois layouts e migrar instalações sem perder banco, anexos ou configurações.

### 4.3 Build mobile, servidor e APK

- `scripts/build/mobile/Gerar_APK.bat`: novos diretórios do projeto Android, SDK, assinatura e APK de saída.
- `tools/build/mobile/build_apk_ci.py`: caminhos de `AndroidManifest.xml`, Java, recursos, HTML e JavaScript, além do caminho padrão do APK.
- `mobile/servidor.py`: raiz de arquivos estáticos, downloads, localização do APK e caminhos servidos por HTTP.
- `mobile/ip_lan.py` e `scripts/mobile/iniciar_servidor.bat`.
- `mobile/static/index.html`: URLs das escalas e imagens de orientação, que serão preservadas.
- `mobile/android/app/assets/config.html`, `erro.html` e `THIRD_PARTY_NOTICES.txt`, que são recursos embarcados no APK.
- `mobile/version.properties` e qualquer leitor de versão no build.
- `mobile/apk/servir_apk.py`, se ainda for necessário no fluxo de distribuição.
- Testes de servidor, login, offline, sessão, atualização, APK e sincronização.

O APK gerado ficará em `build/mobile/apk/NutriLab-Mobile.apk`. A pasta estática continuará sendo copiada para o APK e continuará sendo servida pelo servidor local, sem depender de links externos.

### 4.4 Workflows e contratos do GitHub Actions

Permanecerão em `.github/workflows/`, mas seus comandos, filtros de arquivos alterados, dependências e caminhos de artefatos serão atualizados:

- `build-apk.yml`
- `build-integrated-distribution.yml`
- `build-windows.yml`
- `ci.yml`
- `release.yml`
- `test-launcher-contract.yml`

Também serão revisados todos os testes que verificam nomes de arquivos, caminhos de build ou a estrutura do repositório. Em particular:

- `tests/test_launcher_bootstrap.py`
- `tests/test_launcher_porta_entrada.py`
- `tests/test_windows_package_contract.py`
- `tests/test_mobile.py`
- `tests/test_mobile_paths.py`
- `tests/test_mobile_http_e2e.py`
- `tests/test_mobile_server_startup.py`
- `tests/test_mobile_update_endpoint.py`
- `tests/test_svg_pipeline.py`
- `tests/test_midias_usuario.py`
- `tests/test_exemplo_visitas.py`
- `tests/test_pediatria_oms_dados.py`
- `tests/test_catalogo_exames_seed.py`
- `tests/test_condutas_alta_catalogo.py`
- `tests/test_verificar_ambiente.py`

A lista será ampliada por busca automatizada por caminhos antigos antes de cada movimentação. Os testes permanecerão na pasta `tests/` durante a reorganização inicial; não haverá mudança simultânea de localização e conteúdo de testes sem necessidade.

### 4.5 Atualização automática e compatibilidade com instalações

Arquivos que merecem revisão específica:

- `Atualizar_NutriLab.bat` e seu wrapper futuro.
- `scripts/windows/atualizar_nutrilab.ps1`.
- `runtime_update_check.py` e o hook do PyInstaller.
- `configuracoes_ui.py`, por localizar a pasta de compartilhamento.
- `Gerar_e_Abrir_NutriLab.bat`, por criar e copiar o pacote.
- `tools/quality/verificar_pacote_windows.py`, por validar o layout interno do ZIP.

A atualização automática terá de reconhecer instalações antigas e novas. Não será alterada a pasta de instalação de forma abrupta. O atualizador deverá preservar banco de dados, anexos, backups, arquivos locais, credenciais e preferências; a atualização substituirá somente arquivos de programa autorizados.

### 4.6 Documentação e instruções de desenvolvimento

Depois das movimentações, serão atualizados:

- `README.md`: árvore do repositório, comandos de execução e build.
- `ROADMAP.md`: caminhos de módulos e ferramentas citados.
- `AGENTS.md` e `CLAUDE.md`: instruções para localizar código, assets, dados e testes.
- Documentos em `docs/desenvolvimento/`, `docs/mobile/` e `docs/SEGURANCA_DADOS_E_COMPILACAO.md`.
- Guias que citam `app_clinica.spec`, `mobile/apk/Gerar_APK.bat`, `tools/build_apk_ci.py`, `dados/`, `assets/identidade/` ou caminhos de saída antigos.

Os documentos históricos poderão manter referências antigas quando estiverem descrevendo corretamente o estado de uma versão anterior. Nesses casos, será indicado que se trata do layout antigo, em vez de reescrever o histórico como se os caminhos novos sempre tivessem existido.

## 5. Como a reorganização será executada

### Etapa 1 — Inventário e mapa de dependências

1. Atualizar a branch de trabalho com a `main`.
2. Gerar uma lista de todos os arquivos e diretórios rastreados.
3. Procurar referências literais a cada caminho que será movido, incluindo código Python, HTML/JS, arquivos BAT/PowerShell, YAML, arquivos spec, documentação e testes.
4. Construir um mapa de imports Python e identificar imports dinâmicos, `importlib`, caminhos relativos e recursos abertos em tempo de execução.
5. Identificar duplicatas de imagens e catálogos por hash, sem apagar cópias nesta fase.
6. Registrar os caminhos atuais e finais em uma tabela de migração revisável.

**Saída:** inventário fechado e lista de dependentes por movimentação.

### Etapa 2 — Resolvedor de caminhos e compatibilidade

1. Implementar um módulo único de resolução de caminhos.
2. Distinguir explicitamente raiz de desenvolvimento, diretório do pacote PyInstaller, recursos somente leitura e diretórios graváveis.
3. Fazer os módulos deixarem de depender do diretório atual do processo.
4. Criar wrappers para entradas antigas que precisem continuar disponíveis.
5. Adicionar testes para execução com diretório de trabalho diferente, caminho com espaços e acentos, modo fonte e modo empacotado.

**Critério de conclusão:** iniciar o programa e localizar seus recursos sem depender de `cd` prévio para a raiz do repositório.

### Etapa 3 — Assets e dados

1. Mover recursos visuais compartilhados para `assets/`.
2. Definir uma única origem das imagens de orientação e escalas.
3. Sincronizar cópias exigidas por `mobile/static/` e pelo APK.
4. Mover catálogos e referências para `data/`.
5. Atualizar carregadores, caminhos do PyInstaller e testes.
6. Validar que todos os JSON/CSV esperados são encontrados e têm o mesmo conteúdo após a mudança.

**Critério de conclusão:** desktop, web e APK exibem as imagens corretas; catálogos, escalas OMS e protocolos continuam sendo carregados.

### Etapa 4 — Scripts e empacotamento

1. Mover o spec para `packaging/desktop/`.
2. Mover fontes Android para `mobile/android/`.
3. Mover scripts de build e manutenção para `scripts/`.
4. Separar saídas desktop, mobile e release em `build/`.
5. Adaptar workflows e verificadores de pacotes.
6. Manter wrappers antigos durante a transição.
7. Validar o APK e o executável Windows, incluindo conteúdo interno, recursos, assinatura e arquivos de dados.

**Critério de conclusão:** builds desktop e mobile localizados de forma previsível em `build/desktop/` e `build/mobile/`; distribuição conjunta em `build/release/`.

### Etapa 5 — Módulos Python por domínio

A migração do código ocorrerá em pequenos grupos, sem renomear funções ou alterar regras clínicas no mesmo commit. Para cada grupo:

1. Mover os módulos para o pacote correspondente.
2. Ajustar imports diretos e dinâmicos.
3. Atualizar referências no PyInstaller e nos testes.
4. Executar testes específicos do domínio e testes de importação.
5. Executar a suíte geral antes de avançar.

A ordem sugerida é: módulos compartilhados e banco; almoxarifado e dietética; mapa; avaliação e monitoramento clínico; prontuário e ambulatorial; integração mobile; interface e entrada desktop. A ordem final dependerá do mapa real de dependências.

### Etapa 6 — Remoção de compatibilidade antiga e documentação final

Somente depois de confirmar que nenhum fluxo usa os caminhos antigos:

1. Remover wrappers que deixaram de ser necessários, mantendo os três inicializadores Windows principais enquanto forem úteis ao usuário.
2. Remover cópias redundantes que tenham origem canônica comprovada e sincronização validada.
3. Atualizar a árvore do README.
4. Atualizar guias de instalação, desenvolvimento e manutenção.
5. Executar uma auditoria final de referências para caminhos inexistentes.

## 6. Contratos que não podem regredir

A reorganização é estrutural. Não deverá alterar regras clínicas, telas ou permissões. Os seguintes contratos precisam continuar válidos:

- O desktop deve iniciar com duplo clique e também por linha de comando.
- A compilação local deve funcionar em diretórios cujo caminho tenha espaços e caracteres acentuados.
- O executável PyInstaller deve encontrar os recursos internos sem exigir a presença do repositório-fonte.
- O servidor mobile deve continuar servindo HTML, JavaScript, imagens, escalas e APK.
- O APK deve continuar carregando a interface web embutida e mantendo os recursos offline.
- A sincronização do mapa e o fluxo de dados entre computador, servidor e mobile não devem mudar.
- O banco de dados de usuário e seus arquivos auxiliares não podem ser apagados, sobrescritos ou incluídos no ZIP de atualização.
- A assinatura oficial do APK não pode ser substituída por uma chave temporária em publicação de produção.
- A atualização automática deve preservar dados e reconhecer instalações que ainda usem os caminhos antigos.
- O perfil Copa, as permissões de todos os setores e os demais perfis não podem ser alterados por esta reorganização.

## 7. Testes obrigatórios antes de integrar cada etapa

| Área | Verificação mínima |
|---|---|
| Imports | Importar todos os pacotes e pontos de entrada; detectar módulos ausentes e ciclos novos |
| Caminhos | Rodar testes fora da raiz, com espaços/acentos, no modo fonte e no modo empacotado |
| Banco | Gerar banco-modelo limpo; abrir banco existente de teste; executar migrações; verificar preservação dos dados |
| Assets | Confirmar existência, tipo, hash e carregamento das imagens e arquivos SVG |
| Catálogos | Abrir JSON/CSV de todas as categorias e validar os registros esperados |
| Mobile web | Testar arquivos estáticos, login, sessões, offline, atualização e servidor HTTP |
| APK | Construir, verificar ZIP/manifesto/assinatura e executar smoke test Android automatizado |
| Desktop | Construir com PyInstaller e iniciar o executável em ambiente limpo |
| Atualização | Simular atualização de instalação antiga e nova, verificando preservação do banco e anexos |
| Integração | Executar suíte completa no Windows e Linux, além dos contratos de distribuição |

Não será considerado suficiente um teste que apenas confirme que o arquivo existe. Os testes devem abrir/carregar o recurso ou executar o fluxo que depende dele.

## 8. Estratégia de branches e commits

Para reduzir risco e facilitar revisão:

1. Cada etapa será uma branch baseada na `main` mais recente.
2. A movimentação de uma família de arquivos será separada de mudanças funcionais sempre que possível.
3. Commits de movimentação preservarão nomes/conteúdo para facilitar a detecção de renames pelo Git.
4. Ajustes de imports e caminhos serão feitos em commits imediatamente associados à movimentação correspondente.
5. Cada PR explicará quais caminhos mudaram, quais dependentes foram atualizados e quais testes foram executados.
6. Não haverá merge com testes obrigatórios falhando ou workflows pendentes.
7. Uma etapa só começará depois que a anterior estiver integrada e a base atualizada.

## 9. O que fica explicitamente fora desta reorganização

- Refatorar regras clínicas ou alterar fórmulas nutricionais.
- Alterar banco de dados clínico, esquema funcional ou conteúdo dos catálogos.
- Redesenhar telas ou mudar comportamento do mobile.
- Otimizar algoritmos de cálculo ou desempenho sem relação direta com a movimentação.
- Apagar arquivos apenas por parecerem antigos ou redundantes.
- Mover dados reais de pacientes, bancos locais, backups, arquivos hospitalares, credenciais ou segredos.
- Trocar a assinatura oficial do APK.
- Alterar nomes e conteúdo dos protocolos clínicos durante o trabalho de organização.

Esses assuntos deverão permanecer em PRs funcionais independentes. Isso permite identificar se uma falha veio da reorganização ou de uma atualização de comportamento.

## 10. Critério de encerramento da limpeza

A reorganização estrutural estará concluída quando:

- A raiz contiver somente pontos de entrada compatíveis, documentação principal, configurações essenciais e pastas de organização.
- Código Python estiver agrupado em `src/nutrilab/` por domínio.
- Imagens compartilhadas estiverem organizadas em `assets/`, com sincronização verificável para o mobile.
- Catálogos e referências estiverem em `data/`.
- Builds desktop e mobile estiverem separados em `build/desktop/` e `build/mobile/`, com distribuição em `build/release/`.
- Scripts de manutenção e compilação estiverem organizados em `scripts/` e configurações de empacotamento em `packaging/`.
- Todas as referências aos caminhos antigos tiverem sido corrigidas ou mantidas intencionalmente por compatibilidade documentada.
- Testes desktop, mobile, banco, offline, atualização e distribuição passarem na branch final.
- Nenhum dado local ou clínico tiver sido perdido ou incluído indevidamente no repositório.

**Resultado esperado:** um repositório cuja organização seja previsível, em que cada tipo de arquivo tenha um local definido, e no qual mover um recurso no futuro exija atualizar um resolvedor central e testes de contrato — não procurar manualmente caminhos espalhados por dezenas de módulos.
