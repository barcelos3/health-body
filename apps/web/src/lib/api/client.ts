import createClient from "openapi-fetch";

import type { paths } from "./schema";
import { createAuthFetch } from "./session";

/**
 * Cliente tipado da API, gerado do contrato OpenAPI (`packages/contracts/openapi.json`, `npm run contracts`).
 * Tudo passa por /api (proxy no próprio Next) e pela sessão em memória.
 */
export const api = createClient<paths>({ baseUrl: "/api", fetch: createAuthFetch() });

export type { paths } from "./schema";
