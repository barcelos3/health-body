import type { Metadata } from "next";

import { ReviewPage } from "@/components/exams/review-page";

export const metadata: Metadata = { title: "Revisar valores · Health Body" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ReviewPage id={id} />;
}
