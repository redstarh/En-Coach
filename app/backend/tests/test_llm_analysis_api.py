from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app import main
from app.services import LLMAnalysisRun

USER_ID = UUID("00000000-0000-0000-0000-000000000001")
RUN_ID = UUID("00000000-0000-0000-0000-000000000999")

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def static_bearer_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_MODE", "static_bearer")
    monkeypatch.setenv("AUTH_TOKEN", "test-secret")
    monkeypatch.setenv("AUTH_USER_ID", str(USER_ID))


def headers() -> dict[str, str]:
    return {"Authorization": "Bearer test-secret"}


def analysis_run(*, analysis_mode: str = "incremental", applied: bool = False) -> LLMAnalysisRun:
    now = datetime.now(UTC)
    return LLMAnalysisRun(
        id=RUN_ID,
        user_id=USER_ID,
        trigger_type="manual",
        analysis_mode=analysis_mode,
        apply_results=analysis_mode == "incremental",
        status="succeeded" if applied else "pending",
        scheduled_for=None,
        window_start=now,
        window_end=now,
        report_text=None if not applied else "텍스트 분석 리포트",
        report_json={},
        input_tokens=0,
        output_tokens=0,
        cost_usd=0.0,
        applied_at=now if applied else None,
        created=True,
    )


def test_manual_cumulative_analysis_is_queued_as_report_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main,
        "enqueue_manual_llm_analysis",
        lambda user_id, mode: analysis_run(analysis_mode=mode),
    )

    response = client.post(
        "/v1/llm-analyses",
        headers=headers(),
        json={"user_id": str(USER_ID), "analysis_mode": "cumulative"},
    )

    assert response.status_code == 202
    assert response.json()["analysis_mode"] == "cumulative"
    assert response.json()["apply_results"] is False


def test_apply_endpoint_returns_the_explicitly_applied_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "get_llm_analysis_run_user_id", lambda run_id: USER_ID)
    monkeypatch.setattr(
        main,
        "apply_llm_analysis_results",
        lambda run_id: analysis_run(analysis_mode="cumulative", applied=True),
    )

    response = client.post(f"/v1/llm-analyses/{RUN_ID}/apply", headers=headers())

    assert response.status_code == 200
    assert response.json()["applied_at"] is not None
