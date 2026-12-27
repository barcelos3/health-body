import type { Metadata } from "next";

import { ForgotPasswordFlow } from "@/components/auth/email-link-flows";

export const metadata: Metadata = { title: "Esqueci a senha · Health Body" };

export default function Page() {
  return <ForgotPasswordFlow />;
}
