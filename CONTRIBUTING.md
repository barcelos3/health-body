# Contribuindo

## Fluxo

1. Crie uma branch: `feat/…`, `fix/…` ou `docs/…`.
2. Commits no padrão [Conventional Commits](https://www.conventionalcommits.org/pt-br/): `feat:`, `fix:`, `docs:`, `chore:`, `refactor:`, `test:`.
3. Abra um PR. A CI precisa passar e o checklist do PR deve ser cumprido.
4. A `main` é protegida: não aceita push direto nem force push (nem de administradores), exige a branch atualizada com a `main` e todos os checks verdes (web, api, worker, laudos sintéticos, Trivy, CodeQL e gitleaks) e as conversas resolvidas. O merge é por *squash* ou *rebase*; a branch é apagada depois.
5. Antes de abrir o PR, rode na raiz: `make lint typecheck test`.

## Documentação é parte da entrega

Em todo PR que muda comportamento, stack ou estrutura, atualize **no mesmo PR**:
- `README.md` (fase atual, tabela de status, comandos);
- `docs/` (e uma ADR em `docs/adr/` se a decisão de arquitetura mudou);
- `CHANGELOG.md`.

## Licença das contribuições

O projeto usa a [Apache License 2.0](LICENSE). Ao enviar um PR, você concorda que sua contribuição é licenciada sob os mesmos termos (seção 5 da licença).

## Dados

Nunca use dados reais de saúde. Use os PDFs sintéticos de `tests/fixtures/pdfs` ou gere novos com os scripts de `scripts/`.

## Qualidade

Python: `ruff`, `mypy` estrito, `pytest`. TypeScript: `eslint`, `tsc --noEmit`, `vitest`. Regras de negócio com cobertura mínima de 80%. Versões fixas nos lockfiles ([ADR 0005](docs/adr/0005-versoes-e-ferramentas.md)); atualizações chegam por PR do Dependabot.
