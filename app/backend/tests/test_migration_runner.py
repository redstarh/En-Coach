from __future__ import annotations

from scripts import apply_migrations


def test_migration_files_are_ordered_and_immutable() -> None:
    migrations = apply_migrations.migration_files()

    assert [path.name for path in migrations] == [
        "001_initial_schema.sql",
        "002_move_legacy_public_tables_to_en_coach.sql",
        "003_llm_analysis.sql",
    ]
    assert all(len(apply_migrations.checksum(path)) == 64 for path in migrations)


def test_migrations_only_create_prefixed_en_coach_tables() -> None:
    initial_migration = (
        apply_migrations.MIGRATIONS_DIRECTORY / "001_initial_schema.sql"
    ).read_text()

    assert "SET search_path TO en_coach;" in initial_migration
    assert "search_path TO en_coach, public" not in initial_migration
    assert "CREATE TABLE ec_users" in initial_migration
    assert "CREATE TABLE users" not in initial_migration
