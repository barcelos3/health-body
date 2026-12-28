#!/usr/bin/env bash
# Sobe a API, o worker e o web juntos para testar o app no computador (`make dev`).
#
# Antes, uma vez por sessão: `make up-av migrate` (banco, Redis, armazenamento, e-mails de teste e antivírus).
# Os logs dos três saem neste terminal, com o nome de cada um na frente. Ctrl+C para os três.
#
# Endereços: web http://localhost:3000 · API http://localhost:8000 (/docs) · e-mails http://127.0.0.1:8125
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ ! -f .env ]]; then
  echo "falta o .env: rode 'cp .env.example .env'" >&2
  exit 1
fi
set -a
# shellcheck disable=SC1091
. ./.env
set +a

prefix() { local name=$1; while IFS= read -r line; do printf '%-6s| %s\n' "$name" "$line"; done; }

# Para o grupo de processos inteiro: matar só o último processo de cada pipeline deixaria o app rodando.
stop() {
  trap - INT TERM EXIT
  echo "parando..."
  kill -TERM -- "-$(ps -o pgid= $$ | tr -d ' ')" 2>/dev/null || true
}
trap stop INT TERM EXIT

(cd apps/api && exec uv run uvicorn health_body_api.main:create_app --factory --port 8000 --reload 2>&1) \
  | prefix api &
# -B: a varredura periódica (envios esquecidos, documentos parados) roda no mesmo processo; só para desenvolvimento.
(cd apps/worker && exec uv run celery -A health_body_worker.celery_app worker -B -l info --concurrency 2 \
  --schedule /tmp/health-body-celerybeat 2>&1) | prefix worker &
(cd apps/web && exec npm run dev -- --port 3000 2>&1) | prefix web &

echo "subindo: web http://localhost:3000 · API http://localhost:8000/docs · e-mails http://127.0.0.1:8125"
wait -n
