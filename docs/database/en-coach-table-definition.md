# En-Coach 테이블 정의서

## 스키마 경계

모든 En-Coach 데이터베이스 객체는 PostgreSQL 전용 스키마 **`en_coach`** 안에
생성한다. 실제 테이블 이름은 `en_coach.ec_users`,
`en_coach.ec_learning_sessions`처럼 `ec_` 접두어를 사용한다. 다른 앱이 같은 DB의 `public` 또는
별도 스키마를 사용해도 테이블 이름이 충돌하지 않는다.

Backend와 Worker는 연결을 열 때마다 `search_path`를 `en_coach`만으로 설정한다.
자기 스키마에 없는 테이블은 즉시 오류가 나며 `public`의 OhMyEnglish 테이블로
fallback하지 않는다.

| 항목 | 값 |
|---|---|
| 스키마 | `en_coach` |
| 테이블 수 | 업무 테이블 12 + migration 추적표 1 |
| UUID 생성 | `pgcrypto` 확장의 `gen_random_uuid()` |
| migration | `001_initial_schema.sql` + `003_llm_analysis.sql` |
| migration 추적 | `en_coach.schema_migrations` |

`002_move_legacy_public_tables_to_en_coach.sql`은 공유 DB에서 public 테이블을
절대 이동하지 않는 no-op이다. migration 적용 이력은
`en_coach.schema_migrations`에만 기록한다.

## `en_coach.schema_migrations`

En-Coach migration runner만 사용하는 적용 이력이다. OhMyEnglish의
`public.schema_migrations`와 공유하지 않는다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `filename` | `text` | 아니오 | PK, migration 파일명 |
| `checksum` | `text` | 아니오 | SHA-256; 적용 뒤 파일 변경 감지 |
| `applied_at` | `timestamptz` | 아니오 | `now()` |

## 관계

```text
en_coach.ec_users
 ├─ ec_learning_sessions
 │   └─ ec_utterances
 │       └─ ec_error_occurrences ── ec_error_patterns
 ├─ ec_error_patterns
 │   └─ ec_review_tasks
 └─ ec_learning_plans
     └─ ec_learning_plan_items

ec_utterances        ── ec_analysis_jobs (error_analysis)
ec_learning_sessions ── ec_analysis_jobs (session_plan)

ec_users             ── ec_llm_analysis_runs
ec_llm_analysis_runs ── ec_llm_analysis_run_utterances ── ec_utterances
ec_llm_analysis_runs ── ec_llm_analysis_findings ── ec_utterances
```

## `en_coach.ec_users`

학습 데이터의 소유자다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `id` | `uuid` | 아니오 | PK, `gen_random_uuid()` |
| `display_name` | `text` | 아니오 |  |
| `timezone` | `text` | 아니오 | `'Asia/Seoul'` |
| `current_level` | `text` | 아니오 | `'A2'` |
| `goal` | `text` | 예 |  |
| `created_at` | `timestamptz` | 아니오 | `now()` |

## `en_coach.ec_learning_sessions`

한 번의 대화 또는 학습 단위다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `id` | `uuid` | 아니오 | PK, `gen_random_uuid()` |
| `user_id` | `uuid` | 아니오 | FK → `ec_users.id` |
| `activity_type` | `text` | 아니오 | `conversation`, `correction`, `role_play`, `question_review`, `planning` |
| `learning_reason` | `text` | 아니오 | `course_follow_up`, `error_review`, `free_practice`, `plan_execution`, `other` |
| `content_source` | `text` | 아니오 | `duolingo`, `speak`, `wall_street_english`, `free_talk`, `other` |
| `topic` | `text` | 예 |  |
| `started_at` | `timestamptz` | 아니오 | `now()` |
| `ended_at` | `timestamptz` | 예 | `ended_at >= started_at` |
| `summary` | `jsonb` | 아니오 | `'{}'::jsonb` |

## `en_coach.ec_utterances`

세션 안의 사용자·코치 발화를 순서대로 저장한다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `id` | `uuid` | 아니오 | PK, `gen_random_uuid()` |
| `session_id` | `uuid` | 아니오 | FK → `ec_learning_sessions.id`, `ON DELETE CASCADE` |
| `client_event_id` | `uuid` | 아니오 | UNIQUE, 멱등 키 |
| `speaker` | `text` | 아니오 | `user`, `coach` |
| `transcript` | `text` | 아니오 |  |
| `sequence_no` | `integer` | 아니오 | 양수, UNIQUE (`session_id`, `sequence_no`) |
| `metadata` | `jsonb` | 아니오 | `'{}'::jsonb` |
| `created_at` | `timestamptz` | 아니오 | `now()` |

