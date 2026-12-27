"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type DragEvent, type ReactNode, type RefObject } from "react";

import { AppShell } from "@/components/account/account-shell";
import { Button } from "@/components/ui/controls";
import { Icon, type IconName } from "@/components/ui/icon";
import { getConsents } from "@/lib/api/account";
import {
  deleteDocument,
  documentLink,
  getDocument,
  getUsage,
  listDocuments,
  type DocumentItem,
  type Usage,
} from "@/lib/api/documents";
import { genericMessage } from "@/lib/api/problems";
import { followEvents } from "@/lib/documents/events";
import { documentMeta, documentStatus, formatBytes, type ChipKind } from "@/lib/documents/labels";
import { useUploads, type UploadItem, type UploadState } from "@/lib/documents/use-uploads";
import { formatDate } from "@/lib/format";

/* Tela Documentos (Penpot: Documentos, Documentos / Enviando, Vazio, Envio bloqueado e Excluir). O PDF vai do
   navegador direto ao armazenamento; a lista acompanha a verificação pelos eventos em tempo real. */

const CHIP: Record<ChipKind, { className: string; icon?: IconName }> = {
  progress: { className: "bg-brand-subtle text-brand", icon: "activity" },
  ok: { className: "bg-normal-bg text-normal-fg", icon: "circle-check" },
  warn: { className: "bg-attention-bg text-attention-fg", icon: "info" },
  error: { className: "bg-critical-bg text-critical-fg", icon: "octagon-alert" },
  neutral: { className: "bg-subtle text-fg-secondary", icon: "clock" },
};

function Chip({ kind, children }: { kind: ChipKind; children: ReactNode }) {
  const { className, icon } = CHIP[kind];
  return (
    <span className={`inline-flex h-7 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-semibold ${className}`}>
      {icon && <Icon name={icon} size={14} />}
      {children}
    </span>
  );
}

const UPLOAD_VIEW: Record<UploadState, { kind: ChipKind; label: string }> = {
  queued: { kind: "neutral", label: "Na fila" },
  hashing: { kind: "progress", label: "Preparando" },
  uploading: { kind: "progress", label: "Enviando" },
  verifying: { kind: "progress", label: "Verificando" },
  stored: { kind: "ok", label: "Guardado" },
  rejected: { kind: "error", label: "Recusado" },
  duplicate: { kind: "warn", label: "Já enviado" },
  failed: { kind: "error", label: "Falhou" },
  blocked: { kind: "error", label: "Não enviado" },
};

function uploadDetail(item: UploadItem): string {
  switch (item.state) {
    case "queued":
      return "Começa quando um envio terminar";
    case "hashing":
      return "Preparando o arquivo";
    case "uploading":
      return `${Math.round(item.progress * 100)}%`;
    case "verifying":
      return "Conferindo o arquivo e procurando vírus";
    case "stored":
      return "Criptografado e visível só para você";
    default:
      return item.detail ?? "";
  }
}

function FileIcon({ error }: { error?: boolean }) {
  return (
    <span
      className={`grid size-10 shrink-0 place-items-center rounded-lg ${error ? "bg-critical-bg text-critical-fg" : "bg-brand-subtle text-brand"}`}
    >
      <Icon name="file-text" size={20} />
    </span>
  );
}

function IconButton({ icon, label, onClick, disabled }: { icon: IconName; label: string; onClick: () => void; disabled?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={label}
      className="grid size-touch shrink-0 place-items-center rounded-md border border-line bg-surface text-fg hover:bg-subtle disabled:opacity-50"
    >
      <Icon name={icon} size={16} />
    </button>
  );
}

