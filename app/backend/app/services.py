"""Transactional persistence services for learning history."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from app.db import database_connection
from app.schemas import (
    LearningPlanCreate,
    PlanItemStatus,
    PlanType,
    SessionCreate,
    Speaker,
    UtteranceCreate,
)
from app.analysis import ErrorCandidate
from app.llm import LLMAnalysisResult


class ResourceNotFoundError(Exception):
    """Raised when an API resource does not exist."""


class IdempotencyConflictError(Exception):
    """Raised when a client event ID is reused with different content."""


@dataclass(frozen=True)
class StoredUtterance:
    id: UUID
    session_id: UUID
    client_event_id: UUID
    speaker: str
    transcript: str
    sequence_no: int
    metadata: dict[str, Any]
    analysis_job_id: UUID | None
    created: bool


@dataclass(frozen=True)
class CompletedSession:
    session_id: UUID
    ended_at: datetime
    session_plan_job_id: UUID
    created: bool


@dataclass(frozen=True)
class LearningPlan:
    id: UUID
    user_id: UUID
    plan_type: str
    scheduled_for: date
    status: str
    rationale: dict[str, Any]
    items: list[dict[str, Any]]
    created: bool


@dataclass(frozen=True)
class LLMAnalysisRun:
    id: UUID
    user_id: UUID
    trigger_type: str
    analysis_mode: str
    apply_results: bool
    status: str
    scheduled_for: date | None
    window_start: datetime
    window_end: datetime
    report_text: str | None
    report_json: dict[str, Any]
    input_tokens: int
    output_tokens: int
    cost_usd: float
    applied_at: datetime | None
    created: bool = False


def get_session_user_id(session_id: UUID) -> UUID:
    """Return the owner of a session or raise when the session does not exist."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT user_id FROM ec_learning_sessions WHERE id = %s",
                (session_id,),
            )
            session = cursor.fetchone()
            if session is None:
                raise ResourceNotFoundError("session not found")
            return session["user_id"]


def get_learning_plan_item_user_id(item_id: UUID) -> UUID:
    """Return the owner of a learning-plan item or raise when it is absent."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT ec_learning_plans.user_id
                FROM ec_learning_plan_items
                JOIN ec_learning_plans
                    ON ec_learning_plans.id = ec_learning_plan_items.plan_id
                WHERE ec_learning_plan_items.id = %s
                """,
                (item_id,),
            )
            item = cursor.fetchone()
            if item is None:
                raise ResourceNotFoundError("learning plan item not found")
            return item["user_id"]


def create_session_record(payload: SessionCreate) -> dict[str, Any]:
    """Create one learning session for an existing user."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO ec_learning_sessions (
                    user_id, activity_type, learning_reason, content_source, topic
                )
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id, user_id, activity_type, learning_reason, content_source,
                          topic, started_at, ended_at
                """,
                (
                    payload.user_id,
                    payload.activity_type,
                    payload.learning_reason,
                    payload.content_source,
                    payload.topic,
                ),
            )
            record = cursor.fetchone()
    return dict(record)


