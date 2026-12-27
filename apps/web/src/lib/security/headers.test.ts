// @vitest-environment node
import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { proxy } from "@/proxy";

import { contentSecurityPolicy, newNonce, staticSecurityHeaders, storageOrigin } from "./headers";

const directives = (csp: string) =>
  Object.fromEntries(csp.split(";").map((d) => d.trim().split(/\s+/)).map(([k, ...v]) => [k, v]));

describe("CSP", () => {
  it("em produção é estrita: nonce, strict-dynamic, nada inseguro", () => {
    const csp = contentSecurityPolicy({ nonce: "abc", dev: false });
    const d = directives(csp);
    expect(d["script-src"]).toEqual(["'self'", "'nonce-abc'", "'strict-dynamic'"]);
    expect(d["style-src"]).toEqual(["'self'", "'nonce-abc'"]);
    expect(d["default-src"]).toEqual(["'self'"]);
    expect(d["connect-src"]).toEqual(["'self'"]);
    expect(d["object-src"]).toEqual(["'none'"]);
    expect(d["base-uri"]).toEqual(["'none'"]);
    expect(d["frame-ancestors"]).toEqual(["'none'"]);
    expect(d["form-action"]).toEqual(["'self'"]);
    expect(csp).toContain("upgrade-insecure-requests");
    expect(csp).not.toMatch(/unsafe-(inline|eval)|\*|https?:/);
  });

  it("em desenvolvimento libera só o necessário para o React e o HMR", () => {
    const d = directives(contentSecurityPolicy({ nonce: "abc", dev: true }));
    expect(d["script-src"]).toContain("'unsafe-eval'");
    expect(d["style-src"]).toContain("'unsafe-inline'");
    expect(d["connect-src"]).toContain("ws:");
  });

  it("o envio dos PDFs abre connect-src só para a origem do armazenamento", () => {
    expect(storageOrigin("https://arquivos.exemplo.com.br/hb-quarantine?x=1")).toBe("https://arquivos.exemplo.com.br");
    expect(storageOrigin("http://localhost:8333")).toBe("http://localhost:8333");
    for (const bad of [undefined, "", "javascript:alert(1)", "ftp://x", "nao-e-url", "*"]) expect(storageOrigin(bad)).toBeNull();
    const d = directives(contentSecurityPolicy({ nonce: "abc", dev: false, storageOrigin: "https://arquivos.exemplo.com.br" }));
    expect(d["connect-src"]).toEqual(["'self'", "https://arquivos.exemplo.com.br"]);
    expect(d["default-src"]).toEqual(["'self'"]);
  });

  it("o nonce tem 16 bytes aleatórios e muda a cada vez", () => {
    const nonces = new Set(Array.from({ length: 50 }, newNonce));
    expect(nonces.size).toBe(50);
    for (const n of nonces) expect(atob(n)).toHaveLength(16);
  });
});

describe("cabeçalhos fixos", () => {
  const asMap = (production: boolean) =>
    Object.fromEntries(staticSecurityHeaders(production).map(({ key, value }) => [key.toLowerCase(), value]));

  it("trazem nosniff, referrer, frame, COOP, CORP e Permissions-Policy", () => {
    const h = asMap(false);
    expect(h["x-content-type-options"]).toBe("nosniff");
    expect(h["referrer-policy"]).toBe("no-referrer");
    expect(h["x-frame-options"]).toBe("DENY");
    expect(h["cross-origin-opener-policy"]).toBe("same-origin");
    expect(h["cross-origin-resource-policy"]).toBe("same-origin");
    expect(h["permissions-policy"]).toMatch(/camera=\(\).*microphone=\(\).*geolocation=\(\)/);
  });

  it("HSTS só em produção, por dois anos e com subdomínios", () => {
    expect(asMap(false)["strict-transport-security"]).toBeUndefined();
    expect(asMap(true)["strict-transport-security"]).toBe("max-age=63072000; includeSubDomains; preload");
  });
});

describe("proxy.ts (páginas)", () => {
  it("põe a CSP com um nonce novo na resposta e entrega o mesmo nonce ao render", () => {
    const a = proxy(new NextRequest("http://localhost/"));
    const b = proxy(new NextRequest("http://localhost/"));
    const csp = a.headers.get("content-security-policy") ?? "";
    const nonce = /'nonce-([^']+)'/.exec(csp)?.[1];
    expect(nonce).toBeTruthy();
    expect(a.headers.get("x-middleware-request-x-nonce")).toBe(nonce);
    expect(a.headers.get("x-middleware-request-content-security-policy")).toBe(csp);
    expect(b.headers.get("content-security-policy")).not.toBe(csp);
  });
});
