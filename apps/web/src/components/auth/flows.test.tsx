import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMAIL_FIXTURE, PASSWORD_FIXTURE } from "./test-fixtures";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, push: vi.fn() }) }));

import { NewPasswordFlow, VerifyEmailFlow } from "./email-link-flows";
import { LoginFlow } from "./login-flow";
import { MfaInvite } from "./mfa-invite";
import { ageOn, RegisterFlow } from "./register-flow";
import { isAuthenticated, resetSessionForTests, setSession } from "@/lib/api/session";
import consent from "@/content/consent.json";

type Route = (body: unknown, request: Request) => Response | Promise<Response>;
let routes: Record<string, Route> = {};
const calls: { path: string; body: unknown; request: Request }[] = [];

function json(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json", ...headers },
  });
}

beforeEach(() => {
  routes = {};
  calls.length = 0;
  replace.mockReset();
  resetSessionForTests();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
      const path = new URL(request.url).pathname;
      const text = await request.clone().text();
      const body = text ? JSON.parse(text) : null;
      calls.push({ path, body, request });
      const route = routes[path];
      if (!route) throw new Error(`rota inesperada ${path}`);
      return route(body, request);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.location.hash = "";
});

const type = (label: RegExp | string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("login", () => {
  it("senha errada mostra o aviso e não cria sessão", async () => {
    routes["/api/v1/auth/login"] = () => json(401, { code: "invalid_credentials" });
    render(<LoginFlow />);
    type("E-mail", EMAIL_FIXTURE);
    type("Senha", "errada");
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("E-mail ou senha incorretos");
    expect(isAuthenticated()).toBe(false);
    expect(calls[0].request.headers.get("x-requested-with")).toBe("health-body");
  });

  it("conta bloqueada mostra a contagem e desativa o botão", async () => {
    routes["/api/v1/auth/login"] = () => json(429, { code: "login_locked", retry_after: 872 }, { "retry-after": "872" });
    render(<LoginFlow />);
    type("E-mail", EMAIL_FIXTURE);
    type("Senha", "x");
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Por segurança, tente de novo em 14:32");
    expect(screen.getByRole("button", { name: "Entrar" })).toBeDisabled();
  });

  it("e-mail não confirmado oferece reenviar a confirmação", async () => {
    routes["/api/v1/auth/login"] = () => json(403, { code: "email_not_verified" });
    routes["/api/v1/auth/resend-verification"] = () => json(202, { status: "verification_sent" });
    render(<LoginFlow />);
    type("E-mail", EMAIL_FIXTURE);
    type("Senha", PASSWORD_FIXTURE);
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    fireEvent.click(await screen.findByRole("button", { name: "Reenviar e-mail de confirmação" }));
    expect(await screen.findByRole("status")).toHaveTextContent("enviamos um novo link");
    expect(calls.at(-1)?.body).toEqual({ email: EMAIL_FIXTURE });
  });

  it("sem MFA, entra com o token só na memória e é convidado a ativar a verificação", async () => {
    routes["/api/v1/auth/login"] = () => json(200, { status: "authenticated", access_token: "tok", expires_in: 600 });
    render(<LoginFlow />);
    type("E-mail", `  ${EMAIL_FIXTURE} `);
    type("Senha", PASSWORD_FIXTURE);
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/proteja-sua-conta"));
    expect(calls[0].body).toEqual({ email: EMAIL_FIXTURE, password: PASSWORD_FIXTURE });
    expect(isAuthenticated()).toBe(true);
    expect(window.localStorage.length + window.sessionStorage.length).toBe(0);
  });

  it("com MFA, pede o código, envia ao completar 6 dígitos e entra", async () => {
    routes["/api/v1/auth/login"] = () => json(200, { status: "mfa_required", mfa_token: "desafio" });
    let tries = 0;
    routes["/api/v1/auth/mfa/verify"] = () =>
      ++tries === 1
        ? json(401, { code: "invalid_code" })
        : json(200, { status: "authenticated", access_token: "tok", expires_in: 600 });
    render(<LoginFlow />);
    type("E-mail", EMAIL_FIXTURE);
    type("Senha", PASSWORD_FIXTURE);
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    expect(await screen.findByRole("heading", { name: "Verifique sua identidade" })).toBeInTheDocument();
    expect(screen.queryByText(/Confiar neste dispositivo/)).toBeNull();
    type("Código de 6 dígitos", "12a3456");
    expect(await screen.findByRole("alert")).toHaveTextContent("Código incorreto");
    expect(calls.at(-1)?.body).toEqual({ mfa_token: "desafio", code: "123456" });
    type("Código de 6 dígitos", "654321");
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
  });

  it("código de recuperação informa quantos restam e desafio vencido volta ao login", async () => {
    routes["/api/v1/auth/login"] = () => json(200, { status: "mfa_required", mfa_token: "desafio" });
    routes["/api/v1/auth/mfa/verify"] = (body) =>
      (body as { recovery_code?: string }).recovery_code === "abcd-efgh-jkmn"
        ? json(200, { status: "authenticated", access_token: "t", expires_in: 600, recovery_codes_left: 7 })
        : json(401, { code: "invalid_challenge" });
    render(<LoginFlow />);
    type("E-mail", EMAIL_FIXTURE);
    type("Senha", PASSWORD_FIXTURE);
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    fireEvent.click(await screen.findByRole("button", { name: "Usar código de recuperação" }));
    type("Código de recuperação", "abcd-efgh-jkmn");
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/?recuperacao=7"));
  });

  it("desafio vencido volta à etapa de senha com aviso", async () => {
    routes["/api/v1/auth/login"] = () => json(200, { status: "mfa_required", mfa_token: "desafio" });
    routes["/api/v1/auth/mfa/verify"] = () => json(401, { code: "invalid_challenge" });
    render(<LoginFlow />);
    type("E-mail", EMAIL_FIXTURE);
    type("Senha", PASSWORD_FIXTURE);
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    await screen.findByRole("heading", { name: "Verifique sua identidade" });
    type("Código de 6 dígitos", "111111");
    expect(await screen.findByRole("alert")).toHaveTextContent("Sua verificação expirou");
    expect(screen.getByRole("heading", { name: "Entrar" })).toBeInTheDocument();
  });

  it("API fora do ar mostra mensagem de indisponível", async () => {
    routes["/api/v1/auth/login"] = () => new Response("", { status: 502 });
    render(<LoginFlow />);
    type("E-mail", EMAIL_FIXTURE);
    type("Senha", "x");
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Serviço indisponível");
  });
});

describe("cadastro", () => {
  const fill = (over: Partial<Record<string, string>> = {}) => {
    type("Nome", over.nome ?? "Marina");
    type("Data de nascimento", over.nascimento ?? "1990-05-20");
    type("E-mail", over.email ?? EMAIL_FIXTURE);
    type("Senha", over.senha ?? PASSWORD_FIXTURE);
  };

  it("idade em anos completos, com aniversário no dia", () => {
    const today = new Date(2026, 11, 27);
    expect(ageOn("2008-12-27", today)).toBe(18);
    expect(ageOn("2008-12-28", today)).toBe(17);
    expect(ageOn("", today)).toBeNull();
  });

  it("sem preencher nada, mostra o resumo dos erros com link para cada campo", async () => {
    render(<RegisterFlow />);
    fireEvent.click(screen.getByRole("button", { name: "Criar conta" }));
    const summary = await screen.findByRole("alert");
    expect(summary).toHaveTextContent("Corrija 6 campos");
    const link = screen.getByRole("link", { name: "Informe como quer ser chamado." });
    expect(link).toHaveAttribute("href", "#cadastro-nome");
    expect(screen.getByLabelText("Nome")).toHaveAttribute("aria-invalid", "true");
    expect(calls).toHaveLength(0);
  });

  it("menor de 18 anos não chega a enviar", async () => {
    render(<RegisterFlow />);
    const year = new Date().getFullYear() - 17;
    fill({ nascimento: `${year}-01-01` });
    fireEvent.click(screen.getByRole("checkbox", { name: /Li e aceito/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Autorizo o tratamento/ }));
    fireEvent.click(screen.getByRole("button", { name: "Criar conta" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("18 anos ou mais");
    expect(calls).toHaveLength(0);
  });

  it("envia as versões dos textos mostrados e mostra a tela de confirmação", async () => {
    routes["/api/v1/auth/register"] = () => json(202, { status: "verification_sent" });
    render(<RegisterFlow />);
    fill();
    fireEvent.click(screen.getByRole("checkbox", { name: /Li e aceito/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Autorizo o tratamento/ }));
    await act(async () => {
      await new Promise((r) => setTimeout(r, 400)); // medidor de força (atraso de 250 ms + dicionários)
    });
    fireEvent.click(screen.getByRole("button", { name: "Criar conta" }));
    expect(await screen.findByRole("heading", { name: "Confirme seu e-mail" })).toBeInTheDocument();
    expect(calls[0].body).toEqual({
      display_name: "Marina",
      birth_date: "1990-05-20",
      email: EMAIL_FIXTURE,
      password: PASSWORD_FIXTURE,
      accept_terms: true,
      accept_health_data: true,
      terms_version: consent.terms.version,
      health_data_version: consent.health_data.version,
    });
    expect(screen.getByRole("button", { name: "Reenviar e-mail" })).toBeDisabled(); // espera de 1 minuto
  });

  it("erros por campo vindos da API aparecem no campo", async () => {
    routes["/api/v1/auth/register"] = () =>
      json(422, { errors: [{ field: "password", code: "password_contains_email" }] });
    render(<RegisterFlow />);
    fill();
    fireEvent.click(screen.getByRole("checkbox", { name: /Li e aceito/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Autorizo o tratamento/ }));
    await act(async () => {
      await new Promise((r) => setTimeout(r, 400));
    });
    fireEvent.click(screen.getByRole("button", { name: "Criar conta" }));
    expect(await screen.findByRole("link", { name: "Não use o início do seu e-mail na senha." })).toBeInTheDocument();
  });

  it("senha comum é barrada no navegador pelo medidor", async () => {
    render(<RegisterFlow />);
    fill({ senha: "123456789012" });
    expect(await screen.findByText("Senha fraca", {}, { timeout: 3000 })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: /Li e aceito/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Autorizo o tratamento/ }));
    fireEvent.click(screen.getByRole("button", { name: "Criar conta" }));
    expect(await screen.findByRole("link", { name: /fácil de adivinhar/ })).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });
});

describe("links do e-mail", () => {
  it("confirmação lê o token do fragmento, apaga do endereço e confirma uma vez só", async () => {
    window.history.replaceState(null, "", "/verificar-email#token=uid.segredo");
    routes["/api/v1/auth/verify-email"] = () => json(200, { status: "verified" });
    render(<VerifyEmailFlow />);
    expect(await screen.findByRole("heading", { name: "E-mail confirmado" })).toBeInTheDocument();
    expect(window.location.hash).toBe("");
    expect(calls.filter((c) => c.path === "/api/v1/auth/verify-email")).toHaveLength(1);
    expect(calls[0].body).toEqual({ token: "uid.segredo" });
  });

  it("link vencido oferece pedir outro", async () => {
    window.history.replaceState(null, "", "/verificar-email#token=uid.velho");
    routes["/api/v1/auth/verify-email"] = () => json(400, { title: "Link inválido" });
    routes["/api/v1/auth/resend-verification"] = () => json(202, { status: "verification_sent" });
    render(<VerifyEmailFlow />);
    expect(await screen.findByRole("heading", { name: "Este link não funciona mais" })).toBeInTheDocument();
    type("E-mail", EMAIL_FIXTURE);
    fireEvent.click(screen.getByRole("button", { name: "Enviar novo link" }));
    expect(await screen.findByRole("status")).toHaveTextContent("enviamos um link novo");
  });

  it("sem token, nova senha mostra o link inválido", async () => {
    window.history.replaceState(null, "", "/nova-senha");
    render(<NewPasswordFlow />);
    expect(await screen.findByRole("heading", { name: "Este link não funciona mais" })).toBeInTheDocument();
  });

  it("nova senha confere a confirmação e volta ao login com aviso", async () => {
    window.history.replaceState(null, "", "/nova-senha#token=uid.ok");
    routes["/api/v1/auth/password/reset"] = () => json(200, { status: "password_reset" });
    render(<NewPasswordFlow />);
    await screen.findByRole("heading", { name: "Crie uma nova senha" });
    type("Nova senha", PASSWORD_FIXTURE);
    type("Confirmar nova senha", "outra coisa qualquer");
    await act(async () => {
      await new Promise((r) => setTimeout(r, 400));
    });
    fireEvent.click(screen.getByRole("button", { name: "Salvar nova senha" }));
    expect(await screen.findByText("As senhas não são iguais.")).toBeInTheDocument();
    expect(calls).toHaveLength(0);
    type("Confirmar nova senha", PASSWORD_FIXTURE);
    fireEvent.click(screen.getByRole("button", { name: "Salvar nova senha" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/entrar?aviso=senha-alterada"));
    expect(calls[0].body).toEqual({ token: "uid.ok", password: PASSWORD_FIXTURE });
  });
});

describe("convite para ativar o MFA (decisão D1)", () => {
  const me = (mfa_enabled: boolean) => () => json(200, { email: EMAIL_FIXTURE, display_name: "Marina", mfa_enabled });

  it("sem MFA, oferece ativar agora ou seguir", async () => {
    setSession("tok", 600);
    routes["/api/v1/me"] = me(false);
    render(<MfaInvite />);
    const heading = await screen.findByRole("heading", { name: "Proteja sua conta" });
    await waitFor(() => expect(heading).toHaveFocus()); // o foco vem num efeito depois de desenhar
    expect(screen.getByRole("link", { name: "Ativar agora" })).toHaveAttribute(
      "href",
      "/verificacao-em-duas-etapas?origem=convite",
    );
    expect(screen.getByRole("link", { name: "Agora não" })).toHaveAttribute("href", "/");
    expect(replace).not.toHaveBeenCalled();
  });

  it("quem já tem MFA segue direto para o início", async () => {
    setSession("tok", 600);
    routes["/api/v1/me"] = me(true);
    render(<MfaInvite />);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
    expect(screen.queryByRole("heading", { name: "Proteja sua conta" })).toBeNull();
  });

  it("sem sessão, volta ao login", async () => {
    routes["/api/v1/auth/refresh"] = () => json(401, { code: "session_expired" });
    render(<MfaInvite />);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/entrar"));
  });
});