## `en_coach.ec_error_patterns`

사용자별로 재사용 가능한 오류 패턴을 누적한다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `id` | `uuid` | 아니오 | PK, `gen_random_uuid()` |
| `user_id` | `uuid` | 아니오 | FK → `ec_users.id`, UNIQUE (`user_id`, `pattern_key`) |
| `category` | `text` | 아니오 | `verb_tense`, `article`, `preposition`, `word_order`, `word_choice`, `business_expression` |
| `pattern_key` | `text` | 아니오 | 사용자별 패턴 식별자 |
| `target_form` | `text` | 아니오 | 목표 표현 |
| `frequency` | `integer` | 아니오 | `0`, 0 이상 |
| `mastery_score` | `numeric(5,2)` | 아니오 | `0`, 0~100 |
| `last_seen_at` | `timestamptz` | 예 |  |
| `next_review_at` | `timestamptz` | 예 | 인덱스 (`user_id`, `next_review_at`) |
| `created_at` | `timestamptz` | 아니오 | `now()` |

## `en_coach.ec_error_occurrences`

실제 발화와 오류 패턴의 발생 기록을 연결한다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `id` | `uuid` | 아니오 | PK, `gen_random_uuid()` |
| `utterance_id` | `uuid` | 아니오 | FK → `ec_utterances.id`, `ON DELETE CASCADE` |
| `pattern_id` | `uuid` | 아니오 | FK → `ec_error_patterns.id`, `ON DELETE CASCADE` |
| `original_span` | `text` | 아니오 | 원문 오류 부분 |
| `correction` | `text` | 아니오 | 교정문 |
| `severity` | `text` | 아니오 | `low`, `medium`, `high` |
| `confidence` | `numeric(3,2)` | 아니오 | 0~1 |
| `created_at` | `timestamptz` | 아니오 | `now()` |

## `en_coach.ec_review_tasks`

오류 패턴을 복습 행동으로 바꾼 과제다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `id` | `uuid` | 아니오 | PK, `gen_random_uuid()` |
| `user_id` | `uuid` | 아니오 | FK → `ec_users.id`, 인덱스 (`user_id`, `status`, `due_at`) |
| `pattern_id` | `uuid` | 아니오 | FK → `ec_error_patterns.id` |
| `task_type` | `text` | 아니오 | `rephrase`, `role_play`, `qa_drill` |
| `scenario_context` | `text` | 아니오 | 연습 지시 |
| `due_at` | `timestamptz` | 아니오 |  |
| `status` | `text` | 아니오 | `pending`, `done`, `skipped` |
| `created_at` | `timestamptz` | 아니오 | `now()` |

## `en_coach.ec_learning_plans`

다음 세션 또는 일일 학습 계획의 헤더다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `id` | `uuid` | 아니오 | PK, `gen_random_uuid()` |
| `user_id` | `uuid` | 아니오 | FK → `ec_users.id` |
| `plan_type` | `text` | 아니오 | `next_session`, `daily` |
| `scheduled_for` | `date` | 아니오 |  |
| `status` | `text` | 아니오 | `active`, `completed`, `superseded` |
| `rationale` | `jsonb` | 아니오 | `'{}'::jsonb` |
| `created_at` | `timestamptz` | 아니오 | `now()` |

인덱스는 (`user_id`, `status`, `scheduled_for`)이며, `status = 'active'`일 때만
UNIQUE (`user_id`, `plan_type`, `scheduled_for`)를 강제한다.

## `en_coach.ec_learning_plan_items`

하나의 계획을 이루는 최대 세 개의 학습 항목이다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `id` | `uuid` | 아니오 | PK, `gen_random_uuid()` |
| `plan_id` | `uuid` | 아니오 | FK → `ec_learning_plans.id`, `ON DELETE CASCADE` |
| `position` | `smallint` | 아니오 | 1~3, UNIQUE (`plan_id`, `position`) |
| `item_type` | `text` | 아니오 | `review`, `question_review`, `conversation` |
| `title` | `text` | 아니오 |  |
| `instruction` | `text` | 아니오 |  |
| `pattern_id` | `uuid` | 예 | FK → `ec_error_patterns.id` |
| `source` | `text` | 예 |  |
| `estimated_minutes` | `smallint` | 아니오 | 1~10 |
| `status` | `text` | 아니오 | `pending`, `done`, `skipped` |
| `created_at` | `timestamptz` | 아니오 | `now()` |

## `en_coach.ec_analysis_jobs`

