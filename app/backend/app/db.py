"""PostgreSQL connection helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.config import get_database_url

EN_COACH_SCHEMA = "en_coach"
EXPECTED_TABLES = (
    "ec_users",
    "ec_learning_sessions",
    "ec_utterances",
    "ec_error_patterns",
    "ec_error_occurrences",
    "ec_review_tasks",
    "ec_learning_plans",
    "ec_learning_plan_items",
    "ec_analysis_jobs",
    "ec_llm_analysis_runs",
    "ec_llm_analysis_run_utterances",
    "ec_llm_analysis_findings",
)


@contextmanager
def database_connection() -> Iterator[psycopg.Connection[Any]]:
    """Yield a connection restricted to En-Coach's dedicated schema."""
    with psycopg.connect(get_database_url(), row_factory=dict_row) as connection:
        with connection.cursor() as cursor:
            cursor.execute(f"SET LOCAL search_path TO {EN_COACH_SCHEMA}")
        yield connection


def check_database_connection() -> None:
    """Raise unless PostgreSQL and the complete En-Coach schema are available."""
    with psycopg.connect(get_database_url(), autocommit=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute(f"SET search_path TO {EN_COACH_SCHEMA}")
            cursor.execute(
                """
                SELECT count(*) AS table_count
                FROM information_schema.tables
                WHERE table_schema = %s AND table_name = ANY(%s)
                """,
                (EN_COACH_SCHEMA, list(EXPECTED_TABLES)),
            )
            if cursor.fetchone()[0] != len(EXPECTED_TABLES):
                raise RuntimeError("En-Coach database schema is incomplete.")
