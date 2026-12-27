"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { AuthHeading } from "@/components/auth/auth-shell";
import { useFocusOn, useFragmentToken } from "@/components/auth/hooks";
import { PasswordMeter, usePasswordStrength } from "@/components/auth/password-meter";
import { Alert, Button, PasswordField, TextField } from "@/components/ui/controls";
import { Icon } from "@/components/ui/icon";
import { forgotPassword, resendVerification, resetPassword, verifyEmail } from "@/lib/api/auth";
import { fieldErrors, genericMessage } from "@/lib/api/problems";
import { MIN_LENGTH } from "@/lib/password/strength";

/* Telas que chegam por link de e-mail (`#token=` no fragmento, que não vai ao servidor nem ao Referer) e o pedido de
   recuperação de senha. O token é lido uma vez e apagado do endereço. */

const linkClass = "self-center text-sm font-semibold text-brand underline-offset-4 hover:underline";

function BackToLogin() {
  return (
    <Link href="/entrar" className={linkClass}>
      Voltar ao login
    </Link>
  );
}

function Loading({ text }: { text: string }) {
  return (
    <p role="status" className="flex items-center gap-2 text-sm text-fg-secondary">
      <Icon name="loader" className="animate-spin" />
      {text}
    </p>
  );
}

/** "Este link não funciona mais" com o pedido de um link novo (de verificação ou de senha). */
function InvalidLink({ purpose }: { purpose: "verify" | "reset" }) {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!email.trim()) return;
    setBusy(true);
    const result = purpose === "verify" ? await resendVerification(email.trim()) : await forgotPassword(email.trim());
    setBusy(false);
    setDone(
      result.ok
        ? { tone: "success", text: `Se existe uma conta com ${email.trim()}, enviamos um link novo. Confira também o spam.` }
        : { tone: "error", text: genericMessage(result.problem) },
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5" noValidate>
      <AuthHeading title="Este link não funciona mais" icon="link-2-off">
        O link expirou ou já foi usado. Peça um novo para continuar.
      </AuthHeading>
      {done && <Alert tone={done.tone}>{done.text}</Alert>}
      <TextField
        label="E-mail"
        icon="mail"
        type="email"
        autoComplete="email"
        placeholder="voce@exemplo.com"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
      />
      <Button type="submit" loading={busy} disabled={!email.trim()}>
        Enviar novo link
      </Button>
      <BackToLogin />
    </form>
  );
}

export function VerifyEmailFlow() {
  const token = useFragmentToken();
  const [state, setState] = useState<"checking" | "ok" | "invalid" | "error">("checking");
  const [error, setError] = useState("");
  const sent = useRef(false);

  useEffect(() => {
    if (!token || sent.current) return;
    sent.current = true; // uma chamada só, mesmo com o efeito executado duas vezes em desenvolvimento
    verifyEmail(token).then((result) => {
      if (result.ok) setState("ok");
      else if (result.problem.status === 400) setState("invalid");
      else {
        setError(genericMessage(result.problem));
        setState("error");
      }
    });
  }, [token]);

  if (token === null || state === "invalid") return <InvalidLink purpose="verify" />;
  if (state === "checking") return <Loading text="Confirmando seu e-mail…" />;
  if (state === "error") return <Alert tone="error">{error}</Alert>;
  return (
    <div className="flex flex-col gap-5">
      <AuthHeading title="E-mail confirmado" icon="circle-check">
        Sua conta está ativa. Agora entre para enviar seus primeiros exames.
      </AuthHeading>
      <Link
        href="/entrar"
        className="inline-flex h-13 w-full items-center justify-center rounded-md bg-brand text-md font-semibold text-fg-on-brand hover:bg-brand-hover"
      >
        Entrar
      </Link>
    </div>
  );
}

