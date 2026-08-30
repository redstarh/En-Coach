"""Verify the local .env configuration, DB readiness, and static Bearer boundary."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_auth_settings
from app.main import app


def verify_local_mvp() -> None:
    """Raise when the configured local closed-MVP boundary is not usable."""
    auth = get_auth_settings()
    if auth.mode != "static_bearer" or auth.user_id is None:
        raise RuntimeError("로컬 MVP에는 static Bearer 인증 설정이 필요합니다.")

    client = TestClient(app)
    ready_response = client.get("/readyz")
    if ready_response.status_code != 200:
        raise RuntimeError("Database readiness check failed.")

    context_response = client.get(
        f"/v1/learning-context?user_id={auth.user_id}",
        headers={"Authorization": f"Bearer {auth.token}"},
    )
    if context_response.status_code != 200:
        raise RuntimeError("Authenticated learning-context check failed.")


if __name__ == "__main__":
    verify_local_mvp()
    print("Local MVP configuration verified.")
