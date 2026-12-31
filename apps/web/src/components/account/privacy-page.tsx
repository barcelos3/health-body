"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Card } from "@/components/account/account-shell";
import { YourDataCard } from "@/components/account/export-data";
import { InsightsConsentDialog } from "@/components/analysis/insights-consent-dialog";
import { ConsentLink, consentVersion, type ConsentKind } from "@/components/consent/consent-text";
import { Alert, Button } from "@/components/ui/controls";
import { Icon, type IconName } from "@/components/ui/icon";
import {
  getAudit,
  getConsents,
  grantConsent,
  revokeConsent,
  type AuditCategory,
  type AuditItem,
  type Consents,
  type ConsentType,
} from "@/lib/api/account";
import { genericMessage } from "@/lib/api/problems";
import { formatDate, formatDayTime } from "@/lib/format";

type Status = { tone: "success" | "error"; text: string } | null;

const LABELS: Record<ConsentType, { title: string; purpose: string }> = {
  terms: { title: "Termos de uso", purpose: "" },
  health_data: { title: "Dados de saúde", purpose: "Guardar e analisar seus exames" },
  ai_processing: { title: "Leitura automática por IA", purpose: "Ler os resultados dos PDFs que você envia" },
  ai_insights: { title: "Insights da IA", purpose: "Explicações curtas sobre seus resultados" },
};

/** Nome no meio da frase ("Consentimento de insights da IA aceito."). */
function consentName(kind: ConsentType): string {
  return kind === "terms" ? "termos de uso" : REVOKE[kind].name;
}

/** Efeitos de revogar cada consentimento, no diálogo (Penpot: Revogar consentimento). */
const REVOKE: Record<Exclude<ConsentType, "terms">, { name: string; effects: { icon: IconName; text: string; strong?: boolean }[]; confirm: string }> = {
  health_data: {
    name: "dados de saúde",
    effects: [
      {
        icon: "circle-x",
        strong: true,
        text: "Você não poderá enviar nem analisar novos exames. A leitura automática e os insights da IA também são desligados, e os insights já escritos são apagados.",
      },
      { icon: "info", text: "Seus dados ficam guardados por 30 dias. Se você aceitar de novo nesse prazo, tudo volta." },
      { icon: "trash-2", text: "Depois de 30 dias, exames e resultados são excluídos para sempre." },
    ],
    confirm: "Revogar e manter por 30 dias",
  },
  ai_processing: {
    name: "leitura automática por IA",
    effects: [
      {
        icon: "info",
        text: "Os PDFs novos ficam guardados, sem leitura, até você ligar de novo. Os resultados já lidos continuam com você.",
      },
    ],
    confirm: "Revogar",
  },
  ai_insights: {
    name: "insights da IA",
    effects: [
      {
        icon: "trash-2",
        strong: true,
        text: "Os insights já escritos são apagados e a IA deixa de receber o resumo dos seus resultados.",
      },
      { icon: "info", text: "O estado de cada resultado, as tendências e os avisos de valor crítico continuam funcionando." },
    ],
    confirm: "Desligar e apagar insights",
  },
};

/** Nome de cada evento da auditoria na tela. Eventos sem nome aqui aparecem como "Outro evento de segurança". */
export const AUDIT_LABELS: Record<string, string> = {
  register: "Cadastro e consentimentos",
  email_verified: "E-mail confirmado",
  verification_resent: "Novo link de confirmação enviado",
  login: "Login",
  login_mfa_recovery: "Login com código de recuperação",
  login_failed: "Tentativa de login com senha errada",
  logout: "Saída da conta",
  logout_all: "Saída de todos os dispositivos",
  session_ended: "Sessão encerrada",
  sessions_ended_others: "Saída dos outros dispositivos",
  health_data_purged: "Dados de saúde apagados no fim do prazo de 30 dias",
  document_uploaded: "Laudo enviado",
  document_viewed: "Laudo visto",
  document_downloaded: "Laudo baixado",
  document_deleted: "Laudo excluído",
  document_read_requested: "Nova leitura do laudo pedida",
  exam_confirmed: "Exame confirmado",
  exam_corrected: "Exame corrigido",
  observation_corrected: "Resultado corrigido",
  refresh_reuse_detected: "Sessão encerrada por uso suspeito",
  export_requested: "Exportação dos dados pedida",
  export_downloaded: "Exportação dos dados baixada",
  password_reset_requested: "Pedido de nova senha",
  password_reset: "Senha redefinida pelo e-mail",
  password_changed: "Senha alterada",
  mfa_enroll_started: "Início da ativação da verificação em duas etapas",
  mfa_enabled: "Verificação em duas etapas ativada",
  mfa_disabled: "Verificação em duas etapas desativada",
  mfa_failed: "Código de verificação incorreto",
  mfa_recovery_regenerated: "Novos códigos de recuperação",
  consent_granted: "Consentimento aceito",
  consent_revoked: "Consentimento revogado",
  profile_updated: "Perfil de saúde atualizado",
  display_name_changed: "Nome alterado",
};

