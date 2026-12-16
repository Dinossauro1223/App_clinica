# Cliente HTTP para a API operacional

**Módulo:** `mobile/api_client.py`  
**Contrato:** API operacional v1 (`/api/v1`)  
**Dependências:** biblioteca padrão do Python

## Objetivo desta etapa

Disponibilizar uma camada HTTP reutilizável para que desktop e ferramentas técnicas possam conversar com o servidor pelo contrato público, sem importar funções internas de `mobile.servidor` nem abrir o banco SQLite operacional.

Esta entrega prepara a migração; **não troca ainda a sincronização do mapa do desktop**. O fluxo atual documentado em [INTEGRACAO_DESKTOP.md](INTEGRACAO_DESKTOP.md) permanece ativo até que cada operação de sincronização seja migrada e validada ponta a ponta.

## Uso básico

```python
from mobile.api_client import ClienteAPI

api = ClienteAPI(
    "http://127.0.0.1:8765",
    timeout=5,
    cliente="desktop",
    versao_cliente="1.4.0",  # opcional; não é a versão da API
)

capacidades = api.capacidades()  # GET /api/v1/capabilities
sessao = api.login("usuario", senha)  # POST /api/v1/login
usuario = api.usuario_atual()  # GET /api/v1/eu, com Bearer token
api.encerrar_sessao()  # descarta o token local
```

As rotas informadas ao cliente são relativas à raiz v1: `api.get("eu")`, `api.post("mapa", dados)`. O módulo não oferece caminho para acessar diretamente o banco do servidor.

## Segurança e comportamento

- O token recebido no login fica somente no atributo privado da instância, em memória. Não é gravado em arquivo, banco, configuração ou log.
- `encerrar_sessao()` descarta o token local. A sessão remota continua submetida à expiração e às regras do servidor.
- Senhas e tokens não são incluídos nas mensagens de exceção geradas pelo cliente.
- O cliente não repete POSTs automaticamente. Para operações mutáveis, o chamador deve gerar um identificador estável e reutilizá-lo no reenvio por meio de `operation_id`.
- O cliente aceita somente HTTP(S), a origem do servidor e rotas da API v1. Não aceita credenciais embutidas na URL, query string na origem nem caminhos externos.
- O cliente não substitui TLS, VPN, controle de rede, autenticação ou autorização do servidor. Para tráfego fora do próprio computador, usar uma conexão protegida pela infraestrutura de rede aprovada pelo hospital.
- O cliente envia `X-Nutrilab-Client` e, quando conhecida, `X-Nutrilab-Client-Version`. Nesta etapa o servidor ainda não usa esses cabeçalhos para autenticação, autorização ou negociação; são metadados preparatórios, não credenciais nem permissões.

## Tratamento de erros

- `ErroAPI`: resposta HTTP recusada; expõe `status`, `mensagem` e o objeto JSON de erro.
- `ErroTransporte`: falha de conexão ou timeout.
- `ErroRespostaAPI`: resposta recebida sem JSON válido.
- `ValueError`: entrada local inválida, rota não permitida ou corpo acima do limite HTTP de 900 KB.

## Escopo não migrado

A sincronização automática, leitura de propostas, aprovação/recusa, publicação do mapa, importação de refeições/estoque e operações administrativas ainda utilizam a integração local atual. Elas não devem ser trocadas por chamadas HTTP até que a autenticação interativa do desktop, permissões por operação, idempotência, conflitos e fluxo offline estejam cobertos por testes de ponta a ponta.

## Testes

`tests/test_mobile_api_client.py` cobre formação de URLs v1, identificação do cliente, login e uso do Bearer token, descarte de sessão, idempotência explícita, limites de payload, validação de origem/rota e tradução de erros. Os testes usam respostas simuladas e não dependem de aparelho, rede externa ou servidor em execução.

## Sessão administrativa do desktop

`mobile/desktop_api_session.py` encapsula o login administrativo e a vida útil do cliente HTTP. A classe `SessaoDesktopAPI` consulta as capacidades, exige suporte a v1, autentica e valida que o perfil seja `admin`. O token permanece no objeto `ClienteAPI` em memória e é apagado ao desconectar. O único dado persistido em `Mapa_Config` é a origem HTTP do servidor (`desktop_api_url`); login, senha e token não são gravados. Uma tentativa de reconexão inválida não derruba uma sessão administrativa válida que já esteja ativa.

Os testes usam servidor e banco sintéticos e cobrem login válido, perfil Copa recusado, senha inválida, troca de sessão, logout e ausência de credenciais persistidas.

## Outbox durável do desktop

O módulo `mobile/desktop_http_outbox.py` persiste payloads e identificadores de operação no banco clínico local antes de cada POST. Reenvios usam o mesmo `X-Nutrilab-Operation-Id`; a fila ordena as operações por `rowid`, a sequência real de inserção SQLite, evitando inversões em envios criados no mesmo segundo. Tokens e credenciais não são persistidos. O cliente HTTP não repete chamadas sozinho; a camada de integração consulta a fila e confirma a operação após validar a resposta. Detalhes: [DESKTOP_HTTP_OUTBOX.md](DESKTOP_HTTP_OUTBOX.md).

## Primeira integração de mapa e catálogo

`mobile/desktop_http_sync.py` recebe uma instância autenticada do cliente e executa o envio do catálogo ativo e do mapa completo por setor. Antes do POST, grava o payload e o `operation_id` em `Mobile_HTTP_Operacoes`; quando a resposta se perde, o reenvio reutiliza a mesma identidade. Após o POST, consulta novamente o mapa por HTTP e só atualiza `Mobile_Visto`/`Mobile_Enviado` quando a assinatura recebida corresponde ao estado enviado. O envio do mapa usa `POST /api/v1/admin/desktop/mapa/sincronizar`, e o catálogo usa `POST /api/v1/admin/desktop/suplementos/sincronizar`.

A função de serviço já tem testes HTTP ponta a ponta com banco e servidor sintéticos. A tela do desktop ainda não foi conectada a esse serviço, e a sincronização automática em segundo plano permanece no fluxo legado até que exista uma sessão administrativa interativa na interface.

## Outbox durável do desktop

O módulo `mobile/desktop_http_outbox.py` persiste operações POST antes do envio, mantém o mesmo `X-Nutrilab-Operation-Id` entre tentativas e ordena a fila pela sequência real de inserção do SQLite. O payload é removido da fila ativa após confirmação ou rejeição. Detalhes: [DESKTOP_HTTP_OUTBOX.md](DESKTOP_HTTP_OUTBOX.md).
