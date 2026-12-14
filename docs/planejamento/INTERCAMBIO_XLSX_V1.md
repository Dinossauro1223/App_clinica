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
   de origem para um setor de destino.
3. IDs presentes no arquivo são mantidos como IDs de origem; a camada de
   persistência deverá criar/resolver os IDs locais por mapeamento.
4. Campos de categoria/módulo podem ser remapeados sem alterar o arquivo.
5. A prévia não grava dados. A persistência transacional, backup anterior,
   conflitos, idempotência e trilha de auditoria serão implementados na etapa
   seguinte, junto da interface de confirmação.
6. Não há inferência automática para planilhas antigas ou editadas manualmente.

## API do módulo

- `anexar_payload_portatil(workbook, linhas_mapa, data_iso, setor_nome)`
- `carregar_payload_portatil(caminho)`
- `gerar_previa_importacao(caminho, data_destino, mapa_setores, mapa_categorias)`

A API retorna dados estruturados para a interface, incluindo setores,
categorias, quantidade de registros, ocupação, pendências e indicador
`writes_performed=0`.

## Limites desta etapa

Esta etapa estabelece o contrato e gera uma prévia técnica reutilizável.
Ainda não existe botão de importação nem gravação no banco. A próxima PR deverá
integrar a prévia ao fluxo de importação do desktop e implementar a resolução
de entidades, conflitos e gravação transacional, com testes de rollback e
reexecução idempotente.
