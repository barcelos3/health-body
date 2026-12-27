"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { AuthHeading } from "@/components/auth/auth-shell";
import { getMe } from "@/lib/api/auth";
import { isAuthenticated, refreshSession } from "@/lib/api/session";

// Mesmo visual de Button primary e secondary das telas de entrada; são links porque só navegam.
const base = "inline-flex h-13 w-full items-center justify-center rounded-md px-5 text-md font-semibold transition-colors";
const primary = `${base} bg-brand text-fg-on-brand hover:bg-brand-hover`;
const secondary = `${base} border border-line-strong bg-surface text-fg hover:bg-subtle`;

/**
 * Convite para ativar o MFA depois do login de quem ainda não tem (Penpot: MFA convite). Decisão D1 do ASVS: o MFA
 * vira obrigatório antes do lançamento; até lá, cada login sem MFA passa por aqui e "Agora não" segue em frente.
 */
export function MfaInvite() {
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const heading = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let active = true;
    (async () => {
      if (!isAuthenticated() && !(await refreshSession())) return router.replace("/entrar");
      const me = await getMe();
      if (!active) return;
      if (!me.ok) return router.replace("/entrar?aviso=sessao-expirada");
      if (me.data.mfa_enabled) return router.replace("/");
      setReady(true);
    })();
    return () => {
      active = false;
    };
  }, [router]);

  useEffect(() => {
    if (ready) heading.current?.querySelector("h1")?.focus();
  }, [ready]);

  if (!ready) {
    return (
      <p role="status" className="text-sm text-fg-secondary">
        Carregando…
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <div ref={heading}>
        <AuthHeading title="Proteja sua conta" icon="shield-check">
          Ative a verificação em duas etapas: além da senha, você digita um código do app autenticador do celular ao
          entrar. Leva cerca de 2 minutos.
        </AuthHeading>
      </div>
      <Link href="/verificacao-em-duas-etapas?origem=convite" className={primary}>
        Ativar agora
      </Link>
      <Link href="/" className={secondary}>
        Agora não
      </Link>
      <p className="text-sm text-fg-secondary">Você pode ativar depois em Perfil › Segurança.</p>
    </div>
  );
}
