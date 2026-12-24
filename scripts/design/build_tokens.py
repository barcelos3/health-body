#!/usr/bin/env python3
"""Gera CSS variables e o tema do Tailwind v4 a partir dos tokens exportados do Penpot.

Entrada: design/tokens/health-body.tokens.json
Saídas:  design/tokens/tokens.css    (variáveis --hb-*, tema claro e escuro)
         design/tokens/tailwind.css  (@theme inline e variante dark para o Tailwind v4)

Uso:
    python3 scripts/design/build_tokens.py           # gera os arquivos
    python3 scripts/design/build_tokens.py --check   # falha se as saídas estiverem
                                                     # desatualizadas ou se algum par de
                                                     # contraste ficar abaixo do WCAG AA

Só usa a biblioteca padrão.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "design" / "tokens" / "health-body.tokens.json"
OUT_CSS = ROOT / "design" / "tokens" / "tokens.css"
OUT_TW = ROOT / "design" / "tokens" / "tailwind.css"

HEADER = "/* Gerado por scripts/design/build_tokens.py a partir de design/tokens/health-body.tokens.json. Não edite à mão. */\n"

PX_TYPES = {"spacing", "borderRadius", "sizing", "fontSizes"}

# Pares texto/fundo que precisam de 4,5:1 (WCAG 2.2 AA, texto normal) nos dois temas.
CONTRAST_PAIRS = [
    ("color.text.primary", "color.bg.surface"),
    ("color.text.primary", "color.bg.canvas"),
    ("color.text.secondary", "color.bg.surface"),
    ("color.text.secondary", "color.bg.subtle"),
    ("color.text.muted", "color.bg.surface"),
    ("color.text.muted", "color.bg.subtle"),
    ("color.brand.default", "color.bg.surface"),
    ("color.text.on-brand", "color.brand.default"),
    ("color.status.normal.fg", "color.status.normal.bg"),
    ("color.status.attention.fg", "color.status.attention.bg"),
    ("color.status.abnormal.fg", "color.status.abnormal.bg"),
    ("color.status.critical.fg", "color.status.critical.bg"),
]


def var_name(token: str) -> str:
    return "--hb-" + token.replace(".", "-")


def css_value(tok: dict) -> str:
    value = tok["$value"]
    ref = re.fullmatch(r"\{(.+)\}", str(value))
    if ref:
        return f"var({var_name(ref.group(1))})"
    if tok["$type"] in PX_TYPES:
        return f"{value}px"
    if tok["$type"] == "fontFamilies":
        return f'"{value}", ui-sans-serif, system-ui, sans-serif'
    return str(value)


def resolve(token: str, sets: list[dict]) -> str:
    for s in reversed(sets):
        if token in s:
            value = str(s[token]["$value"])
            ref = re.fullmatch(r"\{(.+)\}", value)
            return resolve(ref.group(1), sets) if ref else value
    raise KeyError(token)


def block(selector: str, tokens: dict, indent: str = "") -> str:
    lines = [f"{indent}{selector} {{"]
    lines += [f"{indent}  {var_name(n)}: {css_value(t)};" for n, t in tokens.items()]
    lines.append(f"{indent}}}")
    return "\n".join(lines)


def tailwind_name(token: str) -> str | None:
    """Nome curto do utilitário do Tailwind para um token semântico de cor."""
    parts = token.split(".")[1:]
    group, rest = parts[0], parts[1:]
    if group == "bg":
        return rest[0]                                   # bg-canvas, bg-surface, bg-subtle
    if group == "text":
        return "fg" if rest == ["primary"] else "fg-" + "-".join(rest)   # text-fg, text-fg-muted
    if group == "border":
        return "line" if rest == ["default"] else "line-" + "-".join(rest)
    if group == "brand":
        return "brand" if rest == ["default"] else "brand-" + "-".join(rest)
    if group == "focus":
        return "focus"
    if group == "info":
        return "info" if rest == ["default"] else "info-" + "-".join(rest)
    if group == "status":
        return "-".join(rest)                            # normal-fg, attention-bg, critical-solid
    return None


def build(data: dict) -> tuple[str, str]:
    core, light, dark = data["core"], data["semantic-light"], data["semantic-dark"]

    css = [HEADER]
    css.append(block(":root", {**core, **light}))
    css.append(block(':root[data-theme="dark"]', dark))
    css.append("@media (prefers-color-scheme: dark) {\n" + block(':root:not([data-theme="light"])', dark, "  ") + "\n}")
    tokens_css = "\n\n".join(css) + "\n"

    tw = [HEADER, '@custom-variant dark (&:where([data-theme="dark"], [data-theme="dark"] *));', "", "@theme inline {"]
    for name in light:
        short = tailwind_name(name)
        if short:
            tw.append(f"  --color-{short}: var({var_name(name)});")
    for name in core:
        if name.startswith("radius."):
            tw.append(f"  --radius-{name.split('.', 1)[1]}: var({var_name(name)});")
        elif name.startswith("font.size."):
            tw.append(f"  --text-{name.split('.')[-1]}: var({var_name(name)});")
        elif name.startswith("font.weight."):
            tw.append(f"  --font-weight-{name.split('.')[-1]}: var({var_name(name)});")
    tw.append(f"  --font-sans: var({var_name('font.family.base')});")
    tw.append(f"  --spacing-touch: var({var_name('size.touch')});")
    tw.append("}")
    tailwind_css = "\n".join(tw) + "\n"
    return tokens_css, tailwind_css


def luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    chans = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in chans]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def check_contrast(data: dict) -> list[str]:
    problems = []
    for theme, names in data["$themes"].items():
        sets = [data[n] for n in names]
        for fg, bg in CONTRAST_PAIRS:
            ratio = contrast(resolve(fg, sets), resolve(bg, sets))
            if ratio < 4.5:
                problems.append(f"{theme}: {fg} sobre {bg} = {ratio:.2f}:1 (mínimo 4,5:1)")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="não escreve; falha se houver diferença ou contraste insuficiente")
    args = parser.parse_args()

    data = json.loads(SRC.read_text(encoding="utf-8"))
    tokens_css, tailwind_css = build(data)
    problems = check_contrast(data)

    if args.check:
        outputs = ((OUT_CSS, tokens_css), (OUT_TW, tailwind_css))
        stale = [p.name for p, c in outputs if not p.exists() or p.read_text(encoding="utf-8") != c]
        for name in stale:
            print(f"desatualizado: design/tokens/{name} (rode scripts/design/build_tokens.py)")
        for p in problems:
            print(f"contraste: {p}")
        if stale or problems:
            return 1
        print("tokens ok: saídas atualizadas e contraste AA nos dois temas")
        return 0

    OUT_CSS.write_text(tokens_css, encoding="utf-8")
    OUT_TW.write_text(tailwind_css, encoding="utf-8")
    print(f"gerado: {OUT_CSS.relative_to(ROOT)} e {OUT_TW.relative_to(ROOT)}")
    for p in problems:
        print(f"aviso de contraste: {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
