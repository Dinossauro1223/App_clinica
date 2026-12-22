# NutriLab Mobile — descrição e guia de integração

Entregue em **12/11/2026** (duas entregas no mesmo dia; este arquivo vale para a versão atual, branch `feat/mobile-nutricao-copa-refeicoes-2026-11-12`,
que inclui a primeira). Descreve **tudo** o que existe, para o programa desktop (CustomTkinter/SQLite) ser atualizado depois, em outro chat,
para receber/enviar estes dados.

## 1. O que existe

Um servidor pequeno (`mobile/servidor.py`, só biblioteca padrão do Python) que roda **no computador do administrador** e serve uma página
(`mobile/static/index.html`) aos celulares da mesma rede. A página muda de cor e de abas conforme o login. Não toca em `main.py`, `mapa_db.py`
nem no `clinica.db`.

No uso normal, o servidor é iniciado automaticamente em segundo plano quando o desktop NutriLab abre; não é necessário abrir o BAT manualmente.
O painel **Mobile (copa)** mostra se o servidor está ativo e o endereço de rede para o celular. Se precisar iniciar separadamente, use
`mobile/iniciar_servidor.bat` (ou `python mobile/servidor.py`). O endereço do computador é `http://localhost:8765`; nos celulares use
`http://IP:8765`, na mesma rede/Wi-Fi (libere a porta 8765 no Firewall do Windows para a rede privada). Qualquer IP que não seja de rede local é recusado.

A primeira conta é `admin`, com senha inicial `123456789`. Em bancos antigos, essa senha é aplicada uma única vez na atualização; depois que o
administrador alterar a senha, a próxima inicialização não a sobrescreve. Altere a senha inicial após o primeiro acesso. O banco é compartilhado pelo
servidor e pelo painel desktop: no desenvolvimento fica em `mobile/dados/mobile.db`; no executável Windows fica em
`%SystemDrive%\NutriLab_Dados\mobile\mobile.db`. Bancos legados no `LOCALAPPDATA` são copiados para o diretório persistente, sem apagar a origem. Não versionar bancos (`*.db` está no `.gitignore`).

## 2. Perfis e permissões

| Perfil | Cor | Abas | Pode |
|---|---|---|---|
| `admin` | azul-petróleo | Painel, Mapa, Refeições, Estoques, Avisos, Cadastros | tudo, de qualquer dia; cria usuários, setores/leitos, itens; habilita refeições; decide correções |
| `nutricionista` (`id_setor` vazio = todos os setores) | verde | Painel, Mapa, Refeições, Avisos | edita o mapa (rascunho) e **publica para a copa**; envia avisos; ajusta horários de contagem do setor; decide correções de mapa/refeições do setor; não acessa estoque |
| `copa` (copeira; `id_setor` = setor dela) | âmbar | Mapa, Refeições, Estoque | mapa e contagem do próprio setor, só hoje; estoque da copa |
| `estoque_cozinha` | tijolo | Estoque | só o estoque da cozinha, só hoje |
| `estoque_almox` | índigo | Estoque | só o almoxarifado, só hoje |

Perfis `setor` e `estoque_copa` da primeira entrega viram `copa` na migração (a copa agora faz mapa, contagem e estoque com um só login).

## 3. Mapa da copa e publicação pela nutrição

- Campos por leito: **nome**, **idade** (anos e meses), **tipo de dieta** (opcional), **diagnóstico** (opcional), **preferências: gosta / não aceita**
  (opcionais), acompanhante. Leito sem nome = leito livre (os demais campos são limpos). O leito em si vem do cadastro de setores.
- A **copeira** grava direto (só no dia de hoje; o formulário abre com o último mapa salvo).
- **Nutrição/admin** gravam **rascunho** (`mapa_rascunho`): a copa não vê nada até o botão **"Salvar e publicar para a copa"**. Publicar aplica o
  rascunho do setor e cria **um aviso** com os leitos alterados (`novo`, `alterado` + campos, `liberado`). Nada é em tempo real: nada apita enquanto
  a nutrição trabalha. Assim dieta, diagnóstico e preferências aparecem sozinhos no mapa da copa, sem retrabalho.
