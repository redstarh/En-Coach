# Backend 배포 운영 기준

## 필수 환경 변수

운영 환경에서는 다음 변수를 비밀 관리 도구에서 주입한다. `.env` 파일이나
저장소에 실제 토큰·DB 비밀번호를 기록하지 않는다.

```dotenv
ENVIRONMENT=production
APP_VERSION=0.1.0
DATABASE_URL=postgresql://en_coach:<password>@localhost:5433/ohmyenglish?options=-csearch_path%3Den_coach
AUTH_MODE=static_bearer
AUTH_TOKEN=<long-random-secret>
AUTH_USER_ID=<the-single-MVP-user-uuid>

# LLM 분석을 실제 활성화할 때만 설정한다. 실제 키·가격은 비밀 관리 도구에서 주입한다.
LLM_ENABLED=true
LLM_API_KEY=<provider-key>
LLM_MODEL=<approved-model>
LLM_BASE_URL=https://api.openai.com/v1
LLM_DAILY_BUDGET_USD=100
LLM_INPUT_COST_PER_MILLION_USD=<current-approved-model-input-price>
LLM_OUTPUT_COST_PER_MILLION_USD=<current-approved-model-output-price>
LLM_MAX_OUTPUT_TOKENS=2000
```

`ENVIRONMENT=production`에서 `AUTH_MODE=disabled`로 시작하면 애플리케이션은
요청을 받기 전에 종료한다. 개발 환경에서는 `AUTH_MODE=disabled`를 쓸 수 있지만,
외부에 노출되는 환경에서는 사용하지 않는다.

현재 `static_bearer`는 단일 사용자 MVP를 위한 인증 경계다. 보호된 API에는
`Authorization: Bearer <AUTH_TOKEN>`이 필요하며, 요청의 `user_id` 및 세션·계획
항목 소유자가 `AUTH_USER_ID`와 일치해야 한다. 다중 사용자 서비스로 확장할 때는
OIDC 등 인증 공급자로 토큰 검증을 교체하되, 이 소유자 검증 경계는 유지한다.

## 로컬 폐쇄 MVP 설정

로컬 개발에서는 `app/backend/.env`를 사용한다. 이 파일은 Git 추적에서 제외되며,
실행 환경 변수가 같은 키를 제공하면 실행 환경 값이 우선한다.

```bash
python scripts/bootstrap_local_user.py
python scripts/verify_local_mvp.py
```

첫 명령은 `.env`의 `AUTH_USER_ID`와 사용자 프로필 설정을
`en_coach.ec_users`에 idempotent하게 등록한다. 두 번째 명령은 DB readiness와
Bearer 인증된 학습 문맥 조회를 함께 검증한다. 현재 범위에서는 static Bearer를
유지하며, 토큰 값은 `zshrc` 또는 비밀 관리 환경에서만 주입한다.

## LLM 분석 운영

LLM 분석은 `LLM_ENABLED=true`일 때만 Worker가 실행한다. 매일 Asia/Seoul 00:10에
사용자별 증분 분석 run을 하나 생성하며, 당일 발화와 최대 1개월 내 미분석 발화를
대상으로 한다. 일일 누적 비용이 `LLM_DAILY_BUDGET_USD`에 도달하면 새 호출을
`budget_exceeded`로 종료한다. 호출 전에는 UTF-8 입력 길이와
`LLM_MAX_OUTPUT_TOKENS`를 이용한 보수적 최대 비용을 예약해, 일일 USD 100을
넘길 수 있는 요청을 외부 공급자에 보내지 않는다.

수동 분석 API는 `POST /v1/llm-analyses`다. `analysis_mode=incremental`은 결과를
오류 패턴·복습 과제에 즉시 반영하고, `analysis_mode=cumulative`은 텍스트 리포트만
저장한다. 누적 run은 `POST /v1/llm-analyses/{run_id}/apply`를 명시적으로 호출할
때만 학습 데이터에 반영한다. `GET /v1/llm-analyses/{run_id}`로 상태와 텍스트
리포트를 조회한다.

## E2E runner 테스트

`scripts/run_e2e_harness.py`는 연속 사용자 질문, 발화 저장, Worker 오류 분석,
복습 과제, 다음 학습 계획을 한 번에 검증한다. 운영 공유 DB에는 절대 실행하지
않는다.

```bash
export EN_COACH_TEST_DATABASE_URL='postgresql://en_coach:<password>@localhost:5433/en_coach_harness_test'
python scripts/run_e2e_harness.py
```

URL의 DB 이름은 반드시 `_test` 또는 `_smoke`로 끝나야 한다. 그렇지 않으면 runner가
실행을 거부한다. 상세 시나리오와 NSK runner-harness 적용 판단은
`docs/operations/test-scenarios.html`을 참고한다.

## 기동 전 확인

1. Backend 디렉터리에서 `python scripts/apply_migrations.py`를 실행한다. 적용
   이력은 `en_coach.schema_migrations`에 기록된다. 새 설치의 `001`은 핵심 9개
   테이블을 생성하고, `003`은 LLM 분석 run·대상 발화·finding 3개 테이블을
   추가한다. `002`는 공유 DB에서 public 테이블을 이동하지 않는 안전한 no-op이다.
2. Backend 디렉터리에서 `python scripts/verify_db_connection.py`로
   `DATABASE_URL` 연결을 확인한다.
3. 프로세스의 `/healthz`가 200이고, 실제 DB 연결을 포함하는 `/readyz`가 200인지
   확인한다.
4. 배포에 사용한 빌드 버전을 `APP_VERSION`에 넣고 `/version` 응답을 확인한다.

## 관찰성

모든 HTTP 응답에는 `X-Request-ID`가 포함된다. 유효한 요청 ID를 보내면 그 값을
그대로 반환하며, 없거나 형식이 맞지 않으면 서버가 생성한다. 접근 로그는 JSON 한
줄로 다음 값만 남긴다.

- `event`, `timestamp`, `request_id`
- HTTP `method`, 경로(`path`), `status_code`, `duration_ms`

학습 발화, Bearer 토큰, 쿼리 문자열, 사용자 ID는 접근 로그에 넣지 않는다.

## 공용 DB 권한

migration 실행 계정에는 `CREATE SCHEMA` 권한과 `en_coach` 스키마 내 객체 생성
권한이 필요하다. 실행 계정과 앱 계정을 분리한다면 앱 계정에는 최소한
`USAGE ON SCHEMA en_coach` 및 `ec_*` 12개 테이블에 대한 필요한 `SELECT`, `INSERT`,
`UPDATE`, `DELETE` 권한을 부여한다. `public` 스키마의 타 앱 테이블에는 권한을
부여하지 않는다.
