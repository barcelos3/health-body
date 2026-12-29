import { defineConfig, devices } from "@playwright/test";

/**
 * e2e das Fases 1 e 2: a API de verdade (uvicorn, com PostgreSQL, Redis e Mailpit), o worker (Celery, com SeaweedFS e
 * ClamAV) e o build de produção do web (`next start`, com a CSP estrita). Rode com `make e2e` na raiz, que carrega o
 * `.env`, libera a porta do web no CORS do armazenamento e compila o web antes. Precisa do `make up-av`.
 * No CI o navegador é o Chromium do Playwright; localmente, `HB_E2E_CHANNEL=chrome` usa o Chrome instalado.
 */

const WEB_PORT = 3310;
const API_PORT = 8010;
export const WEB_URL = `http://localhost:${WEB_PORT}`;
export const API_URL = `http://127.0.0.1:${API_PORT}`;
const RUN = process.env.HB_E2E_RUN ?? String(Date.now());

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1, // contas, limites e e-mails compartilhados: um teste por vez
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: WEB_URL,
    channel: process.env.HB_E2E_CHANNEL || undefined,
    locale: "pt-BR",
    timezoneId: "America/Sao_Paulo",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] }, grepInvert: /@celular/ },
    { name: "celular", use: { ...devices["Pixel 7"] }, grep: /@celular/ },
  ],
  webServer: [
    {
      name: "API",
      command: `uv run uvicorn health_body_api.main:create_app --factory --port ${API_PORT}`,
      cwd: "../api",
      url: `${API_URL}/health`,
      timeout: 60_000,
      reuseExistingServer: !process.env.CI,
      env: {
        ...(process.env as Record<string, string>),
        HB_WEB_BASE_URL: WEB_URL,
        HB_REFRESH_COOKIE_PATH: "/api/v1/auth",
        HB_TRUSTED_PROXY_COUNT: "0",
        // Sem consulta de senhas vazadas: o e2e não depende de serviço externo (a regra tem testes na API).
        HB_PWNED_PASSWORDS_URL: "",
        // Todos os testes vêm do mesmo IP: limites por IP e por endereço folgados, contadores isolados por execução.
        HB_REGISTER_IP_LIMIT: "1000",
        HB_RESEND_IP_LIMIT: "1000",
        HB_FORGOT_IP_LIMIT: "1000",
        HB_RESET_IP_LIMIT: "1000",
        HB_LOGIN_IP_FAILURES_LIMIT: "1000",
        HB_MAIL_ADDRESS_LIMIT: "50",
        HB_RATE_LIMIT_PREFIX: `hbe2e:${RUN}`,
      },
    },
    {
      // Sem porta: o Playwright espera o "ready" do Celery no log.
      name: "worker",
      command: "uv run celery -A health_body_worker.celery_app worker -l info --concurrency 4 --without-mingle --without-gossip",
      cwd: "../worker",
      wait: { stderr: /celery@\S+ ready/ },
      timeout: 90_000,
      env: {
        ...(process.env as Record<string, string>),
        // Fase 3: a leitura usa o provedor falso com as respostas gravadas do modelo real (laudos sintéticos); sem
        // gravação (escaneados, cujo texto muda com o Tesseract), ele responde pelas colunas do próprio texto.
        HB_LLM_PROVIDER: "fake",
        HB_LLM_RECORDINGS_DIR: "../../tests/fixtures/llm/2026-12-v1:../../tests/fixtures/llm/insights-v2",
        HB_LLM_FAKE_FALLBACK: "true",
        HB_LLM_DEPLOYMENT: "gpt-4.1-mini",
        HB_LLM_FALLBACK_DEPLOYMENT: "gpt-4o",
      },
    },
    {
      name: "web",
      command: `npx next start -p ${WEB_PORT}`,
      url: `${WEB_URL}/entrar`,
      timeout: 60_000,
      reuseExistingServer: !process.env.CI,
      env: { ...(process.env as Record<string, string>), HB_API_URL: API_URL, NEXT_TELEMETRY_DISABLED: "1" },
    },
  ],
});
