"use client";

import { forwardRef } from "react";

import { Icon } from "@/components/ui/icon";

export type SummaryItem = { id: string; message: string };

/** Resumo dos erros do formulário, com link para cada campo. Recebe o foco depois de um envio com erro. */
export const ErrorSummary = forwardRef<HTMLDivElement, { items: SummaryItem[] }>(function ErrorSummary({ items }, ref) {
  if (items.length === 0) return null;
  return (
    <div
      ref={ref}
      role="alert"
      tabIndex={-1}
      aria-labelledby="error-summary-title"
      className="rounded-md bg-critical-bg px-3.5 py-3 text-sm text-critical-fg outline-none"
    >
      <p id="error-summary-title" className="flex items-center gap-2 font-semibold">
        <Icon name="octagon-alert" />
        {items.length === 1 ? "Corrija 1 campo para continuar:" : `Corrija ${items.length} campos para continuar:`}
      </p>
      <ul className="mt-1.5 ml-7 list-disc space-y-0.5">
        {items.map((item) => (
          <li key={item.id}>
            <a href={`#${item.id}`} className="underline underline-offset-2">
              {item.message}
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
});
