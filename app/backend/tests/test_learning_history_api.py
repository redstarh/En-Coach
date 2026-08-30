from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi.testclient import TestClient

from app import main
from app.services import (
    CompletedSession,
    IdempotencyConflictError,
    StoredUtterance,
)

client = TestClient(main.app)

USER_ID = UUID("00000000-0000-0000-0000-000000000001")
SESSION_ID = UUID("00000000-0000-0000-0000-000000000010")
UTTERANCE_ID = UUID("00000000-0000-0000-0000-000000000100")
EVENT_ID = UUID("00000000-0000-0000-0000-000000000200")
JOB_ID = UUID("00000000-0000-0000-0000-000000000300")
NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)


def test_create_session_returns_created_session(monkeypatch) -> None:
    monkeypatch.setattr(
        main,
        "create_session_record",
        lambda payload: {
            "id": SESSION_ID,
            "user_id": payload.user_id,
            "activity_type": payload.activity_type,
            "learning_reason": payload.learning_reason,
            "content_source": payload.content_source,
            "topic": payload.topic,
            "started_at": NOW,
            "ended_at": None,
        },
    )

    response = client.post(
        "/v1/sessions",
        json={
            "user_id": str(USER_ID),
            "activity_type": "conversation",
            "learning_reason": "free_practice",
            "content_source": "free_talk",
            "topic": "weekend",
        },
    )

    assert response.status_code == 201
    assert response.json()["id"] == str(SESSION_ID)
    assert response.json()["topic"] == "weekend"


def test_store_user_utterance_registers_analysis_job(monkeypatch) -> None:
    monkeypatch.setattr(
        main,
        "store_utterance",
        lambda session_id, payload: StoredUtterance(
            id=UTTERANCE_ID,
            session_id=session_id,
            client_event_id=payload.client_event_id,
            speaker=payload.speaker,
            transcript=payload.transcript,
            sequence_no=1,
            metadata=payload.metadata,
            analysis_job_id=JOB_ID,
            created=True,
        ),
    )

    response = client.post(
        f"/v1/sessions/{SESSION_ID}/utterances",
        json={
            "client_event_id": str(EVENT_ID),
            "speaker": "user",
            "transcript": "I went there yesterday.",
            "metadata": {"topic": "travel"},
        },
    )

    assert response.status_code == 201
    assert response.json()["analysis_job_id"] == str(JOB_ID)
    assert response.json()["created"] is True


def test_repeated_utterance_returns_existing_result(monkeypatch) -> None:
    monkeypatch.setattr(
        main,
        "store_utterance",
        lambda session_id, payload: StoredUtterance(
            id=UTTERANCE_ID,
            session_id=session_id,
            client_event_id=payload.client_event_id,
            speaker=payload.speaker,
            transcript=payload.transcript,
            sequence_no=1,
            metadata=payload.metadata,
            analysis_job_id=JOB_ID,
            created=False,
        ),
    )

    response = client.post(
        f"/v1/sessions/{SESSION_ID}/utterances",
        json={
            "client_event_id": str(EVENT_ID),
            "speaker": "user",
            "transcript": "I went there yesterday.",
        },
    )

    assert response.status_code == 200
    assert response.json()["created"] is False


def test_conflicting_event_id_returns_conflict(monkeypatch) -> None:
    def raise_conflict(session_id, payload):
        raise IdempotencyConflictError("conflicting payload")

    monkeypatch.setattr(main, "store_utterance", raise_conflict)

    response = client.post(
        f"/v1/sessions/{SESSION_ID}/utterances",
        json={
            "client_event_id": str(EVENT_ID),
            "speaker": "coach",
            "transcript": "This is a different event.",
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "client_event_id conflicts with existing utterance"


def test_complete_session_returns_accepted_for_new_plan_job(monkeypatch) -> None:
    monkeypatch.setattr(
        main,
        "complete_session",
        lambda session_id: CompletedSession(
            session_id=session_id,
            ended_at=NOW,
            session_plan_job_id=JOB_ID,
            created=True,
        ),
    )

    response = client.post(f"/v1/sessions/{SESSION_ID}/complete")

    assert response.status_code == 202
    assert response.json()["session_plan_job_id"] == str(JOB_ID)
