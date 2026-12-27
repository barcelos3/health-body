import createClient from "openapi-fetch";

import type { paths } from "./schema";
import { createAuthFetch } from "./session";

/**
 * Cliente tipado da API, gerado do contrato OpenAPI (`packages/contracts/openapi.json`, `npm run contracts`).
 * Tudo passa por /api (proxy no próprio Next) e pela sessão em memória.
 */
// URL absoluta a partir da origem da página (mesma coisa que "/api" no navegador; o Request do Node, usado nos testes,
// não aceita URL relativa). No servidor o cliente não é chamado.
const baseUrl = typeof window === "undefined" ? "/api" : new URL("/api", window.location.origin).href;

export const api = createClient<paths>({ baseUrl, fetch: createAuthFetch() });

export type { paths } from "./schema";
