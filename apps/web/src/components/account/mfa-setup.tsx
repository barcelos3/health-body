"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";
import QRCode from "qrcode";

import { AuthHeading } from "@/components/auth/auth-shell";
import { Alert, Button, Checkbox, PasswordField, TextField } from "@/components/ui/controls";
import { Icon } from "@/components/ui/icon";
import { activateMfa, enrollMfa, regenerateRecoveryCodes } from "@/lib/api/account";
import { getMe } from "@/lib/api/auth";
import { formatWait, genericMessage } from "@/lib/api/problems";
import { isAuthenticated, refreshSession } from "@/lib/api/session";

/* Penpot: MFA ativar e MFA códigos de recuperação. Ativar: 1 escanear, 2 confirmar com um código, 3 guardar os
   códigos. "Novos códigos": confirmar com um código do app e guardar os códigos novos. */

const STEPS = ["Escanear", "Confirmar", "Guardar códigos"];

function Stepper({ current }: { current: number }) {
  return (
    <ol aria-label="Etapas" className="flex items-center gap-2 text-xs">
      {STEPS.map((label, i) => {
        const n = i + 1;
        const done = n < current;
        const active = n === current;
        return (
          <li key={label} className="flex items-center gap-2" aria-current={active ? "step" : undefined}>
            {i > 0 && <span aria-hidden="true" className="h-px w-4 bg-line-strong" />}
            <span
              className={`grid size-6 place-items-center rounded-full text-xs font-semibold ${
                active || done ? "bg-brand text-fg-on-brand" : "bg-subtle text-fg-secondary"
              }`}
            >
              {done ? <Icon name="circle-check" size={14} /> : n}
            </span>
            <span className={active ? "font-semibold text-fg" : "text-fg-secondary"}>{label}</span>
          </li>
        );
      })}
    </ol>
  );
}

/** Chave em grupos de 4 ("JBSW Y3DP …"), mais fácil de digitar no app. */
export function groupSecret(secret: string): string {
  return secret.replace(/(.{4})/g, "$1 ").trim();
}

function useCopy(): [boolean, (text: string) => void] {
  const [copied, setCopied] = useState(false);
  return [
    copied,
    (text: string) => {
      navigator.clipboard?.writeText(text).then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      });
    },
  ];
}

function RecoveryCodes({ codes, back }: { codes: string[]; back: string }) {
  const router = useRouter();
  const [saved, setSaved] = useState(false);
  const [copied, copy] = useCopy();
  const heading = useRef<HTMLDivElement>(null);
  useEffect(() => heading.current?.querySelector("h1")?.focus(), []);

  function download() {
    const text = `Códigos de recuperação do Health Body\nCada código funciona uma vez.\n\n${codes.join("\n")}\n`;
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "health-body-codigos-de-recuperacao.txt";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="flex flex-col gap-5">
      <Stepper current={3} />
      <div ref={heading}>
        <AuthHeading title="Guarde seus códigos de recuperação">
          Se perder o celular, cada código abaixo entra uma vez no lugar do app. Eles não serão mostrados de novo.
        </AuthHeading>
      </div>
      <Alert tone="info">Guarde em um gerenciador de senhas ou impresso, longe do celular.</Alert>
      <ul aria-label="Códigos de recuperação" className="grid grid-cols-2 gap-2 rounded-xl border border-line bg-subtle p-4 font-mono text-sm text-fg">
        {codes.map((c) => (
          <li key={c} className="rounded-md bg-surface px-3 py-2 text-center tracking-wide">
            {c}
          </li>
        ))}
      </ul>
      <div className="flex gap-2">
        <Button variant="outline" className="flex-1" onClick={() => copy(codes.join("\n"))}>
          <Icon name="copy" size={16} />
          {copied ? "Copiado" : "Copiar"}
        </Button>
        <Button variant="outline" className="flex-1" onClick={download}>
          <Icon name="download" size={16} />
          Baixar .txt
        </Button>
      </div>
      <p aria-live="polite" className="sr-only">
        {copied ? "Códigos copiados." : ""}
      </p>
      <Checkbox checked={saved} onChange={(e) => setSaved(e.target.checked)}>
        Guardei meus códigos em um lugar seguro
      </Checkbox>
      <Button disabled={!saved} onClick={() => router.replace(back)}>
        Concluir
      </Button>
    </div>
  );
}