def store_utterance(
    session_id: UUID,
    payload: UtteranceCreate,
) -> StoredUtterance:
    """Store one utterance and enqueue user-error analysis exactly once."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM ec_learning_sessions WHERE id = %s FOR UPDATE",
                (session_id,),
            )
            if cursor.fetchone() is None:
                raise ResourceNotFoundError("session not found")

            cursor.execute(
                """
                SELECT id, session_id, client_event_id, speaker, transcript, sequence_no,
                       metadata
                FROM ec_utterances
                WHERE client_event_id = %s
                """,
                (payload.client_event_id,),
            )
            existing = cursor.fetchone()
            if existing is not None:
                existing_record = dict(existing)
                if (
                    existing_record["session_id"] != session_id
                    or existing_record["speaker"] != payload.speaker
                    or existing_record["transcript"] != payload.transcript
                    or existing_record["metadata"] != payload.metadata
                ):
                    raise IdempotencyConflictError("client_event_id already has other content")

                cursor.execute(
                    """
                    SELECT id FROM ec_analysis_jobs
                    WHERE utterance_id = %s AND job_type = 'error_analysis'
                    """,
                    (existing_record["id"],),
                )
                job = cursor.fetchone()
                return StoredUtterance(
                    **existing_record,
                    analysis_job_id=None if job is None else job["id"],
                    created=False,
                )

            cursor.execute(
                """
                SELECT COALESCE(MAX(sequence_no), 0) + 1 AS next_sequence_no
                FROM ec_utterances
                WHERE session_id = %s
                """,
                (session_id,),
            )
            next_sequence_no = cursor.fetchone()["next_sequence_no"]

            cursor.execute(
                """
                INSERT INTO ec_utterances (
                    session_id, client_event_id, speaker, transcript, sequence_no, metadata
                )
                VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                RETURNING id, session_id, client_event_id, speaker, transcript, sequence_no,
                          metadata
                """,
                (
                    session_id,
                    payload.client_event_id,
                    payload.speaker,
                    payload.transcript,
                    next_sequence_no,
                    Jsonb(payload.metadata),
                ),
            )
            record = dict(cursor.fetchone())
            analysis_job_id: UUID | None = None

            if payload.speaker == Speaker.USER:
                cursor.execute(
                    """
                    INSERT INTO ec_analysis_jobs (utterance_id, job_type, status)
                    VALUES (%s, 'error_analysis', 'pending')
                    RETURNING id
                    """,
                    (record["id"],),
                )
                analysis_job_id = cursor.fetchone()["id"]

    return StoredUtterance(
        **record,
        analysis_job_id=analysis_job_id,
        created=True,
    )


def complete_session(session_id: UUID) -> CompletedSession:
    """End a session and enqueue one session-plan job."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE ec_learning_sessions
                SET ended_at = COALESCE(ended_at, now())
                WHERE id = %s
                RETURNING id, ended_at
                """,
                (session_id,),
            )
            session = cursor.fetchone()
            if session is None:
                raise ResourceNotFoundError("session not found")

            cursor.execute(
                """
                INSERT INTO ec_analysis_jobs (session_id, job_type, status)
                VALUES (%s, 'session_plan', 'pending')
                ON CONFLICT (session_id) WHERE job_type = 'session_plan' DO NOTHING
                RETURNING id
                """,
                (session_id,),
            )
            created_job = cursor.fetchone()
            if created_job is not None:
                return CompletedSession(
                    session_id=session["id"],
                    ended_at=session["ended_at"],
                    session_plan_job_id=created_job["id"],
                    created=True,
                )

            cursor.execute(
                """
                SELECT id FROM ec_analysis_jobs
                WHERE session_id = %s AND job_type = 'session_plan'
                """,
                (session_id,),
            )
            existing_job = cursor.fetchone()
            return CompletedSession(
                session_id=session["id"],
                ended_at=session["ended_at"],
                session_plan_job_id=existing_job["id"],
                created=False,
            )


def _get_plan(cursor: Any, plan_id: UUID, created: bool) -> LearningPlan:
    cursor.execute(
        """
        SELECT id, user_id, plan_type, scheduled_for, status, rationale
        FROM ec_learning_plans
        WHERE id = %s
        """,
        (plan_id,),
    )
    plan = dict(cursor.fetchone())
    cursor.execute(
        """
        SELECT id, position, item_type, title, instruction, pattern_id, source,
               estimated_minutes, status
        FROM ec_learning_plan_items
        WHERE plan_id = %s
        ORDER BY position
        """,
        (plan_id,),
    )
    return LearningPlan(
        **plan,
        items=[dict(item) for item in cursor.fetchall()],
        created=created,
    )


def _get_pending_review_task(cursor: Any, user_id: UUID) -> dict[str, Any] | None:
    cursor.execute(
        """
        SELECT ec_review_tasks.id, ec_review_tasks.pattern_id,
               ec_review_tasks.scenario_context, ec_error_patterns.target_form
        FROM ec_review_tasks
        JOIN ec_error_patterns
            ON ec_error_patterns.id = ec_review_tasks.pattern_id
        WHERE ec_review_tasks.user_id = %s AND ec_review_tasks.status = 'pending'
        ORDER BY ec_review_tasks.due_at, ec_review_tasks.created_at
        LIMIT 1
        """,
        (user_id,),
    )
    row = cursor.fetchone()
    return None if row is None else dict(row)


def _get_recent_session_context(cursor: Any, user_id: UUID) -> dict[str, Any] | None:
    cursor.execute(
        """
        SELECT content_source, topic
        FROM ec_learning_sessions
        WHERE user_id = %s
        ORDER BY started_at DESC
        LIMIT 1
        """,
        (user_id,),
    )
    row = cursor.fetchone()
    return None if row is None else dict(row)


def create_or_get_learning_plan(payload: LearningPlanCreate) -> LearningPlan:
    """Create one active three-item plan or return the existing plan."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM ec_users WHERE id = %s FOR UPDATE",
                (payload.user_id,),
            )
            if cursor.fetchone() is None:
                raise ResourceNotFoundError("user not found")

            cursor.execute(
                """
                SELECT id
                FROM ec_learning_plans
                WHERE user_id = %s
                  AND plan_type = %s
                  AND scheduled_for = %s
                  AND status = 'active'
                """,
                (payload.user_id, payload.plan_type, payload.scheduled_for),
            )
            existing = cursor.fetchone()
            if existing is not None:
                return _get_plan(cursor, existing["id"], created=False)

            review_task = _get_pending_review_task(cursor, payload.user_id)
            recent_session = _get_recent_session_context(cursor, payload.user_id)
            source = (
                recent_session["content_source"]
                if recent_session is not None
                else "free_talk"
            )
            recent_topic = (
                recent_session["topic"]
                if recent_session is not None and recent_session["topic"]
                else "daily life"
            )
            rationale = {
                "review_task_id": None if review_task is None else str(review_task["id"]),
                "recent_content_source": source,
                "recent_topic": recent_topic,
            }

            cursor.execute(
                """
                INSERT INTO ec_learning_plans (
                    user_id, plan_type, scheduled_for, status, rationale
                )
                VALUES (%s, %s, %s, 'active', %s::jsonb)
                ON CONFLICT (user_id, plan_type, scheduled_for)
                    WHERE status = 'active' DO NOTHING
                RETURNING id
                """,
                (
                    payload.user_id,
                    payload.plan_type,
                    payload.scheduled_for,
                    Jsonb(rationale),
                ),
            )
            inserted = cursor.fetchone()
            if inserted is None:
                cursor.execute(
                    """
                    SELECT id
                    FROM ec_learning_plans
                    WHERE user_id = %s
                      AND plan_type = %s
                      AND scheduled_for = %s
                      AND status = 'active'
                    """,
                    (payload.user_id, payload.plan_type, payload.scheduled_for),
                )
                return _get_plan(cursor, cursor.fetchone()["id"], created=False)

            plan_id = inserted["id"]
            if review_task is None:
                review_title = "Quick grammar review"
                review_instruction = "Rewrite one recent sentence with careful verb forms."
                review_pattern_id = None
            else:
                review_title = f"Review: {review_task['target_form']}"
                review_instruction = review_task["scenario_context"]
                review_pattern_id = review_task["pattern_id"]

            plan_items = (
                (
                    1,
                    "review",
                    review_title,
                    review_instruction,
                    review_pattern_id,
                    None,
                    3,
                ),
                (
                    2,
                    "question_review",
                    f"Review a recent {source} question",
                    f"Answer one recent {source} question again in your own words.",
                    None,
                    source,
                    3,
                ),
                (
                    3,
                    "conversation",
                    f"Short conversation: {recent_topic}",
                    f"Have a four-turn conversation about a new angle on {recent_topic}.",
                    None,
                    None,
                    4,
                ),
            )
            for item in plan_items:
                cursor.execute(
                    """
                    INSERT INTO ec_learning_plan_items (
                        plan_id, position, item_type, title, instruction, pattern_id,
                        source, estimated_minutes, status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pending')
                    """,
                    (plan_id, *item),
                )

            return _get_plan(cursor, plan_id, created=True)


