# ADR-0009 — Fechamento diário, intercâmbio XLSX e arquivamento institucional

- **Estado:** Aceita para orientar a implementação; implantação operacional depende da infraestrutura e aprovação do hospital.
- **Data:** 13/12/2026 (America/Recife)
- **Escopo:** importação de planilhas NutriLab, fechamento diário documental e retenção institucional pretendida de 20 anos.

## Contexto e decisões confirmadas

1. O destino de arquivamento será um **servidor próprio do hospital**. O NutriLab continuará operando com seu banco local; não será permitido abrir/compartilhar o SQLite diretamente por pasta de rede.
2. O pacote institucional conterá o relatório gerencial e **todas as informações clínicas e evoluções nutricionais do dia**, incluindo os dados necessários para contextualizar os registros e auditoria.
3. A retenção pretendida é de **20 anos**, contados conforme política documental formal do hospital. O prazo, eventos que iniciam/interrompem a contagem, bloqueios legais e descarte final devem ser aprovados pelo responsável institucional e jurídico/encarregado LGPD.
4. A exportação XLSX do NutriLab deverá ser reimportável. O formato terá versão explícita, IDs estáveis e metadados técnicos. A importação permitirá selecionar data de destino e mapear setores/categorias de destino, exibindo prévia e conflitos antes de qualquer gravação.
5. O fechamento será uma fotografia consistente e identificável dos dados. Correções posteriores gerarão **retificações versionadas**, vinculadas ao fechamento original; não sobrescreverão nem apagarão o pacote anterior.

## Arquitetura de referência

### A. Importação XLSX

- Usar o XLSX gerado pelo NutriLab como formato de intercâmbio versionado, não como substituto do banco de dados.
- Incluir metadados e identificadores estáveis de entidade (hospital/instância, setor, leito, paciente quando aplicável, categoria, item e registro), data de origem, versão do esquema e IDs de origem.
- Preservar a planilha legível para humanos e incluir uma área técnica de dados portáveis, preferencialmente em aba oculta protegida contra edição acidental. A proteção da aba não é considerada controle de segurança.
- Importar em modo de prévia: arquivo, versão, data de origem, data de destino, categorias/setores reconhecidos, registros novos, possíveis atualizações, conflitos e rejeições.
- Mapear IDs de origem para IDs locais; nunca presumir que IDs autoincrementais de dois bancos distintos sejam equivalentes.
- Validar todos os valores, referências, datas, unidades, limites, integridade estrutural e versão. Rejeitar macros, conteúdo externo e fórmulas em campos de dados importáveis; tratar o arquivo como entrada não confiável.
- Não sobrescrever silenciosamente registros existentes. A gravação será transacional, com backup anterior, relatório do resultado e trilha de auditoria. A substituição, quando permitida, exigirá confirmação explícita e política específica por entidade.
- O primeiro escopo de importação deve cobrir os formatos de exportação do próprio NutriLab com contrato conhecido. Planilhas antigas ou alteradas manualmente terão modo de compatibilidade limitado e relatório de validação, sem inferência silenciosa.

### B. Serviço de fechamento diário

- Criar um serviço independente da interface para consolidar dados por data, com transação/leitura consistente e carimbo temporal com fuso hospitalar.
- O contrato do fechamento deve ter versão e incluir, conforme os dados efetivamente existentes: identificação institucional e setores; cardápios, refeições e fichas; valores nutricionais e sua natureza (planejado, calculado, servido ou observado); mapa de leitos; registros e evoluções clínicas; suplementos; indicadores e dados que originam os gráficos; estoque inicial/final; entradas, saídas, perdas, ajustes e estornos; custos; ocorrências e auditoria.
- Distinguir ausência de registro, zero, não aplicável e dado não aferido. Não transformar estimativas em medições nem recalcular silenciosamente dados históricos.
- Preservar IDs, datas, unidades, origem, autoria e timestamps. Incluir dados completos no arquivo clínico restrito, sem reduzir o conteúdo clínico confirmado pelo usuário.
- Gerar PDF paginado e pesquisável como documento de leitura; XLSX com abas normalizadas para análise; JSON versionado como representação estruturada canônica; CSV de auditoria; manifesto de integridade.
- Gráficos devem ser reproduzíveis a partir das tabelas que os originam. O PDF e o XLSX são representações; o JSON versionado preserva a estrutura integral do fechamento.

### C. Pacote e integridade

Estrutura lógica do pacote (pode ser entregue como diretório ou ZIP assinado):

```text
NUTRILAB_<hospital>_<AAAA-MM-DD>_<fechamento-id>/
  Relatorio_Diario.pdf
  Dados_Completos.xlsx
  fechamento.json
  auditoria.csv
  manifesto.json
  assinatura/
```

- O manifesto registra UUID do fechamento, versão do esquema, instituição, data de competência, intervalo temporal, data/hora de geração, versão do NutriLab, contagens por seção, arquivos, tamanhos, MIME types e SHA-256.
- Assinar digitalmente o manifesto/pacote com chave institucional protegida no servidor. A chave privada não será embutida no executável nem armazenada no banco local.
- Verificar hashes e assinatura após upload, em verificações periódicas e antes de qualquer restauração/exportação.
- A assinatura comprova integridade/autoria técnica do pacote, não substitui assinatura profissional ou aprovação formal do hospital quando estas forem exigidas.

