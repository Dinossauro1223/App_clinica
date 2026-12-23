# Servidor HTTP mobile em processo independente

## Objetivo desta etapa

O servidor HTTP utilizado pelos aplicativos móveis não deve ser interrompido apenas porque a interface desktop foi fechada. O processo que atende a Copa, Cozinha e Almoxarifado passa a ter ciclo de vida distinto da janela do NutriLab.

## Comportamento implementado

- Para bancos operacionais já existentes, o desktop não executa mais as migrações usando seu próprio módulo: o processo standalone selecionado prepara o esquema e aplica as migrações da própria versão antes de abrir a API. O desktop só faz o bootstrap de um banco novo (ou usa o fallback legado sem pacote standalone), preservando a exibição segura da senha inicial.
- O servidor HTTP é iniciado por `main.py --nutrilab-mobile-server` em um processo separado em Windows e Linux.
- No Windows, o processo é destacado e não herda a janela/console do desktop. Em sistemas POSIX, inicia em uma nova sessão.
- O novo processo não recebe `--parent-pid`; portanto, o encerramento da interface não aciona o monitor de processo pai do servidor.
- Ao fechar o desktop, a aplicação libera a referência local ao processo sem enviar `terminate` ou `kill`.
- Na inicialização seguinte, o desktop só reutiliza uma instância que responda ao endpoint `/health` e informe a identidade do mesmo banco. Uma porta ocupada por serviço desconhecido ou apontando para outro banco continua sendo tratada como conflito, sem encerramento automático.
- O argumento legado `--parent-pid` permanece disponível para instalações e inicializadores antigos, mas deixa de ser usado pelo novo fluxo. O sinalizador `--banco-preparado` fica restrito ao fallback embutido, em que o desktop realiza o bootstrap; o executável standalone inicia sem esse sinalizador e aplica suas próprias migrações.

## Limites atuais

O ciclo de vida do processo HTTP e a distribuição standalone já foram separados do executável desktop. O servidor pode ser instalado em uma pasta persistente, ao lado do banco mobile, e continuar rodando quando o desktop for fechado ou atualizado.

Para bancos existentes com pacote standalone, o próprio processo servidor aplica o esquema e as migrações compatíveis com sua versão, sem depender do módulo Python embarcado no desktop. O desktop realiza bootstrap apenas quando o banco ainda não existe, para preservar a entrega da senha inicial pela interface. Ainda há rotinas legadas do desktop que acessam diretamente o SQLite; elas serão migradas para HTTP antes de retirar o compartilhamento local do banco. O ciclo de vida do processo HTTP já é independente do desktop: o serviço pode continuar atendendo os celulares depois que a interface desktop fecha ou é atualizada. O desktop identifica o serviço por health-check, banco, versão e build, sem exigir que os aplicativos mobile tenham a mesma versão do programa de computador.

O gerenciamento administrativo já oferece consulta de estado/versão e reinício controlado. A inicialização de uma versão standalone recém-instalada inclui tentativa de rollback para a versão íntegra anterior quando o novo processo não passa no health-check. A limpeza de versões antigas é uma ação manual com prévia e confirmação, descrita adiante. A migração das rotinas desktop que ainda acessam diretamente o SQLite deve continuar antes de eliminar o compartilhamento local do banco.

## Identificação da versão do servidor

O endpoint `GET /health` agora informa também o identificador do serviço (`nutrilab.operational`), a versão semântica do servidor, o identificador de build, as versões de API publicadas e a versão do próprio contrato de saúde. Esses dados não incluem caminho local, credenciais, tokens nem informações clínicas.

A versão semântica do servidor é mantida em `mobile/server_version.properties` e, nesta entrega, passa para `1.3.0` devido à implementação de zoom por pinça e controles de ampliação no visualizador de mapas. Ela não é a versão Android: o APK continua com seu próprio `versionName/versionCode` (`1.0.6` nesta entrega). Alterar apenas o número do APK não atualiza o HTML que um servidor antigo já instalado continua servindo.

