/**
 * Erros da API (`application/problem+json`, RFC 9457) e as mensagens das telas. A API manda só códigos; o texto
 * mostrado fica aqui, em pt-BR, igual ao Penpot.
 */

export type FieldError = { field: string; code: string };

export type Problem = {
  status: number;
  code?: string;
  title?: string;
  errors: FieldError[];
  /** Segundos até poder tentar de novo (429). */
  retryAfter?: number;
  /** Campos próprios de cada erro (ex.: `document_id` e `created_at` do arquivo repetido). */
  extra?: Record<string, unknown>;
};

/**
 * Monta o problema a partir da resposta e do corpo já lido (o openapi-fetch lê o corpo de erro e o entrega em
 * `error`). Sem `parsed`, tenta ler a resposta. Nunca lança: sem corpo legível, fica só o status.
 */
export async function readProblem(response: Response, parsed?: unknown): Promise<Problem> {
  let body: Record<string, unknown> = {};
  if (parsed && typeof parsed === "object") body = parsed as Record<string, unknown>;
  else if (!response.bodyUsed) {
    try {
      body = (await response.clone().json()) as Record<string, unknown>;
    } catch {
      // corpo vazio ou não JSON (proxy fora do ar, por exemplo)
    }
  }
  const header = Number(response.headers.get("retry-after"));
  const fromBody = typeof body.retry_after === "number" ? body.retry_after : undefined;
  return {
    status: response.status,
    code: typeof body.code === "string" ? body.code : undefined,
    title: typeof body.title === "string" ? body.title : undefined,
    errors: Array.isArray(body.errors) ? (body.errors as FieldError[]) : [],
    retryAfter: Number.isFinite(header) && header > 0 ? header : fromBody,
    extra: body,
  };
}

const FIELD_MESSAGES: Record<string, Record<string, string>> = {
  password: {
    password_too_short: "Use 12 caracteres ou mais.",
    password_too_long: "Use no máximo 128 caracteres.",
    password_too_weak: "Essa senha é fácil de adivinhar. Use uma frase com várias palavras.",
    password_contains_email: "Não use o início do seu e-mail na senha.",
    password_breached: "Essa senha já apareceu em vazamentos de outros sites. Escolha outra.",
  },
  birth_date: {
    underage: "É preciso ter 18 anos ou mais para criar uma conta.",
    out_of_range: "Confira a data de nascimento.",
    missing: "Informe a data de nascimento.",
  },
  display_name: { missing: "Informe como quer ser chamado." },
  email: { missing: "Informe o e-mail." },
};

const FIELD_FALLBACK: Record<string, string> = {
  email: "Confira o e-mail.",
  display_name: "Use de 1 a 60 caracteres, sem símbolos especiais.",
  birth_date: "Confira a data de nascimento.",
  password: "Confira a senha.",
};

export function fieldMessage(error: FieldError): string {
  return FIELD_MESSAGES[error.field]?.[error.code] ?? FIELD_FALLBACK[error.field] ?? "Confira este campo.";
}

/** Erros por campo, na primeira ocorrência de cada um. */
export function fieldErrors(problem: Problem): Record<string, string> {
  const out: Record<string, string> = {};
  for (const e of problem.errors) out[e.field] ??= fieldMessage(e);
  return out;
}

export function formatWait(seconds: number): string {
  const s = Math.max(0, Math.ceil(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export const UNAVAILABLE = "Serviço indisponível. Tente de novo em instantes.";

/** Mensagem genérica para erros que a tela não trata de forma própria. */
export function genericMessage(problem: Problem): string {
  if (problem.status === 429) return `Muitas tentativas. Tente de novo em ${formatWait(problem.retryAfter ?? 60)}.`;
  if (problem.status >= 500 || problem.status === 0) return UNAVAILABLE;
  if (problem.code === "consent_version_outdated") return "O texto de consentimento mudou. Recarregue a página e leia de novo.";
  return "Não foi possível concluir. Confira os dados e tente de novo.";
}
