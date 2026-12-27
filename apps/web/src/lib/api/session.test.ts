// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";

import { createAuthFetch, isAuthenticated, logout, onSessionChange, refreshSession, resetSessionForTests, setSession } from "./session";

afterEach(() => resetSessionForTests());

const ok = (body: unknown) => Response.json(body);
const unauthorized = () => new Response(null, { status: 401 });

function router(routes: Record<string, () => Response | Promise<Response>>) {
  return vi.fn<typeof fetch>(async (input) => {
    const req = input instanceof Request ? input : new Request(new URL(String(input), "http://web"));
    const path = new URL(req.url, "http://web").pathname;
    const handler = routes[path];
    if (!handler) throw new Error(`rota inesperada ${path}`);
    return handler();
  });
}

const sent = (fn: ReturnType<typeof router>, i: number) => {
  const input = fn.mock.calls[i][0];
  return input instanceof Request ? input : new Request(new URL(String(input), "http://web"), fn.mock.calls[i][1]);
};

describe("sessão em memória", () => {
  it("não grava nada em armazenamento do navegador", () => {
    const storage = { setItem: vi.fn() };
    vi.stubGlobal("localStorage", storage);
    vi.stubGlobal("sessionStorage", storage);
    setSession("tok", 600);
    expect(storage.setItem).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });

  it("põe o Bearer e o cabeçalho anti-CSRF", async () => {
    setSession("tok-1", 600);
    const fn = router({ "/api/v1/me": () => ok({ id: 1 }) });
    const r = await createAuthFetch(fn)(new Request("http://web/api/v1/me"));
    expect(r.status).toBe(200);
    expect(sent(fn, 0).headers.get("authorization")).toBe("Bearer tok-1");
    expect(sent(fn, 0).headers.get("x-requested-with")).toBe("health-body");
  });

  it("com 401, renova uma vez e repete a requisição com o token novo (inclusive o corpo)", async () => {
    setSession("velho", 600);
    let calls = 0;
    const fn = router({
      "/api/v1/me/profile": () => (++calls === 1 ? unauthorized() : ok({ saved: true })),
      "/api/v1/auth/refresh": () => ok({ access_token: "novo", expires_in: 600 }),
    });
    const body = JSON.stringify({ height_cm: 170 });
    const r = await createAuthFetch(fn)(new Request("http://web/api/v1/me/profile", { method: "PUT", body }));
    expect(await r.json()).toEqual({ saved: true });
    expect(fn).toHaveBeenCalledTimes(3);
    const retry = sent(fn, 2);
    expect(retry.headers.get("authorization")).toBe("Bearer novo");
    expect(await retry.text()).toBe(body);
    expect(sent(fn, 1).headers.get("x-requested-with")).toBe("health-body");
  });

  it("várias requisições com 401 ao mesmo tempo disparam uma só renovação", async () => {
    setSession("velho", 600);
    let refreshes = 0;
    const seen = new Set<string>();
    const fn = vi.fn<typeof fetch>(async (input, init) => {
      const req = input instanceof Request ? input : new Request(new URL(String(input), "http://web"), init);
      const path = new URL(req.url).pathname;
      if (path === "/api/v1/auth/refresh") {
        refreshes++;
        await new Promise((r) => setTimeout(r, 10));
        return ok({ access_token: "novo", expires_in: 600 });
      }
      const auth = req.headers.get("authorization") ?? "";
      seen.add(auth);
      return auth === "Bearer novo" ? ok({}) : unauthorized();
    });
    const f = createAuthFetch(fn);
    const rs = await Promise.all([1, 2, 3, 4].map(() => f(new Request("http://web/api/v1/me"))));
    expect(rs.map((r) => r.status)).toEqual([200, 200, 200, 200]);
    expect(refreshes).toBe(1);
  });

  it("se a renovação falha, a sessão acaba e o 401 chega a quem chamou", async () => {
    setSession("velho", 600);
    const changes: boolean[] = [];
    onSessionChange((a) => changes.push(a));
    const fn = router({ "/api/v1/me": unauthorized, "/api/v1/auth/refresh": unauthorized });
    const r = await createAuthFetch(fn)(new Request("http://web/api/v1/me"));
    expect(r.status).toBe(401);
    expect(isAuthenticated()).toBe(false);
    expect(changes).toEqual([false]);
  });

  it("401 do login (senha errada) não tenta renovar", async () => {
    const fn = router({ "/api/v1/auth/login": unauthorized });
    const r = await createAuthFetch(fn)(new Request("http://web/api/v1/auth/login", { method: "POST", body: "{}" }));
    expect(r.status).toBe(401);
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it("renova antes de usar um token prestes a vencer", async () => {
    setSession("quase", 10); // vence em 10 s, abaixo da margem de 30 s
    const fn = router({
      "/api/v1/auth/refresh": () => ok({ access_token: "fresco", expires_in: 600 }),
      "/api/v1/me": () => ok({}),
    });
    await createAuthFetch(fn)(new Request("http://web/api/v1/me"));
    expect(sent(fn, 1).headers.get("authorization")).toBe("Bearer fresco");
  });

  it("ao abrir a página, refreshSession recupera a sessão pelo cookie", async () => {
    const fn = router({ "/api/v1/auth/refresh": () => ok({ access_token: "t", expires_in: 600 }) });
    expect(await refreshSession(fn)).toBe(true);
    expect(isAuthenticated()).toBe(true);
    expect(sent(fn, 0).headers.get("x-requested-with")).toBe("health-body");
  });

  it("rede fora na renovação não derruba a sessão", async () => {
    setSession("t", 600);
    const fn = vi.fn<typeof fetch>(async () => {
      throw new TypeError("offline");
    });
    expect(await refreshSession(fn)).toBe(false);
    expect(isAuthenticated()).toBe(true);
  });

  it("logout chama a API e limpa a memória mesmo se a API falhar", async () => {
    setSession("t", 600);
    const fn = vi.fn<typeof fetch>(async () => {
      throw new TypeError("offline");
    });
    await expect(logout(fn)).rejects.toThrow();
    expect(isAuthenticated()).toBe(false);
  });
});
