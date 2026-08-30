# MVP Task Status

_마지막 갱신: 2026-08-30_

상태값: `not_started` · `in_progress` · `blocked` · `done`

| Task | 상태 | 현재 결과 | 다음 행동 | 검증 |
|---|---|---|---|---|
| T0 — MVP 데이터 계약 확정 | done | 다섯 설계·로드맵 충돌을 해소해 단일 정본 스키마를 확정함 | T1 시작 전 코딩 모델과 PostgreSQL 연결 정보를 확정 | 데이터 설계·Task plan·handoff 상호 검토 완료; 기존 migration 비교 대상 없음 |
| T1 — Backend 기반과 PostgreSQL 마이그레이션 | done | FastAPI 골격·`DATABASE_URL` 예시·최초 스키마 migration 구현 | T2에서 세션·발화 저장 API 구현 | 재검증 완료: HTTP 테스트 3건, 빈 PostgreSQL 17 migration·사용자/세션 생성·`readyz`·핵심 UNIQUE/CHECK 제약 통과 |
| T2 — 학습 이력 저장 API | done | 세션·발화·세션 완료 API와 `client_event_id` 멱등 처리를 구현함 | T3 Worker가 등록된 job을 처리 | API 계약 검토 완료; HTTP 테스트 8건, 임시 PostgreSQL 정상·오류·동시성 통합 검증 통과 |
| T3 — 오류 분석·복습 Worker | done | PostgreSQL polling Worker, 고신뢰 규칙 분석, 오류 패턴·발생 기록·복습 과제 생성을 구현함 | T4에서 다음 학습 계획 생성 구현 | 단위 테스트 11건, 임시 PostgreSQL에서 오류 누적·복습 중복 방지·정상 문장 무시·지수 백오프 재시도 검증 통과 |
| T4 — 다음 학습 계획 | done | 세 항목·10분 계획 생성, 활성 계획 조회, 항목 상태 갱신, session plan job 처리를 구현함 | T5에서 en-coach 연동과 통합 검증 | 단위 테스트 14건, 임시 PostgreSQL에서 생성·중복 방지·완료 처리·session plan Worker 검증 통과 |
| T5 — en-coach 연동과 검증 | done | Skill 최소 연동 지침, 학습 문맥 조회·개인 데이터 삭제 API를 구현함 | 실제 배포 환경의 `DATABASE_URL`과 인증 경계 설정 | 단위 테스트 17건, 임시 PostgreSQL 저장→분석→계획→문맥 조회→삭제 통합 검증 통과 |
| T6 — 배포 안전장치·운영 관찰성 | done | 운영용 정적 Bearer 인증·리소스 소유자 확인·요청 ID·JSON 접근 로그·배포 문서를 구현함 | 실제 비밀 주입, migration 적용, `/readyz` 확인 후 배포 | 단위 테스트 22건 통과; 토큰 누락 401·타 사용자 403·세션 소유자 확인·운영 환경 인증 강제·요청 ID 검증 |
| T7 — 공용 DB 스키마 격리·테이블 정의 | done | `en_coach` 전용 스키마, legacy public 이전 migration, 연결별 search path 고정, 전체 테이블 정의서를 구현함 | 공용 DB에서 migration을 순서대로 적용 | 단위 테스트 25건 통과; search path 고정·9개 테이블 완전성 readiness 검증 |
| T8 — OhMyEnglish 공용 DB 연동 | done | `ec_` 접두어 9개 테이블, public fallback 제거, 자체 migration 추적표·runner를 적용하고 실제 공용 DB에 migration 실행 | API 프로세스에 공용 DB 환경 변수를 주입해 기동 | 단위 테스트 27건, 실제 `ohmyenglish` DB에서 migration 2건·`en_coach.ec_*` 9개·`schema_migrations`·public `ec_*` 0건·접속 검증 통과 |
| T9 — 로컬 폐쇄 MVP 설정 | done | Git 제외 `.env` 자동 로딩, 단일 사용자 bootstrap, static Bearer 검증 스크립트를 구현하고 실제 사용자 프로필을 등록함 | Backend 프로세스를 기동해 HTTP 운영 점검 | 단위 테스트 28건, 실제 DB readiness·인증된 learning-context 조회 검증 통과 |
| T10 — NSK 방식 E2E runner 적용 | done | NSK 문서의 runner·직접 산출물 검증 원칙을 En-Coach 결정론적 E2E runner로 변환하고 Orca terminal에서 실행함 | 성능 SLA를 합의해 부하·지연 측정 추가 | 단위 테스트 31건 통과; `en_coach_harness_test`에서 migration·4턴 API 저장·Worker 분석·context/plan 검증·cleanup 확인 |
| T11 — LLM 분석·성능 SLA 구현 | done | LLM 분석 run·finding 데이터 계약, Asia/Seoul 00:10 일일 queue, 수동 증분/누적 분석 API, 누적 결과 별도 반영 API, 일일 비용 보호와 격리 성능 smoke test를 구현함 | 운영 DB에 `003` migration 적용 후 LLM 환경 변수·모델별 가격을 비밀 관리 환경에 주입하고 실제 HTTP를 점검 | 단위 테스트 40건, 격리 DB E2E 통과, 100건 순차 p95 14.38ms·동시성 10 p95 70.93ms·Worker 2.392초 |