def create_learning_plan_for_session(session_id: UUID) -> LearningPlan:
    """Generate the next-session plan for the user who completed a session."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT user_id FROM ec_learning_sessions WHERE id = %s",
                (session_id,),
            )
            session = cursor.fetchone()
            if session is None:
                raise ResourceNotFoundError("session not found")

    return create_or_get_learning_plan(
        LearningPlanCreate(user_id=session["user_id"], plan_type=PlanType.NEXT_SESSION)
    )


def get_active_learning_plan(user_id: UUID, plan_type: PlanType) -> LearningPlan:
    """Return the active plan for a user and plan type."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id
                FROM ec_learning_plans
                WHERE user_id = %s AND plan_type = %s AND status = 'active'
                ORDER BY scheduled_for DESC, created_at DESC
                LIMIT 1
                """,
                (user_id, plan_type),
            )
            row = cursor.fetchone()
            if row is None:
                raise ResourceNotFoundError("active learning plan not found")
            return _get_plan(cursor, row["id"], created=False)


def update_learning_plan_item_status(
    item_id: UUID,
    item_status: PlanItemStatus,
) -> LearningPlan:
    """Update an item and complete its plan when every item is resolved."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE ec_learning_plan_items
                SET status = %s
                WHERE id = %s
                RETURNING plan_id
                """,
                (item_status, item_id),
            )
            item = cursor.fetchone()
            if item is None:
                raise ResourceNotFoundError("learning plan item not found")

            cursor.execute(
                """
                SELECT count(*) AS pending_count
                FROM ec_learning_plan_items
                WHERE plan_id = %s AND status = 'pending'
                """,
                (item["plan_id"],),
            )
            if cursor.fetchone()["pending_count"] == 0:
                cursor.execute(
                    """
                    UPDATE ec_learning_plans
                    SET status = 'completed'
                    WHERE id = %s AND status = 'active'
                    """,
                    (item["plan_id"],),
                )

            return _get_plan(cursor, item["plan_id"], created=False)


def get_learning_context(user_id: UUID) -> dict[str, Any]:
    """Return compact personalization context for en-coach."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT id FROM ec_users WHERE id = %s", (user_id,))
            if cursor.fetchone() is None:
                raise ResourceNotFoundError("user not found")

            cursor.execute(
                """
                SELECT activity_type, content_source, topic, started_at
                FROM ec_learning_sessions
                WHERE user_id = %s
                ORDER BY started_at DESC
                LIMIT 3
                """,
                (user_id,),
            )
            recent_sessions = [dict(row) for row in cursor.fetchall()]

            cursor.execute(
                """
                SELECT ec_review_tasks.id, ec_review_tasks.task_type,
                       ec_error_patterns.target_form, ec_review_tasks.scenario_context,
                       ec_review_tasks.due_at
                FROM ec_review_tasks
                JOIN ec_error_patterns
                    ON ec_error_patterns.id = ec_review_tasks.pattern_id
                WHERE ec_review_tasks.user_id = %s
                  AND ec_review_tasks.status = 'pending'
                ORDER BY ec_review_tasks.due_at, ec_review_tasks.created_at
                LIMIT 3
                """,
                (user_id,),
            )
            pending_review_tasks = [dict(row) for row in cursor.fetchall()]

            cursor.execute(
                """
                SELECT id, category, target_form, frequency, mastery_score, next_review_at
                FROM ec_error_patterns
                WHERE user_id = %s
                ORDER BY frequency DESC, last_seen_at DESC NULLS LAST
                LIMIT 3
                """,
                (user_id,),
            )
            top_error_patterns = [dict(row) for row in cursor.fetchall()]

    return {
        "user_id": user_id,
        "recent_sessions": recent_sessions,
        "pending_review_tasks": pending_review_tasks,
        "top_error_patterns": top_error_patterns,
    }


