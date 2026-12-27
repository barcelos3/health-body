import type { ReactNode } from "react";

import { Icon, type IconName } from "@/components/ui/icon";

/* Moldura das telas de entrada (Penpot: Login, Cadastro, MFA, Verificar e-mail…). No desktop, painel de marca à
   esquerda (640 px) e formulário de 400 px à direita; no celular, só a marca no topo e o formulário. O painel é
   escuro nos dois temas, como no Penpot, e usa as cores primitivas dos tokens. */

const BENEFITS: { icon: IconName; text: string }[] = [
  { icon: "upload-cloud", text: "Envie vários PDFs de uma vez" },
  { icon: "trending-up", text: "Veja a evolução de cada resultado ao longo do tempo" },
  { icon: "sparkles", text: "Insights sempre ligados às evidências" },
];

export function Logo({ onDark = false }: { onDark?: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <span
        className={`grid size-10 place-items-center rounded-md ${
          onDark ? "bg-brand-accent text-[var(--hb-color-ink-950)]" : "bg-brand text-fg-on-brand"
        }`}
      >
        <Icon name="heart-pulse" size={22} />
      </span>
      <span className={`text-xl font-extrabold ${onDark ? "text-[var(--hb-color-white)]" : "text-fg"}`}>
        Health Body
      </span>
    </div>
  );
}

/** Cartão decorativo do painel (exemplo fictício, sem dado de ninguém). */
function ScoreCard() {
  return (
    <div
      aria-hidden="true"
      className="flex w-80 items-center gap-4 rounded-xl border border-[var(--hb-color-ink-700)] bg-[var(--hb-color-ink-900)] px-5 py-5"
    >
      <svg width="56" height="56" viewBox="0 0 56 56" fill="none">
        <circle cx="28" cy="28" r="23" stroke="var(--hb-color-ink-700)" strokeWidth="6" />
        <circle
          cx="28"
          cy="28"
          r="23"
          stroke="var(--hb-color-brand-accent)"
          strokeWidth="6"
          strokeLinecap="round"
          strokeDasharray={`${0.79 * 2 * Math.PI * 23} ${2 * Math.PI * 23}`}
          transform="rotate(-90 28 28)"
        />
      </svg>
      <div className="flex flex-col gap-0.5">
        <span className="text-sm font-bold text-[var(--hb-color-white)]">Pontuação geral · 79</span>
        <span className="text-xs text-[var(--hb-color-green-300)]">Bom · +4 vs. exame anterior</span>
      </div>
    </div>
  );
}

function BrandPanel() {
  return (
    <aside
      aria-label="Sobre o Health Body"
      className="hidden w-[640px] shrink-0 flex-col justify-between bg-[linear-gradient(160deg,var(--hb-color-teal-900),var(--hb-color-ink-950))] p-14 lg:flex"
    >
      <Logo onDark />
      <div className="flex max-w-[528px] flex-col gap-7">
        <p className="text-4xl leading-[1.15] font-extrabold tracking-tight text-[var(--hb-color-white)]">
          Entenda seus exames.
          <br />
          Acompanhe sua evolução.
        </p>
        <p className="max-w-[480px] text-md leading-relaxed text-[var(--hb-color-ink-300)]">
          Envie seus PDFs de laboratório e veja valores, tendências por data e insights claros em um só lugar.
        </p>
        <ul className="flex flex-col gap-7">
          {BENEFITS.map((b) => (
            <li key={b.text} className="flex items-center gap-3.5 text-md font-medium text-[var(--hb-color-white)]">
              <span className="grid size-10 place-items-center rounded-md bg-[var(--hb-color-teal-800)] text-[var(--hb-color-white)]">
                <Icon name={b.icon} size={20} />
              </span>
              {b.text}
            </li>
          ))}
        </ul>
        <ScoreCard />
      </div>
      <p className="flex items-center gap-2 text-sm text-[var(--hb-color-ink-300)]">
        <Icon name="shield-check" className="text-brand-accent" />
        Seus dados são criptografados e visíveis só para você.
      </p>
    </aside>
  );
}

export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-dvh bg-surface">
      <BrandPanel />
      <main id="conteudo" className="flex flex-1 flex-col px-5 pt-12 pb-8 lg:items-center lg:justify-center lg:px-10 lg:py-12">
        <div className="mb-8 lg:hidden">
          <Logo />
        </div>
        <div className="flex w-full max-w-[400px] flex-col gap-5">{children}</div>
      </main>
    </div>
  );
}

/** Título e subtítulo de cada tela (32 px extrabold, 14 px secundário). Recebe o foco ao trocar de etapa. */
export function AuthHeading({ title, children, icon }: { title: string; children?: ReactNode; icon?: IconName }) {
  return (
    <div className="flex flex-col gap-2">
      {icon && (
        <span className="mb-2 grid size-14 place-items-center rounded-xl bg-brand-subtle text-brand">
          <Icon name={icon} size={28} />
        </span>
      )}
      <h1 tabIndex={-1} className="text-3xl font-extrabold text-fg outline-none">
        {title}
      </h1>
      {children && <div className="text-sm leading-relaxed text-fg-secondary">{children}</div>}
    </div>
  );
}
