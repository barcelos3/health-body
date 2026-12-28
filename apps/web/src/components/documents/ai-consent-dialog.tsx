"use client";

import { useEffect, useRef } from "react";

import { ConsentLink, consentVersion } from "@/components/consent/consent-text";
import { Button } from "@/components/ui/controls";
import { Icon, type IconName } from "@/components/ui/icon";

/* Penpot: Documentos / Consentimento de IA. Pedido no envio (quando um PDF fica guardado sem leitura) e no documento
   parado ("Ligar leitura"). O resumo aqui não substitui o termo: o link abre o texto completo da versão que é
   registrada ao ligar. */

const POINTS: { icon: IconName; text: string }[] = [
  {
    icon: "lock",
    text: "Antes de ir para a IA, o texto do laudo perde seu nome, CPF, contatos e endereço. O PDF original nunca sai daqui.",
  },
  {
    icon: "info",
    text: "A leitura acontece em servidores da Microsoft nos Estados Unidos, que podem guardar o pedido por até 30 dias só para detectar abuso.",
  },
  {
    icon: "sparkles",
    text: "A IA só transcreve os resultados. O que está fora da faixa é decidido por regras revisadas.",
  },
  {
    icon: "shield-check",
    text: "Você pode desligar quando quiser em Privacidade. Os resultados já lidos continuam com você.",
  },
];

type Props = {
  open: boolean;
  busy: boolean;
  error: string | null;
  onCancel: () => void;
  onAccept: () => void;
};

export function AiConsentDialog({ open, busy, error, onCancel, onAccept }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (open && !ref.current?.open) ref.current?.showModal();
    if (!open && ref.current?.open) ref.current.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      aria-labelledby="ia-titulo"
      aria-describedby="ia-pontos"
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
          <h2 id="ia-titulo" className="text-xl font-bold">
            Ligar a leitura automática dos exames?
          </h2>
          <ul id="ia-pontos" className="flex flex-col gap-3 text-sm text-fg-secondary">
            {POINTS.map((p) => (
              <li key={p.text} className="flex gap-3">
                <Icon name={p.icon} size={16} className="mt-0.5 text-fg" />
                {p.text}
              </li>
            ))}
            <li className="flex gap-3">
              <Icon name="file-text" size={16} className="mt-0.5 text-brand" />
              <ConsentLink kind="ai_processing">
                Ler o termo completo da leitura automática (versão {consentVersion("ai_processing")})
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
              Ligar leitura automática
            </Button>
          </div>
        </div>
      )}
    </dialog>
  );
}
