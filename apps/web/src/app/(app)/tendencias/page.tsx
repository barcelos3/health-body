import type { Metadata } from "next";

import { TrendsPage } from "@/components/trends/trends-page";

export const metadata: Metadata = { title: "Tendências · Health Body" };

export default function Page() {
  return <TrendsPage />;
}
