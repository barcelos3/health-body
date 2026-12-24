# ADR 0005 · Versões fixas e ferramentas de build

- **Status:** aceita em 2026-12-24 (proposta em 2026-12-24)
- **Contexto:** a tarefa 0.5 pede versões fixas, escolhidas depois de consultar a documentação oficial, para que `make install && make test` dê o mesmo resultado em qualquer máquina e no CI. A máquina de desenvolvimento tem Node.js 22.23 e Python 3.12.
- **Decisão:**
  - **Web:** Next.js 16.5.3 (App Router, Turbopack, `cacheComponents`), React 19.3.1, TypeScript 5.9.3, Tailwind CSS 4.3.3, ESLint 10 com `eslint-config-next`, Vitest 5.1.2 com jsdom 30.1.3 e Testing Library. Gerenciador: **npm** com `package-lock.json` e versões exatas no `package.json`. Node.js ≥ 22.22.2 (`.nvmrc`).
  - **API e worker:** Python 3.12, **uv** com `uv.lock` (`uv sync --frozen` no CI). FastAPI 0.168.4, Pydantic 2.14.4, pydantic-settings 2.16.4, Uvicorn 0.58.0, Celery 5.7.0 com Redis. Qualidade: ruff 0.17.8, mypy 2.5.0 estrito, pytest 9.2.0; testes da API com `httpx2`, que o Starlette atual recomenda no lugar do `httpx`.
  - **Scripts:** Python só com a biblioteca padrão (`scripts/design`) ou com dependências declaradas no próprio arquivo e rodadas por `uv run` (`scripts/synthetic`, reportlab 5.2.0).
  - **CI:** ações oficiais do GitHub por versão maior; ações de terceiros (setup-uv, trivy-action) fixadas por SHA do commit. Dependabot semanal para npm, uv e GitHub Actions; mensal para as imagens do docker compose.
- **Alternativas:** pnpm com workspaces (não instalado na máquina e sem ganho com um único app Node); Poetry (uv é mais rápido e o lock serve ao Dependabot); Vitest 4 (o npm 10.9 falha ao resolver as dependências opcionais dele com o jsdom 30); Node.js 24 (a documentação do Next pede Node 24.15 para Vitest 5 com jsdom 31, mas jsdom 30 funciona no Node 22 instalado).
- **Consequências:** builds reproduzíveis e atualizações chegando por PR do Dependabot, com CI verde como condição. Ao migrar para Node.js 24, atualizar `.nvmrc`, `engines` e subir o jsdom para 31.
