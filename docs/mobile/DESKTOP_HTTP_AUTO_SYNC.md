# Sincronização automática HTTP do desktop

**Módulo:** `mobile/desktop_http_auto_sync.py`  
**Agendador:** `main.py`, intervalo de 30 segundos  
**Transporte:** API operacional v1  
**Autenticação:** sessão Administrador mantida em memória por `SessaoDesktopAPI`.

## Fluxo

Quando o objeto principal do aplicativo contém uma sessão HTTP conectada, o worker periódico chama `sincronizar_automaticamente_http(db, api, data)`. A função:

1. envia o catálogo ativo e snapshots completos de mapa por setor via `mobile/desktop_http_sync.py`;
2. compara assinaturas antes de enfileirar; setores sem mudanças são confirmados localmente sem novo POST;
3. retoma operações pendentes do outbox com o mesmo `X-Nutrilab-Operation-Id`;
4. recebe o snapshot por `GET /api/v1/admin/exportar`, atualiza caches auxiliares de refeições/estoque/movimentos e calcula propostas para revisão;
5. devolve contadores de envio, confirmação, divergências e propostas pendentes para os indicadores do desktop.

## Revisão clínica

A sincronização periódica não aprova nem recusa correções e não aplica propostas ao prontuário. Correções remotas que já possuam uma decisão pendente de envio são retomadas com idempotência; novas propostas ficam aguardando a revisão humana na tela `Mobile (copa)`.

## Sessão e compatibilidade

O agendador lê `self._sessao_api_mobile`, a instância de `SessaoDesktopAPI` compartilhada pela janela Mobile. Com sessão ativa, erro HTTP é registrado e não há fallback silencioso para abrir o banco operacional do servidor.

Sem sessão HTTP ativa, o código mantém temporariamente a sincronização legada, para preservar o funcionamento de instalações ainda não conectadas. Essa compatibilidade será removida somente após a migração completa de todos os fluxos e a definição do modo de autenticação/implantação do servidor.

## Testes

`tests/test_mobile_desktop_http_sync.py` cobre envio idempotente sem POST repetido para snapshot idêntico e sincronização automática ponta a ponta usando servidor e bancos sintéticos, com bloqueio de acesso direto ao banco remoto.

`tests/test_mobile_main_auto_sync_http.py` valida o roteamento do agendador: sessão Administrador ativa prioriza o serviço HTTP, o fallback local permanece condicionado à ausência de sessão e a execução continua no worker.
