"""Verify PostgreSQL connectivity with the configured DATABASE_URL."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import check_database_connection


if __name__ == "__main__":
    check_database_connection()
    print("PostgreSQL connection verified.")
