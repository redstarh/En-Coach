"""FastAPI application entry point."""

from __future__ import annotations

import json
import logging
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID, uuid4

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status

from app.auth import AuthenticatedUser, require_authenticated_user, require_user_access
from app.config import get_app_version, validate_runtime_config

from app.db import check_database_connection
from app.schemas import (
    LearningContextResponse,
    LLMAnalysisCreate,
    LLMAnalysisRunResponse,
    LearningPlanCreate,
    LearningPlanResponse,
    PlanItemStatusUpdate,
    PlanType,
    SessionCompleteResponse,
    SessionCreate,
    SessionResponse,
    UtteranceCreate,
    UtteranceResponse,
)
from app.services import (
    IdempotencyConflictError,
    ResourceNotFoundError,
    complete_session,
    create_or_get_learning_plan,
    create_session_record,
    delete_user_data,
    apply_llm_analysis_results,
    enqueue_manual_llm_analysis,
    get_active_learning_plan,
    get_learning_context,
    get_llm_analysis_run,
    get_llm_analysis_run_user_id,
    get_learning_plan_item_user_id,
    get_session_user_id,
    store_utterance,
    update_learning_plan_item_status,
)

logger = logging.getLogger("en_coach.access")
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Validate deployment-only configuration before accepting requests."""
    validate_runtime_config()
    yield


app = FastAPI(title="En-Coach API", version=get_app_version(), lifespan=lifespan)


@app.middleware("http")
async def log_request(request: Request, call_next) -> Response:
    """Add a correlation ID and one privacy-safe structured access log per request."""
    supplied_request_id = request.headers.get("X-Request-ID")
    request_id = (
        supplied_request_id
        if supplied_request_id and REQUEST_ID_PATTERN.fullmatch(supplied_request_id)
        else str(uuid4())
    )
    started_at = perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.info(
            json.dumps(
                {
                    "event": "http_request",
                    "timestamp": datetime.now(UTC).isoformat(),
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": 500,
                    "duration_ms": round((perf_counter() - started_at) * 1000, 2),
                }
            )
        )
        raise

    response.headers["X-Request-ID"] = request_id
    logger.info(
        json.dumps(
            {
                "event": "http_request",
                "timestamp": datetime.now(UTC).isoformat(),
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": round((perf_counter() - started_at) * 1000, 2),
            }
        )
    )
    return response


def _authorize_session(principal: AuthenticatedUser, session_id: UUID) -> None:
    """Apply ownership checks only when deployment authentication is enabled."""
    if principal.id is None:
        return
    try:
        require_user_access(principal, get_session_user_id(session_id))
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="session not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error


def _authorize_learning_plan_item(
    principal: AuthenticatedUser,
    item_id: UUID,
) -> None:
    """Apply ownership checks to a nested learning-plan item."""
    if principal.id is None:
        return
    try:
        require_user_access(principal, get_learning_plan_item_user_id(item_id))
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="learning plan item not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error


def _authorize_llm_analysis_run(
    principal: AuthenticatedUser,
    run_id: UUID,
) -> None:
    """Apply the same ownership boundary to an LLM report and its findings."""
    if principal.id is None:
        return
    try:
        require_user_access(principal, get_llm_analysis_run_user_id(run_id))
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="LLM analysis run not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe that does not depend on PostgreSQL."""
    return {"status": "ok"}


@app.get("/version")
def version() -> dict[str, str]:
    """Expose only the deployable version for rollout diagnostics."""
    return {"version": get_app_version()}


@app.get("/readyz")
def readyz() -> dict[str, str]:
    """Readiness probe that verifies the configured PostgreSQL connection."""
    try:
        check_database_connection()
    except (RuntimeError, psycopg.Error) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error
    return {"status": "ok"}


