from __future__ import annotations

import os

import pytest

from scripts import run_e2e_harness


def test_harness_requires_an_explicit_test_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENV_FILE", "")
    monkeypatch.delenv(run_e2e_harness.TEST_DATABASE_URL_ENV, raising=False)

    with pytest.raises(RuntimeError, match="EN_COACH_TEST_DATABASE_URL is required"):
        run_e2e_harness.configure_test_environment()


def test_harness_rejects_the_shared_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENV_FILE", "")
    monkeypatch.setenv(
        run_e2e_harness.TEST_DATABASE_URL_ENV,
        "postgresql://localhost/ohmyenglish",
    )

    with pytest.raises(RuntimeError, match="must end in _test or _smoke"):
        run_e2e_harness.configure_test_environment()


def test_harness_configures_an_isolated_test_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in (
        "ENV_FILE",
        "DATABASE_URL",
        "ENVIRONMENT",
        "AUTH_MODE",
        "AUTH_TOKEN",
        "AUTH_USER_ID",
    ):
        monkeypatch.setenv(key, f"original-{key.lower()}")
    monkeypatch.setenv(
        run_e2e_harness.TEST_DATABASE_URL_ENV,
        "postgresql://localhost/en_coach_harness_test",
    )

    user_id = run_e2e_harness.configure_test_environment()

    assert os.environ["ENV_FILE"] == ""
    assert os.environ["DATABASE_URL"].endswith("/en_coach_harness_test")
    assert os.environ["AUTH_USER_ID"] == str(user_id)
    assert os.environ["AUTH_MODE"] == "static_bearer"
