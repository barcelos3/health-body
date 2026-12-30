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

export type Scores = S["ScoresOut"];
export type Trends = S["TrendsOut"];
export type AnalyteTrend = S["AnalyteTrendOut"];
export type Compare = S["CompareOut"];
export type CompareItem = S["CompareItem"];

/** Nota geral e por categoria na última coleta, e o histórico por data (Tendências). */
export const getScores = () => call(api.GET("/v1/scores"));

/** Tendência de cada analito com 2 coletas ou mais, com o estado da última. */
export const getTrends = () => call(api.GET("/v1/trends"));

/** Comparação de duas datas de coleta (D6, D11); sem datas, as duas últimas. */
export const getCompare = (range?: { from: string; to: string }) =>
  call(api.GET("/v1/compare", { params: { query: range ?? {} } }));

export type MyAnalyte = S["AnalyteSummary"];

/** Os exames que a pessoa tem (para "Comparar analitos" e a busca); `GET /v1/analytes` é o catálogo da revisão. */
export const getMyAnalytes = () => call(api.GET("/v1/analytes/mine"));
