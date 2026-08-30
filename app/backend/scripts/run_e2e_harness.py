"""Run the continuous-user-question E2E scenario against a dedicated test DB.

The harness deliberately refuses the shared ``ohmyenglish`` database. It is a
deterministic stand-in for an interactive NSK-style runner: it sends the same
user/coach turns every run and verifies API responses plus persisted learning
outcomes directly.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID, uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TEST_DATABASE_URL_ENV = "EN_COACH_TEST_DATABASE_URL"
TEST_AUTH_TOKEN = "en-coach-e2e-harness-token"


def configure_test_environment() -> UUID:
    """Configure an isolated static-Bearer test identity before app imports."""
    from app.config import load_local_env

    load_local_env()
    database_url = os.getenv(TEST_DATABASE_URL_ENV)
    if not database_url:
        raise RuntimeError(
            f"{TEST_DATABASE_URL_ENV} is required; never run the harness on a shared DB."
        )

    database_name = urlparse(database_url).path.lstrip("/").split("?", maxsplit=1)[0]
    if not (database_name.endswith("_test") or database_name.endswith("_smoke")):
        raise RuntimeError(
            "Harness database name must end in _test or _smoke; "
            "the shared ohmyenglish database is forbidden."
        )

    user_id = uuid4()
    os.environ["ENV_FILE"] = ""
    os.environ["DATABASE_URL"] = database_url
    os.environ["ENVIRONMENT"] = "development"
    os.environ["AUTH_MODE"] = "static_bearer"
    os.environ["AUTH_TOKEN"] = TEST_AUTH_TOKEN
    os.environ["AUTH_USER_ID"] = str(user_id)
    return user_id


def run() -> None:
    """Execute API → Worker → learning-context/plan verification end to end."""
    user_id = configure_test_environment()

    from fastapi.testclient import TestClient

    from app.db import database_connection
    from app.main import app
    from app.services import delete_user_data
    from app.worker import process_available_jobs
    from scripts.apply_migrations import apply_migrations

    apply_migrations()
    headers = {"Authorization": f"Bearer {TEST_AUTH_TOKEN}"}
    client = TestClient(app)

    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO ec_users (id, display_name, timezone, current_level, goal)
                VALUES (%s, 'E2E Harness User', 'Asia/Seoul', 'A2', 'Harness verification')
                """,
                (user_id,),
            )

    try:
        session_response = client.post(
            "/v1/sessions",
            headers=headers,
            json={
                "user_id": str(user_id),
                "activity_type": "conversation",
                "learning_reason": "free_practice",
                "content_source": "free_talk",
                "topic": "travel confidence",
            },
        )
        assert session_response.status_code == 201, session_response.text
        session_id = UUID(session_response.json()["id"])

        turns = (
            ("user", "Yesterday I goed to Busan."),
            ("coach", "Great effort. Tell me one more sentence about the trip."),
            ("user", "I has more better confidence now."),
            ("coach", "Nice progress. Let's review those forms after this session."),
        )
        for speaker, transcript in turns:
            response = client.post(
                f"/v1/sessions/{session_id}/utterances",
                headers=headers,
                json={
                    "client_event_id": str(uuid4()),
                    "speaker": speaker,
                    "transcript": transcript,
                },
            )
            assert response.status_code == 201, response.text
            if speaker == "user":
                assert response.json()["analysis_job_id"] is not None
            else:
                assert response.json()["analysis_job_id"] is None

        complete_response = client.post(
            f"/v1/sessions/{session_id}/complete",
            headers=headers,
        )
        assert complete_response.status_code == 202, complete_response.text

        worker_result = process_available_jobs(limit=10)
        assert worker_result.processed_jobs == 3
        assert worker_result.created_occurrences == 3
        assert worker_result.created_review_tasks == 3
        assert worker_result.created_learning_plans == 1

        context_response = client.get(
            f"/v1/learning-context?user_id={user_id}",
            headers=headers,
        )
        assert context_response.status_code == 200, context_response.text
        context = context_response.json()
        assert len(context["recent_sessions"]) == 1
        assert len(context["pending_review_tasks"]) == 3
        assert {item["target_form"] for item in context["top_error_patterns"]} == {
            "went",
            "have",
            "better",
        }

        plan_response = client.get(
            f"/v1/learning-plans/active?user_id={user_id}",
            headers=headers,
        )
        assert plan_response.status_code == 200, plan_response.text
        plan = plan_response.json()
        assert len(plan["items"]) == 3
        assert sum(item["estimated_minutes"] for item in plan["items"]) == 10
        assert plan["items"][0]["pattern_id"] is not None
    finally:
        delete_user_data(user_id)


if __name__ == "__main__":
    run()
    print("E2E learning-flow harness verified.")
