/**
 * Força da senha no navegador, com o mesmo algoritmo do servidor (zxcvbn). Os dicionários são grandes, então só
 * carregam quando a tela de senha pede (`import()` dinâmico). O servidor continua sendo quem decide: se ele recusar,
 * a tela mostra o erro dele.
 *
 * Os dicionários aqui são o comum, o inglês (os mesmos do servidor) e o português, então o navegador é igual ou
 * mais exigente que o servidor, nunca mais permissivo.
 */

export const MIN_LENGTH = 12;
/** Palavras do contexto do app (ASVS 6.1.2): as mesmas de CONTEXT_WORDS em apps/api/.../security/passwords.py. */
export const CONTEXT_WORDS = [
  "healthbody",
  "health",
  "body",
  "saude",
  "saúde",
  "exame",
  "exames",
  "laudo",
  "laboratorio",
  "laboratório",
  "senha",
] as const;
export const MIN_SCORE = 3;

export type Strength = {
  score: 0 | 1 | 2 | 3 | 4;
  longEnough: boolean;
  avoidsEmail: boolean;
  notCommon: boolean;
  ok: boolean;
};

type Checker = (password: string, userInputs: string[]) => number;
let loading: Promise<Checker> | null = null;

function loadChecker(): Promise<Checker> {
  loading ??= (async () => {
    const [{ ZxcvbnFactory }, common, en, ptBr] = await Promise.all([
      import("@zxcvbn-ts/core"),
      import("@zxcvbn-ts/language-common"),
      import("@zxcvbn-ts/language-en"),
      import("@zxcvbn-ts/language-pt-br"),
    ]);
    const factory = new ZxcvbnFactory({
      translations: ptBr.translations,
      graphs: common.adjacencyGraphs,
      dictionary: { ...common.dictionary, ...en.dictionary, ...ptBr.dictionary, userInputs: [...CONTEXT_WORDS] },
    });
    // O servidor avalia só os primeiros 72 caracteres; aqui também.
    return (password, userInputs) => factory.check(password.slice(0, 72), userInputs).score;
  })();
  return loading;
}

export function emailLocalPart(email: string): string {
  return email.split("@")[0]?.trim().toLowerCase() ?? "";
}

/** Regras que não dependem do dicionário (as mesmas do servidor). */
export function basicChecks(password: string, email: string): Pick<Strength, "longEnough" | "avoidsEmail"> {
  const local = emailLocalPart(email);
  return {
    longEnough: [...password.normalize("NFKC")].length >= MIN_LENGTH,
    avoidsEmail: local.length < 4 || !password.toLowerCase().includes(local),
  };
}

export async function measure(password: string, email: string): Promise<Strength> {
  const basic = basicChecks(password, email);
  const check = await loadChecker();
  const score = (password ? check(password, [emailLocalPart(email)].filter(Boolean)) : 0) as Strength["score"];
  const notCommon = score >= MIN_SCORE;
  return { score, ...basic, notCommon, ok: basic.longEnough && basic.avoidsEmail && notCommon };
}