function auditLabel(item: AuditItem): string {
  const base = AUDIT_LABELS[item.action] ?? "Outro evento de segurança";
  if (item.detail) {
    const kind = item.detail.split("@")[0] as ConsentType;
    if (LABELS[kind]) return `${base} · ${LABELS[kind].title}`;
  }
  if (item.document) return `${base} · ${item.document}`;
  return item.device ? `${base} · ${item.device}` : base;
}

/** Diálogo de revogação (Penpot: Revogar consentimento). Dados de saúde mostram os efeitos e o prazo de 30 dias. */
function RevokeDialog({
  kind,
  onCancel,
  onConfirm,
  busy,
}: {
  kind: ConsentType | null;
  onCancel: () => void;
  onConfirm: () => void;
  busy: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (kind && !ref.current?.open) ref.current?.showModal();
    if (!kind && ref.current?.open) ref.current.close();
  }, [kind]);
  const health = kind === "health_data";
  const info = kind && kind !== "terms" ? REVOKE[kind] : null;
  return (
    <dialog
      ref={ref}
      aria-labelledby="revogar-titulo"
      onCancel={onCancel}
      className="m-auto w-[min(480px,calc(100vw-2rem))] rounded-2xl bg-surface p-6 text-fg shadow-xl backdrop:bg-[var(--hb-color-ink-950)]/60"
    >
      {info && (
        <div className="flex flex-col gap-4">
          <span className="grid size-12 place-items-center rounded-xl bg-critical-bg text-critical-fg">
            <Icon name="octagon-alert" size={24} />
          </span>
          <h2 id="revogar-titulo" className="text-xl font-bold">
            Revogar o consentimento de {info.name}?
          </h2>
          <ul className="flex flex-col gap-2 text-sm text-fg-secondary">
            {info.effects.map((e) => (
              <li key={e.text} className="flex gap-2">
                <Icon name={e.icon} size={16} className={`mt-0.5 ${e.strong ? "text-critical-fg" : ""}`} />
                {e.text}
              </li>
            ))}
          </ul>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button variant="outline" onClick={onCancel}>
              Cancelar
            </Button>
            <Button variant="danger-solid" onClick={onConfirm} loading={busy}>
              {info.confirm}
            </Button>
          </div>
          {health && (
            <p className="text-center text-xs text-fg-muted">
              Para apagar tudo agora, use “Excluir conta e dados” em Seus dados.
            </p>
          )}
        </div>
      )}
    </dialog>
  );
}

