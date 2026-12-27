import type { Metadata } from "next";
import { Plus_Jakarta_Sans } from "next/font/google";
import { connection } from "next/server";

import "./globals.css";

const jakarta = Plus_Jakarta_Sans({
  variable: "--font-plus-jakarta",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Health Body",
  description: "Acompanhe seus exames laboratoriais. Informativo, não substitui avaliação médica.",
};

// A CSP usa um nonce novo a cada requisição (src/proxy.ts), então toda página é renderizada na hora:
// uma casca pré-renderizada no build teria scripts sem nonce e o navegador os bloquearia.
export const instant = false;

export default async function RootLayout({ children }: LayoutProps<"/">) {
  await connection(); // renderização por requisição: o Next aplica o nonce da CSP aos scripts
  return (
    <html lang="pt-BR" className={`${jakarta.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col font-sans">{children}</body>
    </html>
  );
}
