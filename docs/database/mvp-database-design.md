# PostgreSQL MVP 데이터 설계

## 목적과 범위

이 설계는 `en_coach` 전용 PostgreSQL 스키마 안의 개인용 영어 학습 MVP 최소 영속
데이터를 정의한다. 전체 컬럼·제약·인덱스는
`en-coach-table-definition.md`를 정본으로 사용한다.

- `en-coach`의 질문과 답변을 학습 이력으로 남긴다.
- 반복 오류를 패턴 단위로 축적하고 복습 과제를 만든다.
- 최근 이력과 미복습 과제를 기반으로 다음 학습 계획을 만든다.
- 답변 표시는 저장과 분석을 기다리지 않는다.

이 MVP는 텍스트 대화와 학습 기록만 다룬다. 음성 녹음·전사, 다중 사용자 권한,
주간 리포트 UI, 외부 메시지 큐는 MVP 이후 범위다. 음성 기능을 추가할 때는 전사된
텍스트를 이 문서의 `ec_utterances` 저장 경로로 전달하며, 별도의 음성 파일 모델을
MVP 스키마에 추가하지 않는다. 작업 큐는 MVP에서 PostgreSQL을 사용하고, 운영 규모가
필요로 할 때 동일한 job 계약과 멱등 키를 유지한 채 SQS로 교체한다.

## 저장 흐름

```text
사용자 질문
  → en-coach 답변 표시
  → turn 완료 이벤트
  → PostgreSQL: 세션·발화·analysis job 저장
  → Worker: 오류 패턴·복습 과제 분석
  → 세션 종료 또는 계획 요청 시 다음 학습 계획 생성
```

저장 요청에는 `client_event_id`를 사용한다. 같은 이벤트가 재전송되어도
발화와 분석 작업은 한 번만 저장한다.

## 스키마 격리

모든 테이블은 `en_coach` 스키마에 생성한다. Backend와 Worker는 연결마다
`search_path`를 `en_coach`만으로 고정한다. 모든 자기 테이블에는 `ec_` 접두어를
쓰므로, 다른 앱이 공용 DB의 `public` 또는 별도 스키마를 사용해도 이름이
충돌하거나 fallback하지 않는다.

## 관계

```text
ec_users
  ├─ ec_learning_sessions
  │    └─ ec_utterances
  │         └─ ec_error_occurrences ── ec_error_patterns
  ├─ ec_error_patterns
  │    └─ ec_review_tasks
  └─ ec_learning_plans
       └─ ec_learning_plan_items

ec_utterances ── error-analysis ec_analysis_jobs
ec_learning_sessions ── session-plan ec_analysis_jobs
```

## 테이블

### `ec_users`

개인용 MVP에서도 단일 사용자 레코드를 둔다. 이후 계정 기능을 추가해도 모든
학습 데이터의 소유 관계를 유지할 수 있다.

| 컬럼 | 타입 | 규칙 |
|---|---|---|
| `id` | `uuid` | PK, `gen_random_uuid()` |
| `display_name` | `text` | not null |
| `timezone` | `text` | default `Asia/Seoul` |
| `current_level` | `text` | default `A2` |
| `goal` | `text` | nullable |
| `created_at` | `timestamptz` | default now() |

### `ec_learning_sessions`

한 번의 대화 또는 학습 묶음이다.

| 컬럼 | 타입 | 규칙 |
|---|---|---|
| `id` | `uuid` | PK |
| `user_id` | `uuid` | FK → `ec_users` |
| `activity_type` | `text` | not null; 세션 활동의 단일 enum: `conversation`, `correction`, `role_play`, `question_review`, `planning` |
| `learning_reason` | `text` | not null; 학습을 시작한 이유: `course_follow_up`, `error_review`, `free_practice`, `plan_execution`, `other` |
| `content_source` | `text` | not null; 콘텐츠 출처: `duolingo`, `speak`, `wall_street_english`, `free_talk`, `other` |
| `topic` | `text` | nullable |
| `started_at` | `timestamptz` | default now() |
| `ended_at` | `timestamptz` | nullable |
| `summary` | `jsonb` | default `{}` |

