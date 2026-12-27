# apps/api

API do Health Body (Python 3.12, FastAPI, Pydantic v2): autenticação, regras de negócio, URLs pré-assinadas, dashboard e trilha de auditoria.

**Status:** base da Fase 1 com as tabelas de identidade (migração `0002`, RLS por usuário): `GET /health` (processo), `GET /ready` (banco), erros `application/problem+json`, logs JSON sem dados pessoais, SQLAlchemy assíncrono e Alembic. As rotas de identidade entram nos próximos PRs do [plano da Fase 1](../../docs/plans/fase-1-identidade-e-cadastro.md).

| Comando | O que faz |
|---|---|
| `uv sync` | Cria o ambiente e instala as versões fixas do `uv.lock` |
| `make run` | Sobe a API em `http://localhost:8000` (docs em `/docs`), lendo o `.env` da raiz |
| `uv run ruff check . && uv run ruff format --check .` | Lint e formatação |
| `uv run mypy` | Tipos (modo estrito) |
| `uv run pytest` | Testes |

Configuração por variáveis de ambiente com prefixo `HB_` (ver `src/health_body_api/config.py`). Segredos nunca têm valor padrão no código.

## Banco

| Comando (na raiz) | O que faz |
|---|---|
| `make up` | Sobe PostgreSQL e Redis (precisa do `.env`, copiado de `.env.example`) |
| `make db-init` | Cria ou atualiza os papéis `hb_migrator` e `hb_app` (em volume novo isso já acontece sozinho) |
| `make migrate` | Aplica as migrações como `hb_migrator` |

`HB_DATABASE_URL` (papel `hb_app`) é o que a API usa; `HB_MIGRATION_DATABASE_URL` (papel `hb_migrator`) só o Alembic usa. Para criar uma migração: `cd apps/api && uv run alembic revision -m "descrição"`. Toda tabela com dados de usuário leva RLS; veja [03 · Modelo de dados](../../docs/03-modelo-de-dados.md).

Os testes marcados `db` rodam contra o PostgreSQL real e provam o isolamento por RLS com o papel `hb_app`. Sem o banco eles são ignorados; com `HB_REQUIRE_DB=1` (como no CI) a falta do banco é falha.
