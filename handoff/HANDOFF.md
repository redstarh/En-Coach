# En-Coach Handoff

## 새 세션 재개 요약 — 2026-08-30

### 완료 상태

- MVP T0–T11이 모두 `done`이다. 정본 상태는
  `docs/planning/mvp-task-status.md`다.
- 공용 운영 DB는 `ohmyenglish`이며 En-Coach는 `en_coach` 스키마의
  `ec_*` 12개 업무 테이블과 `schema_migrations`만 사용한다.
- 로컬 단일 사용자·static Bearer·DB readiness 검증은
  `app/backend/.env` 기반으로 완료됐다. `.env`는 Git 추적 제외 대상이다.
- NSK 원칙을 적용한 결정론적 E2E harness와 성능 smoke test를 실제 격리 DB
  `en_coach_harness_test`에서 실행했다. 4턴 대화 저장 → Worker 오류 분석 →
  복습 과제 → 10분 학습 계획 → context/plan 검증이 성공했다. 성능 smoke test는
  100건 순차 p95 14.38ms, 동시성 10 p95 70.93ms, Worker 완료 2.392초로 SLA를
  통과했다. cleanup 뒤 사용자 소유 업무 데이터는 모두 0건이었다.

### 새 세션에서 먼저 실행할 검증

```bash
cd ~/MyProject/En-Coach/app/backend
.venv/bin/python -m pytest -q
.venv/bin/python scripts/run_e2e_harness.py
.venv/bin/python scripts/run_performance_smoke.py
```

뒤의 두 명령은 `EN_COACH_TEST_DATABASE_URL`이 `.env`에 있어야 하며, `_test` 또는
`_smoke`로 끝나는 분리 DB만 허용한다. 공유 운영 DB `ohmyenglish`에서는 실행할 수
없다. 운영 DB의 readiness 검증 전에는 `003_llm_analysis.sql` migration을 적용해야
한다.

### 다음 우선순위

1. 운영 DB에 `003_llm_analysis.sql`을 적용한다.
2. 승인된 LLM 공급자 키·모델·입력/출력 토큰 가격을 비밀 관리 환경에 주입해
   `LLM_ENABLED=true`로 기동한다. 키 값은 읽거나 기록하지 않는다.
3. 실제 Backend 프로세스를 기동해 `/healthz`, `/readyz`, `/version`, 수동 분석
   생성·조회·누적 결과 반영 HTTP 경로를
   점검한다.

### 참고·주의

- 테스트 시나리오와 runner 흐름도:
  `docs/operations/test-scenarios.html`
- 배포·로컬 설정:
  `docs/operations/deployment.md`
- En-Coach 폴더는 현재 Git 저장소가 아니어서 Orca 전용 terminal은 OhMyEnglish
  worktree를 호스트로 사용해 En-Coach 디렉터리에서 harness를 실행했다. Git
  초기화는 하지 않았다.
- 초기 사용자는 1명이다. 인증은 사용자 로컬 `zshrc` 환경의 Bearer API Key를
  유지하며, 키 값은 읽거나 코드·문서·로그에 기록하지 않는다. 별도 인증 방식은
  현재 고려하지 않는다.

## 현재 상태

PostgreSQL 기반 개인 영어 학습 MVP의 T0–T11 구현과 격리 환경 검증을 완료했다.

`T0 — MVP 데이터 계약 확정`과
`T1 — Backend 기반과 PostgreSQL 마이그레이션`,
`T2 — 학습 이력 저장 API`,
`T3 — 오류 분석·복습 Worker`,
`T4 — 다음 학습 계획`,
`T5 — en-coach 연동과 검증`,
`T6 — 배포 안전장치·운영 관찰성`,
`T7 — 공용 DB 스키마 격리·테이블 정의`,
`T8 — OhMyEnglish 공용 DB 연동`,
`T9 — 로컬 폐쇄 MVP 설정`,
`T10 — NSK 방식 E2E runner 적용`,
`T11 — LLM 분석·성능 SLA 구현`은 모두 `done`이다.
세부 상태는 `docs/planning/mvp-task-status.md`를 정본으로 사용한다.

## 다음 세션의 시작 순서