`mode`와 `learning_source`는 사용하지 않는다. `activity_type`은 세션이 무엇을
했는지, `learning_reason`은 왜 시작했는지, `content_source`는 어떤 외부 콘텐츠를
기반으로 했는지를 각각 나타낸다.

### `ec_utterances`

사용자 질문과 `en-coach` 답변을 순서대로 저장한다. 질문·답변은 별도 행으로
저장해 나중에 역할별 조회와 오류 연결을 단순하게 유지한다.

| 컬럼 | 타입 | 규칙 |
|---|---|---|
| `id` | `uuid` | PK |
| `session_id` | `uuid` | FK → `ec_learning_sessions`, cascade delete |
| `client_event_id` | `uuid` | not null, unique |
| `speaker` | `text` | `user`, `coach` |
| `transcript` | `text` | not null |
| `sequence_no` | `integer` | 세션 내 unique |
| `metadata` | `jsonb` | 출처, 주제, 교정 결과 등 |
| `created_at` | `timestamptz` | default now() |

`metadata`에는 예를 들어 `course_lesson`, `topic`, `correction`,
`response_style`을 넣되, 검색이 필요한 값은 별도 컬럼으로 승격한다.

### `ec_error_patterns`

개별 문장이 아니라 재사용 가능한 오류를 저장한다.

| 컬럼 | 타입 | 규칙 |
|---|---|---|
| `id` | `uuid` | PK |
| `user_id` | `uuid` | FK → `ec_users` |
| `category` | `text` | `verb_tense`, `article`, `preposition`, `word_order`, `word_choice`, `business_expression` |
| `pattern_key` | `text` | 사용자별 unique |
| `target_form` | `text` | 목표 표현 |
| `frequency` | `integer` | default 0 |
| `mastery_score` | `numeric(5,2)` | 0~100 |
| `last_seen_at` | `timestamptz` | nullable |
| `next_review_at` | `timestamptz` | nullable |
| `created_at` | `timestamptz` | default now() |

낮은 신뢰도의 단발성 오류나 단순한 문체 선호는 이 테이블에 저장하지 않는다.

### `ec_error_occurrences`

특정 발화와 오류 패턴의 연결이다.

| 컬럼 | 타입 | 규칙 |
|---|---|---|
| `id` | `uuid` | PK |
| `utterance_id` | `uuid` | FK → `ec_utterances`, cascade delete |
| `pattern_id` | `uuid` | FK → `ec_error_patterns`, cascade delete |
| `original_span` | `text` | 원문 일부 |
| `correction` | `text` | 교정문 |
| `severity` | `text` | `low`, `medium`, `high` |
| `confidence` | `numeric(3,2)` | 0~1 |
| `created_at` | `timestamptz` | default now() |

### `ec_review_tasks`

재학습해야 할 오류 패턴을 사용자 행동 단위로 만든다.

| 컬럼 | 타입 | 규칙 |
|---|---|---|
| `id` | `uuid` | PK |
| `user_id` | `uuid` | FK → `ec_users` |
| `pattern_id` | `uuid` | FK → `ec_error_patterns` |
| `task_type` | `text` | `rephrase`, `role_play`, `qa_drill` |
| `scenario_context` | `text` | 다른 문맥의 연습 지시 |
| `due_at` | `timestamptz` | not null |
| `status` | `text` | `pending`, `done`, `skipped` |
| `created_at` | `timestamptz` | default now() |

### `ec_learning_plans`

다음 세션 또는 오늘의 학습 계획이다.

| 컬럼 | 타입 | 규칙 |
|---|---|---|
| `id` | `uuid` | PK |
| `user_id` | `uuid` | FK → `ec_users` |
| `plan_type` | `text` | `next_session`, `daily` |
| `scheduled_for` | `date` | not null |
| `status` | `text` | `active`, `completed`, `superseded` |
| `rationale` | `jsonb` | 추천 근거 |
| `created_at` | `timestamptz` | default now() |

### `ec_learning_plan_items`

계획은 기본 세 항목으로 제한한다: 미복습 오류 하나, 최근 학습 출처 기반 문제
하나, 새 주제의 짧은 대화 하나.

