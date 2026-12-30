import type { Metadata } from "next";

import { SummaryPage } from "@/components/home/summary-page";

export const metadata: Metadata = { title: "Resumo · Health Body" };

export default async function Home({ searchParams }: PageProps<"/">) {
  const { recuperacao } = await searchParams;
  const left = typeof recuperacao === "string" && /^\d{1,2}$/.test(recuperacao) ? Number(recuperacao) : undefined;
  return <SummaryPage recoveryLeft={left} />;
}
