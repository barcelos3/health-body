import type { Metadata } from "next";

import { MfaInvite } from "@/components/auth/mfa-invite";

export const metadata: Metadata = { title: "Proteja sua conta · Health Body" };

export default function Page() {
  return <MfaInvite />;
}
