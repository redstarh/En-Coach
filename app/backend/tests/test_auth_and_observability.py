from __future__ import annotations

from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import validate_runtime_config
from app.services import StoredUtterance

client = TestClient(main.app)

USER_ID = UUID("00000000-0000-0000-0000-000000000001")
OTHER_USER_ID = UUID("00000000-0000-0000-0000-000000000002")
SESSION_ID = UUID("00000000-0000-0000-0000-000000000010")
UTTERANCE_ID = UUID("00000000-0000-0000-0000-000000000100")
EVENT_ID = UUID("00000000-0000-0000-0000-000000000200")


@pytest.fixture(autouse=True)
def static_bearer_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_MODE", "static_bearer")
    monkeypatch.setenv("AUTH_TOKEN", "test-secret")
    monkeypatch.setenv("AUTH_USER_ID", str(USER_ID))


def auth_headers() -> dict[str, str]:
    return {"Authorization": "Bearer test-secret"}


def test_protected_api_requires_a_bearer_token() -> None:
    response = client.get(f"/v1/learning-context?user_id={USER_ID}")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_protected_api_rejects_another_users_id() -> None:
    response = client.get(
        f"/v1/learning-context?user_id={OTHER_USER_ID}",
        headers=auth_headers(),
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "user access forbidden"


def test_session_child_resource_checks_its_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "get_session_user_id", lambda session_id: USER_ID)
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
            analysis_job_id=None,
            created=True,
        ),
    )

    response = client.post(
        f"/v1/sessions/{SESSION_ID}/utterances",
        headers=auth_headers(),
        json={
            "client_event_id": str(EVENT_ID),
            "speaker": "user",
            "transcript": "I went there yesterday.",
        },
    )

    assert response.status_code == 201


def test_request_id_is_preserved_and_version_is_available() -> None:
    response = client.get("/version", headers={"X-Request-ID": "deployment-check-1"})

    assert response.status_code == 200
    assert response.json()["version"] == "0.1.0"
    assert response.headers["x-request-id"] == "deployment-check-1"


def test_production_rejects_disabled_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("AUTH_MODE", "disabled")

    with pytest.raises(RuntimeError, match="AUTH_MODE=static_bearer"):
        validate_runtime_config()
