import type { Metadata } from "next";

import { NewPasswordFlow } from "@/components/auth/email-link-flows";

export const metadata: Metadata = { title: "Nova senha · Health Body" };

export default function Page() {
  return <NewPasswordFlow />;
}
