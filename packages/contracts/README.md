# packages/contracts

Contrato OpenAPI da API (`openapi.json`), exportado do FastAPI por `apps/api/scripts/export_openapi.py`. O web gera os tipos TypeScript dele (`apps/web/src/lib/api/schema.d.ts`, com `openapi-typescript`).

- Atualizar: `make contracts` na raiz (exporta o contrato e regenera os tipos).
- Conferir: `make contracts-check`. O CI roda as duas conferências e falha se algo estiver desatualizado.
- Os erros seguem `application/problem+json` (RFC 9457) com `code`; ainda não estão descritos no contrato.
