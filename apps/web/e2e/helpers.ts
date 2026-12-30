import { createHash, createHmac } from "node:crypto";

import { test as base, expect, type Page } from "@playwright/test";

import { API_URL, WEB_URL } from "../playwright.config";
import consent from "../src/content/consent.json";

export const PASSPHRASE = "cavalo-bateria-grampo-lua-azul";
export const NEW_PASSPHRASE = "outra-frase-bem-longa-e-unica-42";
const MAILPIT = process.env.HB_MAILPIT_API ?? "http://127.0.0.1:8125";

export const newEmail = (tag: string) => `e2e-${tag}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}@example.com`;

/** Teste com vigilância: qualquer violação de CSP ou erro de JavaScript na página derruba o teste. */
export const test = base.extend<{ guard: void }>({
  guard: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on("console", (msg) => {
        if (/Content Security Policy|violates/i.test(msg.text())) problems.push(`CSP: ${msg.text()}`);
      });
      page.on("pageerror", (error) => problems.push(`JS: ${error.message}`));
      await use();
      expect(problems, "violações de CSP ou erros de JavaScript").toEqual([]);
    },
    { auto: true },
  ],
});
export { expect };

/** Último link com `#token=` enviado ao endereço (espera o e-mail chegar ao Mailpit). */
export async function mailLink(to: string, subject: RegExp): Promise<string> {
  for (let i = 0; i < 40; i++) {
    const search = await (await fetch(`${MAILPIT}/api/v1/search?query=${encodeURIComponent(`to:"${to}"`)}`)).json();
    for (const m of search.messages ?? []) {
      if (!subject.test(m.Subject)) continue;
      const full = await (await fetch(`${MAILPIT}/api/v1/message/${m.ID}`)).json();
      const link = /(https?:\/\/\S+#token=\S+)/.exec(full.Text)?.[1];
      if (link) return link;
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`nenhum e-mail "${subject}" para ${to}`);
}

export async function mailSubjects(to: string): Promise<string[]> {
  const search = await (await fetch(`${MAILPIT}/api/v1/search?query=${encodeURIComponent(`to:"${to}"`)}`)).json();
  return (search.messages ?? []).map((m: { Subject: string }) => m.Subject);
}

/** Código TOTP (RFC 6238, SHA-1, 6 dígitos, 30 s) da chave base32 mostrada na tela. */
export function totp(secret: string, offsetSteps = 0): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const bits = secret
    .replace(/[\s=]/g, "")
    .toUpperCase()
    .split("")
    .map((c) => alphabet.indexOf(c).toString(2).padStart(5, "0"))
    .join("");
  const key = Buffer.from((bits.match(/.{8}/g) ?? []).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + offsetSteps));
  const hmac = createHmac("sha1", key).update(counter).digest();
  const offset = hmac[hmac.length - 1] & 15;
  return String((hmac.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

const API_HEADERS = { "content-type": "application/json", "x-requested-with": "health-body", origin: WEB_URL };

/** Conta já confirmada, criada pela API (para os testes que não são do cadastro). */
export async function createVerifiedAccount(tag: string, name = "Marina Alves"): Promise<string> {
  const email = newEmail(tag);
  const r = await fetch(`${API_URL}/v1/auth/register`, {
    method: "POST",
    headers: API_HEADERS,
    body: JSON.stringify({
      email,
      password: PASSPHRASE,
      display_name: name,
      birth_date: "1988-03-14",
      accept_terms: true,
      accept_health_data: true,
      terms_version: consent.terms.version,
      health_data_version: consent.health_data.version,
    }),
  });
  expect(r.status).toBe(202);
  const link = await mailLink(email, /Confirme seu e-mail/);
  const token = new URL(link).hash.split("token=")[1];
  const v = await fetch(`${API_URL}/v1/auth/verify-email`, { method: "POST", headers: API_HEADERS, body: JSON.stringify({ token }) });
  expect(v.status).toBe(200);
  return email;
}

export async function login(page: Page, email: string, password = PASSPHRASE): Promise<void> {
  await page.goto("/entrar");
  await page.getByLabel("E-mail").fill(email);
  await page.getByLabel("Senha", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Entrar" }).click();
}

/** Login sem MFA cai no convite para ativar (decisão D1); "Agora não" leva ao início. */
export async function skipMfaInvite(page: Page): Promise<void> {
  await expect(page.getByRole("heading", { name: "Proteja sua conta" })).toBeVisible();
  await page.getByRole("link", { name: "Agora não" }).click();
  await expect(page.getByRole("heading", { level: 1, name: /^(Olá|Resumo da sua saúde)/ })).toBeVisible();
}

/** Aviso da tela (o anunciador de rotas do Next também usa role="alert" e fica de fora). */
export const alertBox = (page: Page) => page.locator('[role="alert"]:not(#__next-route-announcer__)');

// --- Fase 2: PDFs sintéticos montados aqui (nada real) e chamadas diretas à API ---

/** PDF mínimo e válido de uma página, com o conteúdo dado no fluxo da página (tabela de referências calculada). */
export function buildPdf(content: string | Buffer): Buffer {
  const body = Buffer.isBuffer(content) ? content : Buffer.from(content, "latin1");
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>",
  ];
  const parts: Buffer[] = [Buffer.from("%PDF-1.7\n")];
  const offsets: number[] = [];
  let size = parts[0].length;
  const push = (chunk: Buffer) => {
    parts.push(chunk);
    size += chunk.length;
  };
  objects.forEach((obj, i) => {
    offsets.push(size);
    push(Buffer.from(`${i + 1} 0 obj\n${obj}\nendobj\n`, "latin1"));
  });
  offsets.push(size);
  push(Buffer.concat([Buffer.from(`4 0 obj\n<< /Length ${body.length} >>\nstream\n`), body, Buffer.from("\nendstream\nendobj\n")]));
  const xref = size;
  const rows = offsets.map((o) => `${String(o).padStart(10, "0")} 00000 n \n`).join("");
  push(Buffer.from(`xref\n0 5\n0000000000 65535 f \n${rows}trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`));
  return Buffer.concat(parts);
}

/** Laudo sintético diferente a cada chamada (o SHA-256 muda, então não é "já enviado"). */
export const laudo = (tag: string) => buildPdf(`BT /F1 12 Tf 72 720 Td (Laudo sintetico ${tag} ${Date.now()} ${Math.random()}) Tj ET`);

/** Assinatura de teste do EICAR dentro de um PDF válido: passa na validação e o antivírus acusa. Montada aqui
 *  para não ficar no repositório (o gitleaks e o antivírus acusariam o arquivo). */
export function eicarPdf(): Buffer {
  const parts = ["X5O!P%@AP[4\\PZX54(P^)7CC)7}$", "EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"];
  return buildPdf(parts.join(""));
}

export async function apiToken(email: string, password = PASSPHRASE): Promise<string> {
  const r = await fetch(`${API_URL}/v1/auth/login`, { method: "POST", headers: API_HEADERS, body: JSON.stringify({ email, password }) });
  expect(r.status).toBe(200);
  return (await r.json()).access_token as string;
}

/** Envio completo pela API (registro, PUT direto ao armazenamento, conclusão), como a tela faz. */
export async function uploadViaApi(token: string, name: string, data: Buffer): Promise<string> {
  const auth = { ...API_HEADERS, authorization: `Bearer ${token}` };
  const sha256 = createHash("sha256").update(data).digest("hex");
  const created = await fetch(`${API_URL}/v1/documents`, {
    method: "POST",
    headers: auth,
    body: JSON.stringify({ filename: name, size_bytes: data.length, sha256 }),
  });
  expect(created.status).toBe(201);
  const { document, upload } = await created.json();
  const put = await fetch(upload.url, { method: "PUT", headers: upload.headers, body: new Uint8Array(data) });
  expect(put.status).toBe(200);
  expect((await fetch(`${API_URL}/v1/documents/${document.id}/complete`, { method: "POST", headers: auth })).status).toBe(200);
  return document.id as string;
}

export async function waitForStatus(token: string, id: string, status: string): Promise<Record<string, unknown>> {
  for (let i = 0; i < 120; i++) {
    const r = await fetch(`${API_URL}/v1/documents/${id}`, { headers: { authorization: `Bearer ${token}` } });
    const doc = await r.json();
    if (doc.status === status) return doc;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`documento ${id} não chegou a ${status}`);
}

