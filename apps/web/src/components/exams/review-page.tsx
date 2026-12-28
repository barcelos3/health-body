"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import { AppShell } from "@/components/account/account-shell";
import { EDUCATIONAL } from "@/components/exams/exams-page";
import { PdfPage, type Box, type Highlight } from "@/components/exams/pdf-page";
import { Button } from "@/components/ui/controls";
import { Icon } from "@/components/ui/icon";
import { documentLink, getDocument } from "@/lib/api/documents";
import {
  confirmExam,
  getExam,
  listAnalytes,
  updateExam,
  updateObservation,
  type Analyte,
  type Exam,
  type Observation,
  type ObservationUpdate,
} from "@/lib/api/exams";
import { genericMessage, type Problem } from "@/lib/api/problems";
import { CATEGORIES, formatReference, reviewReason } from "@/lib/exams/labels";
import { editableValue, parseBrNumber } from "@/lib/exams/parse";
import { formatIsoDay } from "@/lib/format";
import { openPdf, type PDFDocumentProxy } from "@/lib/pdf/pdf";

/* Revisão assistida (Penpot: Revisão assistida / Desktop e Mobile). Só os valores com algum motivo de revisão (D7)
   entram na fila; cada um é conferido com a linha destacada no laudo. Corrigir grava na hora (PATCH); conferir sem
   mudar só marca na tela; "Não consigo ler" tira o número, e o valor fica fora das análises. Nada vale para as
   análises antes de "Salvar revisão" (POST .../confirm). */

type Item = { key: string; kind: "date" } | { key: string; kind: "obs"; id: string };
type Done = "confirmed" | "skipped";

const UNIT_MESSAGES: Record<string, string> = {
  unit_unknown: "Esta unidade não é aceita para este exame.",
  implausible: "Este valor não é possível para este exame. Confira no laudo.",
  unknown: "Escolha um exame da lista.",
};

function problemText(p: Problem): string {
  const code = p.errors[0]?.code ?? p.code ?? "";
  return UNIT_MESSAGES[code] ?? genericMessage(p);
}

function boxOf(o: Observation): Box | null {
  const b = o.source_bbox;
  return b && typeof b.x0 === "number" ? { x0: b.x0, top: b.top, x1: b.x1, bottom: b.bottom } : null;
}

/** Largura disponível do elemento, atualizada quando a janela muda. */
function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => setWidth(el.clientWidth);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

