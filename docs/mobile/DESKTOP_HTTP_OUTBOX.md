# Outbox durável do desktop para operações HTTP

**Módulo:** `mobile/desktop_http_outbox.py`  
**Armazenamento:** banco clínico local do desktop (`clinica.db`)  
**Não armazena:** senha, token Bearer, cabeçalhos de autenticação ou cookies.

## Por que existe

Uma chamada HTTP pode chegar ao servidor e ter sua resposta perdida por queda de rede. Se o desktop gerar um identificador novo ao repetir o POST, o servidor poderá executar a mesma operação novamente e, por exemplo, criar um segundo aviso para a Copa.

O outbox grava o payload e um `operation_id` no banco clínico **antes** do envio. Uma tentativa seguinte recupera a mesma operação e usa o mesmo `X-Nutrilab-Operation-Id`. O servidor responde com a confirmação já registrada, sem duplicar os efeitos da operação.

## Estados

| Estado | Significado |
|---|---|
| `pendente` | Payload ainda não foi confirmado pelo servidor; pode ser reenviado com o mesmo ID. |
| `confirmada` | Servidor confirmou a operação; payload é apagado da fila e apenas um resumo da resposta é mantido. |
| `rejeitada` | Erro não recuperável, como falta de autorização ou dados inválidos; payload é apagado e a operação não volta à fila automática. |

A fila mantém a ordem de criação. Uma nova operação diferente para a mesma chave não substitui a operação anterior ainda pendente: ambas permanecem enfileiradas e deverão ser processadas em ordem.

## Campos persistidos

`Mobile_HTTP_Operacoes` registra identificador, tipo, chave lógica, fingerprint SHA-256 do JSON canônico, payload enquanto pendente, resposta resumida, estado, datas, contador de tentativas e código técnico curto do último erro.

O módulo rejeita JSON com NaN/Infinity, limita o payload a 2 MB e a resposta resumida a 100 KB. Mensagens de exceção livres não são armazenadas; somente códigos curtos como `timeout_conexao` ou `http_503`.

## Ciclo de uso

1. Montar o payload completo e validado.
2. Chamar `enfileirar(...)` e guardar o identificador retornado.
3. Enviar o POST com esse mesmo ID em `X-Nutrilab-Operation-Id`.
4. Se houver falha de transporte ou resposta incerta, registrar uma tentativa e manter o item pendente.
5. Só depois de uma confirmação válida do servidor, chamar `confirmar(...)`.
6. Erros definitivamente não recuperáveis podem usar `rejeitar(...)`; o payload será removido da fila ativa.

O módulo não faz chamadas HTTP, não escolhe quando uma operação deve ser repetida e não substitui a revisão humana. A interface e a camada de integração decidem a estratégia de tentativa e a apresentação de pendências.

## Privacidade

Payloads pendentes podem conter dados clínicos necessários para concluir uma sincronização. Eles ficam no mesmo banco clínico local já utilizado pelo desktop, não são enviados para logs e são removidos da fila ativa após confirmação ou rejeição. O módulo nunca persiste credenciais ou tokens do servidor.

A primeira integração do outbox ao envio HTTP do mapa e do catálogo está em `mobile/desktop_http_sync.py`. A sincronização por HTTP exige uma sessão administrativa em memória. A tela desktop ainda será conectada em etapa posterior; esta implementação de serviço é testada com servidor e dados sintéticos, mas não ativa envios em segundo plano.

## Testes

`tests/test_mobile_desktop_http_outbox.py` cobre reutilização de ID pendente, preservação de versões diferentes da operação, contador de tentativas, confirmação e remoção do payload, rejeição, fingerprint e validações de tamanho/JSON. `tests/test_mobile_desktop_http_sync.py` cobre o reenvio após perda de resposta, com a mesma identidade de operação e sem duplicar aviso.

O outbox também é usado pelo serviço `mobile/desktop_http_receive.py` para decisões de correções. Nesse caso, o payload pendente inclui ID, ação e proposta clínica necessária para terminar a alteração local após a confirmação remota. O payload permanece somente no banco clínico local e é removido da fila ativa depois de a decisão remota e a etapa local serem concluídas. Respostas HTTP perdidas são retomadas com o mesmo operation ID; decisões opostas efetuadas em outro painel são marcadas como conflito.
