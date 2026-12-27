"""Carga do catálogo no banco (Fase 3, PR 1): idempotente, só o dono escreve, a API e o worker leem."""

import sys
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from health_body_api.catalog import load_catalog, normalize_name
from health_body_api.db import Database

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from load_catalog import load, main

pytestmark = pytest.mark.db


async def test_carga_grava_o_catalogo_e_repetir_nao_muda_nada(migrator_engine: AsyncEngine, app_db: Database) -> None:
    catalog = load_catalog()
    await load(migrator_engine, catalog)
    changed, orphans = await load(migrator_engine, catalog)
    assert changed == 0
    assert orphans == []
    async with app_db.session() as s:
        count = (await s.execute(text("SELECT count(*) FROM analytes"))).scalar_one()
        row = (
            await s.execute(
                text(
                    "SELECT a.slug, a.units ->> 'mmol/l', a.reference FROM analyte_synonyms s "
                    "JOIN analytes a ON a.slug = s.analyte_slug WHERE s.text_norm = :n"
                ),
                {"n": normalize_name("Glicemia de jejum")},
            )
        ).one()
        synonyms = (await s.execute(text("SELECT count(*) FROM analyte_synonyms"))).scalar_one()
    assert count == 60
    assert row[0] == "glicose-jejum"
    assert row[1] == "[18.016, 0.0]"
    assert row[2] == [{"age_min": 18, "low": 70.0, "high": 99.0}]
    assert synonyms == len(catalog.name_index())


async def test_api_e_worker_so_leem_o_catalogo(
    migrator_engine: AsyncEngine, app_db: Database, worker_db: Database
) -> None:
    await load(migrator_engine, load_catalog())
    for db in (app_db, worker_db):
        async with db.session() as s:
            assert (await s.execute(text("SELECT count(*) FROM analytes"))).scalar_one() == 60
        for stmt in (
            "UPDATE analytes SET name_pt = 'x' WHERE slug = 'tsh'",
            "DELETE FROM analyte_synonyms",
            "INSERT INTO analyte_synonyms (text_norm, analyte_slug, text) VALUES ('x', 'tsh', 'x')",
        ):
            with pytest.raises(DBAPIError):
                async with db.session() as s:
                    await s.execute(text(stmt))


async def test_mudanca_no_yaml_atualiza_e_analito_removido_e_avisado(
    migrator_engine: AsyncEngine, tmp_path: Path
) -> None:
    catalog = load_catalog()
    await load(migrator_engine, catalog)
    async with migrator_engine.begin() as conn:
        await conn.execute(text("UPDATE analytes SET name_pt = 'Nome antigo' WHERE slug = 'tsh'"))
        await conn.execute(
            text(
                "INSERT INTO analytes (slug, loinc, name_pt, category, canonical_unit, decimals, units, reference, "
                "plausible_min, plausible_max) VALUES ('fora-do-yaml', '0000-0', 'X', 'hemograma', 'g/dL', 0, "
                "'{}'::jsonb, '[]'::jsonb, 0, 1)"
            )
        )
    try:
        changed, orphans = await load(migrator_engine, catalog)
        assert changed == 1
        assert orphans == ["fora-do-yaml"]
    finally:
        async with migrator_engine.begin() as conn:
            await conn.execute(text("DELETE FROM analytes WHERE slug = 'fora-do-yaml'"))


async def test_script_recusa_catalogo_invalido_sem_tocar_no_banco(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "ruim.yaml").write_text("category: hemograma\nanalytes: [{slug: x}]\n", encoding="utf-8")
    assert await main(["--dir", str(tmp_path)]) == 1
    assert "catálogo inválido" in capsys.readouterr().err


async def test_script_precisa_da_url_do_dono(capsys: pytest.CaptureFixture[str]) -> None:
    assert await main([]) == 2
    assert "HB_MIGRATION_DATABASE_URL" in capsys.readouterr().err


async def test_script_carrega_e_informa(
    migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HB_MIGRATION_DATABASE_URL", migrator_engine.url.render_as_string(hide_password=False))
    assert await main([]) == 0
    assert "catálogo: 60 analito(s)" in capsys.readouterr().out
