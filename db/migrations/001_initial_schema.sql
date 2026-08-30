CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS en_coach;
SET search_path TO en_coach;

CREATE TABLE ec_users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name text NOT NULL,
    timezone text NOT NULL DEFAULT 'Asia/Seoul',
    current_level text NOT NULL DEFAULT 'A2',
    goal text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ec_learning_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES ec_users(id),
    activity_type text NOT NULL CHECK (
        activity_type IN (
            'conversation',
            'correction',
            'role_play',
            'question_review',
            'planning'
        )
    ),
    learning_reason text NOT NULL CHECK (
        learning_reason IN (
            'course_follow_up',
            'error_review',
            'free_practice',
            'plan_execution',
            'other'
        )
    ),
    content_source text NOT NULL CHECK (
        content_source IN (
            'duolingo',
            'speak',
            'wall_street_english',
            'free_talk',
            'other'
        )
    ),
    topic text,
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    CHECK (ended_at IS NULL OR ended_at >= started_at)
);

CREATE TABLE ec_utterances (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL REFERENCES ec_learning_sessions(id) ON DELETE CASCADE,
    client_event_id uuid NOT NULL UNIQUE,
    speaker text NOT NULL CHECK (speaker IN ('user', 'coach')),
    transcript text NOT NULL,
    sequence_no integer NOT NULL CHECK (sequence_no > 0),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (session_id, sequence_no)
);

CREATE TABLE ec_error_patterns (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES ec_users(id),
    category text NOT NULL CHECK (
        category IN (
            'verb_tense',
            'article',
            'preposition',
            'word_order',
            'word_choice',
            'business_expression'
        )
    ),
    pattern_key text NOT NULL,
    target_form text NOT NULL,
    frequency integer NOT NULL DEFAULT 0 CHECK (frequency >= 0),
    mastery_score numeric(5, 2) NOT NULL DEFAULT 0 CHECK (
        mastery_score >= 0 AND mastery_score <= 100
    ),
    last_seen_at timestamptz,
    next_review_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, pattern_key)
);

CREATE TABLE ec_error_occurrences (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    utterance_id uuid NOT NULL REFERENCES ec_utterances(id) ON DELETE CASCADE,
    pattern_id uuid NOT NULL REFERENCES ec_error_patterns(id) ON DELETE CASCADE,
    original_span text NOT NULL,
    correction text NOT NULL,
    severity text NOT NULL CHECK (severity IN ('low', 'medium', 'high')),
    confidence numeric(3, 2) NOT NULL CHECK (
        confidence >= 0 AND confidence <= 1
    ),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ec_review_tasks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES ec_users(id),
    pattern_id uuid NOT NULL REFERENCES ec_error_patterns(id),
    task_type text NOT NULL CHECK (
        task_type IN ('rephrase', 'role_play', 'qa_drill')
    ),
    scenario_context text NOT NULL,
    due_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('pending', 'done', 'skipped')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ec_learning_plans (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES ec_users(id),
    plan_type text NOT NULL CHECK (plan_type IN ('next_session', 'daily')),
    scheduled_for date NOT NULL,
    status text NOT NULL CHECK (
        status IN ('active', 'completed', 'superseded')
    ),
    rationale jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ec_learning_plan_items (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id uuid NOT NULL REFERENCES ec_learning_plans(id) ON DELETE CASCADE,
    position smallint NOT NULL CHECK (position BETWEEN 1 AND 3),
    item_type text NOT NULL CHECK (
        item_type IN ('review', 'question_review', 'conversation')
    ),
    title text NOT NULL,
    instruction text NOT NULL,
    pattern_id uuid REFERENCES ec_error_patterns(id),
    source text,
    estimated_minutes smallint NOT NULL CHECK (
        estimated_minutes BETWEEN 1 AND 10
    ),
    status text NOT NULL CHECK (status IN ('pending', 'done', 'skipped')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (plan_id, position)
);

CREATE TABLE ec_analysis_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    utterance_id uuid REFERENCES ec_utterances(id) ON DELETE CASCADE,
    session_id uuid REFERENCES ec_learning_sessions(id) ON DELETE CASCADE,
    job_type text NOT NULL CHECK (
        job_type IN ('error_analysis', 'session_plan')
    ),
    status text NOT NULL CHECK (
        status IN ('pending', 'processing', 'succeeded', 'failed')
    ),
    attempt_count smallint NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    available_at timestamptz NOT NULL DEFAULT now(),
    locked_at timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (
        (job_type = 'error_analysis' AND utterance_id IS NOT NULL AND session_id IS NULL)
        OR
        (job_type = 'session_plan' AND session_id IS NOT NULL AND utterance_id IS NULL)
    )
);

CREATE INDEX error_patterns_user_next_review_at_idx
    ON ec_error_patterns (user_id, next_review_at);

CREATE INDEX review_tasks_user_status_due_at_idx
    ON ec_review_tasks (user_id, status, due_at);

CREATE INDEX learning_plans_user_status_scheduled_for_idx
    ON ec_learning_plans (user_id, status, scheduled_for);

CREATE UNIQUE INDEX learning_plans_one_active_per_scope_idx
    ON ec_learning_plans (user_id, plan_type, scheduled_for)
    WHERE status = 'active';

CREATE INDEX analysis_jobs_status_available_at_idx
    ON ec_analysis_jobs (status, available_at);

CREATE UNIQUE INDEX analysis_jobs_one_error_analysis_per_utterance_idx
    ON ec_analysis_jobs (utterance_id)
    WHERE job_type = 'error_analysis';

CREATE UNIQUE INDEX analysis_jobs_one_session_plan_per_session_idx
    ON ec_analysis_jobs (session_id)
    WHERE job_type = 'session_plan';
