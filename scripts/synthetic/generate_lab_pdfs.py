# /// script
# requires-python = ">=3.12"
# dependencies = ["reportlab==5.2.0"]
# ///
"""Gera laudos laboratoriais SINTÉTICOS em PDF, com gabarito, para os testes do pipeline.

Tudo aqui é fictício: laboratórios, pessoas, médicos e valores. O repositório é público;
nunca use exames reais.

Uso:
    uv run scripts/synthetic/generate_lab_pdfs.py            # gera em tests/fixtures/pdfs/
    uv run scripts/synthetic/generate_lab_pdfs.py --check    # falha se os arquivos versionados
                                                             # não baterem com a geração

Para cada laudo saem dois arquivos com o mesmo nome:
    <nome>.pdf   o laudo
    <nome>.json  o gabarito: laboratório, data de coleta e cada resultado como está no laudo

Os layouts imitam a variedade real: tabela, blocos por exame e duas colunas com várias páginas,
vírgula decimal, separador de milhar e faixas escritas de formas diferentes. A geração é
determinística (semente fixa e PDF invariante), então os arquivos podem ser versionados.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "tests" / "fixtures" / "pdfs"
SEED = 20261224


@dataclass(frozen=True)
class Analyte:
    name: str
    unit: str
    low: float | None
    high: float | None
    decimals: int
    ref_text: str
    section: str


@dataclass
class Result:
    analyte: str
    value_text: str
    value: float
    unit: str
    reference_text: str
    section: str
    flag: str  # "", "H" (acima) ou "L" (abaixo), como o laudo marca
    page: int


CATALOG = [
    Analyte("Hemoglobina", "g/dL", 12.0, 16.0, 1, "12,0 a 16,0", "Hemograma"),
    Analyte("Hematócrito", "%", 36.0, 46.0, 1, "36,0 a 46,0", "Hemograma"),
    Analyte("Leucócitos", "/µL", 4000, 11000, 0, "4.000 a 11.000", "Hemograma"),
    Analyte("Plaquetas", "mil/µL", 150, 450, 0, "150 a 450", "Hemograma"),
    Analyte("Glicose em jejum", "mg/dL", 70, 99, 0, "70 a 99", "Bioquímica"),
    Analyte("Hemoglobina glicada (HbA1c)", "%", None, 5.7, 1, "Inferior a 5,7", "Bioquímica"),
    Analyte("Colesterol total", "mg/dL", None, 190, 0, "Desejável: < 190", "Lipídios"),
    Analyte("HDL colesterol", "mg/dL", 40, None, 0, "Desejável: > 40", "Lipídios"),
    Analyte("LDL colesterol", "mg/dL", None, 130, 0, "Desejável: < 130", "Lipídios"),
    Analyte("Triglicérides", "mg/dL", None, 150, 0, "Desejável: < 150", "Lipídios"),
    Analyte("Creatinina", "mg/dL", 0.5, 1.1, 2, "0,50 a 1,10", "Rins"),
    Analyte("TGO (AST)", "U/L", None, 32, 0, "Até 32", "Fígado"),
    Analyte("TGP (ALT)", "U/L", None, 33, 0, "Até 33", "Fígado"),
    Analyte("TSH", "µUI/mL", 0.4, 4.0, 2, "0,40 a 4,00", "Tireoide"),
    Analyte("Vitamina D (25-OH)", "ng/mL", 30, 100, 0, "30 a 100", "Vitaminas"),
    Analyte("Vitamina B12", "pg/mL", 200, 900, 0, "200 a 900", "Vitaminas"),
    Analyte("Ferritina", "ng/mL", 15, 150, 0, "15 a 150", "Vitaminas"),
    Analyte("Proteína C reativa", "mg/L", None, 5.0, 1, "Inferior a 5,0", "Inflamação"),
]

PEOPLE = [("Marina Alves", "F", "12/03/1988"), ("João Pereira", "M", "02/09/1975"), ("Ana Souza", "F", "27/11/1993")]
LABS = {
    "tabela": ("Laboratório Vida Clara", "Unidade Centro", "Dr(a). Exemplo Fictício · CRM 00000"),
    "blocos": ("Diagnósticos Horizonte", "Unidade Jardins", "Dr(a). Modelo Inventado · CRBM 00000"),
    "duas-colunas": ("LabSaúde Central", "Matriz", "Dr(a). Pessoa Sintética · CRF 00000"),
}


def fmt(value: float, decimals: int) -> str:
    """Formato brasileiro: vírgula decimal e ponto de milhar."""
    text = f"{value:,.{decimals}f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def make_results(rng: random.Random, count: int) -> list[Result]:
    chosen = rng.sample(CATALOG, count)
    chosen.sort(key=lambda a: [x.section for x in CATALOG].index(a.section))
    results = []
    for a in chosen:
        # Sem limite inferior (ex.: LDL "< 130"), o piso plausível fica em 60% do limite superior;
        # sem limite superior (ex.: HDL "> 40"), o teto plausível fica no dobro do inferior.
        low = a.low if a.low is not None else (a.high or 1) * 0.6
        high = a.high if a.high is not None else (a.low or 1) * 2.0
        # cerca de 70% dentro da faixa, o resto um pouco abaixo ou acima (só se o laudo tiver esse limite)
        roll = rng.random()
        if roll < 0.7:
            v = rng.uniform(low, high)
        elif roll < 0.85 and a.low is not None:
            v = low * rng.uniform(0.7, 0.97)
        elif a.high is not None:
            v = high * rng.uniform(1.03, 1.4)
        else:
            v = rng.uniform(low, high)
        v = round(v, a.decimals)
        flag = ""
        if a.low is not None and v < a.low:
            flag = "L"
        if a.high is not None and v > a.high:
            flag = "H"
        results.append(Result(a.name, fmt(v, a.decimals), v, a.unit, a.ref_text, a.section, flag, 1))
    return results


def header(c: Canvas, layout: str, person: tuple[str, str, str], collected: str, page: int, pages: int) -> float:
    lab, unit, resp = LABS[layout]
    w, h = A4
    c.setFont("Helvetica-Bold", 14)
    c.drawString(20 * mm, h - 20 * mm, lab.upper())
    c.setFont("Helvetica", 8)
    c.drawString(20 * mm, h - 25 * mm, f"{unit} · Responsável técnico: {resp}")
    c.drawRightString(w - 20 * mm, h - 20 * mm, f"Página {page} de {pages}")
    c.line(20 * mm, h - 28 * mm, w - 20 * mm, h - 28 * mm)
    c.setFont("Helvetica", 9)
    c.drawString(20 * mm, h - 34 * mm, f"Paciente: {person[0]}")
    c.drawString(20 * mm, h - 39 * mm, f"Sexo: {person[1]}   Nascimento: {person[2]}")
    c.drawRightString(w - 20 * mm, h - 34 * mm, f"Data da coleta: {collected}")
    c.drawRightString(w - 20 * mm, h - 39 * mm, "Documento sintético para testes · sem valor clínico")
    return h - 50 * mm


def footer(c: Canvas) -> None:
    c.setFont("Helvetica-Oblique", 7)
    notice = "Laudo fictício gerado para testes do Health Body. Não corresponde a nenhuma pessoa ou exame real."
    c.drawString(20 * mm, 12 * mm, notice)


def draw_table(c: Canvas, results: list[Result], person: tuple[str, str, str], collected: str) -> None:
    y = header(c, "tabela", person, collected, 1, 1)
    cols = [20, 95, 120, 145]
    c.setFont("Helvetica-Bold", 9)
    for x, title in zip(cols, ["Exame", "Resultado", "Unidade", "Valores de referência"], strict=True):
        c.drawString(x * mm, y, title)
    y -= 6 * mm
    section = ""
    for r in results:
        if r.section != section:
            section = r.section
            c.setFont("Helvetica-Bold", 8)
            c.drawString(20 * mm, y, section.upper())
            y -= 5 * mm
        c.setFont("Helvetica", 9)
        c.drawString(cols[0] * mm, y, r.analyte)
        c.drawString(cols[1] * mm, y, r.value_text + (f" {r.flag}" if r.flag else ""))
        c.drawString(cols[2] * mm, y, r.unit)
        c.drawString(cols[3] * mm, y, r.reference_text)
        y -= 6 * mm
    footer(c)
    c.showPage()


def draw_blocks(c: Canvas, results: list[Result], person: tuple[str, str, str], collected: str) -> None:
    y = header(c, "blocos", person, collected, 1, 1)
    for r in results:
        c.setFont("Helvetica-Bold", 10)
        c.drawString(20 * mm, y, r.analyte.upper())
        c.setFont("Helvetica", 8)
        c.drawRightString(190 * mm, y, f"Material: sangue · Método: automatizado · {r.section}")
        y -= 5 * mm
        c.setFont("Helvetica", 10)
        marker = {"H": "  (acima da referência)", "L": "  (abaixo da referência)"}.get(r.flag, "")
        c.drawString(25 * mm, y, f"Resultado: {r.value_text} {r.unit}{marker}")
        y -= 5 * mm
        c.setFont("Helvetica", 9)
        c.drawString(25 * mm, y, f"Valores de referência: {r.reference_text} {r.unit}")
        y -= 9 * mm
    footer(c)
    c.showPage()


def draw_two_columns(c: Canvas, results: list[Result], person: tuple[str, str, str], collected: str) -> None:
    per_page = 8
    pages = (len(results) + per_page - 1) // per_page
    for p in range(pages):
        y0 = header(c, "duas-colunas", person, collected, p + 1, pages)
        chunk = results[p * per_page:(p + 1) * per_page]
        for i, r in enumerate(chunk):
            r.page = p + 1
            col, row = i % 2, i // 2
            x = (20 + col * 90) * mm
            y = y0 - row * 30 * mm
            c.roundRect(x - 2 * mm, y - 20 * mm, 85 * mm, 26 * mm, 2 * mm)
            c.setFont("Helvetica-Bold", 9)
            c.drawString(x, y, r.analyte)
            c.setFont("Helvetica-Bold", 13)
            c.drawString(x, y - 8 * mm, f"{r.value_text} {r.unit}" + (" *" if r.flag else ""))
            c.setFont("Helvetica", 8)
            c.drawString(x, y - 14 * mm, f"Ref.: {r.reference_text}")
        c.setFont("Helvetica", 7)
        c.drawString(20 * mm, 18 * mm, "* Valor fora do intervalo de referência.")
        footer(c)
        c.showPage()


DRAWERS = {"tabela": draw_table, "blocos": draw_blocks, "duas-colunas": draw_two_columns}
PLAN = [
    ("vida-clara-tabela-2026-12-12", "tabela", 0, "12/12/2026", 12),
    ("vida-clara-tabela-2026-03-15", "tabela", 0, "15/03/2026", 8),
    ("horizonte-blocos-2025-06-18", "blocos", 0, "18/06/2025", 6),
    ("horizonte-blocos-2026-09-20", "blocos", 1, "20/09/2026", 7),
    ("labsaude-duas-colunas-2026-11-05", "duas-colunas", 2, "05/11/2026", 14),
]


def generate(out: Path) -> list[Path]:
    rng = random.Random(SEED)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, layout, person_idx, collected, count in PLAN:
        person = PEOPLE[person_idx]
        results = make_results(rng, count)
        pdf = out / f"{name}.pdf"
        c = Canvas(str(pdf), pagesize=A4, invariant=1)
        c.setTitle(f"Laudo sintético {name}")
        c.setAuthor("Health Body · dados sintéticos")
        DRAWERS[layout](c, results, person, collected)
        c.save()
        truth = {
            "synthetic": True,
            "layout": layout,
            "laboratory": LABS[layout][0],
            "laboratory_unit": LABS[layout][1],
            "patient": person[0],
            "collected_at": "-".join(reversed(collected.split("/"))),
            "results": [asdict(r) for r in results],
        }
        js = out / f"{name}.json"
        js.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written += [pdf, js]
    return written


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compara a geração com os arquivos versionados")
    args = parser.parse_args()
    if not args.check:
        files = generate(OUT)
        print(f"gerados {len(files) // 2} laudos sintéticos em {OUT.relative_to(ROOT)}")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        fresh = generate(Path(tmp))
        diff = [f.name for f in fresh if not (OUT / f.name).exists() or digest(OUT / f.name) != digest(f)]
    for name in diff:
        print(f"diferente ou ausente: tests/fixtures/pdfs/{name}")
    if diff:
        return 1
    print("laudos sintéticos ok: arquivos versionados batem com a geração")
    return 0


if __name__ == "__main__":
    sys.exit(main())
