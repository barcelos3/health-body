"""Normalização dos resultados extraídos (Fase 3, PR 7a, tarefas 3.6 e 3.7; decisão D7).

Transforma o que o modelo transcreveu (texto como está no laudo) em resultados prontos para a análise, só com regras:
1. **Analito:** nome casado com o catálogo pelo nome ou sinônimo normalizado. Sem casamento exato, um nome muito
   parecido (RapidFuzz, 92 ou mais) é aceito, mas vai para revisão (`fuzzy_match`); sem nenhum, `unmatched`.
2. **Valor:** número no formato brasileiro ("5.828", "4,62", "<0,5"), com o qualificador separado. Espaços que o OCR
   põe no meio ("3, 2") são ignorados. Sem número: `not_numeric`.
3. **Unidade:** convertida para a unidade canônica do analito pela tabela do catálogo. Valor em % do leucograma
   diferencial vira valor absoluto pelo total de leucócitos do mesmo laudo. Sem conversão: `unit_unknown`.
4. **Faixa:** a do laudo ("70 a 99", "Desejável: < 190", "Até 32", "4,00 - 11,00") convertida junto com o valor; sem
   faixa no laudo, a do catálogo para o sexo e a idade da pessoa.
5. **Revisão (D7):** página lida por OCR (`ocr`), confiança abaixo de 0,90 (`low_confidence`), valor fora do intervalo
   plausível (`implausible`), valor que não está no texto (`value_not_in_source`) e os motivos acima. No exame: data de
   coleta ausente, inválida ou futura.

Nada aqui decide se um valor está fora da faixa: o status é da Fase 4.
"""

import re
from dataclasses import dataclass, field
from datetime import date

from rapidfuzz import fuzz, process

from health_body_api.catalog import Analyte, Catalog, normalize_name
from health_body_worker.extract_text import Page
from health_body_worker.extraction import ExtractedResult, Extraction

FUZZY_MIN_SCORE = 92
MIN_CONFIDENCE = 0.90

_QUALIFIER = re.compile(r"^\s*(<=|>=|≤|≥|<|>|inferior a|superior a|menor que|maior que|até)\s*", re.IGNORECASE)
_QUALIFIER_SYMBOL = {
    "<": "<",
    ">": ">",
    "<=": "<=",
    ">=": ">=",
    "≤": "<=",
    "≥": ">=",
    "inferior a": "<",
    "menor que": "<",
    "até": "<=",
    "superior a": ">",
    "maior que": ">",
}
_NUMBER = re.compile(r"[+-]?\d[\d.,]*")


@dataclass(frozen=True)
class Person:
    sex: str | None = None  # "F" ou "M"
    birth_date: date | None = None

    def age_on(self, day: date | None) -> int:
        if self.birth_date is None or day is None:
            return 30  # sem a data, uma idade adulta qualquer: as faixas do catálogo começam aos 18
        years = day.year - self.birth_date.year - ((day.month, day.day) < (self.birth_date.month, self.birth_date.day))
        return max(18, years)


@dataclass(frozen=True)
class NormalizedResult:
    analyte_slug: str | None
    name_text: str
    value_text: str
    value_num: float | None
    value_qualifier: str | None
    unit: str | None
    canonical_value: float | None
    reference_text: str | None
    ref_low: float | None
    ref_high: float | None
    ref_source: str | None
    flag: str | None
    confidence: float
    page: int
    segment: int
    bbox: dict[str, float] | None
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class NormalizedExam:
    lab_name: str | None
    collected_at: date | None
    results: tuple[NormalizedResult, ...]
    reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def needs_review(self) -> bool:
        return bool(self.reasons) or any(r.reasons for r in self.results)


def parse_number(text: str) -> float | None:
    """Número no formato brasileiro. "5.828" é cinco mil; "4,62" é quatro vírgula sessenta e dois."""
    compact = re.sub(r"(?<=[\d.,])\s+(?=\d)", "", text)  # "3, 2" do OCR
    m = _NUMBER.search(compact)
    if m is None:
        return None
    raw = m.group(0).rstrip(".,")
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif raw.count(".") == 1 and len(raw.split(".")[1]) != 3:
        pass  # ponto decimal ("5.4"), raro mas acontece
    else:
        raw = raw.replace(".", "")  # pontos de milhar
    try:
        return float(raw)
    except ValueError:
        return None


def parse_value(text: str) -> tuple[str | None, float | None]:
    m = _QUALIFIER.match(text)
    qualifier = _QUALIFIER_SYMBOL[m.group(1).lower()] if m else None
    return qualifier, parse_number(text[m.end() :] if m else text)


# \u2013 é o travessão curto, que alguns laudos usam entre os limites da faixa.
_RANGE = re.compile(r"(\d[\d.,]*)\s*(?:a|-|\u2013|até)\s*(\d[\d.,]*)", re.IGNORECASE)
_UPPER = re.compile(r"(?:<=|<|≤|até|inferior a|menor que)\s*(\d[\d.,]*)", re.IGNORECASE)
_LOWER = re.compile(r"(?:>=|>|≥|superior a|maior que|acima de)\s*(\d[\d.,]*)", re.IGNORECASE)


