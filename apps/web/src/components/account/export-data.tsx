"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { Card, useAccount } from "@/components/account/account-shell";
import { DeleteAccountDialog } from "@/components/account/delete-account";
import { Alert, Button, PasswordField } from "@/components/ui/controls";
import { Icon } from "@/components/ui/icon";
import { exportLink, getExports, requestExport, type ExportItem, type Exports } from "@/lib/api/account";
import { genericMessage } from "@/lib/api/problems";
import { formatBytes } from "@/lib/documents/labels";
import { formatDate, formatDayTime } from "@/lib/format";

/* "Seus dados" em Privacidade (Fase 6, PR 3, D1), com os estados do Penpot: Privacidade / Exportar / Confirmar,
   Preparando, Pronta e Expirada. O worker prepara o ZIP; enquanto isso a tela consulta a lista a cada 5 s. */

const POLL_MS = 5000;
const ACTIVE = new Set(["pending", "building"]);
const FAILED: Record<string, string> = {
  too_large: "Seus dados passam do tamanho máximo de uma exportação (1 GB). Escreva para o suporte e enviamos de outro jeito.",
  timeout: "Não foi possível preparar a exportação. Peça de novo.",
  no_key: "Não foi possível preparar a exportação. Peça de novo.",
};

const OUTLINE_LINK =
  "inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-full border border-line-strong bg-surface px-4 text-sm font-semibold text-fg hover:bg-subtle lg:rounded-md";

/** Diálogo de confirmação com a senha (Penpot: Privacidade / Exportar / Confirmar). */
function ExportDialog({
  open,
  onCancel,
  onDone,
}: {
  open: boolean;
  onCancel: () => void;
  onDone: (created: ExportItem | null) => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [password, setPassword] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (open && !ref.current?.open) ref.current?.showModal();
    if (!open && ref.current?.open) ref.current.close();
  }, [open]);

  function close() {
    setPassword("");
    setFieldError(null);
    setError(null);
    onCancel();
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setFieldError(null);
    setError(null);
    if (!password) return setFieldError("Digite a sua senha.");
    setBusy(true);
    const r = await requestExport(password);
    setBusy(false);
    if (r.ok || r.problem.code === "export_in_progress") {
      setPassword("");
      return onDone(r.ok ? r.data : null);
    }
    if (r.problem.code === "invalid_current_password") return setFieldError("Senha incorreta.");
    if (r.problem.code === "export_rate_limited")
      return setError("Você já pediu uma exportação há pouco. Dá para pedir outra uma hora depois do último pedido.");
    setError(genericMessage(r.problem));
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby="exportar-titulo"
      onCancel={close}
      className="m-auto w-[min(520px,calc(100vw-2rem))] rounded-2xl bg-surface p-7 text-fg shadow-xl backdrop:bg-[var(--hb-color-ink-950)]/60"
    >
      {open && (
        <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
          <span className="grid size-16 place-items-center rounded-full bg-brand-subtle text-brand">
            <Icon name="download" size={28} />
          </span>
          <h2 id="exportar-titulo" className="text-xl font-bold">
            Exportar todos os seus dados?
          </h2>
          <ul className="flex flex-col gap-3 text-sm text-fg-secondary">
            <li className="flex gap-2.5">
              <Icon name="lock" size={16} className="mt-0.5 shrink-0" />
              Um arquivo ZIP com seus dados em JSON e os PDFs originais, para guardar ou levar a outro serviço.
            </li>
            <li className="flex gap-2.5">
              <Icon name="calendar" size={16} className="mt-0.5 shrink-0" />
              Fica pronto em alguns minutos. Avisamos por e-mail, sem nenhum dado no texto.
            </li>
            <li className="flex gap-2.5">
              <Icon name="x" size={16} className="mt-0.5 shrink-0" />O arquivo fica disponível por 24 horas e depois é apagado.
              Cada download usa um link que vale uma vez.
            </li>
          </ul>
          {error && <Alert tone="error">{error}</Alert>}
          <PasswordField
            label="Confirme com a sua senha"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={fieldError ?? undefined}
          />
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button type="button" variant="outline" onClick={close}>
              Cancelar
            </Button>
            <Button type="submit" variant="solid" loading={busy}>
              Preparar exportação
            </Button>
          </div>
        </form>
      )}
    </dialog>
  );
}

