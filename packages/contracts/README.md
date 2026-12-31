# packages/contracts

Contrato OpenAPI da API (`openapi.json`), exportado do FastAPI por `apps/api/scripts/export_openapi.py`. O web gera os tipos TypeScript dele (`apps/web/src/lib/api/schema.d.ts`, com `openapi-typescript`).

- Atualizar: `make contracts` na raiz (exporta o contrato e regenera os tipos).
- Conferir: `make contracts-check`. O CI roda as duas conferências e falha se algo estiver desatualizado.
- Os erros seguem `application/problem+json` (RFC 9457) com `code`; ainda não estão descritos no contrato.

Schemas do que o modelo de linguagem devolve, conferidos no worker (escritos à mão, versionados junto com o prompt):

- `extraction.schema.json`: a leitura de um laudo (Fase 3, prompt `apps/worker/prompts/extraction/`).
- `insights.schema.json`: os insights a partir do resumo sem identificação (Fase 4, prompt `apps/worker/prompts/insights/`).

Schema do que o Health Body entrega à pessoa:

- `export.schema.json`: o `dados.json` da exportação dos dados (Fase 6, D1), gerado pelo worker (`exporting.py`) e conferido nos testes do worker. Mudar um campo muda `schema_version`.
