import type { Metadata } from "next";

import { ExamsPage } from "@/components/exams/exams-page";
import { filtersQuery, parseFilters } from "@/lib/exams/filters";

export const metadata: Metadata = { title: "Exames · Health Body" };

export default async function Page({ searchParams }: PageProps<"/exames">) {
  const filters = parseFilters(await searchParams);
  // A chave remonta a tela quando a URL muda por fora (voltar do navegador).
  return <ExamsPage key={filtersQuery(filters)} initial={filters} />;
}
