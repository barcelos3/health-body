import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMAIL_FIXTURE, PASSWORD_FIXTURE } from "@/components/auth/test-fixtures";

const replace = vi.fn();
let pathname = "/perfil";
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, push: vi.fn() }), usePathname: () => pathname }));

import { AccountShell, backHref, initials } from "./account-shell";
import { groupSecret, MfaSetup } from "./mfa-setup";
import { AUDIT_LABELS, PrivacyPage } from "./privacy-page";
import { parseWeight, ProfilePage } from "./profile-page";
import { SecurityPage } from "./security-page";
import { resetSessionForTests, setSession } from "@/lib/api/session";

type Route = (body: unknown, request: Request) => Response | Promise<Response>;
let routes: Record<string, Route> = {};
const calls: { method: string; path: string; body: unknown }[] = [];
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const ME = {
  id: "00000000-0000-4000-8000-000000000001",
  email: EMAIL_FIXTURE,
  display_name: "Marina Alves",
  email_verified: true,
  email_verified_at: "2026-12-12T14:03:00Z",
  mfa_enabled: false,
  mfa_enabled_at: null,
  mfa_recovery_codes_left: null,
  password_changed_at: "2026-09-20T10:00:00Z",
};

beforeEach(() => {
  routes = { "GET /api/v1/me": () => json(200, ME) };
  calls.length = 0;
  replace.mockReset();
  resetSessionForTests();
  setSession("tok", 600);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
      const path = new URL(request.url).pathname;
      const text = await request.clone().text();
      const body = text ? JSON.parse(text) : null;
      calls.push({ method: request.method, path, body });
      const route = routes[`${request.method} ${path}`];
      if (!route) throw new Error(`rota inesperada ${request.method} ${path}`);
      return route(body, request);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const inShell = (ui: React.ReactNode) => render(<AccountShell>{ui}</AccountShell>);
const sent = (method: string, path: string) => calls.find((c) => c.method === method && c.path === path);

describe("utilitários", () => {
  it("iniciais, peso em pt-BR e chave em grupos", () => {
    expect(initials("Marina Alves", EMAIL_FIXTURE)).toBe("MA");
    expect(initials("Mari", EMAIL_FIXTURE)).toBe("MA");
    expect(initials(null, "zoe@exemplo.com")).toBe("ZO");
    expect(parseWeight(" 62,5 ")).toBe("62.5");
    expect(parseWeight("")).toBeNull();
    expect(groupSecret("JBSWY3DPEHPK3PXP")).toBe("JBSW Y3DP EHPK 3PXP");
  });

  it("toda ação auditada tem nome na tela", () => {
    for (const action of ["login", "password_changed", "mfa_enabled", "consent_revoked", "sessions_ended_others", "health_data_purged"]) {
      expect(AUDIT_LABELS[action]).toBeTruthy();
    }
  });
});

describe("moldura da conta", () => {
  it("sem sessão e sem cookie, vai para o login", async () => {
    resetSessionForTests();
    routes["POST /api/v1/auth/refresh"] = () => json(401, { code: "session_expired" });
    inShell(<p>conteúdo</p>);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/entrar"));
    expect(screen.queryByText("conteúdo")).toBeNull();
  });

  it("mostra o nome, as abas e marca a aba atual", async () => {
    pathname = "/perfil/seguranca";
    inShell(<p>conteúdo</p>);
    expect(await screen.findByText("conteúdo")).toBeInTheDocument();
    expect(screen.getAllByText("Marina Alves").length).toBeGreaterThan(0);
    const current = screen.getAllByRole("link", { current: "page" }).map((l) => l.textContent);
    expect(current).toContain("Segurança");
    const menu = screen.getByRole("navigation", { name: "Menu principal" });
    expect(within(menu).getByRole("link", { name: "Exames" })).toHaveAttribute("href", "/exames");
    expect(within(menu).getByRole("link", { name: "Tendências" })).toHaveAttribute("href", "/tendencias");
    expect(screen.getByRole("button", { name: "Sair da conta" })).toBeInTheDocument(); // celular
    // Celular (Fase 5, D2): abas, "Enviar exames" no meio, avatar para o Perfil e "voltar" na tela de dentro.
    const tabs = screen.getByRole("navigation", { name: "Abas" });
    expect(within(tabs).getAllByRole("link").map((l) => l.getAttribute("href"))).toEqual(["/", "/exames", "/documentos", "/tendencias", "/documentos"]);
    expect(within(tabs).getByRole("link", { name: "Enviar exames" })).toBeInTheDocument();
    expect(within(tabs).getByRole("link", { name: "Tendências" })).toHaveAttribute("href", "/tendencias");
    expect(within(screen.getByRole("main")).getByRole("link", { name: "Perfil" })).toHaveAttribute("href", "/perfil");
    expect(screen.getByRole("link", { name: "Voltar" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: /abrir o perfil/ })).toHaveAttribute("href", "/perfil");
  });

  it("aba ativa e voltar só nas telas de dentro", async () => {
    pathname = "/exames";
    inShell(<p>conteúdo</p>);
    await screen.findByText("conteúdo");
    const tabs = screen.getByRole("navigation", { name: "Abas" });
    expect(within(tabs).getByRole("link", { current: "page" })).toHaveTextContent("Exames");
    expect(screen.queryByRole("link", { name: "Voltar" })).toBeNull();
  });

  it("para onde o voltar leva", () => {
    expect(["/", "/exames", "/documentos", "/tendencias"].map(backHref)).toEqual([null, null, null, null]);
    expect(backHref("/exames/123")).toBe("/exames");
    expect(backHref("/exames/analito/ldl")).toBe("/exames");
    expect(backHref("/insights")).toBe("/");
    expect(backHref("/perfil/seguranca")).toBe("/");
  });
});

describe("perfil de saúde", () => {
  beforeEach(() => {
    pathname = "/perfil";
    routes["GET /api/v1/me/profile"] = () =>
      json(200, { birth_date: "1988-03-14", sex_at_birth: null, height_cm: null, weight_kg: null, timezone: "America/Sao_Paulo" });
  });

  it("carrega, converte o peso e salva", async () => {
    routes["PUT /api/v1/me/profile"] = (body) => json(200, { ...(body as object) });
    inShell(<ProfilePage />);
    await screen.findByDisplayValue("1988-03-14");
    fireEvent.click(screen.getByRole("radio", { name: "Feminino" }));
    type("Altura (cm)", "165");
    type("Peso (kg)", "62,5");
    fireEvent.click(screen.getByRole("button", { name: "Salvar alterações" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Dados de saúde salvos");
    expect(sent("PUT", "/api/v1/me/profile")?.body).toEqual({
      birth_date: "1988-03-14",
      sex_at_birth: "female",
      timezone: "America/Sao_Paulo",
      height_cm: 165,
      weight_kg: "62.5",
    });
  });

  it("com o consentimento revogado, explica e leva à Privacidade", async () => {
    routes["PUT /api/v1/me/profile"] = () => json(403, { code: "consent_required" });
    inShell(<ProfilePage />);
    await screen.findByDisplayValue("1988-03-14");
    fireEvent.click(screen.getByRole("button", { name: "Salvar alterações" }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByRole("link", { name: "Privacidade" })).toHaveAttribute("href", "/perfil/privacidade");
  });

  it("menor de idade e faixa de altura mostram o erro no campo", async () => {
    routes["PUT /api/v1/me/profile"] = () =>
      json(422, { errors: [{ field: "birth_date", code: "underage" }, { field: "height_cm", code: "less_than_equal" }] });
    inShell(<ProfilePage />);
    await screen.findByDisplayValue("1988-03-14");
    fireEvent.click(screen.getByRole("button", { name: "Salvar alterações" }));
    expect(await screen.findByText("É preciso ter 18 anos ou mais para criar uma conta.")).toBeInTheDocument();
    expect(screen.getByText("Use um valor entre 50 e 250 cm.")).toBeInTheDocument();
  });

  it("muda o nome de exibição", async () => {
    routes["PATCH /api/v1/me"] = (body) => {
      routes["GET /api/v1/me"] = () => json(200, { ...ME, display_name: "Mari" });
      return json(200, { ...ME, ...(body as object) });
    };
    inShell(<ProfilePage />);
    await screen.findByDisplayValue("Marina Alves");
    type("Nome", "Mari");
    fireEvent.click(screen.getByRole("button", { name: "Salvar" }));
    expect(await screen.findByText("Nome atualizado.")).toBeInTheDocument();
    expect(sent("PATCH", "/api/v1/me")?.body).toEqual({ display_name: "Mari" });
  });
});

describe("segurança", () => {
  beforeEach(() => {
    pathname = "/perfil/seguranca";
    routes["GET /api/v1/me/sessions"] = () =>
      json(200, {
        sessions: [
          { id: "s1", device: "Chrome no Linux", created_at: ME.email_verified_at, last_used_at: new Date().toISOString(), current: true },
          { id: "s2", device: "Safari no iPhone", created_at: ME.email_verified_at, last_used_at: "2026-12-20T10:00:00Z", current: false },
        ],
      });
  });

  it("troca a senha, passa a usar a sessão nova e informa quantos dispositivos saíram", async () => {
    const seen: string[] = [];
    routes["GET /api/v1/me"] = (_body, request) => (seen.push(request.headers.get("authorization") ?? ""), json(200, ME));
    routes["POST /api/v1/me/password"] = (body) =>
      (body as { current_password: string }).current_password === PASSWORD_FIXTURE
        ? json(200, {
            status: "password_changed",
            sessions_ended: 2,
            access_token: "token-da-sessao-nova",
            token_type: "bearer",
            expires_in: 600,
          })
        : json(400, { code: "invalid_current_password" });
    inShell(<SecurityPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Alterar senha" }));
    type("Senha atual", "errada");
    type("Nova senha", "outra-frase-bem-longa-e-unica-42");
    type("Confirmar nova senha", "outra-frase-bem-longa-e-unica-42");
    // Primeiro uso do medidor neste arquivo: espera os dicionários do zxcvbn carregarem.
    expect(await screen.findByText(/Senha (forte|muito forte)/, {}, { timeout: 15_000 })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Salvar nova senha" }));
    expect(await screen.findByText("Senha atual incorreta.")).toBeInTheDocument();
    type("Senha atual", PASSWORD_FIXTURE);
    fireEvent.click(screen.getByRole("button", { name: "Salvar nova senha" }));
    expect(await screen.findByText("Senha alterada. 2 outros dispositivos saíram da conta.")).toBeInTheDocument();
    // A recarga depois da troca já vai com o token da sessão nova.
    expect(seen.at(-1)).toBe("Bearer token-da-sessao-nova");
  }, 20_000);

  it("recusa senha nova que apareceu em vazamentos", async () => {
    routes["POST /api/v1/me/password"] = () =>
      json(422, { title: "Dados inválidos", errors: [{ field: "new_password", code: "password_breached" }] });
    inShell(<SecurityPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Alterar senha" }));
    type("Senha atual", PASSWORD_FIXTURE);
    type("Nova senha", "outra-frase-bem-longa-e-unica-42");
    type("Confirmar nova senha", "outra-frase-bem-longa-e-unica-42");
    expect(await screen.findByText(/Senha (forte|muito forte)/, {}, { timeout: 15_000 })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Salvar nova senha" }));
    expect(
      await screen.findByText("Essa senha já apareceu em vazamentos de outros sites. Escolha outra."),
    ).toBeInTheDocument();
  }, 20_000);

  it("encerra uma sessão e sai dos outros dispositivos", async () => {
    routes["DELETE /api/v1/me/sessions/s2"] = () => new Response(null, { status: 204 });
    routes["DELETE /api/v1/me/sessions"] = () => json(200, { sessions_ended: 1 });
    inShell(<SecurityPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Encerrar Safari no iPhone" }));
    expect(await screen.findByText("Sessão encerrada.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Sair de todos os outros dispositivos" }));
    expect(await screen.findByText("1 dispositivo saiu da conta.")).toBeInTheDocument();
    expect(screen.getByText("Esta sessão")).toBeInTheDocument();
  });

  it("MFA desativado oferece ativar; ativo mostra códigos e desativa com código de recuperação", async () => {
    inShell(<SecurityPage />);
    expect(await screen.findByRole("link", { name: "Ativar" })).toHaveAttribute("href", "/verificacao-em-duas-etapas");
    cleanup();

    routes["GET /api/v1/me"] = () =>
      json(200, { ...ME, mfa_enabled: true, mfa_enabled_at: "2026-12-12T14:10:00Z", mfa_recovery_codes_left: 9 });
    routes["DELETE /api/v1/auth/mfa"] = () => {
      routes["GET /api/v1/me"] = () => json(200, ME);
      return new Response(null, { status: 204 });
    };
    inShell(<SecurityPage />);
    expect(await screen.findByText("9 de 10 códigos de recuperação restantes")).toBeInTheDocument();
    expect(screen.getByText(/Ativada em 12 dez 2026/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Desativar" }));
    type("Senha", PASSWORD_FIXTURE);
    type("Código do app ou de recuperação", "abcd-efgh-jkmn");
    fireEvent.click(screen.getByRole("button", { name: "Desativar verificação" }));
    expect(await screen.findByText("Verificação em duas etapas desativada.")).toBeInTheDocument();
    expect(sent("DELETE", "/api/v1/auth/mfa")?.body).toEqual({ password: PASSWORD_FIXTURE, recovery_code: "abcd-efgh-jkmn" });
  });
});

describe("privacidade", () => {
  const consents = (healthActive: boolean, insights = false) => ({
    consents: [
      { type: "terms", current_version: "2026-12-27", active: true, version: "2026-12-27", granted_at: ME.email_verified_at, revoked_at: null, needs_reaccept: false, revocable: false },
      {
        type: "health_data", current_version: "2026-12", active: healthActive, version: "2026-12", granted_at: ME.email_verified_at,
        revoked_at: healthActive ? null : "2026-12-27T10:00:00Z", needs_reaccept: !healthActive, revocable: true,
      },
      { type: "ai_processing", current_version: "2026-12-28", active: false, version: null, granted_at: null, revoked_at: null, needs_reaccept: true, revocable: true },
      {
        type: "ai_insights", current_version: "2026-12-28", active: insights, version: insights ? "2026-12-28" : null,
        granted_at: insights ? ME.email_verified_at : null, revoked_at: null, needs_reaccept: !insights, revocable: true,
      },
    ],
    history: [],
    health_data_retained_until: healthActive ? null : "2027-01-26T10:00:00Z",
  });

  beforeEach(() => {
    pathname = "/perfil/privacidade";
    routes["GET /api/v1/me/consents"] = () => json(200, consents(true));
    routes["GET /api/v1/me/exports"] = () => json(200, { items: [], next_allowed_at: null });
    routes["GET /api/v1/me/audit"] = () =>
      json(200, {
        items: [
          { id: 3, action: "login", actor: "user", at: new Date().toISOString(), detail: null, device: "Chrome no Linux" },
          { id: 2, action: "consent_granted", actor: "user", at: ME.email_verified_at, detail: "health_data@2026-12", device: null },
          { id: 1, action: "acao_nova", actor: "user", at: ME.email_verified_at, detail: null, device: null },
        ],
        next_before: null,
      });
  });

  it("revogar dados de saúde pede confirmação, mostra o prazo e recarrega a atividade", async () => {
    routes["DELETE /api/v1/me/consents/health_data"] = () => json(200, consents(false));
    const showModal = vi.fn(function (this: HTMLDialogElement) {
      this.setAttribute("open", "");
    });
    HTMLDialogElement.prototype.showModal = showModal;
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
    inShell(<PrivacyPage />);
    expect(await screen.findByText("Login · Chrome no Linux")).toBeInTheDocument();
    expect(screen.getByText("Consentimento aceito · Dados de saúde")).toBeInTheDocument();
    expect(screen.getByText("Outro evento de segurança")).toBeInTheDocument();
    const healthRow = screen.getByText("Dados de saúde").closest("li") as HTMLElement;
    fireEvent.click(within(healthRow).getByRole("button", { name: "Revogar" }));
    expect(showModal).toHaveBeenCalled();
    expect(sent("DELETE", "/api/v1/me/consents/health_data")).toBeUndefined(); // só depois de confirmar
    fireEvent.click(await screen.findByRole("button", { name: "Revogar e manter por 30 dias" }));
    expect(await screen.findByText(/guardados até 26 jan 2027/)).toBeInTheDocument();
    await waitFor(() => expect(calls.filter((c) => c.path === "/api/v1/me/audit")).toHaveLength(2));
  });

  it("termos não têm Revogar; IA não aceita oferece Aceitar com a versão vigente", async () => {
    routes["POST /api/v1/me/consents"] = () => json(200, consents(true));
    inShell(<PrivacyPage />);
    const termsRow = (await screen.findByText("Termos de uso")).closest("li") as HTMLElement;
    expect(within(termsRow).queryByRole("button", { name: "Revogar" })).toBeNull();
    const aiRow = screen.getByText("Leitura automática por IA").closest("li") as HTMLElement;
    fireEvent.click(within(aiRow).getByRole("button", { name: "Aceitar" }));
    await waitFor(() => expect(sent("POST", "/api/v1/me/consents")?.body).toEqual({ type: "ai_processing", version: "2026-12-28" }));
    expect(await screen.findByRole("link", { name: "Relatório para a consulta (PDF)" })).toHaveAttribute("href", "/relatorio");
  });

  it("ligar os insights passa pelo diálogo do termo; desligar avisa que apaga os já escritos", async () => {
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
    let fail = true;
    routes["POST /api/v1/me/consents"] = () => (fail ? ((fail = false), json(500, {})) : json(200, consents(true, true)));
    routes["DELETE /api/v1/me/consents/ai_insights"] = () => json(200, consents(true, false));
    inShell(<PrivacyPage />);
    const row = async () => (await screen.findByText("Insights da IA")).closest("li") as HTMLElement;
    fireEvent.click(within(await row()).getByRole("button", { name: "Aceitar" }));
    const dialog = await screen.findByRole("dialog", { name: "Ligar os insights da IA?" });
    expect(sent("POST", "/api/v1/me/consents")).toBeUndefined(); // só depois de confirmar no diálogo
    expect(within(dialog).getByText(/Nada de nome, documentos, laboratório ou PDF/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: /termo completo dos insights \(versão 2026-12-28\)/ })).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Ligar insights" }));
    expect(await within(dialog).findByRole("alert")).toBeInTheDocument(); // o erro fica no diálogo
    fireEvent.click(within(dialog).getByRole("button", { name: "Ligar insights" }));
    expect(await screen.findByText("Consentimento de insights da IA aceito.")).toBeInTheDocument();
    expect(sent("POST", "/api/v1/me/consents")?.body).toEqual({ type: "ai_insights", version: "2026-12-28" });
    expect(screen.queryByRole("dialog", { name: "Ligar os insights da IA?" })).toBeNull();
    fireEvent.click(within(await row()).getByRole("button", { name: "Revogar" }));
    const revoke = await screen.findByRole("dialog", { name: "Revogar o consentimento de insights da IA?" });
    expect(within(revoke).getByText(/insights já escritos são apagados e a IA deixa de receber/)).toBeInTheDocument();
    fireEvent.click(within(revoke).getByRole("button", { name: "Desligar e apagar insights" }));
    expect(await screen.findByText("Consentimento de insights da IA revogado.")).toBeInTheDocument();
    expect(sent("DELETE", "/api/v1/me/consents/ai_insights")).toBeDefined();
  });
});

describe("exportar os dados (Fase 6, PR 3)", () => {
  const item = (status: string, extra: Record<string, unknown> = {}) => ({
    id: "00000000-0000-4000-8000-0000000000e1",
    status,
    fail_reason: null,
    created_at: "2026-12-30T22:00:00Z",
    ready_at: status === "ready" ? "2026-12-30T22:40:00Z" : null,
    expires_at: status === "ready" ? "2099-12-31T22:40:00Z" : null,
    downloaded_at: null,
    size_bytes: status === "ready" ? 19_293_798 : null,
    documents: null,
    ...extra,
  });

  beforeEach(() => {
    pathname = "/perfil/privacidade";
    routes["GET /api/v1/me/consents"] = () => json(200, { consents: [], history: [], health_data_retained_until: null });
    routes["GET /api/v1/me/audit"] = () => json(200, { items: [], next_before: null });
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
  });

  it("pede com a senha: erro no campo, depois prepara e consulta até ficar pronta", async () => {
    let list = { items: [] as unknown[], next_allowed_at: null as string | null };
    routes["GET /api/v1/me/exports"] = () => json(200, list);
    let attempt = 0;
    routes["POST /api/v1/me/exports"] = (body) => {
      attempt += 1;
      if ((body as { password: string }).password !== PASSWORD_FIXTURE) return json(400, { code: "invalid_current_password" });
      list = { items: [item("pending")], next_allowed_at: "2099-01-01T00:00:00Z" };
      return json(202, item("pending"));
    };
    inShell(<PrivacyPage />);
    const start = await screen.findByRole("button", { name: "Exportar meus dados" });
    await waitFor(() => expect(start).toBeEnabled()); // depois de carregar a lista
    fireEvent.click(start);
    const dialog = await screen.findByRole("dialog", { name: "Exportar todos os seus dados?" });
    expect(within(dialog).getByText(/sem nenhum dado no texto/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Preparar exportação" }));
    expect(await within(dialog).findByText("Digite a sua senha.")).toBeInTheDocument();
    expect(attempt).toBe(0);
    type("Confirme com a sua senha", "errada");
    fireEvent.click(within(dialog).getByRole("button", { name: "Preparar exportação" }));
    expect(await within(dialog).findByText("Senha incorreta.")).toBeInTheDocument();
    type("Confirme com a sua senha", PASSWORD_FIXTURE);
    fireEvent.click(within(dialog).getByRole("button", { name: "Preparar exportação" }));
    expect(await screen.findByText(/Preparando seus dados em JSON e os PDFs originais/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Preparando a exportação/ })).toBeDisabled();
    expect(screen.queryByRole("dialog", { name: "Exportar todos os seus dados?" })).toBeNull();

    // O worker terminou: a próxima consulta (a cada 5 s) mostra pronta.
    list = { items: [item("ready")], next_allowed_at: "2099-01-01T00:00:00Z" };
    expect(await screen.findByText(/1 arquivo ZIP de 18 MB/, {}, { timeout: 7000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Baixar exportação (ZIP)" })).toBeEnabled();
  }, 10_000);

  it("pronta baixa pelo link de uso único; expirada pede outra; falha explica", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    routes["GET /api/v1/me/exports"] = () => json(200, { items: [item("ready")], next_allowed_at: null });
    routes["POST /api/v1/me/exports/00000000-0000-4000-8000-0000000000e1/link"] = () =>
      json(200, { url: "/api/v1/me/exports/e1/content?t=segredo", expires_in: 60 });
    inShell(<PrivacyPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Baixar exportação (ZIP)" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/api/v1/me/exports/e1/content?t=segredo"));
    cleanup();

    routes["GET /api/v1/me/exports"] = () => json(200, { items: [item("expired")], next_allowed_at: null });
    inShell(<PrivacyPage />);
    expect(await screen.findByText(/A exportação de 30 dez 2026 expirou e o arquivo foi apagado/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Exportar meus dados" })).toBeEnabled();
    cleanup();

    routes["GET /api/v1/me/exports"] = () =>
      json(200, { items: [item("failed", { fail_reason: "too_large" })], next_allowed_at: "2099-01-01T00:00:00Z" });
    inShell(<PrivacyPage />);
    expect(await screen.findByText(/passam do tamanho máximo de uma exportação/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Exportar meus dados" })).toBeDisabled(); // um pedido por hora
    expect(screen.getByText(/Dá para pedir outra exportação a partir de/)).toBeInTheDocument();
  });

  it("eventos da exportação têm nome na atividade", () => {
    expect(AUDIT_LABELS.export_requested).toBe("Exportação dos dados pedida");
    expect(AUDIT_LABELS.export_downloaded).toBe("Exportação dos dados baixada");
  });
});

describe("atividade com filtros (Fase 6, PR 6)", () => {
  it("grupo e período vão na consulta; documento mostra o nome; sem eventos explica", async () => {
    pathname = "/perfil/privacidade";
    routes["GET /api/v1/me/consents"] = () => json(200, { consents: [], history: [], health_data_retained_until: null });
    routes["GET /api/v1/me/exports"] = () => json(200, { items: [], next_allowed_at: null });
    const queries: string[] = [];
    routes["GET /api/v1/me/audit"] = (_b, request) => {
      const q = new URL(request.url).searchParams;
      queries.push(`${q.get("category") ?? "todos"}:${q.get("days") ?? "sempre"}`);
      if (q.get("category") === "security") return json(200, { items: [], next_before: null });
      return json(200, {
        items: [
          {
            id: 9, action: "document_viewed", actor: "user", at: new Date().toISOString(), detail: null, device: null,
            category: "documents", document: "perfil-lipidico.pdf",
          },
        ],
        next_before: null,
      });
    };
    inShell(<PrivacyPage />);
    expect(await screen.findByText("Laudo visto · perfil-lipidico.pdf")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Todos" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Documentos" }));
    await waitFor(() => expect(queries).toContain("documents:30"));
    expect(screen.getByRole("button", { name: "Documentos" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.change(screen.getByLabelText("Período"), { target: { value: "0" } });
    await waitFor(() => expect(queries).toContain("documents:sempre"));
    fireEvent.click(screen.getByRole("button", { name: "Segurança" }));
    expect(await screen.findByText("Nenhum evento com estes filtros.")).toBeInTheDocument();
    expect(queries[0]).toBe("todos:30");
  });
});

describe("excluir a conta (Fase 6, PR 5)", () => {
  beforeEach(() => {
    pathname = "/perfil/privacidade";
    routes["GET /api/v1/me/consents"] = () => json(200, { consents: [], history: [], health_data_retained_until: null });
    routes["GET /api/v1/me/audit"] = () => json(200, { items: [], next_before: null });
    routes["GET /api/v1/me/exports"] = () => json(200, { items: [], next_allowed_at: null });
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute("open", "");
    };
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute("open");
    };
  });

  async function openStep2() {
    inShell(<PrivacyPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Excluir conta e dados" }));
    const dialog = await screen.findByRole("dialog", { name: "Excluir sua conta e todos os dados?" });
    expect(within(dialog).getByText(/Não dá para desfazer/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Cópias de segurança guardam o resto por até 30 dias/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Continuar" }));
    return screen.findByRole("dialog", { name: "Confirme a exclusão da conta" });
  }

  it("dois passos: erros nos campos, senha errada e exclusão leva a /conta-excluida", async () => {
    routes["POST /api/v1/me/delete"] = (body) =>
      (body as { password: string }).password === PASSWORD_FIXTURE
        ? new Response(null, { status: 204 })
        : json(400, { code: "invalid_current_password" });
    const dialog = await openStep2();
    expect(within(dialog).queryByLabelText("Código do app autenticador")).toBeNull(); // sem MFA, sem código
    fireEvent.click(within(dialog).getByRole("button", { name: "Excluir conta para sempre" }));
    expect(await within(dialog).findByText("Digite a sua senha.")).toBeInTheDocument();
    expect(within(dialog).getByText("Digite EXCLUIR para confirmar.")).toBeInTheDocument();
    expect(sent("POST", "/api/v1/me/delete")).toBeUndefined();
    type("Sua senha", "errada");
    type("Digite EXCLUIR para confirmar", "excluir");
    fireEvent.click(within(dialog).getByRole("button", { name: "Excluir conta para sempre" }));
    expect(await within(dialog).findByText("Senha incorreta.")).toBeInTheDocument();
    type("Sua senha", PASSWORD_FIXTURE);
    fireEvent.click(within(dialog).getByRole("button", { name: "Excluir conta para sempre" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/conta-excluida"));
    expect(calls.filter((c) => c.path === "/api/v1/me/delete").at(-1)?.body).toEqual({
      password: PASSWORD_FIXTURE,
      confirmation: "EXCLUIR",
    });
  });

  it("com a verificação em duas etapas pede o código; aceita código de recuperação", async () => {
    routes["GET /api/v1/me"] = () => json(200, { ...ME, mfa_enabled: true, mfa_recovery_codes_left: 9 });
    let first = true;
    routes["POST /api/v1/me/delete"] = () => (first ? ((first = false), json(400, { code: "invalid_code" })) : new Response(null, { status: 204 }));
    const dialog = await openStep2();
    type("Sua senha", PASSWORD_FIXTURE);
    type("Digite EXCLUIR para confirmar", "EXCLUIR");
    fireEvent.click(within(dialog).getByRole("button", { name: "Excluir conta para sempre" }));
    expect(await within(dialog).findByText(/Digite o código do app/)).toBeInTheDocument();
    type("Código do app autenticador", "482 913");
    fireEvent.click(within(dialog).getByRole("button", { name: "Excluir conta para sempre" }));
    expect(await within(dialog).findByText("Código incorreto. Confira no app.")).toBeInTheDocument();
    expect(sent("POST", "/api/v1/me/delete")?.body).toMatchObject({ code: "482913" });
    type("Código do app autenticador", "abcd-efgh-ijkl");
    fireEvent.click(within(dialog).getByRole("button", { name: "Excluir conta para sempre" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/conta-excluida"));
    expect(calls.filter((c) => c.path === "/api/v1/me/delete").at(-1)?.body).toMatchObject({ recovery_code: "abcd-efgh-ijkl" });
  });

  it("exportar antes fecha a exclusão e abre a exportação; voltar e cancelar não excluem", async () => {
    inShell(<PrivacyPage />);
    const start = await screen.findByRole("button", { name: "Exportar meus dados" });
    await waitFor(() => expect(start).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Excluir conta e dados" }));
    const dialog = await screen.findByRole("dialog", { name: "Excluir sua conta e todos os dados?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Continuar" }));
    fireEvent.click(await screen.findByRole("button", { name: "Voltar" }));
    fireEvent.click(await screen.findByRole("button", { name: "Exportar meus dados antes" }));
    expect(await screen.findByRole("dialog", { name: "Exportar todos os seus dados?" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: /Excluir sua conta/ })).toBeNull();
    expect(sent("POST", "/api/v1/me/delete")).toBeUndefined();
  });
});

describe("ativar verificação em duas etapas", () => {
  it("mostra QR e chave, ativa com o código e exige confirmar que guardou os códigos", async () => {
    routes["POST /api/v1/auth/mfa/enroll"] = () =>
      json(200, { secret: "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/Health%20Body:x?secret=JBSWY3DPEHPK3PXP&issuer=Health%20Body" });
    routes["POST /api/v1/auth/mfa/activate"] = (body) =>
      (body as { code: string; password: string }).code === "482913" &&
      (body as { password: string }).password === PASSWORD_FIXTURE
        ? json(200, { recovery_codes: Array.from({ length: 10 }, (_, i) => `aaaa-bbbb-cc${i}${i}`) })
        : json(400, { code: "invalid_code" });
    render(<MfaSetup mode="activate" />);
    expect(await screen.findByText("JBSW Y3DP EHPK 3PXP JBSW Y3DP EHPK 3PXP")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /QR code/ }).getAttribute("src")).toMatch(/^data:image\/svg\+xml/);
    type("Código de 6 dígitos", "482 913");
    fireEvent.click(screen.getByRole("button", { name: "Confirmar e ativar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Confirme sua senha");
    type("Sua senha", PASSWORD_FIXTURE);
    type("Código de 6 dígitos", "111 111");
    fireEvent.click(screen.getByRole("button", { name: "Confirmar e ativar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Código incorreto");
    type("Código de 6 dígitos", "482 913");
    fireEvent.click(screen.getByRole("button", { name: "Confirmar e ativar" }));
    const list = await screen.findByRole("list", { name: "Códigos de recuperação" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(10);
    const done = screen.getByRole("button", { name: "Concluir" });
    expect(done).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: /Guardei/ }));
    fireEvent.click(done);
    expect(replace).toHaveBeenCalledWith("/perfil/seguranca");
  });

  it("com o MFA já ativo, volta para Segurança", async () => {
    routes["GET /api/v1/me"] = () => json(200, { ...ME, mfa_enabled: true });
    render(<MfaSetup mode="activate" />);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/perfil/seguranca"));
    expect(calls.some((c) => c.path === "/api/v1/auth/mfa/enroll")).toBe(false);
  });
});