function UploadRow({ item, onCancel, onRetry }: { item: UploadItem; onCancel: () => void; onRetry: () => void }) {
  const view = UPLOAD_VIEW[item.state];
  const error = item.state === "rejected" || item.state === "failed" || item.state === "blocked";
  const busy = item.state === "queued" || item.state === "hashing" || item.state === "uploading";
  return (
    <li className="flex items-center gap-3 border-t border-line px-5 py-4 lg:px-6">
      <FileIcon error={error} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold text-fg">{item.name}</p>
        <p className="text-xs text-fg-secondary">
          {item.size ? `PDF · ${formatBytes(item.size)}` : "PDF"}
          {item.pages ? ` · ${item.pages} pág.` : ""}
        </p>
        <div className="mt-2 flex flex-wrap items-center gap-2 lg:hidden">
          <Chip kind={view.kind}>{view.label}</Chip>
          <span className="text-xs text-fg-secondary">{uploadDetail(item)}</span>
        </div>
        {item.state === "uploading" && (
          <div
            role="progressbar"
            aria-label={`Envio de ${item.name}`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(item.progress * 100)}
            className="mt-2 h-1.5 w-full max-w-[318px] overflow-hidden rounded-full bg-subtle lg:hidden"
          >
            <div className="h-full rounded-full bg-brand" style={{ width: `${item.progress * 100}%` }} />
          </div>
        )}
      </div>
      <div className="hidden w-[440px] shrink-0 flex-col gap-2 lg:flex">
        <div className="flex items-center gap-2">
          <Chip kind={view.kind}>{view.label}</Chip>
          <span className="truncate text-xs text-fg-secondary">{uploadDetail(item)}</span>
        </div>
        {item.state === "uploading" && (
          <div aria-hidden="true" className="h-1.5 w-[200px] overflow-hidden rounded-full bg-subtle">
            <div className="h-full rounded-full bg-brand" style={{ width: `${item.progress * 100}%` }} />
          </div>
        )}
      </div>
      <div className="flex w-11 shrink-0 justify-end">
        {item.state === "failed" ? (
          <IconButton icon="refresh-cw" label={`Tentar enviar ${item.name} de novo`} onClick={onRetry} />
        ) : item.state === "verifying" || item.state === "stored" ? null : (
          <IconButton icon="x" label={busy ? `Cancelar o envio de ${item.name}` : `Tirar ${item.name} da lista`} onClick={onCancel} />
        )}
      </div>
    </li>
  );
}

function summary(items: UploadItem[]): string {
  const count = (states: UploadState[]) => items.filter((i) => states.includes(i.state)).length;
  const parts = [`${items.length} ${items.length === 1 ? "arquivo" : "arquivos"}`];
  const sending = count(["hashing", "uploading"]);
  const queued = count(["queued"]);
  const checking = count(["verifying"]);
  const stored = count(["stored"]);
  if (sending) parts.push(`${sending} enviando`);
  if (queued) parts.push(`${queued} na fila`);
  if (checking) parts.push(`${checking} verificando`);
  if (stored) parts.push(`${stored} ${stored === 1 ? "guardado" : "guardados"}`);
  return parts.join(" · ");
}

function DeleteDialog({ doc, busy, onCancel, onConfirm }: { doc: DocumentItem | null; busy: boolean; onCancel: () => void; onConfirm: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (doc && !ref.current?.open) ref.current?.showModal();
    if (!doc && ref.current?.open) ref.current.close();
  }, [doc]);
  return (
    <dialog
      ref={ref}
      aria-labelledby="excluir-titulo"
      onCancel={onCancel}
      className="m-auto w-[min(520px,calc(100vw-2rem))] rounded-2xl bg-surface p-6 text-fg shadow-xl backdrop:bg-[var(--hb-color-ink-950)]/60"
    >
      {doc && (
        <div className="flex flex-col gap-4">
          <span className="grid size-12 place-items-center rounded-xl bg-attention-bg text-attention-fg">
            <Icon name="octagon-alert" size={24} />
          </span>
          <h2 id="excluir-titulo" className="text-xl font-bold break-words">
            Excluir {doc.filename}?
          </h2>
          <ul className="flex flex-col gap-2 text-sm text-fg-secondary">
            <li className="flex gap-2">
              <Icon name="trash-2" size={16} className="mt-0.5" />O arquivo original é apagado do armazenamento e não pode ser recuperado.
            </li>
            <li className="flex gap-2">
              <Icon name="info" size={16} className="mt-0.5" />
              Os resultados lidos deste exame saem do Resumo e das Tendências.
            </li>
            <li className="flex gap-2">
              <Icon name="shield-check" size={16} className="mt-0.5" />A exclusão fica registrada na atividade da conta, sem o nome do arquivo.
            </li>
          </ul>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button variant="outline" onClick={onCancel}>
              Cancelar
            </Button>
            <Button variant="danger" onClick={onConfirm} loading={busy}>
              Excluir documento
            </Button>
          </div>
        </div>
      )}
    </dialog>
  );
}