export function ReviewPage({ id }: { id: string }) {
  const router = useRouter();
  const [exam, setExam] = useState<Exam | null>(null);
  const [filename, setFilename] = useState<string | null>(null);
  const [analytes, setAnalytes] = useState<Analyte[]>([]);
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [pdfError, setPdfError] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [queue, setQueue] = useState<Item[] | null>(null);
  const [done, setDone] = useState<Record<string, Done>>({});
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [saving, setSaving] = useState(false);
  const [announce, setAnnounce] = useState("");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const [r, a] = await Promise.all([getExam(id), listAnalytes()]);
      if (cancelled) return;
      if (!r.ok) return setError(genericMessage(r.problem));
      if (a.ok) setAnalytes(a.data.analytes);
      const e = r.data;
      setExam(e);
      const items: Item[] = [];
      if (e.review_reasons.some((x) => x.startsWith("collected_at_")) || !e.collected_at)
        items.push({ key: "date", kind: "date" });
      for (const o of e.observations) if (o.review_reasons.length) items.push({ key: o.id, kind: "obs", id: o.id });
      setQueue(items);
      setActiveKey(items[0]?.key ?? null);
      const first = e.observations.find((o) => o.review_reasons.length);
      if (first) setPage(first.source_page);
      const doc = await getDocument(e.document_id);
      if (!cancelled && doc.ok) setFilename(doc.data.filename);
      // O PDF vem pelo link de uso único (o mesmo de "Ver"), decifrado pela API, e é desenhado aqui.
      const link = await documentLink(e.document_id, "inline");
      if (!link.ok) return !cancelled && setPdfError(true);
      try {
        const response = await fetch(link.data.url);
        if (!response.ok) throw new Error(String(response.status));
        const loaded = await openPdf(await response.arrayBuffer());
        if (!cancelled) setPdf(loaded);
      } catch {
        if (!cancelled) setPdfError(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [id]);

  // Sair da tela encerra o worker do pdf.js e solta o PDF da memória.
  useEffect(() => () => void pdf?.loadingTask.destroy(), [pdf]);

  const byId = useMemo(() => new Map(exam?.observations.map((o) => [o.id, o]) ?? []), [exam]);
  const total = queue?.length ?? 0;
  const checked = queue?.filter((i) => done[i.key]).length ?? 0;
  const pending = total - checked;
  const active = queue?.find((i) => i.key === activeKey) ?? null;
  const activeObs = active?.kind === "obs" ? (byId.get(active.id) ?? null) : null;

  /** Abre um item da fila e mostra a página dele no laudo. */
  const activate = useCallback(
    (key: string | null) => {
      setActiveKey(key);
      const item = queue?.find((i) => i.key === key);
      const o = item?.kind === "obs" ? byId.get(item.id) : undefined;
      if (o) setPage(o.source_page);
    },
    [queue, byId],
  );

  const highlights: Highlight[] = useMemo(() => {
    if (!exam || !queue) return [];
    const out: Highlight[] = [];
    for (const item of queue) {
      if (item.kind !== "obs" || done[item.key]) continue;
      const o = byId.get(item.id);
      const box = o && o.source_page === page ? boxOf(o) : null;
      if (box) out.push({ box, active: item.key === activeKey });
    }
    return out;
  }, [exam, queue, done, byId, page, activeKey]);

  const goNext = useCallback(
    (from: string, nextDone: Record<string, Done>) => {
      if (!queue) return;
      const start = queue.findIndex((i) => i.key === from);
      const order = [...queue.slice(start + 1), ...queue.slice(0, start)];
      activate(order.find((i) => !nextDone[i.key])?.key ?? null);
    },
    [queue, activate],
  );

  function mark(key: string, state: Done, label: string) {
    const next = { ...done, [key]: state };
    setDone(next);
    const count = queue?.filter((i) => next[i.key]).length ?? 0;
    setAnnounce(`${label}. ${count} de ${total} conferidos.`);
    goNext(key, next);
  }

  function replace(o: Observation) {
    setExam((e) => (e ? { ...e, observations: e.observations.map((x) => (x.id === o.id ? o : x)) } : e));
  }

  async function save() {
    setSaving(true);
    const r = await confirmExam(id);
    setSaving(false);
    if (!r.ok) return setError(genericMessage(r.problem));
    router.push(`/exames/${id}`);
  }

  const saveLabel = pending ? `Salvar revisão · ${pending} ${pending === 1 ? "pendente" : "pendentes"}` : "Salvar revisão";
  const saveButton = (
    <Button
      variant="solid"
      onClick={() => void save()}
      disabled={!queue || pending > 0}
      loading={saving}
      className="h-12 px-5 text-md"
    >
      <Icon name="circle-check" />
      {saveLabel}
    </Button>
  );
  const highConfidence = exam ? exam.observations.length - exam.observations.filter((o) => o.review_reasons.length).length : 0;
  const pageCount = pdf?.numPages ?? 0;

  return (
    <AppShell
      title="Revisar valores"
      subtitle={
        exam
          ? [filename, exam.lab_name, exam.collected_at ? `coleta ${formatIsoDay(exam.collected_at)}` : null]
              .filter(Boolean)
              .join(" · ")
          : undefined
      }
      action={saveButton}
    >
      <p aria-live="polite" className="sr-only">
        {announce}
      </p>
      {error && (
        <div role="alert" className="rounded-xl border border-critical-solid bg-critical-bg px-4 py-3 text-sm text-critical-fg">
          {error}
        </div>
      )}
      {exam && queue && (
        <>
          {total > 0 ? (
            <p className="flex items-start gap-3 rounded-xl bg-attention-bg px-4 py-3 text-sm text-attention-fg lg:items-center">
              <Icon name="info" size={18} className="mt-0.5 lg:mt-0" />A IA leu {exam.observations.length} valores. {total}{" "}
              {total === 1 ? "precisa" : "precisam"} da sua conferência: confira cada um com o trecho destacado do laudo antes de
              salvar.
            </p>
          ) : (
            <p className="flex items-center gap-3 rounded-xl bg-normal-bg px-4 py-3 text-sm text-normal-fg">
              <Icon name="circle-check" size={18} />
              Nada a conferir neste exame.{" "}
              <Link href={`/exames/${id}`} className="font-semibold underline underline-offset-2">
                Ver resultados
              </Link>
            </p>
          )}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_528px] lg:items-start lg:gap-6">
            <section
              aria-labelledby="laudo-titulo"
              className="order-2 hidden rounded-2xl border border-line bg-surface lg:order-1 lg:block"
            >
              <PdfToolbar page={page} pageCount={pageCount} zoom={zoom} onPage={setPage} onZoom={setZoom} />
              <PdfArea
                pdf={pdf}
                failed={pdfError}
                page={page}
                zoom={zoom}
                highlights={highlights}
                activeName={activeObs?.analyte_name ?? activeObs?.name_text}
              />
            </section>
            <div className="order-1 flex min-w-0 flex-col gap-4 lg:order-2">
              {total > 0 && (
                <section aria-labelledby="fila-titulo" className="rounded-2xl border border-line bg-surface px-5 py-4">
                  <div className="flex items-baseline justify-between gap-3">
                    <h2 id="fila-titulo" className="text-md font-semibold text-fg">
                      {total} {total === 1 ? "valor para revisar" : "valores para revisar"}
                    </h2>
                    <span className="text-sm font-medium text-brand">
                      {checked} de {total} conferidos
                    </span>
                  </div>
                  <div
                    role="progressbar"
                    aria-label="Valores conferidos"
                    aria-valuemin={0}
                    aria-valuemax={total}
                    aria-valuenow={checked}
                    className="mt-3 h-2 overflow-hidden rounded-full bg-subtle"
                  >
                    <div
                      className="h-full rounded-full bg-brand transition-[width]"
                      style={{ width: `${(checked / total) * 100}%` }}
                    />
                  </div>
                </section>
              )}
              <ol className="flex flex-col gap-4" aria-label="Valores para conferir">
                {queue.map((item, index) =>
                  item.kind === "date" ? (
                    <DateCard
                      key={item.key}
                      index={index + 1}
                      exam={exam}
                      active={item.key === activeKey}
                      state={done[item.key]}
                      onOpen={() => activate(item.key)}
                      onSaved={(e) => {
                        setExam((old) => (old ? { ...old, ...e, observations: old.observations } : old));
                        mark(item.key, "confirmed", "Data da coleta confirmada");
                      }}
                    />
                  ) : (
                    <ObservationCard
                      key={item.key}
                      index={index + 1}
                      o={byId.get(item.id)!}
                      analytes={analytes}
                      active={item.key === activeKey}
                      state={done[item.key]}
                      pdf={pdf}
                      pdfFailed={pdfError}
                      onOpen={() => activate(item.key)}
                      onSaved={(o, state) => {
                        replace(o);
                        mark(
                          item.key,
                          state,
                          `${o.analyte_name ?? o.name_text} ${state === "confirmed" ? "conferido" : "deixado de fora"}`,
                        );
                      }}
                    />
                  ),
                )}
              </ol>
              {highConfidence > 0 && (
                <Link
                  href={`/exames/${id}`}
                  className="flex min-h-touch items-center gap-3 rounded-2xl border border-line bg-surface px-5 py-4 text-sm text-fg hover:bg-subtle"
                >
                  <Icon name="circle-check" className="text-normal-fg" />
                  <span className="flex-1">
                    {highConfidence} {highConfidence === 1 ? "valor lido" : "valores lidos"} sem nada a conferir
                  </span>
                  <span className="font-semibold text-brand">Ver todos</span>
                  <Icon name="chevron-right" className="text-brand" />
                </Link>
              )}
              <p className="text-xs text-fg-secondary">
                Enter confirma · Tab vai para o próximo campo · nada vale para as análises antes de salvar a revisão
              </p>
              <div className="lg:hidden">{saveButton}</div>
            </div>
          </div>
          <p className="text-xs text-fg-secondary">{EDUCATIONAL}</p>
        </>
      )}
    </AppShell>
  );
}

