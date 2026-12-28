"""Avaliação com o modelo REAL nos laudos SINTÉTICOS (Fase 3, PR 11; decisão D8): F1 por campo, revisão e custo.

Faz o caminho inteiro de cada laudo (texto ou OCR, remoção de identificação, extração e normalização) com cada
modelo pedido e compara com o gabarito (`health_body_worker.evaluation`). Imprime o relatório em Markdown e, com
`--out`, grava o arquivo (para `docs/evaluations/`). Só laudos sintéticos: nada real passa por aqui. Nada é gravado
como resposta de teste (isso é o `record_llm.py`).

Os escaneados vêm de `make fixtures-scanned` e precisam do Tesseract (no Fedora, rode dentro da imagem de OCR; ver o
README do worker). A configuração vem de `--env-file` (`AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`) ou de
`HB_LLM_ENDPOINT` e `HB_LLM_API_KEY` no ambiente. A chave nunca é impressa.

Uso:
    uv run python scripts/evaluate_llm.py --env-file ~/Documentos/projetos/engenheiro-ia/.env \\
        --models gpt-4.1,gpt-4.1-mini,gpt-4o,gpt-5.6-sol --scanned --out ../../docs/evaluations/2026-12-28.md
"""

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import repeat
from pathlib import Path

from health_body_api.catalog import load_catalog
from health_body_worker.deidentify import deidentify
from health_body_worker.evaluation import DocumentScore, Report, markdown, score
from health_body_worker.extract_text import read_isolated
from health_body_worker.extraction import PROMPT_VERSION, extract
from health_body_worker.llm import AzureOpenAIProvider
from health_body_worker.normalize import Person, normalize
from health_body_worker.ocr import ocr_pages
from health_body_worker.pricing import PRICES_CHECKED, cost

sys.path.insert(0, str(Path(__file__).parent))
from record_llm import _read_env_file, profile_of

ROOT = Path(__file__).resolve().parents[3]
TEXT = ROOT / "tests" / "fixtures" / "pdfs"
SCANNED = ROOT / "tests" / "fixtures" / "pdfs-scanned"
API_VERSION = "2024-10-21"


@dataclass
class Outcome:
    score: DocumentScore
    tokens_in: int
    tokens_out: int
    cost: Decimal | None
    seconds: float


def _read(pdf: Path, provider: AzureOpenAIProvider, model: str, catalog: object) -> Outcome:
    truth = json.loads(pdf.with_suffix(".json").read_text(encoding="utf-8"))
    data = pdf.read_bytes()
    started = time.monotonic()
    reading = read_isolated(data)
    pages = {p.number: p for p in reading.pages}
    for result in ocr_pages(data, reading.image_pages) if reading.image_pages else []:
        if result.ok and result.page is not None:
            pages[result.page.number] = result.page
    ordered = [pages[n] for n in sorted(pages)]
    clean, _ = deidentify(ordered, profile_of(truth), catalog)  # type: ignore[arg-type]
    extraction = extract(clean, provider, model=model)
    exam = normalize(extraction, ordered, catalog, Person("F", date(1988, 3, 14)))  # type: ignore[arg-type]
    return Outcome(
        score(exam, truth, catalog, pdf.stem),  # type: ignore[arg-type]
        extraction.tokens_in,
        extraction.tokens_out,
        # Sem nenhuma resposta válida o modelo fica vazio; o preço é o do deployment pedido.
        cost(extraction.model or model, extraction.tokens_in, extraction.tokens_out),
        time.monotonic() - started,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--models", default="gpt-4.1", help="deployments separados por vírgula")
    parser.add_argument("--scanned", action="store_true", help="inclui os laudos escaneados (OCR)")
    parser.add_argument("--only", default="", help="parte do nome dos laudos")
    parser.add_argument("--workers", type=int, default=4, help="laudos ao mesmo tempo por modelo")
    parser.add_argument("--reasoning-effort", default="low", choices=["minimal", "low", "medium", "high"])
    parser.add_argument("--out", type=Path, help="grava o relatório em Markdown aqui")
    args = parser.parse_args()
    env = _read_env_file(args.env_file.expanduser()) if args.env_file else {}
    endpoint = env.get("AZURE_OPENAI_ENDPOINT") or os.environ.get("HB_LLM_ENDPOINT")
    key = env.get("AZURE_OPENAI_API_KEY") or os.environ.get("HB_LLM_API_KEY")
    if not (endpoint and key):
        print("faltam endpoint ou chave (--env-file ou HB_LLM_*)", file=sys.stderr)
        return 2
    sets = {"texto": sorted(TEXT.glob("*.pdf"))}
    if args.scanned:
        sets["escaneado"] = sorted(SCANNED.glob("*.pdf"))
        if not sets["escaneado"]:
            print("sem laudos escaneados: rode `make fixtures-scanned`", file=sys.stderr)
            return 2
    sets = {name: [p for p in pdfs if args.only in p.name] for name, pdfs in sets.items()}
    catalog = load_catalog()
    reports: dict[str, Report] = {}
    for model in [m.strip() for m in args.models.split(",") if m.strip()]:
        provider = AzureOpenAIProvider(
            endpoint=endpoint, api_key=key, api_version=API_VERSION, timeout=120, reasoning_effort=args.reasoning_effort
        )
        for name, pdfs in sets.items():
            report = Report()
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                for outcome in pool.map(_read, pdfs, repeat(provider), repeat(model), repeat(catalog)):
                    report.documents.append(outcome.score)
                    report.tokens_in += outcome.tokens_in
                    report.tokens_out += outcome.tokens_out
                    report.seconds += outcome.seconds
                    if outcome.cost is None:
                        report.priced = False
                    else:
                        report.cost += outcome.cost
            reports[f"{model} · {name}"] = report
            value = report.field("value")
            print(f"{model} · {name}: F1 do valor {value.f1:.1%} em {len(pdfs)} laudos", file=sys.stderr)
            for doc in report.documents:
                for miss in doc.misses:
                    print(f"  {doc.name}: {miss}", file=sys.stderr)
    notes = [
        f"Execução real em {date.today():%d/%m/%Y}, prompt `{PROMPT_VERSION}`, API `{API_VERSION}`, recurso de testes "
        f"(só laudos sintéticos). Conjuntos: {', '.join(f'{n} ({len(p)} laudos)' for n, p in sets.items())}.",
        "F1 por campo somando todos os laudos (`health_body_worker.evaluation`). Custo com os preços Data Zone de "
        f"`pricing.py` (consultados em {PRICES_CHECKED}); modelos de raciocínio com "
        f"`reasoning_effort={args.reasoning_effort}`.",
    ]
    text = markdown(reports, title="Avaliação da leitura com o modelo real", notes=notes)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
