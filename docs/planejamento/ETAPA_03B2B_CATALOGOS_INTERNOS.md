# Etapa 3B2B — Catálogos internos de condutas, prescrições e sintomas

**Base:** `main` após a integração da PR #252.  
**Escopo:** mover integralmente os catálogos genéricos para `data/catalogs/`, sem editar conteúdo clínico.

## Movimentações

- `condutas_internas/` → `data/catalogs/condutas_internas/` (216 arquivos)
- `prescricoes_internas/` → `data/catalogs/prescricoes/` (28 arquivos)
- `sintomas_internos/` → `data/catalogs/sintomas/` (13 arquivos)

Os arquivos são reutilizados pelos mesmos blobs Git; nomes, bytes, estrutura JSON e identificadores permanecem inalterados.

## Compatibilidade

- `caminhos_app.caminho_catalogo()` resolve os três caminhos canônicos e mantém fallback para instalações antigas.
- A interface usa o resolvedor em vez de montar caminhos a partir do diretório atual.
- O SPEC inclui os três novos diretórios no pacote Windows.
- O workflow da distribuição integrada monitora alterações nos caminhos canônicos.
- Testes verificam precedência do caminho novo, fallback legado e rejeição de nomes não reconhecidos.

## Limites

Nenhum conteúdo de conduta, prescrição ou sintoma, regra clínica, banco de dados, registro de paciente ou protocolo mobile foi alterado. O catálogo de exames e as regras complementares permanecem para uma etapa independente.