function DocumentRow({ doc, onView, onDownload, onDelete }: { doc: DocumentItem; onView: () => void; onDownload: () => void; onDelete: () => void }) {
  const status = documentStatus(doc);
  const stored = doc.status === "stored";
  return (
    <li className="flex flex-col gap-3 border-t border-line px-5 py-4 lg:grid lg:grid-cols-[minmax(0,1fr)_130px_minmax(0,330px)_140px] lg:items-center lg:gap-4 lg:px-6">
      <div className="flex min-w-0 items-center gap-3">
        <FileIcon error={status.kind === "error"} />
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-fg">{doc.filename}</p>
          <p className="text-xs text-fg-secondary">{documentMeta(doc)}</p>
        </div>
      </div>
      <p className="text-sm text-fg-secondary">
        <span className="lg:hidden">Enviado em </span>
        {formatDate(doc.created_at)}
      </p>
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <Chip kind={status.kind}>{status.label}</Chip>
        <span className="text-xs text-fg-secondary">{status.detail}</span>
      </div>
      <div className="flex gap-1 lg:justify-end">
        {stored && <IconButton icon="eye" label={`Ver ${doc.filename}`} onClick={onView} />}
        {stored && <IconButton icon="download" label={`Baixar ${doc.filename}`} onClick={onDownload} />}
        <IconButton icon="trash-2" label={`Excluir ${doc.filename}`} onClick={onDelete} />
      </div>
    </li>
  );
}

const STEPS: { icon: IconName; title: string; text: string }[] = [
  { icon: "upload-cloud", title: "1. Envio", text: "O PDF é criptografado e guardado só para você." },
  { icon: "sparkles", title: "2. Leitura", text: "A IA extrai analitos, valores e referências." },
  { icon: "circle-check", title: "3. Revisão", text: "Você confirma valores com baixa confiança." },
];

/** Moldura e botão do topo. O conteúdo só monta depois de a moldura recuperar a sessão: nada pede a API antes. */
export function DocumentsPage() {
  const input = useRef<HTMLInputElement>(null);
  const [blocked, setBlocked] = useState(false);
  return (
    <AppShell
      title="Documentos"
      subtitle="Envie PDFs de exames de qualquer laboratório. Você revisa os resultados extraídos."
      action={
        <Button variant="solid" onClick={() => input.current?.click()} disabled={blocked} className="h-12 px-5 text-md">
          <Icon name="upload-cloud" />
          Selecionar arquivos
        </Button>
      }
    >
      <DocumentsContent input={input} onBlocked={setBlocked} />
    </AppShell>
  );
}

// Sem o fluxo de eventos (rede ruim, proxy que corta), a tela também consulta o que ainda está em verificação.
const POLL_MS = 5000;

