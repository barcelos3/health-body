import { HomeGate } from "@/components/auth/home-gate";

export default async function Home({ searchParams }: PageProps<"/">) {
  const { recuperacao } = await searchParams;
  const left = typeof recuperacao === "string" && /^\d{1,2}$/.test(recuperacao) ? Number(recuperacao) : undefined;
  return <HomeGate recoveryLeft={left} />;
}
