import Link from "next/link";

import { StatusChip } from "@/components/status-chip/status-chip";
import { Icon } from "@/components/ui/icon";
import type { Insight, InsightEvidence } from "@/lib/api/analysis";
import { formatMonthYear } from "@/lib/format";
import type { ChipStatus } from "@/lib/status";

/* Cartão de um insight (Penpot: Insights / Desktop e Mobile). O selo é a severidade, nas cores do estado
   correspondente; "Em que se baseia" lista as evidências com valor e mês, e o link leva à página do analito. O texto é
   da IA, já conferido pelos guardrails (D9); tudo em volta é texto fixo da tela. */

export const SEVERITY: Record<Insight["severity"], { chip: ChipStatus; label: string }> = {
  info: { chip: "normal", label: "Informativo" },
  attention: { chip: "attention", label: "Atenção" },
  important: { chip: "abnormal", label: "Importante" },
};

function evidenceLine(e: InsightEvidence): string {
  const nf = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: e.analyte.decimals });
  const value = `${e.value_qualifier ? `${e.value_qualifier} ` : ""}${nf.format(Number(e.value))}`;
  return `${e.analyte.name} · ${value} ${e.analyte.canonical_unit} · ${formatMonthYear(e.collected_at)}`;
}

/** Nome no meio da frase: "Leucócitos" vira "leucócitos"; siglas ficam ("LDL colesterol", "TSH"). */
export function inSentence(name: string): string {
  const second = name.charAt(1);
  return second && second === second.toLowerCase() && second !== second.toUpperCase()
    ? name.charAt(0).toLowerCase() + name.slice(1)
    : name;
}

type Props = {
  insight: Insight;
  /** Sem o link "Ver ..." (na própria página do analito). */
  hideLink?: boolean;
  /** Nível do título, para a ordem dos cabeçalhos da página. */
  headingLevel?: 2 | 3;
};

export function InsightCard({ insight, hideLink = false, headingLevel = 2 }: Props) {
  const severity = SEVERITY[insight.severity];
  const Heading = headingLevel === 2 ? "h2" : "h3";
  const id = `insight-${insight.id}`;
  return (
    <article aria-labelledby={id} className="flex min-w-0 flex-col gap-3 rounded-2xl border border-line bg-surface p-5 lg:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <StatusChip status={severity.chip} label={severity.label} />
        {!hideLink && insight.analyte && (
          <Link
            href={`/exames/analito/${insight.analyte.slug}`}
            className="inline-flex min-h-touch items-center gap-1 text-xs font-semibold text-brand underline-offset-2 hover:underline"
          >
            Ver {inSentence(insight.analyte.name)}
            <Icon name="chevron-right" size={14} />
          </Link>
        )}
      </div>
      <Heading id={id} className="text-lg font-semibold text-fg">
        {insight.title}
      </Heading>
      <p className="text-md text-fg">{insight.body}</p>
      {insight.stale && (
        <p className="rounded-lg bg-subtle px-3 py-2 text-xs text-fg-secondary">
          Escrito com uma versão anterior das regras. Ele é refeito na próxima atualização.
        </p>
      )}
      <div>
        <p className="text-xs font-semibold tracking-wider text-fg-secondary">EM QUE SE BASEIA</p>
        <ul className="mt-2 flex flex-col gap-1.5 text-sm text-fg-secondary">
          {insight.evidence.map((e) => (
            <li key={e.observation_id} className="flex gap-2">
              <span aria-hidden="true">•</span>
              <Link href={`/exames/${e.exam_id}`} className="underline-offset-2 hover:text-fg hover:underline">
                {evidenceLine(e)}
              </Link>
            </li>
          ))}
        </ul>
      </div>
      {insight.questions_for_doctor.length > 0 && (
        <div>
          <p className="text-xs font-semibold tracking-wider text-fg-secondary">PARA CONVERSAR COM SEU MÉDICO</p>
          <ul className="mt-2 flex flex-col gap-1.5 text-sm text-fg-secondary">
            {insight.questions_for_doctor.map((q) => (
              <li key={q} className="flex gap-2">
                <span aria-hidden="true">•</span>
                {q}
              </li>
            ))}
          </ul>
        </div>
      )}
    </article>
  );
}
