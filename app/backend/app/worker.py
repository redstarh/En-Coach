"""PostgreSQL polling worker for error analysis and review tasks."""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.analysis import ErrorCandidate, analyze_transcript
from app.config import get_llm_settings
from app.db import database_connection
from app.llm import calculate_cost_usd, get_llm_analyzer, maximum_possible_cost_usd
from app.services import (
    create_learning_plan_for_session,
    get_llm_analysis_run,
    get_llm_daily_spend_usd,
    get_llm_run_utterances,
    save_llm_analysis_result,
)

MAX_ATTEMPTS = 10


@dataclass(frozen=True)
class ClaimedJob:
    id: UUID
    utterance_id: UUID


@dataclass(frozen=True)
class ClaimedSessionPlanJob:
    id: UUID
    session_id: UUID


@dataclass(frozen=True)
class ClaimedLLMAnalysisRun:
    id: UUID


@dataclass(frozen=True)
class WorkerResult:
    processed_jobs: int
    created_occurrences: int
    created_review_tasks: int
    created_learning_plans: int
    processed_llm_analyses: int = 0


def claim_error_analysis_job() -> ClaimedJob | None:
    """Atomically claim one available error-analysis job."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH next_job AS (
                    SELECT id
                    FROM ec_analysis_jobs
                    WHERE job_type = 'error_analysis'
                      AND (
                          (status = 'pending' AND available_at <= now())
                          OR (
                              status = 'processing'
                              AND locked_at < now() - interval '5 minutes'
                          )
                      )
                    ORDER BY available_at, created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE ec_analysis_jobs AS job
                SET status = 'processing',
                    locked_at = now(),
                    attempt_count = attempt_count + 1
                FROM next_job
                WHERE job.id = next_job.id
                RETURNING job.id, job.utterance_id
                """
            )
            row = cursor.fetchone()

    if row is None:
        return None
    return ClaimedJob(id=row["id"], utterance_id=row["utterance_id"])


def claim_session_plan_job() -> ClaimedSessionPlanJob | None:
    """Atomically claim one available next-plan generation job."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH next_job AS (
                    SELECT id
                    FROM ec_analysis_jobs
                    WHERE job_type = 'session_plan'
                      AND (
                          (status = 'pending' AND available_at <= now())
                          OR (
                              status = 'processing'
                              AND locked_at < now() - interval '5 minutes'
                          )
                      )
                    ORDER BY available_at, created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE ec_analysis_jobs AS job
                SET status = 'processing',
                    locked_at = now(),
                    attempt_count = attempt_count + 1
                FROM next_job
                WHERE job.id = next_job.id
                RETURNING job.id, job.session_id
                """
            )
            row = cursor.fetchone()

    if row is None:
        return None
    return ClaimedSessionPlanJob(id=row["id"], session_id=row["session_id"])


def claim_llm_analysis_run() -> ClaimedLLMAnalysisRun | None:
    """Atomically claim one deferred LLM analysis run."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                WITH next_run AS (
                    SELECT id
                    FROM ec_llm_analysis_runs
                    WHERE (
                        (status = 'pending' AND available_at <= now())
                        OR (
                            status = 'processing'
                            AND locked_at < now() - interval '5 minutes'
                        )
                    )
                    ORDER BY available_at, created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE ec_llm_analysis_runs AS run
                SET status = 'processing',
                    locked_at = now(),
                    attempt_count = attempt_count + 1
                FROM next_run
                WHERE run.id = next_run.id
                RETURNING run.id
                """
            )
            row = cursor.fetchone()
    return None if row is None else ClaimedLLMAnalysisRun(id=row["id"])