def delete_user_data(user_id: UUID) -> None:
    """Delete all MVP learning data owned by one user."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT id FROM ec_users WHERE id = %s FOR UPDATE", (user_id,))
            if cursor.fetchone() is None:
                raise ResourceNotFoundError("user not found")

            cursor.execute("DELETE FROM ec_review_tasks WHERE user_id = %s", (user_id,))
            cursor.execute("DELETE FROM ec_learning_plans WHERE user_id = %s", (user_id,))
            cursor.execute(
                "DELETE FROM ec_learning_sessions WHERE user_id = %s",
                (user_id,),
            )
            cursor.execute("DELETE FROM ec_error_patterns WHERE user_id = %s", (user_id,))
            cursor.execute("DELETE FROM ec_users WHERE id = %s", (user_id,))


def _llm_run_from_row(row: Any, created: bool = False) -> LLMAnalysisRun:
    record = dict(row)
    record["cost_usd"] = float(record["cost_usd"])
    return LLMAnalysisRun(**record, created=created)


def enqueue_manual_llm_analysis(user_id: UUID, analysis_mode: str) -> LLMAnalysisRun:
    """Queue a manual LLM analysis; cumulative runs require explicit application."""
    if analysis_mode not in {"incremental", "cumulative"}:
        raise ValueError("analysis_mode must be incremental or cumulative")
    apply_results = analysis_mode == "incremental"
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT id FROM ec_users WHERE id = %s FOR UPDATE", (user_id,))
            if cursor.fetchone() is None:
                raise ResourceNotFoundError("user not found")
            cursor.execute(
                """
                INSERT INTO ec_llm_analysis_runs (
                    user_id, trigger_type, analysis_mode, apply_results, status,
                    window_start, window_end
                )
                VALUES (
                    %s, 'manual', %s, %s, 'pending',
                    now() - interval '1 month', now()
                )
                RETURNING id, user_id, trigger_type, analysis_mode, apply_results,
                          status, scheduled_for, window_start, window_end, report_text,
                          report_json, input_tokens, output_tokens, cost_usd, applied_at
                """,
                (user_id, analysis_mode, apply_results),
            )
            return _llm_run_from_row(cursor.fetchone(), created=True)


def enqueue_due_scheduled_llm_analyses() -> int:
    """Queue at most one Asia/Seoul 00:10 incremental run per user and local day."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO ec_llm_analysis_runs (
                    user_id, trigger_type, analysis_mode, apply_results, status,
                    scheduled_for, window_start, window_end
                )
                SELECT
                    id,
                    'scheduled',
                    'incremental',
                    true,
                    'pending',
                    (now() AT TIME ZONE 'Asia/Seoul')::date,
                    date_trunc('day', now() AT TIME ZONE 'Asia/Seoul')
                        AT TIME ZONE 'Asia/Seoul',
                    now()
                FROM ec_users
                WHERE (now() AT TIME ZONE 'Asia/Seoul')::time >= time '00:10'
                ON CONFLICT (user_id, scheduled_for)
                    WHERE trigger_type = 'scheduled' DO NOTHING
                RETURNING id
                """
            )
            return len(cursor.fetchall())


def get_llm_analysis_run_user_id(run_id: UUID) -> UUID:
    """Return the run owner or raise when the run does not exist."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT user_id FROM ec_llm_analysis_runs WHERE id = %s",
                (run_id,),
            )
            row = cursor.fetchone()
            if row is None:
                raise ResourceNotFoundError("LLM analysis run not found")
            return row["user_id"]


