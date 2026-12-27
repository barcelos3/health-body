"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Card, useAccount } from "@/components/account/account-shell";
import { PasswordMeter, usePasswordStrength } from "@/components/auth/password-meter";
import { Alert, Button, PasswordField, TextField } from "@/components/ui/controls";
import { Icon } from "@/components/ui/icon";
import {
  changePassword,
  disableMfa,
  endOtherSessions,
  endSession,
  getSessions,
  type SessionItem,
} from "@/lib/api/account";
import { fieldMessage, formatWait, genericMessage } from "@/lib/api/problems";
import { setSession } from "@/lib/api/session";
import { formatDate, timeAgo } from "@/lib/format";
import { MIN_LENGTH } from "@/lib/password/strength";

type Status = { tone: "success" | "error"; text: string } | null;

const linkBase = "inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-full px-4 text-sm font-semibold lg:rounded-md";
const linkButton = `${linkBase} border border-line-strong bg-surface text-fg hover:bg-subtle`;
const linkSolid = `${linkBase} bg-brand text-fg-on-brand hover:bg-brand-hover`;

function PasswordCard() {
  const { me, reload } = useAccount();
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<{ current?: string; next?: string; confirm?: string }>({});
  const [status, setStatus] = useState<Status>(null);
  const [busy, setBusy] = useState(false);
  const strength = usePasswordStrength(next, me.email);

  function close() {
    setOpen(false);
    setCurrent("");
    setNext("");
    setConfirm("");
    setErrors({});
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found: typeof errors = {};
    if (!current) found.current = "Informe a senha atual.";
    if ([...next].length < MIN_LENGTH) found.next = "Use 12 caracteres ou mais.";
    else if (strength && !strength.ok) found.next = "Essa senha é fácil de adivinhar. Use uma frase com várias palavras.";
    if (next !== confirm) found.confirm = "As senhas não são iguais.";
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    const result = await changePassword(current, next);
    setBusy(false);
    if (result.ok) {
      // A troca encerra todas as sessões, inclusive esta; a API devolve a sessão nova (o refresh vem no cookie).
      setSession(result.data.access_token, result.data.expires_in);
      const n = result.data.sessions_ended;
      close();
      await reload();
      return setStatus({
        tone: "success",
        text: n
          ? `Senha alterada. ${n === 1 ? "1 outro dispositivo saiu" : `${n} outros dispositivos saíram`} da conta.`
          : "Senha alterada.",
      });
    }
    const p = result.problem;
    if (p.code === "invalid_current_password") return setErrors({ current: "Senha atual incorreta." });
    if (p.code === "reauth_locked") {
      return setStatus({ tone: "error", text: `Muitas tentativas. Tente de novo em ${formatWait(p.retryAfter ?? 900)}.` });
    }
    const field = p.errors.find((e) => e.field === "new_password");
    if (field) return setErrors({ next: fieldMessage({ field: "password", code: field.code }) });
    setStatus({ tone: "error", text: genericMessage(p) });
  }

  return (
    <Card title="Senha">
      {status && <Alert tone={status.tone}>{status.text}</Alert>}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <p className="text-md font-medium text-fg">Última alteração {timeAgo(me.password_changed_at)}</p>
          <p className="text-xs text-fg-secondary">Ao trocar a senha, você sai dos outros dispositivos.</p>
        </div>
        {!open && (
          <Button variant="outline" onClick={() => (setOpen(true), setStatus(null))}>
            <Icon name="lock" size={16} />
            Alterar senha
          </Button>
        )}
      </div>
      {open && (
        <form onSubmit={submit} noValidate className="flex flex-col gap-4 border-t border-line pt-4 lg:max-w-md">
          <PasswordField
            label="Senha atual"
            autoComplete="current-password"
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
            error={errors.current}
          />
          <div className="flex flex-col gap-2">
            <PasswordField
              label="Nova senha"
              autoComplete="new-password"
              value={next}
              onChange={(e) => setNext(e.target.value)}
              error={errors.next}
            />
            <PasswordMeter password={next} email={me.email} strength={strength} checklist />
          </div>
          <PasswordField
            label="Confirmar nova senha"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            error={errors.confirm}
          />
          <div className="flex gap-3">
            <Button type="submit" variant="solid" loading={busy}>
              Salvar nova senha
            </Button>
            <Button type="button" variant="outline" onClick={close}>
              Cancelar
            </Button>
          </div>
        </form>
      )}
    </Card>
  );
}

