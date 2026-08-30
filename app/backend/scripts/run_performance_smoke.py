"""Measure the agreed storage and Worker SLA on an isolated PostgreSQL test DB."""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SAVE_API_P95_MS_LIMIT = 500.0
WORKER_COMPLETION_SECONDS_LIMIT = 30.0
REQUEST_COUNT = 100
CONCURRENCY = 10


def percentile(values: list[float], percentage: float) -> float:
    """Return a nearest-rank percentile for a non-empty latency series."""
    if not values:
        raise ValueError("values must not be empty")
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * percentage)))
    return ordered[index]


def _create_session(client, headers: dict[str, str], user_id: UUID, topic: str) -> UUID:
    response = client.post(
        "/v1/sessions",
        headers=headers,
        json={
            "user_id": str(user_id),
            "activity_type": "conversation",
            "learning_reason": "free_practice",
            "content_source": "free_talk",
            "topic": topic,
        },
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


def _store_utterance(client, headers: dict[str, str], session_id: UUID) -> float:
    started_at = perf_counter()
    response = client.post(
        f"/v1/sessions/{session_id}/utterances",
        headers=headers,
        json={
            "client_event_id": str(uuid4()),
            "speaker": "user",
            "transcript": "Yesterday I went to the museum and practiced English.",
        },
    )
    elapsed_ms = (perf_counter() - started_at) * 1000
    assert response.status_code == 201, response.text
    return elapsed_ms


def run() -> dict[str, float | int]:
    """Run 100 sequential and 100 concurrent saves, then drain their jobs."""
    from fastapi.testclient import TestClient

    from app.db import database_connection
    from app.main import app
    from app.services import delete_user_data
    from app.worker import process_available_jobs
    from scripts.apply_migrations import apply_migrations
    from scripts.run_e2e_harness import TEST_AUTH_TOKEN, configure_test_environment

    user_id = configure_test_environment()
    apply_migrations()
    headers = {"Authorization": f"Bearer {TEST_AUTH_TOKEN}"}
    client = TestClient(app)

    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO ec_users (id, display_name, timezone, current_level, goal)
                VALUES (%s, 'Performance Smoke User', 'Asia/Seoul', 'A2', 'SLA verification')
                """,
                (user_id,),
            )

    try:
        sequential_session_id = _create_session(
            client, headers, user_id, "sequential storage benchmark"
        )
        sequential_ms = [
            _store_utterance(client, headers, sequential_session_id)
            for _ in range(REQUEST_COUNT)
        ]

        concurrent_session_id = _create_session(
            client, headers, user_id, "concurrent storage benchmark"
        )
        with ThreadPoolExecutor(max_workers=CONCURRENCY) as executor:
            concurrent_ms = list(
                executor.map(
                    lambda _: _store_utterance(client, headers, concurrent_session_id),
                    range(REQUEST_COUNT),
                )
            )

        complete_response = client.post(
            f"/v1/sessions/{concurrent_session_id}/complete",
            headers=headers,
        )
        assert complete_response.status_code == 202, complete_response.text

        worker_started_at = perf_counter()
        worker_result = process_available_jobs(limit=REQUEST_COUNT * 2 + 1)
        worker_elapsed_seconds = perf_counter() - worker_started_at

        report: dict[str, float | int] = {
            "sequential_p50_ms": round(percentile(sequential_ms, 0.50), 2),
            "sequential_p95_ms": round(percentile(sequential_ms, 0.95), 2),
            "sequential_p99_ms": round(percentile(sequential_ms, 0.99), 2),
            "concurrent_p50_ms": round(percentile(concurrent_ms, 0.50), 2),
            "concurrent_p95_ms": round(percentile(concurrent_ms, 0.95), 2),
            "concurrent_p99_ms": round(percentile(concurrent_ms, 0.99), 2),
            "worker_completion_seconds": round(worker_elapsed_seconds, 3),
            "processed_jobs": worker_result.processed_jobs,
        }
        assert report["sequential_p95_ms"] <= SAVE_API_P95_MS_LIMIT, report
        assert report["concurrent_p95_ms"] <= SAVE_API_P95_MS_LIMIT, report
        assert report["worker_completion_seconds"] <= WORKER_COMPLETION_SECONDS_LIMIT, report
        return report
    finally:
        delete_user_data(user_id)


if __name__ == "__main__":
    result = run()
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
