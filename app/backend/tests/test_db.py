from __future__ import annotations

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from app import db


class FakeCursor:
    def __init__(self, table_count: int = len(db.EXPECTED_TABLES)) -> None:
        self.commands: list[tuple[str, object | None]] = []
        self.table_count = table_count

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, query: str, params: object | None = None) -> None:
        self.commands.append((query, params))

    def fetchone(self) -> tuple[int]:
        return (self.table_count,)


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self.fake_cursor = cursor

    def cursor(self) -> FakeCursor:
        return self.fake_cursor


@contextmanager
def fake_connect(
    cursor: FakeCursor,
    *args: object,
    **kwargs: object,
) -> Iterator[FakeConnection]:
    yield FakeConnection(cursor)


def test_database_connection_restricts_search_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = FakeCursor()
    monkeypatch.setenv("DATABASE_URL", "postgresql://example")
    monkeypatch.setattr(db.psycopg, "connect", lambda *args, **kwargs: fake_connect(cursor))

    with db.database_connection():
        pass

    assert cursor.commands == [
        ("SET LOCAL search_path TO en_coach", None),
    ]


def test_readiness_requires_all_en_coach_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = FakeCursor()
    monkeypatch.setenv("DATABASE_URL", "postgresql://example")
    monkeypatch.setattr(db.psycopg, "connect", lambda *args, **kwargs: fake_connect(cursor))

    db.check_database_connection()

    assert cursor.commands[0] == ("SET search_path TO en_coach", None)
    assert cursor.commands[1][1] == ("en_coach", list(db.EXPECTED_TABLES))


def test_readiness_rejects_an_incomplete_en_coach_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = FakeCursor(table_count=len(db.EXPECTED_TABLES) - 1)
    monkeypatch.setenv("DATABASE_URL", "postgresql://example")
    monkeypatch.setattr(db.psycopg, "connect", lambda *args, **kwargs: fake_connect(cursor))

    with pytest.raises(RuntimeError, match="schema is incomplete"):
        db.check_database_connection()
