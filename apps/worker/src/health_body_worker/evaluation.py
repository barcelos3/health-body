"""Avaliação da leitura contra o gabarito dos laudos sintéticos (Fase 3, PR 11; decisão D8).

Compara o exame normalizado com o gabarito (`tests/fixtures/pdfs/<laudo>.json`) campo a campo e calcula precisão,
cobertura (*recall*) e F1 por campo, somando todos os laudos (micro-média):

- **analito**: o resultado casou com o analito certo do catálogo na página certa;
- **valor**: o número lido é o do gabarito (o campo numérico da meta de F1 ≥ 98%);
- **unidade**;
- **faixa**: o texto da faixa como está no laudo; o rótulo antes ("VR:"), os parênteses em volta e a unidade no fim
  ("15 a 150 ng/mL"), que alguns layouts imprimem junto, não contam;
- **marcação**: se o resultado está marcado como fora da faixa no laudo. Só a presença conta: vários laudos marcam com
  um asterisco, sem dizer se é alto ou baixo, e quem decide a situação são as regras da Fase 4 (ADR 0002).

Um resultado lido que não existe no gabarito conta como erro em todos os campos (pesa na precisão); um resultado do
gabarito que não foi lido também (pesa na cobertura). A data da coleta e o laboratório são contados por laudo. O
mesmo código serve ao CI (respostas gravadas) e à execução real (`scripts/evaluate_llm.py`).
"""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from health_body_api.catalog import Catalog, normalize_unit
from health_body_worker.normalize import NormalizedExam, NormalizedResult

FIELDS = ("analyte", "value", "unit", "reference", "flag")
FIELD_LABELS = {"analyte": "Analito", "value": "Valor", "unit": "Unidade", "reference": "Faixa", "flag": "Marcação"}


@dataclass
class FieldScore:
    correct: int = 0
    predicted: int = 0
    expected: int = 0

    @property
    def precision(self) -> float:
        return self.correct / self.predicted if self.predicted else 1.0

    @property
    def recall(self) -> float:
        return self.correct / self.expected if self.expected else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    def add(self, other: "FieldScore") -> None:
        self.correct += other.correct
        self.predicted += other.predicted
        self.expected += other.expected


@dataclass
class DocumentScore:
    name: str
    fields: dict[str, FieldScore]
    collected_at_ok: bool
    lab_ok: bool
    results: int
    to_review: int
    misses: list[str] = field(default_factory=list)  # o que errou, sem valores de pessoa (tudo é sintético)


@dataclass
class Report:
    documents: list[DocumentScore] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    cost: Decimal = Decimal(0)
    priced: bool = True
    seconds: float = 0.0

    def field(self, name: str) -> FieldScore:
        total = FieldScore()
        for d in self.documents:
            total.add(d.fields[name])
        return total

    @property
    def collected_at_rate(self) -> float:
        return sum(d.collected_at_ok for d in self.documents) / len(self.documents) if self.documents else 1.0

    @property
    def lab_rate(self) -> float:
        return sum(d.lab_ok for d in self.documents) / len(self.documents) if self.documents else 1.0

    @property
    def review_rate(self) -> float:
        total = sum(d.results for d in self.documents)
        return sum(d.to_review for d in self.documents) / total if total else 0.0


def _text(value: str | None) -> str:
    if not value:
        return ""
    plain = unicodedata.normalize("NFKD", value)
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", plain).strip().casefold()


def _reference(text: str | None, *units: str | None) -> str:
    # O rótulo impresso antes da faixa ("VR:") não faz parte dela, como na normalização (`parse_reference`).
    out = _text(text)
    if out.startswith("(") and out.endswith(")"):  # "(15 a 150)": parênteses impressos em volta da faixa
        out = out[1:-1].strip()
    out = re.sub(r"^(vr|ref\.?|valores? de referencia)\s*:\s*", "", out)
    for unit in units:
        u = _text(unit)
        if u and out.endswith(u):
            out = out[: -len(u)].strip()
    return out


