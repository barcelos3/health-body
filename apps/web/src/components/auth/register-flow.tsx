"use client";

import Link from "next/link";
import { useRef, useState, type FormEvent } from "react";

import { AuthHeading } from "@/components/auth/auth-shell";
import { ErrorSummary, type SummaryItem } from "@/components/auth/error-summary";
import { PasswordMeter, usePasswordStrength } from "@/components/auth/password-meter";
import { VerifyPending } from "@/components/auth/verify-pending";
import { ConsentLink, consentVersion } from "@/components/consent/consent-text";
import { Alert, Button, Checkbox, PasswordField, TextField } from "@/components/ui/controls";
import { register } from "@/lib/api/auth";
import { fieldErrors, genericMessage } from "@/lib/api/problems";
import { MIN_LENGTH } from "@/lib/password/strength";

const MIN_AGE = 18;

const IDS = {
  display_name: "cadastro-nome",
  birth_date: "cadastro-nascimento",
  email: "cadastro-email",
  password: "cadastro-senha",
  accept_terms: "cadastro-termos",
  accept_health_data: "cadastro-saude",
} as const;
type Field = keyof typeof IDS;

/** Idade em anos completos na data de hoje (mesma regra da API, que confere de novo). */
export function ageOn(birth: string, today = new Date()): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(birth);
  if (!m) return null;
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const age = today.getFullYear() - y - (today.getMonth() + 1 < mo || (today.getMonth() + 1 === mo && today.getDate() < d) ? 1 : 0);
  return age;
}

export function RegisterFlow() {
  const [form, setForm] = useState({ display_name: "", birth_date: "", email: "", password: "" });
  const [terms, setTerms] = useState(false);
  const [health, setHealth] = useState(false);
  const [errors, setErrors] = useState<Partial<Record<Field, string>>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sentTo, setSentTo] = useState<string | null>(null);
  const summary = useRef<HTMLDivElement>(null);
  const strength = usePasswordStrength(form.password, form.email);

  const set = (field: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [field]: e.target.value }));

  function validate(): Partial<Record<Field, string>> {
    const out: Partial<Record<Field, string>> = {};
    if (!form.display_name.trim()) out.display_name = "Informe como quer ser chamado.";
    const age = ageOn(form.birth_date);
    if (age === null) out.birth_date = "Informe a data de nascimento.";
    else if (age < MIN_AGE) out.birth_date = "É preciso ter 18 anos ou mais para criar uma conta.";
    else if (age > 130) out.birth_date = "Confira a data de nascimento.";
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim())) out.email = "Informe um e-mail válido.";
    if ([...form.password].length < MIN_LENGTH) out.password = "Use 12 caracteres ou mais.";
    else if (strength && !strength.ok) out.password = "Essa senha é fácil de adivinhar. Use uma frase com várias palavras.";
    if (!terms) out.accept_terms = "Aceite os Termos de uso para continuar.";
    if (!health) out.accept_health_data = "Autorize o uso dos dados de saúde para continuar.";
    return out;
  }

  function showErrors(found: Partial<Record<Field, string>>) {
    setErrors(found);
    requestAnimationFrame(() => summary.current?.focus());
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setFormError(null);
    const found = validate();
    if (Object.keys(found).length) return showErrors(found);
    setBusy(true);
    const result = await register({
      display_name: form.display_name,
      birth_date: form.birth_date,
      email: form.email.trim(),
      password: form.password,
      accept_terms: true,
      accept_health_data: true,
      terms_version: consentVersion("terms"),
      health_data_version: consentVersion("health_data"),
    });
    setBusy(false);
    if (result.ok) return setSentTo(form.email.trim());
    const fromServer = fieldErrors(result.problem);
    if (Object.keys(fromServer).length) return showErrors(fromServer as Partial<Record<Field, string>>);
    setFormError(genericMessage(result.problem));
  }

  if (sentTo) return <VerifyPending email={sentTo} />;

  const items: SummaryItem[] = (Object.keys(IDS) as Field[])
    .filter((f) => errors[f])
    .map((f) => ({ id: IDS[f], message: errors[f] as string }));

  return (
    <form onSubmit={submit} className="flex flex-col gap-5" noValidate>
      <AuthHeading title="Criar conta">Leva menos de um minuto. Você controla seus dados.</AuthHeading>
      <ErrorSummary ref={summary} items={items} />
      {formError && <Alert tone="error">{formError}</Alert>}
      <TextField
        id={IDS.display_name}
        label="Nome"
        icon="user"
        name="nickname"
        autoComplete="nickname"
        placeholder="Como quer ser chamado"
        maxLength={60}
        value={form.display_name}
        onChange={set("display_name")}
        error={errors.display_name}
      />
      <TextField
        id={IDS.birth_date}
        label="Data de nascimento"
        icon="calendar"
        type="date"
        name="bday"
        autoComplete="bday"
        min="1900-01-01"
        value={form.birth_date}
        onChange={set("birth_date")}
        hint="É preciso ter 18 anos ou mais."
        error={errors.birth_date}
      />
      <TextField
        id={IDS.email}
        label="E-mail"
        icon="mail"
        type="email"
        name="email"
        autoComplete="email"
        placeholder="voce@exemplo.com"
        value={form.email}
        onChange={set("email")}
        error={errors.email}
      />
      <div className="flex flex-col gap-2">
        <PasswordField
          id={IDS.password}
          label="Senha"
          name="new-password"
          autoComplete="new-password"
          placeholder="Crie uma senha"
          value={form.password}
          onChange={set("password")}
          error={errors.password}
        />
        <PasswordMeter password={form.password} email={form.email} strength={strength} />
      </div>
      <Checkbox id={IDS.accept_terms} checked={terms} onChange={(e) => setTerms(e.target.checked)} error={errors.accept_terms}>
        Li e aceito os <ConsentLink kind="terms">Termos de uso</ConsentLink>.
      </Checkbox>
      <Checkbox
        id={IDS.accept_health_data}
        checked={health}
        onChange={(e) => setHealth(e.target.checked)}
        error={errors.accept_health_data}
      >
        Autorizo o tratamento dos meus dados de saúde para gerar resultados, tendências e insights (LGPD, art. 11). Posso
        revogar quando quiser. <ConsentLink kind="health_data">Ler o texto completo</ConsentLink>
      </Checkbox>
      <Button type="submit" loading={busy}>
        Criar conta
      </Button>
      <p className="text-center text-sm text-fg-secondary">
        Já tem conta?{" "}
        <Link href="/entrar" className="font-semibold text-brand underline-offset-4 hover:underline">
          Entrar
        </Link>
      </p>
    </form>
  );
}
