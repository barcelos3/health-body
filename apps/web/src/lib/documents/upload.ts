/**
 * Peças do envio no navegador: SHA-256 do arquivo e o PUT direto ao armazenamento com progresso.
 * O `fetch` ainda não informa o progresso do envio, então o PUT usa `XMLHttpRequest`.
 */

export async function sha256Hex(file: Blob): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

export type PutResult = { status: number };
export type Put = (
  url: string,
  headers: Record<string, string>,
  file: Blob,
  onProgress: (fraction: number) => void,
  signal: AbortSignal,
) => Promise<PutResult>;

/** Status 0 = rede caiu (ou cancelado). Os cabeçalhos assinados precisam ir exatamente como a API mandou. */
export const putFile: Put = (url, headers, file, onProgress, signal) =>
  new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    for (const [name, value] of Object.entries(headers)) xhr.setRequestHeader(name, value);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    };
    xhr.onload = () => resolve({ status: xhr.status });
    xhr.onerror = () => resolve({ status: 0 });
    xhr.onabort = () => resolve({ status: 0 });
    signal.addEventListener("abort", () => xhr.abort(), { once: true });
    xhr.send(file);
  });

export function looksLikePdf(file: File): boolean {
  return file.type === "application/pdf" || (!file.type && /\.pdf$/i.test(file.name)) || /\.pdf$/i.test(file.name);
}
