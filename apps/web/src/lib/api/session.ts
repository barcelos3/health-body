/**
 * Sessão no navegador. O token de acesso fica **só na memória** (nunca em localStorage nem cookie legível):
 * um XSS não o encontra guardado e ele some ao fechar a aba. A continuidade vem do cookie HttpOnly de refresh,
 * que o JavaScript não lê; ao recarregar a página, `refreshSession()` pede um token novo.
 *
 * `authFetch` põe o `Authorization` e o cabeçalho anti-CSRF; se a API responder 401, renova uma vez (uma só
 * renovação em andamento, mesmo com várias requisições) e repete a requisição.
 */

export const CSRF_HEADER = "X-Requested-With";
export const CSRF_VALUE = "health-body";
const REFRESH_PATH = "/api/v1/auth/refresh";
const LOGOUT_PATH = "/api/v1/auth/logout";
// Renova um pouco antes de expirar, para não gastar uma ida à API com um token vencido.
const EARLY_REFRESH_MS = 30_000;
// Rotas em que 401 é resposta de negócio (senha errada, link inválido), não sessão vencida.
const NO_RETRY = /\/api\/v1\/auth\/(login|refresh|logout|register|verify-email|resend-verification|mfa\/verify|password\/)/;

type Listener = (authenticated: boolean) => void;

let accessToken: string | null = null;
let expiresAt = 0;
let refreshing: Promise<boolean> | null = null;
const listeners = new Set<Listener>();

function notify(): void {
  for (const listener of listeners) listener(accessToken !== null);
}

export function setSession(token: string, expiresInSeconds: number, now = Date.now()): void {
  accessToken = token;
  expiresAt = now + expiresInSeconds * 1000;
  notify();
}

export function clearSession(): void {
  const had = accessToken !== null;
  accessToken = null;
  expiresAt = 0;
  if (had) notify();
}

export function isAuthenticated(): boolean {
  return accessToken !== null;
}

export function onSessionChange(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function withCsrf(init: HeadersInit = {}): Headers {
  const headers = new Headers(init);
  headers.set(CSRF_HEADER, CSRF_VALUE);
  return headers;
}

/** Troca o cookie de refresh por um token novo. Chamadas simultâneas compartilham a mesma renovação. */
export function refreshSession(base: typeof fetch = fetch): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      const res = await base(REFRESH_PATH, { method: "POST", headers: withCsrf(), credentials: "same-origin" });
      if (!res.ok) {
        clearSession();
        return false;
      }
      const body = (await res.json()) as { access_token: string; expires_in: number };
      setSession(body.access_token, body.expires_in);
      return true;
    } catch {
      return false; // rede fora: mantém o estado; a próxima chamada tenta de novo
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

export async function logout(base: typeof fetch = fetch): Promise<void> {
  try {
    await base(LOGOUT_PATH, { method: "POST", headers: withCsrf(), credentials: "same-origin" });
  } finally {
    clearSession();
  }
}

export function createAuthFetch(custom?: typeof fetch): (input: Request) => Promise<Response> {
  // `fetch` é buscado a cada chamada (não na criação do cliente): os testes podem trocá-lo.
  const base: typeof fetch = (...args) => (custom ?? fetch)(...args);
  const send = (request: Request): Promise<Response> => {
    const headers = withCsrf(request.headers);
    if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
    return base(new Request(request, { headers, credentials: "same-origin" }));
  };

  return async (input: Request) => {
    const path = new URL(input.url, "http://local").pathname;
    const retryable = !NO_RETRY.test(path);
    const copy = retryable ? input.clone() : null;
    if (retryable && accessToken && Date.now() >= expiresAt - EARLY_REFRESH_MS) await refreshSession(base);
    const response = await send(input);
    if (response.status !== 401 || copy === null) return response;
    if (!(await refreshSession(base))) return response;
    return send(copy);
  };
}

/** Só para testes: volta ao estado inicial. */
export function resetSessionForTests(): void {
  accessToken = null;
  expiresAt = 0;
  refreshing = null;
  listeners.clear();
}
