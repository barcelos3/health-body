"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { AuthHeading } from "@/components/auth/auth-shell";
import { useCountdown, useFocusOn } from "@/components/auth/hooks";
import { OtpInput } from "@/components/auth/otp-input";
import { Alert, Button, PasswordField, TextField } from "@/components/ui/controls";
import { Icon } from "@/components/ui/icon";
import { login, resendVerification, verifyMfa, type LoginResult, type Result } from "@/lib/api/auth";
import { formatWait, genericMessage, UNAVAILABLE } from "@/lib/api/problems";

type Step = "credentials" | "mfa" | "recovery";
type Message = { tone: "error" | "info" | "success"; text: string; resend?: boolean } | null;

const linkClass = "text-sm font-semibold text-brand underline-offset-4 hover:underline";

/** Login em até duas etapas: e-mail e senha; depois, se houver MFA, o código do app ou um código de recuperação. */
export function LoginFlow({ notice }: { notice?: string }) {
  const router = useRouter();
  const [step, setStep] = useState<Step>("credentials");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mfaToken, setMfaToken] = useState("");
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message>(notice ? { tone: "success", text: notice } : null);
  const [wait, startWait] = useCountdown();
  const messageRef = useFocusOn<HTMLDivElement>(message?.tone === "error" ? message : null);
  const headingRef = useFocusOn<HTMLDivElement>(step);

  function finish(result: Extract<Result<LoginResult>, { ok: true }>, withMfa: boolean) {
    const left = result.data.recovery_codes_left;
    if (typeof left === "number") return router.replace(`/?recuperacao=${left}`);
    // Sem MFA, cada login convida a ativar (ASVS 6.3.3, decisão D1); "Agora não" segue para a página inicial.
    router.replace(withMfa ? "/" : "/proteja-sua-conta");
  }

  async function submitCredentials(event: FormEvent) {
    event.preventDefault();
    if (!email.trim() || !password) {
      setMessage({ tone: "error", text: "Informe o e-mail e a senha." });
      return;
    }
    setBusy(true);
    setMessage(null);
    const result = await login(email.trim(), password);
    setBusy(false);
    if (result.ok) {
      if (result.data.status === "mfa_required" && result.data.mfa_token) {
        setMfaToken(result.data.mfa_token);
        setPassword("");
        setStep("mfa");
        return;
      }
      return finish(result, false);
    }
    const p = result.problem;
    if (p.code === "invalid_credentials") {
      setMessage({ tone: "error", text: "E-mail ou senha incorretos. Confira os dados e tente de novo." });
    } else if (p.code === "email_not_verified") {
      setMessage({ tone: "info", text: "Confirme seu e-mail para entrar. Não achou a mensagem?", resend: true });
    } else if (p.code === "login_locked") {
      startWait(p.retryAfter ?? 60);
      setMessage({ tone: "error", text: "locked" });
    } else {
      setMessage({ tone: "error", text: genericMessage(p) });
    }
  }

  async function resend() {
    setBusy(true);
    const result = await resendVerification(email);
    setBusy(false);
    setMessage(
      result.ok
        ? { tone: "success", text: `Se a conta existir, enviamos um novo link para ${email}.` }
        : { tone: "error", text: genericMessage(result.problem) },
    );
  }

  async function submitFactor(factor: { code: string } | { recovery_code: string }) {
    setBusy(true);
    setMessage(null);
    const result = await verifyMfa(mfaToken, factor);
    setBusy(false);
    if (result.ok) return finish(result, true);
    const p = result.problem;
    if (p.code === "invalid_challenge") {
      setStep("credentials");
      setCode("");
      setRecovery("");
      setMessage({ tone: "error", text: "Sua verificação expirou. Entre de novo." });
    } else if (p.code === "mfa_locked") {
      startWait(p.retryAfter ?? 600);
      setMessage({ tone: "error", text: "mfa-locked" });
    } else if (p.code === "invalid_code") {
      setCode("");
      setMessage({
        tone: "error",
        text: step === "recovery" ? "Código de recuperação incorreto ou já usado." : "Código incorreto. Confira o app e tente de novo.",
      });
    } else {
      setMessage({ tone: "error", text: p.status === 0 ? UNAVAILABLE : genericMessage(p) });
    }
  }

  const locked = wait > 0;
  const messageText =
    message?.text === "locked"
      ? `Muitas tentativas. Por segurança, tente de novo em ${formatWait(wait)}. Enviamos um aviso ao e-mail da conta.`
      : message?.text === "mfa-locked"
        ? `Muitas tentativas. Tente de novo em ${formatWait(wait)}.`
        : message?.text;
  const alert = message && (locked || (message.text !== "locked" && message.text !== "mfa-locked")) && (
    <div ref={messageRef} tabIndex={-1} className="outline-none">
      <Alert tone={message.tone}>
        {messageText}
        {message.resend && (
          <>
            {" "}
            <button type="button" onClick={resend} disabled={busy} className="font-semibold underline underline-offset-2">
              Reenviar e-mail de confirmação
            </button>
          </>
        )}
      </Alert>
    </div>
  );

  if (step === "mfa") {
    return (
      <form onSubmit={(e) => (e.preventDefault(), code.length === 6 && submitFactor({ code }))} className="flex flex-col gap-5" noValidate>
        <div ref={headingRef} tabIndex={-1} className="outline-none">
          <AuthHeading title="Verifique sua identidade" icon="shield-check">
            Digite o código de 6 dígitos do seu app autenticador para {email}.
          </AuthHeading>
        </div>
        {alert}
        <OtpInput
          label="Código de 6 dígitos"
          value={code}
          onChange={setCode}
          onComplete={(c) => !locked && submitFactor({ code: c })}
          invalid={message?.tone === "error" && !locked}
          disabled={busy || locked}
        />
        <Button type="submit" loading={busy} disabled={code.length !== 6 || locked}>
          Verificar
        </Button>
        <div className="flex items-center justify-between">
          <button type="button" className={linkClass} onClick={() => (setStep("recovery"), setMessage(null))}>
            Usar código de recuperação
          </button>
          <button
            type="button"
            className="text-sm font-medium text-fg-secondary hover:text-fg"
            onClick={() => (setStep("credentials"), setMessage(null), setCode(""))}
          >
            Voltar ao login
          </button>
        </div>
        <p className="flex items-center gap-2.5 rounded-md bg-subtle px-3.5 py-3 text-xs text-fg-secondary">
          <Icon name="lock" size={16} />
          A verificação em duas etapas protege seus dados de saúde mesmo se a senha vazar.
        </p>
      </form>
    );
  }

  if (step === "recovery") {
    return (
      <form
        onSubmit={(e) => (e.preventDefault(), recovery.trim() && submitFactor({ recovery_code: recovery }))}
        className="flex flex-col gap-5"
        noValidate
      >
        <div ref={headingRef} tabIndex={-1} className="outline-none">
          <AuthHeading title="Use um código de recuperação" icon="key-round">
            Digite um dos códigos que você guardou ao ativar a verificação em duas etapas. Cada código funciona uma vez.
          </AuthHeading>
        </div>
        {alert}
        <TextField
          label="Código de recuperação"
          icon="key-round"
          placeholder="xxxx-xxxx-xxxx"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          value={recovery}
          onChange={(e) => setRecovery(e.target.value)}
          hint="Depois de entrar, gere códigos novos em Segurança e configure o app no celular novo."
          disabled={locked}
        />
        <Button type="submit" loading={busy} disabled={!recovery.trim() || locked}>
          Entrar
        </Button>
        <button type="button" className={`${linkClass} self-center`} onClick={() => (setStep("mfa"), setMessage(null))}>
          Voltar ao código do app
        </button>
      </form>
    );
  }

  return (
    <form onSubmit={submitCredentials} className="flex flex-col gap-5" noValidate>
      <div ref={headingRef} tabIndex={-1} className="outline-none">
        <AuthHeading title="Entrar">Acesse seu painel de saúde</AuthHeading>
      </div>
      {alert}
      <TextField
        label="E-mail"
        icon="mail"
        type="email"
        name="email"
        autoComplete="email"
        placeholder="voce@exemplo.com"
        required
        value={email}
        onChange={(e) => setEmail(e.target.value)}
      />
      <PasswordField
        label="Senha"
        name="password"
        autoComplete="current-password"
        placeholder="Sua senha"
        required
        value={password}
        onChange={(e) => setPassword(e.target.value)}
      />
      <Link href="/esqueci-senha" className={`${linkClass} -mt-2 self-end`}>
        Esqueci minha senha
      </Link>
      <Button type="submit" loading={busy} disabled={locked}>
        Entrar
      </Button>
      <p className="text-center text-sm text-fg-secondary">
        Ainda não tem conta?{" "}
        <Link href="/criar-conta" className={linkClass}>
          Criar conta
        </Link>
      </p>
      <p className="text-center text-xs leading-relaxed text-fg-muted">
        Seus dados de saúde só são usados com o seu consentimento.
      </p>
    </form>
  );
}
