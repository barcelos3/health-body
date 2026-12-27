"use client";

import { useId, useState, type ComponentPropsWithoutRef, type ReactNode } from "react";

import { Icon, type IconName } from "./icon";

/* Peças de formulário das telas de entrada, iguais às do Penpot (página Componentes): campo de 48 px, raio md,
   rótulo semibold de 14 px, foco com anel, erro com borda e texto (nunca só pela cor). */

type ButtonProps = ComponentPropsWithoutRef<"button"> & {
  variant?: "primary" | "secondary" | "link" | "solid" | "outline" | "danger" | "danger-solid";
  loading?: boolean;
};

export function Button({ variant = "primary", loading = false, className, children, disabled, ...rest }: ButtonProps) {
  const base =
    "inline-flex items-center justify-center gap-2 font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-60";
  const styles = {
    primary: "h-13 w-full rounded-md bg-brand px-5 text-md text-fg-on-brand hover:bg-brand-hover",
    secondary: "h-13 w-full rounded-md border border-line-strong bg-surface px-5 text-md text-fg hover:bg-subtle",
    link: "min-h-touch rounded-sm px-1 text-sm text-brand underline-offset-4 hover:underline",
    // Botões das telas da conta: pílula no celular, raio md no desktop (Penpot).
    solid: "h-11 shrink-0 rounded-full bg-brand px-4 text-sm text-fg-on-brand hover:bg-brand-hover lg:rounded-md",
    outline:
      "h-11 shrink-0 rounded-full border border-line-strong bg-surface px-4 text-sm text-fg hover:bg-subtle lg:rounded-md",
    danger:
      "h-11 shrink-0 rounded-full border border-critical-solid bg-surface px-4 text-sm text-critical-fg hover:bg-critical-bg lg:rounded-md",
    "danger-solid":
      "h-11 shrink-0 rounded-md bg-critical-solid px-4 text-sm text-[var(--hb-color-white)] hover:opacity-90",
  }[variant];
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={`${base} ${styles} ${className ?? ""}`}
    >
      {loading && <Icon name="loader" className="animate-spin" />}
      {children}
    </button>
  );
}

type FieldProps = ComponentPropsWithoutRef<"input"> & {
  label: string;
  icon?: IconName;
  error?: string;
  hint?: ReactNode;
  /** Controle à direita, dentro do campo (ex.: mostrar senha). */
  trailing?: ReactNode;
};

export function TextField({ label, icon, error, hint, trailing, className, id: fixedId, ...input }: FieldProps) {
  const autoId = useId();
  const id = fixedId ?? autoId;
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const describedBy = [hint ? hintId : null, error ? errorId : null].filter(Boolean).join(" ") || undefined;
  return (
    <div className={`flex min-w-0 flex-col gap-1.5 ${className ?? ""}`}>
      <label htmlFor={id} className="text-sm font-semibold text-fg">
        {label}
      </label>
      <div
        className={`flex h-12 items-center gap-2.5 rounded-md border bg-surface pr-2 pl-3.5 text-fg-muted transition-colors focus-within:border-2 focus-within:border-brand focus-within:pl-[13px] ${
          error ? "border-2 border-critical-solid pl-[13px]" : "border-line-strong"
        }`}
      >
        {icon && <Icon name={icon} />}
        <input
          {...input}
          id={id}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className="h-full min-w-0 flex-1 bg-transparent text-sm text-fg outline-none placeholder:text-fg-muted"
        />
        {trailing}
      </div>
      {hint && (
        <p id={hintId} className="text-xs text-fg-secondary">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} className="flex items-center gap-1.5 text-xs font-medium text-critical-fg">
          <Icon name="circle-x" size={14} />
          {error}
        </p>
      )}
    </div>
  );
}

export function PasswordField(props: Omit<FieldProps, "type" | "icon" | "trailing">) {
  const [visible, setVisible] = useState(false);
  return (
    <TextField
      {...props}
      type={visible ? "text" : "password"}
      icon="lock"
      trailing={
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          aria-pressed={visible}
          aria-label={visible ? "Esconder senha" : "Mostrar senha"}
          className="grid size-touch shrink-0 place-items-center rounded-sm text-fg-muted hover:text-fg"
        >
          <Icon name={visible ? "eye-off" : "eye"} />
        </button>
      }
    />
  );
}

type CheckboxProps = Omit<ComponentPropsWithoutRef<"input">, "type"> & {
  children: ReactNode;
  error?: string;
};

export function Checkbox({ children, error, className, id: fixedId, ...input }: CheckboxProps) {
  const autoId = useId();
  const id = fixedId ?? autoId;
  return (
    <div className={className}>
      <div className="flex items-start gap-3">
        <input
          {...input}
          id={id}
          type="checkbox"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : undefined}
          className="mt-0.5 size-5 shrink-0 cursor-pointer rounded-sm accent-[var(--hb-color-brand-default)]"
        />
        <label htmlFor={id} className="cursor-pointer text-sm leading-snug text-fg-secondary">
          {children}
        </label>
      </div>
      {error && (
        <p id={`${id}-error`} className="mt-1 ml-8 flex items-center gap-1.5 text-xs font-medium text-critical-fg">
          <Icon name="circle-x" size={14} />
          {error}
        </p>
      )}
    </div>
  );
}

const ALERT_STYLE = {
  error: { box: "bg-critical-bg text-critical-fg", icon: "octagon-alert" },
  success: { box: "bg-normal-bg text-normal-fg", icon: "circle-check" },
  info: { box: "bg-info-subtle text-fg", icon: "info" },
} as const;

type AlertProps = { tone: keyof typeof ALERT_STYLE; children: ReactNode; id?: string };

/** Aviso com papel `alert` (erro) ou `status` (demais): o leitor de tela anuncia quando aparece. */
export function Alert({ tone, children, id }: AlertProps) {
  const style = ALERT_STYLE[tone];
  return (
    <div
      id={id}
      role={tone === "error" ? "alert" : "status"}
      tabIndex={-1}
      className={`flex items-start gap-2.5 rounded-md px-3.5 py-3 text-sm leading-relaxed font-medium outline-none ${style.box}`}
    >
      <Icon name={style.icon} className="mt-0.5" />
      <div>{children}</div>
    </div>
  );
}
