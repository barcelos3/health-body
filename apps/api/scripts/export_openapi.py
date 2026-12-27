"""Exporta o contrato OpenAPI da API para packages/contracts/openapi.json (sem banco, sem segredos).

Uso: `uv run python scripts/export_openapi.py` (grava) ou `... --check` (falha se o arquivo está desatualizado).
"""

import json
import sys
from pathlib import Path

from health_body_api.config import Settings
from health_body_api.main import create_app

OUT = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "openapi.json"


def render() -> str:
    app = create_app(Settings(_env_file=None))  # type: ignore[call-arg]
    return json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> int:
    text = render()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("packages/contracts/openapi.json está desatualizado: rode `make contracts`", file=sys.stderr)
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"gravado {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
