-include .env
export

.PHONY: help up up-av storage-init down logs ps config tokens tokens-check install lint typecheck test fixtures fixtures-check fixtures-scanned db-init migrate catalog dev smoke

help: ## Lista os comandos
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/'

up: ## Sobe a infraestrutura local (PostgreSQL, Redis, SeaweedFS, Mailpit) e prepara os buckets
	@test -f .env || cp .env.example .env
	docker compose up -d --wait
	$(MAKE) storage-init

up-av: ## Como `up`, com o antivírus (ClamAV, cerca de 1 GB de RAM)
	@test -f .env || cp .env.example .env
	docker compose --profile antivirus up -d --wait
	$(MAKE) storage-init

storage-init: ## Cria os buckets, o CORS da quarentena e o ciclo de vida (pode repetir)
	cd apps/api && uv run python scripts/init_storage.py

down: ## Para a infraestrutura local
	docker compose --profile antivirus down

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

test: ## Testes dos três apps (a API precisa de `make up db-init migrate`, que também prepara o armazenamento), tokens e laudos sintéticos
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

e2e: ## e2e (Playwright): API, worker e web de verdade; precisa de `make up-av migrate`
	cd apps/api && HB_STORAGE_EXTRA_ORIGINS=http://localhost:3310 uv run python scripts/init_storage.py
	cd apps/web && npm run build && HB_E2E_CHANNEL=$${HB_E2E_CHANNEL-chrome} npx playwright test

fixtures: ## Gera os laudos sintéticos (PDF + gabarito) em tests/fixtures/pdfs
	uv run scripts/synthetic/generate_lab_pdfs.py

fixtures-check: ## Confere se os laudos versionados batem com a geração e se os escaneados são determinísticos
	uv run -q scripts/synthetic/generate_lab_pdfs.py --check
	uv run -q scripts/synthetic/scan_lab_pdfs.py --check

fixtures-scanned: ## Gera as versões escaneadas (só imagem) dos laudos em tests/fixtures/pdfs-scanned (fora do git)
	uv run -q scripts/synthetic/scan_lab_pdfs.py

db-init: ## Cria/atualiza os papéis hb_app e hb_migrator num banco já existente (volume antigo)
	docker compose exec -T postgres bash /docker-entrypoint-initdb.d/01-roles.sh

migrate: ## Aplica as migrações do banco (papel hb_migrator) e carrega o catálogo de analitos
	cd apps/api && uv run alembic upgrade head
	$(MAKE) catalog

dev: ## Sobe API, worker e web juntos para testar no computador (antes: make up-av migrate)
	./scripts/dev.sh

smoke: ## Confere o ambiente local de ponta a ponta (com o make dev rodando): cadastro, login e envio de laudo
	python3 scripts/smoke_local.py

catalog: ## Valida e carrega o catálogo de analitos (catalog/analytes) no banco; pode repetir
	cd apps/api && uv run python scripts/load_catalog.py
