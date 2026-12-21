# ADR-0008: Condutas personalizadas opcionais e reordenação visual de leitos

- **Estado:** Proposta implementada nesta branch; pendente de validação automatizada e homologação no desktop.
- **Data:** 20/12/2026.
- **Escopo:** Mapa Nutricional desktop e banco clínico local.

## 1. Alta hospitalar não depende de condutas

Dar alta encerra a internação no Mapa e preserva o histórico clínico. A alta hospitalar e a transferência interna continuam sendo opções distintas no fluxo de saída.

A aplicação de condutas não é etapa da alta, não abre automaticamente durante a confirmação da alta e não impede a liberação do leito. A equipe pode aplicar condutas antes ou depois, enquanto o registro estiver disponível, pelo botão **Aplicar condutas** ou pelo menu contextual do leito.

## 2. Dois recursos diferentes

O mecanismo existente em `condutas_alta.py` permanece responsável por sugerir orientações a partir das condições registradas no Mapa. Essas recomendações aparecem como um aviso compacto com os títulos aplicáveis ao caso e podem ser revisadas pelo fluxo profissional existente. A revisão é opcional e não equivale à aplicação de um modelo personalizado.

O novo catálogo de condutas personalizadas é independente e começa vazio. A equipe cria cada tipo de conduta informando:
- título, usado no menu de aplicação;
- texto que acompanha a conduta;
- documento opcional vinculado ao modelo.

São aceitos documentos PDF, DOC/DOCX, ODT, RTF, TXT, CSV, XLS/XLSX, PPT/PPTX e imagens PNG/JPG, limitados a 25 MB por arquivo. O catálogo não recebe itens de exemplo ou modelos clínicos pré-carregados.

## 3. Histórico e integridade dos anexos

A aplicação de um modelo fica vinculada ao registro e ao paciente selecionados. No momento da aplicação, o sistema congela o título, texto, nome, tipo e conteúdo binário do documento. Uma alteração posterior no modelo não modifica aplicações antigas. Arquivar um modelo o remove do menu, mas preserva as aplicações e anexos já registrados.

Um mesmo modelo só pode ser aplicado uma vez ao mesmo registro diário. O modelo pode voltar a ser usado em outro registro do paciente.

A migração 18 cria `Mapa_Condutas_Modelos` e `Mapa_Condutas_Aplicadas`. Ela não apaga nem reescreve dados das tabelas existentes. Os anexos são armazenados no banco clínico local e devem ser incluídos nos backups regulares desse banco.

## 4. Reordenação dos leitos

O usuário pode arrastar uma linha e soltá-la acima ou abaixo de outra, como em uma planilha. A ordem é persistida no campo já existente `Mapa_Leitos.ordem`, por isso a sequência continua após fechar e reabrir o programa.

A reordenação é limitada aos leitos ativos do mesmo setor. Arrastar uma linha para outro setor não transfere o leito nem o paciente. A transferência clínica continua no comando próprio de copiar/recortar/colar ou no fluxo de transferência interna. Leitos arquivados não participam da reordenação manual.

## 5. Validação pendente

A implementação precisa passar por:
- testes de migração e preservação dos dados existentes;
- testes de criação, edição, arquivamento e aplicação de modelos com anexos;
- testes de alta sem abrir/revisar/aplicar condutas;
- testes de ordenação persistente e bloqueio de mistura entre setores;
- CI Linux/Windows, build Windows, APK e build integrado.
