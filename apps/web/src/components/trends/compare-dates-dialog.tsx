"use client";

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/controls";
import { getCompare } from "@/lib/api/analysis";
import { genericMessage } from "@/lib/api/problems";
import { formatIsoDay, formatMonthYear } from "@/lib/format";

/* "Comparar datas" (Fase 5, PR 8, D11; Penpot: Tendências / Comparar datas, Desktop e Mobile). Duas escolhas de data
   de coleta (De e Até, só datas que existem), a prévia de quantos exames aparecem nas duas e "Comparar". A comparação
   é da API (`GET /v1/compare`), com a mesma regra da tendência do worker (D6). */

export type Range = { from: string; to: string };

type Props = {
  open: boolean;
  dates: string[];
  initial: Range | null;
  onCancel: () => void;
  onCompare: (range: Range) => void;
};

/** "mar/25"; com duas coletas no mesmo mês, o dia ("10 mar 2025") para não confundir. */
export function dateChipLabel(dates: string[], day: string): string {
  const month = formatMonthYear(day);
  return dates.filter((d) => formatMonthYear(d) === month).length > 1 ? formatIsoDay(day) : month;
}

function DateChoices({
  legend,
  name,
  dates,
  value,
  onChange,
  isDisabled,
}: {
  legend: string;
  name: string;
  dates: string[];
  value: string;
  onChange: (d: string) => void;
  isDisabled: (d: string) => boolean;
}) {
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-2 text-sm font-semibold text-fg">{legend}</legend>
      <div className="flex flex-wrap gap-2">
        {dates.map((d) => {
          const disabled = isDisabled(d);
          return (
            <label
              key={d}
              className={`inline-flex min-h-11 cursor-pointer items-center rounded-full border px-4 text-sm has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-focus ${
                value === d
                  ? "border-brand bg-brand-subtle font-semibold text-brand"
                  : disabled
                    ? "cursor-not-allowed border-dashed border-line bg-subtle text-fg-muted"
                    : "border-line bg-surface text-fg hover:bg-subtle"
              }`}
            >
              <input
                type="radio"
                name={name}
                value={d}
                checked={value === d}
                disabled={disabled}
                onChange={() => onChange(d)}
                aria-label={formatIsoDay(d)}
                className="sr-only"
              />
              <span aria-hidden="true">{dateChipLabel(dates, d)}</span>
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

export function CompareDatesDialog({ open, dates, initial, onCancel, onCompare }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const start = initial ?? { from: dates.at(-2) ?? "", to: dates.at(-1) ?? "" };
  const [from, setFrom] = useState(start.from);
  const [to, setTo] = useState(start.to);
  const [preview, setPreview] = useState<{ key: string; text: string } | null>(null);

  useEffect(() => {
    if (open && !ref.current?.open) ref.current?.showModal();
    if (!open && ref.current?.open) ref.current.close();
  }, [open]);

  const valid = !!from && !!to && from < to;
  const key = `${from}|${to}`;
  useEffect(() => {
    if (!open || !valid) return;
    let active = true;
    void getCompare({ from, to }).then((r) => {
      if (!active) return;
      const text = r.ok
        ? `${formatIsoDay(from)} a ${formatIsoDay(to)} · ${r.data.items.length} ${r.data.items.length === 1 ? "exame" : "exames"} nas duas datas`
        : genericMessage(r.problem);
      setPreview({ key, text });
    });
    return () => {
      active = false;
    };
  }, [open, valid, from, to, key]);

  function pickFrom(d: string) {
    setFrom(d);
    // "Até" precisa ser depois de "De": se não for mais, passa para a coleta seguinte.
    if (to <= d) setTo(dates.find((x) => x > d) ?? "");
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby="comparar-titulo"
      aria-describedby="comparar-texto"
      onCancel={(e) => {
        e.preventDefault();
        onCancel();
      }}
      className="m-auto w-[min(560px,calc(100vw-2rem))] rounded-2xl bg-surface p-6 text-fg shadow-xl backdrop:bg-[var(--hb-color-ink-950)]/60 lg:p-7"
    >
      {open && (
        <form
          method="dialog"
          className="flex flex-col gap-5"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid) onCompare({ from, to });
          }}
        >
          <div>
            <h2 id="comparar-titulo" className="text-xl font-bold">
              Comparar datas
            </h2>
            <p id="comparar-texto" className="mt-1 text-sm text-fg-secondary">
              Escolha duas datas de coleta. A comparação usa os exames que aparecem nas duas.
            </p>
          </div>
          <DateChoices
            legend="De"
            name="de"
            dates={dates}
            value={from}
            onChange={pickFrom}
            isDisabled={(d) => d === dates.at(-1)}
          />
          <DateChoices legend="Até" name="ate" dates={dates} value={to} onChange={setTo} isDisabled={(d) => d <= from} />
          <p aria-live="polite" className="min-h-5 text-sm text-fg-secondary">
            {valid && preview?.key === key ? preview.text : ""}
          </p>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button variant="outline" type="button" onClick={onCancel}>
              Cancelar
            </Button>
            <Button variant="solid" type="submit" disabled={!valid}>
              Comparar
            </Button>
          </div>
        </form>
      )}
    </dialog>
  );
}
