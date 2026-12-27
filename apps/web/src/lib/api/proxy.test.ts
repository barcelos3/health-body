// @vitest-environment node
import { describe, expect, it, vi } from "vitest";

import { MAX_BODY_BYTES, apiPath, proxyToApi } from "./proxy";

const API = "http://api.internal:8000";

function upstream(response: Response) {
  const fn = vi.fn<typeof fetch>(async () => response);
  return fn;
}

function call(fn: ReturnType<typeof upstream>) {
  const [url, init] = fn.mock.calls[0] as [URL, RequestInit];
  return { url: String(url), init, headers: new Headers(init.headers) };
}

describe("caminhos aceitos", () => {
  it("só /v1/... com segmentos simples", () => {
    expect(apiPath(["v1", "auth", "login"])).toBe("/v1/auth/login");
    expect(apiPath(["v1", "me", "sessions", "2f0b6c1e-4c1e-4b6a-9d7e-1f2a3b4c5d6e"])).toContain("/v1/me/sessions/");
    for (const bad of [[], ["v1"], ["v2", "x"], ["health"], ["v1", ".."], ["v1", "."], ["v1", "a b"], ["v1", "a%2fb"], ["v1", "a/b"]]) {
      expect(apiPath(bad)).toBeNull();
    }
  });

  it("caminho recusado nem chega à API", async () => {
    const fn = upstream(new Response("{}"));
    const r = await proxyToApi(new Request("http://web/api/ready"), ["ready"], { apiUrl: API, fetch: fn });
    expect(r.status).toBe(404);
    expect(fn).not.toHaveBeenCalled();
  });
});

describe("repasse", () => {
  it("manda método, corpo, query e só os cabeçalhos conhecidos", async () => {
    const fn = upstream(Response.json({ ok: true }, { headers: { "x-request-id": "abc", server: "uvicorn" } }));
    const req = new Request("http://web/api/v1/me/audit?limit=5", {
      method: "POST",
      body: JSON.stringify({ a: 1 }),
      headers: {
        "content-type": "application/json",
        authorization: "Bearer t",
        "x-requested-with": "health-body",
        origin: "http://web",
        "x-forwarded-for": "203.0.113.9",
        "x-internal-secret": "nao-passa",
        host: "evil.example",
        cookie: "outro=1; hb_refresh=uid.segredo; mais=2",
      },
    });
    const r = await proxyToApi(req, ["v1", "me", "audit"], { apiUrl: API, fetch: fn });
    const { url, init, headers } = call(fn);
    expect(url).toBe(`${API}/v1/me/audit?limit=5`);
    expect(init.method).toBe("POST");
    expect(new TextDecoder().decode(init.body as ArrayBuffer)).toBe('{"a":1}');
    expect(init.redirect).toBe("manual");
    expect(headers.get("authorization")).toBe("Bearer t");
    expect(headers.get("x-requested-with")).toBe("health-body");
    expect(headers.get("origin")).toBe("http://web");
    expect(headers.get("x-forwarded-for")).toBe("203.0.113.9");
    expect(headers.get("cookie")).toBe("hb_refresh=uid.segredo");
    expect(headers.has("x-internal-secret")).toBe(false);
    expect(headers.has("host")).toBe(false);
    expect(r.status).toBe(200);
    expect(r.headers.get("x-request-id")).toBe("abc");
    expect(r.headers.has("server")).toBe(false);
    expect(r.headers.get("cache-control")).toBe("no-store");
    expect(r.headers.get("content-security-policy")).toBe("default-src 'none'; frame-ancestors 'none'");
    expect(await r.json()).toEqual({ ok: true });
  });

  it("devolve todos os Set-Cookie, Retry-After e o status de erro da API", async () => {
    const headers = new Headers({ "retry-after": "60", "content-type": "application/problem+json" });
    headers.append("set-cookie", "hb_refresh=a; Path=/api/v1/auth; HttpOnly; Secure; SameSite=Strict");
    headers.append("set-cookie", "outro=b; Path=/");
    const fn = upstream(new Response('{"status":429}', { status: 429, headers }));
    const r = await proxyToApi(new Request("http://web/api/v1/auth/login", { method: "POST", body: "{}" }), ["v1", "auth", "login"], {
      apiUrl: API,
      fetch: fn,
    });
    expect(r.status).toBe(429);
    expect(r.headers.get("retry-after")).toBe("60");
    expect(r.headers.getSetCookie()).toHaveLength(2);
    expect(r.headers.get("content-type")).toBe("application/problem+json");
  });

  it("204 sai sem corpo e redirecionamento da API vira 502", async () => {
    const r204 = await proxyToApi(new Request("http://web/api/v1/auth/logout", { method: "POST" }), ["v1", "auth", "logout"], {
      apiUrl: API,
      fetch: upstream(new Response(null, { status: 204 })),
    });
    expect(r204.status).toBe(204);
    const r302 = await proxyToApi(new Request("http://web/api/v1/me"), ["v1", "me"], {
      apiUrl: API,
      fetch: upstream(new Response(null, { status: 302, headers: { location: "https://evil.example" } })),
    });
    expect(r302.status).toBe(502);
    expect(r302.headers.has("location")).toBe(false);
  });
});

