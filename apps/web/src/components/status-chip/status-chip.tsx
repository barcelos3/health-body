import { STATUS_LABEL, type ChipStatus } from "@/lib/status";

const STYLES: Record<ChipStatus, string> = {
  normal: "bg-normal-bg text-normal-fg",
  attention: "bg-attention-bg text-attention-fg",
  abnormal: "bg-abnormal-bg text-abnormal-fg",
  critical: "bg-critical-bg text-critical-fg",
  no_range: "bg-subtle text-fg-secondary",
};

// Ícones no estilo Lucide, os mesmos do Penpot. O estado nunca é passado só pela cor.
const ICONS: Record<ChipStatus, React.ReactNode> = {
  normal: (
    <>
      <circle cx="12" cy="12" r="10" />
      <path d="m9 12 2 2 4-4" />
    </>
  ),
  attention: (
    <>
      <circle cx="12" cy="12" r="10" />
      <path d="M12 8v4M12 16h.01" />
    </>
  ),
  abnormal: (
    <>
      <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3" />
      <path d="M12 9v4M12 17h.01" />
    </>
  ),
  critical: (
    <>
      <path d="M2.59 8.16 8.16 2.59A2 2 0 0 1 9.57 2h4.86a2 2 0 0 1 1.41.59l5.57 5.57a2 2 0 0 1 .59 1.41v4.86a2 2 0 0 1-.59 1.41l-5.57 5.57a2 2 0 0 1-1.41.59H9.57a2 2 0 0 1-1.41-.59l-5.57-5.57A2 2 0 0 1 2 14.43V9.57a2 2 0 0 1 .59-1.41" />
      <path d="M12 8v4M12 16h.01" />
    </>
  ),
  no_range: (
    <>
      <circle cx="12" cy="12" r="10" />
      <path d="M8 12h8" />
    </>
  ),
};

type StatusChipProps = {
  status: ChipStatus;
  /** Texto do selo; padrão é o nome do estado. */
  label?: string;
};

export function StatusChip({ status, label }: StatusChipProps) {
  return (
    <span
      data-status={status}
      className={`inline-flex h-7 items-center gap-1.5 rounded-full pr-2.5 pl-2 text-xs font-semibold ${STYLES[status]}`}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 24 24"
        width="14"
        height="14"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        {ICONS[status]}
      </svg>
      {label ?? STATUS_LABEL[status]}
    </span>
  );
}
