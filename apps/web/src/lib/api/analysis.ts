import { call } from "./auth";
import { api } from "./client";
import type { components } from "./schema";

/** Análise da Fase 4 (status, tendência e notas), só leitura do que o worker calculou. Dado ou problema, nunca lança. */

type S = components["schemas"];
export type AnalyteSeries = S["AnalyteSeriesOut"];
export type SeriesPoint = S["SeriesPoint"];
export type Trend = S["TrendOut"];
export type AnalyteRef = S["AnalyteRef"];

export const getSeries = (slug: string) => call(api.GET("/v1/analytes/{slug}/series", { params: { path: { slug } } }));
