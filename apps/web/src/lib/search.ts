/* Busca da Fase 5 (D4): só nos exames e laudos da própria pessoa, no navegador, sobre o que a API já devolve
   (`GET /v1/analytes/mine` e `GET /v1/exams`). Sem acento e sem diferença de maiúsculas: "glicemia", "Glicêmia" e
   "GLICEMIA" acham o mesmo. */

const MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];

/** Minúsculas, sem acento e com espaços simples. */
export function normalize(s: string): string {
  return s
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

type Named = { analyte: { name: string; slug: string }; synonyms: string[] };

/** Nota do quanto o texto bate (maior é melhor); 0 quando não bate. Começo do nome vale mais que o meio. */
function score(haystacks: string[], q: string): number {
  let best = 0;
  for (const [i, h] of haystacks.entries()) {
    const n = normalize(h);
    const weight = i === 0 ? 2 : 1; // o nome vale mais que os sinônimos
    if (n === q) best = Math.max(best, 4 * weight);
    else if (n.startsWith(q)) best = Math.max(best, 3 * weight);
    else if (n.split(/[\s()/-]+/).some((w) => w.startsWith(q))) best = Math.max(best, 2 * weight);
    else if (n.includes(q)) best = Math.max(best, 1 * weight);
  }
  return best;
}

/** Exames da pessoa pelo nome, sinônimos e o identificador ("ldl"), do que bate melhor ao que bate menos. */
export function searchAnalytes<T extends Named>(items: T[], query: string, limit = 6): T[] {
  const q = normalize(query);
  if (!q) return [];
  return items
    .map((a) => ({ a, s: score([a.analyte.name, ...a.synonyms, a.analyte.slug.replace(/-/g, " ")], q) }))
    .filter((x) => x.s > 0)
    .sort((x, y) => y.s - x.s || x.a.analyte.name.localeCompare(y.a.analyte.name, "pt-BR"))
    .slice(0, limit)
    .map((x) => x.a);
}

type Lab = { lab_name: string | null; collected_at: string | null };

/** Laudos pelo laboratório e pela data da coleta ("dez 2026", "12/12/2026", "2026-12-12"). */
export function searchExams<T extends Lab>(items: T[], query: string, limit = 3): T[] {
  const q = normalize(query);
  if (!q) return [];
  return items
    .filter((e) => {
      const texts = [e.lab_name ?? ""];
      if (e.collected_at) {
        const [y, m, d] = e.collected_at.split("-");
        texts.push(
          e.collected_at,
          `${Number(d)} ${MONTHS[Number(m) - 1]} ${y}`,
          `${d}/${m}/${y}`,
          `${MONTHS[Number(m) - 1]} ${y}`,
        );
      }
      return texts.some((t) => normalize(t).includes(q));
    })
    .slice(0, limit);
}
