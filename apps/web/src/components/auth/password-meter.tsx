"use client";

import { useEffect, useState } from "react";

import { Icon } from "@/components/ui/icon";
import { basicChecks, measure, type Strength } from "@/lib/password/strength";

const LEVELS = [
  { label: "Senha fraca", bars: 1, color: "bg-critical-solid", text: "text-critical-fg" },
  { label: "Senha fraca", bars: 1, color: "bg-critical-solid", text: "text-critical-fg" },
  { label: "Senha razoável", bars: 2, color: "bg-attention-solid", text: "text-attention-fg" },
  { label: "Senha forte", bars: 3, color: "bg-normal-solid", text: "text-normal-fg" },
  { label: "Senha muito forte", bars: 4, color: "bg-normal-solid", text: "text-normal-fg" },
] as const;

/** Mede a senha com atraso de 250 ms depois da última tecla e avisa quem usa o resultado. */
export function usePasswordStrength(password: string, email: string): Strength | null {
  const [strength, setStrength] = useState<Strength | null>(null);
  useEffect(() => {
    if (!password) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      measure(password, email).then((s) => !cancelled && setStrength(s));
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [password, email]);
  return password ? strength : null;
}

type MeterProps = { password: string; email: string; strength: Strength | null; checklist?: boolean };

/** Barras e rótulo (Cadastro) ou barras com a lista de regras (Nova senha), como no Penpot. */
export function PasswordMeter({ password, email, strength, checklist = false }: MeterProps) {
  if (!password) return null;
  const level = LEVELS[strength?.score ?? 0];
  const basic = basicChecks(password, email);
  // Sem o e-mail (tela de nova senha), essa regra fica com o servidor, que conhece a conta do link.
  const rules = [
    { ok: basic.longEnough, text: "12 ou mais caracteres" },
    ...(email ? [{ ok: basic.avoidsEmail, text: "Não contém o início do seu e-mail" }] : []),
    { ok: strength?.notCommon ?? false, text: "Não é uma senha comum" },
  ];
  return (
    <div className="flex flex-col gap-2" aria-live="polite">
      <div className="flex gap-1.5" aria-hidden="true">
        {[0, 1, 2, 3].map((i) => (
          <span key={i} className={`h-1 flex-1 rounded-full ${i < level.bars ? level.color : "bg-subtle"}`} />
        ))}
      </div>
      {checklist ? (
        <>
          <p className={`text-xs font-semibold ${level.text}`}>{strength ? level.label : "Avaliando…"}</p>
          <ul className="flex flex-col gap-1">
            {rules.map((r) => (
              <li key={r.text} className={`flex items-center gap-1.5 text-xs ${r.ok ? "text-normal-fg" : "text-fg-secondary"}`}>
                <Icon name={r.ok ? "circle-check" : "circle-x"} size={14} />
                <span>
                  {r.text}
                  <span className="sr-only">{r.ok ? ": atendido" : ": ainda não"}</span>
                </span>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="text-xs">
          <span className={`font-semibold ${level.text}`}>{strength ? level.label : "Avaliando…"}</span>
          <span className="text-fg-secondary"> · 12 ou mais caracteres, de preferência uma frase</span>
        </p>
      )}
    </div>
  );
}