### D. Servidor hospitalar e transporte

- O desktop envia o pacote por API autenticada via HTTPS/TLS; nunca grava diretamente em compartilhamento SMB/NFS e nunca compartilha o arquivo SQLite.
- O servidor recebe em área temporária, valida autenticação, autorização, tamanho, versão, assinatura/hash e estrutura; só então confirma e move para armazenamento definitivo.
- Cada envio usa UUID/idempotency key. Reenvios após falha de rede não criam duplicatas. A resposta do servidor inclui ID de arquivamento, hash confirmado, data/hora e estado.
- Fila local persistente com estados: pendente, enviando, confirmado, falha recuperável e falha permanente. Retentativas com backoff; falha de rede não bloqueia o uso clínico e não é apresentada como arquivamento concluído.
- O servidor aplica RBAC, menor privilégio, autenticação individual, trilha de auditoria, criptografia em repouso, segregação de ambiente, monitoramento e gestão de chaves.
- O armazenamento definitivo deve oferecer retenção imutável/WORM ou mecanismo institucional equivalente, bloqueio contra exclusão/alteração durante a retenção e cópias independentes em domínios de falha distintos.
- Prever teste de restauração, verificação de integridade, monitoramento de capacidade, migração de mídia/formato e renovação de certificados/chaves durante todo o período.

## Estados do fechamento

- **Em andamento:** dados do dia podem ser atualizados normalmente.
- **Fechado localmente:** fotografia consistente gerada, com ID, versão e manifesto; ainda pode estar pendente de envio.
- **Arquivado no servidor:** servidor confirmou recepção e integridade e devolveu identificador institucional.
- **Retificado:** nova versão complementar vinculada ao fechamento original, com justificativa, autor e data; versão anterior permanece preservada.
- **Falha de arquivamento:** erro visível e pacote preservado na fila local, sem indicar sucesso.

O fechamento local e o arquivamento remoto são estados diferentes. A interface nunca exibirá “arquivado” antes da confirmação do servidor.

## Segurança, privacidade e governança

- Dados clínicos são dados pessoais sensíveis. Aplicar LGPD, política de segurança da informação, controle de acesso por função, necessidade de acesso, registro de operações e resposta a incidentes.
- O relatório e o XLSX completos terão o mesmo nível de proteção do JSON clínico; não são documentos desidentificados.
- Não incluir dados clínicos em logs técnicos, telemetria ou mensagens de erro. Logs operacionais usarão IDs de correlação e códigos de erro.
- Definir formalmente controlador, operador, encarregado, perfis de acesso, base legal, finalidade, prazo, bloqueio por litígio/ordem legal, procedimento de descarte e auditoria com o hospital.
- O prazo de 20 anos não deve ser tratado como garantia automática de conformidade: deve ser validado com a política de prontuário, arquivo e legislação aplicável ao hospital.
- Recuperação deve ser testada periodicamente; manter cópia no mesmo volume/dispositivo não constitui redundância.

## Plano de implementação em PRs

1. **Contrato de intercâmbio XLSX e importação:** versão do formato, metadados/IDs estáveis, leitura segura, prévia, mapeamento de data/categorias, validação, conflitos e testes de round-trip.
2. **Serviço de fechamento e snapshot:** consolidação consistente e versionada das fontes clínicas, refeições, estoque, custos e auditoria; sem interface gráfica acoplada.
3. **Exportadores documentais:** PDF institucional e XLSX multiabas; JSON canônico, gráficos e manifesto/hash.
4. **Tela de fechamento no painel:** seleção de data, prévia, validação, geração, estados e histórico de versões/retificações.
5. **API do servidor hospitalar:** autenticação, autorização, ingestão idempotente, validação e confirmação; especificação OpenAPI e testes com servidor simulado.
6. **Fila offline e cliente de envio:** persistência, retentativas, retomada, verificação da confirmação e observabilidade sem dados clínicos nos logs.
7. **Armazenamento de longo prazo:** imutabilidade, criptografia, chaves institucionais, cópias independentes, retenção, auditoria e restauração.
8. **Homologação:** testes de carga, falha de rede/energia, duplicidade, corrupção, restauração, permissões, acessibilidade, compatibilidade de versões e validação institucional.

Cada PR deverá partir da `main` atual, ter escopo delimitado, testes de regressão e CI completo. Nenhuma PR será mesclada com verificações pendentes ou falhando. O endpoint real, certificados, credenciais e política de retenção dependem de informações e provisionamento do hospital; não serão inventados nem incluídos no repositório.

## Critérios de aceite globais

- Reimportar um XLSX emitido pelo NutriLab preserva o conteúdo suportado e permite remapear data/setor/categoria com prévia e sem sobrescrita silenciosa.
- A importação é idempotente quando reexecutada com a mesma chave/arquivo, ou exige resolução explícita quando há conflito.
- O fechamento representa um único snapshot coerente e mantém rastreabilidade de origem.
- PDF, XLSX e JSON concordam quanto aos totais e contagens; gráficos são derivados de dados exportados.
- Hashes/assinatura são verificados e o servidor confirma o arquivamento somente após persistência validada.
- Queda de rede não perde o pacote nem marca envio como concluído; reenvio não duplica arquivamentos.
- Retificações preservam as versões anteriores.
- A restauração de uma amostra arquivada é demonstrada em ambiente de teste.