PostgreSQL 기반 비동기 작업 큐다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `id` | `uuid` | 아니오 | PK, `gen_random_uuid()` |
| `utterance_id` | `uuid` | 조건부 | FK → `ec_utterances.id`, `ON DELETE CASCADE` |
| `session_id` | `uuid` | 조건부 | FK → `ec_learning_sessions.id`, `ON DELETE CASCADE` |
| `job_type` | `text` | 아니오 | `error_analysis`, `session_plan` |
| `status` | `text` | 아니오 | `pending`, `processing`, `succeeded`, `failed` |
| `attempt_count` | `smallint` | 아니오 | `0`, 0 이상 |
| `available_at` | `timestamptz` | 아니오 | `now()` |
| `locked_at` | `timestamptz` | 예 |  |
| `last_error` | `text` | 예 |  |
| `created_at` | `timestamptz` | 아니오 | `now()` |

`job_type = 'error_analysis'`이면 `utterance_id`만, `session_plan`이면
`session_id`만 존재해야 한다. job별 대상에 부분 UNIQUE 인덱스를 둬 중복 등록을
막고, (`status`, `available_at`) 인덱스로 Worker polling을 지원한다.

## `en_coach.ec_llm_analysis_runs`

일일 또는 수동 LLM 분석의 실행 이력·텍스트 리포트·비용 사용량이다. Worker는
`pending` run을 claim해 처리한다. 일일 run은 사용자·Asia/Seoul 기준 날짜마다 하나만
생성한다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `id` | `uuid` | 아니오 | PK, `gen_random_uuid()` |
| `user_id` | `uuid` | 아니오 | FK → `ec_users.id`, `ON DELETE CASCADE` |
| `trigger_type` | `text` | 아니오 | `scheduled`, `manual` |
| `analysis_mode` | `text` | 아니오 | `incremental`, `cumulative` |
| `apply_results` | `boolean` | 아니오 | 증분은 true, 누적은 false |
| `status` | `text` | 아니오 | `pending`, `processing`, `succeeded`, `failed`, `budget_exceeded` |
| `scheduled_for` | `date` | 조건부 | scheduled run의 Asia/Seoul 날짜 |
| `window_start` / `window_end` | `timestamptz` | 아니오 | 분석 대상 시간 범위 |
| `attempt_count` / `available_at` / `locked_at` | 작업 제어 | 조건부 | 기존 Worker와 같은 재시도·claim 모델 |
| `report_text` / `report_json` | `text` / `jsonb` | 예 / 아니오 | 텍스트 리포트와 최소 요약 |
| `input_tokens` / `output_tokens` / `cost_usd` | 사용량 | 아니오 | 비용 보호와 감사용 |
| `applied_at` | `timestamptz` | 예 | 누적 결과를 명시적으로 반영한 시각 |
| `last_error` / `completed_at` | 실행 결과 | 예 | 실패·예산 초과 진단용 |

`(user_id, scheduled_for)`는 `trigger_type = 'scheduled'`일 때만 UNIQUE다.

## `en_coach.ec_llm_analysis_run_utterances`

각 LLM run이 실제로 분석한 사용자 발화의 고정 목록이다. run 재시도·감사 시
대상 범위를 보존하고, 같은 발화를 불필요하게 다시 증분 분석하지 않는 기준이다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `run_id` | `uuid` | 아니오 | FK → `ec_llm_analysis_runs.id`, `ON DELETE CASCADE` |
| `utterance_id` | `uuid` | 아니오 | FK → `ec_utterances.id`, `ON DELETE CASCADE` |

복합 PK는 (`run_id`, `utterance_id`)다.

## `en_coach.ec_llm_analysis_findings`

검증된 LLM 분석 결과를 저장한다. 일반 증분 run은 즉시 오류 패턴·복습 과제에
반영하고, 누적 run은 `applied_at`이 비어 있는 report-only 상태로 보관하다가
명시적 반영 요청 때 적용한다.

| 컬럼 | 타입 | NULL | 기본값·제약 |
|---|---|---:|---|
| `id` | `uuid` | 아니오 | PK, `gen_random_uuid()` |
| `run_id` / `utterance_id` | `uuid` | 아니오 | 각 run·발화 FK, `ON DELETE CASCADE` |
| `category` | `text` | 아니오 | 오류 패턴과 같은 6개 category |
| `pattern_key` / `target_form` | `text` | 아니오 | 재사용 가능한 오류 키·목표 표현 |
| `original_span` / `correction` | `text` | 아니오 | 원문 부분·교정 |
| `severity` / `confidence` | `text` / `numeric(3,2)` | 아니오 | `low`·`medium`·`high`, 0~1 |
| `applied_at` | `timestamptz` | 예 | 학습 데이터 반영 시각 |
| `created_at` | `timestamptz` | 아니오 | `now()` |

같은 run·발화·패턴·원문 부분은 UNIQUE로 중복 저장되지 않는다.
