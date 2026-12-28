"use client";

import { useEffect, useRef, useState } from "react";

import { renderPage, type PDFDocumentProxy } from "@/lib/pdf/pdf";

/* Uma página do laudo desenhada pelo pdf.js, com a linha de cada valor destacada por cima (caixa em pontos do PDF,
   gravada pelo worker). `crop`: no celular, só o trecho em volta do valor ativo (Penpot: Revisão assistida / Mobile). */

export type Box = { x0: number; top: number; x1: number; bottom: number };
export type Highlight = { box: Box; active: boolean };

type Props = {
  doc: PDFDocumentProxy;
  page: number;
  width: number;
  highlights: Highlight[];
  label: string;
  crop?: boolean;
  scrollRef?: React.RefObject<HTMLDivElement | null>;
};

const PAD = 4;
const CROP_HEIGHT = 168;

export function PdfPage({ doc, page, width, highlights, label, crop = false, scrollRef }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [scale, setScale] = useState<number | null>(null);
  const [failed, setFailed] = useState(false);

  // Um canvas só aceita uma renderização por vez: a nova espera a anterior ser cancelada.
  const chain = useRef<Promise<unknown>>(Promise.resolve());
  useEffect(() => {
    const target = canvas.current;
    if (!target || width <= 0) return;
    let cancelled = false;
    let task: { cancel: () => void; promise: Promise<unknown> } | null = null;
    chain.current = chain.current
      .catch(() => undefined)
      .then(async () => {
        if (cancelled) return;
        const r = await renderPage(doc, page, target, width);
        task = r.task;
        if (cancelled) r.task.cancel();
        await r.task.promise;
        if (!cancelled) {
          setScale(r.scale);
          setFailed(false);
        }
      })
      .catch((e: unknown) => {
        if (cancelled || (e instanceof Error && /cancel/i.test(`${e.name} ${e.message}`))) return;
        console.error("pdf_render_failed", e instanceof Error ? e.name : typeof e);
        setFailed(true);
      });
    return () => {
      cancelled = true;
      task?.cancel();
    };
  }, [doc, page, width]);

  const active = highlights.find((h) => h.active);
  // Desktop: leva a linha ativa para perto do topo da área do PDF.
  useEffect(() => {
    const box = scrollRef?.current;
    if (!box || !active || scale === null || crop) return;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    box.scrollTo({ top: Math.max(0, active.box.top * scale - 96), behavior: reduce ? "auto" : "smooth" });
  }, [active, scale, crop, scrollRef]);

  const offset = crop && active && scale !== null ? Math.max(0, active.box.top * scale - CROP_HEIGHT / 2 + 12) : 0;
  const offsetX = crop && active && scale !== null ? Math.max(0, active.box.x0 * scale - 12) : 0;

  return (
    <div className={crop ? "relative overflow-hidden rounded-lg" : "relative"} style={crop ? { height: CROP_HEIGHT } : undefined}>
      <div className="relative" style={{ transform: offset || offsetX ? `translate(${-offsetX}px, ${-offset}px)` : undefined }}>
        <canvas ref={canvas} role="img" aria-label={label} className="block bg-surface shadow-sm" />
        {scale !== null &&
          highlights.map((h, i) => (
            <span
              key={i}
              aria-hidden="true"
              className={`pointer-events-none absolute rounded-md ${
                h.active
                  ? "border-2 border-attention-solid bg-attention-solid/15"
                  : "border-2 border-dashed border-attention-solid/70"
              }`}
              style={{
                left: h.box.x0 * scale - PAD,
                top: h.box.top * scale - PAD,
                width: (h.box.x1 - h.box.x0) * scale + PAD * 2,
                height: (h.box.bottom - h.box.top) * scale + PAD * 2,
              }}
            />
          ))}
      </div>
      {failed && (
        <p role="alert" className="absolute inset-0 grid place-items-center bg-surface p-4 text-center text-sm text-fg-secondary">
          Não foi possível desenhar esta página. Abra o laudo em PDF para conferir.
        </p>
      )}
    </div>
  );
}
