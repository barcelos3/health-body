import type { Metadata } from "next";
import Link from "next/link";

import { AuthHeading } from "@/components/auth/auth-shell";

export const metadata: Metadata = { title: "Conta excluída · Health Body" };

/** Depois de excluir a conta (Fase 6, D2). Pública: a sessão já não existe. Penpot: Conta excluída. */
export default function Page() {
  return (
    <div className="flex flex-col gap-5">
      <AuthHeading title="Sua conta foi excluída" icon="circle-check">
        Apagamos seus exames, resultados, insights e documentos. Enviamos um e-mail confirmando. Cópias de segurança somem em até
        30 dias.
      </AuthHeading>
      <Link
        href="/entrar"
        className="inline-flex h-13 w-full items-center justify-center rounded-md bg-brand text-md font-semibold text-fg-on-brand hover:bg-brand-hover"
      >
        Ir para a página inicial
      </Link>
    </div>
  );
}
