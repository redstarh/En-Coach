SET search_path TO en_coach;

CREATE TABLE ec_llm_analysis_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES ec_users(id) ON DELETE CASCADE,
    trigger_type text NOT NULL CHECK (trigger_type IN ('scheduled', 'manual')),
    analysis_mode text NOT NULL CHECK (
        analysis_mode IN ('incremental', 'cumulative')
    ),
    apply_results boolean NOT NULL DEFAULT false,
    status text NOT NULL CHECK (
        status IN ('pending', 'processing', 'succeeded', 'failed', 'budget_exceeded')
    ),
    scheduled_for date,
    window_start timestamptz NOT NULL,
    window_end timestamptz NOT NULL,
    attempt_count smallint NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    available_at timestamptz NOT NULL DEFAULT now(),
    locked_at timestamptz,
    report_text text,
    report_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    input_tokens integer NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens integer NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    cost_usd numeric(12, 6) NOT NULL DEFAULT 0 CHECK (cost_usd >= 0),
    applied_at timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    CHECK (window_end >= window_start),
    CHECK (
        (trigger_type = 'scheduled' AND scheduled_for IS NOT NULL)
        OR trigger_type = 'manual'
    )
);

CREATE TABLE ec_llm_analysis_run_utterances (
    run_id uuid NOT NULL REFERENCES ec_llm_analysis_runs(id) ON DELETE CASCADE,
    utterance_id uuid NOT NULL REFERENCES ec_utterances(id) ON DELETE CASCADE,
    PRIMARY KEY (run_id, utterance_id)
);

CREATE TABLE ec_llm_analysis_findings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES ec_llm_analysis_runs(id) ON DELETE CASCADE,
    utterance_id uuid NOT NULL REFERENCES ec_utterances(id) ON DELETE CASCADE,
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
    original_span text NOT NULL,
    correction text NOT NULL,
    severity text NOT NULL CHECK (severity IN ('low', 'medium', 'high')),
    confidence numeric(3, 2) NOT NULL CHECK (
        confidence >= 0 AND confidence <= 1
    ),
    applied_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, utterance_id, pattern_key, original_span)
);

CREATE INDEX llm_analysis_runs_claim_idx
    ON ec_llm_analysis_runs (status, available_at);

CREATE UNIQUE INDEX llm_analysis_runs_one_scheduled_per_user_day_idx
    ON ec_llm_analysis_runs (user_id, scheduled_for)
    WHERE trigger_type = 'scheduled';

CREATE INDEX llm_analysis_findings_run_applied_idx
    ON ec_llm_analysis_findings (run_id, applied_at);
