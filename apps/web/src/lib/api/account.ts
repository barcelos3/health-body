import { call } from "./auth";
import { api } from "./client";
import type { components } from "./schema";

/** Chamadas das telas da conta (Perfil, Segurança, Privacidade). Mesmo contrato de `auth.ts`: dado ou problema. */

type S = components["schemas"];
export type Profile = S["ProfileOut"];
export type ProfileBody = S["ProfileIn"];
export type Consents = S["ConsentsOut"];
export type ConsentType = S["ConsentState"]["type"];
export type SessionItem = S["SessionOut"];
export type AuditItem = S["AuditEntry"];
export type ExportItem = S["ExportOut"];
export type Exports = S["ExportsOut"];
export type MfaFactor = { code: string } | { recovery_code: string };

export const updateMe = (display_name: string) => call(api.PATCH("/v1/me", { body: { display_name } }));

export const getProfile = () => call(api.GET("/v1/me/profile"));
export const putProfile = (body: ProfileBody) => call(api.PUT("/v1/me/profile", { body }));

export const changePassword = (current_password: string, new_password: string) =>
  call(api.POST("/v1/me/password", { body: { current_password, new_password } }));

export const getConsents = () => call(api.GET("/v1/me/consents"));
export const grantConsent = (type: ConsentType, version: string) =>
  call(api.POST("/v1/me/consents", { body: { type, version } }));
export const revokeConsent = (kind: ConsentType) =>
  call(api.DELETE("/v1/me/consents/{kind}", { params: { path: { kind } } }));

export const getSessions = () => call(api.GET("/v1/me/sessions"));
export const endSession = (id: string) =>
  call(api.DELETE("/v1/me/sessions/{session_id}", { params: { path: { session_id: id } } }));
export const endOtherSessions = () => call(api.DELETE("/v1/me/sessions"));

export type AuditCategory = NonNullable<AuditItem["category"]>;
export type AuditFilter = { category?: AuditCategory; days?: number };

export const getAudit = (before?: number, limit = 10, filter: AuditFilter = {}) =>
  call(
    api.GET("/v1/me/audit", {
      params: {
        query: {
          limit,
          ...(before ? { before } : {}),
          ...(filter.category ? { category: filter.category } : {}),
          ...(filter.days ? { days: filter.days } : {}),
        },
      },
    }),
  );

// Fase 6 (D1): exportação dos dados. O pedido pede a senha; o download é por link de uso único, como o do PDF.
export const getExports = () => call(api.GET("/v1/me/exports"));
export const requestExport = (password: string) => call(api.POST("/v1/me/exports", { body: { password } }));
export const exportLink = (id: string) =>
  call(api.POST("/v1/me/exports/{export_id}/link", { params: { path: { export_id: id } } }));

// Fase 6 (D2): excluir a conta. Senha, a palavra e, com a verificação em duas etapas ativa, um dos fatores.
export const deleteAccount = (password: string, factor: { code?: string; recovery_code?: string }) =>
  call(api.POST("/v1/me/delete", { body: { password, confirmation: "EXCLUIR", ...factor } }));

export const enrollMfa = () => call(api.POST("/v1/auth/mfa/enroll"));
export const activateMfa = (code: string, password: string) =>
  call(api.POST("/v1/auth/mfa/activate", { body: { code, password } }));
export const regenerateRecoveryCodes = (code: string, password: string) =>
  call(api.POST("/v1/auth/mfa/recovery-codes", { body: { code, password } }));
export const disableMfa = (password: string, factor: MfaFactor) =>
  call(api.DELETE("/v1/auth/mfa", { body: { password, ...factor } }));
