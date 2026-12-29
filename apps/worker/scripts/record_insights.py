"""Grava as respostas do modelo real para os insights da série SINTÉTICA (Fase 4, PR 10).

Monta o resumo sem identificação da série de 5 coletas (`tests/fixtures/series`, pessoa fictícia), com o dia fixo
`TODAY` para o resumo não mudar, chama o Azure OpenAI com o prompt `prompts/insights/<versão>.md` e grava a resposta
em `tests/fixtures/llm/insights-<versão>/<chave>.json`. O CI reproduz a gravação com o `FakeProvider`, sem chave e sem
rede. Mostra os insights admitidos e os descartados, para a revisão do texto no PR. Só dados sintéticos.

A configuração vem de um arquivo .env indicado em `--env-file` (variáveis `AZURE_OPENAI_ENDPOINT`,
`AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT_NAME`) ou de `HB_LLM_*` no ambiente. A chave nunca é impressa.

Uso:
    uv run python scripts/record_insights.py --env-file ~/Documentos/projetos/engenheiro-ia/.env
"""

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from record_llm import Recorder, _read_env_file  # mesma pasta

from health_body_api.catalog import load_catalog
from health_body_api.rules import load_rules
from health_body_worker.analysis import insights as ai
from health_body_worker.analysis.run import AnalysisDeps, _trend_map
from health_body_worker.analysis.score import Result, classify_series
from health_body_worker.analysis.status import Reference
from health_body_worker.llm import AzureOpenAIProvider
from health_body_worker.normalize import parse_reference, parse_value

ROOT = Path(__file__).resolve().parents[3]
SERIES = ROOT / "tests" / "fixtures" / "series"
RECORDINGS = ROOT / "tests" / "fixtures" / "llm" / f"insights-{ai.PROMPT_VERSION}"
TODAY = date(2026, 12, 29)


def series_summary() -> ai.Summary:
    """O resumo da série como o worker monta, a partir dos gabaritos dos laudos (o que está impresso)."""
    catalog, rules = load_catalog(), load_rules()
    meta = json.loads((SERIES / "series.json").read_text(encoding="utf-8"))
    results: list[Result] = []
    for i, d in enumerate(meta["documents"]):
        doc = json.loads((SERIES / d["file"].replace(".pdf", ".json")).read_text(encoding="utf-8"))
        for j, r in enumerate(doc["results"]):
            analyte = catalog.lookup(r["analyte"])
            qualifier, value = parse_value(r["value_text"])
            if analyte is None or value is None:
                continue
            low, high = parse_reference(r["reference_text"])
            results.append(
                Result(
                    f"d{i}-r{j}",
                    analyte.slug,
                    analyte.category,
                    date.fromisoformat(doc["collected_at"]),
                    analyte.to_canonical(value, r["unit"]),
                    qualifier,
                    Reference(
                        analyte.to_canonical(low, r["unit"]) if low is not None else None,
                        analyte.to_canonical(high, r["unit"]) if high is not None else None,
                        "lab",
                    ),
                    analyte.critical,
                    doc["laboratory"],
                )
            )
    statuses = classify_series(results, rules)
    trends = _trend_map(results, cast(AnalysisDeps, SimpleNamespace(rules=rules)))
    sex, birth = meta["person"]["sex"], date.fromisoformat(meta["person"]["birth"])
    return ai.build_summary(results, statuses, trends, catalog, today=TODAY, sex=sex, birth=birth)


def _show(gen: ai.Generation, summary: ai.Summary) -> None:
    payload: dict[str, Any] = {r["id"]: r for r in summary.payload["results"]}
    for i in gen.insights:
        cited = ", ".join(f"{ref}={payload[ref]['name']} {payload[ref]['value']}" for ref in i.evidence_refs)
        print(f"- [{i.severity}] {i.scope}:{i.analyte_slug} {i.title}\n  {i.body}\n  evidências: {cited}")
        for q in i.questions_for_doctor:
            print(f"  ? {q}")
    print(f"descartados: {list(gen.discarded)}; tentativas: {gen.attempts}; erros: {list(gen.attempt_errors)}")
    print(f"tokens: {gen.tokens_in} de entrada, {gen.tokens_out} de saída; modelo: {gen.model}")


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    env = _read_env_file(args.env_file.expanduser()) if args.env_file else {}
    endpoint = env.get("AZURE_OPENAI_ENDPOINT") or os.environ.get("HB_LLM_ENDPOINT")
    key = env.get("AZURE_OPENAI_API_KEY") or os.environ.get("HB_LLM_API_KEY")
    deployment = env.get("AZURE_OPENAI_DEPLOYMENT_NAME") or os.environ.get("HB_LLM_DEPLOYMENT")
    if not (endpoint and key and deployment):
        print("faltam endpoint, chave ou deployment (--env-file ou HB_LLM_*)", file=sys.stderr)
        return 2
    provider = Recorder(AzureOpenAIProvider(endpoint=endpoint, api_key=key, api_version="2024-10-21"), RECORDINGS)
    summary = series_summary()
    gen = ai.generate(summary, provider, model=deployment)
    _show(gen, summary)
    return 0 if gen.ok and gen.insights else 1


if __name__ == "__main__":
    sys.exit(main())
