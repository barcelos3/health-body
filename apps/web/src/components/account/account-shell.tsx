"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

import { Logo } from "@/components/auth/auth-shell";
import { SearchBox } from "@/components/search/search-box";
import { Icon, type IconName } from "@/components/ui/icon";
import { getMe, type Me } from "@/lib/api/auth";
import { isAuthenticated, logout, onSessionChange, refreshSession } from "@/lib/api/session";

/* Moldura das telas autenticadas (Penpot: Perfil de saúde, Segurança, Privacidade, Documentos). Desktop: barra lateral
   de 264 px e conteúdo; celular: topo com voltar e o título. Sem sessão, vai para o login. `AccountShell` é a moldura do
   Perfil (com as abas); `AppShell` serve às outras telas. */

type AccountContext = { me: Me; reload: () => Promise<void> };
const Ctx = createContext<AccountContext | null>(null);

export function useAccount(): AccountContext {
  const value = useContext(Ctx);
  if (!value) throw new Error("useAccount fora de AccountShell");
  return value;
}

const MENU: { icon: IconName; label: string; href?: string }[] = [
  { icon: "layout-grid", label: "Resumo", href: "/" },
  { icon: "flask-conical", label: "Exames", href: "/exames" },
  { icon: "file-text", label: "Documentos", href: "/documentos" },
  { icon: "trending-up", label: "Tendências", href: "/tendencias" },
  { icon: "sparkles", label: "Insights", href: "/insights" },
];

export const TABS = [
  { href: "/perfil", label: "Perfil de saúde", short: "Saúde" },
  { href: "/perfil/seguranca", label: "Segurança", short: "Segurança" },
  { href: "/perfil/privacidade", label: "Privacidade", short: "Privacidade" },
] as const;

export function initials(name: string | null | undefined, email: string): string {
  const parts = (name ?? "").trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return email.slice(0, 2).toUpperCase();
}

/** Telas de primeiro nível no celular (abas): nelas não há "voltar". */
const TOP_LEVEL = ["/", "/exames", "/tendencias", "/documentos"];

/** Para onde o "voltar" do celular leva: a aba de que a tela faz parte (`/exames/123` → `/exames`), senão o Resumo. */
export function backHref(pathname: string): string | null {
  if (TOP_LEVEL.includes(pathname)) return null;
  const first = `/${pathname.split("/")[1] ?? ""}`;
  return TOP_LEVEL.includes(first) && first !== "/" ? first : "/";
}

/* Barra de abas do celular (Penpot: Barra de abas, D2 do plano da Fase 5): Resumo, Exames, Tendências e Documentos, com
   o botão central "Enviar exames", que é uma ação (leva a Documentos para escolher os arquivos), não uma aba. Fixa no
   rodapé, alvos de 48 px e a área segura do iPhone. Insights se abre pelo Resumo e pelo exame; o Perfil, pelo avatar. */
const TAB_ITEMS: { icon: IconName; label: string; href?: string }[] = [
  { icon: "layout-grid", label: "Resumo", href: "/" },
  { icon: "flask-conical", label: "Exames", href: "/exames" },
  { icon: "trending-up", label: "Tendências", href: "/tendencias" },
  { icon: "file-text", label: "Documentos", href: "/documentos" },
];

function MobileTabs() {
  const pathname = usePathname();
  const tab = (t: (typeof TAB_ITEMS)[number]) =>
    t.href ? (
      <Link
        key={t.label}
        href={t.href}
        aria-current={active(pathname, t.href) ? "page" : undefined}
        className={`flex min-h-12 flex-1 flex-col items-center justify-center gap-1 text-[11px] ${
          active(pathname, t.href) ? "font-semibold text-brand" : "text-fg-secondary"
        }`}
      >
        <Icon name={t.icon} size={20} />
        {t.label}
      </Link>
    ) : (
      <span
        key={t.label}
        aria-disabled="true"
        className="flex min-h-12 flex-1 flex-col items-center justify-center gap-1 text-[11px] text-fg-muted"
      >
        <Icon name={t.icon} size={20} />
        {t.label}
        <span className="sr-only">(em breve)</span>
      </span>
    );
  return (
    <nav
      aria-label="Abas"
      className="fixed inset-x-0 bottom-0 z-40 border-t border-line bg-surface pb-[env(safe-area-inset-bottom)] lg:hidden print:hidden"
    >
      <div className="mx-auto flex max-w-lg items-end px-2 pt-1.5 pb-1.5">
        {TAB_ITEMS.slice(0, 2).map(tab)}
        <div className="flex flex-1 justify-center">
          <Link
            href="/documentos"
            aria-label="Enviar exames"
            className="-mt-6 grid size-14 place-items-center rounded-full bg-brand text-fg-on-brand shadow-lg"
          >
            <Icon name="upload-cloud" size={24} />
          </Link>
        </div>
        {TAB_ITEMS.slice(2).map(tab)}
      </div>
    </nav>
  );
}

