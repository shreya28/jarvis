"""Migrations: full down/up cycle and no drift between models and migrations."""

from __future__ import annotations

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from jarvis.db.models import metadata
from tests.conftest import alembic_config


def test_single_head(migrated_db: str) -> None:
    script = ScriptDirectory.from_config(alembic_config(migrated_db))
    assert len(script.get_heads()) == 1


def test_downgrade_to_base_and_back(migrated_db: str) -> None:
    cfg = alembic_config(migrated_db)
    command.downgrade(cfg, "base")
    engine = create_engine(migrated_db)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"users", "sessions", "audit_events", "notifications", "user_settings"}.isdisjoint(tables)
        command.upgrade(cfg, "head")
        tables = set(inspect(engine).get_table_names())
        assert {"users", "sessions", "audit_events", "alembic_version"} <= tables
    finally:
        engine.dispose()


def test_models_match_migrations(migrated_db: str) -> None:
    engine = create_engine(migrated_db)
    try:
        with engine.connect() as conn:
            ctx = MigrationContext.configure(conn, opts={"compare_type": True})
            diff = compare_metadata(ctx, metadata)
    finally:
        engine.dispose()
    assert diff == [], f"Models and migrations differ: {diff}"
