"use client";

import { useEffect, useRef } from "react";

import { ConsentLink, consentVersion } from "@/components/consent/consent-text";
import { Button } from "@/components/ui/controls";
import { Icon, type IconName } from "@/components/ui/icon";

/* Penpot: Insights / Consentimento (Desktop e Mobile). Pedido ao ligar os insights, em Privacidade e (Fase 4, PR 12)
   na tela Insights. O resumo não substitui o termo: o link abre o texto completo da versão que é registrada ao ligar. */

const POINTS: { icon: IconName; text: string }[] = [
  {
    icon: "lock",
    text: "Para escrever, a IA recebe só um resumo dos seus resultados: exame, valor, faixa, estado e tendência, com datas em mês e ano e a idade em décadas. Nada de nome, documentos, laboratório ou PDF.",
  },
  {
    icon: "info",
    text: "O resumo é processado em servidores da Microsoft nos Estados Unidos, que podem guardá-lo por até 30 dias só para detectar abuso, sem usar para treinar modelos.",
  },
  {
    icon: "sparkles",
    text: "A IA não decide nada: o estado de cada resultado vem de regras, e todo número e data que ela citar é conferido. Os textos não são diagnóstico.",
  },
  {
    icon: "shield-check",
    text: "Você pode desligar quando quiser em Privacidade. Ao desligar, os insights já escritos são apagados.",
  },
];

type Props = {
  open: boolean;
  busy: boolean;
  error: string | null;
  onCancel: () => void;
  onAccept: () => void;
};

export function InsightsConsentDialog({ open, busy, error, onCancel, onAccept }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (open && !ref.current?.open) ref.current?.showModal();
    if (!open && ref.current?.open) ref.current.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      aria-labelledby="insights-titulo"
      aria-describedby="insights-pontos"
      onCancel={(e) => {
        e.preventDefault();
        onCancel();
      }}
      className="m-auto w-[min(520px,calc(100vw-2rem))] rounded-2xl bg-surface p-6 text-fg shadow-xl backdrop:bg-[var(--hb-color-ink-950)]/60 lg:p-7"
    >
      {open && (
        <div className="flex flex-col gap-4">
          <span className="grid size-16 place-items-center rounded-full bg-brand-subtle text-brand">
            <Icon name="sparkles" size={26} />
          </span>
          <h2 id="insights-titulo" className="text-xl font-bold">
            Ligar os insights da IA?
          </h2>
          <ul id="insights-pontos" className="flex flex-col gap-3 text-sm text-fg-secondary">
            {POINTS.map((p) => (
              <li key={p.text} className="flex gap-3">
                <Icon name={p.icon} size={16} className="mt-0.5 text-fg" />
                {p.text}
              </li>
            ))}
            <li className="flex gap-3">
              <Icon name="file-text" size={16} className="mt-0.5 text-brand" />
              <ConsentLink kind="ai_insights">
                Ler o termo completo dos insights (versão {consentVersion("ai_insights")})
              </ConsentLink>
            </li>
          </ul>
          {error && (
            <p role="alert" className="rounded-md bg-critical-bg px-3 py-2 text-sm text-critical-fg">
              {error}
            </p>
          )}
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button variant="outline" onClick={onCancel} disabled={busy}>
              Agora não
            </Button>
            <Button variant="solid" onClick={onAccept} loading={busy}>
              Ligar insights
            </Button>
          </div>
        </div>
      )}
    </dialog>
  );
}