def get_llm_analysis_run(run_id: UUID) -> LLMAnalysisRun:
    """Fetch the privacy-scoped text report and execution status for one run."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, user_id, trigger_type, analysis_mode, apply_results, status,
                       scheduled_for, window_start, window_end, report_text, report_json,
                       input_tokens, output_tokens, cost_usd, applied_at
                FROM ec_llm_analysis_runs
                WHERE id = %s
                """,
                (run_id,),
            )
            row = cursor.fetchone()
            if row is None:
                raise ResourceNotFoundError("LLM analysis run not found")
            return _llm_run_from_row(row)


def get_llm_run_utterances(run: LLMAnalysisRun) -> list[dict[str, Any]]:
    """Snapshot eligible utterances and retain the selection for auditability."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT u.id, u.transcript
                FROM ec_utterances AS u
                JOIN ec_learning_sessions AS s ON s.id = u.session_id
                WHERE s.user_id = %s
                  AND u.speaker = 'user'
                  AND u.created_at >= %s
                  AND u.created_at <= %s
                  AND (
                      %s = 'cumulative'
                      OR (
                          %s = 'scheduled' AND u.created_at >= %s
                      )
                      OR NOT EXISTS (
                          SELECT 1
                          FROM ec_llm_analysis_run_utterances AS selected
                          JOIN ec_llm_analysis_runs AS prior
                            ON prior.id = selected.run_id
                          WHERE selected.utterance_id = u.id
                            AND prior.status = 'succeeded'
                      )
                  )
                ORDER BY u.created_at, u.sequence_no
                """,
                (
                    run.user_id,
                    run.window_start,
                    run.window_end,
                    run.analysis_mode,
                    run.trigger_type,
                    run.window_start,
                ),
            )
            utterances = [dict(row) for row in cursor.fetchall()]
            for utterance in utterances:
                cursor.execute(
                    """
                    INSERT INTO ec_llm_analysis_run_utterances (run_id, utterance_id)
                    VALUES (%s, %s)
                    ON CONFLICT DO NOTHING
                    """,
                    (run.id, utterance["id"]),
                )
    return utterances


