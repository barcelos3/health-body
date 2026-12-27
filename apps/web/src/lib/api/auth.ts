import { api } from "./client";
import { readProblem, type Problem } from "./problems";
import type { components } from "./schema";
import { setSession } from "./session";

/** Chamadas dos fluxos de entrada. Devolvem dado ou problema; nunca lançam (rede fora vira status 0). */

type Schemas = components["schemas"];
export type Result<T> = { ok: true; data: T } | { ok: false; problem: Problem };
export type RegisterBody = Schemas["RegisterIn"];
export type Me = Schemas["MeOut"];
export type LoginResult = Schemas["LoginOut"];

export async function call<T>(request: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<Result<T>> {
  try {
    const { data, error, response } = await request;
    if (response.ok) return { ok: true, data: data as T };
    return { ok: false, problem: await readProblem(response, error) };
  } catch {
    return { ok: false, problem: { status: 0, errors: [] } };
  }
}

function startSession(result: Result<LoginResult>): Result<LoginResult> {
  if (result.ok && result.data.status === "authenticated" && result.data.access_token && result.data.expires_in) {
    setSession(result.data.access_token, result.data.expires_in);
  }
  return result;
}

export const register = (body: RegisterBody) => call(api.POST("/v1/auth/register", { body }));

export const verifyEmail = (token: string) => call(api.POST("/v1/auth/verify-email", { body: { token } }));

export const resendVerification = (email: string) =>
  call(api.POST("/v1/auth/resend-verification", { body: { email } }));

export const login = async (email: string, password: string) =>
  startSession(await call(api.POST("/v1/auth/login", { body: { email, password } })));

export const verifyMfa = async (mfaToken: string, factor: { code: string } | { recovery_code: string }) =>
  startSession(await call(api.POST("/v1/auth/mfa/verify", { body: { mfa_token: mfaToken, ...factor } })));

export const forgotPassword = (email: string) => call(api.POST("/v1/auth/password/forgot", { body: { email } }));

export const resetPassword = (token: string, password: string) =>
  call(api.POST("/v1/auth/password/reset", { body: { token, password } }));

export const getMe = () => call(api.GET("/v1/me"));
