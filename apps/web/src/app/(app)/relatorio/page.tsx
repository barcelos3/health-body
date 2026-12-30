import type { Metadata } from "next";

import { ReportPage } from "@/components/report/report-page";

export const metadata: Metadata = { title: "Relatório para a consulta · Health Body" };

export default function Page() {
  return <ReportPage />;
}
