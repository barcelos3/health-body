"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Logo } from "@/components/auth/auth-shell";
import { Alert, Button } from "@/components/ui/controls";
import { getMe, type Me } from "@/lib/api/auth";
import { isAuthenticated, logout, refreshSession } from "@/lib/api/session";

/**
 * Página inicial autenticada, provisória até o Resumo (Fase 3). Ao abrir, recupera a sessão pelo cookie de refresh;
 * sem sessão, vai para o login.
 */
export function HomeGate({ recoveryLeft }: { recoveryLeft?: number }) {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    let active = true;
    (async () => {
      if (!isAuthenticated() && !(await refreshSession())) return router.replace("/entrar");
      const result = await getMe();
      if (!active) return;
      if (result.ok) setMe(result.data);
      else router.replace("/entrar?aviso=sessao-expirada");
    })();
    return () => {
      active = false;
    };
  }, [router]);

  async function exit() {
    setLeaving(true);
    await logout().catch(() => undefined);
    router.replace("/entrar?aviso=saiu");
  }

  if (!me) {
    return (
      <main id="conteudo" className="grid min-h-dvh place-items-center bg-canvas">
        <p role="status" className="text-sm text-fg-secondary">
          Carregando…
        </p>
      </main>
    );
  }

  return (
    <main id="conteudo" className="mx-auto flex min-h-dvh w-full max-w-3xl flex-col gap-6 px-6 py-12">
      <Logo />
      <h1 className="text-4xl font-extrabold tracking-tight text-fg">Olá, {me.display_name ?? "boas-vindas"}</h1>
      {typeof recoveryLeft === "number" && (
        <Alert tone="info">
          Você entrou com um código de recuperação. Restam {recoveryLeft} {recoveryLeft === 1 ? "código" : "códigos"}. Gere
          códigos novos em <Link href="/perfil/seguranca" className="font-semibold underline">Segurança</Link> assim que puder.
        </Alert>
      )}
      <p className="text-md text-fg-secondary">
        Sua conta está pronta. O envio de exames e o painel chegam nas próximas etapas.
      </p>
      <div className="flex gap-3">
        <Link
          href="/perfil"
          className="inline-flex h-11 items-center rounded-md bg-brand px-4 text-sm font-semibold text-fg-on-brand hover:bg-brand-hover"
        >
          Meu perfil
        </Link>
        <Button variant="outline" onClick={exit} loading={leaving}>
          Sair
        </Button>
      </div>
      <p className="text-xs text-fg-muted">Informativo, não substitui avaliação médica.</p>
    </main>
  );
}
