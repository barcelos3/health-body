"""Exporta os textos de consentimento vigentes para o web (apps/web/src/content/consent.json).

A versão vem de `health_body_api.consent.CURRENT_VERSIONS` e o texto de `catalog/consent/<tipo>/<versão>.md`:
o web mostra exatamente o texto cuja versão envia no cadastro. `--check` falha se o arquivo estiver desatualizado.
"""

import json
import sys
from pathlib import Path

from health_body_api.consent import CURRENT_VERSIONS

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "apps" / "web" / "src" / "content" / "consent.json"


def render() -> str:
    texts = {}
    for kind, version in sorted(CURRENT_VERSIONS.items()):
        path = ROOT / "catalog" / "consent" / kind / f"{version}.md"
        texts[kind] = {"version": version, "markdown": path.read_text(encoding="utf-8")}
    return json.dumps(texts, ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    text = render()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("apps/web/src/content/consent.json está desatualizado: rode `make contracts`", file=sys.stderr)
            return 1
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"gravado {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
