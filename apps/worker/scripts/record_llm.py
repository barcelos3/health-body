"""Grava as respostas do modelo real para os laudos SINTÉTICOS e mede a extração (Fase 3, PR 6; decisão D8).

Faz o caminho inteiro de cada laudo de `tests/fixtures/pdfs` (leitura do texto, remoção de identificação e extração) com
o Azure OpenAI e grava cada resposta em `tests/fixtures/llm/<versão do prompt>/<chave>.json`. O CI reproduz essas
respostas com o `FakeProvider`, sem chave e sem rede. Só laudos sintéticos: nada real passa por aqui.

A configuração vem de um arquivo .env indicado em `--env-file` (variáveis `AZURE_OPENAI_ENDPOINT`,
`AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT_NAME`) ou de `HB_LLM_*` no ambiente. A chave nunca é impressa.

Uso:
    uv run python scripts/record_llm.py --env-file ~/Documentos/projetos/engenheiro-ia/.env
    uv run python scripts/record_llm.py --env-file ... --only vida-clara   # só alguns laudos
"""

import argparse
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

from health_body_api.catalog import load_catalog
from health_body_worker.deidentify import Profile, deidentify
from health_body_worker.extract_text import read_isolated
from health_body_worker.extraction import PROMPT_VERSION, extract
from health_body_worker.llm import AzureOpenAIProvider, LLMRequest, LLMResponse, save_recording

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tests" / "fixtures" / "pdfs"
RECORDINGS = ROOT / "tests" / "fixtures" / "llm" / PROMPT_VERSION


def _read_env_file(path: Path) -> dict[str, str]:
    env = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)\s*$", line)
        if m:
            env[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return env


class Recorder:
    def __init__(self, inner: AzureOpenAIProvider, directory: Path) -> None:
        self.inner, self.directory, self.name = inner, directory, inner.name

    def complete_json(self, request: LLMRequest) -> LLMResponse:
        response = self.inner.complete_json(request)
        save_recording(self.directory, request, response)
        return response


def profile_of(truth: dict[str, object]) -> Profile:
    ids: dict[str, str] = truth["identifiers"]  # type: ignore[assignment]
    birth = datetime.strptime(ids["birth"], "%d/%m/%Y").date() if "birth" in ids else None
    return Profile(name=ids["name"], email=ids.get("email"), birth_date=birth)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--only", default="", help="parte do nome dos laudos a gravar")
    args = parser.parse_args()
    env = _read_env_file(args.env_file.expanduser()) if args.env_file else {}
    endpoint = env.get("AZURE_OPENAI_ENDPOINT") or os.environ.get("HB_LLM_ENDPOINT")
    key = env.get("AZURE_OPENAI_API_KEY") or os.environ.get("HB_LLM_API_KEY")
    deployment = env.get("AZURE_OPENAI_DEPLOYMENT_NAME") or os.environ.get("HB_LLM_DEPLOYMENT")
    if not (endpoint and key and deployment):
        print("faltam endpoint, chave ou deployment (--env-file ou HB_LLM_*)", file=sys.stderr)
        return 2
    provider = Recorder(AzureOpenAIProvider(endpoint=endpoint, api_key=key, api_version="2024-10-21"), RECORDINGS)
    catalog = load_catalog()
    found = expected = extracted = invented = tokens_in = tokens_out = 0
    for pdf in sorted(FIXTURES.glob("*.pdf")):
        if args.only not in pdf.name:
            continue
        truth = json.loads(pdf.with_suffix(".json").read_text(encoding="utf-8"))
        clean, _ = deidentify(list(read_isolated(pdf.read_bytes()).pages), profile_of(truth), catalog)
        result = extract(clean, provider, model=deployment)
        tokens_in += result.tokens_in
        tokens_out += result.tokens_out
        got = {(r.value_text, r.page) for r in result.results}
        want = {(r["value_text"], r["page"]) for r in truth["results"]}
        found += len(got & want)
        expected += len(want)
        extracted += len(got)
        invented += sum(1 for r in result.results if "value_not_in_source" in r.issues)
        date_ok = result.collected_at == date.fromisoformat(truth["collected_at"])
        print(
            f"{pdf.stem}: {len(got & want)}/{len(want)} valores, data {'ok' if date_ok else 'ERRADA'}, {result.model}"
        )
    print(
        f"total: {found}/{expected} valores do gabarito, {extracted} extraídos, {invented} fora do texto, "
        f"tokens {tokens_in} de entrada e {tokens_out} de saída; gravado em {RECORDINGS.relative_to(ROOT)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