/** `back`: para onde voltar ao concluir ou desistir (Segurança, ou a página inicial quando vem do convite do login). */
export function MfaSetup({ mode, back = "/perfil/seguranca" }: { mode: "activate" | "regenerate"; back?: string }) {
  const router = useRouter();
  const [enrollment, setEnrollment] = useState<{ secret: string; qr: string } | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [copied, copy] = useCopy();
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true; // uma ativação só, mesmo com o efeito executado duas vezes em desenvolvimento
    (async () => {
      if (!isAuthenticated() && !(await refreshSession())) return router.replace("/entrar");
      const me = await getMe();
      if (!me.ok) return router.replace("/entrar?aviso=sessao-expirada");
      if (mode === "activate" && me.data.mfa_enabled) return router.replace(back);
      if (mode === "regenerate" && !me.data.mfa_enabled) return router.replace("/perfil/seguranca");
      if (mode === "activate") {
        const r = await enrollMfa();
        if (!r.ok) return setError(genericMessage(r.problem));
        const svg = await QRCode.toString(r.data.otpauth_uri, { type: "svg", margin: 1, errorCorrectionLevel: "M" });
        setEnrollment({ secret: r.data.secret, qr: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}` });
      }
      setReady(true);
    })();
  }, [back, mode, router]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const value = code.replace(/\D/g, "");
    if (!password) return setError("Confirme sua senha.");
    if (value.length !== 6) return setError("Digite os 6 dígitos que o app mostra.");
    setBusy(true);
    setError(null);
    const r = mode === "activate" ? await activateMfa(value, password) : await regenerateRecoveryCodes(value, password);
    setBusy(false);
    if (r.ok) return setCodes(r.data.recovery_codes);
    const p = r.problem;
    if (p.code === "invalid_current_password") return setError("Senha incorreta.");
    setCode("");
    setError(
      p.code === "invalid_code"
        ? "Código incorreto. Confira se o relógio do celular está certo e tente de novo."
        : p.code === "mfa_locked" || p.code === "reauth_locked"
          ? `Muitas tentativas. Tente de novo em ${formatWait(p.retryAfter ?? 600)}.`
          : genericMessage(p),
    );
  }

  if (codes) return <RecoveryCodes codes={codes} back={back} />;
  if (!ready && !error) {
    return (
      <p role="status" className="text-sm text-fg-secondary">
        Preparando…
      </p>
    );
  }

  // Mudar a configuração do MFA pede a senha de novo: quem tem só a sessão aberta não consegue trancar a conta.
  const passwordField = (
    <PasswordField
      label="Sua senha"
      autoComplete="current-password"
      value={password}
      onChange={(e) => setPassword(e.target.value)}
      hint="Para confirmar que é você."
    />
  );

  const codeField = (
    <TextField
      label="Código de 6 dígitos"
      icon="smartphone"
      inputMode="numeric"
      autoComplete="one-time-code"
      maxLength={7}
      placeholder="000 000"
      value={code}
      onChange={(e) => setCode(e.target.value)}
    />
  );

  if (mode === "regenerate") {
    return (
      <form onSubmit={submit} noValidate className="flex flex-col gap-5">
        <AuthHeading title="Gerar novos códigos de recuperação" icon="key-round">
          Confirme sua senha e digite um código do seu app autenticador. Os códigos antigos deixam de funcionar.
        </AuthHeading>
        {error && <Alert tone="error">{error}</Alert>}
        {passwordField}
        {codeField}
        <Button type="submit" loading={busy}>
          Gerar códigos
        </Button>
        <Link href="/perfil/seguranca" className="self-center text-sm font-medium text-fg-secondary hover:text-fg">
          Cancelar
        </Link>
      </form>
    );
  }

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-5">
      <Stepper current={code ? 2 : 1} />
      <AuthHeading title="Ative a verificação em duas etapas">
        Abra um app autenticador (Google Authenticator, Authy, 1Password) e escaneie o código. Depois digite o número de 6
        dígitos que ele mostrar.
      </AuthHeading>
      {error && <Alert tone="error">{error}</Alert>}
      {enrollment && (
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
          {/* eslint-disable-next-line @next/next/no-img-element -- SVG gerado no navegador, sem otimização */}
          <img
            src={enrollment.qr}
            alt="QR code para o app autenticador. Se não conseguir escanear, use a chave ao lado."
            width={150}
            height={150}
            className="size-[150px] shrink-0 rounded-xl border border-line bg-[var(--hb-color-white)] p-2"
          />
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <p className="text-xs font-semibold text-fg">Não consegue escanear?</p>
            <p className="text-xs text-fg-secondary">Digite esta chave no app:</p>
            <div className="mt-1 flex items-center gap-2 rounded-md bg-subtle px-3 py-2.5">
              <code className="min-w-0 flex-1 font-sans text-sm leading-relaxed font-medium tracking-wide text-fg">{groupSecret(enrollment.secret)}</code>
              <button
                type="button"
                onClick={() => copy(enrollment.secret)}
                aria-label={copied ? "Chave copiada" : "Copiar chave"}
                className="grid size-touch shrink-0 place-items-center rounded-sm text-fg-secondary hover:text-fg"
              >
                <Icon name={copied ? "circle-check" : "copy"} size={16} />
              </button>
            </div>
          </div>
        </div>
      )}
      {codeField}
      {passwordField}
      <Button type="submit" loading={busy} disabled={!enrollment}>
        Confirmar e ativar
      </Button>
      <Link href={back} className="self-center text-sm font-medium text-fg-secondary hover:text-fg">
        Agora não
      </Link>
    </form>
  );
}
