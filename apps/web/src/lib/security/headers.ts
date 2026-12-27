/**
 * Cabeçalhos de segurança do web. A política fica num lugar só, testada em `headers.test.ts`.
 *
 * CSP estrita com nonce por requisição: só roda script que traz o nonce (os do Next recebem o nonce
 * sozinhos ao renderizar). Sem 'unsafe-inline' nem 'unsafe-eval' em produção. Tudo vem da mesma origem:
 * a API é chamada por /api (proxy no próprio Next) e as fontes são servidas pelo next/font. A única exceção é o
 * envio dos PDFs, que vai direto ao armazenamento por URL pré-assinada (Fase 2): a origem dele entra em `connect-src`.
 */

export type CspOptions = { nonce: string; dev: boolean; storageOrigin?: string | null };

/** Origem (esquema, host e porta) de uma URL http(s), ou null. Nada de caminho, curinga ou outro esquema. */
export function storageOrigin(url: string | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.origin : null;
  } catch {
    return null;
  }
}

export function contentSecurityPolicy({ nonce, dev, storageOrigin: storage }: CspOptions): string {
  const directives: Record<string, string[]> = {
    "default-src": ["'self'"],
    // 'strict-dynamic': os scripts com nonce podem carregar os pedaços do app; listas de origens são ignoradas.
    // Em desenvolvimento o React usa eval para mostrar a pilha do erro do servidor.
    "script-src": ["'self'", `'nonce-${nonce}'`, "'strict-dynamic'", ...(dev ? ["'unsafe-eval'"] : [])],
    "style-src": ["'self'", dev ? "'unsafe-inline'" : `'nonce-${nonce}'`],
    "img-src": ["'self'", "blob:", "data:"],
    "font-src": ["'self'"],
    "connect-src": ["'self'", ...(storage ? [storage] : []), ...(dev ? ["ws:"] : [])],
    "object-src": ["'none'"],
    "base-uri": ["'none'"],
    "form-action": ["'self'"],
    "frame-ancestors": ["'none'"],
    "manifest-src": ["'self'"],
    "worker-src": ["'self'", "blob:"],
  };
  const parts = Object.entries(directives).map(([k, v]) => `${k} ${v.join(" ")}`);
  if (!dev) parts.push("upgrade-insecure-requests");
  return parts.join("; ");
}

/** Cabeçalhos fixos, para todas as respostas (páginas, arquivos estáticos e /api). */
export function staticSecurityHeaders(production: boolean): { key: string; value: string }[] {
  return [
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "no-referrer" },
    { key: "X-Frame-Options", value: "DENY" },
    { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
    { key: "Cross-Origin-Resource-Policy", value: "same-origin" },
    {
      key: "Permissions-Policy",
      value: "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=(), browsing-topics=()",
    },
    // HSTS só em produção: no localhost por http ele não vale e atrapalharia outros projetos locais.
    ...(production ? [{ key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains; preload" }] : []),
  ];
}

export function newNonce(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return btoa(String.fromCharCode(...bytes));
}