function PdfToolbar({
  page,
  pageCount,
  zoom,
  onPage,
  onZoom,
}: {
  page: number;
  pageCount: number;
  zoom: number;
  onPage: (n: number) => void;
  onZoom: (z: number) => void;
}) {
  const small =
    "grid size-touch place-items-center rounded-full border border-line bg-surface text-fg hover:bg-subtle disabled:opacity-40";
  return (
    <div className="flex items-center justify-between gap-2 border-b border-line px-5 py-2">
      <h2 id="laudo-titulo" className="flex items-center gap-2 text-sm font-medium text-fg">
        <Icon name="file-text" size={16} />
        Página {page}
        {pageCount ? ` de ${pageCount}` : ""}
      </h2>
      <div className="flex items-center gap-1">
        {pageCount > 1 && (
          <>
            <button
              type="button"
              className={small}
              aria-label="Página anterior"
              disabled={page <= 1}
              onClick={() => onPage(page - 1)}
            >
              <Icon name="chevron-left" size={16} />
            </button>
            <button
              type="button"
              className={small}
              aria-label="Próxima página"
              disabled={page >= pageCount}
              onClick={() => onPage(page + 1)}
            >
              <Icon name="chevron-right" size={16} />
            </button>
          </>
        )}
        <button
          type="button"
          className={small}
          aria-label="Diminuir o zoom"
          disabled={zoom <= 0.75}
          onClick={() => onZoom(Math.max(0.75, zoom - 0.25))}
        >
          <Icon name="minus" size={16} />
        </button>
        <button
          type="button"
          className={small}
          aria-label="Aumentar o zoom"
          disabled={zoom >= 2}
          onClick={() => onZoom(Math.min(2, zoom + 0.25))}
        >
          <Icon name="plus" size={16} />
        </button>
        <span className="w-12 text-right text-xs text-fg-secondary" aria-live="polite">
          {Math.round(zoom * 100)}%
        </span>
      </div>
    </div>
  );
}

