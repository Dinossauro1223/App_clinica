# Etapa 3A — Assets canônicos e cópias mobile verificáveis

Base: main após a integração da PR #249.
Escopo: mover somente imagens e vetores visuais. Catálogos e dados OMS ficam para a etapa 3B.

## Fontes canônicas

- assets/branding/identidade/: SVGs editáveis, componentes e saídas renderizadas da identidade visual.
- assets/images/escalas_visita/: escalas usadas nos formulários do desktop.
- assets/images/diluicao_enteral/: três imagens fonte da orientação de preparo, com nomes ordenados.
- assets/images/tela_inicial/: imagem PNG legada preservada, sem substituir a composição atual por camadas.

## Compatibilidade mobile

Os seis arquivos em mobile/static/ permanecem com os nomes e as URLs atuais, pois o servidor LAN e o APK offline dependem deles. A edição passa a ocorrer somente nas origens em assets/images/; tools/sync_mobile_assets.py copia da origem para o destino de forma atômica e verifica SHA-256.

- Desenvolvimento/compilação local: python tools/sync_mobile_assets.py --write.
- CI/builds: python tools/sync_mobile_assets.py --check (não altera arquivos).

A sincronização é unidirecional. Cópias mobile divergentes são regravadas a partir da fonte canônica; se uma origem faltar, o processo falha sem apagar o destino.

## Compatibilidade desktop e empacotamento

O gerador SVG, a tela inicial, o ícone da janela, o carregamento das escalas, o spec PyInstaller, os workflows e os testes foram atualizados para os novos diretórios. O nome do diretório empacotado de camadas (identidade_camadas) permanece estável para compatibilidade; somente o caminho fonte dos recursos mudou.

O PNG legado da tela inicial continua sendo incluído no pacote na raiz para preservar o destino usado pela distribuição anterior, embora sua fonte agora esteja em assets/images/tela_inicial/.

## Limites

Nenhum conteúdo de imagem foi redesenhado ou comprimido nesta etapa. Os arquivos foram movidos sem reprocessamento. Não houve alteração no servidor, nas URLs mobile, em catálogos, regras clínicas ou banco de dados.
