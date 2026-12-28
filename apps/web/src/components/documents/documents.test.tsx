import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMAIL_FIXTURE } from "@/components/auth/test-fixtures";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, push: vi.fn() }), usePathname: () => "/documentos" }));

// O PUT ao armazenamento e o fluxo de eventos são trocados: o resto (API, fila, estados) é o código de verdade.
const put = vi.fn();
vi.mock("@/lib/documents/upload", async (original) => ({
  ...(await original<typeof import("@/lib/documents/upload")>()),
  putFile: (...args: unknown[]) => put(...args),
}));
let pushEvent: ((e: { document_id: string }) => void) | null = null;
vi.mock("@/lib/documents/events", () => ({
  followEvents: ({ onEvent }: { onEvent: (e: { document_id: string }) => void }) => {
    pushEvent = onEvent;
    return () => (pushEvent = null);
  },
}));

import { DocumentsPage } from "./documents-page";
import { formatBytes, documentStatus } from "@/lib/documents/labels";
import { resetSessionForTests, setSession } from "@/lib/api/session";

type Route = (body: unknown, request: Request) => Response | Promise<Response>;
let routes: Record<string, Route> = {};
const calls: { method: string; path: string; body: unknown }[] = [];
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json" },
  });

const ME = {
  id: "00000000-0000-4000-8000-000000000001",
  email: EMAIL_FIXTURE,
  display_name: "Marina Alves",
  email_verified: true,
  email_verified_at: "2026-12-12T14:03:00Z",
  mfa_enabled: true,
  mfa_enabled_at: "2026-12-12T14:03:00Z",
  mfa_recovery_codes_left: 10,
  password_changed_at: "2026-09-20T10:00:00Z",
};
const USAGE = {
  documents: 2,
  bytes: 2_000_000,
  pending: 0,
  max_documents: 500,
  max_bytes: 2 * 1024 ** 3,
  max_pending: 20,
  max_upload_bytes: 20 * 1024 * 1024,
  max_pages: 100,
};
const doc = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  filename: `${id}.pdf`,
  size_bytes: 1_258_291,
  status: "stored",
  reject_reason: null,
  page_count: 4,
  created_at: "2026-12-14T10:00:00Z",
  uploaded_at: "2026-12-14T10:00:01Z",
  stored_at: "2026-12-14T10:00:03Z",
  ...over,
});
const consents = (active: boolean, ai = true) => ({
  consents: [
    { type: "health_data", active, current_version: "2026-12", needs_reaccept: false, revocable: true },
    { type: "ai_processing", active: ai, current_version: "2026-12-28", needs_reaccept: !ai, revocable: true },
  ],
  history: [],
  health_data_retained_until: null,
});

function setup(documents: unknown[] = [], consentActive = true, ai = true) {
  routes["GET /api/v1/documents"] = () => json(200, { documents, next_before: null });
  routes["GET /api/v1/documents/usage"] = () => json(200, USAGE);
  routes["GET /api/v1/me/consents"] = () => json(200, consents(consentActive, ai));
  render(<DocumentsPage />);
}

const pdf = (name = "laudo.pdf", size = 1024) => new File([new Uint8Array(size).fill(37)], name, { type: "application/pdf" });
const choose = (files: File[]) =>
  fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, { target: { files } });

