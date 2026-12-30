"use client";

import { useRouter } from "next/navigation";
import { useId, useRef, useState } from "react";

import { StatusChip } from "@/components/status-chip/status-chip";
import { Icon } from "@/components/ui/icon";
import { getMyAnalytes, type MyAnalyte } from "@/lib/api/analysis";
import { listExams, type ExamSummary } from "@/lib/api/exams";
import { genericMessage } from "@/lib/api/problems";
import { CATEGORIES } from "@/lib/exams/labels";
import { formatIsoDay } from "@/lib/format";
import { searchAnalytes, searchExams } from "@/lib/search";

/* Busca (Fase 5, PR 9, D4; Penpot: Busca / Aberta / Desktop). Campo com lista de sugestões no padrão combobox da
   WAI-ARIA: setas escolhem, Enter abre, Esc fecha. Procura só nos exames e laudos da pessoa, carregados na primeira vez
   que o campo recebe o foco. Grupos EXAMES (nome, categoria, último valor e estado) e LAUDOS (laboratório e coleta). */

type Option = { id: string; href: string };
type Data = { analytes: MyAnalyte[]; exams: ExamSummary[] };

function lastValue(a: MyAnalyte): string {
  const nf = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: a.analyte.decimals });
  return `${a.last_value_qualifier ? `${a.last_value_qualifier} ` : ""}${nf.format(Number(a.last_value))} ${a.analyte.canonical_unit}`;
}

export function SearchBox({ autoFocus = false, onNavigate }: { autoFocus?: boolean; onNavigate?: () => void }) {
  const router = useRouter();
  const id = useId();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const loading = useRef(false);

  async function load() {
    if (data || loading.current) return;
    loading.current = true;
    const [a, e] = await Promise.all([getMyAnalytes(), listExams()]);
    loading.current = false;
    if (!a.ok) return setError(genericMessage(a.problem));
    if (!e.ok) return setError(genericMessage(e.problem));
    setData({ analytes: a.data.analytes, exams: e.data.exams });
  }

  const analytes = data ? searchAnalytes(data.analytes, query) : [];
  const exams = data ? searchExams(data.exams, query) : [];
  const options: Option[] = [
    ...analytes.map((a) => ({ id: `${id}-a-${a.analyte.slug}`, href: `/exames/analito/${a.analyte.slug}` })),
    ...exams.map((e) => ({ id: `${id}-e-${e.id}`, href: `/exames/${e.id}` })),
  ];
  const typed = query.trim().length > 0;
  const expanded = open && typed;
  const current = options[Math.min(active, options.length - 1)];

  function go(href: string) {
    setOpen(false);
    setQuery("");
    onNavigate?.();
    router.push(href);
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!expanded) return setOpen(true);
      if (options.length === 0) return;
      const step = e.key === "ArrowDown" ? 1 : -1;
      setActive((i) => (Math.min(i, options.length - 1) + step + options.length) % options.length);
    } else if (e.key === "Enter") {
      if (expanded && current) {
        e.preventDefault();
        go(current.href);
      }
    } else if (e.key === "Escape") {
      if (expanded) {
        e.preventDefault();
        setOpen(false);
      } else setQuery("");
    }
  }

  const option = (o: Option, children: React.ReactNode) => (
    <div
      key={o.id}
      id={o.id}
      role="option"
      aria-selected={current?.id === o.id}
      onMouseDown={(e) => e.preventDefault()} // o campo não perde o foco antes do clique
      onClick={() => go(o.href)}
      onMouseEnter={() => setActive(options.indexOf(o))}
      className={`flex min-h-12 cursor-pointer items-center gap-3 rounded-md px-3 py-2 ${current?.id === o.id ? "bg-brand-subtle" : ""}`}
    >
      {children}
    </div>
  );

  return (
    <div className="relative w-full max-w-md">
      <label htmlFor={`${id}-input`} className="sr-only">
        Buscar exame ou resultado
      </label>
      <Icon
        name="search"
        size={18}
        className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-fg-secondary"
      />
      <input
        id={`${id}-input`}
        type="search"
        role="combobox"
        autoComplete="off"
        // Foco automático só no painel de busca do celular, aberto pela própria pessoa.
        autoFocus={autoFocus}
        placeholder="Buscar exame ou resultado"
        aria-expanded={expanded}
        aria-controls={`${id}-list`}
        aria-autocomplete="list"
        aria-activedescendant={expanded && current ? current.id : undefined}
        value={query}
        onFocus={() => {
          void load();
          setOpen(true);
        }}
        onBlur={() => setOpen(false)}
        onChange={(e) => {
          setQuery(e.target.value);
          setActive(0);
          setOpen(true);
        }}
        onKeyDown={onKeyDown}
        className="h-12 w-full rounded-full border border-line bg-surface pr-4 pl-11 text-sm text-fg placeholder:text-fg-muted"
      />
      <div
        hidden={!expanded}
        className="absolute top-full right-0 left-0 z-30 mt-2 max-h-[70vh] overflow-y-auto rounded-2xl border border-line bg-surface p-2 shadow-xl"
      >
        <div id={`${id}-list`} role="listbox" aria-label="Sugestões da busca" className="flex flex-col">
          {analytes.length > 0 && (
            <div role="group" aria-labelledby={`${id}-g-exames`}>
              <div
                id={`${id}-g-exames`}
                role="presentation"
                className="px-3 pt-2 pb-1 text-xs font-semibold tracking-wider text-fg-muted"
              >
                EXAMES
              </div>
              {analytes.map((a, i) =>
                option(
                  options[i],
                  <>
                    <span className="min-w-0 flex-1">
                      <span className="block text-sm font-medium text-fg">{a.analyte.name}</span>
                      <span className="block text-xs text-fg-secondary">
                        {CATEGORIES[a.analyte.category] ?? a.analyte.category} · {lastValue(a)} ·{" "}
                        {formatIsoDay(a.last_collected_at)}
                      </span>
                    </span>
                    {a.last_status && <StatusChip status={a.last_status} />}
                  </>,
                ),
              )}
            </div>
          )}
          {exams.length > 0 && (
            <div role="group" aria-labelledby={`${id}-g-laudos`}>
              <div
                id={`${id}-g-laudos`}
                role="presentation"
                className="px-3 pt-2 pb-1 text-xs font-semibold tracking-wider text-fg-muted"
              >
                LAUDOS
              </div>
              {exams.map((e, i) =>
                option(
                  options[analytes.length + i],
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium text-fg">{e.lab_name ?? "Laboratório não informado"}</span>
                    <span className="block text-xs text-fg-secondary">
                      {e.collected_at ? `Coleta em ${formatIsoDay(e.collected_at)}` : "Sem data da coleta"} · {e.results}{" "}
                      {e.results === 1 ? "resultado" : "resultados"}
                      {e.status === "review" ? " · a revisar" : ""}
                    </span>
                  </span>,
                ),
              )}
            </div>
          )}
        </div>
        <p role="status" className="px-3 py-2 text-xs text-fg-secondary">
          {error
            ? error
            : !data
              ? "Carregando…"
              : options.length === 0
                ? `Nada encontrado para “${query.trim()}” nos seus exames.`
                : `${options.length} ${options.length === 1 ? "sugestão" : "sugestões"} · setas para escolher · Enter para abrir · Esc para fechar`}
        </p>
      </div>
    </div>
  );
}
