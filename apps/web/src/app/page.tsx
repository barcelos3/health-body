import { StatusChip } from "@/components/status-chip/status-chip";
import type { ResultStatus } from "@/lib/status";

const EXAMPLES: ResultStatus[] = ["normal", "attention", "abnormal", "critical"];

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center gap-6 px-6 py-16">
      <p className="text-sm font-semibold text-brand">Health Body · Fase 0</p>
      <h1 className="text-4xl font-extrabold tracking-tight text-fg">Esqueleto do app web</h1>
      <p className="text-md text-fg-secondary">
        Next.js com os tokens do design system exportados do Penpot. As telas entram a partir da Fase 1.
      </p>
      <ul className="flex flex-wrap gap-2" aria-label="Estados de resultado">
        {EXAMPLES.map((s) => (
          <li key={s}>
            <StatusChip status={s} />
          </li>
        ))}
      </ul>
      <p className="text-xs text-fg-muted">Informativo, não substitui avaliação médica.</p>
    </main>
  );
}
