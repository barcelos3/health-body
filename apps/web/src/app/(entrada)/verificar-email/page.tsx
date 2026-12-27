import type { Metadata } from "next";

import { VerifyEmailFlow } from "@/components/auth/email-link-flows";

export const metadata: Metadata = { title: "Confirmar e-mail · Health Body" };

export default function Page() {
  return <VerifyEmailFlow />;
}