/** Item do menu ativo também nas páginas de dentro (`/exames/123` ativa Exames). */
function active(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

function Sidebar({ onExit }: { onExit: () => void }) {
  const pathname = usePathname();
  const inProfile = pathname.startsWith("/perfil");
  return (
    <aside className="sticky top-0 hidden h-dvh w-66 shrink-0 flex-col border-r border-line bg-surface px-4 py-6 lg:flex print:hidden">
      <div className="px-2">
        <Logo />
      </div>
      <nav aria-label="Menu principal" className="mt-8 flex flex-col gap-1">
        <p className="px-1 text-xs font-semibold tracking-wider text-fg-muted">MENU</p>
        {MENU.map((item) =>
          item.href ? (
            <Link
              key={item.label}
              href={item.href}
              aria-current={active(pathname, item.href) ? "page" : undefined}
              className={`flex min-h-12 items-center gap-3 rounded-md px-3 text-sm ${
                active(pathname, item.href)
                  ? "bg-brand-subtle font-semibold text-brand"
                  : "text-fg-secondary hover:bg-subtle hover:text-fg"
              }`}
            >
              <Icon name={item.icon} />
              {item.label}
            </Link>
          ) : (
            <span
              key={item.label}
              aria-disabled="true"
              className="flex min-h-12 items-center gap-3 rounded-md px-3 text-sm text-fg-muted"
            >
              <Icon name={item.icon} />
              {item.label}
              <span className="ml-auto rounded-full bg-subtle px-2 py-0.5 text-[11px] font-medium">em breve</span>
            </span>
          ),
        )}
      </nav>
      <div className="mt-auto flex flex-col gap-2">
        <div className="rounded-xl bg-brand-subtle p-4">
          <Icon name="shield-check" className="text-brand" />
          <p className="mt-2 text-sm font-semibold text-fg">Seus dados são privados</p>
          <p className="mt-1 text-xs text-fg-secondary">Criptografados e visíveis só para você.</p>
        </div>
        <Link
          href="/perfil"
          aria-current={inProfile ? "page" : undefined}
          className={`flex min-h-12 items-center gap-3 rounded-md px-3 text-sm ${
            inProfile ? "bg-brand-subtle font-semibold text-brand" : "text-fg-secondary hover:bg-subtle hover:text-fg"
          }`}
        >
          <Icon name="user" />
          Perfil
        </Link>
        <button
          type="button"
          onClick={onExit}
          className="flex min-h-12 items-center gap-3 rounded-md px-3 text-left text-sm text-fg-secondary hover:bg-subtle hover:text-fg"
        >
          <Icon name="log-out" />
          Sair
        </button>
      </div>
    </aside>
  );
}

function Tabs() {
  const pathname = usePathname();
  return (
    <nav aria-label="Seções do perfil">
      {/* Desktop: abas sublinhadas. */}
      <ul className="hidden gap-7 border-b border-line lg:flex">
        {TABS.map((t) => {
          const current = pathname === t.href;
          return (
            <li key={t.href}>
              <Link
                href={t.href}
                aria-current={current ? "page" : undefined}
                className={`-mb-px inline-flex min-h-touch items-center border-b-2 text-sm ${
                  current ? "border-brand font-semibold text-brand" : "border-transparent text-fg-secondary hover:text-fg"
                }`}
              >
                {t.label}
              </Link>
            </li>
          );
        })}
      </ul>
      {/* Celular: controle segmentado. */}
      <ul className="flex rounded-full bg-subtle p-1 lg:hidden">
        {TABS.map((t) => {
          const current = pathname === t.href;
          return (
            <li key={t.href} className="flex-1">
              <Link
                href={t.href}
                aria-current={current ? "page" : undefined}
                className={`flex min-h-10 items-center justify-center rounded-full text-sm ${
                  current ? "bg-surface font-semibold text-fg shadow-sm" : "text-fg-secondary"
                }`}
              >
                {t.short}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/** Busca no celular (D4): painel em tela cheia, aberto pelo botão do topo; fecha com Esc, "Fechar" ou ao escolher. */
function MobileSearch({ onClose }: { onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!ref.current?.open) ref.current?.showModal();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label="Buscar"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      className="m-0 h-dvh max-h-none w-full max-w-none bg-canvas p-5 pt-[max(1.25rem,env(safe-area-inset-top))]"
    >
      <div className="flex items-start gap-3">
        <SearchBox autoFocus onNavigate={onClose} />
        <button
          type="button"
          onClick={onClose}
          className="inline-flex min-h-12 shrink-0 items-center px-2 text-sm font-semibold text-brand"
        >
          Fechar
        </button>
      </div>
    </dialog>
  );
}

type AppShellProps = {
  title: string;
  /** Linha abaixo do título (só no desktop). */
  subtitle?: ReactNode;
  /** Algo entre o título e o conteúdo (as abas do Perfil). */
  below?: ReactNode;
  /** Botão à direita do título no desktop (ex.: "Selecionar arquivos"). */
  action?: ReactNode;
  /** No celular, o título vira "Olá, Marina" com o dia da semana em cima (Resumo / Mobile). */
  greeting?: boolean;
  children: ReactNode;
};

const WEEKDAYS = ["Domingo", "Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado"];
const MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];

/** "Terça, 24 dez", no fuso do navegador. */
export function todayLabel(now = new Date()): string {
  return `${WEEKDAYS[now.getDay()]}, ${now.getDate()} ${MONTHS[now.getMonth()]}`;
}

/** "Olá, Marina" com o primeiro nome; sem nome, só "Olá". */
export function hello(name: string | null | undefined): string {
  const first = (name ?? "").trim().split(/\s+/)[0];
  return first ? `Olá, ${first}` : "Olá";
}

export function AppShell({ title, subtitle, below, action, greeting = false, children }: AppShellProps) {
  const router = useRouter();
  const back = backHref(usePathname());
  const [me, setMe] = useState<Me | null>(null);
  const [searching, setSearching] = useState(false);
  const searchButton = useRef<HTMLButtonElement>(null);

  const reload = useCallback(async () => {
    const result = await getMe();
    if (result.ok) setMe(result.data);
    else router.replace("/entrar?aviso=sessao-expirada");
  }, [router]);

  useEffect(() => {
    let active = true;
    (async () => {
      if (!isAuthenticated() && !(await refreshSession())) return router.replace("/entrar");
      if (active) await reload();
    })();
    // Sessão encerrada em outra aba ou pelo servidor: volta ao login.
    const off = onSessionChange((authenticated) => {
      if (!authenticated) router.replace("/entrar?aviso=sessao-expirada");
    });
    return () => {
      active = false;
      off();
    };
  }, [router, reload]);

  async function exit() {
    await logout().catch(() => undefined);
    router.replace("/entrar?aviso=saiu");
  }

  if (!me) {
    return (
      <main id="conteudo" className="grid min-h-dvh place-items-center bg-canvas">
        <p role="status" className="text-sm text-fg-secondary">
          Carregando…
        </p>
      </main>
    );
  }

  return (
    <Ctx.Provider value={{ me, reload }}>
      <div className="flex min-h-dvh bg-canvas print:block print:min-h-0 print:bg-surface">
        <Sidebar onExit={exit} />
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="hidden items-center justify-between gap-6 px-8 pt-8 lg:flex print:hidden">
            <SearchBox />
            <Link href="/perfil" className="flex min-h-12 items-center gap-3 rounded-full pr-2 hover:bg-subtle">
              <span className="grid size-10 place-items-center rounded-full bg-brand text-sm font-bold text-fg-on-brand" aria-hidden="true">
                {initials(me.display_name, me.email)}
              </span>
              <span className="text-sm font-medium text-fg">{me.display_name ?? me.email}</span>
              <span className="sr-only">: abrir o perfil</span>
            </Link>
          </header>
          <main
            id="conteudo"
            className="flex w-full max-w-[1112px] flex-col gap-5 px-5 pt-6 pb-28 lg:gap-6 lg:px-8 lg:py-4 print:max-w-none print:p-0"
          >
            <div className="flex items-center gap-3 lg:flex-row lg:items-start lg:justify-between print:hidden">
              {back && (
                <Link
                  href={back}
                  aria-label="Voltar"
                  className="grid size-11 shrink-0 place-items-center rounded-full border border-line bg-surface text-fg lg:hidden"
                >
                  <Icon name="chevron-left" />
                </Link>
              )}
              <div className="min-w-0 flex-1">
                {greeting && <p className="text-xs text-fg-secondary lg:hidden">{todayLabel()}</p>}
                <h1 className="text-2xl font-extrabold text-fg lg:text-4xl">
                  {greeting ? (
                    <>
                      <span className="lg:hidden">{hello(me.display_name)}</span>
                      <span className="hidden lg:inline">{title}</span>
                    </>
                  ) : (
                    title
                  )}
                </h1>
                {subtitle && <p className="mt-1 hidden text-md text-fg-secondary lg:block">{subtitle}</p>}
              </div>
              {action && <div className="hidden shrink-0 lg:block">{action}</div>}
              <button
                type="button"
                aria-label="Buscar"
                ref={searchButton}
                onClick={() => setSearching(true)}
                className="grid size-11 shrink-0 place-items-center rounded-full border border-line bg-surface text-fg lg:hidden"
              >
                <Icon name="search" />
              </button>
              <Link
                href="/perfil"
                aria-label="Perfil"
                className="grid size-11 shrink-0 place-items-center rounded-full bg-brand text-sm font-bold text-fg-on-brand lg:hidden"
              >
                {initials(me.display_name, me.email)}
              </Link>
            </div>
            {below}
            {/* No celular, o conteúdo ocupa ao menos a altura da tela: enquanto carrega, o "Sair da conta" já fica fora
                da área visível e não é empurrado para baixo quando os dados chegam (CLS, D9 da Fase 5). */}
            <div className="flex min-h-[calc(100dvh-5rem)] flex-col gap-5 lg:min-h-0 lg:gap-6 print:min-h-0">{children}</div>
            {/* No celular não há barra lateral: a saída fica no fim de toda tela autenticada (ASVS 7.4.4). */}
            <button
              type="button"
              onClick={exit}
              className="flex min-h-12 items-center justify-center gap-2 rounded-full border border-line bg-surface text-sm font-semibold text-fg-secondary lg:hidden print:hidden"
            >
              <Icon name="log-out" size={16} />
              Sair da conta
            </button>
          </main>
        </div>
      </div>
      <MobileTabs />
      {searching && (
        <MobileSearch
          onClose={() => {
            setSearching(false);
            // Fechou sem escolher: o foco volta ao botão "Buscar" (ao escolher, a página muda).
            requestAnimationFrame(() => searchButton.current?.focus());
          }}
        />
      )}
    </Ctx.Provider>
  );
}

export function AccountShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const subtitle = {
    "/perfil": "Seus dados de saúde ajudam a escolher as faixas de referência certas",
    "/perfil/seguranca": "Senha, verificação em duas etapas e dispositivos conectados",
    "/perfil/privacidade": "Consentimentos, seus dados e atividade da conta",
  }[pathname];
  return (
    <AppShell title="Perfil" subtitle={subtitle} below={<Tabs />}>
      {children}
    </AppShell>
  );
}

/** Cartão das telas da conta (raio 2xl, borda, fundo de superfície). */
export function Card({ title, description, children, action }: { title: string; description?: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-line bg-surface p-5 lg:p-7">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-fg">{title}</h2>
          {description && <p className="mt-1 text-sm text-fg-secondary">{description}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}