## 2026-08-30 운영 결정

1. 성능 SLA를 확정했다: 저장 API p95 500ms 이하, 세션 완료 후 오류 분석·학습
   계획 생성 30초 이내.
2. 초기 사용자는 1명이며, 성능 smoke test는 저장 요청 100건·동시성 10을
   기준으로 한다.
3. 인증은 `zshrc` 환경에 있는 Bearer API Key를 유지한다. API 키 값은 코드·문서·
   로그에 기록하지 않으며, 별도 인증 방식은 현재 범위에서 고려하지 않는다.
4. 결정론적 오류 분석을 유지하면서 LLM 기반 분석을 추가한다. 기본 주기는 하루
   1회(Asia/Seoul 00:10)이고, 사용자 요청 시 즉시 수동 분석할 수 있어야 한다.
   당일 발화와 최대 1개월의 미분석 발화를 누적해 분석하며, 일일 LLM 비용 한도는
   USD 100이다. 텍스트 리포트를 먼저 제공한다. 일반 분석 결과는 즉시 오류
   패턴·복습 과제에 반영하고, 추가 누적 분석 결과는 명시적인 반영 요청이 있을
   때만 반영한다.

## 현재 재개 지점

MVP T0–T11 구현과 격리 환경 검증이 모두 완료됐다.

후속 작업은 운영 DB에 `003_llm_analysis.sql`을 적용하고, LLM 비밀·승인 모델·
모델별 현재 가격을 환경에 주입한 뒤 Backend 프로세스의
`/healthz`·`/readyz`·`/version` 및 수동 분석 HTTP 경로를 점검하는 것이다.
공용 DB에는 반드시 `en_coach.ec_*` 테이블과 `search_path = en_coach`를 사용한다.

## T0 결정 기록

1. 세션은 `learning_reason`과 `content_source`를 분리하고, 기존
   `learning_source`는 제거한다.
2. 세션 활동은 `activity_type` 하나로 통일하고, 기존 `mode`는 제거한다.
3. `analysis_jobs`는 오류 분석에 `utterance_id`, 세션 계획에 `session_id`를
   사용하며 job 유형별 대상 제약과 부분 유니크 인덱스를 둔다.
4. 활성 `learning_plans`는 `(user_id, plan_type, scheduled_for)`마다 하나만
   허용하는 부분 유니크 인덱스로 보호한다.
5. MVP는 텍스트·기록과 PostgreSQL job queue를 우선하며, 음성·SQS는 같은 데이터
   계약을 재사용하는 후속 단계다.

`db/migrations/001_initial_schema.sql`에 위 계약을 `en_coach.ec_*` 전용 테이블로
구현했다. 전체 테이블 정의는 `docs/database/en-coach-table-definition.md`에 있다.

## Blocker

외부 blocker는 없다. 다만 실제 LLM 호출을 활성화하려면 승인된 공급자 키·모델과
해당 모델의 입력/출력 토큰 가격을 비밀 관리 환경에 설정해야 한다. 키 값은
코드·문서·로그에 기록하지 않는다.
