import type { Metadata } from "next";

import { LoginFlow } from "@/components/auth/login-flow";

export const metadata: Metadata = { title: "Entrar · Health Body" };

const NOTICES: Record<string, string> = {
  "senha-alterada": "Senha alterada. Você saiu de todos os dispositivos; entre com a senha nova.",
  "sessao-expirada": "Sua sessão expirou. Entre de novo.",
  saiu: "Você saiu da conta.",
};

export default async function EntrarPage({ searchParams }: PageProps<"/entrar">) {
  const { aviso } = await searchParams;
  return <LoginFlow notice={typeof aviso === "string" ? NOTICES[aviso] : undefined} />;
}
