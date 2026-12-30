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

export type Insights = S["InsightsOut"];
export type Insight = S["InsightOut"];
export type InsightEvidence = S["InsightEvidence"];
export type CriticalResult = S["CriticalResult"];

/** Insights da Fase 4: todos ou os de um analito (os do próprio analito e os gerais que o citam). */
export const getInsights = (analyte?: string) => call(api.GET("/v1/insights", { params: { query: analyte ? { analyte } : {} } }));

/** Pede uma rodada; `409 consent_required` com os insights desligados e `429 insights_refresh_too_soon` cedo demais. */
export const refreshInsights = () => call(api.POST("/v1/insights/refresh"));

export type Dashboard = S["DashboardOut"];
export type DashboardResult = S["DashboardResult"];

/** Resumo (Fase 5, D7): tudo da tela inicial numa ida. */
export const getDashboard = () => call(api.GET("/v1/dashboard"));