def _same_number(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is b
    return abs(a - b) <= 1e-9 * max(1.0, abs(b))


def score(exam: NormalizedExam, truth: dict[str, Any], catalog: Catalog, name: str = "") -> DocumentScore:
    """Pontua um laudo. Pareia lido e gabarito pela página e pelo analito, na ordem em que aparecem."""
    pending: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for t in truth["results"]:
        analyte = catalog.lookup(t["analyte"])
        pending[(t["page"], analyte.slug if analyte else f"?{t['analyte']}")].append(t)
    fields = {f: FieldScore(predicted=len(exam.results), expected=len(truth["results"])) for f in FIELDS}
    misses: list[str] = []
    matched = 0
    for r in exam.results:
        bucket = pending.get((r.page, r.analyte_slug or "")) if r.analyte_slug else None
        if not bucket:
            misses.append(f"lido sem par no gabarito: {r.name_text} (pág. {r.page})")
            continue
        t = bucket.pop(0)
        matched += 1
        checks = _checks(r, t)
        for f, ok in checks.items():
            fields[f].correct += ok
            if not ok:
                got, want = _shown(f, r, t)
                misses.append(f"{FIELD_LABELS[f].lower()} errado em {t['analyte']}: lido {got!r}, gabarito {want!r}")
    for bucket in pending.values():
        misses += [f"não lido: {t['analyte']} (pág. {t['page']})" for t in bucket]
    fields["analyte"].correct = matched
    lab = _text(truth.get("laboratory"))
    if lab and lab not in _text(exam.lab_name):
        misses.append(f"laboratório: lido {exam.lab_name!r}, gabarito {truth.get('laboratory')!r}")
    return DocumentScore(
        name=name,
        fields=fields,
        collected_at_ok=exam.collected_at == date.fromisoformat(truth["collected_at"]),
        lab_ok=bool(lab) and lab in _text(exam.lab_name),
        results=len(exam.results),
        to_review=sum(1 for r in exam.results if r.reasons),
        misses=misses,
    )


def _shown(f: str, r: NormalizedResult, t: dict[str, Any]) -> tuple[object, object]:
    """O que foi lido e o que o gabarito diz, para o relatório de erros (laudos sintéticos)."""
    pairs = {
        "value": (r.value_text, t.get("value_text")),
        "unit": (r.unit, t.get("unit")),
        "reference": (r.reference_text, t.get("reference_text")),
        "flag": (r.flag, t.get("flag")),
    }
    return pairs[f]


def _checks(r: NormalizedResult, t: dict[str, Any]) -> dict[str, bool]:
    return {
        "value": _same_number(r.value_num, t.get("value")),
        "unit": normalize_unit(r.unit or "") == normalize_unit(t.get("unit") or ""),
        "reference": _reference(r.reference_text, r.unit, t.get("unit"))
        == _reference(t.get("reference_text"), t.get("unit")),
        "flag": bool(r.flag) == bool(t.get("flag")),
    }


def markdown(reports: dict[str, Report], *, title: str, notes: list[str] | None = None) -> str:
    """Relatório em Markdown para o PR e para `docs/evaluations/`. Uma coluna por modelo (ou conjunto)."""
    names = list(reports)
    lines = [f"# {title}", ""]
    lines += notes or []
    if notes:
        lines.append("")
    lines.append("| | " + " | ".join(names) + " |")
    lines.append("|---|" + "---|" * len(names))
    for f in FIELDS:
        lines.append(f"| F1 · {FIELD_LABELS[f]} | " + " | ".join(f"{reports[n].field(f).f1:.1%}" for n in names) + " |")
    lines.append(
        "| Precisão · Valor | " + " | ".join(f"{reports[n].field('value').precision:.1%}" for n in names) + " |"
    )
    lines.append("| Cobertura · Valor | " + " | ".join(f"{reports[n].field('value').recall:.1%}" for n in names) + " |")
    lines.append("| Data da coleta certa | " + " | ".join(f"{reports[n].collected_at_rate:.0%}" for n in names) + " |")
    lines.append("| Laboratório certo | " + " | ".join(f"{reports[n].lab_rate:.0%}" for n in names) + " |")
    lines.append("| Resultados para revisão | " + " | ".join(f"{reports[n].review_rate:.1%}" for n in names) + " |")
    docs = {n: max(1, len(reports[n].documents)) for n in names}
    lines.append(
        "| Tokens por laudo (entrada / saída) | "
        + " | ".join(
            f"{reports[n].tokens_in // docs[n]:,} / {reports[n].tokens_out // docs[n]:,}".replace(",", ".")
            for n in names
        )
        + " |"
    )
    lines.append(
        "| Custo por laudo (USD, Data Zone) | "
        + " | ".join(
            f"{(reports[n].cost / docs[n]):.4f}" if reports[n].priced else "sem preço na tabela" for n in names
        )
        + " |"
    )
    lines.append("| Tempo por laudo (s) | " + " | ".join(f"{reports[n].seconds / docs[n]:.1f}" for n in names) + " |")
    layouts = sorted({layout_of(d.name) for n in names for d in reports[n].documents})
    if len(layouts) > 1:
        lines += [
            "",
            "F1 do valor por layout:",
            "",
            "| Layout | " + " | ".join(names) + " |",
            "|---|" + "---|" * len(names),
        ]
        for layout in layouts:
            cells = []
            for n in names:
                total = FieldScore()
                for d in reports[n].documents:
                    if layout_of(d.name) == layout:
                        total.add(d.fields["value"])
                cells.append(f"{total.f1:.1%}" if total.expected else "—")
            lines.append(f"| {layout} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def layout_of(name: str) -> str:
    """ "aurora-sem-linhas-2025-05-18-escaneado" → "aurora-sem-linhas"."""
    m = re.match(r"^(.*?)-\d{4}-\d{2}-\d{2}", name)
    return m.group(1) if m else name
