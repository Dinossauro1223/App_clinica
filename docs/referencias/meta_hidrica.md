# Meta hídrica automática no Mapa Nutricional

## Comportamento do programa

A meta hídrica é calculada automaticamente a partir das informações que o Mapa já coleta. O cálculo por peso usa o **peso antropométrico corrigido** que também alimenta o IMC e as metas energéticas/proteicas, considerando edema, ascite e amputações.

Para pacientes adultos sem DRC, a faixa é selecionada pela idade:

| Idade | Referência usada automaticamente |
|---|---:|
| 18 a 55 anos | 35 mL/kg/dia |
| 56 a 75 anos | 30 mL/kg/dia |
| Acima de 75 anos | 25 mL/kg/dia |

Exemplo: adulto de 65 anos com peso corrigido de 70 kg → 30 × 70 = 2.100 mL/dia.

O protocolo HU-UFGD/EBSERH também cita 40 mL/kg/dia para “jovem ativo”. Como o formulário do leito não coleta nível de atividade física, o programa não atribui essa faixa automaticamente. Para menores de 18 anos, a tabela de adultos/idosos não é aplicada; a meta deve ser individualizada por referência pediátrica.

## Quando DRC está marcada

A marcação de DRC faz aparecer o único campo adicional: **diurese das últimas 24 horas (mL)**. Depois de informar esse volume, o programa apresenta a estimativa:

**Meta hídrica sugerida = 500 mL + diurese medida nas últimas 24 horas.**

Exemplo: diurese de 400 mL/24 h → estimativa de 900 mL/dia. Diurese zero é aceita para pacientes anúricos.

**Atenção clínica:** a fórmula 500 mL + diurese é uma referência descrita para pessoas em hemodiálise, não um limite universal para todos os pacientes com DRC. O programa apresenta o valor como apoio para revisão, com alerta para confirmação pela equipe de nefrologia e consideração de função renal residual, edema, perdas, balanço hídrico, terapia renal substitutiva e prescrição individual. Marcar DRC não deve, isoladamente, ser interpretado como prescrição de restrição hídrica.

Fonte da fórmula de hemodiálise: [National Kidney Foundation — Patient Education Handbook (November 2024), seção de gerenciamento de líquidos em hemodiálise (PDF)](https://nkfs.org/wp-content/uploads/2025/01/NKF-Patient-Education-Handbook-English-Nov-2024.pdf).

A National Kidney Foundation reforça que o limite de líquidos é individualizado considerando resultados laboratoriais, volume urinário residual e frequência de hemodiálise: [Hemodialysis and Your Diet](https://www.kidney.org/kidney-topics/hemodialysis-and-your-diet).

## Fonte das faixas por idade

O protocolo PRT.EMTN.001 do Hospital Universitário da UFGD/EBSERH, versão 2, de 15/08/2024, p. 6, apresenta as referências de 40, 35, 30 e 25 mL/kg/dia, por categoria etária, e a alternativa de 1 mL por kcal da dieta oferecida. A tabela é adaptada de Waitzberg (2009).

Fonte: [HU-UFGD/EBSERH — PRT.EMTN.001, Indicação e acompanhamento nutricional em paciente adulto/idoso em uso de terapia nutricional enteral (PDF)](https://www.gov.br/hubrasil/pt-br/hospitais-universitarios/regiao-centro-oeste/hu-ufgd/acesso-a-informacao/pops-protocolos-e-processos/gad/prt-emtn-001-indicacao-e-acompanhamento-nutricional-em-paciente-adulto_idoso-em-uso-de-terapia-nutricional-enteral-v-2.pdf).

Para tornar explícitos os cortes etários usados, o POP.UMULTI.NUT.003 do HUPAA/UFAL (22/11/2023, v. 3) apresenta: jovem ativo 40 mL/kg/dia; adulto de 18 a 55 anos, 35; idoso até 75 anos, 30; e acima de 75 anos, 25. Como o Mapa não registra nível de atividade física, a faixa “jovem ativo” permanece sem atribuição automática.

Fonte complementar: [HUPAA/UFAL — POP.UMULTI.NUT.003 v. 3, Estimativa das necessidades nutricionais de pacientes (PDF)](https://www.gov.br/ebserh-/pt-br/hospitais-universitarios/regiao-nordeste/hupaa-ufal/acesso-a-informacao/procedimento-operacional-padrao/unidade-multiprofissional/nutricao/pop-umulti-nut-003-v-3-2023-2013-estimativa-das-necessidades-nutricionais-de-pacientes.pdf).

## Total hídrico diário

O valor apresentado é a **meta hídrica total do dia**, não somente o volume de água livre a oferecer. Na conferência da prescrição, contabilize água dos alimentos e fórmulas, diluições, lavagens de sonda, soros e demais soluções intravenosas. O cálculo automático é uma referência inicial e não substitui a avaliação clínica do nutricionista e da equipe assistencial.

## Persistência

- O volume calculado fica em `Mapa_Registros.meta_hidrica_ml`.
- A diurese informada, o método aplicado e a referência ficam no JSON de avaliação do registro.
- A migração da coluna é aditiva e preserva bancos e registros existentes.
- A evolução nutricional exibe a meta hídrica junto das metas energéticas e proteicas, e grava o valor no rascunho/evolução.
