from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi.testclient import TestClient

from app import main
from app.services import LearningPlan

client = TestClient(main.app)

USER_ID = UUID("00000000-0000-0000-0000-000000000001")
PLAN_ID = UUID("00000000-0000-0000-0000-000000000400")
ITEM_IDS = [
    UUID("00000000-0000-0000-0000-000000000401"),
    UUID("00000000-0000-0000-0000-000000000402"),
    UUID("00000000-0000-0000-0000-000000000403"),
]


def plan(created: bool, status: str = "active") -> LearningPlan:
    return LearningPlan(
        id=PLAN_ID,
        user_id=USER_ID,
        plan_type="next_session",
        scheduled_for=date(2026, 8, 29),
        status=status,
        rationale={"recent_content_source": "free_talk"},
        items=[
            {
                "id": ITEM_IDS[0],
                "position": 1,
                "item_type": "review",
                "title": "Review: went",
                "instruction": "Use went.",
                "pattern_id": None,
                "source": None,
                "estimated_minutes": 3,
                "status": "pending",
            },
            {
                "id": ITEM_IDS[1],
                "position": 2,
                "item_type": "question_review",
                "title": "Review a recent question",
                "instruction": "Answer it again.",
                "pattern_id": None,
                "source": "free_talk",
                "estimated_minutes": 3,
                "status": "pending",
            },
            {
                "id": ITEM_IDS[2],
                "position": 3,
                "item_type": "conversation",
                "title": "Short conversation",
                "instruction": "Talk for four turns.",
                "pattern_id": None,
                "source": None,
                "estimated_minutes": 4,
                "status": "pending",
            },
        ],
        created=created,
    )


def test_create_learning_plan_returns_three_items(monkeypatch) -> None:
    monkeypatch.setattr(main, "create_or_get_learning_plan", lambda payload: plan(True))

    response = client.post(
        "/v1/learning-plans",
        json={
            "user_id": str(USER_ID),
            "plan_type": "next_session",
            "scheduled_for": "2026-08-29",
        },
    )

    assert response.status_code == 201
    assert len(response.json()["items"]) == 3
    assert sum(item["estimated_minutes"] for item in response.json()["items"]) == 10


def test_existing_learning_plan_returns_ok(monkeypatch) -> None:
    monkeypatch.setattr(main, "create_or_get_learning_plan", lambda payload: plan(False))

    response = client.post(
        "/v1/learning-plans",
        json={"user_id": str(USER_ID), "scheduled_for": "2026-08-29"},
    )

    assert response.status_code == 200
    assert response.json()["created"] is False


def test_read_and_complete_plan_item(monkeypatch) -> None:
    monkeypatch.setattr(main, "get_active_learning_plan", lambda user_id, plan_type: plan(False))
    monkeypatch.setattr(
        main,
        "update_learning_plan_item_status",
        lambda item_id, item_status: plan(False, status="completed"),
    )

    active = client.get(f"/v1/learning-plans/active?user_id={USER_ID}")
    updated = client.patch(
        f"/v1/learning-plan-items/{ITEM_IDS[0]}",
        json={"status": "done"},
    )

    assert active.status_code == 200
    assert updated.status_code == 200
    assert updated.json()["status"] == "completed"