def get_llm_daily_spend_usd() -> float:
    """Return completed LLM spend for the current Asia/Seoul local day."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COALESCE(sum(cost_usd), 0) AS spend_usd
                FROM ec_llm_analysis_runs
                WHERE completed_at IS NOT NULL
                  AND (completed_at AT TIME ZONE 'Asia/Seoul')::date
                      = (now() AT TIME ZONE 'Asia/Seoul')::date
                """
            )
            return float(cursor.fetchone()["spend_usd"])


def _upsert_llm_error_pattern(
    cursor: Any,
    user_id: UUID,
    candidate: ErrorCandidate,
) -> tuple[UUID, Any]:
    cursor.execute(
        """
        INSERT INTO ec_error_patterns (
            user_id, category, pattern_key, target_form, frequency, mastery_score,
            last_seen_at, next_review_at
        )
        VALUES (%s, %s, %s, %s, 1, 50, now(), now() + interval '1 day')
        ON CONFLICT (user_id, pattern_key) DO UPDATE
        SET category = EXCLUDED.category,
            target_form = EXCLUDED.target_form,
            frequency = ec_error_patterns.frequency + 1,
            mastery_score = GREATEST(0, ec_error_patterns.mastery_score - 10),
            last_seen_at = now(),
            next_review_at = now() + interval '1 day'
        RETURNING id, next_review_at
        """,
        (
            user_id,
            candidate.category,
            candidate.pattern_key,
            candidate.target_form,
        ),
    )
    pattern = cursor.fetchone()
    return pattern["id"], pattern["next_review_at"]


def _create_llm_review_task_if_needed(
    cursor: Any,
    user_id: UUID,
    pattern_id: UUID,
    target_form: str,
    due_at: Any,
) -> None:
    cursor.execute(
        """
        SELECT id FROM ec_review_tasks
        WHERE user_id = %s AND pattern_id = %s AND status = 'pending'
        LIMIT 1
        """,
        (user_id, pattern_id),
    )
    if cursor.fetchone() is not None:
        return
    cursor.execute(
        """
        INSERT INTO ec_review_tasks (
            user_id, pattern_id, task_type, scenario_context, due_at, status
        )
        VALUES (%s, %s, 'rephrase', %s, %s, 'pending')
        """,
        (
            user_id,
            pattern_id,
            f"Use “{target_form}” in a new sentence about a past event.",
            due_at,
        ),
    )


