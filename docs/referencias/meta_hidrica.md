# Meta hídrica no Mapa Nutricional

## Objetivo e apresentação

A meta hídrica é registrada em mL/dia no formulário do leito. O editor oferece referências de cálculo, permite informar um fator individual em mL/kg/dia ou registrar um total prescrito manualmente.

Quando a opção é baseada em peso, o programa utiliza o mesmo peso antropométrico corrigido que alimenta o IMC e as metas energéticas/proteicas. Assim, edema, ascite e amputações considerados na avaliação antropométrica também afetam o cálculo hídrico por kg.

## Referências apresentadas no seletor

O protocolo PRT.EMTN.001 do Hospital Universitário da UFGD/EBSERH, versão 2, de 15/08/2024, p. 6, traz referências orientadoras de 25 a 40 mL/kg/dia, por faixa etária, e a alternativa de 1 mL por kcal da dieta oferecida. A tabela atribui:

| Categoria descrita no protocolo | Referência |
|---|---:|
| Jovem | 40 mL/kg/dia |
| Adulto | 35 mL/kg/dia |
| 55 a 75 anos | 30 mL/kg/dia |
| Acima de 75 anos | 25 mL/kg/dia |
| Alternativa | 1 mL/kcal/dia |

Esses fatores são referências de apoio à avaliação nutricional, não uma prescrição automática. A necessidade total deve considerar a situação clínica, balanço hídrico, perdas, ingestão por via oral/enteral, água utilizada para diluição, lavagens de sonda e soluções intravenosas.

Fonte: [HU-UFGD/EBSERH — PRT.EMTN.001, Indicação e acompanhamento nutricional em paciente adulto/idoso em uso de terapia nutricional enteral (PDF)](https://www.gov.br/hubrasil/pt-br/hospitais-universitarios/regiao-centro-oeste/hu-ufgd/acesso-a-informacao/pops-protocolos-e-processos/gad/prt-emtn-001-indicacao-e-acompanhamento-nutricional-em-paciente-adulto_idoso-em-uso-de-terapia-nutricional-enteral-v-2.pdf).

## Doença renal crônica e hemodiálise

A marcação de DRC não define, por si só, uma meta hídrica fixa de 500 mL/dia. A restrição hídrica depende de fatores como diurese residual, edema, balanço hídrico, estágio da doença, terapia renal substitutiva e conduta da equipe responsável.

Para pessoas em hemodiálise, material educativo da National Kidney Foundation descreve como referência prática aproximadamente 500 mL acrescidos do volume urinário medido em 24 horas. No programa, essa opção só calcula o total depois que o usuário confirma DRC, confirma hemodiálise e informa a diurese observada nas últimas 24 horas. O resultado permanece sujeito à prescrição individual da equipe de nefrologia.

Fonte: [National Kidney Foundation — Patient Education Handbook (November 2024), seção de gerenciamento de líquidos em hemodiálise (PDF)](https://nkfs.org/wp-content/uploads/2025/01/NKF-Patient-Education-Handbook-English-Nov-2024.pdf).

A diretriz KDIGO 2024 reforça a individualização do cuidado nutricional e das orientações de estilo de vida conforme gravidade da DRC, comorbidades e contexto clínico; não deve ser interpretada como recomendação de 500 mL/dia para toda pessoa com DRC.

Fonte: [KDIGO 2024 Clinical Practice Guideline for the Evaluation and Management of Chronic Kidney Disease — Executive Summary (PDF)](https://kdigo.org/wp-content/uploads/2017/02/KDIGO-2024-CKD-Guideline-Executive-Summary.pdf).

## Regras implementadas no programa

- As quatro faixas de mL/kg/dia são escolhas explícitas do usuário; o programa não escolhe a faixa automaticamente apenas pela idade.
- A alternativa de 1 mL/kcal/dia utiliza a meta energética registrada.
- A opção personalizada calcula fator informado × peso antropométrico corrigido.
- A opção de hemodiálise calcula 500 mL + diurese medida em 24 horas e exige a confirmação de hemodiálise e DRC na tela.
- Selecionar DRC exibe um alerta para não assumir automaticamente 500 mL/dia.
- O valor total pode ser digitado manualmente quando houver prescrição individual.
- O total é salvo em `Mapa_Registros.meta_hidrica_ml`; método, fator personalizado, diurese e confirmação de hemodiálise ficam no JSON de avaliação do registro.
- A inclusão da coluna é aditiva e executada durante a inicialização, preservando registros existentes.

A meta hídrica é o volume total diário prescrito, e não apenas a água livre a oferecer. Ao conferir a prescrição, contabilize as fontes de água e os líquidos administrados ao longo do dia.