def _upsert_error_pattern(
    cursor: Any,
    user_id: UUID,
    candidate: ErrorCandidate,
) -> tuple[UUID, Any]:
    cursor.execute(
        """
        INSERT INTO ec_error_patterns (
            user_id,
            category,
            pattern_key,
            target_form,
            frequency,
            mastery_score,
            last_seen_at,
            next_review_at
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


def _create_review_task_if_needed(
    cursor: Any,
    user_id: UUID,
    pattern_id: UUID,
    target_form: str,
    due_at: Any,
) -> bool:
    cursor.execute(
        """
        SELECT id
        FROM ec_review_tasks
        WHERE user_id = %s AND pattern_id = %s AND status = 'pending'
        LIMIT 1
        """,
        (user_id, pattern_id),
    )
    if cursor.fetchone() is not None:
        return False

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
    return True


def process_claimed_error_job(job: ClaimedJob) -> tuple[int, int]:
    """Analyze a claimed job and return occurrence/task counts."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT u.id, u.transcript, s.user_id
                FROM ec_utterances AS u
                JOIN ec_learning_sessions AS s ON s.id = u.session_id
                WHERE u.id = %s
                """,
                (job.utterance_id,),
            )
            utterance = cursor.fetchone()
            if utterance is None:
                raise RuntimeError("analysis job references a missing utterance")

            candidates = analyze_transcript(utterance["transcript"])
            review_task_count = 0
            for candidate in candidates:
                pattern_id, next_review_at = _upsert_error_pattern(
                    cursor,
                    utterance["user_id"],
                    candidate,
                )
                cursor.execute(
                    """
                    INSERT INTO ec_error_occurrences (
                        utterance_id,
                        pattern_id,
                        original_span,
                        correction,
                        severity,
                        confidence
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        utterance["id"],
                        pattern_id,
                        candidate.original_span,
                        candidate.correction,
                        candidate.severity,
                        candidate.confidence,
                    ),
                )
                review_task_count += _create_review_task_if_needed(
                    cursor,
                    utterance["user_id"],
                    pattern_id,
                    candidate.target_form,
                    next_review_at,
                )

            cursor.execute(
                """
                UPDATE ec_analysis_jobs
                SET status = 'succeeded', locked_at = NULL, last_error = NULL
                WHERE id = %s
                """,
                (job.id,),
            )

    return len(candidates), review_task_count


def process_claimed_session_plan_job(job: ClaimedSessionPlanJob) -> int:
    """Generate a plan for a completed session and finish its job."""
    plan = create_learning_plan_for_session(job.session_id)
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE ec_analysis_jobs
                SET status = 'succeeded', locked_at = NULL, last_error = NULL
                WHERE id = %s
                """,
                (job.id,),
            )
    return int(plan.created)


def reschedule_or_fail_job(job_id: UUID, error: Exception) -> str:
    """Retry transient failures with backoff, then mark the final failure."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE ec_analysis_jobs
                SET status = CASE
                        WHEN attempt_count >= %s THEN 'failed'
                        ELSE 'pending'
                    END,
                    locked_at = NULL,
                    available_at = CASE
                        WHEN attempt_count >= %s THEN available_at
                        ELSE now()
                             + LEAST(300, power(2, attempt_count)::integer)
                               * interval '1 second'
                    END,
                    last_error = %s
                WHERE id = %s
                RETURNING status
                """,
                (MAX_ATTEMPTS, MAX_ATTEMPTS, str(error)[:2_000], job_id),
            )
            row = cursor.fetchone()
    return row["status"]


def reschedule_or_fail_llm_run(run_id: UUID, error: Exception) -> str:
    """Retry an LLM run with the same bounded backoff policy as other jobs."""
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE ec_llm_analysis_runs
                SET status = CASE
                        WHEN attempt_count >= %s THEN 'failed'
                        ELSE 'pending'
                    END,
                    locked_at = NULL,
                    available_at = CASE
                        WHEN attempt_count >= %s THEN available_at
                        ELSE now()
                             + LEAST(300, power(2, attempt_count)::integer)
                               * interval '1 second'
                    END,
                    last_error = %s
                WHERE id = %s
                RETURNING status
                """,
                (MAX_ATTEMPTS, MAX_ATTEMPTS, str(error)[:2_000], run_id),
            )
            row = cursor.fetchone()
    return row["status"]


def _mark_llm_run_complete_without_provider(run_id: UUID, report_text: str) -> None:
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE ec_llm_analysis_runs
                SET status = 'succeeded',
                    locked_at = NULL,
                    report_text = %s,
                    completed_at = now(),
                    last_error = NULL
                WHERE id = %s
                """,
                (report_text, run_id),
            )


def _mark_llm_run_budget_exceeded(run_id: UUID, message: str) -> None:
    with database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE ec_llm_analysis_runs
                SET status = 'budget_exceeded',
                    locked_at = NULL,
                    last_error = %s,
                    completed_at = now()
                WHERE id = %s
                """,
                (message[:2_000], run_id),
            )


