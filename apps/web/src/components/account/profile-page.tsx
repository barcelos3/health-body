"use client";

import Link from "next/link";
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";

import { Card, useAccount } from "@/components/account/account-shell";
import { Alert, Button, TextField } from "@/components/ui/controls";
import { Icon } from "@/components/ui/icon";
import { getProfile, putProfile, updateMe, type Profile } from "@/lib/api/account";
import { fieldErrors, genericMessage } from "@/lib/api/problems";
import { formatDate } from "@/lib/format";

type Status = { tone: "success" | "error"; text: ReactNode } | null;

/** "America/Sao_Paulo (UTC−3)" para a lista de fusos. */
function timezoneLabel(tz: string): string {
  try {
    const part = new Intl.DateTimeFormat("en-US", { timeZone: tz, timeZoneName: "shortOffset" })
      .formatToParts(new Date())
      .find((p) => p.type === "timeZoneName")?.value;
    const offset = (part ?? "GMT").replace("GMT", "UTC").replace("-", "−");
    return `${tz} (${offset === "UTC" ? "UTC" : offset})`;
  } catch {
    return tz;
  }
}

/** Peso em pt-BR ("62,5") para o formato da API ("62.5"). Vazio vira nulo. */
export function parseWeight(value: string): string | null {
  const v = value.trim().replace(",", ".");
  return v === "" ? null : v;
}

