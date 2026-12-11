# Dados LMS pediátricos OMS

## Origem e versão

O arquivo `data/references/oms/oms_lms_pediatricos.csv` contém parâmetros L, M e S extraídos das tabelas de referência distribuídas pelos pacotes R `anthro` 1.1.0 e `anthroplus` 1.1.0. Os metadados dos dois pacotes identificam a Organização Mundial da Saúde como detentora dos direitos autorais e apontam para os repositórios oficiais:

- [WHO anthro — Child Growth Standards](https://github.com/WorldHealthOrganization/anthro) — referência OMS 2006, 0–5 anos.
- [WHO anthroplus — Growth Reference 5–19 years](https://github.com/WorldHealthOrganization/anthroplus) — referência OMS 2007, 5–19 anos.
- [WHO Child Growth Standards](https://www.who.int/tools/child-growth-standards).
- [WHO Growth reference data for 5–19 years](https://www.who.int/tools/growth-reference-data-for-5to19-years).

Os arquivos de origem foram obtidos dos pacotes CRAN 1.1.0; o código-fonte declara os repositórios oficiais acima e a OMS como titular dos direitos autorais. O CSV do aplicativo é uma conversão dos parâmetros tabulados, não uma aproximação ou reconstrução estatística.

## Conteúdo incluído

| Referência | Indicador | Cobertura incluída |
|---|---|---|
| OMS 2006 | IMC/idade | 0–1856 dias, ambos os sexos (tabela de origem; OMS 2006 selecionada até 59 meses completos) |
| OMS 2006 | Peso/idade | 0–1856 dias, ambos os sexos |
| OMS 2006 | Comprimento/estatura por idade | 0–1856 dias, ambos os sexos |
| OMS 2007 | IMC/idade | 60–228 meses válidos, ambos os sexos; 229 meses incluído somente como âncora de interpolação |
| OMS 2007 | Estatura/idade | 60–228 meses válidos, ambos os sexos; 229 meses incluído somente como âncora de interpolação |
| OMS 2007 | Peso/idade | 60–120 meses válidos, ambos os sexos; 121 meses incluído somente como âncora de interpolação |

Os limites são deliberados: peso/idade não é fornecido como indicador OMS 2007 depois de 10 anos. A seleção segue o algoritmo WHO AnthroPlus: OMS 2007 é válido a partir de 60 meses completos; os valores de 229 meses (IMC/estatura) e 121 meses (peso) são âncoras para interpolar idades decimais inferiores aos limites superiores exclusivos. O classificador só aceita até 228 meses para IMC/estatura e até 120 meses para peso/idade. A tabela OMS 2006 permanece disponível para idades inferiores a 60 meses.

## Estrutura do CSV

Campos: `indicador`, `referencia`, `sexo`, `idade_dias`, `idade_meses`, `L`, `M`, `S`, `medida`.

Os pontos de corte e os rótulos de classificação são mantidos separadamente em `data/references/oms/oms_classificacoes_pediatricas.json`; o módulo utiliza esse JSON como fonte de verdade para as faixas e classificações.

- Sexo de origem 1 é armazenado como H (masculino); sexo 2 como M (feminino).
- OMS 2006 usa idade em dias; OMS 2007 usa idade em meses; as linhas 229/121 são somente âncoras superiores e não ampliam a faixa clínica.
- Para comprimento/estatura OMS 2006, `medida` preserva L (comprimento deitado) ou H (estatura em pé) conforme a tabela de origem.
- Campos de idade da unidade não utilizada ficam vazios.

## Reprodução

Os parâmetros foram extraídos dos objetos de dados distribuídos pelos pacotes WHO citados e convertidos para o esquema CSV versionado neste repositório. O aplicativo Python usa diretamente o CSV e não depende de R em tempo de execução.

Os parâmetros são usados apenas dentro da cobertura oficial. O sistema não extrapola idades, não sintetiza valores LMS e mantém resultado pendente quando faltar medida, sexo, data de nascimento necessária ou parâmetro aplicável.