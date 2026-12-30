"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { AppShell } from "@/components/account/account-shell";
import { StatusChip } from "@/components/status-chip/status-chip";
import { Icon } from "@/components/ui/icon";
import { listExams, type ExamSummary } from "@/lib/api/exams";
import { genericMessage } from "@/lib/api/problems";
import { activeCount, apiFilters, filtersQuery, NO_FILTERS, type Filters, type Period } from "@/lib/exams/filters";
import { formatIsoDay } from "@/lib/format";

/* Exames lidos dos laudos (Fase 3). Mesmo layout de tabela do Penpot (Exames / Desktop). Fase 4: exame pronto com
   valor crítico ganha o selo, para a pessoa não perder o aviso. Fase 5 (D10): filtros de período, laboratório e "só
   fora da faixa", na URL; a lista é a linha do tempo por data. */

export const EDUCATIONAL = "Informação educativa. Não substitui avaliação médica.";

const COLUMNS = "lg:grid-cols-[minmax(0,1fr)_150px_130px_minmax(0,220px)_44px]";

function subtitle(exams: ExamSummary[]): string {
  const results = exams.reduce((n, e) => n + e.results, 0);
  const last = exams
    .map((e) => e.collected_at)
    .filter((d): d is string => Boolean(d))
    .sort()
    .at(-1);
  const parts = [
    `${results} ${results === 1 ? "resultado" : "resultados"} de ${exams.length} ${exams.length === 1 ? "exame" : "exames"}`,
  ];
  if (last) parts.push(`última coleta em ${formatIsoDay(last)}`);
  return parts.join(" · ");
}

