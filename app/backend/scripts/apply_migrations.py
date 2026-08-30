"""Apply En-Coach SQL migrations and track them inside the en_coach schema."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psycopg

from app.config import get_database_url

MIGRATIONS_DIRECTORY = Path(__file__).resolve().parents[3] / "db" / "migrations"
MIGRATION_LOCK_KEY = "en_coach_schema_migrations"


def migration_files() -> list[Path]:
    """Return the immutable, filename-ordered SQL migration files."""
    return sorted(MIGRATIONS_DIRECTORY.glob("[0-9][0-9][0-9]_*.sql"))


def checksum(path: Path) -> str:
    """Return a stable checksum used to detect edited applied migrations."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def apply_migrations() -> list[str]:
    """Apply pending migrations under one PostgreSQL advisory lock."""
    applied: list[str] = []
    with psycopg.connect(get_database_url()) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(hashtext(%s))", (MIGRATION_LOCK_KEY,))
            cursor.execute("CREATE SCHEMA IF NOT EXISTS en_coach")
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS en_coach.schema_migrations (
                    filename text PRIMARY KEY,
                    checksum text NOT NULL,
                    applied_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )

            for path in migration_files():
                file_checksum = checksum(path)
                cursor.execute(
                    """
                    SELECT checksum
                    FROM en_coach.schema_migrations
                    WHERE filename = %s
                    """,
                    (path.name,),
                )
                existing = cursor.fetchone()
                if existing is not None:
                    if existing[0] != file_checksum:
                        raise RuntimeError(
                            f"Applied migration has changed: {path.name}. "
                            "Create a new migration instead."
                        )
                    continue

                cursor.execute(path.read_text())
                cursor.execute(
                    """
                    INSERT INTO en_coach.schema_migrations (filename, checksum)
                    VALUES (%s, %s)
                    """,
                    (path.name, file_checksum),
                )
                applied.append(path.name)
            cursor.execute("SELECT pg_advisory_unlock(hashtext(%s))", (MIGRATION_LOCK_KEY,))
    return applied


if __name__ == "__main__":
    migration_names = apply_migrations()
    message = "No pending migrations." if not migration_names else ", ".join(migration_names)
    print(message)
