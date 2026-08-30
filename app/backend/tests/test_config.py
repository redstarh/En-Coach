from __future__ import annotations

import os

import pytest

from app import config


def test_explicit_env_file_loads_without_overwriting_process_values(
    monkeypatch,
    tmp_path,
) -> None:
    env_file = tmp_path / "en-coach.env"
    env_file.write_text("DATABASE_URL=postgresql://from-file\nAPP_VERSION=9.9.9\n")
    monkeypatch.setenv("ENV_FILE", str(env_file))
    monkeypatch.setenv("DATABASE_URL", "postgresql://from-process")
    monkeypatch.delenv("APP_VERSION", raising=False)

    config.load_local_env()

    assert config.get_database_url() == "postgresql://from-process"
    assert config.get_app_version() == "9.9.9"
    assert os.getenv("DATABASE_URL") == "postgresql://from-process"


def test_llm_settings_are_disabled_by_default(monkeypatch) -> None:
    monkeypatch.delenv("LLM_ENABLED", raising=False)

    settings = config.get_llm_settings()

    assert settings.enabled is False
    assert settings.daily_budget_usd == 100.0


def test_enabled_llm_requires_a_key_model_and_pricing(monkeypatch) -> None:
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)

    with pytest.raises(RuntimeError, match="LLM_API_KEY"):
        config.get_llm_settings()
