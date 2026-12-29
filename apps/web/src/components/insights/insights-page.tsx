"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { AppShell } from "@/components/account/account-shell";
import { InsightsConsentDialog } from "@/components/analysis/insights-consent-dialog";
import { consentVersion } from "@/components/consent/consent-text";
import { InsightCard } from "@/components/insights/insight-card";
import { Button } from "@/components/ui/controls";
import { Icon } from "@/components/ui/icon";
import { grantConsent } from "@/lib/api/account";
import { getInsights, refreshInsights, type Insights } from "@/lib/api/analysis";
import { genericMessage } from "@/lib/api/problems";
import { criticalFromResults } from "@/lib/exams/labels";
import { formatDate, formatMonthYear } from "@/lib/format";

/* Tela Insights (Fase 4, PR 12a; Penpot: Insights, Insights / Desligados e Insights / Consentimento, Desktop e
   Mobile). Os textos são da IA, conferidos pelos guardrails no worker; o aviso de valor crítico e o rodapé são fixos.
   Ligar e atualizar só pedem uma rodada ao worker: a tela consulta de novo a cada poucos segundos até a rodada
   terminar (a data de atualização muda) ou o tempo acabar. */

export const INSIGHTS_FOOTER =
  "Informação educativa. Não substitui avaliação médica. Os textos são escritos pela IA a partir dos seus resultados, sem seu nome nem documentos, e cada número e data é conferido automaticamente.";

const POLL_MS = 3_000;
const POLL_FOR_MS = 90_000;