function MfaCard() {
  const { me, reload } = useAccount();
  const [disabling, setDisabling] = useState(false);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [status, setStatus] = useState<Status>(null);
  const [busy, setBusy] = useState(false);

  async function disable(event: FormEvent) {
    event.preventDefault();
    if (!password || !code.trim()) return setStatus({ tone: "error", text: "Informe a senha e um código." });
    setBusy(true);
    const value = code.trim();
    const factor = /^\d{6}$/.test(value.replace(/\s/g, "")) ? { code: value.replace(/\s/g, "") } : { recovery_code: value };
    const result = await disableMfa(password, factor);
    setBusy(false);
    if (result.ok) {
      setDisabling(false);
      setPassword("");
      setCode("");
      await reload();
      return setStatus({ tone: "success", text: "Verificação em duas etapas desativada." });
    }
    const p = result.problem;
    setStatus({
      tone: "error",
      text:
        p.code === "invalid_credentials"
          ? "Senha ou código incorretos."
          : p.code === "mfa_locked"
            ? `Muitas tentativas. Tente de novo em ${formatWait(p.retryAfter ?? 600)}.`
            : genericMessage(p),
    });
  }

  return (
    <Card title="Verificação em duas etapas">
      {status && <Alert tone={status.tone}>{status.text}</Alert>}
      {me.mfa_enabled ? (
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-center gap-3">
            <span className="inline-flex h-7 items-center gap-1.5 rounded-full bg-normal-bg px-2.5 text-xs font-semibold text-normal-fg">
              <Icon name="circle-check" size={14} />
              Ativa
            </span>
            <div>
              <p className="text-sm font-medium text-fg">
                Ativada em {me.mfa_enabled_at ? formatDate(me.mfa_enabled_at) : "—"} · app autenticador
              </p>
              <p className="text-xs text-fg-secondary">
                {me.mfa_recovery_codes_left ?? 0} de 10 códigos de recuperação restantes
              </p>
            </div>
          </div>
          {!disabling && (
            <div className="flex gap-2">
              <Link href="/verificacao-em-duas-etapas?modo=novos-codigos" className={linkButton}>
                <Icon name="download" size={16} />
                Gerar novos códigos
              </Link>
              <Button variant="danger" onClick={() => (setDisabling(true), setStatus(null))}>
                Desativar
              </Button>
            </div>
          )}
        </div>
      ) : (
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-center gap-3">
            <span className="inline-flex h-7 items-center gap-1.5 rounded-full bg-attention-bg px-2.5 text-xs font-semibold text-attention-fg">
              <Icon name="info" size={14} />
              Desativada
            </span>
            <p className="text-sm text-fg-secondary">
              Com ela, um código do celular é pedido no login: seus dados ficam protegidos mesmo se a senha vazar.
            </p>
          </div>
          <Link href="/verificacao-em-duas-etapas" className={linkSolid}>
            <Icon name="shield-check" size={16} />
            Ativar
          </Link>
        </div>
      )}
      {disabling && (
        <form onSubmit={disable} noValidate className="flex flex-col gap-4 border-t border-line pt-4 lg:max-w-md">
          <p className="text-sm text-fg-secondary">
            Para desativar, confirme a senha e um código do app (ou um código de recuperação). Sem a verificação, só a senha
            protege a conta.
          </p>
          <PasswordField label="Senha" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          <TextField
            label="Código do app ou de recuperação"
            icon="key-round"
            autoComplete="one-time-code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
          <div className="flex gap-3">
            <Button type="submit" variant="danger-solid" loading={busy}>
              Desativar verificação
            </Button>
            <Button type="button" variant="outline" onClick={() => setDisabling(false)}>
              Cancelar
            </Button>
          </div>
        </form>
      )}
    </Card>
  );
}

function SessionsCard() {
  const [sessions, setSessions] = useState<SessionItem[] | null>(null);
  const [status, setStatus] = useState<Status>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    const r = await getSessions();
    if (r.ok) setSessions(r.data.sessions);
    else setStatus({ tone: "error", text: genericMessage(r.problem) });
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- carga inicial da lista
    load();
  }, [load]);

  async function end(id: string) {
    setBusy(id);
    const r = await endSession(id);
    setBusy(null);
    if (!r.ok && r.problem.status !== 404) return setStatus({ tone: "error", text: genericMessage(r.problem) });
    setStatus({ tone: "success", text: "Sessão encerrada." });
    await load();
  }

  async function endOthers() {
    setBusy("others");
    const r = await endOtherSessions();
    setBusy(null);
    if (!r.ok) return setStatus({ tone: "error", text: genericMessage(r.problem) });
    const n = r.data.sessions_ended;
    setStatus({ tone: "success", text: n ? `${n === 1 ? "1 dispositivo saiu" : `${n} dispositivos saíram`} da conta.` : "Não havia outros dispositivos." });
    await load();
  }

  const others = sessions?.filter((s) => !s.current) ?? [];
  return (
    <Card title="Dispositivos conectados" description="Sessões abertas na sua conta. Se não reconhecer uma, encerre e troque a senha.">
      {status && <Alert tone={status.tone}>{status.text}</Alert>}
      {!sessions ? (
        <p role="status" className="text-sm text-fg-secondary">
          Carregando…
        </p>
      ) : (
        <ul className="flex flex-col border-t border-line">
          {sessions.map((s) => (
            <li key={s.id} className="flex items-center gap-3 border-b border-line py-3 last:border-b-0">
              <span className="hidden size-10 shrink-0 place-items-center rounded-md bg-subtle text-fg-secondary lg:grid">
                <Icon name="smartphone" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-fg">{s.device ?? "Dispositivo desconhecido"}</p>
                <p className={`text-xs ${s.current ? "text-normal-fg" : "text-fg-secondary"}`}>
                  {s.current ? "Este dispositivo · ativo agora" : `Último acesso ${timeAgo(s.last_used_at)}`}
                </p>
              </div>
              {s.current ? (
                <span className="inline-flex h-7 items-center gap-1.5 rounded-full bg-normal-bg px-2.5 text-xs font-medium text-normal-fg">
                  <Icon name="circle-check" size={14} />
                  Esta sessão
                </span>
              ) : (
                <Button
                  variant="outline"
                  onClick={() => end(s.id)}
                  loading={busy === s.id}
                  aria-label={`Encerrar ${s.device ?? "sessão"}`}
                >
                  <Icon name="log-out" size={16} />
                  Encerrar
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {others.length > 0 && (
        <div className="flex lg:justify-end">
          <Button variant="danger" onClick={endOthers} loading={busy === "others"}>
            <Icon name="log-out" size={16} />
            Sair de todos os outros dispositivos
          </Button>
        </div>
      )}
    </Card>
  );
}

export function SecurityPage() {
  return (
    <>
      <PasswordCard />
      <MfaCard />
      <SessionsCard />
    </>
  );
}
