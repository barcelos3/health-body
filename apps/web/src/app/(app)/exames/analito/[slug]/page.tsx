import type { Metadata } from "next";

import { AnalytePage } from "@/components/analysis/analyte-page";

export const metadata: Metadata = { title: "Exame · Health Body" };

export default async function Page({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  return <AnalytePage slug={slug} />;
}
