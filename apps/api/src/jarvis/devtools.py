"""Developer utilities. `python -m jarvis.devtools reset-test-db`

Only ever touches the *test* database: the command refuses to run unless JARVIS_ENV=test, and it
connects with `effective_database_url`, which points at JARVIS_TEST_DATABASE_URL in that mode.
"""

from __future__ import annotations

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from jarvis.core.config import Environment, get_settings
from jarvis.db.models import metadata


def reset_test_db() -> int:
    settings = get_settings()
    if settings.env != Environment.TEST:
        print("Refusing: set JARVIS_ENV=test. This command only resets the test database.", file=sys.stderr)
        return 2
    url = settings.effective_database_url
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")
    tables = ", ".join(t.name for t in reversed(metadata.sorted_tables))
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    engine.dispose()
    print("Test database reset.")
    return 0


def main(argv: list[str]) -> int:
    if argv[1:] == ["reset-test-db"]:
        return reset_test_db()
    print("usage: python -m jarvis.devtools reset-test-db", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