def parse_reference(text: str | None) -> tuple[float | None, float | None]:
    """Faixa escrita no laudo, na unidade do laudo."""
    if not text:
        return None, None
    body = re.sub(r"^\s*(?:vr|ref\.?|valores? de refer[eê]ncia|desej[aá]vel)\s*:?\s*", "", text, flags=re.IGNORECASE)
    if m := _RANGE.search(body):
        return parse_number(m.group(1)), parse_number(m.group(2))
    if m := _UPPER.search(body):
        return None, parse_number(m.group(1))
    if m := _LOWER.search(body):
        return parse_number(m.group(1)), None
    return None, None


def match_analyte(name: str, catalog: Catalog) -> tuple[Analyte | None, str | None]:
    exact = catalog.lookup(name)
    if exact is not None:
        return exact, None
    index = catalog.name_index()
    best = process.extractOne(normalize_name(name), list(index), scorer=fuzz.token_sort_ratio)
    if best is not None and best[1] >= FUZZY_MIN_SCORE:
        return catalog.get(index[best[0]]), "fuzzy_match"
    return None, "unmatched"


def _segment_info(pages: dict[int, Page], page: int, segment: int, value: str) -> tuple[float, dict[str, float] | None]:
    """Confiança e caixa do valor: 1 na camada de texto; no OCR, a menor confiança das palavras do valor."""
    p = pages.get(page)
    if p is None or segment >= len(p.segments):
        return 0.0, None
    s = p.segments[segment]
    bbox = {"x0": s.x0, "top": s.top, "x1": s.x1, "bottom": s.bottom}
    if p.kind == "text":
        return 1.0, bbox
    target = re.sub(r"\s+", "", value)
    confs = [
        w.conf
        for w in s.words
        if w.conf is not None and re.sub(r"\s+", "", w.text) and (w.text in value or target in w.text)
    ]
    if not confs:
        confs = [w.conf for w in s.words if w.conf is not None]
    return (round(min(confs) / 100, 3) if confs else 0.0), bbox


def _convert(analyte: Analyte, value: float | None, unit: str | None, totals: dict[str, float]) -> float | None:
    if value is None or unit is None:
        return None
    converted = analyte.to_canonical(value, unit)
    if converted is None and unit.strip() == "%" and analyte.percent_of and analyte.percent_of in totals:
        converted = round(value / 100 * totals[analyte.percent_of], analyte.decimals + 3)
    return converted


def normalize(
    extraction: Extraction, pages: list[Page], catalog: Catalog, person: Person, *, today: date | None = None
) -> NormalizedExam:
    today = today or date.today()
    by_number = {p.number: p for p in pages}
    exam_reasons = list(extraction.issues)
    if extraction.collected_at is not None and extraction.collected_at > today:
        exam_reasons.append("collected_at_future")
    sex, age = person.sex, person.age_on(extraction.collected_at)

    matched: list[tuple[ExtractedResult, Analyte | None, str | None]] = [
        (r, *match_analyte(r.name, catalog)) for r in extraction.results
    ]
    # Totais (ex.: leucócitos) para converter o diferencial em %.
    totals: dict[str, float] = {}
    for r, analyte, _ in matched:
        if analyte is not None and analyte.percent_of is None:
            _, value = parse_value(r.value_text)
            converted = analyte.to_canonical(value, r.unit) if value is not None and r.unit else None
            if converted is not None:
                totals.setdefault(analyte.slug, converted)

    results = []
    for r, analyte, match_issue in matched:
        reasons = list(r.issues)
        if match_issue:
            reasons.append(match_issue)
        qualifier, value = parse_value(r.value_text)
        if value is None:
            reasons.append("not_numeric")
        confidence, bbox = _segment_info(by_number, r.page, r.segment, r.value_text)
        page = by_number.get(r.page)
        if page is not None and page.kind == "image":
            reasons.append("ocr")
        if confidence < MIN_CONFIDENCE:
            reasons.append("low_confidence")
        canonical = ref_low = ref_high = None
        ref_source = None
        if analyte is not None:
            canonical = _convert(analyte, value, r.unit, totals)
            if value is not None and canonical is None:
                reasons.append("unit_unknown")
            if canonical is not None and not analyte.plausible.contains(canonical):
                reasons.append("implausible")
            low, high = parse_reference(r.reference_text)
            if (low is not None or high is not None) and r.unit:
                ref_low = analyte.to_canonical(low, r.unit) if low is not None else None
                ref_high = analyte.to_canonical(high, r.unit) if high is not None else None
                if (low is None or ref_low is not None) and (high is None or ref_high is not None):
                    ref_source = "lab"
            if ref_source is None:
                ref_low = ref_high = None
                catalog_range = analyte.reference_for(sex, age)
                if catalog_range is not None:
                    ref_low, ref_high, ref_source = catalog_range.low, catalog_range.high, "catalog"
        results.append(
            NormalizedResult(
                analyte.slug if analyte else None,
                r.name,
                r.value_text,
                value,
                qualifier,
                r.unit,
                canonical,
                r.reference_text,
                ref_low,
                ref_high,
                ref_source,
                r.flag,
                confidence,
                r.page,
                r.segment,
                bbox,
                tuple(dict.fromkeys(reasons)),
            )
        )
    return NormalizedExam(extraction.laboratory, extraction.collected_at, tuple(results), tuple(exam_reasons))