1. `README.md`를 읽어 프로젝트 구조를 확인한다.
2. `docs/planning/mvp-task-status.md`와 이 문서를 읽는다.
3. Git 상태를 확인한다.
4. 위 “새 세션 재개 요약”의 세 검증 명령을 실행하고, 다음 우선순위 중 하나를
   선택해 진행한다.

## T10에서 완료한 구현 — NSK 방식 E2E runner 적용

- `/Users/redstar/Downloads/runner-harness-nsk.md`를 검토했다. Java Nova·kiro-cli·
  Orca hook 전제는 En-Coach에 직접 맞지 않지만, 별도 runner가 사용자 역할을
  재현하고 산출물을 직접 검증하는 원칙은 적용 가능하다.
- `scripts/run_e2e_harness.py`는 고정 4턴 대화를 API에 보내고, Worker로 오류
  분석·복습 과제·다음 계획을 처리한 뒤 learning context와 활성 계획을 검증한다.
- `EN_COACH_TEST_DATABASE_URL`이 필요하며, DB 이름이 `_test` 또는 `_smoke`로
  끝나지 않으면 실행을 거부한다. 따라서 공유 운영 DB `ohmyenglish`에는 쓸 수
  없다.
- `en_coach_harness_test` 격리 DB를 만들고 `pgcrypto`를 설치했다. 이 DB에서
  migration을 적용하고 Orca의 `en-coach-e2e` 터미널로 harness를 실행해
  `E2E learning-flow harness verified.`를 확인했다.
- harness 종료 뒤 `ec_users`, 세션·발화·오류·복습·계획 테이블은 모두 0건이고,
  migration 이력 2건만 남은 것을 확인했다.
- runner 안전장치와 전체 단위 테스트 31건을 통과했다.

## T9에서 완료한 구현

- `app/backend/.env`를 Git 추적에서 제외하고 자동 로딩하되, 실행 환경 변수는
  덮어쓰지 않게 했다.
- 단일 사용자 UUID `cd542233-79e0-4ccf-867d-5d2850cd9f3f`를
  `en_coach.ec_users`에 등록했다. 기본 프로필은 En-Coach User, Asia/Seoul, A2,
  실용 영어 회화 향상이다.
- 로컬/폐쇄 MVP는 static Bearer를 유지하며, 외부 공개 전 OIDC로 전환한다.
  OhMyEnglish 데이터는 현재 완전 분리 상태로 유지한다.
- `scripts/bootstrap_local_user.py`와 `scripts/verify_local_mvp.py`를 추가했고,
  실제 DB readiness와 인증된 learning-context 조회를 통과했다.
- 단위 테스트 28건을 통과했다.

## T8에서 완료한 구현

- OhMyEnglish의 공유 DB 지침에 따라 En-Coach 업무 테이블 9개를 모두
  `en_coach.ec_*`로 변경했다. `search_path`에서 `public`을 제거해 같은 이름의
  OhMyEnglish 테이블로 fallback할 수 없게 했다.
- `002`는 public 테이블을 이동하지 않는 no-op으로 바꿨다. migration runner는
  `en_coach.schema_migrations`에 파일명·SHA-256·적용 시각을 기록하고 advisory
  lock으로 동시 실행을 막는다.
- 로컬 `ohmyenglish` DB에 `001`, `002`를 적용했다. DB 카탈로그에서
  `en_coach` search path, `ec_*` 9개 업무 테이블, `schema_migrations`, public의
  `ec_*` 테이블 0개를 확인했고, 앱 연결 검증도 통과했다.
- 전체 테이블 정의는 `docs/database/en-coach-table-definition.md`에 있다.
- 단위 테스트 27건을 통과했다.

## T7에서 완료한 구현

- 모든 신규 En-Coach 테이블은 `public`이 아닌 `en_coach` 전용 PostgreSQL
  스키마에 생성한다. Backend와 Worker는 매 연결에서
  `search_path = en_coach`만 설정해 다른 앱의 같은 이름 테이블을 읽거나
  쓰지 않는다.
- `002_move_legacy_public_tables_to_en_coach.sql`은 공유 DB에서 public 테이블을
  옮기지 않는 안전한 no-op이다.
