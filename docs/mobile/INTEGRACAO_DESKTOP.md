# NutriLab — integração desktop ⇄ mobile e APK

Entregue em **12/11/2026** (terceira entrega do mobile no dia). **Substitui a seção 9 de `INTEGRACAO_MOBILE.md`** ("Integração com o desktop, próximo chat").
Precisa do servidor mobile atualizado (`mobile/servidor.py` da versão 2, que vem junto no pacote "Att 14.11.26 Mobile Completo"). Com o servidor da primeira versão a tela avisa que está desatualizado.

## 1. Como o desktop conversa com o mobile

Desktop e servidor ficam **no mesmo computador**. O desktop (`integracao_mobile.py`) usa as funções de `mobile/servidor.py` direto sobre o banco do servidor
(`NutriLab_Dados/mobile/mobile.db` no executável Windows; `mobile/dados/mobile.db` em desenvolvimento): sem HTTP, sem senha, sem compartilhar arquivo pela rede (SQLite não deve ser usado como arquivo compartilhado em rede). O servidor pode estar ligado ou não.
O banco antigo configurado no `clinica.db` ou em `%LOCALAPPDATA%` é copiado para o diretório persistente quando o destino ainda não existe; a origem é preservada.

## 2. Tela "Mobile (copa)" (`mobile_ui.py`, botão novo no menu lateral)

- **Verificar o que chegou do mobile:** compara o mapa do dia com o do desktop e lista o que o nutricionista precisa conferir; ao mesmo tempo guarda as contagens de refeição e de estoque.
- **Aplicar marcados / Ignorar marcados:** só entra no mapa o que for aprovado. Itens que só preenchem campos vazios já vêm marcados; os que sobrescrevem dado ou trocam o paciente, não.
- **Enviar mapa para a copa:** grava o mapa do dia no mobile como administrador e **publica**: as copeiras recebem o popup com os leitos alterados. Antes de enviar, avisa se há alterações da copa ainda não conferidas.
- **Cadastrar paciente em leito vazio:** a Copa pode abrir um leito livre e registrar o nome e os dados operacionais que já conhece (idade, acompanhante, via/consistência, características da dieta, preferências/aversões, alergias/ITU e informações de suplementação). O registro chega à Administração como proposta nova no fluxo **Verificar o que chegou do mobile**; não cria uma avaliação nutricional nem libera campos exclusivos da Nutrição/Administração. Se houver dados parciais preenchidos, o nome do paciente é exigido para evitar que o servidor descarte silenciosamente as informações.
- Painel web (`http://localhost:8765`) continua existindo para usuários, setores, itens e horários. A tela abre também sozinha: `python mobile_ui.py` (útil se o botão do `main.py` não for aplicado).

## 3. Regras do que vem do mobile

| Situação | Tipo | Marcado? | O que acontece ao aplicar |
|---|---|---|---|
| Leito sem registro no desktop e com paciente no mobile | novo | sim | cria o registro (nome, idade, acompanhante, preferências, consistência/via) e o paciente |
| Mesmo paciente, dados novos | alterado | sim, se só preencher campos vazios | atualiza **só os campos que vieram**; antropometria, suplementos e vínculo do paciente ficam |
| Nome diferente no leito | troca | não | registro limpo do novo paciente (dados clínicos do anterior **não** passam) |
| Mobile sem paciente e desktop com registro | liberar | não | remove o registro do dia |

- **Valor vazio do mobile nunca apaga dado do desktop** (exceto "acompanhante", que é sim/não).
- **Correção da copa** (copeira mudou algo que o admin/nutrição já tinha publicado no dia) chega aqui como proposta "correção da copa": aplicar **aprova** a correção no mobile; ignorar **recusa**.
- **Ignorado não volta** até o mobile mudar aquele leito (`Mobile_Visto`). O que o desktop acabou de enviar também não volta como novidade.
- Correções de refeição/estoque não são decididas aqui: a tela só mostra quantas esperam no painel web.

## 4. Mapeamento de campos

| Mobile | Desktop (`Mapa_Registros`) |
|---|---|
| nome, idade_anos, idade_meses, acompanhante | nome_paciente, idade_anos, idade_meses, acompanhante |
| pref_sim, pref_nao | obs_sim, obs_nao |
| dieta: Geral/Livre, Branda, Pastosa, Líquida, Líq/Past | consistencia: Livre, Branda, Pastosa, Líquida, Líq/Past |
| dieta: Enteral | via = Enteral |
| dieta: outro texto (Hipossódica, Zero...) e diagnóstico | sem campo: guardados em `Mobile_Extra` (e mostrados na conferência) |

