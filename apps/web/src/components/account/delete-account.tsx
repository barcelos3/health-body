"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { Button, PasswordField, TextField } from "@/components/ui/controls";
import { Icon } from "@/components/ui/icon";
import { deleteAccount } from "@/lib/api/account";
import { genericMessage } from "@/lib/api/problems";
import { clearSession } from "@/lib/api/session";

/* Excluir a conta (Fase 6, PR 5, D2), em dois passos como no Penpot: Privacidade / Excluir conta / Passo 1 (o que é
   apagado, o que fica nos backups, "Exportar meus dados antes") e Passo 2 (senha, código e digitar EXCLUIR). Os erros
   ficam nos campos, como nas telas de senha e de código da Fase 1. Excluída, a sessão some e a tela vai para
   /conta-excluida. */

const WORD = "EXCLUIR";

type Errors = { password?: string; code?: string; word?: string; form?: string };

export function DeleteAccountDialog({
  open,
  mfa,
  onCancel,
  onExportFirst,
}: {
  open: boolean;
  mfa: boolean;
  onCancel: () => void;
  onExportFirst: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const router = useRouter();
  const [step, setStep] = useState<1 | 2>(1);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [word, setWord] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (open && !ref.current?.open) ref.current?.showModal();
    if (!open && ref.current?.open) ref.current.close();
  }, [open]);

  function reset() {
    setStep(1);
    setPassword("");
    setCode("");
    setWord("");
    setErrors({});
  }

  function cancel() {
    reset();
    onCancel();
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    const found: Errors = {};
    if (!password) found.password = "Digite a sua senha.";
    if (mfa && !code.trim()) found.code = "Digite o código do app ou um código de recuperação.";
    if (word.trim().toUpperCase() !== WORD) found.word = `Digite ${WORD} para confirmar.`;
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    const value = code.trim();
    const factor = !mfa
      ? {}
      : /^\d{6}$/.test(value.replace(/\s/g, ""))
        ? { code: value.replace(/\s/g, "") }
        : { recovery_code: value };
    const r = await deleteAccount(password, factor);
    if (r.ok) {
      ref.current?.close(); // fecha o modal antes de sair: um <dialog> aberto deixa a página seguinte inerte
      clearSession();
      router.replace("/conta-excluida");
      return;
    }
    setBusy(false);
    const p = r.problem;
    if (p.code === "invalid_current_password") return setErrors({ password: "Senha incorreta." });
    if (p.code === "invalid_code" || p.code === "mfa_required") return setErrors({ code: "Código incorreto. Confira no app." });
    setErrors({ form: genericMessage(p) });
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby="excluir-titulo"
      onCancel={cancel}
      className="m-auto w-[min(520px,calc(100vw-2rem))] rounded-2xl bg-surface p-7 text-fg shadow-xl backdrop:bg-[var(--hb-color-ink-950)]/60"
    >
      {open && (
        <div className="flex flex-col gap-4">
          <span className="grid size-16 place-items-center rounded-full bg-critical-bg text-critical-fg">
            <Icon name="octagon-alert" size={28} />
          </span>
          {step === 1 ? (
            <>
              <h2 id="excluir-titulo" className="text-xl font-bold">
                Excluir sua conta e todos os dados?
              </h2>
              <ul className="flex flex-col gap-3 text-sm text-fg-secondary">
                <li className="flex gap-2.5">
                  <Icon name="lock" size={16} className="mt-0.5 shrink-0" />
                  Apagamos exames, resultados, notas, insights e os PDFs. Não dá para desfazer.
                </li>
                <li className="flex gap-2.5">
                  <Icon name="calendar" size={16} className="mt-0.5 shrink-0" />
                  Cópias de segurança guardam o resto por até 30 dias. Os PDFs ficam ilegíveis na hora.
                </li>
                <li className="flex gap-2.5">
                  <Icon name="x" size={16} className="mt-0.5 shrink-0" />
                  Você sai de todos os aparelhos e recebe um e-mail confirmando a exclusão.
                </li>
              </ul>
              <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                <Button type="button" variant="outline" onClick={cancel}>
                  Cancelar
                </Button>
                <Button type="button" variant="danger" onClick={() => setStep(2)}>
                  Continuar
                </Button>
              </div>
              <div className="flex justify-end">
                <Button
                  type="button"
                  variant="link"
                  onClick={() => {
                    reset();
                    onExportFirst();
                  }}
                >
                  Exportar meus dados antes
                </Button>
              </div>
            </>
          ) : (
            <form onSubmit={submit} noValidate className="flex flex-col gap-4">
              <h2 id="excluir-titulo" className="text-xl font-bold">
                Confirme a exclusão da conta
              </h2>
              {errors.form && (
                <p role="alert" className="rounded-md bg-critical-bg px-3.5 py-3 text-sm text-critical-fg">
                  {errors.form}
                </p>
              )}
              <PasswordField
                label="Sua senha"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                error={errors.password}
              />
              {mfa && (
                <TextField
                  label="Código do app autenticador"
                  icon="smartphone"
                  autoComplete="one-time-code"
                  hint="Ou um código de recuperação."
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  error={errors.code}
                />
              )}
              <TextField
                label={`Digite ${WORD} para confirmar`}
                icon="lock"
                autoComplete="off"
                autoCapitalize="characters"
                spellCheck={false}
                value={word}
                onChange={(e) => setWord(e.target.value)}
                error={errors.word}
              />
              <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                <Button type="button" variant="outline" onClick={() => setStep(1)}>
                  Voltar
                </Button>
                <Button type="submit" variant="danger-solid" loading={busy}>
                  Excluir conta para sempre
                </Button>
              </div>
            </form>
          )}
        </div>
      )}
    </dialog>
  );
}