function ExamRow({ exam }: { exam: ExamSummary }) {
  const review = exam.status === "review";
  const toConfirm = exam.to_review || (exam.review_reasons.length ? 1 : 0);
  return (
    <li className="border-t border-line">
      <Link
        href={review ? `/exames/${exam.id}/revisar` : `/exames/${exam.id}`}
        className={`flex flex-col gap-2 px-5 py-4 hover:bg-subtle lg:grid ${COLUMNS} lg:items-center lg:gap-4 lg:px-6`}
      >
        <span className="min-w-0">
          <span className="block truncate text-sm font-semibold text-fg">{exam.lab_name ?? "Laboratório não identificado"}</span>
          <span className="block text-xs text-fg-secondary lg:hidden">
            {exam.collected_at ? `Coleta em ${formatIsoDay(exam.collected_at)}` : "Data da coleta não encontrada"}
          </span>
        </span>
        <span className="hidden text-sm text-fg-secondary lg:block">
          {exam.collected_at ? formatIsoDay(exam.collected_at) : "—"}
        </span>
        <span className="text-sm text-fg-secondary">
          {exam.results} {exam.results === 1 ? "resultado" : "resultados"}
        </span>
        <span className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex h-7 items-center gap-1.5 rounded-full px-2.5 text-xs font-semibold ${
              review ? "bg-attention-bg text-attention-fg" : "bg-normal-bg text-normal-fg"
            }`}
          >
            <Icon name={review ? "info" : "circle-check"} size={14} />
            {review ? "Revisar" : "Pronto"}
          </span>
          {review && (
            <span className="text-xs text-attention-fg">
              {toConfirm} {toConfirm === 1 ? "valor a confirmar" : "valores a confirmar"}
            </span>
          )}
          {!review && exam.critical > 0 && (
            <StatusChip status="critical" label={exam.critical === 1 ? "1 valor crítico" : `${exam.critical} valores críticos`} />
          )}
        </span>
        <Icon name="chevron-right" className="hidden text-fg-secondary lg:block" />
      </Link>
    </li>
  );
}

const PERIODS: { id: Period; label: string }[] = [
  { id: "6m", label: "6 meses" },
  { id: "1y", label: "1 ano" },
  { id: "all", label: "Tudo" },
];

function FilterBar({ filters, labs, onChange }: { filters: Filters; labs: string[]; onChange: (f: Filters) => void }) {
  const chip = (on: boolean) =>
    `inline-flex min-h-11 items-center gap-2 rounded-full border px-4 text-sm ${
      on ? "border-brand bg-brand-subtle font-semibold text-brand" : "border-line bg-surface text-fg hover:bg-subtle"
    }`;
  return (
    <div role="group" aria-label="Filtros" className="flex flex-wrap items-center gap-2">
      <button
        type="button"
        aria-pressed={filters.outOfRange}
        onClick={() => onChange({ ...filters, outOfRange: !filters.outOfRange })}
        className={chip(filters.outOfRange)}
      >
        <Icon name="info" size={16} />
        Fora da faixa
      </button>
      <label className="inline-flex items-center">
        <span className="sr-only">Laboratório</span>
        <select
          value={filters.lab ?? ""}
          onChange={(e) => onChange({ ...filters, lab: e.target.value || null })}
          className={`${chip(!!filters.lab)} pr-3`}
        >
          <option value="">Todos os laboratórios</option>
          {[...new Set([...labs, ...(filters.lab ? [filters.lab] : [])])].map((l) => (
            <option key={l} value={l}>
              {l}
            </option>
          ))}
        </select>
      </label>
      <div role="group" aria-label="Período" className="flex rounded-full bg-subtle p-1">
        {PERIODS.map((p) => (
          <button
            key={p.id}
            type="button"
            aria-pressed={filters.period === p.id}
            onClick={() => onChange({ ...filters, period: p.id })}
            className={`min-h-10 rounded-full px-4 text-sm ${
              filters.period === p.id ? "bg-surface font-semibold text-fg shadow-sm" : "text-fg-secondary hover:text-fg"
            }`}
          >
            {p.label}
          </button>
        ))}
      </div>
      {activeCount(filters) > 0 && (
        <button
          type="button"
          onClick={() => onChange(NO_FILTERS)}
          className="inline-flex min-h-11 items-center px-2 text-sm font-semibold text-brand underline-offset-2 hover:underline"
        >
          Limpar filtros
        </button>
      )}
    </div>
  );
}

export function ExamsPage({ initial = NO_FILTERS }: { initial?: Filters }) {
  const router = useRouter();
  const [filters, setFilters] = useState<Filters>(initial);
  const [exams, setExams] = useState<ExamSummary[] | null>(null);
  const [labs, setLabs] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const active = activeCount(filters);

  useEffect(() => {
    let current = true;
    void listExams(undefined, apiFilters(filters)).then((r) => {
      if (!current) return;
      if (r.ok) {
        setExams(r.data.exams);
        setNext(r.data.next_before ?? null);
        setError(null);
      } else setError(genericMessage(r.problem));
    });
    return () => {
      current = false;
    };
  }, [filters]);

  useEffect(() => {
    // Os laboratórios da pessoa, para a escolha do filtro (os 100 laudos mais recentes bastam).
    void listExams().then((r) => {
      if (r.ok) setLabs([...new Set(r.data.exams.map((e) => e.lab_name).filter((l): l is string => !!l))].sort());
    });
  }, []);

  function change(f: Filters) {
    setFilters(f);
    router.replace(`/exames${filtersQuery(f)}`, { scroll: false });
  }

  async function more() {
    if (!next) return;
    const r = await listExams(next, apiFilters(filters));
    if (!r.ok) return setError(genericMessage(r.problem));
    setExams((all) => [...(all ?? []), ...r.data.exams]);
    setNext(r.data.next_before ?? null);
  }

  return (
    <AppShell
      title="Exames"
      subtitle={
        exams?.length
          ? subtitle(exams) + (active ? ` · ${active} ${active === 1 ? "filtro" : "filtros"}` : "")
          : exams && active
            ? `Nenhum laudo · ${active} ${active === 1 ? "filtro" : "filtros"}`
            : "Os resultados lidos dos seus laudos"
      }
      action={
        <Link
          href="/documentos"
          className="inline-flex h-12 items-center gap-2 rounded-full bg-brand px-5 text-md font-semibold text-fg-on-brand hover:bg-brand-hover"
        >
          <Icon name="upload-cloud" />
          Enviar exames
        </Link>
      }
    >
      {error && (
        <div role="alert" className="rounded-xl border border-critical-solid bg-critical-bg px-4 py-3 text-sm text-critical-fg">
          {error}
        </div>
      )}
      {(labs.length > 0 || active > 0) && <FilterBar filters={filters} labs={labs} onChange={change} />}
      <section aria-labelledby="exames-titulo" className="overflow-hidden rounded-2xl border border-line bg-surface">
        <div className="px-5 py-4 lg:px-6">
          <h2 id="exames-titulo" className="text-md font-semibold text-fg">
            Laudos lidos
          </h2>
          <p className="text-xs text-fg-secondary">
            {exams === null
              ? "Carregando…"
              : exams.length
                ? `${exams.length} ${exams.length === 1 ? "exame" : "exames"}`
                : active
                  ? "Nenhum laudo com esses filtros"
                  : "Nenhum exame lido ainda"}
          </p>
        </div>
        {exams && exams.length === 0 && active > 0 && (
          <div className="flex flex-col items-center gap-2 border-t border-line px-6 py-10 text-center">
            <p className="text-sm text-fg-secondary">Nenhum laudo bate com esses filtros.</p>
            <button
              type="button"
              onClick={() => change(NO_FILTERS)}
              className="min-h-touch text-sm font-semibold text-brand underline-offset-2 hover:underline"
            >
              Limpar filtros
            </button>
          </div>
        )}
        {exams && exams.length === 0 && active === 0 && (
          <div className="flex flex-col items-center gap-2 border-t border-line px-6 py-12 text-center">
            <span className="grid size-16 place-items-center rounded-full bg-brand-subtle text-brand">
              <Icon name="flask-conical" size={26} />
            </span>
            <h3 className="text-md font-semibold text-fg">Seus resultados aparecem aqui</h3>
            <p className="text-sm text-fg-secondary">
              Envie um PDF em{" "}
              <Link href="/documentos" className="font-semibold text-brand underline underline-offset-2">
                Documentos
              </Link>{" "}
              e ligue a leitura automática.
            </p>
          </div>
        )}
        {exams && exams.length > 0 && (
          <>
            <div
              aria-hidden="true"
              className={`hidden border-t border-line bg-subtle px-6 py-3 text-xs font-semibold tracking-wider text-fg-secondary lg:grid ${COLUMNS} lg:gap-4`}
            >
              <span>LABORATÓRIO</span>
              <span>DATA DA COLETA</span>
              <span>RESULTADOS</span>
              <span>ESTADO</span>
              <span />
            </div>
            <ul aria-label="Laudos lidos">
              {exams.map((e) => (
                <ExamRow key={e.id} exam={e} />
              ))}
            </ul>
            {next && (
              <div className="border-t border-line px-5 py-3 lg:px-6">
                <button
                  type="button"
                  onClick={() => void more()}
                  className="min-h-touch text-sm font-semibold text-brand hover:text-brand-hover"
                >
                  Mostrar mais
                </button>
              </div>
            )}
          </>
        )}
        <p className="flex items-center gap-2 border-t border-line px-5 py-4 text-xs text-fg-secondary lg:px-6">
          <Icon name="shield-check" size={14} className="shrink-0 text-brand" />A faixa de referência é a do laudo de cada
          laboratório. {EDUCATIONAL}
        </p>
      </section>
    </AppShell>
  );
}