function HealthDataCard() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [form, setForm] = useState({ birth_date: "", sex_at_birth: "", timezone: "America/Sao_Paulo", height_cm: "", weight_kg: "" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [status, setStatus] = useState<Status>(null);
  const [busy, setBusy] = useState(false);
  const zones = useMemo(() => Intl.supportedValuesOf("timeZone"), []);

  useEffect(() => {
    getProfile().then((r) => {
      if (!r.ok) return setStatus({ tone: "error", text: genericMessage(r.problem) });
      setProfile(r.data);
      setForm({
        birth_date: r.data.birth_date ?? "",
        sex_at_birth: r.data.sex_at_birth ?? "",
        timezone: r.data.timezone,
        height_cm: r.data.height_cm?.toString() ?? "",
        weight_kg: r.data.weight_kg ? String(Number(r.data.weight_kg)).replace(".", ",") : "",
      });
    });
  }, []);

  const set = (field: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [field]: e.target.value }));

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setStatus(null);
    setErrors({});
    const result = await putProfile({
      birth_date: form.birth_date,
      sex_at_birth: (form.sex_at_birth || null) as "female" | "male" | null,
      timezone: form.timezone,
      height_cm: form.height_cm ? Number(form.height_cm) : null,
      weight_kg: parseWeight(form.weight_kg),
    });
    setBusy(false);
    if (result.ok) {
      setProfile(result.data);
      return setStatus({ tone: "success", text: "Dados de saúde salvos." });
    }
    const p = result.problem;
    if (p.code === "consent_required") {
      return setStatus({
        tone: "error",
        text: (
          <span>
            O consentimento de dados de saúde está revogado. Para salvar, aceite de novo em{" "}
            <Link href="/perfil/privacidade" className="font-semibold underline">
              Privacidade
            </Link>
            .
          </span>
        ),
      });
    }
    const byField = fieldErrors(p);
    const local: Record<string, string> = {};
    for (const e of p.errors) {
      if (e.field === "height_cm") local.height_cm = "Use um valor entre 50 e 250 cm.";
      if (e.field === "weight_kg") local.weight_kg = "Use um valor entre 10 e 500 kg, com até 2 casas.";
      if (e.field === "timezone") local.timezone = "Escolha um fuso da lista.";
    }
    setErrors({ ...byField, ...local });
    if (!p.errors.length) setStatus({ tone: "error", text: genericMessage(p) });
  }

  if (!profile && !status) {
    return (
      <Card title="Dados de saúde">
        <p role="status" className="text-sm text-fg-secondary">
          Carregando…
        </p>
      </Card>
    );
  }

  return (
    <Card
      title="Dados de saúde"
      description="Usamos idade e sexo biológico para escolher a faixa de referência de cada exame. Altura e peso são opcionais."
    >
      <form onSubmit={save} noValidate className="flex flex-col gap-5">
        {status && <Alert tone={status.tone}>{status.text}</Alert>}
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
          <TextField
            label="Data de nascimento"
            icon="calendar"
            type="date"
            min="1900-01-01"
            value={form.birth_date}
            onChange={set("birth_date")}
            error={errors.birth_date}
          />
          <fieldset className="flex flex-col gap-1.5">
            <legend className="mb-1.5 text-sm font-semibold text-fg">Sexo biológico</legend>
            <div className="flex h-12 rounded-md bg-subtle p-1">
              {(
                [
                  ["female", "Feminino"],
                  ["male", "Masculino"],
                ] as const
              ).map(([value, label]) => (
                <label
                  key={value}
                  className={`flex flex-1 cursor-pointer items-center justify-center rounded-sm text-sm has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-focus ${
                    form.sex_at_birth === value ? "bg-surface font-semibold text-fg shadow-sm" : "text-fg-secondary"
                  }`}
                >
                  <input
                    type="radio"
                    name="sex_at_birth"
                    value={value}
                    checked={form.sex_at_birth === value}
                    onChange={set("sex_at_birth")}
                    className="sr-only"
                  />
                  {label}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="flex flex-col gap-1.5">
            <label htmlFor="perfil-fuso" className="text-sm font-semibold text-fg">
              Fuso horário
            </label>
            <div className="flex h-12 items-center gap-2.5 rounded-md border border-line-strong bg-surface pl-3.5 text-fg-muted focus-within:border-2 focus-within:border-brand">
              <Icon name="calendar" />
              <select
                id="perfil-fuso"
                value={form.timezone}
                onChange={set("timezone")}
                aria-invalid={errors.timezone ? true : undefined}
                className="h-full min-w-0 flex-1 bg-transparent pr-2 text-sm text-fg outline-none"
              >
                {zones.map((z) => (
                  <option key={z} value={z}>
                    {timezoneLabel(z)}
                  </option>
                ))}
              </select>
            </div>
            {errors.timezone && <p className="text-xs font-medium text-critical-fg">{errors.timezone}</p>}
          </div>
          <TextField
            label="Altura (cm)"
            icon="user"
            inputMode="numeric"
            value={form.height_cm}
            onChange={set("height_cm")}
            error={errors.height_cm}
          />
          <TextField
            label="Peso (kg)"
            icon="activity"
            inputMode="decimal"
            value={form.weight_kg}
            onChange={set("weight_kg")}
            error={errors.weight_kg}
          />
        </div>
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <p className="flex items-center gap-2 text-xs text-fg-secondary">
            <Icon name="shield-check" size={16} />
            Criptografado e visível só para você. O app é informativo e não substitui avaliação médica.
          </p>
          <div className="lg:w-56">
            <Button type="submit" loading={busy}>
              Salvar alterações
            </Button>
          </div>
        </div>
      </form>
    </Card>
  );
}

function AccountCard() {
  const { me, reload } = useAccount();
  const [name, setName] = useState(me.display_name ?? "");
  const [status, setStatus] = useState<Status>(null);
  const [busy, setBusy] = useState(false);
  const changed = name.trim() !== (me.display_name ?? "");

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    const result = await updateMe(name);
    setBusy(false);
    if (result.ok) {
      await reload();
      setStatus({ tone: "success", text: "Nome atualizado." });
    } else {
      setStatus({ tone: "error", text: fieldErrors(result.problem).display_name ?? genericMessage(result.problem) });
    }
  }

  return (
    <Card title="Conta" description="Dados de acesso. Para mudar a senha ou a verificação em duas etapas, vá em Segurança.">
      <form onSubmit={save} noValidate className="flex flex-col gap-4">
        {status && <Alert tone={status.tone}>{status.text}</Alert>}
        <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-2">
          <div className="flex items-end gap-3">
            <TextField
              className="flex-1"
              label="Nome"
              icon="user"
              autoComplete="nickname"
              maxLength={60}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            {changed && (
              <Button type="submit" variant="outline" loading={busy} className="h-12">
                Salvar
              </Button>
            )}
          </div>
          <TextField
            label="E-mail"
            icon="mail"
            type="email"
            value={me.email}
            readOnly
            hint={me.email_verified_at ? `E-mail confirmado em ${formatDate(me.email_verified_at)}` : undefined}
          />
        </div>
      </form>
    </Card>
  );
}

export function ProfilePage() {
  return (
    <>
      <HealthDataCard />
      <AccountCard />
    </>
  );
}