describe("limites e falhas", () => {
  it("corpo acima de 1 MiB é recusado, declarado ou não", async () => {
    const fn = upstream(new Response("{}"));
    const big = new Uint8Array(MAX_BODY_BYTES + 1);
    const declared = new Request("http://web/api/v1/x/y", { method: "POST", body: big, headers: { "content-length": String(big.length) } });
    expect((await proxyToApi(declared, ["v1", "x", "y"], { apiUrl: API, fetch: fn })).status).toBe(413);
    const stream = new ReadableStream({
      start(c) {
        c.enqueue(new Uint8Array(MAX_BODY_BYTES));
        c.enqueue(new Uint8Array(10));
        c.close();
      },
    });
    const undeclared = new Request("http://web/api/v1/x/y", { method: "POST", body: stream, duplex: "half" } as RequestInit);
    expect((await proxyToApi(undeclared, ["v1", "x", "y"], { apiUrl: API, fetch: fn })).status).toBe(413);
    expect(fn).not.toHaveBeenCalled();
  });

  it("sem HB_API_URL dá 503; API fora do ar dá 502; lenta, 504", async () => {
    const req = () => new Request("http://web/api/v1/me");
    expect((await proxyToApi(req(), ["v1", "me"], { apiUrl: undefined })).status).toBe(503);
    const down = vi.fn<typeof fetch>(async () => {
      throw new TypeError("fetch failed");
    });
    const r502 = await proxyToApi(req(), ["v1", "me"], { apiUrl: API, fetch: down });
    expect(r502.status).toBe(502);
    expect(await r502.text()).not.toContain("api.internal");
    const slow = vi.fn<typeof fetch>(
      (_u, init) =>
        new Promise((_, reject) => {
          init?.signal?.addEventListener("abort", () => reject(init.signal?.reason));
        }),
    );
    expect((await proxyToApi(req(), ["v1", "me"], { apiUrl: API, fetch: slow, timeoutMs: 20 })).status).toBe(504);
  });

  it("query string gigante é recusada", async () => {
    const fn = upstream(new Response("{}"));
    const r = await proxyToApi(new Request(`http://web/api/v1/me?x=${"a".repeat(3000)}`), ["v1", "me"], { apiUrl: API, fetch: fn });
    expect(r.status).toBe(404);
  });

  it("PDF de ver e baixar passa com o nome, as defesas e mais tempo", async () => {
    const id = "6f0c2b1e-4f7d-4a9b-9a53-0d6f5c1e2a3b";
    let signal: AbortSignal | undefined;
    const fn = vi.fn(async (_url: URL | RequestInfo, init?: RequestInit) => {
      signal = init?.signal ?? undefined;
      return new Response("%PDF-1.7", {
        headers: {
          "content-type": "application/pdf",
          "content-disposition": "inline; filename=\"laudo.pdf\"",
          "content-length": "8",
          "x-content-type-options": "nosniff",
          "referrer-policy": "no-referrer",
          "cross-origin-resource-policy": "same-origin",
          "x-interno": "nao-passa",
        },
      });
    });
    const r = await proxyToApi(
      new Request(`http://web/api/v1/documents/${id}/content?t=segredo`),
      ["v1", "documents", id, "content"],
      { apiUrl: API, fetch: fn as unknown as typeof fetch },
    );
    expect(await r.text()).toBe("%PDF-1.7");
    expect(r.headers.get("content-disposition")).toBe('inline; filename="laudo.pdf"');
    expect(r.headers.get("x-content-type-options")).toBe("nosniff");
    expect(r.headers.get("referrer-policy")).toBe("no-referrer");
    expect(r.headers.get("x-interno")).toBeNull();
    expect(String(fn.mock.calls[0][0])).toContain("?t=segredo");
    expect(signal).toBeDefined();
  });

  it("progresso em tempo real passa em fluxo, com Last-Event-ID e o tempo limite longo", async () => {
    const fn = upstream(new Response("retry: 3000\n\n", { headers: { "content-type": "text/event-stream" } }));
    const r = await proxyToApi(
      new Request("http://web/api/v1/documents/events", { headers: { "last-event-id": "42", authorization: "Bearer t" } }),
      ["v1", "documents", "events"],
      { apiUrl: API, fetch: fn },
    );
    expect(r.headers.get("content-type")).toBe("text/event-stream");
    expect(await r.text()).toBe("retry: 3000\n\n");
    expect(call(fn).headers.get("last-event-id")).toBe("42");
  });
});