export function ForgotPasswordFlow() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const heading = useFocusOn<HTMLDivElement>(sentTo);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!email.trim()) return setError("Informe o e-mail da sua conta.");
    setBusy(true);
    setError(null);
    const result = await forgotPassword(email.trim());
    setBusy(false);
    if (result.ok) setSentTo(email.trim());
    else setError(genericMessage(result.problem));
  }

  if (sentTo) {
    return (
      <div className="flex flex-col gap-5">
        <div ref={heading} tabIndex={-1} className="outline-none">
          <AuthHeading title="Verifique seu e-mail" icon="mail-check">
            Se existe uma conta com <strong className="font-semibold text-fg">{sentTo}</strong>, enviamos um link para criar
            uma nova senha. Ele vale por 30 minutos e só pode ser usado uma vez.
          </AuthHeading>
        </div>
        <p className="text-sm text-fg-secondary">
          Por segurança, mostramos esta mensagem exista a conta ou não. Nada chegou? Confira o spam e tente de novo em
          alguns minutos.
        </p>
        <BackToLogin />
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5" noValidate>
      <AuthHeading title="Esqueceu a senha?" icon="key-round">
        Digite o e-mail da sua conta. Se ele estiver cadastrado, enviaremos um link para criar uma nova senha. O link vale
        por 30 minutos.
      </AuthHeading>
      <TextField
        label="E-mail"
        icon="mail"
        type="email"
        autoComplete="email"
        placeholder="voce@exemplo.com"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        error={error ?? undefined}
      />
      <Button type="submit" loading={busy}>
        Enviar link
      </Button>
      <BackToLogin />
    </form>
  );
}

export function NewPasswordFlow() {
  const router = useRouter();
  const token = useFragmentToken();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<{ password?: string; confirm?: string; form?: string }>({});
  const [busy, setBusy] = useState(false);
  const [invalid, setInvalid] = useState(false);
  // A regra "não contém o e-mail" é conferida pelo servidor, que conhece a conta do link.
  const strength = usePasswordStrength(password, "");

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found: typeof errors = {};
    if ([...password].length < MIN_LENGTH) found.password = "Use 12 caracteres ou mais.";
    else if (strength && !strength.ok) found.password = "Essa senha é fácil de adivinhar. Use uma frase com várias palavras.";
    if (password !== confirm) found.confirm = "As senhas não são iguais.";
    setErrors(found);
    if (Object.keys(found).length || !token) return;
    setBusy(true);
    const result = await resetPassword(token, password);
    setBusy(false);
    if (result.ok) return router.replace("/entrar?aviso=senha-alterada");
    if (result.problem.code === "invalid_link") return setInvalid(true);
    const fields = fieldErrors(result.problem);
    setErrors(fields.password ? { password: fields.password } : { form: genericMessage(result.problem) });
  }

  if (token === undefined) return <Loading text="Abrindo o link…" />;
  if (!token || invalid) return <InvalidLink purpose="reset" />;

  return (
    <form onSubmit={submit} className="flex flex-col gap-5" noValidate>
      <AuthHeading title="Crie uma nova senha" icon="lock">
        Escolha uma senha que você não usa em outro lugar. Uma frase com várias palavras funciona bem.
      </AuthHeading>
      {errors.form && <Alert tone="error">{errors.form}</Alert>}
      <div className="flex flex-col gap-2">
        <PasswordField
          label="Nova senha"
          autoComplete="new-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={errors.password}
        />
        <PasswordMeter password={password} email="" strength={strength} checklist />
      </div>
      <PasswordField
        label="Confirmar nova senha"
        autoComplete="new-password"
        value={confirm}
        onChange={(e) => setConfirm(e.target.value)}
        error={errors.confirm}
      />
      <Button type="submit" loading={busy}>
        Salvar nova senha
      </Button>
      <p className="text-center text-xs text-fg-muted">
        Ao salvar, você sai de todos os dispositivos e entra de novo com a senha nova.
      </p>
    </form>
  );
}
