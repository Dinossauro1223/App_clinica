# Ficha clínica de dieta

O módulo registra anamnese, recordatório de 24 horas, metas nutricionais, receitas e prescrição de refeições. A ficha salva os dados e snapshots das preparações para que documentos emitidos mantenham a composição nutricional utilizada no momento do atendimento.

## Preparações e composição

A lista de preparações combina as fichas técnicas já cadastradas na Gestão alimentar e as fichas clínicas próprias. As receitas clínicas selecionam alimentos por ID da TBCA, quantidade em gramas e medida caseira. Não criam produtos no Almoxarifado, não consultam preços e não exigem saldo.

A composição nutricional só é calculada quando a TBCA dispõe do nutriente para os ingredientes necessários. Quando faltarem dados, o sistema sinaliza composição incompleta e não substitui ausência por zero.

## Documento de impressão

A primeira página reúne identificação, data, linha em branco da nutricionista, quadro de dieta com quatro colunas e combinados. As páginas seguintes começam pelas fichas das preparações, com rendimento, ingredientes, modo de preparo e composição/macronutrientes. A anamnese, histórico e resumo energético vêm depois.

## Exames laboratoriais

A classificação automática utiliza o intervalo de referência explicitamente registrado no laudo individual. Para alguns analitos, o módulo oferece uma observação auxiliar e referência bibliográfica, sujeita à conferência do nutricionista. A sugestão não substitui diagnóstico ou decisão clínica.

Referências incorporadas:
- World Health Organization. *Guideline on haemoglobin cutoffs to define anaemia in individuals and populations*. 2024. https://www.who.int/publications/i/item/9789240088542
- World Health Organization. *Use of ferritin concentrations to assess iron status in individuals and populations*. 2020. https://www.who.int/tools/elena/interventions/ferritin-concentrations
- American Diabetes Association. *Standards of Care in Diabetes—2026*, sections 2 and 6. https://diabetesjournals.org/care/issue/49/Supplement_1
- Evans et al. *The Use of Visceral Proteins as Nutrition Markers: An ASPEN Position Paper*. 2021. https://doi.org/10.1002/ncp.10588
- KDIGO. *2024 Clinical Practice Guideline for the Evaluation and Management of CKD*. https://kdigo.org/guidelines/ckd-evaluation-and-management/

Os intervalos de referência podem variar por laboratório, método, idade, sexo e condições clínicas. O sistema não presume intervalos universais; no caso da função renal, uma medida isolada também não estabelece cronicidade.