function describe(latest: ExportItem | undefined): { text: string; tone?: "error" } {
  if (!latest) return { text: "Você tem direito a uma cópia e à exclusão dos seus dados (LGPD)." };
  if (ACTIVE.has(latest.status))
    return {
      text: "Preparando seus dados em JSON e os PDFs originais. Avisamos por e-mail quando estiver pronta; você pode sair desta tela.",
    };
  if (latest.status === "ready" && latest.expires_at) {
    const size = latest.size_bytes ? ` de ${formatBytes(latest.size_bytes)}` : "";
    return {
      text: `Sua exportação está pronta: 1 arquivo ZIP${size}. Fica disponível até ${formatDayTime(latest.expires_at)}.`,
    };
  }
  if (latest.status === "expired")
    return {
      text: `A exportação de ${formatDate(latest.created_at)} expirou e o arquivo foi apagado. Peça outra quando quiser.`,
    };
  return { text: FAILED[latest.fail_reason ?? ""] ?? FAILED.timeout, tone: "error" };
}

/** Cartão "Seus dados": exportar, relatório para a consulta e excluir a conta. */
export function YourDataCard({ onChange }: { onChange: () => void }) {
  const [data, setData] = useState<Exports | null>(null);
  const [asking, setAsking] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const { me } = useAccount();
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);

  const load = useCallback(async () => {
    const r = await getExports();
    if (r.ok) setData(r.data);
    else setError(genericMessage(r.problem));
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- carga inicial
    load();
  }, [load]);

  const latest = data?.items[0];
  const active = !!latest && ACTIVE.has(latest.status);
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(timer);
  }, [active, load]);
  // Ficou pronta enquanto a tela estava aberta: a atividade mostra o pedido e o download na hora.
  const wasActive = useRef(false);
  useEffect(() => {
    if (wasActive.current && !active) onChange();
    wasActive.current = active;
  }, [active, onChange]);

  async function download() {
    if (!latest) return;
    setError(null);
    setDownloading(true);
    const r = await exportLink(latest.id);
    setDownloading(false);
    if (r.ok) {
      window.location.assign(r.data.url);
      window.setTimeout(onChange, 1500); // o download entra na atividade
      return;
    }
    if (r.problem.code === "export_expired" || r.problem.code === "export_not_ready") return load();
    setError(genericMessage(r.problem));
  }

  const ready = latest?.status === "ready";
  const status = data ? describe(latest) : null;
  const waitUntil = data?.next_allowed_at && !active && !ready ? data.next_allowed_at : null;

  return (
    <Card
      title="Seus dados"
      description={status && !status.tone ? status.text : "Você tem direito a uma cópia e à exclusão dos seus dados (LGPD)."}
    >
      {status?.tone && <Alert tone="error">{status.text}</Alert>}
      {error && <Alert tone="error">{error}</Alert>}
      <div className="flex flex-wrap gap-2">
        {ready ? (
          <Button variant="solid" onClick={download} loading={downloading}>
            <Icon name="download" size={16} />
            Baixar exportação (ZIP)
          </Button>
        ) : (
          <Button variant="outline" onClick={() => setAsking(true)} disabled={!data || active || !!waitUntil} loading={active}>
            {!active && <Icon name="download" size={16} />}
            {active ? "Preparando a exportação…" : "Exportar meus dados"}
          </Button>
        )}
        <Link href="/relatorio" className={OUTLINE_LINK}>
          <Icon name="file-text" size={16} />
          Relatório para a consulta (PDF)
        </Link>
        <Button variant="danger" onClick={() => setDeleting(true)} className="lg:ml-auto">
          <Icon name="trash-2" size={16} />
          Excluir conta e dados
        </Button>
      </div>
      {waitUntil && (
        <p className="text-xs text-fg-secondary">Dá para pedir outra exportação a partir de {formatDayTime(waitUntil)}.</p>
      )}
      <DeleteAccountDialog
        open={deleting}
        mfa={me.mfa_enabled}
        onCancel={() => setDeleting(false)}
        onExportFirst={() => {
          setDeleting(false);
          if (ready) return void download();
          if (!active && !waitUntil) setAsking(true);
        }}
      />
      <ExportDialog
        open={asking}
        onCancel={() => setAsking(false)}
        onDone={(created) => {
          setAsking(false);
          onChange();
          // O pedido devolvido já põe a tela em "Preparando" e liga a consulta; a lista pode ainda não mostrá-lo.
          if (created)
            setData((old) => ({ items: [created, ...(old?.items ?? [])], next_allowed_at: old?.next_allowed_at ?? null }));
          else load();
        }}
      />
    </Card>
  );
}
