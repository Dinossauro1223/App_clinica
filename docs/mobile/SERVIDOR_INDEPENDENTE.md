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

## Limites desta etapa

Esta mudança separa o ciclo de vida do processo HTTP, mas ainda não constitui um pacote de servidor com distribuição e atualização próprias. No executável atual, o processo servidor continua sendo iniciado a partir do mesmo pacote do NutriLab desktop. O preparo do banco também continua sendo iniciado pelo desktop durante a transição, porque ainda existem rotinas desktop que acessam diretamente o SQLite.

As próximas etapas precisam introduzir gerenciamento explícito de serviço (status, início, parada e reinício seguros), identificar a versão/build do servidor no health-check e distribuir/atualizar o servidor independentemente do executável desktop. A migração das rotinas desktop restantes para a API também deve continuar antes de eliminar o compartilhamento local do banco.

## Identificação da versão do servidor

O endpoint `GET /health` agora informa também o identificador do serviço (`nutrilab.operational`), a versão semântica do servidor, o identificador de build, as versões de API publicadas e a versão do próprio contrato de saúde. Esses dados não incluem caminho local, credenciais, tokens nem informações clínicas.

O módulo `mobile_server_manager.consultar_status_servidor` faz uma leitura somente de health-check e classifica o serviço: pronto, parado, indisponível, legado, serviço externo, banco divergente, API incompatível, versão inválida ou versão abaixo de um mínimo informado pelo chamador. O worker de inicialização do desktop já usa essa classificação: reutiliza servidores novos ou legados compatíveis e não tenta iniciar outro processo quando a porta está ocupada por serviço desconhecido, banco divergente ou serviço ainda indisponível. A comparação com versão mínima é opcional e não presume que o servidor deva ter a mesma versão do desktop ou do APK.

Nesta etapa, o gerenciador não inicia nem encerra processos. O fluxo de início atual permanece no desktop; os controles de instalação, parada e reinício seguros serão implementados depois que o empacotamento próprio do servidor estiver disponível.
