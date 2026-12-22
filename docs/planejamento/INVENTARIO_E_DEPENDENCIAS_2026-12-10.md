# Inventário estrutural e de dependências — NutriLab

**Data da auditoria:** 10/12/2026  
**Branch de referência:** `main`  
**Commit-base:** [a7cb6fa7903f726a9724a43d4fbf583d22566cb5](https://github.com/Dinossauro1223/App_clinica/commit/a7cb6fa7903f726a9724a43d4fbf583d22566cb5)  
**Plano orientador:** [PLANO_REORGANIZACAO_ESTRUTURAL_REPOSITORIO.md](PLANO_REORGANIZACAO_ESTRUTURAL_REPOSITORIO.md)

## 1. Estado encontrado

O inventário foi gerado a partir da árvore Git do commit-base, e não de um pacote ZIP antigo.

| Indicador | Quantidade |
|---|---:|
| Arquivos rastreados | 691 |
| Diretórios | 45 |
| Arquivos Python | 227 |
| Arquivos JSON | 335 |
| Arquivos Markdown | 58 |
| Módulos Python diretamente na raiz | 69 |
| Arquivos de qualquer tipo diretamente na raiz | 86 |

A raiz ainda mistura módulos da aplicação, configurações, scripts e imagens. Alguns dos maiores módulos Python são:

| Arquivo | Tamanho |
|---|---:|
| `mapa_ui.py` | 328.742 bytes |
| `main.py` | 202.397 bytes |
| `mobile/servidor.py` | 184.691 bytes |
| `gestao_alimentar_ui.py` | 175.914 bytes |
| `gestao_alimentar_db.py` | 140.378 bytes |
| `evolucao_nutricional.py` | 87.479 bytes |
| `mapa_db.py` | 81.186 bytes |

Os tamanhos reforçam a necessidade de separar responsabilidades por domínio. **Não se deve dividir esses módulos durante uma simples movimentação de pastas**: primeiro devem ser mapeados imports, dependências e contratos, para que refatoração lógica e mudança de caminho não causem regressões simultâneas.

## 2. Auditoria das dependências declaradas

Foram conferidas as dependências diretas de `requirements.txt` e `requirements-build.txt` contra os usos identificados no código e nos fluxos de build.

| Distribuição | Módulo/importação | Uso identificado | Decisão |
|---|---|---|---|
| `customtkinter==5.2.2` | `customtkinter` | Interface desktop | Manter. A troca para a versão 6 exige uma migração própria da interface. |
| `fpdf2==2.8.9` | `fpdf` | PDF do mapa, almoxarifado e condutas | Manter. Não instalar junto de `fpdf`/`pyfpdf` legados. |
| `pillow==12.3.0` | `PIL` | Imagens, escalas clínicas, cache e identidade visual | Manter. |
| `qrcode==8.2` | `qrcode` | Geração de QR Code na configuração/conexão | Manter. |
| `openpyxl==3.1.5` | `openpyxl` | Exportação/importação Excel e leitura de planilhas TBCA | Manter. |
| `matplotlib==3.10.9` | `matplotlib` | Modo de gráficos em imagem e canvas legado; importação sob demanda | Manter enquanto esse modo visual continuar suportado. Não é carregado em todo o fluxo de abertura. |
| `tzdata==2026.5` | Dados IANA usados por `zoneinfo` | Disponibiliza o fuso `America/Recife` no Windows | Manter. Não é uma importação Python direta, mas é dependência de dados necessária no ambiente Windows. |
| `pyinstaller==6.22.3` | comando `PyInstaller` | Geração do executável desktop | Manter somente no conjunto de build. |
| `resvg_py==0.5.0` | `resvg_py` | Renderização dos SVGs durante a geração da identidade visual | Manter somente no conjunto de build. |

### Resultado

- Nenhuma dependência direta de execução atualmente declarada foi classificada como sem uso.
- `numpy` aparece no lock como dependência transitiva do ecossistema de gráficos; não deve ser promovida a dependência direta sem importação própria.
- `tzdata` não deve ser removido por não aparecer como `import tzdata`: ele fornece dados de fuso horário ao `zoneinfo` do Python em instalações Windows.
- `matplotlib` é carregado sob demanda em partes do sistema, mas ainda sustenta um modo de visualização configurável. Removê-lo agora eliminaria uma opção funcional.
- `resvg_py` não precisa ser instalado para executar o programa já empacotado; permanece isolado no fluxo de geração.
- Não foi identificada justificativa para adicionar `pandas`, `numpy` ou outra biblioteca de processamento como dependência direta.

### Limpeza aplicada nesta etapa

`requirements-build.txt` já inclui `requirements.txt`, que fixa `Pillow==12.3.0`. A declaração adicional `Pillow>=10,<13` era redundante e deixava duas políticas de versão para a mesma distribuição. Ela foi removida do arquivo de build; a versão exata de execução continua sendo herdada de `requirements.txt`.

O workflow Linux que gera os assets instala Pillow explicitamente em um ambiente isolado e não usa `requirements-build.txt`; por isso, essa instalação independente não foi alterada.

## 3. Duplicatas binárias confirmadas

A comparação de SHA dos blobs Git encontrou sete pares de recursos com conteúdo idêntico:

| Origem atualmente versionada | Cópia necessária no caminho atual do mobile |
|---|---|
| `Etapa 3 misturar.png` | `mobile/static/orientacoes/etapa-3-misturar.png` |
| `etapa 1 adicionar água.png` | `mobile/static/orientacoes/etapa-1-agua.png` |
| `etapa 2 adicionar suplemento.png` | `mobile/static/orientacoes/etapa-2-adicionar-suplemento.png` |
| `assets/escalas_visita/escala_aceitacao_alimentar.jpeg` | `mobile/static/escala_aceitacao_alimentar.jpeg` |
| `assets/escalas_visita/escala_bristol.jpeg` | `mobile/static/escala_bristol.jpeg` |
| `assets/escalas_visita/escala_urina_armstrong.png` | `mobile/static/escala_urina_armstrong.png` |
| `dados/oms_lms_pediatricos.csv` | `mobile/static/oms_lms_pediatricos.csv` |

Uma cópia de cada par representa aproximadamente **5,78 MB** de conteúdo repetido no repositório. Esses arquivos **não foram apagados**: os caminhos em `mobile/static/` são usados pelo servidor web e pelo APK/offline. A remoção só será segura quando existir uma origem canônica, sincronização determinística antes dos testes/builds e contratos que validem conteúdo/hash e disponibilidade HTTP.

Também há dois arquivos vazios com o mesmo SHA (`logs/.gitkeep` e `mobile/__init__.py`); eles têm finalidades distintas e não são duplicatas de recurso.

## 4. Contratos e caminhos que exigem tratamento especial

A reorganização deve preservar, no mínimo:

1. **Entrada desktop:** `main.py`, inicializadores BAT, execução por duplo clique e por linha de comando.
2. **Banco:** `db_service.py`, `setup_db.py`, `db_migracoes.py`, banco-modelo e localização gravável. Não mover nem versionar bancos de usuário.
3. **PyInstaller:** `app_clinica.spec`, hidden imports, hooks, assets, dados OMS, catálogos e servidor mobile.
4. **Mobile:** `mobile/servidor.py`, `mobile/static/`, URLs atuais, APK, recursos offline e contrato de sincronização.
5. **Atualização:** `Atualizar_NutriLab.bat`, PowerShell, hook de runtime e reconhecimento das instalações antigas; banco, anexos e configurações devem permanecer intactos.
6. **Catálogos/dados:** JSONs de condutas, exames, prescrições e sintomas; dados OMS e regras de exames.
7. **Testes e automação:** workflows Windows/Linux, APK, distribuição integrada, verificadores de pacote e testes de caminho.

A movimentação futura deve preservar temporariamente os nomes de entrada conhecidos e introduzir wrappers de compatibilidade quando necessário. Não se deve usar o diretório de trabalho atual como pressuposto para localizar recursos.

## 5. Sequência de execução

A sequência permanece a aprovada no plano estrutural:

1. Fechar o inventário de arquivos, imports, caminhos literais, imports dinâmicos e duplicatas.
2. Criar e testar um resolvedor central que diferencie raiz de desenvolvimento, recursos empacotados, dados somente leitura e diretórios graváveis.
3. Centralizar assets e catálogos, preservando as rotas estáticas do mobile por sincronização validada.
4. Organizar scripts, configuração de empacotamento e saídas de build.
5. Mover módulos Python por domínio em pequenos lotes, corrigindo imports sem alterar regras clínicas.
6. Remover compatibilidade antiga somente após busca por referências e testes de distribuição.

## 6. Limites desta entrega

Esta primeira etapa não muda telas, regras nutricionais, banco, permissões ou protocolo de sincronização. Não apaga duplicatas necessárias, catálogos ou arquivos que apenas parecem antigos. A limpeza de dependências restringiu-se à declaração duplicada de Pillow no conjunto de build.

A etapa seguinte deve transformar este mapa em verificações automatizadas de imports e caminhos e iniciar o resolvedor de caminhos. A movimentação física dos módulos deverá começar somente depois que esses contratos estiverem testados em Windows e Linux.

## 7. Atualização de empacotamento — 22/12/2026

Esta seção registra a alteração posterior à auditoria original de 10/12/2026. A versão histórica acima descreve o estado
na data do inventário; desde a otimização de 22/12/2026:

- `matplotlib` foi removido das dependências de execução. Os gráficos em imagem usam Pillow sobre a mesma cena do
  `graficos_nativos.py`, e as curvas OMS são desenhadas em Tk Canvas.
- `numpy` e os pacotes transitivos exclusivos do Matplotlib foram retirados do lock de execução.
- O decoder AVIF do Pillow é excluído do executável. Os formatos PNG/JPG/JPEG/WEBP continuam aceitos e o build verifica
  explicitamente a presença do suporte WEBP.
- Não foram removidos os dados Babel, PDFium, PDFMiner, cryptography, lxml, Tcl/Tk ou catálogos clínicos: ainda há
  dependências e recursos do fluxo de documentos, da interface e da operação mobile que precisam deles.

A medição do artefato Windows de CI caiu de 87.243.321 para 63.114.922 bytes (redução de 24.128.399 bytes, ou 27,65%).
A versão final ainda depende da aprovação dos testes da PR e da repetição do build no commit mais recente; não mesclar
caso a abertura do executável, gráficos, curvas OMS, documentos ou testes de plataforma falhem.