beforeEach(() => {
  routes = { "GET /api/v1/me": () => json(200, ME) };
  calls.length = 0;
  put.mockReset();
  put.mockResolvedValue({ status: 200 });
  resetSessionForTests();
  setSession("tok", 600);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
      const path = new URL(request.url).pathname;
      const text = await request.clone().text();
      calls.push({ method: request.method, path, body: text ? JSON.parse(text) : null });
      const route = routes[`${request.method} ${path}`];
      if (!route) throw new Error(`rota inesperada ${request.method} ${path}`);
      return route(text ? JSON.parse(text) : null, request);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("textos", () => {
  it("tamanhos e estados em pt-BR", () => {
    expect(formatBytes(15)).toBe("15 B");
    expect(formatBytes(2970)).toBe("2,9 KB");
    expect(formatBytes(1_258_291)).toBe("1,2 MB");
    expect(formatBytes(20 * 1024 * 1024)).toBe("20 MB");
    expect(formatBytes(2 * 1024 ** 3)).toBe("2 GB");
    expect(documentStatus({ status: "rejected", reject_reason: "malware" }).detail).toMatch(/Vírus/);
    expect(documentStatus({ status: "rejected", reject_reason: "inventado" }).detail).toBe("Arquivo recusado");
    expect(documentStatus({ status: "scanning", reject_reason: null }).label).toBe("Verificando");
    expect(documentStatus({ status: "expired", reject_reason: null }).label).toBe("Expirado");
    expect(documentStatus({ status: "stored", reject_reason: null }, false).label).toBe("Leitura desligada");
    expect(documentStatus({ status: "extracting", reject_reason: null }).label).toBe("Processando");
    const exam = { id: "e", lab_name: null, collected_at: null, results: 34, to_review: 1 };
    expect(documentStatus({ status: "review", reject_reason: null, exam }).detail).toBe("1 valor a confirmar");
    expect(documentStatus({ status: "review", reject_reason: null, exam: { ...exam, to_review: 0 } }).detail).toBe("Confirme a data da coleta");
    expect(documentStatus({ status: "ready", reject_reason: null, exam }).detail).toBe("34 resultados");
    expect(documentStatus({ status: "failed", reject_reason: null, fail_reason: "unreadable" }).detail).toBe("Arquivo ilegível");
  });
});

describe("Documentos", () => {
  it("sem arquivos mostra o estado vazio e o uso do espaço", async () => {
    setup([]);
    expect(await screen.findByText("Seus exames aparecem aqui")).toBeInTheDocument();
    expect(screen.getByText("Nenhum arquivo ainda")).toBeInTheDocument();
    expect(screen.getAllByText(/Espaço usado: 2 de 500 documentos · 1,9 MB de 2 GB/)).not.toHaveLength(0);
  });

  it("lista com estado, e ver e baixar só para os guardados", async () => {
    setup([doc("hemograma"), doc("foto", { status: "rejected", reject_reason: "not_pdf", page_count: null })]);
    const list = await screen.findByRole("list", { name: "Meus documentos" });
    expect(within(list).getByText("PDF · 1,2 MB · 4 pág.")).toBeInTheDocument();
    expect(within(list).getByText("Guardado")).toBeInTheDocument();
    expect(within(list).getByText("Não é um PDF válido")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Baixar hemograma.pdf" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Baixar foto.pdf" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Mais ações para foto.pdf" }));
    expect(screen.queryByRole("button", { name: "Ver PDF" })).toBeNull();
    expect(screen.getByRole("button", { name: "Excluir" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mais ações para foto.pdf" })).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("button", { name: "Excluir" })).toBeNull();
  });

  it("estados da leitura: laboratório, coleta, revisar, falhou e abas", async () => {
    const exam = { id: "ex-1", lab_name: "Laboratório Vida Clara", collected_at: "2026-12-12", results: 34, to_review: 3 };
    setup([
      doc("hemograma", { status: "ready", exam: { ...exam, id: "ex-2", to_review: 0 } }),
      doc("vitaminas", { status: "review", exam }),
      doc("escaneado", { status: "failed", fail_reason: "unreadable" }),
      doc("perfil", { status: "extracting" }),
    ]);
    const list = await screen.findByRole("list", { name: "Meus documentos" });
    expect(within(list).getAllByText("Laboratório Vida Clara")).toHaveLength(2);
    expect(within(list).getAllByText("12 dez 2026")).toHaveLength(2);
    expect(within(list).getByText("3 valores a confirmar")).toBeInTheDocument();
    expect(within(list).getByText("Arquivo ilegível")).toBeInTheDocument();
    expect(within(list).getByText("Identificando…")).toBeInTheDocument();
    expect(screen.getByText("4 arquivos · 1 laboratório · 68 resultados extraídos")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Revisar os resultados de vitaminas.pdf" })).toHaveAttribute("href", "/exames/ex-1/revisar");

    routes["POST /api/v1/documents/escaneado/extract"] = () => json(202, doc("escaneado", { status: "stored" }));
    routes["GET /api/v1/documents/escaneado"] = () => json(200, doc("escaneado", { status: "extracting" }));
    fireEvent.click(screen.getByRole("button", { name: "Tentar ler escaneado.pdf de novo" }));
    await waitFor(() => expect(calls.some((c) => c.path === "/api/v1/documents/escaneado/extract")).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: /Revisar/ }));
    expect(screen.getByRole("button", { name: /Revisar/ })).toHaveAttribute("aria-pressed", "true");
    expect(within(list).queryByText("hemograma.pdf")).toBeNull();
    expect(within(list).getByText("vitaminas.pdf")).toBeInTheDocument();
  });

  it("leitura desligada: aviso, Ligar leitura pede o consentimento e lê os parados", async () => {
    HTMLDialogElement.prototype.showModal = vi.fn(function (this: HTMLDialogElement) {
      this.setAttribute("open", "");
    });
    HTMLDialogElement.prototype.close = vi.fn(function (this: HTMLDialogElement) {
      this.removeAttribute("open");
    });
    setup([doc("hemograma")], true, false);
    expect(await screen.findByText(/A leitura automática está desligada/)).toBeInTheDocument();
    expect(await screen.findByText("Leitura desligada")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ligar leitura" }));
    expect(await screen.findByRole("heading", { name: "Ligar a leitura automática dos exames?" })).toBeInTheDocument();
    expect(screen.getAllByText(/servidores da Microsoft nos Estados Unidos/)).not.toHaveLength(0);
    expect(screen.getByRole("button", { name: /termo completo da leitura automática \(versão 2026-12-28\)/ })).toBeInTheDocument();

    routes["POST /api/v1/me/consents"] = () => json(200, consents(true, true));
    // A leitura termina antes de a resposta do pedido chegar: a resposta diz "guardado", mas vale o estado atual.
    const exam = { id: "ex-9", lab_name: "Laboratório Vida Clara", collected_at: "2026-12-12", results: 12, to_review: 0 };
    routes["POST /api/v1/documents/hemograma/extract"] = () => json(202, doc("hemograma"));
    routes["GET /api/v1/documents/hemograma"] = () => json(200, doc("hemograma", { status: "ready", exam }));
    routes["GET /api/v1/documents/usage"] = () => json(200, USAGE);
    fireEvent.click(screen.getByRole("button", { name: "Ligar leitura automática" }));
    await waitFor(() => expect(calls.some((c) => c.path === "/api/v1/documents/hemograma/extract")).toBe(true));
    expect(calls.find((c) => c.path === "/api/v1/me/consents" && c.method === "POST")?.body).toEqual({
      type: "ai_processing",
      version: "2026-12-28",
    });
    await waitFor(() => expect(screen.queryByText(/A leitura automática está desligada/)).toBeNull());
    expect(await screen.findByText("12 resultados")).toBeInTheDocument();
    expect(screen.queryByText("Aguardando a leitura")).toBeNull();
  });

  it("Agora não fecha e não pergunta de novo nesta sessão", async () => {
    sessionStorage.clear();
    HTMLDialogElement.prototype.showModal = vi.fn(function (this: HTMLDialogElement) {
      this.setAttribute("open", "");
    });
    HTMLDialogElement.prototype.close = vi.fn(function (this: HTMLDialogElement) {
      this.removeAttribute("open");
    });
    setup([doc("novo", { status: "scanning" })], true, false);
    await screen.findByText("Verificando");
    routes["GET /api/v1/documents/novo"] = () => json(200, doc("novo"));
    pushEvent?.({ document_id: "novo" });
    expect(await screen.findByRole("heading", { name: "Ligar a leitura automática dos exames?" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Agora não" }));
    await waitFor(() => expect(screen.queryByRole("heading", { name: "Ligar a leitura automática dos exames?" })).toBeNull());
    expect(sessionStorage.getItem("hb:ai-consent-dismissed")).toBe("1");
    expect(calls.some((c) => c.method === "POST" && c.path === "/api/v1/me/consents")).toBe(false);
  });

  it("envia direto ao armazenamento, confirma e acompanha a verificação", async () => {
    setup([]);
    const created = doc("novo", { filename: "laudo.pdf", status: "pending", size_bytes: 1024, uploaded_at: null, stored_at: null });
    routes["POST /api/v1/documents"] = () =>
      json(201, { document: created, upload: { url: "https://s3.test/q/x", method: "PUT", headers: { "Content-Type": "application/pdf" }, expires_in: 300 } });
    routes["POST /api/v1/documents/novo/complete"] = () => json(200, { ...created, status: "uploaded" });
    await screen.findByText("Seus exames aparecem aqui");
    choose([pdf(), new File(["x"], "anotacoes.txt", { type: "text/plain" })]);

    const upload = await screen.findByRole("region", { name: "Envio em andamento" });
    expect(await within(upload).findAllByText("Verificando")).not.toHaveLength(0);
    expect(within(upload).getAllByText("Não é um PDF válido")).not.toHaveLength(0); // recusado no navegador, sem envio
    const create = calls.find((c) => c.method === "POST" && c.path === "/api/v1/documents");
    expect(create?.body).toEqual({ filename: "laudo.pdf", size_bytes: 1024, sha256: expect.stringMatching(/^[0-9a-f]{64}$/) });
    expect(put).toHaveBeenCalledTimes(1);
    expect(put.mock.calls[0][0]).toBe("https://s3.test/q/x");
    expect(put.mock.calls[0][1]).toEqual({ "Content-Type": "application/pdf" });
    expect(calls.filter((c) => c.path.includes("anotacoes"))).toHaveLength(0);

    // O worker terminou: o evento traz o id e a tela busca o estado novo.
    routes["GET /api/v1/documents/novo"] = () => json(200, { ...created, status: "stored", page_count: 2 });
    pushEvent?.({ document_id: "novo" });
    expect(await within(upload).findAllByText("Guardado")).not.toHaveLength(0);
    expect(within(upload).getByText("PDF · 1 KB · 2 pág.")).toBeInTheDocument();
  });

  it("arquivo repetido aponta a data do envio anterior", async () => {
    setup([]);
    routes["POST /api/v1/documents"] = () =>
      json(409, { code: "duplicate", document_id: "velho", created_at: "2026-12-14T10:00:00Z", title: "Você já enviou este arquivo." });
    await screen.findByText("Seus exames aparecem aqui");
    choose([pdf()]);
    expect(await screen.findAllByText("Você enviou este arquivo em 14 dez 2026")).not.toHaveLength(0);
    expect(screen.getAllByText("Já enviado")).not.toHaveLength(0);
    expect(put).not.toHaveBeenCalled();
  });

  it("rede caída no envio tenta de novo e, se não der, oferece tentar outra vez", async () => {
    setup([]);
    put.mockResolvedValue({ status: 0 });
    const created = doc("falho", { filename: "laudo.pdf", status: "pending" });
    routes["POST /api/v1/documents"] = () =>
      json(201, { document: created, upload: { url: "https://s3.test/q/y", method: "PUT", headers: {}, expires_in: 300 } });
    routes["DELETE /api/v1/documents/falho"] = () => new Response(null, { status: 204 });
    await screen.findByText("Seus exames aparecem aqui");
    choose([pdf()]);
    expect(await screen.findAllByText("A conexão caiu. Tente de novo", {}, { timeout: 12_000 })).not.toHaveLength(0);
    expect(put).toHaveBeenCalledTimes(4); // a primeira e 3 novas tentativas
    put.mockResolvedValue({ status: 200 });
    routes["POST /api/v1/documents/falho/complete"] = () => json(200, { ...created, status: "uploaded" });
    fireEvent.click(screen.getByRole("button", { name: "Tentar enviar laudo.pdf de novo" }));
    // O registro aberto do envio que falhou é apagado antes de começar de novo.
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.path === "/api/v1/documents/falho")).toBe(true));
    expect(await screen.findAllByText("Verificando")).not.toHaveLength(0);
  }, 20_000);

  it("limite de envios por lote avisa e só põe os primeiros na fila", async () => {
    routes["POST /api/v1/documents"] = () => json(409, { code: "too_many_pending" });
    setup([]);
    await screen.findByText("Seus exames aparecem aqui");
    choose(Array.from({ length: 21 }, (_, i) => pdf(`laudo-${i}.pdf`, 100 + i)));
    expect(await screen.findByText(/Envie até 20 arquivos por vez/)).toBeInTheDocument();
    expect(await screen.findByText(/^20 arquivos/)).toBeInTheDocument();
  });

  it("consentimento revogado pausa o envio", async () => {
    setup([], false);
    expect(await screen.findByRole("heading", { name: "Envio pausado" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ir para Privacidade" })).toHaveAttribute("href", "/perfil/privacidade");
    expect(screen.getByRole("button", { name: "Selecionar arquivos" })).toBeDisabled();
  });

  it("excluir pede confirmação e tira da lista", async () => {
    // O jsdom não tem o diálogo modal nativo.
    HTMLDialogElement.prototype.showModal = vi.fn(function (this: HTMLDialogElement) {
      this.setAttribute("open", "");
    });
    HTMLDialogElement.prototype.close = vi.fn(function (this: HTMLDialogElement) {
      this.removeAttribute("open");
    });
    setup([doc("hemograma")]);
    routes["DELETE /api/v1/documents/hemograma"] = () => new Response(null, { status: 204 });
    fireEvent.click(await screen.findByRole("button", { name: "Mais ações para hemograma.pdf" }));
    fireEvent.click(screen.getByRole("button", { name: "Excluir" }));
    expect(await screen.findByRole("heading", { name: "Excluir hemograma.pdf?" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Excluir documento" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Mais ações para hemograma.pdf" })).toBeNull());
    expect(calls.some((c) => c.method === "DELETE" && c.path === "/api/v1/documents/hemograma")).toBe(true);
  });

  it("ver abre uma aba com o link de uso único; baixar navega para ele", async () => {
    setup([doc("hemograma")]);
    routes["POST /api/v1/documents/hemograma/link"] = (body) =>
      json(200, { url: `/api/v1/documents/hemograma/content?t=${(body as { disposition: string }).disposition}`, expires_in: 60 });
    const tab = { opener: {} as unknown, location: { href: "" }, close: vi.fn() };
    vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    fireEvent.click(await screen.findByRole("button", { name: "Mais ações para hemograma.pdf" }));
    fireEvent.click(screen.getByRole("button", { name: "Ver PDF" }));
    await waitFor(() => expect(tab.location.href).toBe("/api/v1/documents/hemograma/content?t=inline"));
    expect(tab.opener).toBeNull();
    expect(window.open).toHaveBeenCalledWith("", "_blank");
  });
});
