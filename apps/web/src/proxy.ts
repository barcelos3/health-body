import { NextResponse, type NextRequest } from "next/server";

import { contentSecurityPolicy, newNonce, storageOrigin } from "@/lib/security/headers";

/** Gera o nonce da CSP a cada página. O Next lê o nonce do cabeçalho da requisição e o aplica aos scripts. */
export function proxy(request: NextRequest) {
  const nonce = newNonce();
  const csp = contentSecurityPolicy({
    nonce,
    dev: process.env.NODE_ENV === "development",
    // Envio direto dos PDFs ao armazenamento (mesma variável da API: o endereço que o navegador usa).
    storageOrigin: storageOrigin(process.env.HB_S3_PUBLIC_URL),
  });
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);
  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  matcher: [
    {
      // Páginas. Fora: /api (JSON, com CSP própria no proxy da API) e arquivos estáticos.
      source: "/((?!api/|_next/static|_next/image|favicon.ico).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