function time(iso: string): string {
  const d = new Date(iso);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function basis(data: Insights): string | null {
  if (data.collections === 0 || !data.first_collected_at || !data.last_collected_at) return null;
  const n = data.collections === 1 ? "1 coleta" : `${data.collections} coletas`;
  const range =
    data.collections === 1
      ? `de ${formatMonthYear(data.last_collected_at)}`
      : `de ${formatMonthYear(data.first_collected_at)} a ${formatMonthYear(data.last_collected_at)}`;
  return `Com base em ${n}, ${range}` + (data.updated_at ? ` · atualizados em ${formatDate(data.updated_at)}` : "");
}

export function InsightsPage() {
  const [data, setData] = useState<Insights | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Esperando uma rodada: a data de atualização de antes e até quando consultar.
  const [waiting, setWaiting] = useState<{ before: string | null; until: number } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async () => {
    const r = await getInsights();
    if (!r.ok) {
      setError(genericMessage(r.problem));
      return null;
    }
    setError(null);
    setData(r.data);
    return r.data;
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- carga inicial da tela
    void load();
  }, [load]);

  useEffect(() => {
    if (!waiting) return;
    timer.current = setTimeout(async () => {
      const fresh = await load();
      if (fresh && fresh.updated_at !== waiting.before) return setWaiting(null);
      if (Date.now() >= waiting.until) {
        setWaiting(null);
        setNotice("A atualização está demorando. Volte em alguns minutos.");
        return;
      }
      setWaiting({ ...waiting });
    }, POLL_MS);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [waiting, load]);

  async function enable() {
    setBusy(true);
    const r = await grantConsent("ai_insights", consentVersion("ai_insights"));
    setBusy(false);
    if (!r.ok) return setAskError(genericMessage(r.problem));
    setAsking(false);
    setNotice(null);
    // O aceite já pede a primeira rodada (gatilho `consent`).
    setWaiting({ before: data?.updated_at ?? null, until: Date.now() + POLL_FOR_MS });
    await load();
  }

  async function refresh() {
    setBusy(true);
    setNotice(null);
    const r = await refreshInsights();
    setBusy(false);
    if (r.ok) return setWaiting({ before: data?.updated_at ?? null, until: Date.now() + POLL_FOR_MS });
    if (r.problem.code === "insights_refresh_too_soon") {
      await load();
      return setNotice("Os insights foram atualizados há pouco. Tente de novo em alguns minutos.");
    }
    setNotice(genericMessage(r.problem));
  }

  const critical = data ? criticalFromResults(data.critical) : null;
  const availableAt = data?.refresh_available_at ?? null;
  const canRefresh = !!data?.enabled && data.collections > 0 && !availableAt && !waiting;
  const refreshButton = (label: string) =>
    data?.enabled && data.collections > 0 ? (
      <Button variant="solid" onClick={refresh} loading={busy || !!waiting} disabled={!canRefresh}>
        <Icon name="sparkles" size={16} />
        {label}
      </Button>
    ) : null;

  return (
    <AppShell
      title="Insights"
      subtitle={data ? (basis(data) ?? "Explicações curtas sobre seus resultados, escritas pela IA") : undefined}
      action={refreshButton("Atualizar")}
    >
      {error && (
        <div role="alert" className="rounded-xl border border-critical-solid bg-critical-bg px-4 py-3 text-sm text-critical-fg">
          {error}
        </div>
      )}
      {!data && !error && (
        <p role="status" className="text-sm text-fg-secondary">
          Carregando…
        </p>
      )}
      {critical && (
        <div className="flex items-start gap-3 rounded-xl bg-critical-bg px-4 py-3 text-sm font-medium text-critical-fg">
          <Icon name="octagon-alert" size={18} className="mt-0.5" />
          <p>{critical}</p>
        </div>
      )}
      {data && data.enabled && (
        <div className="flex flex-col gap-2 lg:hidden">
          {data.updated_at && <p className="text-xs text-fg-secondary">Atualizados em {formatDate(data.updated_at)}</p>}
          {refreshButton("Atualizar insights")}
        </div>
      )}
      <div aria-live="polite" className="contents">
        {waiting && (
          <p role="status" className="flex items-center gap-2 rounded-xl bg-subtle px-4 py-3 text-sm text-fg-secondary">
            <Icon name="refresh-cw" size={16} className="animate-spin motion-reduce:animate-none" />A IA está escrevendo os
            insights. Isso leva alguns segundos.
          </p>
        )}
        {notice && <p className="rounded-xl bg-subtle px-4 py-3 text-sm text-fg-secondary">{notice}</p>}
        {availableAt && !waiting && (
          <p className="text-xs text-fg-secondary">Dá para atualizar de novo a partir das {time(availableAt)}.</p>
        )}
      </div>

      {data && !data.enabled && (
        <section className="flex flex-col items-start gap-3 rounded-2xl border border-line bg-surface p-6 lg:p-7">
          <span className="grid size-12 place-items-center rounded-full bg-brand-subtle text-brand">
            <Icon name="sparkles" size={22} />
          </span>
          <h2 className="text-lg font-semibold text-fg">Os insights estão desligados</h2>
          <p className="max-w-[60ch] text-sm text-fg-secondary">
            Com eles ligados, a IA escreve explicações curtas sobre seus resultados, sempre mostrando em quais se baseia. O estado
            de cada resultado, as tendências e os avisos de valor crítico funcionam sem eles.
          </p>
          <Button
            variant="solid"
            onClick={() => {
              setAskError(null);
              setAsking(true);
            }}
          >
            Ligar insights
          </Button>
        </section>
      )}
      {data && data.enabled && data.collections === 0 && (
        <section className="flex flex-col items-start gap-3 rounded-2xl border border-line bg-surface p-6">
          <h2 className="text-lg font-semibold text-fg">Ainda não há exames prontos</h2>
          <p className="text-sm text-fg-secondary">Quando um laudo for lido e estiver pronto, a IA escreve os insights aqui.</p>
          <Link href="/documentos" className="text-sm font-semibold text-brand underline-offset-2 hover:underline">
            Enviar exames
          </Link>
        </section>
      )}
      {data && data.enabled && data.collections > 0 && data.insights.length === 0 && !waiting && (
        <section className="flex flex-col items-start gap-2 rounded-2xl border border-line bg-surface p-6">
          <h2 className="text-lg font-semibold text-fg">Ainda não há insights</h2>
          <p className="text-sm text-fg-secondary">
            {data.updated_at
              ? "Na última atualização, a IA não escreveu nenhum insight que passasse pela conferência. Tente atualizar mais tarde."
              : "Use o botão Atualizar para a IA escrever os primeiros."}
          </p>
        </section>
      )}
      {data?.enabled && data.insights.map((i) => <InsightCard key={i.id} insight={i} />)}

      {data && (
        <p className="flex items-start gap-2 px-1 text-xs text-fg-secondary">
          <Icon name="info" size={14} className="mt-0.5" />
          <span>
            {INSIGHTS_FOOTER} Para desligar, vá em{" "}
            <Link href="/perfil/privacidade" className="font-semibold text-brand underline-offset-2 hover:underline">
              Privacidade
            </Link>
            .
          </span>
        </p>
      )}
      <InsightsConsentDialog open={asking} busy={busy} error={askError} onCancel={() => setAsking(false)} onAccept={enable} />
    </AppShell>
  );
}
