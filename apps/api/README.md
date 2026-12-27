# apps/api

API do Health Body (Python 3.12, FastAPI, Pydantic v2): autenticação, regras de negócio, URLs pré-assinadas, dashboard e trilha de auditoria.

**Status:** base da Fase 1 com as tabelas de identidade (migração `0002`, RLS por usuário): `GET /health` (processo), `GET /ready` (banco), erros `application/problem+json`, logs JSON sem dados pessoais, SQLAlchemy assíncrono e Alembic. Rotas de identidade já prontas: `POST /v1/auth/register`, `/verify-email` e `/resend-verification`. O restante entra nos próximos PRs do [plano da Fase 1](../../docs/plans/fase-1-identidade-e-cadastro.md).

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

## Cadastro e verificação de e-mail

| Rota | O que faz |
|---|---|
| `POST /v1/auth/register` | Cria a conta (e-mail, senha, aceite dos termos e dos dados de saúde, com a versão do texto mostrada). Sempre `202 {"status":"verification_sent"}`, exista o e-mail ou não |
| `POST /v1/auth/verify-email` | Confirma o e-mail com o token do link (`{"token": "..."}`). `200` ou `400` com a mesma resposta para qualquer token inválido, expirado ou já usado |
| `POST /v1/auth/resend-verification` | Novo link para conta não verificada (o anterior deixa de valer). Sempre `202`, sem revelar se a conta existe |

- Senha: 12 a 128 caracteres, sem conter o início do e-mail, e nota 3 ou mais no zxcvbn. Erros devolvem só códigos (`password_too_short`, `password_too_weak`, `password_contains_email`, `password_too_long`), nunca o valor enviado.
- O link do e-mail é `<HB_WEB_BASE_URL>/verificar-email#token=<id>.<segredo>`: o fragmento não vai ao servidor nem ao `Referer`. Só o SHA-256 do segredo fica no banco; vale 24 h e uma vez.
- O e-mail sai em segundo plano: falha no SMTP não muda a resposta. Em desenvolvimento, veja as mensagens em `http://127.0.0.1:8125` (Mailpit).
- **Ainda sem limite de requisições** (PR 4). Não publique a API antes disso.
- Configuração: `HB_IP_HASH_KEY` (obrigatória em staging e produção), `HB_SMTP_*`, `HB_MAIL_FROM`, `HB_WEB_BASE_URL`, `HB_EMAIL_VERIFY_TTL_HOURS` e `HB_ARGON2_*` (calibrar na máquina de produção).
