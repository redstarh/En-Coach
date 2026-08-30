"""Create or update the single local MVP user configured in .env."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_auth_settings, load_local_env
from app.db import database_connection


def bootstrap_local_user() -> UUID:
    """Upsert the configured single-user profile and return its UUID."""
    load_local_env()
    auth = get_auth_settings()
    if auth.mode != "static_bearer" or auth.user_id is None:
        raise RuntimeError("AUTH_MODE=static_bearer와 AUTH_USER_ID가 필요합니다.")

    display_name = os.getenv("EN_COACH_USER_DISPLAY_NAME", "En-Coach User")
    timezone = os.getenv("EN_COACH_USER_TIMEZONE", "Asia/Seoul")
    current_level = os.getenv("EN_COACH_USER_LEVEL", "A2")
    goal = os.getenv("EN_COACH_USER_GOAL", "Improve practical English conversation.")

    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO ec_users (
                    id, display_name, timezone, current_level, goal
                )
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE
                SET display_name = EXCLUDED.display_name,
                    timezone = EXCLUDED.timezone,
                    current_level = EXCLUDED.current_level,
                    goal = EXCLUDED.goal
                RETURNING id
                """,
                (auth.user_id, display_name, timezone, current_level, goal),
            )
            return cursor.fetchone()["id"]


if __name__ == "__main__":
    bootstrap_local_user()
    print("Local MVP user bootstrap verified.")
