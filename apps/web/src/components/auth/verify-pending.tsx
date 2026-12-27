"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { AuthHeading } from "@/components/auth/auth-shell";
import { useCountdown } from "@/components/auth/hooks";
import { Alert, Button } from "@/components/ui/controls";
import { resendVerification } from "@/lib/api/auth";
import { formatWait, genericMessage } from "@/lib/api/problems";

const RESEND_COOLDOWN = 60;

/** "Confirme seu e-mail" (Penpot: Verificar e-mail), depois do cadastro. Reenviar tem espera de 1 minuto. */
export function VerifyPending({ email }: { email: string }) {
  const [wait, startWait] = useCountdown(RESEND_COOLDOWN);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const heading = useRef<HTMLDivElement>(null);

  useEffect(() => {
    heading.current?.querySelector("h1")?.focus(); // a etapa mudou: o leitor de tela anuncia o título novo
  }, []);

  async function resend() {
    setBusy(true);
    const result = await resendVerification(email);
    setBusy(false);
    if (result.ok) {
      setStatus({ tone: "success", text: "Enviamos um novo link. O anterior deixou de valer." });
      startWait(RESEND_COOLDOWN);
    } else {
      setStatus({ tone: "error", text: genericMessage(result.problem) });
      if (result.problem.retryAfter) startWait(result.problem.retryAfter);
    }
  }

  return (
    <div className="flex flex-col gap-5">
      <div ref={heading}>
        <AuthHeading title="Confirme seu e-mail" icon="mail-check">
          <p>
            Enviamos um link para <strong className="font-semibold text-fg">{email}</strong>. Abra a mensagem e toque em
            “Confirmar e-mail”. O link vale por 24 horas e só pode ser usado uma vez.
          </p>
        </AuthHeading>
      </div>
      <p className="text-sm text-fg-secondary">
        Não chegou? Olhe a caixa de spam. Se o endereço estiver errado, volte e crie a conta de novo.
      </p>
      {status && <Alert tone={status.tone}>{status.text}</Alert>}
      <Button variant="secondary" onClick={resend} loading={busy} disabled={wait > 0}>
        Reenviar e-mail
      </Button>
      {wait > 0 && (
        <p className="-mt-2 text-center text-xs text-fg-muted" aria-live="polite">
          Você poderá pedir outro em {formatWait(wait)}
        </p>
      )}
      <Link href="/entrar" className="self-center text-sm font-semibold text-brand underline-offset-4 hover:underline">
        Voltar ao login
      </Link>
    </div>
  );
}