function PdfArea({
  pdf,
  failed,
  page,
  zoom,
  highlights,
  activeName,
}: {
  pdf: PDFDocumentProxy | null;
  failed: boolean;
  page: number;
  zoom: number;
  highlights: Highlight[];
  activeName?: string | null;
}) {
  const [box, width] = useWidth<HTMLDivElement>();
  const pageWidth = Math.max(0, Math.min(width - 48, 640) * zoom);
  return (
    // Área rolável alcançável pelo teclado (setas e Page Down rolam o laudo), com nome para leitor de tela.
    <div
      ref={box}
      tabIndex={0}
      role="region"
      aria-label="Laudo em PDF"
      className="max-h-[calc(100dvh-220px)] min-h-[480px] overflow-auto rounded-b-2xl bg-subtle p-6 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-brand"
    >
      {failed ? (
        <p className="py-16 text-center text-sm text-fg-secondary">
          Não foi possível abrir o laudo aqui. Use “Ver laudo em PDF” na tela do exame.
        </p>
      ) : pdf && pageWidth > 0 ? (
        <div className="mx-auto w-fit">
          <PdfPage
            doc={pdf}
            page={page}
            width={pageWidth}
            highlights={highlights}
            scrollRef={box}
            label={`Página ${page} do laudo${activeName ? `, com a linha de ${activeName} destacada` : ""}`}
          />
        </div>
      ) : (
        <p className="py-16 text-center text-sm text-fg-secondary">Abrindo o laudo…</p>
      )}
    </div>
  );
}

const CARD = "rounded-2xl border bg-surface";

function CardHeader({ index, title, subtitle, state }: { index: number; title: string; subtitle: string; state?: Done }) {
  return (
    <div className="flex items-start gap-3">
      <span
        aria-hidden="true"
        className={`grid size-7 shrink-0 place-items-center rounded-full text-xs font-semibold ${
          state ? "bg-normal-bg text-normal-fg" : "bg-attention-bg text-attention-fg"
        }`}
      >
        {state ? <Icon name="circle-check" size={14} /> : index}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-md font-semibold text-fg">{title}</span>
        <span className="block text-xs text-fg-secondary">{subtitle}</span>
      </span>
      <span
        className={`inline-flex h-7 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-semibold ${
          state === "skipped"
            ? "bg-subtle text-fg-secondary"
            : state
              ? "bg-normal-bg text-normal-fg"
              : "bg-attention-bg text-attention-fg"
        }`}
      >
        <Icon name={state ? "circle-check" : "info"} size={14} />
        {state === "skipped" ? "Fora das análises" : state ? "Conferido" : "Conferir"}
      </span>
    </div>
  );
}

function Field({ id, label, children, error }: { id: string; label: string; children: React.ReactNode; error?: string | null }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <label htmlFor={id} className="text-sm text-fg-secondary">
        {label}
      </label>
      {children}
      {error && (
        <p id={`${id}-erro`} className="text-xs text-critical-fg">
          {error}
        </p>
      )}
    </div>
  );
}

