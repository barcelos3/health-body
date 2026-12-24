# apps/worker

Worker do Health Body (Python 3.12, Celery com Redis): antivírus, leitura e extração dos PDFs, normalização, regras e insights.

**Status:** esqueleto da Fase 0, com a tarefa `health_body.ping`. O pipeline entra a partir da Fase 2.

| Comando | O que faz |
|---|---|
| `uv sync` | Cria o ambiente e instala as versões fixas do `uv.lock` |
| `uv run celery -A health_body_worker.celery_app worker -l info` | Sobe o worker (precisa do Redis do `make up`) |
| `uv run ruff check . && uv run ruff format --check .` | Lint e formatação |
| `uv run mypy` | Tipos (modo estrito) |
| `uv run pytest` | Testes (não precisam do Redis) |

Configuração por variáveis de ambiente com prefixo `HB_`, por exemplo `HB_REDIS_URL`.