- Se a copa alterar depois um leito que a nutrição/admin já gravou no dia, nada é sobrescrito: nasce uma **correção pendente** (só daquele leito, com os
  campos mudados) para a nutrição do setor ou o admin aprovar/recusar no Painel. Para refeições e estoque a regra é a mesma (estoque: só o admin decide).

## 4. Avisos no celular

`GET /api/avisos` retorna avisos não lidos destinados ao perfil autenticado (`copa`, `estoque_cozinha` ou `estoque_almox`), criados depois do cadastro da conta, e `POST /api/avisos/lidos {ids}` registra a leitura por usuário. A página mostra um
**popup ao entrar** e confere de novo a cada 60 s enquanto está aberta (e ao voltar para a aba), com vibração. O emissor pode selecionar um ou mais destinatários: Copa, Cozinha ou Almoxarifado. O filtro de setor aplica-se somente às contas da Copa. **Notificação do sistema** (barra do
celular) só funciona se o navegador permitir, o que exige HTTPS; em `http://IP` Chrome/Safari bloqueiam. Notificação com o app fechado pede HTTPS + Web Push
(**não feito**). Aviso em texto livre: `POST /api/nutri/avisos {texto, id_setor?, perfis_destino: ["copa", "estoque_cozinha", "estoque_almox"]}`. O campo `perfis_destino` aceita um ou mais perfis; quando omitido, o destino padrão permanece sendo a Copa para compatibilidade.

## 5. Contagem de refeições

- Conferidas hoje: **almoço e jantar** (`refeicoes_cfg.ativa`). O admin pode habilitar outras (desjejum, colação, lanche, ceia) na aba Cadastros, com horário.
- Horário de contagem (relógio do servidor, UTC−3): **almoço 09:00–16:00** (serviço padrão 11:30–13:30 + folga larga), **jantar 16:00–22:00**. A
  nutrição do setor pode mudar o horário do **seu** setor (`janelas`), que prevalece sobre o padrão. Janela não atravessa a meia-noite.
- A copa só conta refeição habilitada e **dentro do horário** (fora dele o campo fica bloqueado e o servidor recusa). Nutrição/admin contam a qualquer hora.
  A contagem recomeça do zero a cada dia.

## 6. Regras que continuam valendo

Copa e estoquistas só gravam no **próprio dia** (data do servidor); formulários de mapa e estoque começam pelo **último valor salvo**; hierarquia de
estoques em `POST /api/estoque/reposicao`: almoxarifado recebe só de `externo`; **cozinha só do almoxarifado**; **copa da cozinha** e, só com a cozinha em
zero naquele item, do almoxarifado (saldo da origem menor que o retirado = movimento `divergente`, avisado no Painel).

## 7. Dados (`mobile.db`)

`usuarios(id, login, nome, perfil, id_setor, salt, senha[PBKDF2], ativo)` · `setores` · `leitos(id_setor, codigo)` · `itens(nome, unidade)` ·
`mapa_dia(data, id_leito, ocupado, acompanhante, dieta, nome, idade_anos, idade_meses, diagnostico, pref_sim, pref_nao, por_usuario, por_perfil, atualizado_em)` ·
`mapa_rascunho(data, id_leito, campos[JSON])` · `refeicoes_cfg(refeicao, ativa, abre, fecha)` · `janelas(id_setor, refeicao, abre, fecha)` ·
`refeicoes_dia(data, id_setor, refeicao, qtd, …)` · `estoque_dia(data, estoque, id_item, qtd, …)` · `movimentos` · `correcoes(tipo, data, chave, rotulo, id_setor, valor_atual, valor_proposto, status)` ·
`avisos(criado_em, tipo[mapa|texto], id_setor, titulo, texto, leitos[JSON], destinatarios_json[JSON])` · `avisos_lidos`. Datas `AAAA-MM-DD`; horas ISO com −03:00; `por_perfil` guarda quem gravou por último.

## 8. API (JSON, `Authorization: Bearer <token>`)

**Compatibilidade versionada:** todas as rotas operacionais já existentes em `/api/...` também podem ser chamadas com o prefixo `/api/v1/...`. Nesta etapa, v1 é um adaptador para os mesmos handlers, validações, permissões e formatos legados; não altera payloads nem cria regras duplicadas. O servidor mantém as rotas antigas para APKs já instalados. Respostas HTTP de rotas operacionais incluem `X-Nutrilab-Api-Version: legacy` ou `v1`. Uma versão não implementada (por exemplo, `/api/v2/...`) é rejeitada com HTTP 426. A versão do aplicativo cliente ainda não é bloqueada por uma matriz mínima.


