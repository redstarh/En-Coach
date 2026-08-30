"""Runtime configuration."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID


def load_local_env() -> None:
    """Load the local Backend .env file without overriding process variables."""
    configured_path = os.getenv("ENV_FILE")
    if configured_path == "":
        return
    if configured_path is not None:
        env_path = Path(configured_path)
    elif "pytest" in sys.modules:
        return
    else:
        env_path = Path(__file__).resolve().parents[1] / ".env"

    if not env_path.is_file():
        return
    for raw_line in env_path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", maxsplit=1)
        os.environ.setdefault(key.strip(), value.strip())


def get_database_url() -> str:
    """Return the required PostgreSQL connection URL."""
    load_local_env()
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL 환경변수가 설정되지 않았습니다.")
    return database_url


@dataclass(frozen=True)
class AuthSettings:
    """Authentication configuration loaded from environment variables."""

    mode: str
    token: str
    user_id: UUID | None


@dataclass(frozen=True)
class LLMSettings:
    """Configuration for the optional OpenAI Responses analysis provider."""

    enabled: bool
    api_key: str
    model: str
    base_url: str
    daily_budget_usd: float
    input_cost_per_million_usd: float
    output_cost_per_million_usd: float
    max_output_tokens: int


def get_llm_settings() -> LLMSettings:
    """Return LLM settings without exposing the configured API key."""
    load_local_env()
    enabled = os.getenv("LLM_ENABLED", "false").lower() == "true"
    if not enabled:
        return LLMSettings(
            enabled=False,
            api_key="",
            model="",
            base_url="https://api.openai.com/v1",
            daily_budget_usd=100.0,
            input_cost_per_million_usd=0.0,
            output_cost_per_million_usd=0.0,
            max_output_tokens=0,
        )

    api_key = os.getenv("LLM_API_KEY", os.getenv("OPENAI_API_KEY", ""))
    model = os.getenv("LLM_MODEL", "")
    if not api_key or not model:
        raise RuntimeError("LLM_ENABLED=true에는 LLM_API_KEY와 LLM_MODEL이 필요합니다.")

    def required_non_negative_float(name: str) -> float:
        raw_value = os.getenv(name, "")
        try:
            value = float(raw_value)
        except ValueError as error:
            raise RuntimeError(f"{name}은 0 이상의 숫자여야 합니다.") from error
        if value < 0:
            raise RuntimeError(f"{name}은 0 이상의 숫자여야 합니다.")
        return value

    daily_budget_usd = required_non_negative_float("LLM_DAILY_BUDGET_USD")
    input_cost_per_million_usd = required_non_negative_float(
        "LLM_INPUT_COST_PER_MILLION_USD"
    )
    output_cost_per_million_usd = required_non_negative_float(
        "LLM_OUTPUT_COST_PER_MILLION_USD"
    )
    try:
        max_output_tokens = int(os.getenv("LLM_MAX_OUTPUT_TOKENS", "2000"))
    except ValueError as error:
        raise RuntimeError("LLM_MAX_OUTPUT_TOKENS는 양의 정수여야 합니다.") from error
    if max_output_tokens <= 0:
        raise RuntimeError("LLM_MAX_OUTPUT_TOKENS는 양의 정수여야 합니다.")
    return LLMSettings(
        enabled=True,
        api_key=api_key,
        model=model,
        base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        daily_budget_usd=daily_budget_usd,
        input_cost_per_million_usd=input_cost_per_million_usd,
        output_cost_per_million_usd=output_cost_per_million_usd,
        max_output_tokens=max_output_tokens,
    )


def get_auth_settings() -> AuthSettings:
    """Return the configured API authentication boundary.

    ``static_bearer`` is intentionally a small deployment-safe bridge for the
    single-user MVP. A hosted multi-user identity provider can replace it
    without changing the resource ownership checks in the API.
    """
    load_local_env()
    mode = os.getenv("AUTH_MODE", "disabled")
    if mode == "disabled":
        return AuthSettings(mode=mode, token="", user_id=None)
    if mode != "static_bearer":
        raise RuntimeError("AUTH_MODE는 disabled 또는 static_bearer여야 합니다.")

    token = os.getenv("AUTH_TOKEN", "")
    user_id_text = os.getenv("AUTH_USER_ID", "")
    if not token or not user_id_text:
        raise RuntimeError(
            "static_bearer 인증에는 AUTH_TOKEN과 AUTH_USER_ID가 필요합니다."
        )
    try:
        user_id = UUID(user_id_text)
    except ValueError as error:
        raise RuntimeError("AUTH_USER_ID는 UUID여야 합니다.") from error
    return AuthSettings(mode=mode, token=token, user_id=user_id)


def validate_runtime_config() -> None:
    """Fail fast when a production process starts without an auth boundary."""
    environment = os.getenv("ENVIRONMENT", "development")
    settings = get_auth_settings()
    if environment == "production" and settings.mode == "disabled":
        raise RuntimeError("production 환경에서는 AUTH_MODE=static_bearer가 필요합니다.")
    get_llm_settings()


def get_app_version() -> str:
    """Return the deployable application version without exposing configuration."""
    load_local_env()
    return os.getenv("APP_VERSION", "0.1.0")
