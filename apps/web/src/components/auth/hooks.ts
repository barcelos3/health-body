"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/** Contagem regressiva em segundos (bloqueio de login, reenvio de e-mail). Pode já começar contando. */
export function useCountdown(initialSeconds = 0): [number, (seconds: number) => void] {
  const [now, setNow] = useState(() => Date.now());
  const [until, setUntil] = useState(() => (initialSeconds > 0 ? Date.now() + initialSeconds * 1000 : 0));
  useEffect(() => {
    if (until <= now) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [until, now]);
  const start = useCallback((seconds: number) => {
    const t = Date.now();
    setNow(t);
    setUntil(t + seconds * 1000);
  }, []);
  return [Math.max(0, Math.ceil((until - now) / 1000)), start];
}

/**
 * Põe o foco num elemento quando `trigger` muda (mensagem de erro, título da etapa nova). Ao abrir a página não
 * mexe no foco: o leitor de tela começa pelo início, como em qualquer página.
 */
export function useFocusOn<T extends HTMLElement>(trigger: unknown) {
  const ref = useRef<T>(null);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    if (trigger) ref.current?.focus();
  }, [trigger]);
  return ref;
}

/** Lê `#token=` do endereço uma vez e o apaga do histórico (não fica no navegador nem é reenviado). */
export function useFragmentToken(): string | null | undefined {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    const value = new URLSearchParams(window.location.hash.slice(1)).get("token");
    if (window.location.hash) window.history.replaceState(null, "", window.location.pathname + window.location.search);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- leitura única do endereço depois de montar
    setToken(value);
  }, []);
  return token;
}
