"""Regras da análise (Fase 4): leitura e validação de `catalog/rules/v<versão>.yaml`.

As regras ficam versionadas no repositório, como o catálogo, e mudam só por PR. Cada resultado e cada nota guardam a
versão com que foram calculados; uma versão nova faz o worker reprocessar (decisão D11 do plano da Fase 4). Os
parâmetros estão marcados como "a revisar" até a revisão clínica (decisão D1).

A API e o worker leem pelo mesmo módulo, para nunca discordarem.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

_FILE = re.compile(r"^v(\d+)\.yaml$")

Fraction = Annotated[float, Field(ge=0, le=1)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StatusRules(_Model):
    abnormal_margin: Fraction
    near_limit_margin: Fraction


class TrendRules(_Model):
    stable_margin: Fraction
    step_flat_margin: Fraction
    streak_min: Annotated[int, Field(ge=2)]


class ScoreLabel(_Model):
    min: Annotated[float, Field(ge=0, le=100)]
    label: Annotated[str, Field(min_length=1, max_length=40)]


class ScoreRules(_Model):
    boundary: Annotated[float, Field(ge=0, le=100)]
    quarter: Annotated[float, Field(ge=0, le=100)]
    far: Annotated[float, Field(ge=0, le=100)]
    critical: Annotated[float, Field(ge=0, le=100)]
    tau_days: Annotated[float, Field(gt=0)]
    window_days: Annotated[int, Field(gt=0)]
    min_analytes: Annotated[int, Field(ge=1)]
    min_categories: Annotated[int, Field(ge=1)]
    trend_adjust_max: Annotated[float, Field(ge=0, le=50)]
    weights: dict[str, Annotated[float, Field(gt=0)]]
    # Rótulo da nota (v2, Fase 5): sem rótulos (v1), a tela mostra só o número.
    labels: tuple[ScoreLabel, ...] = ()

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not (100 >= self.boundary >= self.quarter >= self.far >= self.critical):
            raise ValueError("as notas precisam cair: 100 >= boundary >= quarter >= far >= critical")
        if self.labels:
            mins = [x.min for x in self.labels]
            if mins != sorted(set(mins), reverse=True) or mins[-1] != 0:
                raise ValueError("labels: `min` em ordem decrescente, sem repetir, terminando em 0")
        return self

    def label_for(self, score: float | None) -> str | None:
        """A palavra da nota (`None` sem nota ou sem rótulos nas regras)."""
        if score is None:
            return None
        return next((x.label for x in self.labels if score >= x.min), None)


class Rules(_Model):
    version: Annotated[int, Field(ge=1)]
    clinical_review: Literal["pending", "reviewed"]
    status: StatusRules
    trend: TrendRules
    score: ScoreRules


class RulesError(ValueError):
    pass


def default_rules_dir() -> Path:
    """`catalog/rules` na raiz do repositório."""
    return Path(__file__).resolve().parents[4] / "catalog" / "rules"


def load_rules(directory: Path | None = None, version: int | None = None) -> Rules:
    """Lê a versão pedida ou, sem ela, a mais nova. O número do arquivo precisa bater com o `version` de dentro."""
    directory = directory or default_rules_dir()
    files = {int(m.group(1)): p for p in directory.glob("v*.yaml") if (m := _FILE.match(p.name))}
    if not files:
        raise RulesError(f"nenhum arquivo v<N>.yaml em {directory}")
    wanted = version if version is not None else max(files)
    path = files.get(wanted)
    if path is None:
        raise RulesError(f"versão {wanted} das regras não existe em {directory}")
    try:
        rules = Rules.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (yaml.YAMLError, ValidationError) as exc:
        raise RulesError(f"{path.name}: {exc}") from exc
    if rules.version != wanted:
        raise RulesError(f"{path.name}: o arquivo diz version {rules.version}")
    return rules
