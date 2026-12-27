"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import consent from "@/content/consent.json";
import { Icon } from "@/components/ui/icon";

/* Textos de consentimento vindos do catálogo (`catalog/consent`, exportados por `make contracts`). O cadastro envia a
   versão do texto que mostra aqui, então o que a pessoa leu é o que fica registrado. */

export type ConsentKind = keyof typeof consent;

export function consentVersion(kind: ConsentKind): string {
  return consent[kind].version;
}

/** Negrito com `**texto**`; o resto é texto puro (nada vira HTML). */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <strong key={i}>{part.slice(2, -2)}</strong> : part,
  );
}

/** Interpreta o subconjunto de Markdown dos textos do catálogo: título, citação, listas e parágrafos. */
export function renderConsentMarkdown(markdown: string): ReactNode[] {
  const blocks = markdown.trim().split(/\n\s*\n/);
  return blocks.map((block, i) => {
    const lines = block.split("\n");
    if (block.startsWith("# ")) return null; // o título vai no cabeçalho do diálogo
    if (block.startsWith("> ")) {
      return (
        <p key={i} className="rounded-md bg-attention-bg px-3 py-2 text-xs font-medium text-attention-fg">
          {inline(lines.map((l) => l.replace(/^>\s?/, "")).join(" "))}
        </p>
      );
    }
    if (lines.every((l) => /^- /.test(l))) {
      return (
        <ul key={i} className="ml-5 list-disc space-y-1">
          {lines.map((l, j) => (
            <li key={j}>{inline(l.slice(2))}</li>
          ))}
        </ul>
      );
    }
    if (lines.every((l) => /^\d+\. /.test(l))) {
      return (
        <ol key={i} className="ml-5 list-decimal space-y-1">
          {lines.map((l, j) => (
            <li key={j}>{inline(l.replace(/^\d+\.\s/, ""))}</li>
          ))}
        </ol>
      );
    }
    return <p key={i}>{inline(lines.join(" "))}</p>;
  });
}

export function consentTitle(kind: ConsentKind): string {
  const line = consent[kind].markdown.split("\n").find((l) => l.startsWith("# "));
  return line ? line.slice(2).trim() : kind;
}

/**
 * Link que abre o texto completo num diálogo nativo (foco preso, Esc fecha, foco volta ao link). O diálogo vai para
 * o fim do `body` (portal): dentro do `<label>` de um checkbox, qualquer clique nele marcaria a caixa.
 */
export function ConsentLink({ kind, children }: { kind: ConsentKind; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [mounted, setMounted] = useState(false);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- o portal só existe no navegador
  useEffect(() => setMounted(true), []);
  const titleId = `consent-${kind}-title`;
  return (
    <>
      <button
        type="button"
        onClick={(e) => {
          e.preventDefault(); // não marca o checkbox do rótulo
          dialog.current?.showModal();
        }}
        className="font-semibold text-brand underline underline-offset-2 hover:text-brand-hover"
      >
        {children}
      </button>
      {mounted &&
        createPortal(
          <dialog
            ref={dialog}
            aria-labelledby={titleId}
            className="m-auto w-[min(560px,calc(100vw-2rem))] rounded-xl bg-surface p-0 text-fg shadow-xl backdrop:bg-[var(--hb-color-ink-950)]/60"
          >
            <div className="flex items-start justify-between gap-4 border-b border-line px-6 py-4">
              <h2 id={titleId} className="text-lg font-bold">
                {consentTitle(kind)}
              </h2>
              <button
                type="button"
                onClick={() => dialog.current?.close()}
                aria-label="Fechar"
                className="grid size-touch place-items-center rounded-sm text-fg-muted hover:text-fg"
              >
                <Icon name="circle-x" />
              </button>
            </div>
            <div className="flex max-h-[60dvh] flex-col gap-3 overflow-y-auto px-6 py-5 text-sm leading-relaxed text-fg-secondary">
              {renderConsentMarkdown(consent[kind].markdown)}
              <p className="text-xs text-fg-muted">Versão {consent[kind].version}</p>
            </div>
          </dialog>,
          document.body,
        )}
    </>
  );
}
