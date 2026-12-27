"use client";

import { forwardRef, useState } from "react";

type OtpInputProps = {
  value: string;
  onChange: (value: string) => void;
  onComplete?: (value: string) => void;
  label: string;
  invalid?: boolean;
  describedBy?: string;
  disabled?: boolean;
};

/**
 * Código de 6 dígitos (Penpot: MFA). Um único campo real, com `autocomplete="one-time-code"`, que aceita colar e o
 * preenchimento do sistema; as seis caixas são só a aparência. O leitor de tela vê um campo com rótulo.
 */
export const OtpInput = forwardRef<HTMLInputElement, OtpInputProps>(function OtpInput(
  { value, onChange, onComplete, label, invalid, describedBy, disabled },
  ref,
) {
  const [focused, setFocused] = useState(false);
  const digits = value.padEnd(6, " ").slice(0, 6).split("");
  const active = Math.min(value.length, 5);
  return (
    <div className="relative">
      <input
        ref={ref}
        aria-label={label}
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy}
        inputMode="numeric"
        autoComplete="one-time-code"
        pattern="[0-9]{6}"
        maxLength={6}
        disabled={disabled}
        value={value}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        onChange={(e) => {
          const next = e.target.value.replace(/\D/g, "").slice(0, 6);
          onChange(next);
          if (next.length === 6) onComplete?.(next);
        }}
        className="absolute inset-0 z-10 h-full w-full cursor-text opacity-0"
      />
      <div aria-hidden="true" className="flex items-center justify-between gap-2">
        {digits.map((d, i) => (
          <div key={i} className="contents">
            {i === 3 && <span className="text-fg-muted">–</span>}
            <span
              className={`grid h-15 flex-1 place-items-center rounded-md border bg-surface text-2xl font-bold text-fg ${
                invalid
                  ? "border-2 border-critical-solid"
                  : focused && i === active
                    ? "border-2 border-brand ring-4 ring-brand-subtle"
                    : "border-line-strong"
              }`}
            >
              {d.trim() || (focused && i === active ? <span className="h-6 w-px animate-pulse bg-brand" /> : "")}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
});