Ao **enviar**: dieta ← consistência (ou "Enteral"), diagnóstico ← siglas DM/HAS/DRC marcadas, preferências ← obs_sim/obs_nao. Se o desktop não tiver dieta/diagnóstico, o que a copa/nutrição digitou no mobile é mantido.
Leito vazio no desktop só é "liberado" na copa se foi o próprio desktop que pôs o paciente lá antes (`Mobile_Enviado`); senão pode haver dado novo da copa e nada é mexido.

## 5. Tabelas novas no `clinica.db` (criadas sob demanda, prefixo `Mobile_`)

`Mobile_Refeicoes(data, setor, refeicao, qtd)` · `Mobile_Estoque_Dia(data, estoque, item, unidade, qtd)` · `Mobile_Movimentos(data, id_mobile, hora, origem, destino, item, unidade, qtd, divergente)` ·
`Mobile_Extra(data, setor, leito, dieta, diagnostico)` · `Mobile_Visto(data, setor, leito, assinatura)` · `Mobile_Enviado(setor, leito, com_paciente, data)`.
Nenhuma tabela existente foi alterada; `mapa_db.py` não foi tocado. Setores e leitos faltantes são criados no desktop pelo nome/código vindos do mobile.

## 6. APK (`mobile/apk/`)

`Gerar_APK.bat` gera `saida\NutriLab-Mobile.apk`: uma casca Android (WebView, minSdk 26) que pede o endereço do servidor na primeira vez e abre a página servida pelo computador.
Sem Gradle nem Android Studio: baixa o JDK 17 e as ferramentas do Android para `%LOCALAPPDATA%\NutriLabApk` (uma vez, ~600 MB) e monta o APK com `aapt2`, `javac`, `d8`, `zipalign` e `apksigner`.
A chave de assinatura fica nessa mesma pasta (atualizações instalam por cima). Ao final oferece servir o APK pelo Wi-Fi (`servir_apk.py`, porta 8000) para baixar no celular. Detalhes: `mobile/android/README.md`.
A tela do app é a do servidor; mudar o visual **não** exige gerar o APK de novo. Caminho do projeto com acento (como `C:\Users\fulano nutrição`): o `aapt2` do Android não abre pastas com acento, então o gerador compila numa pasta de trabalho sem acento (a pasta das ferramentas usa o caminho curto do perfil) e devolve o APK para `saida\`. O app confere o endereço digitado (`GET /api/eu` sem login deve devolver 401 com `erro`), assume a porta 8765 quando ela é omitida, explica o motivo quando o endereço não é o servidor do NutriLab (por exemplo a porta 8000, que só serve o download do APK) ou não responde, e o `Gerar_APK.bat` grava o IP deste computador em `assets/servidor.txt` para o endereço já vir preenchido.

## 7. Limites

Desktop e servidor precisam estar no mesmo computador (para outro computador seria preciso um modo HTTP). Rodando como programa empacotado (PyInstaller) a pasta `mobile` precisa ir junto; pelo código-fonte funciona direto.
Não feito: tela de estoque/refeições dentro do desktop (os dados já chegam nas tabelas `Mobile_*`), decisão de correções de refeição/estoque pelo desktop, notificação com o app do celular fechado.
A compilação automatizada do APK usa JDK 17 + Android SDK 34, valida assinatura, manifesto, DEX e HTML embutido e instala/abre o aplicativo em emulador Android 34. O teste ponta a ponta também envia dados por HTTP ao servidor mobile e verifica a importação no banco clínico do desktop, incluindo os detalhes de suplementos. O APK publicado pelo CI usa uma chave efêmera de teste e não serve para atualizar por cima de uma instalação assinada com a chave local; para distribuir atualizações, gere o APK no computador com `Gerar_APK.bat`, que mantém a keystore local. A instalação em um aparelho físico ainda precisa ser confirmada.

## 8. Commits (todos com o dia na mensagem)

APK e gerador · módulo de integração e testes · tela Mobile · botão no `main.py` · esta documentação.


## Suplementos e campos estruturados da Copa

O envio desktop → mobile atualiza o catálogo ativo `Mapa_Suplementos` na tabela `suplementos_catalogo` do banco mobile. A sincronização também ocorre ao abrir o painel Mobile no desktop. O aplicativo da Copa consulta `GET /api/suplementos` ao entrar, utilizando o último catálogo sincronizado quando estiver sem conexão.

O retorno mobile → desktop mapeia cor, via, consistência e características DM/HAS/laxativa/constipante/DRC para `Mapa_Registros`. Os detalhes de cada suplemento são preservados em `Mapa_Registro_Suplementos`, incluindo mL por oferta, água adicionada, refeições selecionadas e indicação de preparo com fruta.

A tela principal do Mapa Nutricional abre em **Visão geral (todos os setores)**. A lista inclui registros recebidos de todos os setores mobile e apresenta uma coluna Setor para diferenciar leitos com códigos iguais. É possível selecionar um setor específico no mesmo filtro. Os dados permanecem vinculados ao setor original; não são mesclados em uma única tabela de leitos.

## 9. Migração gradual para HTTP (desktop → servidor)

A seção 1 descreve o fluxo legado ainda utilizado pela tela existente: importação de `mobile.servidor` e acesso local ao banco operacional. A nova camada HTTP está disponível, mas ainda não substituiu a tela nem a sincronização automática.

- `mobile/api_client.py` fornece login e token Bearer em memória, sem salvar senha ou token em arquivo.
- `mobile/desktop_http_sync.py` implementa envio do catálogo ativo e snapshot completo do mapa por setor via API v1.
- O catálogo é enviado por `POST /api/v1/admin/desktop/suplementos/sincronizar`; o servidor valida o lote inteiro antes de substituir o catálogo. Um catálogo vazio não é enviado implicitamente.
- O mapa é enviado por `POST /api/v1/admin/desktop/mapa/sincronizar`, rota administrativa que preserva a origem `desktop` no histórico e cria o aviso para a Copa quando houve alteração.
- `mobile/desktop_http_outbox.py` persiste payload e identificador estável no banco clínico local antes do POST. Falha de transporte mantém a mesma operação pendente para retomada.
- Após o envio, o serviço consulta novamente o mapa via HTTP e só grava `Mobile_Visto`/`Mobile_Enviado` quando a assinatura dos dados retornados corresponde ao payload. Divergências permanecem sem marcação como enviadas.

**Estado da interface nesta etapa:** a janela `Mobile (copa)` já oferece conexão HTTP com conta Administrador e usa o serviço HTTP no botão `Enviar mapa completo`. O endereço do servidor é salvo em `Mapa_Config`; login, senha e token não são persistidos. O token permanece na instância da sessão guardada em memória pelo aplicativo. Antes do envio, a tela consulta `GET /api/v1/admin/exportar`, calcula as propostas pendentes e pede confirmação humana; se a consulta falhar, o envio é cancelado. O POST e a conferência de assinaturas são executados em segundo plano.

**Estado da revisão na interface:** com uma sessão Administrador HTTP ativa, os botões `Verificar`, `Aplicar marcados` e `Ignorar marcados` usam `mobile/desktop_http_receive.py`. O snapshot é baixado em segundo plano; propostas não são aplicadas automaticamente. A aplicação exige seleção e confirmação do usuário. Correções da Copa são aprovadas/recusadas no servidor antes de concluir a cópia local, com outbox e retomada idempotente. Sem sessão HTTP ativa, os três botões mantêm o fluxo legado.

**Limites ainda legados:** sem uma sessão Administrador HTTP conectada, a sincronização automática continua usando temporariamente o caminho local; com sessão ativa, o `main.py` usa a API v1. Os fluxos de escrita e comparação específica de refeições/estoque continuam legados. A atividade das copeiras consulta `GET /api/v1/admin/mapa/atividade` quando há sessão HTTP; a comparação PC × Mobile e a revisão de propostas também usam HTTP na mesma condição. Refeições e estoque são recebidos por snapshot HTTP e atualizam caches locais, mas as rotinas de escrita ainda não foram migradas. Não remover o acesso local até a migração integral e os testes ponta a ponta de cada fluxo.

Documentação adicional: [CLIENTE_HTTP_API.md](CLIENTE_HTTP_API.md) e [DESKTOP_HTTP_OUTBOX.md](DESKTOP_HTTP_OUTBOX.md).

## 10. Serviço HTTP de recebimento e revisão

O serviço `mobile/desktop_http_receive.py` recebe o snapshot administrativo por `GET /api/v1/admin/exportar`, atualiza caches auxiliares locais e prepara as propostas com a mesma lógica clínica já existente. A aplicação do mapa continua dependendo de confirmação humana.

Correções criadas pela Copa são aprovadas/recusadas por `POST /api/v1/nutri/correcoes/{id}`. Cada decisão é persistida no outbox antes do POST. O servidor decide primeiro; o mapa local só é atualizado depois da confirmação. Se a resposta se perder, o mesmo operation ID é reutilizado. Se a correção já tiver sido decidida no painel web, o estado remoto é consultado; uma decisão oposta bloqueia a aplicação local.

Documentação detalhada: [DESKTOP_HTTP_RECEIVE.md](DESKTOP_HTTP_RECEIVE.md).

## 11. Comparação de mapas por HTTP

Quando a sessão HTTP está conectada, a comparação PC × Mobile baixa o snapshot administrativo do dia em segundo plano, resolve o ID remoto do setor pelo nome e filtra o mapa recebido. O comparativo continua destacando o timestamp mais recente e não sobrescreve dados. Se o setor não existir no servidor, a comparação retorna erro em vez de mostrar um mapa remoto vazio. Sem sessão HTTP, o comparador mantém o fluxo local legado.

## 12. Atividade das copeiras por HTTP

Quando a sessão Administrador está conectada, a janela de atividade usa `GET /api/v1/admin/mapa/atividade` com os parâmetros `periodo`, `ano` e, para mês, `mes`. O ranking é carregado em segundo plano e mantém o mesmo cálculo do servidor: total de alterações efetivas, dias ativos e setores por usuário Copa. Sem sessão HTTP, a tela ainda pode consultar o banco local legado.

## 13. Sincronização automática por HTTP

A rotina periódica de 30 segundos verifica se o objeto principal do desktop possui `SessaoDesktopAPI` conectada. Quando existe sessão Administrador ativa, chama `mobile/desktop_http_auto_sync.py`, que envia catálogo e snapshot do mapa por HTTP e recebe o snapshot do dia também por HTTP. Nenhuma proposta é aplicada automaticamente; o contador de revisões pendentes continua alimentando a interface de revisão.

O envio compara as assinaturas locais com o snapshot remoto antes de enfileirar: se o setor estiver igual e não houver operação incerta na fila, apenas confirma as marcas locais e não repete o POST. Operações pendentes são retomadas com o mesmo operation ID. Se não houver sessão HTTP ativa, permanece o caminho local legado para compatibilidade temporária; falha de rede em uma sessão ativa não aciona fallback silencioso para SQLite remoto.

Detalhes: [DESKTOP_HTTP_AUTO_SYNC.md](DESKTOP_HTTP_AUTO_SYNC.md).

## 14. Estoques e contas pela API HTTP

Com sessão Administrador ativa, o botão `Saldos por estoque` consulta `GET /api/v1/admin/exportar?data=...` e atualiza os caches locais de saldo/movimento; não abre o banco operacional do servidor. Sem sessão, mantém o fluxo local legado.

A janela `Contas de acesso` usa `GET /api/v1/admin/usuarios` e `POST /api/v1/admin/usuarios` com o Bearer token da sessão existente. Nesse modo não pede novamente a senha de outro administrador e não abre `mobile.db`. A senha informada é somente a da nova conta; a API aplica validações e permissões do servidor. Sem sessão HTTP, o formulário legado permanece disponível temporariamente.

O botão `Abrir painel web` usa a origem configurada em `desktop_api_url`, então também abre o painel quando o servidor está em outro computador. O botão `Trocar banco` continua reservado à configuração local legada.

## Catálogo e TBCA do Almoxarifado

Quando a sessão Administrador HTTP está conectada, as ações de sincronização do catálogo, importação de classificação, vínculo TBCA e criação de fichas demonstrativas utilizam o serviço `mobile/desktop_http_almox.py`. A UI consulta também os três estoques por API e executa chamadas de rede em segundo plano. O catálogo do Almoxarifado possui vínculo persistente de IDs e outbox própria, sem transferir saldos como movimentos. Especificação funcional: [INTEGRACAO_ALMOX_HTTP.md](INTEGRACAO_ALMOX_HTTP.md).

## Almoxarifado desktop por API HTTP

Com sessão Administrador ativa, a tela do Almoxarifado sincroniza catálogo e TBCA por HTTP, consulta a classificação remota e lê os três estoques por endpoints separados. O catálogo usa ID remoto persistente e outbox; nenhum movimento de estoque é criado pela sincronização de catálogo. Sem sessão HTTP, as funções locais antigas continuam temporariamente disponíveis. Detalhes: [INTEGRACAO_ALMOX_HTTP.md](INTEGRACAO_ALMOX_HTTP.md).

## 15. Livro de movimentos do Almoxarifado

A tela de movimentos do Almoxarifado oferece sincronização manual por HTTP quando existe sessão Administrador. O fluxo usa mobile/desktop_http_almox_movements.py, persiste operation_id antes do POST, envia eventos em ordem cronológica e registra o ID remoto após confirmação. Não aciona automaticamente fallback SQLite ao ocorrer erro HTTP. A semântica de saldo, conflito e estorno está em [INTEGRACAO_ALMOX_MOVIMENTOS_HTTP.md](INTEGRACAO_ALMOX_MOVIMENTOS_HTTP.md).
