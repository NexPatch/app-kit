"""Database migrations: the SQL files in ``migrations/``, applied in order at start.

In an app: ``db.migrate(conn, HERE.parent / "migrations")`` (``platform.connect()``).

A file is named ``NNNN_what.sql`` (``0001_notes.sql``). Each one runs once:
the table ``schema_migrations`` records the names already applied. All
pending files run in one transaction under an advisory lock, so two copies
of the app starting together (apphost's two slots during a deploy) never
apply one twice, and a failing file applies none.

Never change a file that was applied: add a new one.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import psycopg

# The app's migrations folder: ``migrations/`` next to app.toml.
MIGRATIONS_DIR = Path("migrations")
NAME_RE = re.compile(r"^\d{4}_[a-z0-9_]+\.sql$")
LOCK_KEY = 7_311_008_023  # any fixed number; the same in every copy of the app


class MigrationError(RuntimeError):
    """The migrations folder is not as expected."""


def migration_files(directory: Path = MIGRATIONS_DIR) -> list[Path]:
    """The migration files, in the order they run."""
    if not directory.is_dir():
        return []
    files = sorted(p for p in directory.iterdir() if p.suffix == ".sql")
    wrong = [p.name for p in files if not NAME_RE.match(p.name)]
    if wrong:
        raise MigrationError(f"migration names must look like 0001_what.sql: {wrong}")
    numbers = [p.name[:4] for p in files]
    if len(set(numbers)) != len(numbers):
        raise MigrationError(f"two migrations share a number: {[p.name for p in files]}")
    return files


def pending(applied: set[str], files: list[Path]) -> list[Path]:
    """The files not applied yet."""
    return [p for p in files if p.name not in applied]


def migrate(conn: psycopg.Connection, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply the pending migrations; return their names."""
    files = migration_files(directory)
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " name text PRIMARY KEY,"
            " applied_at timestamptz NOT NULL DEFAULT now())"
        )
        applied = {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}
        done = []
        for path in pending(applied, files):
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
            done.append(path.name)
    return done
