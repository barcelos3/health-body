.PHONY: help up down logs ps config tokens tokens-check install lint typecheck test fixtures fixtures-check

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

test: ## Testes dos três apps, mais as checagens de tokens e laudos sintéticos
	cd apps/web && npm test
	cd apps/api && uv run pytest
	cd apps/worker && uv run pytest
	python3 scripts/design/build_tokens.py --check
	uv run -q scripts/synthetic/generate_lab_pdfs.py --check

fixtures: ## Gera os laudos sintéticos (PDF + gabarito) em tests/fixtures/pdfs
	uv run scripts/synthetic/generate_lab_pdfs.py

fixtures-check: ## Confere se os laudos versionados batem com a geração
	uv run -q scripts/synthetic/generate_lab_pdfs.py --check