function DocumentsContent({
  input,
  onBlocked,
}: {
  input: RefObject<HTMLInputElement | null>;
  onBlocked: (blocked: boolean) => void;
}) {
  const [docs, setDocs] = useState<DocumentItem[] | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [blocked, setBlocked] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [deleting, setDeleting] = useState<DocumentItem | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  const upsert = useCallback((doc: DocumentItem) => {
    setDocs((all) => {
      if (!all) return all;
      const at = all.findIndex((d) => d.id === doc.id);
      if (at === -1) return [doc, ...all];
      const next = [...all];
      next[at] = doc;
      return next;
    });
  }, []);

  const uploads = useUploads({
    limits: { maxBytes: usage?.max_upload_bytes ?? 20 * 1024 * 1024, maxBatch: usage?.max_pending ?? 20 },
    onDocument: upsert,
  });
  const { update } = uploads;

  const refresh = useCallback(
    async (id: string) => {
      const fresh = await getDocument(id);
      if (!fresh.ok) return;
      upsert(fresh.data);
      update(fresh.data);
      if (fresh.data.status === "stored" || fresh.data.status === "rejected") {
        const use = await getUsage();
        if (use.ok) setUsage(use.data);
      }
    },
    [update, upsert],
  );

  const load = useCallback(async () => {
    const [list, use, consents] = await Promise.all([listDocuments(), getUsage(), getConsents()]);
    if (list.ok) setDocs(list.data.documents);
    else setError(genericMessage(list.problem));
    if (use.ok) setUsage(use.data);
    if (consents.ok) {
      const off = !consents.data.consents.find((c) => c.type === "health_data")?.active;
      setBlocked(off);
      onBlocked(off);
    }
  }, [onBlocked]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- carga inicial da lista
    void load();
  }, [load]);

  // Progresso em tempo real: cada evento traz só o id; o estado novo vem da API.
  useEffect(() => {
    const stop = followEvents({ onEvent: (event) => void refresh(event.document_id), onResync: () => void load() });
    return stop;
  }, [load, refresh]);

  const checkingKey = (docs ?? [])
    .filter((d) => d.status === "uploaded" || d.status === "scanning")
    .map((d) => d.id)
    .join(",");
  useEffect(() => {
    if (!checkingKey) return;
    const timer = setInterval(() => checkingKey.split(",").forEach((id) => void refresh(id)), POLL_MS);
    return () => clearInterval(timer);
  }, [checkingKey, refresh]);

  function pick(files: FileList | null) {
    if (!files || blocked) return;
    uploads.add(Array.from(files));
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    pick(event.dataTransfer.files);
  }

  async function view(doc: DocumentItem) {
    // A aba abre já no clique (senão o navegador a bloqueia); o endereço chega depois que a API cria o link.
    const tab = window.open("", "_blank");
    const link = await documentLink(doc.id, "inline");
    if (!link.ok) {
      tab?.close();
      return setError(genericMessage(link.problem));
    }
    if (tab) {
      tab.opener = null;
      tab.location.href = link.data.url;
    } else window.location.assign(link.data.url);
  }

  async function download(doc: DocumentItem) {
    const link = await documentLink(doc.id, "attachment");
    if (link.ok) window.location.assign(link.data.url);
    else setError(genericMessage(link.problem));
  }

  async function confirmDelete() {
    if (!deleting) return;
    setDeleteBusy(true);
    const r = await deleteDocument(deleting.id);
    setDeleteBusy(false);
    if (!r.ok && r.problem.status !== 404) return setError(genericMessage(r.problem));
    setDocs((all) => all?.filter((d) => d.id !== deleting.id) ?? all);
    setDeleting(null);
    const use = await getUsage();
    if (use.ok) setUsage(use.data);
  }

  return (
    <>
      <input
        ref={input}
        type="file"
        accept="application/pdf,.pdf"
        multiple
        hidden
        onChange={(e) => {
          pick(e.target.files);
          e.target.value = ""; // permite escolher o mesmo arquivo de novo
        }}
        aria-hidden="true"
        tabIndex={-1}
      />
      {error && (
        <div role="alert" className="rounded-xl border border-critical-solid bg-critical-bg px-4 py-3 text-sm text-critical-fg">
          {error}
        </div>
      )}
      {uploads.notice && (
        <div role="status" className="rounded-xl bg-attention-bg px-4 py-3 text-sm text-attention-fg">
          {uploads.notice}
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_348px] lg:gap-6">
        <section
          aria-label="Enviar exames"
          onDragOver={(e) => {
            e.preventDefault();
            if (!blocked) setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={`flex flex-col items-center justify-center gap-3 rounded-2xl border-2 border-dashed px-6 py-8 text-center lg:min-h-[260px] ${
            blocked ? "border-line-strong bg-subtle" : dragging ? "border-brand bg-brand-subtle" : "border-brand bg-brand-subtle/60"
          }`}
        >
          <span className="grid size-16 place-items-center rounded-full bg-surface text-brand shadow-sm">
            <Icon name="upload-cloud" size={26} />
          </span>
          {blocked ? (
            <>
              <h2 className="text-lg font-semibold text-fg">Envio pausado</h2>
              <p className="max-w-[520px] text-sm text-fg-secondary">
                Você revogou o consentimento para tratar dados de saúde. Para enviar exames, aceite de novo em Privacidade.
              </p>
              <Link
                href="/perfil/privacidade"
                className="inline-flex min-h-touch items-center rounded-full border border-line bg-surface px-4 text-sm font-semibold text-brand hover:bg-subtle"
              >
                Ir para Privacidade
              </Link>
            </>
          ) : (
            <>
              <h2 className="text-lg font-semibold text-fg">
                <span className="hidden lg:inline">Arraste seus PDFs de exames aqui</span>
                <span className="lg:hidden">Enviar PDFs de exames</span>
              </h2>
              <p className="text-sm text-fg-secondary">
                <span className="hidden lg:inline">ou clique para selecionar · </span>PDF até 20 MB · vários arquivos de uma vez
              </p>
              <Button variant="solid" onClick={() => input.current?.click()} className="h-12 px-5 text-md lg:hidden">
                Selecionar arquivos
              </Button>
              <button
                type="button"
                onClick={() => input.current?.click()}
                className="hidden min-h-touch rounded-full border border-line bg-surface px-4 text-sm font-semibold text-brand hover:bg-subtle lg:inline-flex lg:items-center"
              >
                Escolher PDFs
              </button>
            </>
          )}
        </section>
        <section className="hidden flex-col gap-4 rounded-2xl border border-line bg-surface p-6 lg:flex">
          <h2 className="text-lg font-semibold text-fg">Como funciona</h2>
          <ol className="flex flex-col gap-4">
            {STEPS.map((s) => (
              <li key={s.title} className="flex gap-3">
                <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-brand-subtle text-brand">
                  <Icon name={s.icon} size={18} />
                </span>
                <span>
                  <span className="block text-sm font-medium text-fg">{s.title}</span>
                  <span className="block text-xs text-fg-secondary">{s.text}</span>
                </span>
              </li>
            ))}
          </ol>
        </section>
      </div>

      {uploads.items.length > 0 && (
        <section aria-labelledby="envio-titulo" className="overflow-hidden rounded-2xl border border-line bg-surface">
          <div className="flex items-start justify-between gap-4 px-5 py-4 lg:px-6">
            <div>
              <h2 id="envio-titulo" className="text-md font-semibold text-fg">
                Envio em andamento
              </h2>
              <p className="text-xs text-fg-secondary" aria-live="polite">
                {summary(uploads.items)}
              </p>
            </div>
            <Button variant="outline" onClick={uploads.clearFinished}>
              Limpar concluídos
            </Button>
          </div>
          <ul>
            {uploads.items.map((item) => (
              <UploadRow
                key={item.key}
                item={item}
                onCancel={() => void uploads.cancel(item.key)}
                onRetry={() => void uploads.retry(item.key)}
              />
            ))}
          </ul>
          <Footer usage={usage} />
        </section>
      )}

      <section aria-labelledby="meus-titulo" className="overflow-hidden rounded-2xl border border-line bg-surface">
        <div className="px-5 py-4 lg:px-6">
          <h2 id="meus-titulo" className="text-md font-semibold text-fg">
            Meus documentos
          </h2>
          <p className="text-xs text-fg-secondary">
            {docs === null ? "Carregando…" : docs.length ? `${docs.length} ${docs.length === 1 ? "arquivo" : "arquivos"}` : "Nenhum arquivo ainda"}
          </p>
        </div>
        {docs && docs.length === 0 && (
          <div className="flex flex-col items-center gap-2 border-t border-line px-6 py-12 text-center">
            <span className="grid size-16 place-items-center rounded-full bg-brand-subtle text-brand">
              <Icon name="upload-cloud" size={26} />
            </span>
            <h3 className="text-md font-semibold text-fg">Seus exames aparecem aqui</h3>
            <p className="text-sm text-fg-secondary">Envie o primeiro PDF na área acima. Ele fica criptografado e visível só para você.</p>
          </div>
        )}
        {docs && docs.length > 0 && (
          <>
            <div
              aria-hidden="true"
              className="hidden border-t border-line bg-subtle px-6 py-3 text-xs font-semibold tracking-wider text-fg-secondary lg:grid lg:grid-cols-[minmax(0,1fr)_130px_minmax(0,330px)_140px] lg:gap-4"
            >
              <span>ARQUIVO</span>
              <span>ENVIADO EM</span>
              <span>ESTADO</span>
              <span className="text-right">AÇÕES</span>
            </div>
            <ul aria-label="Meus documentos">
              {docs.map((doc) => (
                <DocumentRow
                  key={doc.id}
                  doc={doc}
                  onView={() => void view(doc)}
                  onDownload={() => void download(doc)}
                  onDelete={() => setDeleting(doc)}
                />
              ))}
            </ul>
          </>
        )}
        <Footer usage={usage} />
      </section>
      <DeleteDialog doc={deleting} busy={deleteBusy} onCancel={() => setDeleting(null)} onConfirm={() => void confirmDelete()} />
    </>
  );
}

function Footer({ usage }: { usage: Usage | null }) {
  return (
    <p className="flex items-center gap-2 border-t border-line px-5 py-4 text-xs text-fg-secondary lg:px-6">
      <Icon name="shield-check" size={14} className="text-brand" />
      {usage
        ? `PDF de até ${formatBytes(usage.max_upload_bytes)} e ${usage.max_pages} páginas, até ${usage.max_pending} por vez. Espaço usado: ${usage.documents} de ${usage.max_documents} documentos · ${formatBytes(usage.bytes)} de ${formatBytes(usage.max_bytes)}.`
        : "Os arquivos ficam criptografados e podem ser excluídos a qualquer momento."}
    </p>
  );
}
