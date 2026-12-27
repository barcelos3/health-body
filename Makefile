-include .env
export

.PHONY: help up down logs ps config tokens tokens-check install lint typecheck test fixtures fixtures-check db-init migrate

help: ## Lista os comandos
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/'

up: ## Sobe a infraestrutura local (PostgreSQL, Redis, MinIO, ClamAV, Mailpit)
	@test -f .env || cp .env.example .env
	docker compose up -d

down: ## Para a infraestrutura local
	docker compose down

logs: ## Acompanha os logs
	docker compose logs -f --tail=100

ps: ## Mostra o estado dos serviços
	docker compose ps

config: ## Valida o docker-compose.yml
	@test -f .env || cp .env.example .env
	docker compose config -q && echo "docker-compose.yml válido"

tokens: ## Gera CSS variables e tema do Tailwind a partir dos tokens do Penpot
	python3 scripts/design/build_tokens.py

tokens-check: ## Confere se as saídas dos tokens estão atualizadas e o contraste AA
	python3 scripts/design/build_tokens.py --check

install: ## Instala as dependências dos três apps (versões fixas nos lockfiles)
	cd apps/web && npm ci
	cd apps/api && uv sync --frozen
	cd apps/worker && uv sync --frozen

lint: ## Lint e formatação dos três apps
	cd apps/web && npm run lint
	cd apps/api && uv run ruff check . && uv run ruff format --check .
	cd apps/worker && uv run ruff check . && uv run ruff format --check .

typecheck: ## Tipos (tsc e mypy estrito)
	cd apps/web && npm run typecheck
	cd apps/api && uv run mypy
	cd apps/worker && uv run mypy

test: ## Testes dos três apps (a API precisa de `make up db-init migrate`), tokens e laudos sintéticos
	cd apps/web && npm test
	cd apps/api && uv run pytest
	cd apps/worker && uv run pytest
	python3 scripts/design/build_tokens.py --check
	uv run -q scripts/synthetic/generate_lab_pdfs.py --check

contracts: ## Exporta o contrato OpenAPI e os textos de consentimento da API e gera os tipos TypeScript do web
	cd apps/api && uv run python scripts/export_openapi.py && uv run python scripts/export_consent.py
	cd apps/web && npm run contracts

contracts-check: ## Confere se o contrato e os tipos gerados estão em dia
	cd apps/api && uv run python scripts/export_openapi.py --check && uv run python scripts/export_consent.py --check
	cd apps/web && npm run contracts:check

e2e: ## e2e da Fase 1 (Playwright): API e web de verdade; precisa de `make up migrate`
	cd apps/web && npm run build && HB_E2E_CHANNEL=$${HB_E2E_CHANNEL-chrome} npx playwright test

fixtures: ## Gera os laudos sintéticos (PDF + gabarito) em tests/fixtures/pdfs
	uv run scripts/synthetic/generate_lab_pdfs.py

fixtures-check: ## Confere se os laudos versionados batem com a geração
	uv run -q scripts/synthetic/generate_lab_pdfs.py --check

db-init: ## Cria/atualiza os papéis hb_app e hb_migrator num banco já existente (volume antigo)
	docker compose exec -T postgres bash /docker-entrypoint-initdb.d/01-roles.sh

migrate: ## Aplica as migrações do banco (papel hb_migrator)
	cd apps/api && uv run alembic upgrade head
