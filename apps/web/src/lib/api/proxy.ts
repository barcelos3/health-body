/**
 * Proxy de /api/* para a API (FastAPI), no servidor do Next. O navegador só fala com a própria origem:
 * cookie de refresh `SameSite=Strict` e CSP `connect-src 'self'` funcionam sem CORS.
 *
 * Só passam cabeçalhos de uma lista conhecida (nos dois sentidos), só caminhos `/v1/...`, corpo de até 1 MiB e
 * 15 s de tempo limite (60 s para o PDF de `/v1/documents/{id}/content` e 6 min para o progresso em tempo real de
 * `/v1/documents/events`, que a API fecha em 5 min; os dois vêm em fluxo). O cookie enviado à API é só o de refresh. A URL da API vem de `HB_API_URL`, lida a cada
 * requisição no servidor: nunca chega ao navegador.
 */

const REQUEST_HEADERS = [
  "accept",
  "accept-language",
  "authorization",
  "content-type",
  "origin",
  "user-agent",
  "x-requested-with",
  "x-request-id",
  // Retomada do progresso em tempo real (SSE).
  "last-event-id",
  // O servidor do Next acrescenta o IP de quem conectou; a API usa HB_TRUSTED_PROXY_COUNT para ler o certo.
  "x-forwarded-for",
] as const;

const RESPONSE_HEADERS = [
  "content-type",
  "cache-control",
  "retry-after",
  "www-authenticate",
  "x-request-id",
  // PDF de ver e baixar (Fase 2): nome do arquivo e as defesas que a API manda junto.
  "content-disposition",
  "content-length",
  "x-content-type-options",
  "referrer-policy",
  "cross-origin-resource-policy",
] as const;

export const REFRESH_COOKIE = "hb_refresh";
export const MAX_BODY_BYTES = 1024 * 1024;
export const TIMEOUT_MS = 15_000;
export const CONTENT_TIMEOUT_MS = 60_000;
export const EVENTS_TIMEOUT_MS = 360_000;
const EVENTS_PATH = "/v1/documents/events";
const CONTENT_PATH = /^\/v1\/documents\/[0-9a-f-]{36}\/content$/;
const SEGMENT = /^[A-Za-z0-9_~-][A-Za-z0-9._~-]*$/;
const API_CSP = "default-src 'none'; frame-ancestors 'none'";

export type ProxyOptions = {
  apiUrl: string | undefined;
  fetch?: typeof fetch;
  timeoutMs?: number;
};

export function problem(status: number, title: string, code: string): Response {
  return new Response(JSON.stringify({ type: "about:blank", title, status, code }), {
    status,
    headers: {
      "content-type": "application/problem+json",
      "cache-control": "no-store",
      "content-security-policy": API_CSP,
    },
  });
}

/** Caminho da API a partir dos segmentos de /api/[...path], ou null se não for um caminho aceito. */
export function apiPath(segments: readonly string[]): string | null {
  if (segments.length < 2 || segments[0] !== "v1") return null;
  if (!segments.every((s) => SEGMENT.test(s) && s !== "." && s !== "..")) return null;
  return "/" + segments.map(encodeURIComponent).join("/");
}

function refreshCookieOnly(cookieHeader: string | null): string | null {
  if (!cookieHeader) return null;
  for (const part of cookieHeader.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === REFRESH_COOKIE && rest.length) return `${REFRESH_COOKIE}=${rest.join("=")}`;
  }
  return null;
}

async function readBody(request: Request): Promise<ArrayBuffer | null | "too_large"> {
  if (request.method === "GET" || request.method === "HEAD" || request.body === null) return null;
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (declared > MAX_BODY_BYTES) return "too_large";
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > MAX_BODY_BYTES) {
      await reader.cancel();
      return "too_large";
    }
    chunks.push(value);
  }
  const body = new Uint8Array(size);
  let offset = 0;
  for (const c of chunks) {
    body.set(c, offset);
    offset += c.byteLength;
  }
  return body.buffer;
}

function timeoutFor(path: string): number {
  if (path === EVENTS_PATH) return EVENTS_TIMEOUT_MS;
  return CONTENT_PATH.test(path) ? CONTENT_TIMEOUT_MS : TIMEOUT_MS;
}

export async function proxyToApi(request: Request, segments: readonly string[], options: ProxyOptions): Promise<Response> {
  if (!options.apiUrl) return problem(503, "Serviço indisponível. Tente de novo em instantes.", "api_not_configured");
  const path = apiPath(segments);
  const incoming = new URL(request.url);
  if (path === null || incoming.search.length > 2048) return problem(404, "Não encontrado", "not_found");

  const body = await readBody(request);
  if (body === "too_large") return problem(413, "Conteúdo grande demais.", "payload_too_large");

  const headers = new Headers();
  for (const name of REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value !== null) headers.set(name, value);
  }
  const cookie = refreshCookieOnly(request.headers.get("cookie"));
  if (cookie) headers.set("cookie", cookie);

  const target = new URL(path + incoming.search, options.apiUrl);
  let upstream: Response;
  try {
    upstream = await (options.fetch ?? fetch)(target, {
      method: request.method,
      headers,
      body,
      redirect: "manual",
      cache: "no-store",
      signal: AbortSignal.timeout(options.timeoutMs ?? timeoutFor(path)),
    });
  } catch (error) {
    const timedOut = error instanceof DOMException && error.name === "TimeoutError";
    return timedOut
      ? problem(504, "A API demorou para responder. Tente de novo.", "api_timeout")
      : problem(502, "Serviço indisponível. Tente de novo em instantes.", "api_unreachable");
  }

  const out = new Headers({ "content-security-policy": API_CSP });
  for (const name of RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value !== null) out.set(name, value);
  }
  if (!out.has("cache-control")) out.set("cache-control", "no-store");
  for (const setCookie of upstream.headers.getSetCookie()) out.append("set-cookie", setCookie);
  const status = upstream.status >= 300 && upstream.status < 400 ? 502 : upstream.status;
  const passBody = status !== 204 && status !== 304 && request.method !== "HEAD";
  return new Response(passBody ? upstream.body : null, { status, headers: out });
}