- `/readyz`와 DB 연결 검증은 `en_coach` 스키마의 9개 테이블이 모두 있을 때만
  성공한다.
- 전체 정의서는 `docs/database/en-coach-table-definition.md`에 저장했다.
- 단위 테스트 25건을 통과했다.

## T6에서 완료한 구현

- `AUTH_MODE=static_bearer`와 `AUTH_TOKEN`, `AUTH_USER_ID`로 단일 사용자 MVP의
  Bearer 인증을 지원한다. 인증이 켜진 경우 요청의 사용자 ID와 세션·계획 항목의
  실제 소유자를 모두 검증한다.
- `ENVIRONMENT=production`에서 인증을 끄면 프로세스 기동 전에 실패한다. 개발
  환경은 기존 로컬 흐름을 위해 `AUTH_MODE=disabled`를 허용한다.
- 모든 HTTP 응답에 `X-Request-ID`를 넣고, 개인정보·토큰·쿼리 문자열을 제외한
  JSON 접근 로그를 남긴다. `/version`은 배포 버전을 반환한다.
- `docs/operations/deployment.md`에 환경 변수, migration·상태 확인, 관찰성
  기준을 기록했다.
- 전체 단위 테스트 22건을 통과했다. 실제 배포에는 DB 비밀을 주입하고 migration을
  적용한 뒤 `/readyz`를 확인해야 한다.

## T5에서 완료한 구현

- 전역 `en-coach` Skill에 Backend가 설정된 경우에만 적용하는 최소 연동 규칙을
  추가했다. 응답 전 학습 문맥 조회, 표시 후 발화 저장, 명시적 세션 종료 시 비동기
  완료 처리, 명시적 확인 후 개인 데이터 삭제의 경계를 정의한다.
- `GET /v1/learning-context?user_id=...`는 최근 세션 최대 3건, 미완료 복습 과제
  최대 3건, 주요 오류 패턴 최대 3건을 반환한다.
- `DELETE /v1/users/{user_id}`는 해당 사용자의 MVP 학습 데이터(세션·발화·job·오류
  패턴·복습 과제·계획)를 영구 삭제한다.
- `process_available_jobs()`는 오류 분석 job을 세션 계획 job보다 먼저 처리한다.
  같은 세션에서 새 오류의 복습 과제가 계획 첫 항목에 반영된다.
- 단위 테스트 17건과 임시 PostgreSQL 통합 검증을 통과했다. 통합 검증은 사용자
  발화 저장, `goed → went` 분석, 복습 과제 생성, 다음 계획 생성, 문맥 조회,
  삭제 후 관련 7개 테이블 0건을 확인했다.

## T2 진행 상황

- `POST /v1/sessions`로 기존 사용자의 학습 세션을 생성한다.
- `POST /v1/sessions/{id}/utterances`는 발화 한 건을 저장한다. 사용자 발화에는
  `error_analysis` job을 등록하고, 동일 `client_event_id` 재시도에는 기존 결과를
  반환한다. 같은 ID에 다른 내용이 오면 `409`를 반환한다.
- `POST /v1/sessions/{id}/complete`는 세션 종료와 `session_plan` job 등록을
  처리하며, 재시도 시 기존 job을 반환한다.
- `pytest -q` 8건과 임시 PostgreSQL 17 통합 검증을 통과했다. 통합 검증에는
  사용자·세션·사용자/코치 발화·재시도·세션 완료·404·409 경로와 동시 요청
  순번·멱등성 검증이 포함된다.

## T3 진행 상황

- `app/worker.py`는 PostgreSQL의 `error_analysis` job을 `FOR UPDATE SKIP LOCKED`로
  선점해 처리한다. 멈춘 `processing` job은 5분 뒤 다시 선점할 수 있다.
- 현재 고신뢰 규칙은 `goed → went` 동사 과거형 오류만 처리한다. 오류가 없거나
  신뢰할 수 없는 문장은 pattern·review task를 만들지 않는다.
- 오류가 확인되면 `error_patterns`를 upsert하고, `error_occurrences`를 추가하며,
  같은 pattern의 미완료 `review_tasks`가 없을 때만 새 복습 과제를 만든다.
