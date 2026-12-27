import type { Metadata } from "next";

import { MfaSetup } from "@/components/account/mfa-setup";

export const metadata: Metadata = { title: "Verificação em duas etapas · Health Body" };

export default async function Page({ searchParams }: PageProps<"/verificacao-em-duas-etapas">) {
  const { modo } = await searchParams;
  return <MfaSetup mode={modo === "novos-codigos" ? "regenerate" : "activate"} />;
}