`GET /api/capabilities` (capacidades públicas do servidor; [contrato](API_CAPACIDADES.md)) · `POST /api/login` · `GET /api/eu|setores|itens|avisos` · `POST /api/avisos/lidos` · `GET|POST /api/mapa` · `GET|POST /api/refeicoes` · `GET|POST /api/estoque` ·
`POST /api/estoque/reposicao` · nutrição e admin: `GET /api/nutri/painel`, `GET /api/nutri/correcoes`, `POST /api/nutri/correcoes/<id> {acao}`,
`POST /api/nutri/publicar {setor, data?, texto?}`, `POST /api/nutri/avisos`, `POST /api/nutri/janelas {setor?, refeicao, abre, fecha}` · admin: `GET|POST /api/admin/usuarios`,
`POST /api/admin/usuarios/<id>`, `POST /api/admin/setores`, `POST /api/admin/itens`, `GET|POST /api/admin/refeicoes`, **`GET /api/admin/exportar?data=`**.
Linhas do mapa: `{id_leito, nome, idade_anos, idade_meses, dieta, diagnostico, pref_sim, pref_nao, acompanhante}`.

## 9. Integração com o desktop (próximo chat)

O desktop entra como **nutricionista** e usa os mesmos endpoints: ao salvar o mapa, `POST /api/mapa` (vira rascunho) e, no botão "atualizar para a copa",
`POST /api/nutri/publicar` — o aviso aos celulares sai automaticamente. Leitura de volta (contagens, estoque, correções): `GET /api/admin/exportar?data=`
(`esquema: 2`). Mapeamento sugerido: `setores`→`Mapa_Setores`, `leitos`→`Mapa_Leitos`, `nome`→`nome_paciente`, `idade_anos/meses`→idem, `pref_sim/pref_nao`→`obs_sim/obs_nao`,
`dieta`→(a decidir: `consistencia`/`via`), `diagnostico`→(a decidir; hoje o desktop tem só flags de doenças), `refeicoes_dia`/`estoque_dia`→tabelas novas.
Em aberto: de onde nascem setores/leitos (hoje, do admin web); banco central definitivo (o `CLAUDE.md` proíbe compartilhar SQLite por rede; aqui só o processo do servidor abre o arquivo).

## 10. Privacidade e limites

