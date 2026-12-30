import { call } from "./auth";
import { api } from "./client";
import type { components } from "./schema";

/** Exames lidos dos laudos (Fase 3). Mesmo contrato de `auth.ts`: dado ou problema, nunca lança. */

type S = components["schemas"];
export type ExamSummary = S["ExamSummary"];
export type Exam = S["ExamOut"];
export type Observation = S["ObservationOut"];

/** Filtros da lista (D10 da Fase 5): período pela data da coleta, parte do nome do laboratório e só os laudos com
 *  resultado fora da faixa. */
export type ExamFilters = { from?: string; to?: string; lab?: string; out_of_range?: boolean };

export const listExams = (before?: string, filters: ExamFilters = {}) =>
  call(
    api.GET("/v1/exams", {
      params: {
        query: {
          limit: 100,
          ...(before ? { before } : {}),
          ...(filters.from ? { from: filters.from } : {}),
          ...(filters.to ? { to: filters.to } : {}),
          ...(filters.lab ? { lab: filters.lab } : {}),
          ...(filters.out_of_range ? { out_of_range: true } : {}),
        },
      },
    }),
  );

export const getExam = (id: string) => call(api.GET("/v1/exams/{exam_id}", { params: { path: { exam_id: id } } }));

export type Analyte = S["AnalyteOut"];
export type ObservationUpdate = S["ObservationUpdateIn"];

export const listAnalytes = () => call(api.GET("/v1/analytes"));

export const updateObservation = (id: string, body: ObservationUpdate) =>
  call(api.PATCH("/v1/observations/{observation_id}", { params: { path: { observation_id: id } }, body }));

export const updateExam = (id: string, collected_at: string) =>
  call(api.PATCH("/v1/exams/{exam_id}", { params: { path: { exam_id: id } }, body: { collected_at } }));

export const confirmExam = (id: string) => call(api.POST("/v1/exams/{exam_id}/confirm", { params: { path: { exam_id: id } } }));