O módulo `mobile_server_manager.consultar_status_servidor` faz uma leitura somente de health-check e classifica o serviço: pronto, parado, indisponível, legado, serviço externo, banco divergente, API incompatível, versão inválida ou versão abaixo de um mínimo informado pelo chamador. O worker de inicialização do desktop já usa essa classificação: reutiliza servidores novos ou legados compatíveis e não tenta iniciar outro processo quando a porta está ocupada por serviço desconhecido, banco divergente ou serviço ainda indisponível. A comparação com versão mínima é opcional e não presume que o servidor deva ter a mesma versão do desktop ou do APK.

A consulta do gerenciador continua somente de leitura. O worker desktop usa o instalador standalone quando o serviço está parado. A parada autenticada, o reinício controlado, a inicialização com rollback e a retenção de versões antigas já possuem fluxos administrativos próprios.


## Distribuição standalone do servidor

O launcher integrado agora compila um segundo executável PyInstaller, `NutriLabServidor.exe`, separado do desktop. O artefato é empacotado como `Distribuicao/NutriLab-Servidor.zip`, com manifesto `manifest.json`, versão semântica, build e hashes SHA-256 de todos os arquivos. O ZIP é incorporado ao pacote desktop em `_internal/compartilhamento/NutriLab-Servidor.zip` e também copiado para a pasta de compartilhamento.

O pacote standalone carrega o próprio runtime Python, o frontend web mobile, o APK disponibilizado pelo endpoint de download e as dependências diretas do servidor. Ele não inclui a interface Tk nem os módulos de planilha/gráficos do desktop.

### Local de instalação e troca de versões

Quando o desktop não encontra um serviço ativo no health-check, primeiro consulta as instalações persistentes ao lado do banco mobile. Se já houver um servidor íntegro, ele é reutilizado. O ZIP embutido só é instalado quando publica uma versão semântica do SERVIDOR superior à que já está instalada. O manifesto continua validado, com hashes, rejeição de nomes duplicados, links simbólicos, caminhos de travessia e pacotes fora dos limites; uma nova versão é extraída em pasta temporária e publicada por troca atômica.

As versões ficam ao lado do banco mobile, em `<pasta-do-mobile.db>/servidor_mobile/versions/<server_version>/`, e não dentro de `Executavel do programa`. A instalação preserva as versões anteriores e o banco operacional permanece no caminho persistente independente dos executáveis. Uma versão instalada é imutável: o mesmo `NUTRILAB_SERVER_VERSION` com outro build ou conteúdo não substitui a cópia existente; na inicialização, a cópia instalada é simplesmente reutilizada. Aumente `NUTRILAB_SERVER_VERSION` somente quando houver uma nova versão funcional do SERVIDOR, não em atualizações do desktop, commits ou builds. `NUTRILAB_SERVER_BUILD` identifica o build do serviço instalado e não obriga a reinstalação quando somente o desktop muda.

O manifesto é validado por hashes SHA-256 para detectar corrupção ou divergência entre os arquivos e o manifesto. Esses hashes não são uma assinatura digital e não autenticam, sozinhos, a origem do pacote; a distribuição deve continuar sendo obtida de uma fonte confiável e protegida.

### Compatibilidade durante a transição

- Se já existe um servidor respondendo ao health-check com o banco correto e o pacote embutido não publica versão superior, o desktop o reutiliza sem trocar arquivos.
- Se o pacote embutido publica versão semântica superior, o desktop solicita parada autenticada e só inicia a nova versão depois de confirmar que a porta foi liberada; sem comprovação de controle, preserva o processo ativo.
- Se o serviço estiver parado e houver uma instalação standalone íntegra, o desktop usa essa instalação, mesmo que o ZIP do novo desktop traga outro build da mesma versão semântica.
- Se o pacote embutido anunciar uma versão semântica do servidor superior à instalação atual, ele é instalado ao lado da anterior; somente o servidor muda, o banco mobile não é recriado nem movido.
- Se não houver instalação persistente, o pacote standalone é instalado na primeira execução. Se não houver pacote standalone, permanece o inicializador legado do servidor embutido no desktop.
- O smoke test do build integrado inicia o executável standalone com um banco sintético, verifica `/health`, a página web e a entrega do APK e encerra o processo de teste.

### Controle local de parada e reinício

O processo publica um arquivo de estado em um diretório privado do usuário atual, separado do banco e da pasta do executável desktop. O arquivo contém PID, porta, identidade do banco, versão/build e um token aleatório. Em Windows, ele fica sob `%LOCALAPPDATA%/NutriLab/servidor_mobile/<database_id>/service.json`; em Linux, sob `$XDG_STATE_HOME/nutrilab/servidor_mobile/<database_id>/service.json` (ou `~/.local/state` quando a variável não está definida).

