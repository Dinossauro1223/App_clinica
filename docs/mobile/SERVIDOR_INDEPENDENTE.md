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

O módulo `mobile_server_manager.consultar_status_servidor` faz uma leitura somente de health-check e classifica o serviço: pronto, parado, indisponível, legado, serviço externo, banco divergente, API incompatível, versão inválida ou versão abaixo de um mínimo informado pelo chamador. O worker de inicialização do desktop já usa essa classificação: reutiliza servidores novos ou legados compatíveis e não tenta iniciar outro processo quando a porta está ocupada por serviço desconhecido, banco divergente ou serviço ainda indisponível. A comparação com versão mínima é opcional e não presume que o servidor deva ter a mesma versão do desktop ou do APK.

A consulta do gerenciador continua somente de leitura. O worker desktop usa o instalador standalone quando o serviço está parado. A parada autenticada, o reinício controlado, a inicialização com rollback e a retenção de versões antigas já possuem fluxos administrativos próprios.


## Distribuição standalone do servidor

O launcher integrado agora compila um segundo executável PyInstaller, `NutriLabServidor.exe`, separado do desktop. O artefato é empacotado como `Distribuicao/NutriLab-Servidor.zip`, com manifesto `manifest.json`, versão semântica, build e hashes SHA-256 de todos os arquivos. O ZIP é incorporado ao pacote desktop em `_internal/compartilhamento/NutriLab-Servidor.zip` e também copiado para a pasta de compartilhamento.

O pacote standalone carrega o próprio runtime Python, o frontend web mobile, o APK disponibilizado pelo endpoint de download e as dependências diretas do servidor. Ele não inclui a interface Tk nem os módulos de planilha/gráficos do desktop.

### Local de instalação e troca de versões

Quando o desktop não encontra um serviço ativo no health-check, procura o ZIP que veio com a instalação. O instalador valida o manifesto, verifica os hashes, rejeita nomes duplicados, links simbólicos, caminhos de travessia e pacotes fora dos limites; em seguida extrai para uma pasta temporária e publica a pasta da versão por troca atômica.

As versões ficam ao lado do banco mobile, em `<pasta-do-mobile.db>/servidor_mobile/versions/<server_version>/`, e não dentro de `Executavel do programa`. A instalação preserva as versões anteriores. Uma versão já instalada é imutável: reempacotar conteúdo diferente com o mesmo `NUTRILAB_SERVER_VERSION` gera conflito; aumente a versão do servidor para publicar uma nova release. `NUTRILAB_SERVER_BUILD` identifica o commit/build, mas não substitui a versão semântica.

O manifesto é validado por hashes SHA-256 para detectar corrupção ou divergência entre os arquivos e o manifesto. Esses hashes não são uma assinatura digital e não autenticam, sozinhos, a origem do pacote; a distribuição deve continuar sendo obtida de uma fonte confiável e protegida.

### Compatibilidade durante a transição

- Se já existe um servidor respondendo ao health-check com o banco correto, o desktop o reutiliza e não troca arquivos nem encerra o processo ativo.
- Se o serviço estiver parado e houver um pacote standalone válido, o desktop instala a versão ausente e inicia o executável instalado.
- Se não houver pacote standalone, permanece o inicializador legado do servidor embutido no desktop.
- O smoke test do build integrado inicia o executável standalone com um banco sintético, verifica `/health`, a página web e a entrega do APK e encerra o processo de teste.

### Controle local de parada e reinício

O processo publica um arquivo de estado em um diretório privado do usuário atual, separado do banco e da pasta do executável desktop. O arquivo contém PID, porta, identidade do banco, versão/build e um token aleatório. Em Windows, ele fica sob `%LOCALAPPDATA%/NutriLab/servidor_mobile/<database_id>/service.json`; em Linux, sob `$XDG_STATE_HOME/nutrilab/servidor_mobile/<database_id>/service.json` (ou `~/.local/state` quando a variável não está definida).

O endpoint interno `POST /_nutrilab/service/stop` não faz parte da API pública nem é anunciado aos celulares. Só aceita chamadas de loopback e exige o token privado do arquivo de controle. Depois de validar a credencial, o handler HTTP envia a confirmação `202`, registra que a parada já foi solicitada e agenda o comando em uma thread de controle separada. A trava local impede que duas solicitações autenticadas iniciem encerramentos concorrentes.

O loop HTTP usa um evento de parada próprio e consulta diretamente o socket TCP com `select`. O endpoint interno `POST /_nutrilab/service/stop`, após validar a credencial local, envia a confirmação `202` e agenda o encerramento em uma thread separada. O método `ServidorHTTP.shutdown()` sinaliza o evento e abre uma conexão TCP de loopback para acordar o seletor no Windows. O loop verifica o evento antes de aceitar outra requisição e sinaliza sua saída; só então o `finally` do processo principal fecha o socket e remove o arquivo de controle se PID e token ainda corresponderem à instância. A conexão de wake-up não chama uma rota HTTP nem altera dados. O desktop aguarda o health-check confirmar a indisponibilidade antes de iniciar outra versão.

A parada nunca usa `taskkill`, `kill(pid)` ou encerra processos por aproximação. Se faltar o arquivo de controle, se o token não conferir, se o health-check apontar para outro banco ou se o servidor não oferecer o endpoint, a operação falha sem tentar forçar o encerramento. O arquivo só é removido quando PID e token ainda correspondem à instância que o criou.

### Rollback automático na inicialização

Quando o desktop inicia uma versão standalone recém-selecionada e ela não passa no health-check, o worker encerra somente o processo filho que acabou de criar. Em seguida confirma que a porta está parada e consulta a lista de instalações íntegras. Se houver uma versão semântica anterior, inicia somente essa versão e confere novamente o health-check e a identidade do banco.

O rollback não atua sobre servidores que já estavam ativos antes da tentativa, processos desconhecidos ou servidores legados sem controle próprio. Se a porta continuar ocupada, se o processo recém-criado não puder ser encerrado ou se não existir uma versão anterior íntegra, nenhuma segunda instância é iniciada. Se a versão anterior também falhar, o servidor permanece parado e os pacotes são preservados para diagnóstico.

### Retenção e limpeza de versões antigas

As versões instaladas são preservadas por padrão. A limpeza é uma ação administrativa explícita na tela Configurações; não ocorre durante a inicialização, atualização ou rollback. A prévia mantém as três versões semânticas mais recentes e também a versão ativa, mesmo quando ela é mais antiga que as três últimas. A retenção mínima de duas versões recentes preserva uma candidata de rollback para a próxima atualização.

A limpeza só gera candidatos quando o health-check confirma um servidor versionado compatível com o banco esperado e o arquivo privado de controle local confirma a mesma porta, identidade do banco, versão e build. Servidor parado, legado, inacessível, com banco divergente, sem arquivo de controle ou com metadados inconsistentes bloqueia a operação sem remover arquivos.

Antes da remoção, a interface mostra as versões candidatas e pede confirmação. A rotina recalcula o plano e valida novamente o manifesto e os hashes de cada pasta candidata; links simbólicos, caminhos fora da pasta de versões e instalações modificadas são preservados. Apenas diretórios de executáveis e runtimes antigos são removidos. O banco mobile, os dados operacionais/clínicos, arquivos de backup e o serviço ativo não fazem parte dessa limpeza.



A confirmação da limpeza é vinculada à lista exata de versões/builds exibida na prévia. Antes de remover qualquer pasta, o plano é recalculado; se a lista mudou desde a confirmação, a operação aborta sem excluir arquivos. Durante a remoção, a identidade do servidor ativo é revalidada antes de cada pasta candidata.