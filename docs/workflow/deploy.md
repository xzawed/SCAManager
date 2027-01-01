## 배포 (Railway)

`.github/workflows/` 에 배포 워크플로는 없다. main 푸시 → 체크가 끝나면(Wait for CI) Railway 가 루트 `Dockerfile` 을 감지해 빌드한다(대시보드 빌더 값과 무관). 실패 체크 스위트가 하나라도 있으면(Dependabot 작업 포함) `SKIPPED` 다. 배포 설정의 정본은 **Railway 대시보드**이고 아래 값은 그 사본이다 — 대시보드를 바꾸면 같은 PR 에서 고친다. 읽기: `py -3 scripts/railway_config.py`(변수 값 없이 설정만).

한 배포의 순서:

1. **빌드** — `Dockerfile`: apt·핀 분석기 + Node 24 → 앱 venv · semgrep 자기 venv(CLI 만 PATH 링크) → `npm ci` + `npm run build`(`package.json::"build":`). `PROVISIONED_ANALYZERS` 부재면 빌드 실패(이전 배포 유지). 핀과 그 sha256 은 `ci.yml` 조달 step 과 같은 커밋에서 바꾼다(`tests/unit/scripts/test_ci_provisions_the_contract.py` 가 대조).
2. **pre-deploy** — `alembic upgrade head`. 실패하면 배포가 중단된다.
3. **기동** — Start Command 는 **비운다** → 이미지 `CMD`(`/bin/sh -c "exec uvicorn … --port ${PORT:-8000} --proxy-headers"`)가 돈다 = 테스트가 보는 명령. 값을 넣으면 exec 형이라 셸로 감싸야 `$PORT` 가 확장된다. import 시점에 `src/config.py::settings = build_settings()` 가 돌아 설정 검증 실패면 기동이 막힌다.
4. **lifespan** — `_validate_startup_config()` → `alembic upgrade head` 재실행([db.md](db.md) §적용) → 스케줄러·루프 지연 프로브 기동(`src/main.py::async def lifespan`). 루프가 막히면 30초 창마다 `event loop lag` WARNING 한 줄.
5. **헬스체크** — `GET /health` 60초. 재시작 On Failure 최대 10회(플랫폼 기본값이라 읽기에 안 나온다).
6. **교체** — 앞 컨테이너는 SIGTERM 뒤 진행 중인 분석이 끝나기를 기다린다. Draining time **120초** — 서비스 변수 `RAILWAY_DEPLOYMENT_DRAINING_SECONDS`(설정 읽기에는 안 나온다). 실측 분석 한 건의 처음부터 끝(파일 수집 → 정적 deadline `src/worker/pipeline.py::PIPELINE_ANALYSIS_TIMEOUT =` ‖ Claude 호출 `src/analyzer/io/ai_review.py::_CALL_TIMEOUT_SECONDS =`)이 들어가는 길이다 — Claude 를 다시 부르는 분석(합계 `src/analyzer/io/ai_review.py::_REVIEW_TOTAL_SECONDS =`)은 넘을 수 있다. 비우면 기본값(문서 0초 · 실측 ≈10초)이라 분석이 끊긴다. 그동안 앞 컨테이너의 스케줄러도 돈다.

- replica 는 `us-east4-eqdc4a` 1개 — 인앱 스케줄러(`src/scheduler.py::JOBS = (`)가 단일 인스턴스 전제라 2 이상이면 주간 리포트가 중복 발송된다. 올리려면 먼저 분산 잠금을 넣는다.
- `railway.toml`·`railway.json` 을 다시 만들지 않는다 — 설정 주인이 둘이 된다. 가드 `tests/unit/scripts/test_no_railway_config_as_code.py`.
- 주기 작업은 `src/scheduler.py` 에 등록하고, 세션은 `session_off_loop` · 동기 DB 는 `src/shared/off_loop.py::def run_blocking` 으로 루프 밖에서 돌린다(`tests/unit/test_scheduler_off_loop.py` 가 job 마다 잰다).

## 환경변수 추가

1. `src/config.py::class Settings(` 에 필드 선언. 기본값 없는 필드는 필수가 된다(현재 필수 3종 = `database_url` · `telegram_bot_token` · `telegram_chat_id`. `session_secret` 도 기본값 `""` 이 검증에서 막혀 사실상 필수 — 32자 이상).
2. 제약이 있으면 `Field(ge=...)` 나 `field_validator` 를 같은 자리에 넣는다 — 잘못된 값은 기동 차단이 기본이다.
3. `docs/reference/env-vars.md` 표에 `` |`ENV_NAME`|기본값|무엇을 바꾸는가| `` 행 추가. `scripts/check_env_vars_sync.py` 가 Settings 필드와 대조해 미등재면 CI red.
4. `.env.example` 에 안전한 기본값으로 추가한다(위험 기본값 출하 금지 — `tests/unit/test_config.py::def test_env_example_does_not_ship_keyless_api_auth`).
5. 운영은 Railway Variables 탭에 설정한다. 값을 비워 두지 않는다 — pydantic 은 빈 문자열을 "설정된 값"으로 보고 기본값을 덮는다.

