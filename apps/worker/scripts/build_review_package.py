"""Monta o pacote do revisor clínico (`docs/clinical-review/pacote-fase-4.md`) a partir dos arquivos em vigor.

Uso:
    uv run python scripts/build_review_package.py          # grava
    uv run python scripts/build_review_package.py --check  # só confere (o teste faz o mesmo)
"""

import argparse
import sys

from health_body_api.catalog import load_catalog
from health_body_api.rules import load_rules
from health_body_worker.review_package import OUT, build, write


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    catalog, rules = load_catalog(), load_rules()
    if args.check:
        ok = OUT.exists() and OUT.read_text(encoding="utf-8") == build(catalog, rules)
        print(
            "pacote do revisor em dia" if ok else "pacote do revisor desatualizado: rode sem --check", file=sys.stderr
        )
        return 0 if ok else 1
    print(write(catalog, rules))
    return 0


if __name__ == "__main__":
    sys.exit(main())
