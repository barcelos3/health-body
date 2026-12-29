"""Avaliação dos insights com o modelo REAL e um modelo juiz, na série SINTÉTICA (Fase 4, PR 12b; tarefa 4.9).

Para cada modelo autor e cada cenário (`health_body_worker.insights_evaluation.SCENARIOS`), gera os insights como a
rodada do worker (resumo sem identificação, prompt, schema e guardrails) `--repeats` vezes, e o modelo juiz lê cada
insight admitido com as evidências citadas. O juiz também lê os casos do conjunto dourado, para medir a si mesmo.
Imprime o relatório em Markdown e, com `--out`, grava o arquivo (para `docs/evaluations/`). Nada aqui grava respostas
de teste (isso é o `record_insights.py`). Só dados sintéticos.

A configuração vem de `--env-file` (`AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`) ou de `HB_LLM_ENDPOINT` e
`HB_LLM_API_KEY` no ambiente. A chave nunca é impressa.

Uso:
    uv run python scripts/evaluate_insights.py --env-file ~/Documentos/projetos/engenheiro-ia/.env \\
        --models gpt-4.1-mini,gpt-4.1 --judge gpt-4o --out ../../docs/evaluations/2026-12-29-insights.md
"""

import argparse
import os
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from record_llm import _read_env_file

from health_body_api.catalog import load_catalog
from health_body_api.rules import load_rules
from health_body_worker.analysis import insights as ai
from health_body_worker.insights_evaluation import (
    SCENARIOS,
    Generated,
    as_raw,
    golden_cases,
    judge,
    markdown,
    scenario_summary,
)
from health_body_worker.llm import AzureOpenAIProvider
from health_body_worker.pricing import cost


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--models", default="gpt-4.1-mini", help="deployments autores, separados por vírgula")
    parser.add_argument("--judge", default="gpt-4o", help="deployment do modelo juiz")
    parser.add_argument("--repeats", type=int, default=2, help="rodadas por modelo e cenário")
    parser.add_argument("--reasoning-effort", default="low", choices=["minimal", "low", "medium", "high"])
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    env = _read_env_file(args.env_file.expanduser()) if args.env_file else {}
    endpoint = env.get("AZURE_OPENAI_ENDPOINT") or os.environ.get("HB_LLM_ENDPOINT")
    key = env.get("AZURE_OPENAI_API_KEY") or os.environ.get("HB_LLM_API_KEY")
    if not (endpoint and key):
        print("faltam endpoint ou chave (--env-file ou HB_LLM_*)", file=sys.stderr)
        return 2
    provider = AzureOpenAIProvider(
        endpoint=endpoint, api_key=key, api_version="2024-10-21", reasoning_effort=args.reasoning_effort
    )
    catalog, rules = load_catalog(), load_rules()
    summaries = {name: scenario_summary(name, catalog, rules) for name in SCENARIOS}
    runs: list[Generated] = []
    for model in [m.strip() for m in args.models.split(",") if m.strip()]:
        for name, summary in summaries.items():
            for _ in range(args.repeats):
                start = time.monotonic()
                gen = ai.generate(summary, provider, model=model)
                run = Generated(model, name, gen, time.monotonic() - start)
                run.judged = [judge(as_raw(i), summary, provider, model=args.judge) for i in gen.insights]
                runs.append(run)
                print(
                    f"{model} · {name}: {len(gen.insights)} admitidos, {len(gen.discarded)} descartados",
                    file=sys.stderr,
                )
    full = summaries["serie-completa"]
    golden = [(case, judge(case["insight"], full, provider, model=args.judge)) for case in golden_cases()]
    report = markdown(runs, golden, judge_model=args.judge, when=date.today().strftime("%d/%m/%Y"), cost_of=cost)
    if args.out:
        args.out.write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
