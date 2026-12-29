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
import os
import sys
from pathlib import Path
from typing import Any

from record_llm import Recorder, _read_env_file  # mesma pasta

from health_body_api.catalog import load_catalog
from health_body_api.rules import load_rules
from health_body_worker.analysis import insights as ai
from health_body_worker.insights_evaluation import TODAY, scenario_summary
from health_body_worker.llm import AzureOpenAIProvider

ROOT = Path(__file__).resolve().parents[3]
RECORDINGS = ROOT / "tests" / "fixtures" / "llm" / f"insights-{ai.PROMPT_VERSION}"


def series_summary() -> ai.Summary:
    """O resumo da série completa como o worker monta (o mesmo do cenário `serie-completa` da avaliação)."""
    return scenario_summary("serie-completa", load_catalog(), load_rules(), TODAY)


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
