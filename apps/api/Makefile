# Atalhos locais da API. Lê o .env da raiz do repositório.
-include ../../.env
export

.PHONY: run
run: ## Sobe a API com recarga automática em http://localhost:8000
	uv run uvicorn health_body_api.main:app --reload --port 8000