@app.post(
    "/v1/sessions",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_session(
    payload: SessionCreate,
    principal: AuthenticatedUser = Depends(require_authenticated_user),
) -> dict[str, object]:
    """Start a learning session for an existing user."""
    require_user_access(principal, payload.user_id)
    try:
        return create_session_record(payload)
    except psycopg.errors.ForeignKeyViolation as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="user not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error


@app.post(
    "/v1/sessions/{session_id}/utterances",
    response_model=UtteranceResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_utterance(
    session_id: UUID,
    payload: UtteranceCreate,
    response: Response,
    principal: AuthenticatedUser = Depends(require_authenticated_user),
) -> UtteranceResponse:
    """Persist one user or coach utterance after it is ready to display."""
    _authorize_session(principal, session_id)
    try:
        stored = store_utterance(session_id, payload)
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="session not found",
        ) from error
    except IdempotencyConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="client_event_id conflicts with existing utterance",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error

    response.status_code = (
        status.HTTP_201_CREATED if stored.created else status.HTTP_200_OK
    )
    return UtteranceResponse(**stored.__dict__)


@app.post(
    "/v1/sessions/{session_id}/complete",
    response_model=SessionCompleteResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def complete_learning_session(
    session_id: UUID,
    response: Response,
    principal: AuthenticatedUser = Depends(require_authenticated_user),
) -> SessionCompleteResponse:
    """Complete a session and enqueue its next-plan job."""
    _authorize_session(principal, session_id)
    try:
        completed = complete_session(session_id)
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="session not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error

    response.status_code = (
        status.HTTP_202_ACCEPTED if completed.created else status.HTTP_200_OK
    )
    return SessionCompleteResponse(**completed.__dict__)


@app.post(
    "/v1/learning-plans",
    response_model=LearningPlanResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_learning_plan(
    payload: LearningPlanCreate,
    response: Response,
    principal: AuthenticatedUser = Depends(require_authenticated_user),
) -> LearningPlanResponse:
    """Create an active plan or return the existing plan for its scope."""
    require_user_access(principal, payload.user_id)
    try:
        plan = create_or_get_learning_plan(payload)
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="user not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error

    response.status_code = (
        status.HTTP_201_CREATED if plan.created else status.HTTP_200_OK
    )
    return LearningPlanResponse(**plan.__dict__)


@app.get("/v1/learning-plans/active", response_model=LearningPlanResponse)
def read_active_learning_plan(
    user_id: UUID,
    plan_type: PlanType = PlanType.NEXT_SESSION,
    principal: AuthenticatedUser = Depends(require_authenticated_user),
) -> LearningPlanResponse:
    """Fetch a user's currently active learning plan."""
    require_user_access(principal, user_id)
    try:
        plan = get_active_learning_plan(user_id, plan_type)
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="active learning plan not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error
    return LearningPlanResponse(**plan.__dict__)


@app.patch(
    "/v1/learning-plan-items/{item_id}",
    response_model=LearningPlanResponse,
)
def update_learning_plan_item(
    item_id: UUID,
    payload: PlanItemStatusUpdate,
    principal: AuthenticatedUser = Depends(require_authenticated_user),
) -> LearningPlanResponse:
    """Mark a plan item done or skipped."""
    _authorize_learning_plan_item(principal, item_id)
    try:
        plan = update_learning_plan_item_status(item_id, payload.status)
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="learning plan item not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error
    return LearningPlanResponse(**plan.__dict__)


@app.get("/v1/learning-context", response_model=LearningContextResponse)
def read_learning_context(
    user_id: UUID,
    principal: AuthenticatedUser = Depends(require_authenticated_user),
) -> dict[str, object]:
    """Return the compact context used to personalize en-coach replies."""
    require_user_access(principal, user_id)
    try:
        return get_learning_context(user_id)
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="user not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error


@app.delete("/v1/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_learning_data(
    user_id: UUID,
    principal: AuthenticatedUser = Depends(require_authenticated_user),
) -> Response:
    """Permanently delete all MVP learning data owned by a user."""
    require_user_access(principal, user_id)
    try:
        delete_user_data(user_id)
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="user not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post(
    "/v1/llm-analyses",
    response_model=LLMAnalysisRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_manual_llm_analysis(
    payload: LLMAnalysisCreate,
    principal: AuthenticatedUser = Depends(require_authenticated_user),
) -> LLMAnalysisRunResponse:
    """Queue a manual text report; cumulative runs remain unapplied by default."""
    require_user_access(principal, payload.user_id)
    try:
        run = enqueue_manual_llm_analysis(payload.user_id, payload.analysis_mode)
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="user not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error
    return LLMAnalysisRunResponse(**run.__dict__)


@app.get("/v1/llm-analyses/{run_id}", response_model=LLMAnalysisRunResponse)
def read_llm_analysis(
    run_id: UUID,
    principal: AuthenticatedUser = Depends(require_authenticated_user),
) -> LLMAnalysisRunResponse:
    """Read one user's text report without exposing another user's learning data."""
    _authorize_llm_analysis_run(principal, run_id)
    try:
        run = get_llm_analysis_run(run_id)
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="LLM analysis run not found",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error
    return LLMAnalysisRunResponse(**run.__dict__)


@app.post(
    "/v1/llm-analyses/{run_id}/apply",
    response_model=LLMAnalysisRunResponse,
)
def apply_cumulative_llm_analysis(
    run_id: UUID,
    principal: AuthenticatedUser = Depends(require_authenticated_user),
) -> LLMAnalysisRunResponse:
    """Apply a previously report-only cumulative analysis after explicit consent."""
    _authorize_llm_analysis_run(principal, run_id)
    try:
        run = apply_llm_analysis_results(run_id)
    except ResourceNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="LLM analysis run not found",
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        ) from error
    return LLMAnalysisRunResponse(**run.__dict__)
