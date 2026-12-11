# Etapa 3B2A — Catálogo de condutas de alta

**Base:** `main` após a PR #251.  
**Escopo:** mover somente os três grupos JSON de condutas de alta para `data/catalogs/condutas_alta/`.

## Movimentação sem alteração de conteúdo

- `condutas_alta/enteral.json` → `data/catalogs/condutas_alta/enteral.json`
- `condutas_alta/renal.json` → `data/catalogs/condutas_alta/renal.json`
- `condutas_alta/respiratorias_tb.json` → `data/catalogs/condutas_alta/respiratorias_tb.json`

Os blobs dos três arquivos foram reutilizados integralmente: nenhum texto, gatilho, referência bibliográfica, versão ou regra clínica foi editado.

## Compatibilidade

- `condutas_alta.py` procura primeiro `data/catalogs/condutas_alta/`.
- Instalações antigas que ainda tenham `condutas_alta/` continuam sendo lidas pelo fallback.
- O PyInstaller passa a embutir o catálogo no caminho canônico.
- As demais famílias de catálogo permanecem nos diretórios atuais e serão migradas em lotes próprios.

## Limites

Nenhuma tabela do banco, documento entregue, dado de paciente, anexo ou regra clínica foi modificado.
