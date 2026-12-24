.PHONY: help up down logs ps config tokens tokens-check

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
