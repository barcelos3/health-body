// Sobe o build de produção (`next start`) e confere os cabeçalhos de segurança de verdade:
// a CSP da página leva um nonce novo a cada requisição e os scripts da página trazem esse mesmo nonce
// (uma página pré-renderizada sairia sem nonce e o navegador bloquearia tudo). Uso: `npm run check:headers`,
// depois de `npm run build`.
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";

const PORT = 3399;
const BASE = `http://127.0.0.1:${PORT}`;
const failures = [];
const check = (ok, message) => ok || failures.push(message);

const server = spawn("npx", ["next", "start", "-p", String(PORT), "-H", "127.0.0.1"], {
  env: { ...process.env, HB_API_URL: "" },
  stdio: ["ignore", "ignore", "inherit"],
  detached: true, // grupo próprio: no fim, encerra o npx e o servidor do Next juntos
});
const stop = () => {
  try {
    process.kill(-server.pid, "SIGTERM");
  } catch {
    // já encerrado
  }
};

try {
  let page;
  for (let i = 0; i < 60 && !page; i++) {
    page = await fetch(`${BASE}/`).catch(() => undefined);
    if (!page) await sleep(500);
  }
  if (!page) throw new Error("next start não respondeu");

  const csp = page.headers.get("content-security-policy") ?? "";
  const nonce = /'nonce-([^']+)'/.exec(csp)?.[1];
  check(nonce, "página sem nonce na CSP");
  check(!/unsafe-(inline|eval)/.test(csp), `CSP de produção com unsafe-*: ${csp}`);
  const html = await page.text();
  const scripts = [...html.matchAll(/<script\b[^>]*>/gi)].map((m) => m[0]);
  check(scripts.length > 0, "página sem scripts");
  for (const tag of scripts) check(tag.includes(`nonce="${nonce}"`), `script sem o nonce da requisição: ${tag}`);

  const again = await fetch(`${BASE}/`);
  check(again.headers.get("content-security-policy") !== csp, "o nonce se repetiu entre duas requisições");

  const expected = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "x-frame-options": "DENY",
    "cross-origin-opener-policy": "same-origin",
    "strict-transport-security": "max-age=63072000; includeSubDomains; preload",
  };
  for (const [name, value] of Object.entries(expected)) {
    check(page.headers.get(name) === value, `${name}: esperado "${value}", veio "${page.headers.get(name)}"`);
  }
  check(!page.headers.has("x-powered-by"), "x-powered-by presente");

  const api = await fetch(`${BASE}/api/v1/me`);
  check(api.status === 503, `/api sem HB_API_URL deveria dar 503, deu ${api.status}`);
  check(api.headers.get("content-security-policy") === "default-src 'none'; frame-ancestors 'none'", "CSP da /api");
  check(api.headers.get("x-content-type-options") === "nosniff", "nosniff na /api");
} finally {
  stop();
}

if (failures.length) {
  console.error(`Cabeçalhos de segurança com problema:\n- ${failures.join("\n- ")}`);
  process.exit(1);
}
console.log("cabeçalhos de segurança: ok");