| 컬럼 | 타입 | 규칙 |
|---|---|---|
| `id` | `uuid` | PK |
| `plan_id` | `uuid` | FK → `ec_learning_plans`, cascade delete |
| `position` | `smallint` | 계획 내 unique |
| `item_type` | `text` | `review`, `question_review`, `conversation` |
| `title` | `text` | not null |
| `instruction` | `text` | not null |
| `pattern_id` | `uuid` | nullable FK → `ec_error_patterns` |
| `source` | `text` | nullable |
| `estimated_minutes` | `smallint` | 1~10 |
| `status` | `text` | `pending`, `done`, `skipped` |
| `created_at` | `timestamptz` | default now() |

### `ec_analysis_jobs`

MVP에서는 Redis/SQS 대신 PostgreSQL 테이블을 작업 큐로 사용한다.

| 컬럼 | 타입 | 규칙 |
|---|---|---|
| `id` | `uuid` | PK |
| `utterance_id` | `uuid` | nullable FK → `ec_utterances`, cascade delete; `error_analysis`에서만 사용 |
| `session_id` | `uuid` | nullable FK → `ec_learning_sessions`, cascade delete; `session_plan`에서만 사용 |
| `job_type` | `text` | `error_analysis`, `session_plan` |
| `status` | `text` | `pending`, `processing`, `succeeded`, `failed` |
| `attempt_count` | `smallint` | default 0 |
| `available_at` | `timestamptz` | default now() |
| `locked_at` | `timestamptz` | nullable |
| `last_error` | `text` | nullable |
| `created_at` | `timestamptz` | default now() |

`error_analysis` job은 `utterance_id`만, `session_plan` job은 `session_id`만 가져야
한다. 이 규칙은 아래 의미의 `CHECK` 제약으로 강제한다.

```sql
(job_type = 'error_analysis' AND utterance_id IS NOT NULL AND session_id IS NULL)
OR
(job_type = 'session_plan' AND session_id IS NOT NULL AND utterance_id IS NULL)
```

## 인덱스와 데이터 규칙

- `ec_utterances(session_id, sequence_no)` unique
- `ec_error_patterns(user_id, pattern_key)` unique
- `ec_error_patterns(user_id, next_review_at)` index
- `ec_review_tasks(user_id, status, due_at)` index
- `ec_learning_plans(user_id, status, scheduled_for)` index
- `ec_learning_plans(user_id, plan_type, scheduled_for) WHERE status = 'active'` unique
- `ec_analysis_jobs(status, available_at)` index
- `ec_analysis_jobs(utterance_id) WHERE job_type = 'error_analysis'` unique
- `ec_analysis_jobs(session_id) WHERE job_type = 'session_plan'` unique

활성 계획은 사용자·계획 유형·대상일(`scheduled_for`)마다 하나만 허용한다. 새 계획을
만들기 전에 같은 범위의 기존 활성 계획을 `superseded`로 바꾼 뒤 생성하거나, 기존
계획을 반환한다. 세션 완료 요청의 재시도는 `session_plan` job을 중복 생성하지 않는다.

오류 분석은 사용자 발화에만 적용한다. Wall Street English 문제의 정답 확인처럼
사용자가 영어 문장을 직접 만들지 않은 경우에는 이력을 남기되 오류 패턴은 만들지
않는다.

## MVP API 경계

| API | 역할 |
|---|---|
| `POST /v1/sessions` | 세션 시작 |
| `POST /v1/sessions/{id}/utterances` | 답변 완료 후 발화 저장과 분석 작업 등록 |
| `POST /v1/sessions/{id}/complete` | 세션 종료와 계획 생성 작업 등록 |
| `GET /v1/learning-context` | 최근 이력, 미복습 과제, 상위 오류 조회 |
| `GET /v1/learning-plans/active` | 현재 계획 조회 |

`en-coach`는 `GET /v1/learning-context`를 통해 짧은 개인화 컨텍스트만 받고,
응답 생성 경로에서 분석 Worker 완료를 기다리지 않는다.
