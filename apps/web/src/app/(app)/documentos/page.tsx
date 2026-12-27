import type { Metadata } from "next";

import { DocumentsPage } from "@/components/documents/documents-page";

export const metadata: Metadata = { title: "Documentos · Health Body" };

export default function Page() {
  return <DocumentsPage />;
}
