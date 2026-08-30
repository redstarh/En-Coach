# En-Coach

개인 영어 학습 기록, 반복 오류 분석, 복습 과제, 다음 학습 계획을 제공하는
`en-coach` MVP 프로젝트다.

## 작업 기준

- 모든 문서 참조는 이 프로젝트 루트 기준의 상대경로를 사용한다.
- 현재 작업 상태는 `docs/planning/mvp-task-status.md`가 정본이다.
- 세션을 넘길 때는 `handoff/HANDOFF.md`를 먼저 읽는다.
- 코딩 전에는 Task Status의 현재 Task와 blocker를 확인한다.

## 폴더 구조

```text
.
├── app/
│   └── backend/
│       └── app/             # FastAPI 애플리케이션 코드
├── db/
│   └── migrations/          # PostgreSQL migration
├── docs/
│   ├── api/                 # API 계약
│   ├── architecture/        # 기술·서비스 설계
│   ├── database/            # 데이터 모델
│   └── planning/            # Task plan과 진행 상태
├── handoff/                 # 세션 재개 정보
├── infra/                   # 이후 배포 구성
├── scripts/                 # 개발 보조 스크립트
└── tests/                   # 단위·통합 테스트
```

## 현재 문서

- `docs/database/mvp-database-design.md`
- `docs/database/en-coach-table-definition.md`
- `docs/planning/mvp-task-plan.md`
- `docs/planning/mvp-task-status.md`
- `docs/operations/deployment.md`
- `docs/operations/test-scenarios.html`
- `handoff/HANDOFF.md`

## 공용 DB migration

OhMyEnglish 공용 DB에서는 Backend 디렉터리에서
`python scripts/apply_migrations.py`를 실행한다. 적용 이력은
`en_coach.schema_migrations`에만 기록하며, En-Coach 테이블은 모두
`en_coach.ec_*` 이름을 사용한다.