const INPUT =
  "h-12 w-full min-w-0 rounded-md border border-line-strong bg-surface px-3 text-md text-fg focus-visible:border-brand focus-visible:outline-2 focus-visible:outline-brand aria-[invalid=true]:border-critical-solid";

function ObservationCard({
  index,
  o,
  analytes,
  active,
  state,
  pdf,
  pdfFailed,
  onOpen,
  onSaved,
}: {
  index: number;
  o: Observation;
  analytes: Analyte[];
  active: boolean;
  state?: Done;
  pdf: PDFDocumentProxy | null;
  pdfFailed: boolean;
  onOpen: () => void;
  onSaved: (o: Observation, state: Done) => void;
}) {
  const [value, setValue] = useState(() => editableValue(o.value_num, o.value_qualifier, o.value_text));
  const [slug, setSlug] = useState(o.analyte_slug ?? "");
  const analyte = analytes.find((a) => a.slug === slug) ?? null;
  const units = analyte ? analyte.units : o.unit ? [o.unit] : [];
  const [unit, setUnit] = useState(o.unit ?? analyte?.canonical_unit ?? "");
  const [busy, setBusy] = useState<"confirm" | "skip" | null>(null);
  const [errors, setErrors] = useState<{ value?: string; unit?: string; analyte?: string; form?: string }>({});
  const [showPage, setShowPage] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const name = o.analyte_name ?? o.name_text;
  const idBase = `obs-${o.id}`;
  const grouped = useGroupedAnalytes(analytes);

  useEffect(() => {
    if (active) input.current?.focus();
  }, [active]);

  if (!active) {
    const summary = state
      ? `${name} · ${editableValue(o.value_num, o.value_qualifier, o.value_text)}${o.unit ? ` ${o.unit}` : ""}`
      : name;
    return (
      <li>
        <button type="button" onClick={onOpen} className={`${CARD} w-full border-line px-5 py-4 text-left hover:bg-subtle`}>
          <CardHeader
            index={index}
            title={summary}
            subtitle={
              state === "skipped"
                ? "Deixado de fora por você"
                : state
                  ? "Conferido por você"
                  : o.review_reasons.map(reviewReason).join(" · ")
            }
            state={state}
          />
        </button>
      </li>
    );
  }

  async function confirm(event: FormEvent) {
    event.preventDefault();
    const parsed = parseBrNumber(value);
    const next: typeof errors = {};
    if (!parsed) next.value = "Digite o número como está no laudo, por exemplo 13,8.";
    if (!slug) next.analyte = "Escolha qual exame é este, ou use “Não consigo ler”.";
    if (slug && !unit) next.unit = "Escolha a unidade.";
    setErrors(next);
    if (Object.keys(next).length || !parsed) return;
    const body: ObservationUpdate = {};
    if (slug !== (o.analyte_slug ?? "")) body.analyte_slug = slug;
    if (o.value_num === null || Number(o.value_num) !== parsed.value) body.value_num = parsed.value;
    if ((o.value_qualifier ?? null) !== parsed.qualifier) body.value_qualifier = parsed.qualifier;
    if (unit !== (o.unit ?? "")) body.unit = unit;
    if (!Object.keys(body).length) return onSaved(o, "confirmed");
    setBusy("confirm");
    const r = await updateObservation(o.id, body);
    setBusy(null);
    if (!r.ok) {
      const code = r.problem.errors[0]?.code ?? r.problem.code;
      const field = r.problem.errors[0]?.field;
      if (field === "unit") return setErrors({ unit: problemText(r.problem) });
      if (code === "implausible" || field === "value_num") return setErrors({ value: problemText(r.problem) });
      if (field === "analyte_slug") return setErrors({ analyte: problemText(r.problem) });
      return setErrors({ form: problemText(r.problem) });
    }
    onSaved(r.data, "confirmed");
  }

  async function skip() {
    setBusy("skip");
    const r = await updateObservation(o.id, { value_num: null });
    setBusy(null);
    if (!r.ok) return setErrors({ form: problemText(r.problem) });
    onSaved(r.data, "skipped");
  }

  const confidence = Math.round(Number(o.confidence) * 100);
  const parsed = parseBrNumber(value);
  const confirmLabel = parsed ? `Confirmar ${value.trim()}${unit ? ` ${unit}` : ""}` : "Confirmar";
  const box = boxOf(o);

  return (
    <li>
      <form
        onSubmit={(e) => void confirm(e)}
        aria-labelledby={`${idBase}-titulo`}
        className={`${CARD} flex flex-col gap-4 border-2 border-attention-solid px-5 py-5`}
      >
        <div id={`${idBase}-titulo`}>
          <CardHeader
            index={index}
            title={name}
            subtitle={`Página ${o.source_page} · linha destacada no laudo${o.analyte_name && o.analyte_name !== o.name_text ? ` · no laudo: ${o.name_text}` : ""}`}
          />
        </div>

        {/* Celular: o trecho do laudo em volta do valor (Penpot: Revisão assistida / Mobile). */}
        <div className="rounded-xl border border-line p-3 lg:hidden">
          <div className="mb-2 flex items-center justify-between text-xs text-fg-secondary">
            <span className="flex items-center gap-1.5">
              <Icon name="file-text" size={14} />
              Trecho do laudo · página {o.source_page}
            </span>
            <button
              type="button"
              className="min-h-touch font-semibold text-brand"
              onClick={() => setShowPage((s) => !s)}
              aria-expanded={showPage}
            >
              {showPage ? "Ver trecho" : "Ver página"}
            </button>
          </div>
          <MobileExcerpt pdf={pdf} failed={pdfFailed} page={o.source_page} box={box} crop={!showPage} name={name} />
        </div>

        {o.review_reasons.includes("low_confidence") && (
          <div>
            <div className="flex justify-between text-xs">
              <span className="text-fg-secondary">Confiança da leitura</span>
              <span className="font-semibold text-attention-fg">{confidence}%</span>
            </div>
            <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-subtle" aria-hidden="true">
              <div className="h-full rounded-full bg-attention-solid" style={{ width: `${confidence}%` }} />
            </div>
          </div>
        )}
        <p className="flex items-start gap-2 rounded-md bg-subtle px-3 py-2 text-xs text-fg-secondary">
          <Icon name="eye" size={14} className="mt-0.5" />
          {o.review_reasons.map(reviewReason).join(" · ")}. No laudo: “{o.value_text}
          {o.unit ? ` ${o.unit}` : ""}”.
        </p>

        {!o.analyte_slug && (
          <Field id={`${idBase}-analito`} label="Qual exame é este?" error={errors.analyte}>
            <select
              id={`${idBase}-analito`}
              className={INPUT}
              value={slug}
              aria-invalid={errors.analyte ? true : undefined}
              aria-describedby={errors.analyte ? `${idBase}-analito-erro` : undefined}
              onChange={(e) => {
                setSlug(e.target.value);
                const a = analytes.find((x) => x.slug === e.target.value);
                setUnit(a && o.unit && a.units.includes(o.unit) ? o.unit : (a?.canonical_unit ?? ""));
              }}
            >
              <option value="">Escolha…</option>
              {grouped.map(([category, items]) => (
                <optgroup key={category} label={CATEGORIES[category] ?? category}>
                  {items.map((a) => (
                    <option key={a.slug} value={a.slug}>
                      {a.name}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          </Field>
        )}

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
          <Field id={`${idBase}-valor`} label="Valor" error={errors.value}>
            <input
              ref={input}
              id={`${idBase}-valor`}
              className={INPUT}
              inputMode="decimal"
              autoComplete="off"
              value={value}
              aria-invalid={errors.value ? true : undefined}
              aria-describedby={errors.value ? `${idBase}-valor-erro` : undefined}
              onChange={(e) => setValue(e.target.value)}
            />
          </Field>
          <Field id={`${idBase}-unidade`} label="Unidade" error={errors.unit}>
            <select
              id={`${idBase}-unidade`}
              className={INPUT}
              value={unit}
              disabled={!units.length}
              aria-invalid={errors.unit ? true : undefined}
              aria-describedby={errors.unit ? `${idBase}-unidade-erro` : undefined}
              onChange={(e) => setUnit(e.target.value)}
            >
              {!units.includes(unit) && <option value={unit}>{unit || "—"}</option>}
              {units.map((u) => (
                <option key={u} value={u}>
                  {u}
                </option>
              ))}
              {analyte?.percent_of && !units.includes("%") && <option value="%">%</option>}
            </select>
          </Field>
          <div className="col-span-2 flex min-w-0 flex-col gap-1.5 lg:col-span-1">
            <span className="text-sm text-fg-secondary">Referência</span>
            <span className="flex h-12 items-center rounded-md border border-line bg-subtle px-3 text-md text-fg-secondary">
              {formatReference(o)}
            </span>
          </div>
        </div>
        {errors.form && (
          <p role="alert" className="text-sm text-critical-fg">
            {errors.form}
          </p>
        )}
        <div className="flex flex-col gap-2 sm:flex-row">
          <Button
            type="submit"
            variant="solid"
            loading={busy === "confirm"}
            disabled={busy === "skip"}
            className="h-12 text-md sm:flex-1"
          >
            <Icon name="circle-check" />
            {confirmLabel}
          </Button>
          <Button
            type="button"
            variant="outline"
            loading={busy === "skip"}
            disabled={busy === "confirm"}
            onClick={() => void skip()}
            className="h-12"
          >
            Não consigo ler
          </Button>
        </div>
      </form>
    </li>
  );
}

function useGroupedAnalytes(analytes: Analyte[]): [string, Analyte[]][] {
  return useMemo(() => {
    const groups = new Map<string, Analyte[]>();
    for (const a of analytes) groups.set(a.category, [...(groups.get(a.category) ?? []), a]);
    return [...groups.entries()];
  }, [analytes]);
}

function MobileExcerpt({
  pdf,
  failed,
  page,
  box,
  crop,
  name,
}: {
  pdf: PDFDocumentProxy | null;
  failed: boolean;
  page: number;
  box: Box | null;
  crop: boolean;
  name: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  return (
    <div ref={ref} className="w-full min-w-0 overflow-hidden">
      {failed ? (
        <p className="py-6 text-center text-xs text-fg-secondary">Não foi possível abrir o laudo aqui.</p>
      ) : pdf && width > 0 ? (
        <PdfPage
          doc={pdf}
          page={page}
          width={crop && box ? width * 1.8 : width}
          highlights={box ? [{ box, active: true }] : []}
          crop={crop && Boolean(box)}
          label={`Trecho da página ${page} do laudo, com a linha de ${name} destacada`}
        />
      ) : (
        <p className="py-6 text-center text-xs text-fg-secondary">Abrindo o laudo…</p>
      )}
    </div>
  );
}

function DateCard({
  index,
  exam,
  active,
  state,
  onOpen,
  onSaved,
}: {
  index: number;
  exam: Exam;
  active: boolean;
  state?: Done;
  onOpen: () => void;
  onSaved: (e: Exam) => void;
}) {
  const [value, setValue] = useState(exam.collected_at ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const reasons = exam.review_reasons.filter((r) => r.startsWith("collected_at_"));

  useEffect(() => {
    if (active) input.current?.focus();
  }, [active]);

  if (!active) {
    return (
      <li>
        <button type="button" onClick={onOpen} className={`${CARD} w-full border-line px-5 py-4 text-left hover:bg-subtle`}>
          <CardHeader
            index={index}
            title={state && exam.collected_at ? `Data da coleta · ${formatIsoDay(exam.collected_at)}` : "Data da coleta"}
            subtitle={state ? "Conferida por você" : reasons.map(reviewReason).join(" · ") || "Confira a data"}
            state={state}
          />
        </button>
      </li>
    );
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!value) return setError("Informe a data da coleta que está no laudo.");
    setBusy(true);
    const r = await updateExam(exam.id, value);
    setBusy(false);
    if (!r.ok)
      return setError(
        r.problem.errors[0]?.code === "out_of_range" ? "A data precisa estar entre 1900 e hoje." : genericMessage(r.problem),
      );
    onSaved(r.data);
  }

  return (
    <li>
      <form
        onSubmit={(e) => void save(e)}
        aria-labelledby="data-titulo"
        className={`${CARD} flex flex-col gap-4 border-2 border-attention-solid px-5 py-5`}
      >
        <div id="data-titulo">
          <CardHeader index={index} title="Data da coleta" subtitle={reasons.map(reviewReason).join(" · ") || "Confira a data"} />
        </div>
        <Field id="data-coleta" label="Data da coleta (como está no laudo)" error={error}>
          <input
            ref={input}
            id="data-coleta"
            type="date"
            className={INPUT}
            value={value}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "data-coleta-erro" : undefined}
            onChange={(e) => setValue(e.target.value)}
          />
        </Field>
        <Button type="submit" variant="solid" loading={busy} className="h-12 text-md">
          <Icon name="circle-check" />
          Confirmar a data
        </Button>
      </form>
    </li>
  );
}
