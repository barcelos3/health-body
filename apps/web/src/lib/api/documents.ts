import { call } from "./auth";
import { api } from "./client";
import type { components } from "./schema";

/** Chamadas da tela Documentos (Fase 2). Mesmo contrato de `auth.ts`: dado ou problema, nunca lança. */

type S = components["schemas"];
export type DocumentItem = S["DocumentOut"];
export type DocumentCreated = S["DocumentCreated"];
export type Usage = S["StorageUsage"];
export type Disposition = "inline" | "attachment";

export const listDocuments = (before?: string) =>
  call(api.GET("/v1/documents", { params: { query: { limit: 100, ...(before ? { before } : {}) } } }));

export const getDocument = (id: string) =>
  call(api.GET("/v1/documents/{document_id}", { params: { path: { document_id: id } } }));

export const createDocument = (filename: string, size_bytes: number, sha256: string) =>
  call(api.POST("/v1/documents", { body: { filename, size_bytes, sha256 } }));

export const completeDocument = (id: string) =>
  call(api.POST("/v1/documents/{document_id}/complete", { params: { path: { document_id: id } } }));

export const deleteDocument = (id: string) =>
  call(api.DELETE("/v1/documents/{document_id}", { params: { path: { document_id: id } } }));

export const documentLink = (id: string, disposition: Disposition) =>
  call(api.POST("/v1/documents/{document_id}/link", { params: { path: { document_id: id } }, body: { disposition } }));

export const getUsage = () => call(api.GET("/v1/documents/usage"));

/** Fase 3: começa a leitura depois do consentimento de IA ou tenta de novo depois de uma falha. */
export const extractDocument = (id: string) =>
  call(api.POST("/v1/documents/{document_id}/extract", { params: { path: { document_id: id } } }));
