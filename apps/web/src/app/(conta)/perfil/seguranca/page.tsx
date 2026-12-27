import type { Metadata } from "next";

import { SecurityPage } from "@/components/account/security-page";

export const metadata: Metadata = { title: "Segurança · Health Body" };

export default function Page() {
  return <SecurityPage />;
}
