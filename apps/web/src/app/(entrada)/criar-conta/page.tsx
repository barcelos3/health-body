import type { Metadata } from "next";

import { RegisterFlow } from "@/components/auth/register-flow";

export const metadata: Metadata = { title: "Criar conta · Health Body" };

export default function CriarContaPage() {
  return <RegisterFlow />;
}