def save_llm_analysis_result(
    run_id: UUID,
    result: LLMAnalysisResult,
    cost_usd: float,
) -> None:
    """Persist a validated report and findings before optional result application."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT user_id, apply_results
                FROM ec_llm_analysis_runs
                WHERE id = %s FOR UPDATE
                """,
                (run_id,),
            )
            run = cursor.fetchone()
            if run is None:
                raise ResourceNotFoundError("LLM analysis run not found")

            for utterance_id, candidates in result.candidates_by_utterance.items():
                for candidate in candidates:
                    cursor.execute(
                        """
                        INSERT INTO ec_llm_analysis_findings (
                            run_id, utterance_id, category, pattern_key, target_form,
                            original_span, correction, severity, confidence
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (run_id, utterance_id, pattern_key, original_span)
                            DO NOTHING
                        """,
                        (
                            run_id,
                            utterance_id,
                            candidate.category,
                            candidate.pattern_key,
                            candidate.target_form,
                            candidate.original_span,
                            candidate.correction,
                            candidate.severity,
                            candidate.confidence,
                        ),
                    )
            cursor.execute(
                """
                UPDATE ec_llm_analysis_runs
                SET status = 'succeeded',
                    locked_at = NULL,
                    report_text = %s,
                    report_json = %s::jsonb,
                    input_tokens = %s,
                    output_tokens = %s,
                    cost_usd = %s,
                    completed_at = now(),
                    last_error = NULL
                WHERE id = %s
                """,
                (
                    result.report_text,
                    Jsonb(
                        {
                            "finding_count": sum(
                                len(items)
                                for items in result.candidates_by_utterance.values()
                            )
                        }
                    ),
                    result.input_tokens,
                    result.output_tokens,
                    cost_usd,
                    run_id,
                ),
            )

    if run["apply_results"]:
        apply_llm_analysis_results(run_id)


def apply_llm_analysis_results(run_id: UUID) -> LLMAnalysisRun:
    """Apply deferred cumulative findings only after an explicit API request."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT user_id, status
                FROM ec_llm_analysis_runs
                WHERE id = %s FOR UPDATE
                """,
                (run_id,),
            )
            run = cursor.fetchone()
            if run is None:
                raise ResourceNotFoundError("LLM analysis run not found")
            if run["status"] != "succeeded":
                raise ValueError("LLM analysis run is not ready to apply")

            cursor.execute(
                """
                SELECT id, utterance_id, category, pattern_key, target_form,
                       original_span, correction, severity, confidence
                FROM ec_llm_analysis_findings
                WHERE run_id = %s AND applied_at IS NULL
                FOR UPDATE
                """,
                (run_id,),
            )
            for finding in cursor.fetchall():
                candidate = ErrorCandidate(
                    category=finding["category"],
                    pattern_key=finding["pattern_key"],
                    target_form=finding["target_form"],
                    original_span=finding["original_span"],
                    correction=finding["correction"],
                    severity=finding["severity"],
                    confidence=float(finding["confidence"]),
                )
                pattern_id, due_at = _upsert_llm_error_pattern(
                    cursor,
                    run["user_id"],
                    candidate,
                )
                cursor.execute(
                    """
                    INSERT INTO ec_error_occurrences (
                        utterance_id, pattern_id, original_span, correction,
                        severity, confidence
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        finding["utterance_id"],
                        pattern_id,
                        candidate.original_span,
                        candidate.correction,
                        candidate.severity,
                        candidate.confidence,
                    ),
                )
                _create_llm_review_task_if_needed(
                    cursor,
                    run["user_id"],
                    pattern_id,
                    candidate.target_form,
                    due_at,
                )
                cursor.execute(
                    "UPDATE ec_llm_analysis_findings SET applied_at = now() WHERE id = %s",
                    (finding["id"],),
                )
            cursor.execute(
                """
                UPDATE ec_llm_analysis_runs
                SET applied_at = COALESCE(applied_at, now())
                WHERE id = %s
                """,
                (run_id,),
            )

    return get_llm_analysis_run(run_id)
