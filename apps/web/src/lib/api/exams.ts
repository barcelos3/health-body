import { call } from "./auth";
import { api } from "./client";
import type { components } from "./schema";

/** Exames lidos dos laudos (Fase 3). Mesmo contrato de `auth.ts`: dado ou problema, nunca lança. */

type S = components["schemas"];
export type ExamSummary = S["ExamSummary"];
export type Exam = S["ExamOut"];
export type Observation = S["ObservationOut"];

export const listExams = (before?: string) =>
  call(api.GET("/v1/exams", { params: { query: { limit: 100, ...(before ? { before } : {}) } } }));

export const getExam = (id: string) => call(api.GET("/v1/exams/{exam_id}", { params: { path: { exam_id: id } } }));