def process_claimed_llm_analysis_run(job: ClaimedLLMAnalysisRun) -> None:
    """Run a selected utterance batch through the configured LLM provider."""
    settings = get_llm_settings()
    if not settings.enabled:
        raise RuntimeError("LLM analysis is disabled")
    if get_llm_daily_spend_usd() >= settings.daily_budget_usd:
        _mark_llm_run_budget_exceeded(
            job.id,
            "daily LLM budget has already been exhausted",
        )
        return

    run = get_llm_analysis_run(job.id)
    utterances = get_llm_run_utterances(run)
    if not utterances:
        _mark_llm_run_complete_without_provider(
            job.id,
            "분석할 사용자 발화가 없습니다.",
        )
        return

    if get_llm_daily_spend_usd() + maximum_possible_cost_usd(
        utterances, settings
    ) > settings.daily_budget_usd:
        _mark_llm_run_budget_exceeded(
            job.id,
            "LLM request was not sent because its bounded maximum cost exceeds the daily budget",
        )
        return

    result = get_llm_analyzer().analyze(utterances)
    cost_usd = calculate_cost_usd(
        result.input_tokens,
        result.output_tokens,
        settings,
    )
    if get_llm_daily_spend_usd() + cost_usd > settings.daily_budget_usd:
        _mark_llm_run_budget_exceeded(
            job.id,
            "LLM response would exceed the daily budget; findings were not applied",
        )
        return
    save_llm_analysis_result(job.id, result, cost_usd)


def process_available_error_jobs(limit: int = 10) -> WorkerResult:
    """Process up to ``limit`` error-analysis jobs."""
    processed_jobs = 0
    created_occurrences = 0
    created_review_tasks = 0

    for _ in range(limit):
        job = claim_error_analysis_job()
        if job is None:
            break

        try:
            occurrence_count, review_task_count = process_claimed_error_job(job)
        except Exception as error:
            reschedule_or_fail_job(job.id, error)
            processed_jobs += 1
            continue

        processed_jobs += 1
        created_occurrences += occurrence_count
        created_review_tasks += review_task_count

    return WorkerResult(
        processed_jobs=processed_jobs,
        created_occurrences=created_occurrences,
        created_review_tasks=created_review_tasks,
        created_learning_plans=0,
    )


def process_available_jobs(limit: int = 10) -> WorkerResult:
    """Process error-analysis and session-plan jobs without starving either type."""
    processed_jobs = 0
    created_occurrences = 0
    created_review_tasks = 0
    created_learning_plans = 0
    processed_llm_analyses = 0

    if get_llm_settings().enabled:
        from app.services import enqueue_due_scheduled_llm_analyses

        enqueue_due_scheduled_llm_analyses()

    for _ in range(limit):
        error_job = claim_error_analysis_job()
        if error_job is not None:
            try:
                occurrence_count, review_task_count = process_claimed_error_job(error_job)
            except Exception as error:
                reschedule_or_fail_job(error_job.id, error)
                processed_jobs += 1
                continue

            processed_jobs += 1
            created_occurrences += occurrence_count
            created_review_tasks += review_task_count
            continue

        plan_job = claim_session_plan_job()
        if plan_job is not None:
            try:
                created_learning_plans += process_claimed_session_plan_job(plan_job)
            except Exception as error:
                reschedule_or_fail_job(plan_job.id, error)
                processed_jobs += 1
                continue
            processed_jobs += 1
            continue

        llm_run = claim_llm_analysis_run()
        if llm_run is None:
            break
        try:
            process_claimed_llm_analysis_run(llm_run)
        except Exception as error:
            reschedule_or_fail_llm_run(llm_run.id, error)
        processed_jobs += 1
        processed_llm_analyses += 1

    return WorkerResult(
        processed_jobs=processed_jobs,
        created_occurrences=created_occurrences,
        created_review_tasks=created_review_tasks,
        created_learning_plans=created_learning_plans,
        processed_llm_analyses=processed_llm_analyses,
    )


def run_forever(poll_seconds: float) -> None:
    """Poll PostgreSQL until the process is stopped."""
    while True:
        process_available_jobs()
        time.sleep(poll_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the En-Coach analysis worker.")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process currently available jobs once and exit.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum jobs to process per polling cycle.",
    )
    parser.add_argument(
        "--poll-seconds",
        type=float,
        default=2.0,
        help="Seconds to wait between polling cycles.",
    )
    args = parser.parse_args()

    if args.once:
        result = process_available_jobs(limit=args.limit)
        print(
            "Processed "
            f"{result.processed_jobs} jobs, "
            f"{result.created_occurrences} occurrences, "
            f"{result.created_review_tasks} review tasks, "
            f"{result.created_learning_plans} learning plans, "
            f"{result.processed_llm_analyses} LLM analyses."
        )
        return

    run_forever(args.poll_seconds)


if __name__ == "__main__":
    main()