function ConsentsCard({ onChange }: { onChange: () => void }) {
  const [consents, setConsents] = useState<Consents | null>(null);
  const [status, setStatus] = useState<Status>(null);
  const [revoking, setRevoking] = useState<ConsentType | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  // Os insights pedem o diálogo do termo (Penpot: Insights / Consentimento) antes de ligar.
  const [askInsights, setAskInsights] = useState(false);
  const [insightsError, setInsightsError] = useState<string | null>(null);

  useEffect(() => {
    getConsents().then((r) => (r.ok ? setConsents(r.data) : setStatus({ tone: "error", text: genericMessage(r.problem) })));
  }, []);

  /** Aceita e devolve a mensagem de erro (ou null). */
  async function grant(kind: ConsentType): Promise<string | null> {
    setBusy(kind);
    const r = await grantConsent(kind, consentVersion(kind as ConsentKind));
    setBusy(null);
    if (r.ok) {
      setConsents(r.data);
      onChange();
      setStatus({ tone: "success", text: `Consentimento de ${consentName(kind)} aceito.` });
      return null;
    }
    return r.problem.code === "consent_required" ? "Aceite antes o uso dos dados de saúde." : genericMessage(r.problem);
  }

  async function accept(kind: ConsentType) {
    setStatus(null);
    if (kind === "ai_insights") {
      setInsightsError(null);
      return setAskInsights(true);
    }
    const error = await grant(kind);
    if (error) setStatus({ tone: "error", text: error });
  }

  async function acceptInsights() {
    const error = await grant("ai_insights");
    if (error) return setInsightsError(error);
    setAskInsights(false);
  }

  async function confirmRevoke() {
    if (!revoking) return;
    setBusy("revoke");
    const r = await revokeConsent(revoking);
    setBusy(null);
    const kind = revoking;
    setRevoking(null);
    if (r.ok) {
      setConsents(r.data);
      onChange();
      return setStatus({ tone: "success", text: `Consentimento de ${consentName(kind)} revogado.` });
    }
    setStatus({ tone: "error", text: genericMessage(r.problem) });
  }

  return (
    <Card title="Consentimentos" description="Você escolhe o que o Health Body pode fazer com seus dados. Pode mudar quando quiser.">
      {status && <Alert tone={status.tone}>{status.text}</Alert>}
      {!consents ? (
        <p role="status" className="text-sm text-fg-secondary">
          Carregando…
        </p>
      ) : (
        <ul className="flex flex-col border-t border-line">
          {consents.consents.map((c) => {
            const label = LABELS[c.type];
            const when = c.granted_at ? formatDate(c.granted_at) : null;
            const line = c.active
              ? c.type === "terms"
                ? `Aceito em ${when} · versão ${c.version}`
                : `${label.purpose} · aceito em ${when}`
              : c.revoked_at
                ? `${label.purpose} · revogado em ${formatDate(c.revoked_at)}`
                : `${label.purpose} · ainda não aceito`;
            return (
              <li
                key={c.type}
                className="flex flex-col gap-3 border-b border-line py-4 last:border-b-0 sm:flex-row sm:items-center"
              >
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-semibold text-fg">{label.title}</p>
                  <p className="text-xs text-fg-secondary">{line}</p>
                  {c.active && c.needs_reaccept && (
                    <p className="mt-1 text-xs font-medium text-attention-fg">Há uma versão nova deste texto. Leia e aceite de novo.</p>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-sm">
                    <ConsentLink kind={c.type as ConsentKind}>Ler</ConsentLink>
                  </span>
                  {c.active && c.needs_reaccept && (
                    <Button variant="solid" onClick={() => accept(c.type)} loading={busy === c.type}>
                      Aceitar versão nova
                    </Button>
                  )}
                  {c.active && c.revocable && (
                    <Button variant="outline" onClick={() => (setRevoking(c.type), setStatus(null))}>
                      Revogar
                    </Button>
                  )}
                  {!c.active && (
                    <Button variant="solid" onClick={() => accept(c.type)} loading={busy === c.type}>
                      Aceitar
                    </Button>
                  )}
                  <span
                    className={`inline-flex h-7 items-center gap-1.5 rounded-full px-2.5 text-xs font-semibold ${
                      c.active ? "bg-normal-bg text-normal-fg" : "bg-subtle text-fg-secondary"
                    }`}
                  >
                    <Icon name={c.active ? "circle-check" : "circle-x"} size={14} />
                    {c.active ? "Ativo" : "Inativo"}
                  </span>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {consents?.health_data_retained_until ? (
        <Alert tone="error">
          O consentimento de dados de saúde está revogado. Seus dados ficam guardados até{" "}
          {formatDate(consents.health_data_retained_until)} e depois são excluídos, a menos que você aceite de novo.
        </Alert>
      ) : (
        <p className="flex gap-2 rounded-md bg-subtle px-3.5 py-3 text-xs text-fg-secondary">
          <Icon name="info" size={16} />
          Se você revogar o consentimento de dados de saúde, não será possível enviar nem analisar exames. Seus dados ficam
          guardados por 30 dias e depois são excluídos, a menos que você volte a aceitar.
        </p>
      )}
      <RevokeDialog kind={revoking} busy={busy === "revoke"} onCancel={() => setRevoking(null)} onConfirm={confirmRevoke} />
      <InsightsConsentDialog
        open={askInsights}
        busy={busy === "ai_insights"}
        error={insightsError}
        onCancel={() => setAskInsights(false)}
        onAccept={acceptInsights}
      />
    </Card>
  );
}

const CATEGORY_CHIPS: { value: AuditCategory | null; label: string }[] = [
  { value: null, label: "Todos" },
  { value: "access", label: "Acessos" },
  { value: "documents", label: "Documentos" },
  { value: "privacy", label: "Privacidade" },
  { value: "security", label: "Segurança" },
];
const PERIODS = [
  { value: 7, label: "Últimos 7 dias" },
  { value: 30, label: "Últimos 30 dias" },
  { value: 90, label: "Últimos 90 dias" },
  { value: 0, label: "Todo o período" },
];

/** Atividade da conta com filtros (Fase 6, D8; Penpot: Privacidade / Atividade com filtros). */
function ActivityCard() {
  const [items, setItems] = useState<AuditItem[] | null>(null);
  const [next, setNext] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [category, setCategory] = useState<AuditCategory | null>(null);
  const [days, setDays] = useState(30);

  const load = useCallback(
    async (before?: number) => {
      setBusy(true);
      const r = await getAudit(before, 10, { category: category ?? undefined, days: days || undefined });
      setBusy(false);
      if (!r.ok) return setError(genericMessage(r.problem));
      setError(null);
      setItems((old) => (before ? [...(old ?? []), ...r.data.items] : r.data.items));
      setNext(r.data.next_before ?? null);
    },
    [category, days],
  );

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- carga inicial e a cada filtro
    load();
  }, [load]);

  return (
    <Card
      title="Atividade da conta"
      description="Acessos, documentos, privacidade e segurança. Se algum evento não for seu, troque a senha."
    >
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filtrar a atividade">
        {CATEGORY_CHIPS.map((c) => {
          const on = category === c.value;
          return (
            <button
              key={c.label}
              type="button"
              aria-pressed={on}
              onClick={() => setCategory(c.value)}
              className={`h-11 rounded-full border px-4 text-sm font-medium transition-colors ${
                on ? "border-brand bg-brand-subtle text-brand" : "border-line-strong bg-surface text-fg hover:bg-subtle"
              }`}
            >
              {c.label}
            </button>
          );
        })}
        <label className="sr-only" htmlFor="atividade-periodo">
          Período
        </label>
        <select
          id="atividade-periodo"
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
          className="h-11 rounded-full border border-line-strong bg-surface px-4 text-sm text-fg"
        >
          {PERIODS.map((p) => (
            <option key={p.value} value={p.value}>
              {p.label}
            </option>
          ))}
        </select>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      {!items ? (
        <p role="status" className="text-sm text-fg-secondary">
          Carregando…
        </p>
      ) : items.length === 0 ? (
        <p role="status" className="border-t border-line pt-4 text-sm text-fg-secondary">
          Nenhum evento com estes filtros.
        </p>
      ) : (
        <ol className="flex flex-col border-t border-line" aria-busy={busy}>
          {items.map((e) => (
            <li key={e.id} className="flex items-center justify-between gap-3 border-b border-line py-3 last:border-b-0">
              <span className="flex min-w-0 items-center gap-2.5 text-sm text-fg">
                <Icon name="shield-check" size={16} className="shrink-0 text-fg-secondary" />
                <span className="min-w-0 break-words">{auditLabel(e)}</span>
              </span>
              <time dateTime={e.at} className="shrink-0 text-xs text-fg-secondary">
                {formatDayTime(e.at)}
              </time>
            </li>
          ))}
        </ol>
      )}
      {next && (
        <div>
          <Button variant="outline" onClick={() => load(next)} loading={busy}>
            Ver mais
          </Button>
        </div>
      )}
    </Card>
  );
}

export function PrivacyPage() {
  // Mudou um consentimento ou houve exportação: a atividade é carregada de novo (o evento aparece na hora).
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);
  return (
    <>
      <ConsentsCard onChange={refresh} />
      <YourDataCard onChange={refresh} />
      <ActivityCard key={version} />
    </>
  );
}