기능 kill-switch 는 Settings 가 아니라 `os.environ` 의 `<FEATURE>_DISABLED`(`src/shared/feature_kill_switch.py::f"{feature}_DISABLED"`) 를 읽으며 3~4번 가드 범위 밖이다 — 등재는 손으로 한다.

## 운영 판정

`src/config.py::def is_production` = `ENVIRONMENT=production` 이거나 `APP_BASE_URL` 이 `https` 로 시작. 켜지면 `/docs`·`/redoc` 비노출 + HSTS + 스케줄러 기동이 함께 걸린다. `SESSION_SECRET` 은 이 판정과 무관하게 필수다(없거나 32자 미만이면 기동 실패).

## 의존성

`requirements.txt` 는 직접 의존성 전부 `==` 정확 핀. semgrep 만 `requirements-semgrep.txt` — 그 정확 전이 핀이 앱 해석 · 감사를 묶지 않게 자기 venv 에 둔다. 그 감사는 이 파일을 바꾼 PR 만 막고 나머지는 경고 — 새 권고는 주간 점검이 이슈로 알린다(예외 · 근거 = `scripts/semgrep_audit.py`). 같은 점검(`scripts/weekly_watch.py`)이 앱 전이 의존 감사 · npm 권고 · 엔진 판 · 보류 해제 조건 · 사흘 넘은 Dependabot PR 을 이슈 하나에 모은다 — 초록인 Dependabot PR 은 변경 기록을 읽고 머지를 묻는다, red 면 까닭과 해제 조건을 #1733 에 적는다. analyzer 바이너리를 추가하면 `tests/unit/scripts/test_analyzer_provenance.py` `_PROVENANCE` 에 (바이너리, 조달모드, 사유) 를 등재해야 CI 가 통과한다. 의존성 파일을 더하거나 옮기면 새 PC 설치 절차(`Makefile` 의 `install` · README · CONTRIBUTING · [secret-prevention.md](../runbooks/secret-prevention.md))도 같은 PR 에서 맞춘다.

## 머지 뒤 배포 확인

1. 주 체크아웃(railway 가 링크된 폴더)에서 `py -3 scripts/verify_deploy.py <머지 커밋 40자리>` — 상태와 로그(기동 줄 · 앱 오류 · 5xx · 처음 보는 꼴)를 함께 잰다. 기다릴 땐 `--watch`, 1 · 2 면 출력이 가리키는 곳을 아래 2 · 3 으로 본다. «배포 확인» 은 0 일 때만 보고한다 — 그 마지막 줄을 옮긴다. 마지막 줄이 «기동만 확인» 이면 그대로 보고한다 — 끝까지는 다음 배포를 확인할 때 «앞 배포» 줄이 재고, 거기 문제가 있으면 함께 보고한다. 연달아 머지했으면 마지막 머지를 잰다(CI 가 끝난 순서로 뜨므로 앞 커밋이 늦게 뜨는 것까지 본다).
2. 상태를 직접 볼 때 = `railway deployment list --json` 의 머지 커밋(`meta.commitHash`) 배포(`WAITING` = CI 대기 · `SKIPPED` = `meta.skippedReason`). `SKIPPED` · `FAILED` 는 main CI 가 다시 초록이 돼도 저절로 배포되지 않는다 —
   `py -3 scripts/railway_redeploy.py`(에이전트가 혼자 쓰는 유일한 배포 경로 · 조건은 스크립트가 잰다 · 크래시는 `--restart`).
3. 로그를 직접 볼 때 = `railway logs <전체 배포 id> --deployment --lines 4000 --json`(짧은 id 는 «not found» 한 줄 — 거짓 0). 비밀값 꼴부터 세고 그 줄은 열지 않는다. 이상이 있으면 아래로.

## 배포 실패 시

1. 상태 · 로그는 위 «머지 뒤 배포 확인» 1 · 2 로 본다. 빌드 실패면 로그 앞뒤 30줄로 원인을 특정한다 — 추측 수정 금지. 로컬 재현 `docker build -t scam-local .`.
2. 서비스를 먼저 되돌린다 — Railway 에서 **이전 배포 재배포**. 지금 DB 의 alembic 리비전을 아는 배포만(모르는 코드의
   `alembic upgrade head` 는 `Can't locate revision` 으로 실패한다), 운영 DB 를 옮긴 뒤의 배포만 고른다(Rollback 은 그 배포 당시 변수까지 되돌린다). 그다음 원인을 고친다.
3. 마이그레이션 단계 실패면 [db.md](db.md) §롤백.
4. 데이터가 사라졌으면 [railway.md](../runbooks/railway.md) «DB 백업·복구».
