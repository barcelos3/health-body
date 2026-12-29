"""Catálogo de analitos (Fase 3, tarefa 3.1): leitura e validação de `catalog/analytes/*.yaml`.

O catálogo é a fonte das faixas, unidades e limites que as regras usam. Fica versionado no repositório, muda só por
PR e é carregado no banco por `scripts/load_catalog.py` (`make catalog`). Os valores clínicos estão marcados como
"a revisar" até a revisão do profissional de saúde (Fase 4).

Este módulo também normaliza nomes e unidades e converte valores para a unidade canônica, para a extração (Fase 3,
PR 7) casar o que o laudo escreve com o analito certo.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

CATEGORIES = (
    "hemograma",
    "glicose",
    "lipidios",
    "figado",
    "rins",
    "tireoide",
    "vitaminas-minerais",
    "inflamacao",
    "eletrolitos",
)
ADULT_AGE = 18  # o app é só para maiores de 18 anos

_SUPERSCRIPT_POWERS = {"10¹²": "10^12", "10⁹": "10^9", "10⁶": "10^6", "10³": "10^3"}
_NAME_DROP = re.compile(r"[^a-z0-9+%]+")
_SPACES = re.compile(r"\s+")


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_name(text: str) -> str:
    """Forma de comparação de nomes: sem acento, minúsculas, só letras, números, `+` e `%`, um espaço entre partes.

    `+` fica porque distingue analitos ("Ca++" é o cálcio iônico, "Ca" é o total).
    """
    return _NAME_DROP.sub(" ", _strip_accents(text).lower()).strip()


def normalize_unit(text: str) -> str:
    """Forma de comparação de unidades: "µUI/mL", "uUI/ml" e "μUI/mL" ficam iguais; "x10³/µL" vira "x10^3/ul"."""
    s = text.strip().replace("\u00d7", "x")  # sinal de multiplicação
    for sup, plain in _SUPERSCRIPT_POWERS.items():
        s = s.replace(sup, plain)
    # NFKC troca o sinal de micro (U+00B5) pela letra grega mi (U+03BC), ² e ³ por 2 e 3, ª por a.
    s = unicodedata.normalize("NFKC", s).replace("\u03bc", "u")
    s = _SPACES.sub("", s).lower()
    return re.sub(r"(?<!x)10\^", "x10^", s)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Conversion(_Model):
    """valor_canônico = valor * factor + offset."""

    factor: Annotated[float, Field(gt=0)]
    offset: float = 0.0

    def apply(self, value: float) -> float:
        return value * self.factor + self.offset


class Range(_Model):
    """Faixa de referência para um sexo (ou os dois) e uma idade. Sem um dos limites, vale só o outro."""

    sex: Literal["F", "M"] | None = None
    age_min: Annotated[int, Field(ge=ADULT_AGE)] = ADULT_AGE
    age_max: Annotated[int, Field(le=130)] | None = None
    low: float | None = None
    high: float | None = None

    @model_validator(mode="after")
    def _bounds(self) -> Self:
        if self.low is None and self.high is None:
            raise ValueError("a faixa precisa de pelo menos um limite")
        if self.low is not None and self.high is not None and self.low >= self.high:
            raise ValueError("low precisa ser menor que high")
        if self.age_max is not None and self.age_max < self.age_min:
            raise ValueError("age_max precisa ser maior ou igual a age_min")
        return self

    def covers(self, sex: str | None, age: int) -> bool:
        return (
            (self.sex is None or self.sex == sex)
            and age >= self.age_min
            and (self.age_max is None or age <= self.age_max)
        )


class Limits(_Model):
    low: float | None = None
    high: float | None = None

    @model_validator(mode="after")
    def _bounds(self) -> Self:
        if self.low is None and self.high is None:
            raise ValueError("informe low, high ou os dois")
        if self.low is not None and self.high is not None and self.low >= self.high:
            raise ValueError("low precisa ser menor que high")
        return self


class Plausible(_Model):
    min: float
    max: float

    @model_validator(mode="after")
    def _bounds(self) -> Self:
        if self.min >= self.max:
            raise ValueError("min precisa ser menor que max")
        return self

    def contains(self, value: float) -> bool:
        return self.min <= value <= self.max


Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)]
Loinc = Annotated[str, StringConstraints(pattern=r"^\d{1,7}-\d$")]
NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


def loinc_check_digit_ok(code: str) -> bool:
    """Dígito verificador do LOINC (módulo 10, o mesmo do Luhn sobre a parte numérica)."""
    number, check = code.split("-")
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            d = d - 9 if d > 9 else d
        total += d
    return (10 - total % 10) % 10 == int(check)


class Analyte(_Model):
    slug: Slug
    loinc: Loinc
    name_pt: NonEmpty
    category: Literal[CATEGORIES]  # type: ignore[valid-type]
    canonical_unit: NonEmpty
    decimals: Annotated[int, Field(ge=0, le=4)]
    units: Mapping[NonEmpty, float | Conversion]
    percent_of: Slug | None = None
    synonyms: tuple[NonEmpty, ...] = ()
    reference: Annotated[tuple[Range, ...], Field(min_length=1)]
    critical: Limits | None = None
    plausible: Plausible
    clinical_review: Literal["pending", "reviewed"] = "pending"

    @field_validator("loinc")
    @classmethod
    def _check_digit(cls, value: str) -> str:
        if not loinc_check_digit_ok(value):
            raise ValueError(f"dígito verificador do LOINC inválido: {value}")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        conversions = self.conversions()
        canonical = conversions.get(normalize_unit(self.canonical_unit))
        if canonical is None or canonical.factor != 1 or canonical.offset != 0:
            raise ValueError(f"{self.slug}: a unidade canônica precisa estar em units com fator 1")
        if len(conversions) != len(self.units):
            raise ValueError(f"{self.slug}: duas unidades ficam iguais depois de normalizadas")
        seen: set[tuple[str | None, int]] = set()
        for r in self.reference:
            key = (r.sex, r.age_min)
            if key in seen:
                raise ValueError(f"{self.slug}: faixa repetida para sexo {r.sex} a partir de {r.age_min} anos")
            seen.add(key)
            for bound in (r.low, r.high):
                if bound is not None and not self.plausible.contains(bound):
                    raise ValueError(f"{self.slug}: limite da faixa {bound} fora do intervalo plausível")
        if self.critical is not None:
            for bound in (self.critical.low, self.critical.high):
                if bound is not None and not self.plausible.contains(bound):
                    raise ValueError(f"{self.slug}: limite crítico {bound} fora do intervalo plausível")
            # O limite crítico fica além da faixa de qualquer sexo e idade (senão, "normal" e "crítico" se cruzam).
            for r in self.reference:
                if self.critical.low is not None and r.low is not None and self.critical.low >= r.low:
                    raise ValueError(f"{self.slug}: limite crítico baixo {self.critical.low} dentro da faixa")
                if self.critical.high is not None and r.high is not None and self.critical.high <= r.high:
                    raise ValueError(f"{self.slug}: limite crítico alto {self.critical.high} dentro da faixa")
        return self

    def conversions(self) -> dict[str, Conversion]:
        """Unidades aceitas, já normalizadas, com a conversão para a canônica."""
        out: dict[str, Conversion] = {}
        for unit, conv in self.units.items():
            out[normalize_unit(unit)] = conv if isinstance(conv, Conversion) else Conversion(factor=conv)
        return out

    def to_canonical(self, value: float, unit: str) -> float | None:
        """Converte para a unidade canônica; `None` quando a unidade não é conhecida para este analito."""
        conv = self.conversions().get(normalize_unit(unit))
        return None if conv is None else round(conv.apply(value), self.decimals + 3)

    def reference_for(self, sex: str | None, age: int) -> Range | None:
        """A faixa mais específica: a do sexo da pessoa antes da que vale para os dois."""
        matches = [r for r in self.reference if r.covers(sex, age)]
        matches.sort(key=lambda r: (r.sex is None, -r.age_min))
        return matches[0] if matches else None

    def names(self) -> tuple[str, ...]:
        return (self.name_pt, *self.synonyms)


class CatalogFile(_Model):
    category: Literal[CATEGORIES]  # type: ignore[valid-type]
    analytes: tuple[dict[str, object], ...]


class CatalogError(ValueError):
    pass


@dataclass(frozen=True)
class Catalog:
    analytes: tuple[Analyte, ...]
    _by_slug: Mapping[str, Analyte]
    _by_name: Mapping[str, str]

    @classmethod
    def build(cls, analytes: Iterable[Analyte]) -> Catalog:
        items = tuple(analytes)
        by_slug: dict[str, Analyte] = {}
        by_loinc: dict[str, str] = {}
        by_name: dict[str, str] = {}
        for a in items:
            if a.slug in by_slug:
                raise CatalogError(f"slug repetido: {a.slug}")
            by_slug[a.slug] = a
            if a.loinc in by_loinc:
                raise CatalogError(f"LOINC {a.loinc} em {by_loinc[a.loinc]} e {a.slug}")
            by_loinc[a.loinc] = a.slug
            for name in a.names():
                key = normalize_name(name)
                other = by_name.get(key)
                if other is not None and other != a.slug:
                    raise CatalogError(f"o nome {name!r} serve para {other} e {a.slug}")
                by_name[key] = a.slug
        for a in items:
            if a.percent_of is not None:
                target = by_slug.get(a.percent_of)
                if target is None:
                    raise CatalogError(f"{a.slug}: percent_of aponta para {a.percent_of}, que não existe")
                if normalize_unit(target.canonical_unit) != normalize_unit(a.canonical_unit):
                    raise CatalogError(f"{a.slug}: percent_of precisa da mesma unidade canônica de {target.slug}")
        return cls(items, by_slug, by_name)

    def __len__(self) -> int:
        return len(self.analytes)

    def get(self, slug: str) -> Analyte | None:
        return self._by_slug.get(slug)

    def lookup(self, name: str) -> Analyte | None:
        """Casamento exato pelo nome normalizado (nome principal ou sinônimo)."""
        slug = self._by_name.get(normalize_name(name))
        return None if slug is None else self._by_slug[slug]

    def name_index(self) -> Mapping[str, str]:
        """Nome normalizado → slug (para carregar `analyte_synonyms`)."""
        return dict(self._by_name)


def default_catalog_dir() -> Path:
    """`catalog/analytes` na raiz do repositório (a API roda a partir do repositório)."""
    return Path(__file__).resolve().parents[4] / "catalog" / "analytes"


def load_catalog(directory: Path | None = None) -> Catalog:
    """Lê e valida todos os arquivos. Qualquer erro levanta `CatalogError` com o arquivo e o motivo."""
    directory = directory or default_catalog_dir()
    files = sorted(directory.glob("*.yaml"))
    if not files:
        raise CatalogError(f"nenhum arquivo .yaml em {directory}")
    analytes: list[Analyte] = []
    for path in files:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            parsed = CatalogFile.model_validate(raw)
            analytes.extend(Analyte.model_validate({**item, "category": parsed.category}) for item in parsed.analytes)
        except (yaml.YAMLError, ValueError) as exc:
            raise CatalogError(f"{path.name}: {exc}") from exc
    return Catalog.build(analytes)