- **Decisão de 12/11/2026:** a copa passa a ver nome, idade e, se preenchidos, diagnóstico e preferências. Isso **contraria** a regra do `CLAUDE.md` ("nunca expor
  PEP, diagnóstico ou antropometria a funcionário com permissão apenas de refeições"): atualizar essa linha para abrir a exceção do mapa da copa. Antropometria e PEP continuam fora do mobile.
- A comunicação é **HTTP sem criptografia** (só rede interna): como agora há dados de paciente, usar Wi-Fi fechado/dedicado e, antes de uso amplo, HTTPS.
- Sessões ficam em memória (reiniciar o servidor pede novo login). Sem modo offline.
- **Não feito:** refeição por paciente com aceitação 0/25/50/75/100, conferência de refeições de servidores, notificação com o app fechado, histórico de avisos na tela, exclusão de leitos/itens,
  nutricionista responsável por mais de um setor (hoje: um setor ou todos).

## 11. Commits do branch (todos levam o dia na mensagem)

1–4: primeira entrega (servidor, interface, testes, documentação). 5–8, esta entrega: servidor com nutricionista/copa/rascunho/avisos/horários, interface por perfil,
testes (8, dados sintéticos) e este arquivo.


## Campos estruturados da Copa e modo offline (atualização)

O registro diário mobile preserva, além dos campos legados:

- `sexo` (`H` = Masculino; `M` = Feminino), `cor` (`B` = Branco; `N` = Negro), `consistencia` e `via`;
- características booleanas `dm`, `has`, `laxativa`, `constipante` e `drc`;
- `suplementos_json`, com uma lista de suplementos por paciente/leito.

Cada suplemento contém `id_suplemento`, `nome`, `modulo`, `ml_oferta`, `agua_ml`, `refeicoes`, `ofertas_dia`, `qtd_dia`, `batido_fruta` e `unidade`. O volume diário é calculado como `ml_oferta × quantidade de refeições selecionadas`; a água adicional fica separada desse total.

**Permissões da suplementação:** somente o perfil `admin` pode cadastrar ou alterar fórmula, volume inicial, meta por oferta, data de início, acréscimo diário, água adicionada, refeições de oferta e opção de fruta. Copa e Nutrição recebem os dados publicados em modo de consulta; a Copa visualiza nome, volume atual, água adicionada, refeições e opção de fruta, mas não recebe controles de edição. O servidor ignora tentativas de alteração desses dados por perfis diferentes de `admin` e preserva a prescrição do mesmo paciente; ao liberar o leito ou registrar outro paciente, a prescrição anterior não é transferida.

O endpoint autenticado `GET /api/suplementos` fornece o catálogo ativo do banco mobile. O painel de integração do desktop sincroniza esse catálogo com `Mapa_Suplementos` ao ser aberto e antes de enviar o mapa à Copa.

### Menu do Dia publicado no mobile

A integração desktop disponibiliza `integracao_mobile.publicar_menu_dia(db, mobile_db, data, refeicao=None)`. Ela publica snapshots por data/refeição no banco do servidor, incluindo categoria, porções previstas, ficha vinculada, ingredientes, modo de preparo, etapas e imagens incorporadas. Uma publicação sem alterações não regrava a versão; uma refeição sem preparações é publicada como lista vazia.

O mobile consulta `GET /api/menu-dia?data=AAAA-MM-DD`. A aba Menu do Dia está disponível para Copa, Nutrição, Administração e Cozinha. A resposta GET usa o cache offline já existente. A Copa consulta o cardápio publicado, sem editar o conteúdo no aparelho.



O APK inclui uma cópia local de `mobile/static/index.html`. Se o servidor não responder, a interface é carregada dessa cópia usando a URL do servidor como origem, para manter as mesmas rotas `/api`.

- Respostas GET bem-sucedidas são armazenadas localmente.
- No Android, cache, perfil, credencial offline e fila são cifrados com AES-GCM usando uma chave do Android Keystore.
- Depois do primeiro login online, o APK guarda um verificador local PBKDF2 com salt; não guarda a senha em texto. Sem rede, o login exige a mesma conta e senha já validadas naquele aparelho. O cadastro de outro usuário ou de outro servidor exige conexão.
- Respostas de autenticação negadas pelo servidor (por exemplo, senha incorreta ou conta desativada) não liberam o modo offline: o fallback é restrito a falha real de conexão.
- Após a abertura, o aplicativo pré-carrega em segundo plano os mapas do dia de todos os setores liberados ao usuário; para Administração e Almoxarifado, também guarda o saldo do almoxarifado e, para Administração, a lista de pedidos pendentes e os prazos médios. Isso permite ocupar leitos já existentes e registrar entradas de produtos sem rede, sem travar a tela inicial.
- POSTs que falham por ausência de conexão entram numa fila local; a tela continua usando os snapshots anteriores e atualiza localmente o mapa e os saldos de estoque que forem alterados por operações pendentes.
- Recebimentos e entradas de produtos no almoxarifado ficam visíveis no saldo local e marcados como pendentes. Novos pacientes podem ser registrados em leitos já existentes no mapa armazenado no aparelho; o envio ao servidor ocorre quando a rede autorizada volta.
- Ao detectar o servidor novamente na rede permitida, o aplicativo tenta sincronizar a fila primeiro e depois atualiza os mapas de todos os setores acessíveis e os dados do almoxarifado. Os mapas/estoques com operações ainda pendentes não são sobrescritos pelo pré-carregamento remoto. Quando o último token ainda estiver válido, a sincronização pode começar automaticamente; se a sessão tiver expirado, é necessário autenticar online novamente.
- Antes do envio, o aplicativo compara o mapa atual do servidor com a base local salva para indicar possíveis conflitos. O servidor continua aplicando suas regras de autorização e correção/aprovação.

**Limites e segurança:** o primeiro acesso a cada servidor e a vinculação de um novo usuário exigem conexão. A credencial offline só permite abrir os dados locais já armazenados naquele aparelho; não cria sessão no servidor nem permite enviar alterações por conta própria. Se o token expirar, a fila permanece guardada até um novo login online da mesma conta. O modo offline deve ser validado no APK instalado, em diferentes aparelhos e condições de rede. O cache local contém dados clínicos e deve ser usado apenas em aparelho institucional protegido por bloqueio de tela; o APK desativa backup Android (`allowBackup=false`).


## 12. Movimentações para análise de consumo e custo

A versão atual do mobile conserva, em cada movimento, o identificador do item, usuário, preço unitário e custo no momento da transferência quando o produto tiver preço cadastrado. Em bancos antigos, a migração acrescenta os campos sem apagar as movimentações existentes; registros antigos permanecem sem snapshot de preço.

- `GET /api/itens` inclui `preco_unitario`, `embalagem_qtd` e `embalagem_un`.
- `POST /api/admin/itens` e `POST /api/admin/itens/<id>` permitem cadastrar/alterar o preço por unidade de estoque e o conteúdo de embalagem.
- O registro de movimentação (`movimentos`) passa a guardar `preco_unitario_snapshot` e `custo_snapshot`. Alterar o preço atual do produto não altera os snapshots já gravados.
- A integração desktop `importar_movimentos_cozinha(db,mobile_db,inicio,fim)` importa por intervalo, mantendo `(data,id_mobile)` como chave idempotente e preservando item, usuário, preço e custo. Repetir a importação do mesmo período atualiza a mesma linha e não duplica movimentos.
- O relatório de consumo analisa apenas transferências com origem `almox` e destino `cozinha`. A transferência posterior `cozinha` → `copa` é exibida no histórico geral, mas não é contada novamente como retirada original de ingredientes.

### Interpretação

A primeira fase mede **retiradas**, não consumo efetivo. Cada retirada pode ser distribuída manualmente entre uma preparação esperada, uso geral/não identificado e perda. As quantidades alocadas são limitadas ao total da retirada, e as revisões anteriores são mantidas.

As médias apresentadas incluem:
- quantidade total retirada e média por dia corrido no período;
- média por dia com retirada e intervalo médio entre datas de retirada;
- quantidade associada e pendente de destinação;
- custo com preço histórico quando disponível; preço atual de produto antigo sem snapshot é indicado como estimativa;
- média por execução e por porção prevista, somente quando as porções foram informadas.

O sistema não chama uma quantidade de consumo efetivo sem inventário físico/conciliação. Estoque inicial, entradas, transferências para copa, perdas/devoluções e estoque final deverão ser conciliados em etapa subsequente.

A tela **Histórico da produção** no desktop importa automaticamente, antes da consulta, os registros mobile do período selecionado. A importação preserva o nome/categoria do snapshot, substitui cubas somente quando o registro mobile é mais recente e não cria movimentações de estoque. Se a preparação de origem não existir mais no banco desktop, o registro é mantido no mobile e contabilizado como ignorado na importação.


## Imagens e orientações disponíveis sem rede

- As três imagens das escalas clínicas, os dois SVGs ilustrativos (`diluicao.svg` e `frutas.svg`) e as três ilustrações de preparo são incluídos nos assets do APK. O aplicativo os serve diretamente do armazenamento local, inclusive quando a conexão cai durante a visita.
- Os builds local e de CI verificam se as seis imagens incluídas no APK correspondem aos arquivos de `mobile/static`. A versão do APK é 1.0.5; a versão funcional independente do servidor HTTP é 1.2.0.
- As imagens que o administrador envia pelo editor continuam persistidas nos blocos da orientação no servidor. No login e na reconexão, `GET /api/orientacoes` é pré-carregado no cache local cifrado do Android, incluindo imagens e legendas. Materiais já recebidos podem continuar sendo exibidos sem Wi-Fi.
- As três ilustrações fixas de preparo agora integram os blocos da orientação permanente de diluição. A migração só acrescenta esses blocos quando a orientação padrão não foi personalizada; não substitui imagens ou textos editados pelo administrador.
- O editor mantém os caminhos de imagens locais ao reabrir e salvar uma orientação. Quando uma imagem é substituída por um novo upload, o novo arquivo passa a ser armazenado como bloco da orientação.
- As quebras de linha literais encontradas nos textos iniciais sobre fibras e diabetes foram corrigidas para parágrafos normais, sem alterar a orientação técnica.
