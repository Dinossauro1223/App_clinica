# Recebimento e revisão HTTP no desktop

**Módulo:** `mobile/desktop_http_receive.py`  
**Contrato:** API operacional v1  
**Banco remoto:** acessado somente por HTTP; o desktop não abre `mobile.db`.

## Consulta do snapshot

`receber_snapshot_http(db, api, data)` consulta `GET /api/v1/admin/exportar?data=AAAA-MM-DD`. A resposta deve anunciar esquema 4 e conter as listas de mapa, setores, leitos, correções pendentes, refeições e estoque esperadas pelo adaptador de domínio.

O serviço atualiza somente os caches auxiliares locais de refeições, estoque e movimentos. Em seguida, chama a comparação de propostas já usada pela integração clínica. Nenhuma proposta de mapa é aplicada automaticamente: a lista volta para a interface, que continua responsável por exibir as diferenças e aguardar a decisão explícita do nutricionista.

Antes da nova leitura, a função tenta retomar decisões remotas que ficaram pendentes no outbox.

## Aprovação e recusa

`decidir_propostas_http(db, api, propostas, "aprovar"|"recusar")` diferencia dois tipos de proposta:

- Correção criada pela Copa: a decisão é enviada para `POST /api/v1/nutri/correcoes/{id}`.
- Diferença comum entre snapshots, sem ID de correção: a alteração é aplicada/ignorada somente no banco local, sem fabricar uma decisão remota.

Para correções, o serviço grava no outbox, antes do POST, o ID, a ação e a proposta necessária para completar a operação local. O payload fica no banco clínico local do desktop até a decisão ser concluída; não é enviado a logs. O mesmo `X-Nutrilab-Operation-Id` é reutilizado em todas as tentativas.

A ordem é intencional: primeiro o servidor confirma a decisão; depois o desktop aplica ou registra como vista a proposta localmente. Se a rede cair após o servidor decidir, a operação permanece na fila. Na retomada, o cliente reenvia o mesmo ID. Quando o servidor responde 404 porque a decisão já foi feita em outro painel, o serviço consulta os estados aprovada/recusada e só continua se a decisão remota coincidir com a ação escolhida.

Se outro usuário decidiu com ação oposta, a operação é rejeitada como conflito e o mapa local não é alterado. Se a aprovação remota ocorreu, mas a gravação local falhou, o payload permanece pendente para completar a parte local na próxima tentativa.

## Segurança e limites

A rota de exportação e as rotas de correção exigem autenticação e perfil autorizado. A sessão é fornecida por `SessaoDesktopAPI`; o módulo não guarda tokens nem credenciais.

A camada ainda reutiliza `integracao_mobile.py` para regras de comparação, mapeamento e gravação clínica local. Ela não importa funções internas de `mobile.servidor` para acessar banco remoto, nem abre o arquivo SQLite do servidor.

Esta entrega fornece o serviço HTTP e os testes ponta a ponta. A tela `Mobile (copa)` já chama o serviço nos botões `Verificar`, `Aplicar marcados` e `Ignorar marcados` quando há sessão Administrador HTTP ativa. Sem sessão, mantém o caminho legado. Refeições e estoque são importados para caches locais a partir do mesmo snapshot; seus fluxos de escrita e autorização permanecem em migração separada.

## Testes

`tests/test_mobile_desktop_http_receive.py` usa bancos e servidor sintéticos. Cobre consulta sem acesso direto ao banco remoto, ausência de aplicação automática, aprovação e recusa, resposta perdida após decisão no servidor, retomada com ID estável e conflito com decisão oposta feita no painel web.
