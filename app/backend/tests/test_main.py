from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import main

client = TestClient(main.app)


def test_healthz_reports_liveness() -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_returns_503_without_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(HTTPException) as error:
        main.readyz()

    assert error.value.status_code == 503
    assert error.value.detail == "database unavailable"


def test_readyz_reports_ready_when_database_is_reachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://en_coach:change-me@localhost:5432/en_coach",
    )
    monkeypatch.setattr(main, "check_database_connection", lambda: None)

    response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
