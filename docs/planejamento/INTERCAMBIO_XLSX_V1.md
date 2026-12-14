# Intercâmbio XLSX NutriLab — contrato v1

## Objetivo

Permitir que um XLSX exportado pelo NutriLab seja reconhecido e preparado para
importação em outra data e em setores/categorias de destino, sem presumir que
IDs autoincrementais de bancos diferentes sejam equivalentes.

## Conteúdo do arquivo

A aba de apresentação continua sendo a aba principal e legível. A exportação
adiciona a aba técnica `_NutriLab_Intercambio`, marcada como `veryHidden`,
com:

- identificação do contrato `nutrilab.mapa.interchange`;
- versão explícita do esquema;
- data de origem e instante de exportação;
- quantidade de linhas;
- IDs de origem do setor, leito e registro;
- JSON integral do leito e do registro exportado.

A aba oculta é apenas uma proteção contra edição acidental. Não é criptografia
nem controle de acesso. O XLSX continua contendo dados clínicos e deve receber
o mesmo nível de proteção do prontuário.

## Regras de importação

1. Aceitar somente `.xlsx`; macros, vínculos externos, arquivos inválidos,
   arquivos excessivos e versões de contrato desconhecidas são rejeitados.
2. A prévia exige data de destino em ISO e mapeamento explícito de cada setor
   e leito de origem para seus destinos. O código do leito é exibido para
   desambiguação, mas não é usado como vínculo automático.
3. IDs de paciente, registro, leito e suplemento são mantidos apenas como
   referências de origem; não são reutilizados como IDs do banco de destino.
   O identificador do paciente é destacado para permitir vínculo explícito
   posterior, e os vínculos de suplemento precisam ser resolvidos no catálogo
   local.
4. Campos de categoria/módulo, inclusive o módulo de cada suplemento, podem
   ser remapeados sem alterar o arquivo. Os snapshots nutricionais dos
   suplementos são preservados mesmo quando o ID local é descartado.
5. A prévia não grava dados. A persistência transacional, backup anterior,
   conflitos, idempotência e trilha de auditoria serão implementados na etapa
   seguinte, junto da interface de confirmação.
6. Não há inferência automática para planilhas antigas ou editadas manualmente.

## API do módulo

- `anexar_payload_portatil(workbook, linhas_mapa, data_iso, setor_nome)`
- `carregar_payload_portatil(caminho)`
- `gerar_previa_importacao(caminho, data_destino, mapa_setores, mapa_categorias, mapa_leitos)`

A API retorna dados estruturados para a interface, incluindo setores,
categorias, quantidade de registros, ocupação, pendências e indicador
`writes_performed=0`.

## Limites desta etapa

A interface desktop agora oferece o botão **Importar XLSX** no mapa. A janela
permite selecionar a data de destino e associar visualmente setores, leitos e
módulos/categorias de origem aos catálogos locais. A validação impede associar
um leito a um setor diferente daquele selecionado. A prévia informa registros,
ocupação e pendências, mas continua sem gravar no banco
(`writes_performed=0`).

A próxima etapa deverá resolver a identidade dos pacientes e dos suplementos,
conflitos, backup e gravação transacional, com testes de rollback e reexecução
idempotente. O botão de importação não confirma nem grava dados nesta etapa.
