from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi.testclient import TestClient

from app import main
from app.services import ResourceNotFoundError

client = TestClient(main.app)

USER_ID = UUID("00000000-0000-0000-0000-000000000001")
PATTERN_ID = UUID("00000000-0000-0000-0000-000000000501")
TASK_ID = UUID("00000000-0000-0000-0000-000000000502")


def context() -> dict[str, object]:
    now = datetime(2026, 8, 29, 9, 0, tzinfo=timezone.utc)
    return {
        "user_id": USER_ID,
        "recent_sessions": [
            {
                "activity_type": "conversation",
                "content_source": "speak",
                "topic": "travel",
                "started_at": now,
            }
        ],
        "pending_review_tasks": [
            {
                "id": TASK_ID,
                "task_type": "rephrase",
                "target_form": "went",
                "scenario_context": "Use went in a new sentence.",
                "due_at": now,
            }
        ],
        "top_error_patterns": [
            {
                "id": PATTERN_ID,
                "category": "verb_tense",
                "target_form": "went",
                "frequency": 1,
                "mastery_score": 40.0,
                "next_review_at": now,
            }
        ],
    }


def test_read_learning_context(monkeypatch) -> None:
    monkeypatch.setattr(main, "get_learning_context", lambda user_id: context())

    response = client.get(f"/v1/learning-context?user_id={USER_ID}")

    assert response.status_code == 200
    assert response.json()["pending_review_tasks"][0]["target_form"] == "went"
    assert response.json()["top_error_patterns"][0]["category"] == "verb_tense"


def test_learning_context_and_delete_unknown_user_return_not_found(monkeypatch) -> None:
    def missing_user(user_id: UUID) -> None:
        raise ResourceNotFoundError("user not found")

    monkeypatch.setattr(main, "get_learning_context", missing_user)
    monkeypatch.setattr(main, "delete_user_data", missing_user)

    context_response = client.get(f"/v1/learning-context?user_id={USER_ID}")
    delete_response = client.delete(f"/v1/users/{USER_ID}")

    assert context_response.status_code == 404
    assert delete_response.status_code == 404


def test_delete_learning_data_returns_no_content(monkeypatch) -> None:
    deleted_user_ids: list[UUID] = []
    monkeypatch.setattr(main, "delete_user_data", deleted_user_ids.append)

    response = client.delete(f"/v1/users/{USER_ID}")

    assert response.status_code == 204
    assert not response.content
    assert deleted_user_ids == [USER_ID]
