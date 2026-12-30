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
      <body className="min-h-full flex flex-col font-sans">
        {/* Pular o menu e a busca (WCAG 2.4.1): o primeiro Tab mostra o link; as duas molduras têm `main#conteudo`. */}
        <a
          href="#conteudo"
          className="sr-only z-50 rounded-md bg-surface px-4 py-3 text-sm font-semibold text-brand shadow-lg focus:not-sr-only focus:fixed focus:top-3 focus:left-3 print:hidden"
        >
          Pular para o conteúdo
        </a>
        {children}
      </body>
    </html>
  );
}
