import type { Metadata } from "next";

import { PrivacyPage } from "@/components/account/privacy-page";

export const metadata: Metadata = { title: "Privacidade · Health Body" };

export default function Page() {
  return <PrivacyPage />;
}