- `python -m app.worker --once`로 일회성 실행을 검증했다. 임시 PostgreSQL에서
  반복 오류의 빈도·숙련도 누적, 복습 중복 방지, 올바른 문장 무시를 확인했다.
- `I has → I have`, `more better → better` 규칙을 추가했다. 실패한 job은 최대 10회
  지수 백오프로 재예약하고, 마지막 실패에서만 `failed`로 전환한다.

## T4에서 완료한 구현

- `POST /v1/learning-plans`는 미완료 복습·최근 콘텐츠 출처·최근 주제를 바탕으로
  3분·3분·4분의 세 항목 계획을 만든다. 같은 사용자·계획 유형·대상일의 활성 계획은
  새로 만들지 않고 기존 계획을 반환한다.
- `GET /v1/learning-plans/active`로 활성 계획을 조회하고,
  `PATCH /v1/learning-plan-items/{id}`로 항목을 `done` 또는 `skipped` 처리한다.
  모든 항목이 완료되면 계획도 `completed`가 된다.
- Worker가 `session_plan` job을 처리해 세션 종료 후 계획을 생성한다.
- 단위 테스트 14건과 임시 PostgreSQL 통합 검증을 통과했다.

## T1에서 완료한 구현

- `app/backend/`에 FastAPI 애플리케이션 골격과 `/healthz`, `/readyz`를 만들었다.
- `app/backend/.env.example`에 `DATABASE_URL` 예시를 추가하고,
  `scripts/verify_db_connection.py`로 실제 연결을 확인할 수 있게 했다.
- `db/migrations/001_initial_schema.sql`에 T0 데이터 계약의 9개 테이블, enum
  `CHECK` 제약, 인덱스, 부분 유니크 인덱스를 구현했다.
- `app/backend/.venv`에 프로젝트 의존성을 설치했다.
- 임시 PostgreSQL 17에서 migration 적용, 사용자·세션 생성, 연결 스크립트 실행을
  확인했고, 재검증에서 `pytest -q` 3개 테스트, 실제 `/readyz`, 멱등성·활성 계획·job
  제약까지 통과했다.

실제 실행 환경에서는 `app/backend/.env.example`을 참고해 `DATABASE_URL`을
설정해야 한다.

## T0에서 확정한 데이터 계약

1. `learning_sessions`는 `learning_reason`과 `content_source`를 별도 필드로
   사용한다. `learning_source`는 사용하지 않는다.
2. 세션 활동 enum은 `activity_type`의 `conversation`, `correction`, `role_play`,
   `question_review`, `planning`으로 단일화한다. `mode`는 사용하지 않는다.
3. `analysis_jobs`의 `error_analysis`는 `utterance_id`만, `session_plan`은
   `session_id`만 사용하도록 `CHECK` 제약과 job별 부분 유니크 인덱스를 둔다.
4. 활성 계획은 사용자·계획 유형·대상일마다 하나만 허용한다. 새 계획 생성 시
   기존 활성 계획을 대체하거나 기존 계획을 반환한다.
5. MVP는 텍스트 대화·학습 기록·PostgreSQL job queue에 한정한다. 음성은 전사 후
   텍스트 저장 경로를 재사용하는 후속 기능이고, SQS는 같은 job 계약을 유지하는
   후속 queue 교체 단계다.

이 계약은 `db/migrations/001_initial_schema.sql`에 구현돼 있다.

## 컨텍스트 전환 규칙

컨텍스트 사용량이 약 70%에 이르면 새 구현을 시작하지 않는다.

1. `docs/planning/mvp-task-status.md`에 상태·검증·다음 행동을 기록한다.
2. 이 문서에 변경 파일과 재개 지점을 기록한다.
3. 새 세션에서 이 문서와 Task Status를 먼저 읽고 재개한다.

## 검증 상태

- 데이터 설계·Task plan의 다섯 불일치 해소 완료
- T0 결정 사항을 Task Status와 handoff에 반영 완료
- T1 FastAPI 기반·최초 migration·임시 PostgreSQL 검증 완료
- T2 학습 이력 API·T3 Worker·T4 다음 학습 계획·T5 en-coach 연동과 삭제 경로
  검증 완료
