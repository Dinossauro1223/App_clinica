# Servidor HTTP mobile em processo independente

## Objetivo desta etapa

O servidor HTTP utilizado pelos aplicativos móveis não deve ser interrompido apenas porque a interface desktop foi fechada. O processo que atende a Copa, Cozinha e Almoxarifado passa a ter ciclo de vida distinto da janela do NutriLab.

## Comportamento implementado

- O desktop continua preparando o banco mobile antes de iniciar a API. Esse preparo ainda usa o módulo canônico `mobile.servidor` e o lock compartilhado com o restante do desktop.
- O servidor HTTP é iniciado por `main.py --nutrilab-mobile-server` em um processo separado em Windows e Linux.
- No Windows, o processo é destacado e não herda a janela/console do desktop. Em sistemas POSIX, inicia em uma nova sessão.
- O novo processo não recebe `--parent-pid`; portanto, o encerramento da interface não aciona o monitor de processo pai do servidor.
- Ao fechar o desktop, a aplicação libera a referência local ao processo sem enviar `terminate` ou `kill`.
- Na inicialização seguinte, o desktop só reutiliza uma instância que responda ao endpoint `/health` e informe a identidade do mesmo banco. Uma porta ocupada por serviço desconhecido ou apontando para outro banco continua sendo tratada como conflito, sem encerramento automático.
- O argumento legado `--parent-pid` permanece disponível para instalações e inicializadores antigos, mas deixa de ser usado pelo novo fluxo.

## Limites atuais

O ciclo de vida do processo HTTP e a distribuição standalone já foram separados do executável desktop. O servidor pode ser instalado em uma pasta persistente, ao lado do banco mobile, e continuar rodando quando o desktop for fechado ou atualizado.

O preparo e as migrações do banco mobile ainda são coordenados pelo desktop durante a transição, porque existem rotinas desktop que acessam diretamente o SQLite. A consulta de status do gerenciador continua somente leitura; o worker desktop usa o instalador para selecionar e iniciar um processo quando o serviço está parado. A troca de versão de um servidor que já esteja ativo ainda não é automática.

As próximas etapas precisam introduzir controle explícito e verificável do processo (status, início, parada e reinício seguros), rollback e limpeza controlada das versões antigas. A migração das rotinas desktop restantes para a API também deve continuar antes de eliminar o compartilhamento local do banco.

## Identificação da versão do servidor

O endpoint `GET /health` agora informa também o identificador do serviço (`nutrilab.operational`), a versão semântica do servidor, o identificador de build, as versões de API publicadas e a versão do próprio contrato de saúde. Esses dados não incluem caminho local, credenciais, tokens nem informações clínicas.

O módulo `mobile_server_manager.consultar_status_servidor` faz uma leitura somente de health-check e classifica o serviço: pronto, parado, indisponível, legado, serviço externo, banco divergente, API incompatível, versão inválida ou versão abaixo de um mínimo informado pelo chamador. O worker de inicialização do desktop já usa essa classificação: reutiliza servidores novos ou legados compatíveis e não tenta iniciar outro processo quando a porta está ocupada por serviço desconhecido, banco divergente ou serviço ainda indisponível. A comparação com versão mínima é opcional e não presume que o servidor deva ter a mesma versão do desktop ou do APK.

A consulta do gerenciador continua somente de leitura. O worker desktop usa o instalador standalone quando o serviço está parado; parada, reinício e ativação de uma versão nova em serviço já ativo serão implementados na próxima etapa.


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

A ativação automática de uma versão nova ainda não está habilitada. O próximo passo é ligar a parada controlada a uma ação administrativa explícita de atualização/reinício, manter a versão anterior para rollback e só então fazer limpeza de versões antigas.

### Rollback após falha de inicialização

Se o executável standalone recém-instalado não responder ao health-check do banco esperado, o gerenciador encerra somente o processo filho iniciado por aquela tentativa. A versão anterior só é iniciada depois que esse processo termina e o health-check confirma que a porta está livre para o banco correto. O rollback preserva todas as versões instaladas e não altera o banco clínico. Se não houver versão anterior íntegra ou se a porta continuar ocupada, o servidor permanece parado para diagnóstico; uma instância que já estava ativa antes da tentativa nunca é encerrada.
