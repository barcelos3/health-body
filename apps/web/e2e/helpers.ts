import { createHmac } from "node:crypto";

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
  await expect(page.getByRole("heading", { name: /Olá/ })).toBeVisible();
}

/** Aviso da tela (o anunciador de rotas do Next também usa role="alert" e fica de fora). */
export const alertBox = (page: Page) => page.locator('[role="alert"]:not(#__next-route-announcer__)');
