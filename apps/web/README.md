# apps/web

Interface do Health Body (Next.js 16, App Router, React 19, TypeScript estrito, Tailwind CSS v4).

**Status:** esqueleto da Fase 0. Página inicial de verificação e o componente `StatusChip` usando os tokens do design system. As telas entram a partir da Fase 1.

| Comando | O que faz |
|---|---|
| `npm ci` | Instala as dependências (versões fixas no `package-lock.json`) |
| `npm run dev` | Servidor de desenvolvimento em `http://localhost:3000` |
| `npm run lint` | ESLint (`eslint-config-next`) |
| `npm run typecheck` | `tsc --noEmit` |
| `npm test` | Vitest + Testing Library (jsdom) |
| `npm run build` | Build de produção |

Requer Node.js 22.22.2 ou mais novo (ver `.nvmrc`).

**Tokens:** `src/app/globals.css` importa `design/tokens/tokens.css` e `design/tokens/tailwind.css`. Não defina cores, raios ou tamanhos de fonte à mão; use os utilitários gerados (`bg-surface`, `text-fg-muted`, `bg-attention-bg`…). Para mudar um token, altere no Penpot e rode `make tokens` na raiz.
