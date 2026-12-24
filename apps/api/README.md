# apps/api

API do Health Body (Python 3.12, FastAPI, Pydantic v2): autenticação, regras de negócio, URLs pré-assinadas, dashboard e trilha de auditoria.

**Status:** esqueleto da Fase 0, com `GET /health`. O restante entra a partir da Fase 1.

| Comando | O que faz |
|---|---|
| `uv sync` | Cria o ambiente e instala as versões fixas do `uv.lock` |
| `uv run uvicorn health_body_api.main:app --reload --port 8000` | Sobe a API em `http://localhost:8000` (docs em `/docs`) |
| `uv run ruff check . && uv run ruff format --check .` | Lint e formatação |
| `uv run mypy` | Tipos (modo estrito) |
| `uv run pytest` | Testes |

Configuração por variáveis de ambiente com prefixo `HB_` (ver `src/health_body_api/config.py`). Segredos nunca têm valor padrão no código.
