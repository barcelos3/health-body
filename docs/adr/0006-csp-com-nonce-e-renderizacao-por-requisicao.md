# ADR 0006 · CSP com nonce e páginas renderizadas por requisição

- **Status:** aceita em 2026-12-27 (proposta em 2026-12-27)
- **Contexto:** o app guarda dados de saúde, então a política é CSP estrita: só roda script autorizado, sem `unsafe-inline` nem `unsafe-eval` em produção (documento 05; plano da Fase 1, PR 8). O Next.js 16 autoriza os próprios scripts por **nonce** lido da CSP da requisição, o que só funciona em páginas renderizadas na hora. A ADR 0005 ligou `cacheComponents` (com Partial Prefetching), que pré-renderiza uma casca estática no build. Testado no Chrome: com nonce e casca estática, todos os scripts da página saem sem nonce e são bloqueados (tela sem JavaScript).
- **Decisão:**
  - CSP com nonce novo a cada requisição, gerado em `apps/web/src/proxy.ts`, com `strict-dynamic`, `connect-src 'self'`, `object-src 'none'`, `base-uri 'none'` e `frame-ancestors 'none'`.
  - Todas as páginas renderizadas por requisição: `await connection()` e `export const instant = false` no layout raiz. `cacheComponents` continua ligado (a ADR 0005 não muda), mas sem casca estática nas páginas.
  - Uma conferência no CI (`npm run check:headers`) sobe o build de produção e falha se algum script da página sair sem o nonce da requisição.
- **Alternativas:**
  - CSP sem nonce com `unsafe-inline` em scripts: perde a proteção principal contra XSS. Recusada.
  - SRI com hash (experimental no Next 16): cobre os arquivos `_next/static`, mas não os scripts embutidos que o Next põe na página. Exigiria `unsafe-inline` ou hashes gerados à mão. Recusada por ora.
  - Desligar `cacheComponents`: o efeito nas páginas seria o mesmo (renderização por requisição) e perderia o cache de dados com `"use cache"`, útil nas fases seguintes. Recusada.
- **Consequências:** cada página custa uma renderização no servidor e não vai para cache de CDN. Os arquivos de `_next/static` continuam em cache. Para um app autenticado, com páginas por usuário, o custo é pequeno. Se o Next passar a aplicar nonce à casca estática, ou se o SRI cobrir os scripts embutidos, revisar esta decisão.
