# Contribuindo

## Fluxo

1. Crie uma branch: `feat/…`, `fix/…` ou `docs/…`.
2. Commits no padrão [Conventional Commits](https://www.conventionalcommits.org/pt-br/): `feat:`, `fix:`, `docs:`, `chore:`, `refactor:`, `test:`.
3. Abra um PR. A CI precisa passar e o checklist do PR deve ser cumprido.

## Documentação é parte da entrega

Em todo PR que muda comportamento, stack ou estrutura, atualize **no mesmo PR**:
- `README.md` (fase atual, tabela de status, comandos);
- `docs/` (e uma ADR em `docs/adr/` se a decisão de arquitetura mudou);
- `CHANGELOG.md`.

## Dados

Nunca use dados reais de saúde. Use os PDFs sintéticos de `tests/fixtures/pdfs` ou gere novos com os scripts de `scripts/`.

## Qualidade (a partir da Fase 0)

Python: `ruff`, `mypy`, `pytest`. TypeScript: `eslint`, `tsc --noEmit`, `vitest`. Regras de negócio com cobertura mínima de 80%.