O endpoint interno `POST /_nutrilab/service/stop` não faz parte da API pública nem é anunciado aos celulares. Só aceita chamadas de loopback e exige o token privado do arquivo de controle. Depois de validar a credencial, o handler HTTP envia a confirmação `202` e descarrega a resposta antes de marcar o evento de parada. A trava local impede solicitações duplicadas. O loop HTTP consulta esse evento em intervalos curtos e deixa de aceitar novas requisições. No próprio `finally` do loop, o listener é fechado antes de sinalizar `service_loop_stopped`; em seguida, o `finally` do processo principal remove o arquivo de controle se PID e token ainda corresponderem à instância. O fechamento externo repetido do socket é idempotente. O worker HTTP não fecha o listener nem cria outra thread para solicitar a parada. O desktop aguarda o health-check confirmar a indisponibilidade antes de iniciar outra versão.



A parada nunca usa `taskkill`, `kill(pid)` ou encerra processos por aproximação. Se faltar o arquivo de controle, se o token não conferir, se o health-check apontar para outro banco ou se o servidor não oferecer o endpoint, a operação falha sem tentar forçar o encerramento. O arquivo só é removido quando PID e token ainda correspondem à instância que o criou.

Na inicialização do desktop, o worker também compara a versão semântica da instância ativa com a versão do pacote standalone embutido. Quando o pacote publica uma versão superior, o desktop solicita a parada local autenticada (token privado, porta e identidade do banco); somente após confirmar que o listener foi fechado instala e inicia a nova versão. Se o processo não provar que pertence ao serviço NutriLab, se não houver credencial de controle ou se o banco/porta não corresponderem, a instância atual permanece ativa e nenhuma segunda instância é iniciada. As versões anteriores ficam preservadas para rollback.





### Rollback automático na inicialização

Quando o desktop inicia uma versão standalone recém-selecionada e ela não passa no health-check, o worker encerra somente o processo filho que acabou de criar. Em seguida confirma que a porta está parada e consulta a lista de instalações íntegras. Se houver uma versão semântica anterior, inicia somente essa versão e confere novamente o health-check e a identidade do banco.

O rollback não atua sobre servidores que já estavam ativos antes da tentativa, processos desconhecidos ou servidores legados sem controle próprio. Se a porta continuar ocupada, se o processo recém-criado não puder ser encerrado ou se não existir uma versão anterior íntegra, nenhuma segunda instância é iniciada. Se a versão anterior também falhar, o servidor permanece parado e os pacotes são preservados para diagnóstico.

### Retenção e limpeza de versões antigas

As versões instaladas são preservadas por padrão. A limpeza é uma ação administrativa explícita na tela Configurações; não ocorre durante a inicialização, atualização ou rollback. A prévia mantém as três versões semânticas mais recentes e também a versão ativa, mesmo quando ela é mais antiga que as três últimas. A retenção mínima de duas versões recentes preserva uma candidata de rollback para a próxima atualização.

A limpeza só gera candidatos quando o health-check confirma um servidor versionado compatível com o banco esperado e o arquivo privado de controle local confirma a mesma porta, identidade do banco, versão e build. Servidor parado, legado, inacessível, com banco divergente, sem arquivo de controle ou com metadados inconsistentes bloqueia a operação sem remover arquivos.

Antes da remoção, a interface mostra as versões candidatas e pede confirmação. A rotina recalcula o plano e valida novamente o manifesto e os hashes de cada pasta candidata; links simbólicos, caminhos fora da pasta de versões e instalações modificadas são preservados. Apenas diretórios de executáveis e runtimes antigos são removidos. O banco mobile, os dados operacionais/clínicos, arquivos de backup e o serviço ativo não fazem parte dessa limpeza.



A confirmação da limpeza é vinculada à lista exata de versões/builds exibida na prévia. Antes de remover qualquer pasta, o plano é recalculado; se a lista mudou desde a confirmação, a operação aborta sem excluir arquivos. Durante a remoção, a identidade do servidor ativo é revalidada antes de cada pasta candidata.