/**
 * Desenho de páginas de PDF no navegador com o pdf.js (`pdfjs-dist`, Apache-2.0), só na tela de Revisão.
 *
 * O PDF é o da própria pessoa, já validado e verificado pelo antivírus no worker, e vem pelo link de uso único. O
 * pdf.js 6 não executa mais código vindo do PDF (o caminho com `eval` das fontes, da CVE-2024-4367, foi removido);
 * aqui também ficam desligados o WebAssembly (`useWasm`, que pediria `wasm-unsafe-eval` na CSP) e os formulários
 * XFA. A interpretação roda no Web Worker do pdf.js (CSP `worker-src 'self'`).
 */

import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";

type PdfJs = typeof import("pdfjs-dist");
let loading: Promise<PdfJs> | null = null;

function pdfjs(): Promise<PdfJs> {
  loading ??= import("pdfjs-dist").then((lib) => {
    lib.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();
    return lib;
  });
  return loading;
}

export type { PDFDocumentProxy };

export async function openPdf(data: ArrayBuffer): Promise<PDFDocumentProxy> {
  const lib = await pdfjs();
  return lib.getDocument({ data: new Uint8Array(data), useWasm: false, enableXfa: false }).promise;
}

/** `scale`: pixels de CSS por ponto do PDF (o worker grava a caixa de cada valor em pontos, com a origem no topo). */
export type Rendered = { width: number; height: number; scale: number; task: RenderTask };

/** Desenha a página `number` no canvas com a largura em pixels de CSS pedida. Devolve o tamanho e a tarefa. */
export async function renderPage(
  doc: PDFDocumentProxy,
  number: number,
  canvas: HTMLCanvasElement,
  cssWidth: number,
): Promise<Rendered> {
  const page = await doc.getPage(number);
  const base = page.getViewport({ scale: 1 });
  const viewport = page.getViewport({ scale: cssWidth / base.width });
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.floor(viewport.width * ratio);
  canvas.height = Math.floor(viewport.height * ratio);
  canvas.style.width = `${Math.floor(viewport.width)}px`;
  canvas.style.height = `${Math.floor(viewport.height)}px`;
  const task = page.render({ canvas, viewport, transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : undefined });
  return { width: viewport.width, height: viewport.height, scale: viewport.scale, task };
}
