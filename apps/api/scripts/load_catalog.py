"""Carrega o catálogo de analitos (`catalog/analytes/*.yaml`) no banco. Pode repetir: só grava o que mudou.

Roda como dono das tabelas (`HB_MIGRATION_DATABASE_URL`), porque a API e o worker só leem o catálogo. Valida tudo
antes de gravar; um arquivo com erro não muda nada no banco.

Um analito que saiu do YAML não é apagado (resultados da Fase 3 em diante apontam para ele): o script avisa e
termina com erro, para a remoção ser feita por migração revisada.

Uso: `make catalog` (ou `uv run python scripts/load_catalog.py [--dir catalog/analytes]`).
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from health_body_api.catalog import Analyte, Catalog, CatalogError, load_catalog, normalize_name
from health_body_api.config import Settings


def _row(a: Analyte) -> dict[str, object]:
    return {
        "slug": a.slug,
        "loinc": a.loinc,
        "name_pt": a.name_pt,
        "category": a.category,
        "canonical_unit": a.canonical_unit,
        "decimals": a.decimals,
        "units": json.dumps({u: [c.factor, c.offset] for u, c in sorted(a.conversions().items())}),
        "percent_of": a.percent_of,
        "reference": json.dumps([r.model_dump(exclude_none=True) for r in a.reference]),
        "critical_low": None if a.critical is None else a.critical.low,
        "critical_high": None if a.critical is None else a.critical.high,
        "plausible_min": a.plausible.min,
        "plausible_max": a.plausible.max,
        "clinical_review": a.clinical_review,
    }


_UPSERT = text(
    """
    INSERT INTO analytes (slug, loinc, name_pt, category, canonical_unit, decimals, units, percent_of, reference,
                          critical_low, critical_high, plausible_min, plausible_max, clinical_review)
    VALUES (:slug, :loinc, :name_pt, :category, :canonical_unit, :decimals, CAST(:units AS jsonb), :percent_of,
            CAST(:reference AS jsonb), :critical_low, :critical_high, :plausible_min, :plausible_max,
            :clinical_review)
    ON CONFLICT (slug) DO UPDATE SET
        loinc = EXCLUDED.loinc, name_pt = EXCLUDED.name_pt, category = EXCLUDED.category,
        canonical_unit = EXCLUDED.canonical_unit, decimals = EXCLUDED.decimals, units = EXCLUDED.units,
        percent_of = EXCLUDED.percent_of, reference = EXCLUDED.reference, critical_low = EXCLUDED.critical_low,
        critical_high = EXCLUDED.critical_high, plausible_min = EXCLUDED.plausible_min,
        plausible_max = EXCLUDED.plausible_max, clinical_review = EXCLUDED.clinical_review, updated_at = now()
    WHERE (analytes.loinc, analytes.name_pt, analytes.category, analytes.canonical_unit, analytes.decimals,
           analytes.units, analytes.percent_of, analytes.reference, analytes.critical_low, analytes.critical_high,
           analytes.plausible_min, analytes.plausible_max, analytes.clinical_review)
          IS DISTINCT FROM
          (EXCLUDED.loinc, EXCLUDED.name_pt, EXCLUDED.category, EXCLUDED.canonical_unit, EXCLUDED.decimals,
           EXCLUDED.units, EXCLUDED.percent_of, EXCLUDED.reference, EXCLUDED.critical_low, EXCLUDED.critical_high,
           EXCLUDED.plausible_min, EXCLUDED.plausible_max, EXCLUDED.clinical_review)
    """
)


async def load(engine: AsyncEngine, catalog: Catalog) -> tuple[int, list[str]]:
    """Grava numa transação. Devolve (analitos inseridos ou alterados, slugs no banco que saíram do YAML)."""
    async with engine.begin() as conn:
        # Um carregamento por vez (dois ao mesmo tempo poderiam disputar os sinônimos).
        await conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('health_body.load_catalog'))"))
        changed = 0
        for a in catalog.analytes:
            result = await conn.execute(_UPSERT, _row(a))
            changed += result.rowcount  # type: ignore[attr-defined]
        await conn.execute(text("DELETE FROM analyte_synonyms"))
        names = {a.slug: a for a in catalog.analytes}
        rows = []
        for norm, slug in sorted(catalog.name_index().items()):
            original = next(n for n in names[slug].names() if normalize_name(n) == norm)
            rows.append({"n": norm, "s": slug, "t": original})
        await conn.execute(
            text("INSERT INTO analyte_synonyms (text_norm, analyte_slug, text) VALUES (:n, :s, :t)"), rows
        )
        in_db = {r[0] for r in (await conn.execute(text("SELECT slug FROM analytes"))).all()}
    return changed, sorted(in_db - set(names))


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, default=None, help="pasta com os YAML (padrão: catalog/analytes)")
    args = parser.parse_args(argv)
    try:
        catalog = load_catalog(args.dir)
    except CatalogError as exc:
        print(f"catálogo inválido: {exc}", file=sys.stderr)
        return 1
    settings = Settings()
    if settings.migration_database_url is None:
        print("HB_MIGRATION_DATABASE_URL é obrigatória", file=sys.stderr)
        return 2
    engine = create_async_engine(settings.migration_database_url.get_secret_value())
    try:
        changed, orphans = await load(engine, catalog)
    finally:
        await engine.dispose()
    print(f"catálogo: {len(catalog)} analito(s), {changed} inserido(s) ou alterado(s)")
    if orphans:
        print(f"no banco e fora do YAML (remova por migração): {', '.join(orphans)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
