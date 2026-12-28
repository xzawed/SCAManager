"""E2E 테스트용 fixture — uvicorn(스레드) + Playwright.

tests/ conftest.py와 분리되어 asyncio_mode=auto 없이 실행됨.
"""
import asyncio
import contextlib
import hashlib
import hmac
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

import pytest
import requests

# 로컬에서 샤드를 나란히 돌릴 때만 바꾼다(`E2E_PORT=8002 … --e2e-shard=2/3`) — 포트가 같으면 남의 서버를 잰다
# Override only to run shards side by side locally; sharing a port would measure the other session's app.
E2E_PORT = int(os.environ.get("E2E_PORT") or 8001)
# 서버 기동 대기 상한(초) — 초과 시 **실패**(skip 아님, R58)
# Server startup budget; exceeding it fails the suite rather than skipping it.
_STARTUP_TIMEOUT = 30
BASE_URL = f"http://localhost:{E2E_PORT}"

# E2E 테스트용 고정 사용자 ID
# Fixed user ID for E2E tests.
_E2E_USER_ID = 1


def _get_alembic_head() -> str:
    """alembic/versions/ 디렉토리에서 head revision 자동 추출.

    모든 revision 중 down_revision 으로 참조되지 않는 것이 head. 선형 DAG 가정.
    분기 상태(head 가 여러 개)면 즉시 실패해 DAG 오류를 조기 포착한다.
    """
    versions_dir = os.path.join(
        os.path.dirname(__file__), "..", "alembic", "versions"
    )
    revisions: set[str] = set()
    down_revisions: set[str] = set()
    rev_re = re.compile(r"^revision\s*(?::\s*str)?\s*=\s*['\"]([^'\"]+)['\"]", re.MULTILINE)
    down_re = re.compile(r"^down_revision\s*(?::[^=]*)?=\s*['\"]([^'\"]+)['\"]", re.MULTILINE)
    for fname in os.listdir(versions_dir):
        if not fname.endswith(".py") or fname.startswith("_"):
            continue
        with open(os.path.join(versions_dir, fname), encoding="utf-8") as f:
            text = f.read()
        m = rev_re.search(text)
        if m:
            revisions.add(m.group(1))
        m = down_re.search(text)
        if m:
            down_revisions.add(m.group(1))
    heads = revisions - down_revisions
    if len(heads) != 1:
        raise RuntimeError(
            f"Expected single alembic head, got {sorted(heads)}. Check migration DAG."
        )
    return heads.pop()


# Alembic head revision — E2E DB 스탬핑용 (DAG 파싱 자동 추출 → 신규 마이그레이션 자동 반영)
_ALEMBIC_HEAD = _get_alembic_head()


# ── E2E DB 스키마 직접 생성 (Alembic SQLite 호환 문제 우회) ──────────────


def _setup_e2e_db(db_path: str) -> None:
    """SQLite E2E DB에 ORM 스키마를 직접 생성하고 alembic_version을 head로 스탬핑한다.

    Alembic 0009/0010 마이그레이션이 SQLite에서 NotImplementedError를 발생시키므로
    Base.metadata.create_all()로 스키마를 생성한 뒤 버전만 수동 삽입한다.
    """
    import importlib
    import pkgutil

    from sqlalchemy import create_engine, text
    from src.database import Base
    import src.models as _models_pkg

    # 모든 ORM 모델을 자동 import — Base.metadata.tables 에 등록되어야 create_all 이 모든 테이블 생성
    # Auto-import every ORM model so Base.metadata.tables is fully populated before create_all
    # (Phase 1 PR — overview 페이지가 analysis_feedback_repo 사용, 신규 모델 추가 시 누락 방지)
    for _, _name, _ in pkgutil.iter_modules(_models_pkg.__path__):
        importlib.import_module(f"src.models.{_name}")

    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    with engine.connect() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(text("DELETE FROM alembic_version"))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"), {"v": _ALEMBIC_HEAD})
        conn.commit()
    engine.dispose()


# ── 서버 시작/종료 ──────────────────────────────────────────────────────
# ── Server start/stop ──────────────────────────────────────────────────────


def _start_uvicorn(db_path: str) -> tuple:
    """uvicorn Server를 별도 스레드(새 event loop)로 실행하고 (server, thread)를 반환한다."""
    import uvicorn

    # E2E용 환경변수 세팅 (import 전에 설정 — setdefault 대신 강제 덮어쓰기)
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    os.environ["GITHUB_WEBHOOK_SECRET"] = "e2e-test-secret"
    os.environ["GITHUB_TOKEN"] = "e2e-test-token"
    os.environ["TELEGRAM_BOT_TOKEN"] = "1234567890:AAe2etest"
    os.environ["TELEGRAM_CHAT_ID"] = "-100000000"
    os.environ["API_KEY"] = "e2e-api-key"
    os.environ["GITHUB_CLIENT_ID"] = "e2e-github-client-id"
    os.environ["GITHUB_CLIENT_SECRET"] = "e2e-github-client-secret"
    os.environ["SESSION_SECRET"] = "e2e-session-secret-32chars-long!!"
    # 🔴 `/admin/*` 3화면은 `require_admin` 이 `SAAS_ADMIN_EMAILS` 를 보고 막는다.
    #    의존성을 override 하지 «않고» 설정으로 연다 — 실제 인가 경로를 그대로 탄다.
    #    이걸 안 하면 admin 화면은 e2e 로 도달 불가라 영영 검증되지 않는다.
    #    Opens /admin/* through the real authorization path instead of stubbing it.
    os.environ["SAAS_ADMIN_EMAILS"] = "e2e@test.com"
    # 🔴 **개발 PC 의 `.env` 가 e2e 로 새어 들어온다.** `build_settings()` 는 `.env` 를 읽고,
    #    위 목록에 없는 자격증명은 그대로 살아 있다 — 실측(2026-09-12): 이 PC 의 `.env` 에
    #    **진짜 `ANTHROPIC_API_KEY`** 가 있어 `?mode=insight`·`/repos/<repo>/insights` 가
    #    로컬 e2e 에서 **실제 API 를 호출**하고 있었다(CI 는 `.env` 가 없어 조용했다).
    #    자격증명은 «전부» CI 와 같은 값(기본값 `""`)으로 못박는다 — 목록을 손으로 지키지
    #    않도록 `tests/unit/scripts/test_e2e_harness_neutralises_credentials.py` 가
    #    `Settings` 에서 파생해 강제한다.
    # A developer .env leaks into e2e: pin every credential to its CI-equivalent value.
    #    자격증명만이 아니다 — 연결 대상(DB 보조 URL·SMTP·검증자 base URL)과 운영 모드 스위치
    #    (`APP_BASE_URL`·`ENVIRONMENT` — `is_production`)도 CI 기본값 `""` 로 못박는다.
    #    Pin routing targets and the production-mode switches too, not only credentials.
    for _cred in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "TELEGRAM_WEBHOOK_SECRET",
                  "INTERNAL_CRON_API_KEY", "TOKEN_ENCRYPTION_KEY", "N8N_WEBHOOK_SECRET",
                  "SMTP_HOST", "SMTP_USER", "SMTP_PASS", "VERIFIER_BASE_URL",
                  "DATABASE_URL_FALLBACK", "DATABASE_URL_WORKER", "MIGRATION_DATABASE_URL",
                  "APP_BASE_URL", "ENVIRONMENT"):
        os.environ[_cred] = ""
    # 🔴 벨트+멜빵 — 키가 어떤 경로로든 살아나도 호출이 **기계 밖으로 나가지 않는다**.
    #    `anthropic` SDK 는 `base_url` 미지정 시 이 env 를 읽는다(1.3.0 실측, Grok `01a095b6`).
    os.environ["ANTHROPIC_BASE_URL"] = "http://127.0.0.1:1"

    # pydantic-settings 캐시 무효화
    for mod_name in list(sys.modules.keys()):
        if mod_name.startswith("src."):
            del sys.modules[mod_name]

    from src.main import app  # noqa: PLC0415
    from src.auth.session import require_login, get_current_user, CurrentUser  # noqa: PLC0415
    # 🔴 lifespan 의 GitHub warm-up(`/zen`)이 실행마다 실제 api.github.com 을 부르지 않게 돌린다 —
    #    lifespan 이 호출 시점에 이 모듈 전역을 읽으므로 import 뒤 대입이 먹는다. 모듈은 `sys.modules`
    #    에서 꺼낸다 — `import src.main as …` 를 더하면 CodeQL py/import-and-import-from(note)이다.
    # Keep the lifespan's GitHub warm-up ping on loopback; it reads this module global at call time.
    sys.modules["src.main"].GITHUB_API = "http://127.0.0.1:1"

    # E2E용 테스트 사용자 — require_login + get_current_user 의존성 우회
    # require_login: 인증 필수 라우트 / get_current_user: overview 등 공개 라우트의 optional 인증
    # Override both: require_login (mandatory auth) + get_current_user (optional auth, public routes)
    # This ensures current_user is set in ALL templates including overview, so nav links render.
    _e2e_user = CurrentUser(
        id=_E2E_USER_ID,
        github_login="e2e-tester",
        email="e2e@test.com",
        display_name="E2E Test User",
        plaintext_token="gho_e2e_test_token",
    )
    app.dependency_overrides[require_login] = lambda: _e2e_user
    app.dependency_overrides[get_current_user] = lambda: _e2e_user

    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=E2E_PORT,
        log_level="error",
    )
    server = uvicorn.Server(config)

    def run_in_new_loop():
        """스레드 내에서 새 event loop를 생성해 uvicorn을 실행한다."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(server.serve())
        finally:
            loop.close()

    thread = threading.Thread(target=run_in_new_loop, daemon=True)
    thread.start()
    return server, thread


@pytest.fixture(scope="session")
def live_server(tmp_path_factory):
    """SQLite + 더미 시크릿으로 uvicorn 서버를 세션 동안 실행한다."""
    db_file = tmp_path_factory.mktemp("e2e_db") / "test_e2e.db"
    db_path = str(db_file)

    # Alembic SQLite 호환 문제 우회 — 스키마 직접 생성 후 버전 스탬핑
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    os.environ["GITHUB_WEBHOOK_SECRET"] = "e2e-test-secret"
    os.environ["GITHUB_TOKEN"] = "e2e-test-token"
    os.environ["TELEGRAM_BOT_TOKEN"] = "1234567890:AAe2etest"
    os.environ["TELEGRAM_CHAT_ID"] = "-100000000"
    os.environ["API_KEY"] = "e2e-api-key"
    os.environ["GITHUB_CLIENT_ID"] = "e2e-github-client-id"
    os.environ["GITHUB_CLIENT_SECRET"] = "e2e-github-client-secret"
    os.environ["SESSION_SECRET"] = "e2e-session-secret-32chars-long!!"
    # 🔴 `/admin/*` 3화면은 `require_admin` 이 `SAAS_ADMIN_EMAILS` 를 보고 막는다.
    #    의존성을 override 하지 «않고» 설정으로 연다 — 실제 인가 경로를 그대로 탄다.
    #    이걸 안 하면 admin 화면은 e2e 로 도달 불가라 영영 검증되지 않는다.
    #    Opens /admin/* through the real authorization path instead of stubbing it.
    os.environ["SAAS_ADMIN_EMAILS"] = "e2e@test.com"
    _setup_e2e_db(db_path)

    server, thread = _start_uvicorn(db_path)

    # 서버가 200을 반환할 때까지 대기 (최대 30초)
    # Wait until the server returns 200 (up to 30 seconds).
    # 🔴 «누가» 200 을 주는지 확인한다. 포트가 고정(E2E_PORT)이라 **다른 e2e 세션이
    #    이미 그 포트를 쥐고 있으면** 우리 uvicorn 은 bind 에 실패해 스레드가 죽는데,
    #    `/health` 는 **그쪽 서버**가 200 을 준다. 그러면 우리 DB·픽스처는 아무도 안
    #    열어본 채로, 남의 프로세스 앱을 재게 된다.
    #    실측(2026-09-14): 그 상태에서 시험은 **엉뚱한 red** 를 냈고 — 이 하네스는 대부분
    #    in-process 패치(설정·의존성 override)에 기대므로 충돌하면 대개 red 다 — 원인을
    #    찾는 데 네 번의 실행이 들었다. 「조용한 초록」은 재현하지 못했지만, in-process
    #    상태에 기대지 않는 시험은 남의 앱을 상대로 통과할 수 있다.
    #    `uvicorn.Server.started` 는 **우리가** 바인드에 성공했을 때만 True 다.
    ready = False
    # 🔴 마지막 실패 이유를 남긴다 — 없으면 "응답하지 않았다" 만 알고 **왜인지는 모른다**
    # (연결 거부인지 500 인지 타임아웃인지). R58 이 skip 을 실패로 바꾼 목적은 실패를
    # **읽을 수 있게** 하는 것이므로, 이유를 버리면 절반만 이행한 것이다.
    # Keep the last failure so the error can say *why* the server never came up.
    last_error: str = "(시도 기록 없음)"
    for _ in range(60):
        if not thread.is_alive() and not server.started:
            raise RuntimeError(
                f"e2e 서버 스레드가 떴다가 죽었다 — {BASE_URL} 포트를 이미 다른 "
                "프로세스가 쥐고 있는지 볼 것(다른 e2e 세션이 동시에 돌고 있으면 그 "
                "서버가 /health 에 200 을 주고, 우리는 **그쪽** 앱을 재게 된다)")
        try:
            r = requests.get(f"{BASE_URL}/health", timeout=1)
            if r.status_code == 200:
                if not server.started:
                    raise RuntimeError(
                        f"{BASE_URL} 이 200 을 주는데 **우리 서버가 아니다** "
                        "(`Server.started` 가 False). 다른 e2e 세션이 같은 포트를 쥐고 "
                        "있다 — 그대로 두면 그쪽 DB·픽스처를 재게 된다. "
                        "먼저 돌던 세션이 끝난 뒤 다시 실행할 것.")
                ready = True
                break
            last_error = f"HTTP {r.status_code}"
        except requests.RequestException as exc:
            # 아직 안 떴을 뿐이다 — 폴링 중 예외는 정상이라 재시도한다.
            # Not up yet; polling exceptions are expected, so retry.
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(0.5)

    if not ready:
        server.should_exit = True
        thread.join(timeout=5)
        # 🔴 **skip 이 아니라 실패다** (2026-08-06 회고 P1 · backlog R58).
        # `pytest.skip` 은 성공으로 집계돼 **121건 전건 skip 후 job exit 0** 이 된다 —
        # 앱이 부팅조차 못 해도 CI 가 초록이고 배지도 초록이다(뮤테이션 실측).
        # 검사 범위가 0 이 된 상태 위의 초록은 fail-open 이며, 이 리포는 같은 창에서
        # lint-js·의존성 핀·이력 절 3 표면에 이미 '범위 비면 fail' 을 적용해 두고
        # **자기가 방금 초록으로 만든 e2e 에만** 적용하지 않았다.
        # A skip counts as success: the whole suite would pass with the app dead.
        raise RuntimeError(
            f"E2E 서버가 {_STARTUP_TIMEOUT}초 안에 {BASE_URL}/health 에 응답하지 않았다 "
            f"(마지막 시도: {last_error}) — "
            "스위트를 skip 하지 않고 실패시킨다(전건 skip 후 exit 0 = 공허한 초록)."
        )

    # E2E 테스트용 User를 DB에 직접 삽입
    _seed_user(db_path)

    yield BASE_URL

    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="session")
def base_url(live_server):
    return live_server


# ── Playwright browser/page fixture ───────────────────────────────────


@pytest.fixture(scope="session")
def browser_instance():
    """세션 동안 Chromium 브라우저 인스턴스를 공유한다."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture
def anonymous_page(page, live_server):  # noqa: F811
    """비로그인 방문자 시점 — `get_current_user` override 를 이 테스트 동안만 해제한다.

    🔴 왜 필요한가: 이 conftest 는 `get_current_user` 를 전역 override 해서 **모든 요청이
    로그인 상태**다. 그래서 `/` 는 항상 대시보드를 렌더하고 **랜딩(비로그인) 페이지는
    e2e 로 도달 불가**였다 — 미로그인 UI 는 원리적으로 미검증 영역이었다(R52 완전성 비평).
    `require_login` override 는 그대로 두므로 인증 필수 라우트는 영향받지 않는다.

    Temporarily drops the global `get_current_user` override so `/` renders the landing
    (unauthenticated) page. Without this the landing UI is unreachable from e2e.

    ⚠️ 앱 전역 상태를 건드리므로 **테스트 병렬 실행과 양립하지 않는다**(현재 스위트는 순차).
    """
    from src.auth.session import get_current_user  # noqa: PLC0415
    from src.main import app  # noqa: PLC0415

    saved = app.dependency_overrides.pop(get_current_user, None)
    try:
        yield page
    finally:
        if saved is not None:
            app.dependency_overrides[get_current_user] = saved


@pytest.fixture
def page(browser_instance, base_url):  # noqa: F811
    """테스트마다 새로운 브라우저 컨텍스트(격리된 localStorage)를 제공한다.
    JS 런타임 에러(uncaught exception)를 테스트 실패로 자동 전환한다 (hx-boost SyntaxError 감지용).
    Each test gets a fresh browser context. Uncaught JS exceptions fail the test automatically.
    """
    context = browser_instance.new_context(base_url=base_url)
    pg = context.new_page()
    js_errors: list[str] = []
    pg.on("pageerror", lambda err: js_errors.append(str(err)))
    yield pg
    context.close()
    if js_errors:
        pytest.fail(
            f"JS 런타임 에러 감지 ({len(js_errors)}건) — hx-boost script 재실행 오류 의심:\n"
            + "\n".join(js_errors)
        )


# ── 테스트 데이터 시드 ────────────────────────────────────────────────
# ── Test data seeding ────────────────────────────────────────────────────


def _build_sig(payload: str, secret: str) -> str:
    return "sha256=" + hmac.new(  # type: ignore[attr-defined]
        secret.encode(), payload.encode(), hashlib.sha256
    ).hexdigest()


def _seed_user(db_path: str) -> None:
    """E2E 테스트용 User를 DB에 직접 삽입한다."""
    from sqlalchemy import create_engine, text
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        conn.execute(text("""
            INSERT OR IGNORE INTO users
                (id, github_id, github_login, github_access_token, email, display_name, created_at)
            VALUES
                (:id, :gid, :login, :token, :email, :name, datetime('now'))
        """), {
            "id": _E2E_USER_ID,
            "gid": "e2e-test-user-12345",
            "login": "e2e-tester",
            "token": "gho_e2e_test_token",
            "email": "e2e@test.com",
            "name": "E2E Test User",
        })
        conn.commit()
    engine.dispose()


def _seed_repo(base_url: str, db_path: str) -> None:
    """Push Webhook을 시뮬레이션해 Repository를 DB에 등록하고, E2E 사용자에게 소유권을 부여한다."""
    payload = json.dumps({
        "ref": "refs/heads/main",
        "after": "abc1234567890abc1234567890abc1234567890ab",
        "repository": {"full_name": "owner/testrepo"},
        "head_commit": {
            "id": "abc1234567890abc1234567890abc1234567890ab",
            "message": "feat: e2e test seed commit",
        },
        "commits": [],
    })
    sig = _build_sig(payload, "e2e-test-secret")
    try:
        requests.post(
            f"{base_url}/webhooks/github",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": "push",
                "X-Hub-Signature-256": sig,
            },
            timeout=5,
        )
    except Exception:
        pass
    time.sleep(0.3)

    # Webhook으로 생성된 repo의 user_id를 E2E 테스트 사용자로 업데이트
    from sqlalchemy import create_engine, text
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        conn.execute(text(
            "UPDATE repositories SET user_id=:uid WHERE full_name=:fn"
        ), {"uid": _E2E_USER_ID, "fn": "owner/testrepo"})
        conn.commit()
    engine.dispose()


@pytest.fixture
def seeded_page(browser_instance, live_server, tmp_path_factory):
    """테스트 레포(owner/testrepo)가 DB에 등록된 상태의 page fixture.
    JS 런타임 에러(uncaught exception)를 테스트 실패로 자동 전환한다.
    Page fixture with owner/testrepo seeded in DB. Uncaught JS exceptions fail the test.
    """
    # db_path를 tmp_path_factory에서 재구성하는 대신, live_server fixture에서 전달받은 경로 활용
    # live_server가 세션 scope이므로 DB 경로를 세션 레벨에서 공유해야 함
    # 간단히: 같은 tmpdir 패턴으로 추정하는 대신, 환경변수에서 읽음
    # Simplified: read from the environment variable instead of guessing the tmpdir pattern.
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    _seed_repo(live_server, db_path)
    context = browser_instance.new_context(base_url=live_server)
    pg = context.new_page()
    js_errors: list[str] = []
    pg.on("pageerror", lambda err: js_errors.append(str(err)))
    yield pg
    context.close()
    if js_errors:
        pytest.fail(
            f"JS 런타임 에러 감지 ({len(js_errors)}건) — hx-boost script 재실행 오류 의심:\n"
            + "\n".join(js_errors)
        )


def _seed_analysis(db_path: str) -> int:
    """owner/testrepo Analysis 레코드를 DB에 삽입하고 ID를 반환한다.
    Insert an Analysis record for owner/testrepo and return its ID.
    """
    from sqlalchemy import create_engine, text
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT id FROM repositories WHERE full_name='owner/testrepo'"
        )).fetchone()
        if row is None:
            raise RuntimeError("_seed_repo must be called before _seed_analysis")
        repo_id = row[0]
        # 🔴 `score_unreliable` 을 판정 함수에서 낸다 (0046). 원시 SQL 은 ORM 을 거치지 않고
        #    컬럼 기본값이 **true(신뢰 불가·fail-closed)** 라, 빠뜨리면 이 행이 집계에서
        #    제외돼 대시보드·overview 가 빈 값을 그린다(실측: overview e2e 5건이 그렇게 깨졌다).
        from src.scorer.reliability import score_is_unreliable  # noqa: PLC0415

        # 🔴 «빈» 결과를 시드하면 화면의 절반이 관측에서 사라진다. 정적 이슈 목록
        #    (`#tabStatic`)과 이슈 등록 모달의 «트리거» 는 `result["issues"]` 가 있어야
        #    존재한다 — 도달성이 아니라 데이터 문제였다(#1639 W12).
        #    `src/ui/routes/detail.py::annotate_issue_keys` 가 이 두 키를 읽어
        #    `issue_key` 를 얹고, 템플릿이 `panel.dataset.staticIssues` 로 넘긴다.
        # 🔴 이 시드는 «기준선을 옮긴다» — 알고 쓴다.
        #    `category="security"` + `severity="error"` 조합은
        #    `src/services/dashboard_service.py::_count_high_security` 에 걸려
        #    HIGH 보안 KPI 를 0 → 1 로 만들고, 그 값이
        #    `src/api/repo_report.py` 의 `warning` 플래그(`... or kpi["high_security_count"] > 0`)
        #    를 True 로 뒤집는다. `repo_category_breakdown` 도 0 이 아니게 된다.
        #    처음엔 「집계에 영향 없다」고 적었는데 그것은 **틀렸다** — `score_is_unreliable`
        #    만 보고 이슈를 «세는» 경로 열 곳을 놓쳤다(Grok `01a08f23` 이 BROKEN 판정).
        #
        #    그럼에도 남기는 이유: 그 플립이 여는 `warning` 분기에서 **진짜 결함**이 나왔다
        #    (`.repos-warning-link` 93x21, SC 2.5.8 미달 — 같은 PR 에서 고쳤다).
        #    감사의 목적은 더 많은 상태를 여는 것이고, 닫아 두면 그 면은 영영 관측 밖이다.
        #    🔴 따라서 e2e 에서 HIGH 보안 KPI 와 repos 경고 목록은 «시드가 만든 값» 이다 —
        #       그 숫자를 0 으로 고정하는 시험을 새로 쓰지 말 것.
        # This seed deliberately moves two aggregates (HIGH-security KPI, report warning flag);
        # that flip is what exposed the 21px warning link. Do not pin those numbers to zero.
        seed_result = {
            "summary": "e2e perf test",
            "issues": [
                {"tool": "bandit", "category": "security",
                 "message": "hardcoded password string", "file": "src/app.py",
                 "severity": "error", "line": 12},
                {"tool": "ruff", "category": "code_quality",
                 "message": "unused import os", "file": "src/util.py",
                 "severity": "warning", "line": 3},
            ],
            "ai_suggestions": [
                "입력값 검증을 추가하세요 / add input validation",
            ],
        }
        conn.execute(text("""
            INSERT OR IGNORE INTO analyses
                (repo_id, commit_sha, commit_message, score, grade, result, author_login,
                 score_unreliable, created_at)
            VALUES
                (:rid, 'perf-test-sha-001', 'perf: seed analysis for E2E',
                 85, 'B', :res, 'e2e-tester', :unrel, datetime('now'))
        """), {"rid": repo_id, "res": json.dumps(seed_result),
               "unrel": score_is_unreliable(seed_result)})
        conn.commit()
        analysis_row = conn.execute(text(
            "SELECT id FROM analyses WHERE repo_id=:rid AND commit_sha='perf-test-sha-001'"
        ), {"rid": repo_id}).fetchone()
        if analysis_row is None:
            raise RuntimeError("_seed_analysis: INSERT succeeded but row not found")
    engine.dispose()
    return analysis_row[0]


def _seed_graded_analyses(db_path: str) -> dict[str, int]:
    """등급 A~F 를 하나씩 만든다 → {등급: analysis_id}.

    🔴 `analysis_detail.html` 은 `score-bar--{{ grade | lower }}` 로 클래스 «이름» 을
       조립한다. 어떤 변종이 칠해지는지는 데이터가 정하므로, 등급 하나만 시드하면
       나머지 네 변종은 브라우저에서 **한 번도 렌더되지 않는다** — `{% if %}` 가 아니라서
       분기 커버리지도 못 보는 축이다(#1639 W12-b).
    Seed one analysis per grade: the score-bar variant class is interpolated from data,
    so a single-grade seed leaves four variants unrendered and unmeasurable.
    """
    from sqlalchemy import create_engine, text

    from src.scorer.reliability import score_is_unreliable  # noqa: PLC0415

    engine = create_engine(f"sqlite:///{db_path}")
    ids: dict[str, int] = {}
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT id FROM repositories WHERE full_name='owner/testrepo'"
        )).fetchone()
        if row is None:
            raise RuntimeError("_seed_repo must run before _seed_graded_analyses")
        repo_id = row[0]
        result = {"summary": "e2e grade seed"}
        unrel = score_is_unreliable(result)
        for grade, score in (("A", 95), ("B", 82), ("C", 68), ("D", 52), ("F", 30)):
            sha = f"grade-seed-{grade.lower()}"
            conn.execute(text("""
                INSERT OR IGNORE INTO analyses
                    (repo_id, commit_sha, commit_message, score, grade, result,
                     author_login, score_unreliable, created_at)
                VALUES
                    (:rid, :sha, 'feat: grade seed', :score, :grade, :res,
                     'e2e-tester', :unrel, datetime('now'))
            """), {"rid": repo_id, "sha": sha, "score": score, "grade": grade,
                   "res": json.dumps(result), "unrel": unrel})
        conn.commit()
        for grade in ("A", "B", "C", "D", "F"):
            got = conn.execute(text(
                "SELECT id FROM analyses WHERE repo_id=:rid AND commit_sha=:sha"
            ), {"rid": repo_id, "sha": f"grade-seed-{grade.lower()}"}).fetchone()
            if got is None:
                raise RuntimeError(f"_seed_graded_analyses: {grade} row not found")
            ids[grade] = got[0]
    engine.dispose()
    assert len(ids) == 5, f"등급 시드 {len(ids)}건 — 다섯이어야 한다"
    return ids


# 🔴 기본 설정에서 «숨는» 게이트 블록 — 네 곳이 `is-hidden` 으로 렌더된다
#    (`settings.html` 의 `{% if not config.auto_merge %}is-hidden{% endif %}` 등).
#    기본값이 `auto_merge=False`·`approve_mode="disabled"`(`src/models/repo_config.py`)라
#    그 안의 컨트롤(임계값 슬라이더·숫자 입력·토글)은 감사에 **한 번도 보인 적이 없다**.
#    공유 리포의 설정을 바꾸면 다른 시험의 전제가 흔들리므로 «두 번째 리포» 를 둔다.
# Gate blocks hidden under the default config; seed a second repo so both states are swept.
GATED_REPO = "owner/gatedrepo"

# 🔴 «소유자 미등록» 리포 — 웹훅이 만들었지만 아무도 `/repos/add` 로 청구하지 않은 상태.
#    `settings.py:243` 의 `repo_is_claimed = repo.user_id is not None` 이 False 가 되고
#    그 한 플래그가 설정 화면의 팔 셋을 동시에 뒤집는다(자격증명 가림 · 안내 힌트 ·
#    저장 버튼 숨김). e2e 의 두 리포는 전부 청구돼 있어 이 상태는 한 번도 렌더된 적이 없다.
# An unclaimed repo (webhook-created, never claimed): one flag flips three settings arms.
UNCLAIMED_REPO = "owner/unclaimedrepo"


def _seed_gated_repo(db_path: str) -> str:
    """게이트 블록이 «열린» 설정의 리포를 만든다 → full_name.

    🔴 원시 SQL 로 넣지 않는다. `RepoConfig` 의 기본값은 SQLAlchemy 의 **파이썬 측**
       `default=` 라 DB 에는 기본값이 없다 — `INSERT` 에서 빠뜨리면 NOT NULL 위반이고,
       `INSERT OR IGNORE` 는 그 실패를 **조용히 삼킨다**(실측: 행이 안 생겼는데 예외 0건).
       ORM 으로 넣어야 27개 컬럼의 기본값이 채워진다.
    Use the ORM: the column defaults are Python-side, and INSERT OR IGNORE swallows the
    resulting NOT NULL violation without raising.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from src.models.repo_config import RepoConfig  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415

    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        if not session.query(Repository).filter_by(full_name=GATED_REPO).first():
            session.add(Repository(full_name=GATED_REPO, user_id=_E2E_USER_ID))
        cfg = session.query(RepoConfig).filter_by(repo_full_name=GATED_REPO).first()
        if cfg is None:
            cfg = RepoConfig(repo_full_name=GATED_REPO)
            session.add(cfg)
        cfg.approve_mode = "semi-auto"
        cfg.auto_merge = True
        cfg.auto_merge_issue_on_failure = True
        session.commit()
        got = session.query(RepoConfig).filter_by(repo_full_name=GATED_REPO).first()
        assert got is not None, "_seed_gated_repo: repo_configs 행이 없다"
        assert got.approve_mode == "semi-auto" and got.auto_merge, (
            f"게이트 설정이 기대와 다르다: approve_mode={got.approve_mode!r} "
            f"auto_merge={got.auto_merge!r} — 이 값이 아니면 숨은 블록이 열리지 않아 "
            "«못 쟀음» 이 된다"
        )
    finally:
        session.close()
        engine.dispose()
    return GATED_REPO


def _seed_absence_analysis(db_path: str) -> int:
    """«없는 것» 을 가진 분석 — 점수 NULL · 줄번호/경로 없는 이슈 → analysis_id.

    🔴 `analysis_detail.html` 은 «있을 때» 와 «없을 때» 를 가른다:
       `{% if analysis.score is not none %}…{% else %}—{% endif %}`(:26·:33) ·
       `{% if iss.get('line') %}`(:378) · `{% if iss.get('path') or iss.get('file') %}`(:381).
       기존 시드는 점수도 줄번호도 «항상» 있어서 **거짓 팔이 한 번도 렌더되지 않았다**.
       그쪽이 사람이 «분석이 실패했을 때» 보는 화면이다(#1639 W12-b).
    🔴 점수 NULL 은 진짜 운영 상태다 — #960 이 「절단형이 아니라 genuine 실패만 NULL」로
       한정했다. 그래서 `ai_review_status='api_error'` 를 함께 준다.
    Seed the absence side: NULL score and an issue with neither line nor path.
    """
    from sqlalchemy import create_engine, text

    from src.scorer.reliability import score_is_unreliable  # noqa: PLC0415

    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT id FROM repositories WHERE full_name=:fn"
        ), {"fn": GATED_REPO}).fetchone()
        if row is None:
            raise RuntimeError("_seed_absence_analysis: gated repo must exist first")
        repo_id = row[0]
        result = {
            "summary": "e2e absence seed",
            "ai_review_status": "api_error",
            "issues": [
                # 🔴 `line` 도 `file` 도 없다 — 그 «없음» 이 이 시드의 목적이다.
                {"tool": "ruff", "category": "code_quality",
                 "message": "issue without a location", "severity": "warning"},
            ],
        }
        conn.execute(text("""
            INSERT OR IGNORE INTO analyses
                (repo_id, commit_sha, commit_message, score, grade, result,
                 author_login, score_unreliable, created_at)
            VALUES
                (:rid, 'absence-seed-001', 'fix: absence seed', NULL, 'F', :res,
                 'e2e-tester', :unrel, datetime('now'))
        """), {"rid": repo_id, "res": json.dumps(result),
               "unrel": score_is_unreliable(result)})
        conn.commit()
        got = conn.execute(text(
            "SELECT id, score FROM analyses WHERE repo_id=:rid AND commit_sha='absence-seed-001'"
        ), {"rid": repo_id}).fetchone()
    engine.dispose()
    assert got is not None, "_seed_absence_analysis: 행이 없다"
    assert got[1] is None, f"점수가 NULL 이 아니다({got[1]!r}) — 부재 팔이 안 열린다"
    return got[0]


# GitHub REST 의 open alert 목록 한 항목 모양 — 폴링이 받는 그대로 writer 에 넣는다.
# code scanning 의 심각도는 `rule.severity`(error·warning·note)가 먼저다(`_alert_metadata`).
# 🔴 secret type 은 GitHub 문서에 있는 실제 값 중 긴 것이다 — 대기 목록은 그 id 를 그대로 적고,
#    끊을 자리가 없는 50자라 폰 폭 그리드가 그 길이를 견디는지 잰다.
# One item of GitHub's open-alert list responses, fed to the writer exactly as polling receives it.
SECURITY_LONG_SECRET_TYPE = "google_cloud_storage_service_account_access_key_id"
# (종류, (열린 목록, 끝까지 받았는가)) — 폴링이 `_record_alerts` 에 넘기는 꼴 그대로(완전한 목록).
# (kind, (open alerts, complete)), exactly what the poller hands `_record_alerts` (a complete list).
_SECURITY_ALERT_PAYLOADS = (
    (("code-scanning", "code_scanning"),
     ([{"number": 9001, "state": "open",
        "rule": {"id": "py/sql-injection", "severity": "error", "security_severity_level": "high"}}], True)),
    (("secret-scanning", "secret_scanning"),
     ([{"number": 9002, "state": "open", "secret_type": SECURITY_LONG_SECRET_TYPE,
        "secret_type_display_name": "Google Cloud Storage Service Account Access Key ID"}], True)),
)


def _seed_security_alerts(db_path: str) -> int:
    """보안 알림 2건(code scanning 1 · secret scanning 1)을 운영 writer 로 쓴다 → 새로 쓴 행 수.

    🔴 `?mode=security` 는 세 갈래다(`dashboard.html`):
       kill-switch → `total_alerts == 0` 빈 상태 → **카드 그리드**.
       e2e 는 알림이 0건이라 언제나 «빈 상태» 만 그렸다(#1639 W12-b).
    🔴 운영이 쓰는 모양으로 심는다 — 알림 행을 쓰는 곳은 폴링(`security_scan_service._record_alerts`)
       하나이고 GitHub 응답에서 심각도·규칙 id 만 옮긴다. AI 분류·사용자 결정을 쓰는 코드는 없다
       그래서 운영의 알림은 언제나 «미분류 · 대기» 다.
    🔴 «기존 리포를 재사용» 한다. 새 리포를 만들면 `active_repos.total` 이 또 움직인다
       (`dashboard_service.py::_kpi_active_repos` 의 `total` 은 Repository 수를 센다).
       보안 알림 자체는 `analyses` 를 거치지 않아 평균 점수·HIGH KPI 를 건드리지 않는다.
    Seed two alerts through the production writer so the security mode renders its card grid.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from src.models.repository import Repository  # noqa: PLC0415
    from src.models.security_alert_log import SecurityAlertProcessLog  # noqa: PLC0415
    from src.services.security_scan_service import _record_alerts  # noqa: PLC0415

    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        repo = session.query(Repository).filter_by(full_name="owner/testrepo").first()
        if repo is None:
            raise RuntimeError("_seed_security_alerts: owner/testrepo must exist first")
        before = session.query(SecurityAlertProcessLog).count()
        counts = {"code_scanning": 0, "secret_scanning": 0, "skipped": 0}
        _record_alerts(session, repo.id, repo.full_name, list(_SECURITY_ALERT_PAYLOADS), counts)
        made = session.query(SecurityAlertProcessLog).count() - before
        foreign, view = _alerts_outside_production_shape(session)
    finally:
        session.close()
        engine.dispose()
    # writer 는 한 건 실패를 롤백하고 넘어간다 — 센 수로 확인한다.
    # The writer rolls back a failed row and moves on, so check its counts.
    assert counts == {"code_scanning": 1, "secret_scanning": 1, "skipped": 0}, (
        f"writer 가 두 알림을 다 쓰지 않았다: {counts}")
    assert not foreign, (
        f"운영이 쓰지 못하는 알림 값이 있다(번호·분류·결정·사용자): {foreign} — 그 화면은 운영에 없다")
    assert view["total_alerts"] >= 2 and view["pending_count"] == view["total_alerts"], (
        f"보안 화면 데이터가 «알림 2건 이상 · 전부 대기» 가 아니다(total={view['total_alerts']} "
        f"pending={view['pending_count']}) — 0이면 «못 쟀음» 이지 통과가 아니다")
    return made


def _alerts_outside_production_shape(session) -> tuple[list[tuple], dict]:
    """운영 writer 가 쓰지 않는 값을 가진 알림 행 · 템플릿이 읽는 보안 화면 데이터.

    🔴 모든 행을 본다 — 운영에서 알림을 쓰는 곳은 폴링 하나이고, AI 분류·사용자 결정을 쓰는 코드는 없다.
    Rows carrying values the production writer never writes, plus the data the template reads.
    """
    from src.models.security_alert_log import SecurityAlertProcessLog  # noqa: PLC0415
    from src.services.dashboard_service import dashboard_security  # noqa: PLC0415

    foreign = [(r.alert_number, r.ai_classification, r.user_decision, r.user_id)
               for r in session.query(SecurityAlertProcessLog).all()
               if (r.ai_classification, r.ai_confidence, r.ai_reason, r.user_decision, r.user_id)
               != (None, None, None, None, None)]
    return foreign, dashboard_security(session, user_id=_E2E_USER_ID)


def _seed_merge_history(db_path: str, analysis_id: int) -> dict[str, int]:
    """auto-merge 시도 이력 — 현재 창 3건(머지 1·실패 2) · 직전 창 1건(머지) ·
    직전 창의 낮은 점수 분석 1건 → overview 의 «머지 이력이 있을 때» 화면을 연다.

    🔴 e2e 는 `merge_attempts` 행을 **한 번도** 만들지 않았다. 그래서
       `dashboard.html:1234` 의 실패 사유 목록(`.reason-list`)과 auto-merge KPI 의
       `distinct_prs`(`--text-3` PR 카운트)·`delta` 팔은 어떤 조합에서도
       렌더되지 않았다 — 「안 쟀음」이지 통과가 아니었다(#1639 W12-b).
    🔴 이 시드는 **기준선을 둘 옮긴다** — 알고 쓴다:
       ① auto-merge KPI 가 «—»(비교 없음)에서 33.3% + ▼ 로 바뀐다.
       ② 직전 창의 score=10 분석이 `kpi.avg_score.delta` 를 양수로 만든다. 그 행은
          현재 창(7일) 밖이라 평균 자체는 그대로지만, 같은 `days` 로 도는
          `repo_insight_cards` 의 **직전 창** 비교값(`score_trend`)은 움직인다.
       그 숫자를 «0» 이나 «—» 로 고정하는 시험을 새로 쓰지 말 것.
    🔴 ORM 으로 넣는다 — `score_unreliable` 의 기본값은 **server_default true**(신뢰 불가)
       라 빠뜨리면 그 분석이 집계에서 빠지고, 원시 SQL + `INSERT OR IGNORE` 는
       NOT NULL 위반을 조용히 삼킨다(#1652 실측).

    Seeds merge attempts (and one previous-window analysis) so the overview renders the
    failure-reason list and the auto-merge KPI arms. It deliberately moves two baselines.
    """
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.merge_attempt import MergeAttempt  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415
    from src.scorer.reliability import score_is_unreliable  # noqa: PLC0415
    from src.services import dashboard_service  # noqa: PLC0415

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cur_at, prev_at = now - timedelta(days=1), now - timedelta(days=10)

    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        repo = session.query(Repository).filter_by(full_name="owner/testrepo").first()
        if repo is None:
            raise RuntimeError("_seed_merge_history: owner/testrepo must exist first")
        # 🔴 실패 사유가 **서로 달라야** 목록이 두 줄이 된다 — 같은 사유면 한 줄로 접힌다.
        #    머지 판정은 `success` 가 아니라 `_merge_attempt_states.is_merged(state, success)`
        #    다(켜기만 한 auto-merge 도 success=True).
        rows = [
            {"pr_number": 9101, "success": False, "failure_reason": "unstable_ci",
             "state": "legacy", "score": 72, "attempted_at": cur_at},
            {"pr_number": 9102, "success": False, "failure_reason": "blocked_by_review",
             "state": "legacy", "score": 68, "attempted_at": cur_at},
            {"pr_number": 9103, "success": True, "failure_reason": None,
             "state": "direct_merged", "score": 91, "attempted_at": cur_at},
            # 직전 창은 전부 머지(100%) — 그래야 현재 33.3% 와의 delta 가 음수(▼)가 된다.
            {"pr_number": 9001, "success": True, "failure_reason": None,
             "state": "direct_merged", "score": 88, "attempted_at": prev_at},
        ]
        for r in rows:
            exists = session.query(MergeAttempt).filter_by(
                repo_name=repo.full_name, pr_number=r["pr_number"]).first()
            if exists is None:
                session.add(MergeAttempt(
                    analysis_id=analysis_id, repo_name=repo.full_name, threshold=80, **r))
        old_sha = "merge-history-prev-001"
        if session.query(Analysis).filter_by(commit_sha=old_sha).first() is None:
            old_result = {"summary": "e2e previous-window baseline"}
            session.add(Analysis(
                repo_id=repo.id, commit_sha=old_sha,
                commit_message="chore: previous-window baseline for delta",
                score=10, grade="F", result=old_result, author_login="e2e-tester",
                score_unreliable=score_is_unreliable(old_result), created_at=prev_at))
        session.commit()

        # 🔴 되읽기는 «템플릿이 읽는 바로 그 함수» 로 한다. 행 수만 세면 사용자 필터나
        #    시간 창이 어긋나도 초록이 된다 — 그때 화면에는 아무것도 안 열린다.
        dist = dashboard_service.merge_failure_distribution(
            session, days=7, user_id=_E2E_USER_ID)
        auto = dashboard_service.auto_merge_kpi(session, days=7, user_id=_E2E_USER_ID)
        kpi = dashboard_service.dashboard_kpi(session, days=7, user_id=_E2E_USER_ID)
    finally:
        session.close()
        engine.dispose()

    assert len(dist) >= 2, (
        f"실패 사유가 {len(dist)}종 — 2종 이상이라야 `.reason-list` 가 두 줄이 된다. "
        "0이면 «못 쟀음» 이지 통과가 아니다")
    assert auto["distinct_prs"] and auto["delta"] is not None and auto["delta"] < 0, (
        f"auto-merge KPI 가 열리지 않았다 (distinct_prs={auto['distinct_prs']!r} "
        f"delta={auto['delta']!r}) — `--text-3` PR 카운트와 ▼ delta 팔이 닫힌 채다")
    assert kpi["avg_score"]["delta"] is not None and kpi["avg_score"]["delta"] > 0, (
        f"평균 점수 delta 가 {kpi['avg_score']['delta']!r} — 직전 창 분석이 "
        "집계에 안 잡혔다(`score_unreliable` 또는 시간 창 확인). ▲ 팔이 닫힌 채다")
    return {"failure_reasons": len(dist), "distinct_prs": auto["distinct_prs"]}


@pytest.fixture(scope="session")
def security_alerts(live_server):
    """보안 알림이 있는 상태 — `?mode=security` 가 4카드 그리드를 그린다."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    _seed_repo(live_server, db_path)
    return _seed_security_alerts(db_path)


def _seed_unclaimed_repo(db_path: str) -> str:
    """소유자 미등록 리포 + railway webhook 토큰 → full_name.

    🔴 **토큰까지 넣어야 팔 넷이 다 열린다.** `user_id=None` 만으로는 셋만 열리고
       railway 블록은 «미설정(pending)» 팔로 간다 —
       `railway_webhook_unclaimed = bool(token) and not claimed`(`settings.py:258-264`).
       Grok `01a093db` 이 「NULL-owner 한 줄이면 넷이 열린다」는 내 주장을 이 대목에서 깎았다.
    🔴 이 시드는 **기준선을 여럿 옮긴다** — 알고 쓴다:
       ① `kpi.active_repos.total` 2→3 (`dashboard.html:1088`)
       ② `/` 에 «미청구» 배너가 생긴다(`overview.html:210-215`) + 리포 카드 1장 추가
       ③ repos 모드의 연결 리포 수·등급바 분모·선택 목록(`dashboard.html:509`·`:524`·`:581`)
       그 숫자를 고정하는 시험을 새로 쓰지 말 것.
    🔴 **전역 시드로 만들지 않는다.** `/` 의 리포 카드가 늘면
       `e2e/test_overview_score.py:125` 의 `click(".repo-card")` 가 strict 위반이 되고,
       정렬이 `created_at desc` 라 새 카드가 «첫 번째» 로 온다. 이 픽스처를 요청하는
       시험만 그 상태를 본다(알파벳 순으로 마지막 파일).
    Seed an unclaimed repo *with* a railway webhook token — the token is what opens the
    fourth arm. Deliberately not a global seed: `/` would gain a repo card.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from src.models.repo_config import RepoConfig  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415

    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        if not session.query(Repository).filter_by(full_name=UNCLAIMED_REPO).first():
            session.add(Repository(full_name=UNCLAIMED_REPO, user_id=None))
        cfg = session.query(RepoConfig).filter_by(repo_full_name=UNCLAIMED_REPO).first()
        if cfg is None:
            cfg = RepoConfig(repo_full_name=UNCLAIMED_REPO)
            session.add(cfg)
        # 자격증명이 «설정돼 있는데 가려지는» 상태라야 가림 로직이 관측된다
        # (`renderable_secrets(..., claimed=False)` 가 빈 문자열을 돌려준다).
        cfg.railway_webhook_token = "e2e-unclaimed-railway-token-0001"
        cfg.notify_chat_id = "1234567890"
        session.commit()
        got_repo = session.query(Repository).filter_by(full_name=UNCLAIMED_REPO).first()
        got_cfg = session.query(RepoConfig).filter_by(repo_full_name=UNCLAIMED_REPO).first()
        claimed = got_repo.user_id is not None if got_repo else None
        token = got_cfg.railway_webhook_token if got_cfg else None
    finally:
        session.close()
        engine.dispose()

    assert claimed is False, (
        f"미청구 상태가 아니다 (user_id 존재 여부={claimed!r}) — 팔이 열리지 않는다")
    assert token, "railway webhook 토큰이 비었다 — 네 번째 팔이 «미설정» 으로 간다"
    return UNCLAIMED_REPO


@pytest.fixture(scope="session")
def unclaimed_repo(live_server):
    """소유자 미등록 리포 — 설정 화면의 «청구 필요» 팔 넷이 열린다."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_unclaimed_repo(db_path)


UNVERIFIED_REPO = "owner/unverifiedrepo"


def _seed_unverified_repo(db_path: str) -> str:
    """분석은 있는데 검증된 점수가 없는 리포 — AI 리뷰 토글 꺼짐 + `disabled` 70점 분석 2회 → full_name.

    🔴 운영(2026-10-17)의 그 모양이다 — AI 리뷰를 끈 뒤 추가한 리포는 분석이 전부
       `ai_review_status="disabled"` 라 `score_unreliable` 이다. 개요 카드는 그래도 기록된
       점수(70)로 등급·막대를 그리고 «미검증 포함 · AI 리뷰 꺼짐» 을 단다.
    🔴 ORM 으로 넣는다 — `RepoConfig` 기본값은 파이썬 측이고, `score_unreliable` 은 프로덕션
       쓰기 경로와 같은 판정 함수로 채운다.
    🔴 **전역 시드로 만들지 않는다** — `/` 에 카드가 늘면 `e2e/test_overview_score.py` 의
       `click(".repo-card")` 가 strict 위반이 된다(`_seed_unclaimed_repo` 와 같은 이유).
    Seeds the production shape: AI review off, every analysis unverified, so no overview average.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.repo_config import RepoConfig  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415
    from src.scorer.reliability import score_is_unreliable  # noqa: PLC0415

    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        repo = session.query(Repository).filter_by(full_name=UNVERIFIED_REPO).first()
        if repo is None:
            repo = Repository(full_name=UNVERIFIED_REPO, user_id=_E2E_USER_ID)
            session.add(repo)
            session.flush()
        if session.query(RepoConfig).filter_by(repo_full_name=UNVERIFIED_REPO).first() is None:
            session.add(RepoConfig(repo_full_name=UNVERIFIED_REPO, ai_review_enabled=False))
        result = {"ai_review_status": "disabled", "summary": "e2e: AI 리뷰 꺼짐 / AI review off",
                  "issues": []}
        for i in range(2):
            sha = f"unverified-{i:02d}"
            if session.query(Analysis).filter_by(commit_sha=sha).first() is None:
                session.add(Analysis(repo_id=repo.id, commit_sha=sha, score=70, grade="C",
                                     commit_message=f"e2e: AI 리뷰 꺼짐 분석 {i}", result=result,
                                     author_login="e2e-tester",
                                     score_unreliable=score_is_unreliable(result)))
        session.commit()
        rows = session.query(Analysis).filter_by(repo_id=repo.id).all()
        cfg = session.query(RepoConfig).filter_by(repo_full_name=UNVERIFIED_REPO).first()
        unverified = [r.score_unreliable for r in rows]
        ai_on = cfg.ai_review_enabled if cfg else None
    finally:
        session.close()
        engine.dispose()

    assert len(unverified) == 2 and all(unverified), (
        f"검증 안 된 분석 2회여야 한다 — score_unreliable={unverified!r}. 하나라도 검증되면 "
        "«검증된 분석이 하나도 없는» 운영 모양이 아니다")
    assert ai_on is False, f"AI 리뷰 토글이 꺼져 있지 않다({ai_on!r}) — «AI 리뷰 꺼짐» 팔이 열리지 않는다"
    return UNVERIFIED_REPO


@pytest.fixture(scope="session")
def unverified_repo(live_server):
    """분석은 있는데 검증된 점수가 없는 리포(AI 리뷰 꺼짐) — 개요 카드의 «미검증 포함» 팔."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_unverified_repo(db_path)


@contextlib.contextmanager
def unverified_trend_day(full_name: str = UNVERIFIED_REPO, *, days_ago: int = 2, score: int = 60,
                         window_days: int = 7):
    """미검증 리포에 «다른 날» 미검증 분석 1건을 잠시 더한다 — repos 리포트 추세가 점 2개가 돼 그려진다.

    🔴 `unverified_repo` 의 두 분석은 같은 날이라 추세가 점 1개고, 리포트는 점이 2개 이상일 때만 추세
       구역을 그린다. 픽스처를 바꾸면 개요 카드 시험(«2회 · 70점»)이 움직이므로 창 동안만 더하고 지운다.
    🔴 ORM 으로 넣고 `score_unreliable` 은 쓰기 경로와 같은 판정 함수로 채운다.
    Temporarily adds one unverified analysis on another day so the repos report draws the trend;
    yields the number of unverified scored rows the trend then averages.
    """
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415
    from src.scorer.reliability import score_is_unreliable  # noqa: PLC0415

    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    engine = create_engine(f"sqlite:///{db_path}")
    make_session = sessionmaker(bind=engine)
    sha = f"unverified-trend-{days_ago:02d}"
    result = {"ai_review_status": "disabled", "summary": "e2e: 다른 날 미검증 / unverified, another day",
              "issues": []}
    try:
        with make_session() as session:
            repo = session.query(Repository).filter_by(full_name=full_name).one()
            assert session.query(Analysis).filter_by(commit_sha=sha).first() is None, (
                f"{sha} 가 이미 있다 — 앞선 창이 지우지 못했다")
            when = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days_ago)
            session.add(Analysis(repo_id=repo.id, commit_sha=sha, score=score, grade="D",
                                 commit_message="e2e: 다른 날 미검증 분석", result=result,
                                 author_login="e2e-tester", created_at=when,
                                 score_unreliable=score_is_unreliable(result)))
            session.commit()
            # 되읽기 = 리포트 추세와 같은 창(`?days=window_days`) 안의 점수 있는 행.
            # Read back the scored rows inside the same window the report uses.
            since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=window_days)
            rows = session.query(Analysis).filter(Analysis.repo_id == repo.id,
                                                  Analysis.created_at >= since,
                                                  Analysis.score.isnot(None)).all()
            unverified = sum(1 for r in rows if r.score_unreliable)
            days = {r.created_at.date() for r in rows}
        assert unverified == len(rows) and len(days) >= 2, (
            f"미검증 {unverified}/{len(rows)} · 날짜 {len(days)}개 — «검증 0 · 점 2개 이상» 모양이 아니다")
        yield unverified
    finally:
        with make_session() as session:
            session.query(Analysis).filter_by(commit_sha=sha).delete()
            session.commit()
        engine.dispose()


# ── analysis_detail 변종 시드의 «값» — 시험이 기대값으로 되읽는다 ────────────
#
# 🔴 DOM 만 보는 판정은 위조된다(Grok `01a0998d`): 더미 `.ad-feedback-item` 두 개나
#    가짜 막대 세 개를 템플릿에 박으면 「개수·클래스」 판정은 그대로 초록이다. 그래서
#    시험은 **여기 심은 값** 과 대조한다 — 화면이 그 값을 내려면 DB 를 거쳐야 한다.
# 🔴 세 값이 한 화면에서 high(≥75)·mid(50~74)·low(<50) 팔을 **동시에** 연다
#    (`pct = val / mx * 100`, 최대치는 템플릿 루프 상수: code_quality 25 · security 20).
VARIANT_BREAKDOWN = {"code_quality": 25, "security": 12, "commit_message": 1}
VARIANT_FEEDBACKS = {
    "commit_message_feedback": "e2e: 커밋 메시지가 규칙을 따릅니다 / follows the convention",
    "security_feedback": "e2e: 하드코딩된 비밀이 없습니다 / no hardcoded secrets",
}


def _seed_analysis_variants(db_path: str) -> dict[str, int]:
    """analysis_detail 의 «한 번도 안 그려진» 팔들을 여는 분석 8건 → {이름: id}.

    🔴 분기 프로브(`e2e/branchprobe.py`, 전체 e2e 실측 2026-09-13)가 지목한 좌표다 — `analysis_detail.html`
       237~241(AI 상태 사슬 전부) · 276(점수 막대 high/mid/low) · 333(카테고리 피드백) ·
       409(result 없는 레거시 행 — 점수 없는 쪽·있는 쪽 **양쪽**). 전부 **result JSON 만으로** 열린다
       (`{% set ai_status = r.get('ai_review_status', 'success') %}` 처럼 템플릿이 직접 읽는다).
    🔴 `owner/gatedrepo` 에 **점수 NULL** 로 심는다 — 평균 점수·등급 집계를 건드리지 않기
       위해서다(그 리포의 «분석 없음» 화면을 재는 시험이 있다). 분석 «건수» 는 움직인다.
    🔴 ORM 으로 넣는다 — `score_unreliable` 은 server_default true 라 빠뜨리면 집계에서
       빠지고, 원시 SQL + `INSERT OR IGNORE` 는 NOT NULL 위반을 조용히 삼킨다.
    """
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    base_result = {
        "summary": "e2e: analysis_detail 변종 / variant page",
        "issues": [],
        "breakdown": VARIANT_BREAKDOWN,
        **VARIANT_FEEDBACKS,
    }
    # 🔴 `other` 는 **아는 이름이 아닌** 상태다 — 세 `elif` 를 전부 거짓으로 지나
    #    `{% else %}`(:242) 로 떨어뜨려 `:241` 의 «거짓» 팔을 연다. `no_api_key` 는
    #    `:237` 의 «참» 팔. 이 둘이 있어야 상태 사슬 다섯 노드가 양쪽 다 관측된다.
    variants = {
        "no_api_key": dict(base_result, ai_review_status="no_api_key"),
        "api_error": dict(base_result, ai_review_status="api_error"),
        "empty_diff": dict(base_result, ai_review_status="empty_diff"),
        "parse_error": dict(base_result, ai_review_status="parse_error"),
        "disabled": dict(base_result, ai_review_status="disabled"),
        "other": dict(base_result, ai_review_status="e2e-unknown-status"),
    }
    ids: dict[str, int] = {}
    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        repo = session.query(Repository).filter_by(full_name=GATED_REPO).first()
        if repo is None:
            raise RuntimeError("_seed_analysis_variants: gated repo must exist first")
        for i, (name, result) in enumerate(variants.items()):
            sha = f"variant-{name}"
            row = session.query(Analysis).filter_by(commit_sha=sha).first()
            if row is None:
                row = Analysis(repo_id=repo.id, commit_sha=sha,
                               commit_message=f"e2e: {name} variant",
                               score=None, grade=None, result=result,
                               author_login="e2e-tester", score_unreliable=True,
                               created_at=now - timedelta(minutes=i + 1))
                session.add(row)
            ids[name] = 0
        # 🔴 레거시 행 — `result` 가 **없다**. `{% if analysis.score is none %}`(:409)는
        #    result 가 없는 갈래 «안» 에 있어서, 점수만 NULL 인 기존 시드로는 안 열린다.
        legacy_sha = "variant-legacy-no-result"
        if session.query(Analysis).filter_by(commit_sha=legacy_sha).first() is None:
            session.add(Analysis(repo_id=repo.id, commit_sha=legacy_sha,
                                 commit_message="e2e: legacy row without result",
                                 score=None, grade=None, result=None,
                                 author_login="e2e-tester", score_unreliable=True,
                                 created_at=now - timedelta(minutes=9)))
        # 🔴 `:409` 의 **거짓 팔**(`:418`) — result 는 없는데 점수는 있는 행. 두 팔을 한
        #    시험에서 **비교** 해야 「조건 없이 늘 레거시 문구를 찍는」 구현과 갈라진다
        #    (Grok `01a0998d` 가 앞선 판을 이 대목에서 깨다). `score_unreliable=True` 지만
        #    개요 카드는 기록된 점수를 전부 세므로(검증 여부 무관) 이 77 은 그 카드 평균에 든다.
        scored_sha = "variant-legacy-scored"
        if session.query(Analysis).filter_by(commit_sha=scored_sha).first() is None:
            session.add(Analysis(repo_id=repo.id, commit_sha=scored_sha,
                                 commit_message="e2e: legacy row, no result but scored",
                                 score=77, grade="C", result=None,
                                 author_login="e2e-tester", score_unreliable=True,
                                 created_at=now - timedelta(minutes=10)))
        session.commit()
        shas = {name: f"variant-{name}" for name in variants}
        shas["legacy"] = legacy_sha
        shas["legacy_scored"] = scored_sha
        for name, sha in shas.items():
            row = session.query(Analysis).filter_by(commit_sha=sha).first()
            assert row is not None, f"시드한 {sha} 행을 되읽지 못했다"
            ids[name] = row.id
    finally:
        session.close()
        engine.dispose()
    return ids


@pytest.fixture(scope="session")
def analysis_variants(live_server, gated_settings_repo):
    """analysis_detail 의 AI 상태·점수 막대·피드백·레거시 팔을 여는 분석 id 들."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_analysis_variants(db_path)


@pytest.fixture(scope="session")
def merge_history(live_server, seeded_analysis):
    """머지 이력이 있는 상태 — overview 가 실패 사유 목록 + auto-merge KPI 를 그린다."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_merge_history(db_path, seeded_analysis)


# ── insight 모드의 «성공» 그리드 ────────────────────────────────────────────
#
# 🔴 `?mode=insight` 는 e2e 에서 **한 번도 성공 화면을 그린 적이 없다.** 키가 없으면
#    `no_api_key` 상태 안내만 나온다. 4카드 그리드(`dashboard.html:941-973`)는
#    마지막 남은 «한 번도 안 열린» 대시보드 모드였다(#1639).
INSIGHT_LANGUAGE = "en"


def _seed_insight_success_cache(db_path: str, *, language: str = INSIGHT_LANGUAGE) -> dict:
    """insight 4카드 «성공» 응답을 캐시에 넣는다 → 넣은 응답 dict.

    🔴 **INSERT 가 아니라 upsert 다.** 같은 키
       `(user_id, days, language, repo_id IS NULL)` 에 유니크 인덱스
       (`uq_insight_cache_global`)가 있고, 앞선 `?mode=insight` 방문이 남긴 **오류 행**이
       이미 있을 수 있다(`_handle_insight_error` → `record_error`). 그 행은
       `expires_at=now` 라 stale 이라서 조회에는 안 잡히지만, INSERT 는 유니크 위반이다
       (Grok `01a095b6` 이 이 대목에서 내 계획을 깎았다).
    🔴 언어를 못박는다 — 라우트가 `language=locale_value` 로 넘기고 로케일은 브라우저
       `Accept-Language` 에서 온다. 시험은 `preferred_language` 쿠키로 같은 값을 고정한다.
       어긋나면 캐시가 빗나가 API 호출로 흘러간다.

    Upsert (never insert) a success payload; an earlier error row may already hold the key.
    """
    from datetime import datetime, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from src.repositories import insight_narrative_cache_repo  # noqa: PLC0415

    response = {
        "status": "success",
        "days": 7,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "positive_highlights": [
            "Average score held at 85 across the window.",
            "Auto-merge recovered on the second attempt for every blocked PR.",
        ],
        "focus_areas": [
            "Two PRs failed on unstable CI checks.",
            "One hardcoded credential finding is still open.",
        ],
        "key_metrics": [
            {"label": "Average score", "value": "85", "delta": "+45"},
            {"label": "Auto-merge success", "value": "33.3%", "delta": "-66.7"},
            {"label": "Analyses", "value": "1", "delta": None},
        ],
        "next_actions": [
            "Stabilise the flaky check before re-running auto-merge.",
            "Resolve the open security finding on src/app.py.",
        ],
    }
    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        insight_narrative_cache_repo.upsert(
            session, user_id=_E2E_USER_ID, days=7, language=language, response=response)
        # 🔴 되읽기는 «서비스가 읽는 그 함수» 로 한다 — 행이 생겨도 시간 창·언어가
        #    어긋나면 화면은 안 열리고 API 호출로 흘러간다.
        got = insight_narrative_cache_repo.get_fresh(
            session, user_id=_E2E_USER_ID, days=7, language=language)
    finally:
        session.close()
        engine.dispose()
    assert got is not None and got.get("status") == "success", (
        f"insight 캐시가 신선하지 않다: {got!r} — 이 상태면 성공 그리드가 안 열린다")
    return response


@contextlib.contextmanager
def insight_key_window():
    """insight 경로가 «키가 있는» 상태로 도는 창 — 이 창 밖에서는 원래대로 돌려놓는다.

    🔴 키를 세션 전역 env 로 넣지 않는다. 키가 있으면 `/repos/<repo>/insights` 의
       리포 내러티브도 깨어나 매 방문마다 실패 호출 + `claude_api_calls` 행을 쓴다
       (Grok `01a095b6` 이 내 「부작용 없음」 주장을 BROKEN 으로 깎았다).
       e2e 서버는 **같은 프로세스의 스레드**라 `settings` 를 잠시 바꾸면 그 창만 열린다.
    🔴 그럼에도 `ANTHROPIC_BASE_URL` 을 도달 불가 주소로 고정한다 — 캐시가 빗나가도
       호출이 **기계 밖으로 나가지 않는다**(`anthropic` SDK 가 이 env 를 읽는다).
    """
    from src.config import settings  # noqa: PLC0415

    prev_key, prev_base = settings.anthropic_api_key, os.environ.get("ANTHROPIC_BASE_URL")
    settings.anthropic_api_key = "e2e-dummy-not-a-real-key"
    os.environ["ANTHROPIC_BASE_URL"] = "http://127.0.0.1:1"
    try:
        yield
    finally:
        settings.anthropic_api_key = prev_key
        if prev_base is None:
            os.environ.pop("ANTHROPIC_BASE_URL", None)
        else:
            os.environ["ANTHROPIC_BASE_URL"] = prev_base


INSIGHT_HELD_CARDS = {
    "positive_highlights": ["Held narrative: scores stayed steady across the window."],
    "focus_areas": ["Held narrative: one recurring issue is still open."],
    "key_metrics": [{"label": "Average score", "value": "84", "delta": "+2"}],
    "next_actions": ["Held narrative: close the recurring issue."],
}


@contextlib.contextmanager
def insight_call_held(*, days: int = 7):
    """대시보드 인사이트의 Claude 호출이 «멈춰 있다가» 풀어 주면 정해진 서술을 돌려주는 창 — 풀기 함수를 넘긴다.

    대시보드 페이지는 캐시 미스에 자리(`pending`)만 그리고 htmx 가 `GET /dashboard/insight` 로 서술을 채운다
    (회고 원장 #1706 안 C). 이 창에서는 그 조각 요청의 Claude 호출이 풀기 전까지 멈춰 있어, 자리 상태와 채운 상태를
    차례로 잴 수 있다 — 시간에 기대지 않는다.
    🔴 바꿔 끼우는 것은 키(`insight_key_window`)와 Claude 호출(`_call_insight_claude_api`)뿐이다 — `pending` 판정 ·
       조각 경로 · 캐시 쓰기는 진짜 코드가 돈다. 네트워크는 나가지 않는다.
    🔴 그 창(`_E2E_USER_ID` · `days`)의 캐시 행을 모든 언어째 들어갈 때와 나올 때 지운다 — 앞선 방문이 남긴 성공 ·
       오류 행이 있으면 페이지가 자리 대신 그 행을 그린다.
    ⚠️ 앱 전역 상태다 — 순차 실행 전제(이 스위트가 그렇다).
    Holds the dashboard insight Claude call until released, so the placeholder and the swapped-in fragment
    can be measured in turn without timing. Only the key and the call are replaced.
    """
    from unittest import mock  # noqa: PLC0415

    from sqlalchemy import create_engine  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.repositories import insight_narrative_cache_repo as cache  # noqa: PLC0415
    from src.services import dashboard_service  # noqa: PLC0415

    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    engine = create_engine(f"sqlite:///{db_path}")
    make_session = sessionmaker(bind=engine)
    gate = threading.Event()

    def _clear() -> None:
        with make_session() as session:
            cache.invalidate(session, user_id=_E2E_USER_ID, days=days)

    async def _held_call(client, model, user_prompt, *, user_id=None):  # noqa: ARG001 — 원래 함수의 서명
        await asyncio.to_thread(gate.wait, 30)
        return json.dumps(INSIGHT_HELD_CARDS)

    _clear()
    try:
        with insight_key_window(), mock.patch.object(dashboard_service, "_call_insight_claude_api", _held_call):
            yield gate.set
    finally:
        gate.set()
        _clear()
        engine.dispose()


REPO_NARRATIVE_HELD_TEXT = "Held repo narrative: the fragment replaced the placeholder."


@contextlib.contextmanager
def repo_insight_call_held(full_name: str = "owner/testrepo", *, days: int = 30):
    """리포 인사이트 서술의 Claude 호출이 «멈춰 있다가» 풀어 주면 정해진 서술을 돌려주는 창 — 풀기 함수를 넘긴다.

    리포 인사이트 페이지도 캐시 미스에 자리(`pending`)만 그리고 htmx 가 `GET /repos/{name}/insights/narrative` 로
    서술을 채운다. 이 창에서는 그 조각 요청의 Claude 호출이 풀기 전까지 멈춰 있다 — 시간에 기대지 않는다.
    🔴 바꿔 끼우는 것은 키(`insight_key_window`)와 SDK 클라이언트 팩토리(`new_async_anthropic`)뿐이다 — `pending` 판정 ·
       조각 경로 · 응답 파싱 · 캐시 쓰기 · 비용 행은 진짜 코드가 돈다. 네트워크는 나가지 않는다.
    🔴 그 창(`_E2E_USER_ID` · 리포 · `days`)의 캐시 행을 모든 언어째 들어갈 때와 나올 때 지운다.
    ⚠️ 앱 전역 상태다 — 순차 실행 전제(이 스위트가 그렇다).
    Holds the repo narrative Claude call until released; only the key and the SDK client factory are replaced.
    """
    from types import SimpleNamespace  # noqa: PLC0415
    from unittest import mock  # noqa: PLC0415

    from sqlalchemy import create_engine  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.models.repository import Repository  # noqa: PLC0415
    from src.repositories import insight_narrative_cache_repo as cache  # noqa: PLC0415
    from src.services import repo_insight_service  # noqa: PLC0415

    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    engine = create_engine(f"sqlite:///{db_path}")
    make_session = sessionmaker(bind=engine)
    gate = threading.Event()
    with make_session() as session:
        key = {"user_id": _E2E_USER_ID, "days": days,
               "repo_id": session.query(Repository).filter_by(full_name=full_name).one().id}

    def _clear() -> None:
        with make_session() as session:
            cache.invalidate_repo(session, **key)

    class _HeldMessages:
        async def create(self, **_kwargs):
            await asyncio.to_thread(gate.wait, 30)
            block = SimpleNamespace(type="text", text=json.dumps({"text": REPO_NARRATIVE_HELD_TEXT}))
            return SimpleNamespace(content=[block], stop_reason="end_turn",
                                   usage=SimpleNamespace(input_tokens=0, output_tokens=0))

    class _HeldClient:
        messages = _HeldMessages()

        async def close(self) -> None:
            return None

    _clear()
    try:
        with insight_key_window(), mock.patch.object(
                repo_insight_service, "new_async_anthropic", lambda **_kwargs: _HeldClient()):
            yield gate.set
    finally:
        gate.set()
        _clear()
        engine.dispose()


# ── 리포 인사이트 서술의 «성공 카드» · «실패 줄» (#1639 W12 · repo_insights.html) ──────
#
# 🔴 서술은 키가 있어야 깨어나고(`settings.anthropic_api_key`) e2e 에는 키가 없다 — 그래서
#    서술 카드와 실패 줄은 e2e 에서 한 번도 그려진 적이 없다. `insight_key_window` 안에서
#    캐시 행으로 연다. 두 상태 모두 «쓰기 경로가 만드는 그 행» 이다:
#      성공 = `upsert_repo` — 호출이 성공한 뒤 서비스가 쓰는 행.
#      실패 = `record_error_repo` — 호출이 실패하면 서비스가 쓰는 행. 루프백 주소로 나간 호출은
#             `APIConnectionError` 로 끝난다. 부정 캐시 창(120 초) 안이면 다시 부르지 않고 같은
#             실패를 돌려준다.
# 🔴 성공 행 위에 `record_error_repo` 를 덮으면 오류 칸만 채워지고 성공 응답은 신선한 채 남는다 —
#    한 키로 두 상태를 차례로 열 수 없다. 상태마다 `days` 를 따로 쓰고, 들어갈 때 그 키를 비운다.
#    리포 화면은 기간을 화면 값(`src/constants.py::INSIGHT_DAYS_REPO`)으로 접는다 — 그 값 가운데서 고른다.
# 🔴 되읽기는 서비스가 읽는 그 함수로 한다(`get_fresh_repo` · `recent_error_repo`). 행이 있어도
#    언어·창이 어긋나면 캐시가 빗나가 호출로 흘러간다.
# Opens the narrative card and the failure line with the rows the write path itself produces, one
# `days` key per state (an error recorded over a fresh success row leaves the success served). The repo
# page snaps windows to its on-screen values, so the keys are picked among them.
REPO_NARRATIVE_DAYS = {"success": 7, "failed": 90}
REPO_NARRATIVE_TEXT = "e2e repo narrative: scores held steady while two recurring issues stay open."
REPO_NARRATIVE_ERROR = "APIConnectionError"


@contextlib.contextmanager
def repo_narrative_state(full_name: str, state: str, *, language: str = INSIGHT_LANGUAGE):
    """`full_name` 리포의 서술을 `state`(«success» · «failed») 로 여는 캐시 행 — 창이 끝나면 지운다.

    Seeds the narrative cache row that opens `state` for the repo and deletes it on exit.
    """
    from sqlalchemy import create_engine  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.models.repository import Repository  # noqa: PLC0415
    from src.repositories import insight_narrative_cache_repo as cache  # noqa: PLC0415

    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    days = REPO_NARRATIVE_DAYS[state]
    engine = create_engine(f"sqlite:///{db_path}")
    make_session = sessionmaker(bind=engine)
    key = None
    try:
        with make_session() as session:
            repo_id = session.query(Repository).filter_by(full_name=full_name).one().id
            key = {"user_id": _E2E_USER_ID, "repo_id": repo_id, "days": days}
            cache.invalidate_repo(session, **key)
            if state == "success":
                cache.upsert_repo(session, **key, language=language,
                                  response={"text": REPO_NARRATIVE_TEXT, "status": "success"})
                got = cache.get_fresh_repo(session, **key, language=language)
                assert got == {"text": REPO_NARRATIVE_TEXT, "status": "success"}, (
                    f"{full_name} 의 성공 캐시가 신선하지 않다: {got!r} — 서술 카드가 안 열린다")
            else:
                cache.record_error_repo(session, **key, language=language,
                                        error_type=REPO_NARRATIVE_ERROR)
                fresh = cache.get_fresh_repo(session, **key, language=language)
                recorded = cache.recent_error_repo(session, **key, language=language)
                assert fresh is None and recorded == REPO_NARRATIVE_ERROR, (
                    f"{full_name} 의 실패 행이 부정 캐시로 안 읽힌다: fresh={fresh!r} "
                    f"recorded={recorded!r} — 실패 줄이 안 열린다")
        yield days
    finally:
        if key is not None:
            with make_session() as session:
                cache.invalidate_repo(session, **key)
        engine.dispose()


def claude_api_call_count() -> int:
    """`claude_api_calls` 행 수 — 서술 시험이 «부르지 않았다» 를 되짚는 바닥.

    Row count of claude_api_calls: the floor that proves a narrative test made no call.
    """
    import sqlite3  # noqa: PLC0415

    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    with contextlib.closing(sqlite3.connect(db_path)) as conn:
        return conn.execute("SELECT count(*) FROM claude_api_calls").fetchone()[0]


@contextlib.contextmanager
def rls_catalog_double(*, force: bool = True, bypasses: bool = True,
                       matrix_missing: bool = False):
    """PG 카탈로그 실측 두 개를 **이 창 동안만** True 로 — «FORCE 는 걸렸는데 접속 role 이
    RLS 를 우회한다» 상태(Phase 3~4 사이의 거짓 안심 창)를 화면으로 띄운다.

    🔴 이것은 «앱이 못 내는 상태를 심는 것» 이 아니다. 그 상태는 **실 PostgreSQL 에서
       실재**하고 `tests/unit/migrations/test_0020_round_trip.py::
       test_migration_0041_force_round_trip_postgres` 가 pg 잡에서 두 값이 True 임을
       이미 실측한다. e2e 가 못 여는 이유는 SQLite 라 두 함수가 **카탈로그를 지어내지 않고
       False 를 돌려주기** 때문 — 방언 격차다. 그래서 «카탈로그 대역»(catalog double)이지
       상태 위조가 아니다(판단 근거: Grok `01a09d28`).
    🔴 반대로, 쓰기 경로가 **절대 만들지 않는** 모양(예: 신선한 insight 오류 캐시 행)은
       심지 않는다. 그 구분이 이 창을 허용하는 이유다.
    ⚠️ 앱 전역 상태다 — 순차 실행 전제(이 스위트가 그렇다).
    """
    from src.services import saas_service  # noqa: PLC0415

    names = ("_measure_force_applied", "_measure_connection_bypasses_rls")
    saved = {n: getattr(saas_service, n) for n in names}
    # 🔴 두 값을 **따로** 준다 — 네 조합이 다 필요하다. `force=True, bypasses=False` 는
    #    건강한 Phase 4(그래야 `:37` 의 «거짓» 팔에 도달한다)이고,
    #    `force=False, bypasses=True` 는 두 경고가 **배타** 임을 재는 유일한 조합이다
    #    (그 조합을 안 보면 `elif` 를 형제 `if` 로 바꿔도 아무 시험이 안 깨진다 —
    #    Grok `01a09d62`).
    setattr(saas_service, names[0], lambda _db: force)
    setattr(saas_service, names[1], lambda _db: bypasses)
    # 🔴 `matrix_missing` = 정책이 «빠진» 테이블이 한 줄 있는 상태. `_RLS_MATRIX` 는 지금
    #    13행 전부 `applied` 인 상수라 운영 데이터로는 안 나오지만, 템플릿은 그 상태를
    #    표시하려고 쓰였고 단위 렌더 시험이 이미 그것을 먹인다
    #    (`tests/unit/templates/test_admin_settings_i18n_render.py::_rls_ctx`).
    #    즉 «죽은 팔» 이 아니라 **아직 화면으로 안 재본 팔**이다 — 정책이 빠진 테이블이
    #    생기면 운영에서 그대로 나온다(Grok `01a09e0b` 이 내 «죽은 코드» 분류를 깎았다).
    saved_matrix = saas_service.rls_audit_matrix
    if matrix_missing:
        rows = [dict(r) for r in saved_matrix()]
        assert rows, "행이 비었다 — 한 줄을 «미적용» 으로 바꿀 수 없다"
        assert all(r["status"] == "applied" for r in rows), (
            f"이미 미적용 행이 있다 {[r for r in rows if r['status'] != 'applied'][:2]} — "
            "대역이 필요 없거나 전제가 바뀌었다")
        rows[-1]["status"] = "missing"
        saas_service.rls_audit_matrix = lambda: rows
    try:
        yield
    finally:
        for n, fn in saved.items():
            setattr(saas_service, n, fn)
        saas_service.rls_audit_matrix = saved_matrix


@contextlib.contextmanager
def acting_as(user_id: int, login: str = "e2e-other", display_name: str | None = None, **fields):
    """이 창 동안 `/dashboard` 가 **다른 사용자**로 돈다.

    🔴 `require_login` 을 갈아야 한다 — `/dashboard` 가 무는 것이 그것이다
       (`src/ui/routes/dashboard.py`). `get_current_user` 만 갈면 아무것도 안 바뀐다:
       `require_login` 은 그것을 **평범한 함수로** 부르므로 FastAPI override 가 안 탄다
       (Grok `01a09a3b` 이 내 계획의 이 대목을 잡았다). 템플릿의 nav 를 위해 둘 다 간다.
    `display_name` 을 안 주면 login 이다(GitHub 프로필 이름이 없는 사용자와 같다).
    `fields` 는 `CurrentUser` 의 나머지 필드(`is_telegram_connected` 등)다.
    ⚠️ 앱 전역 상태다 — 순차 실행 전제(이 스위트가 그렇다).
    """
    from src.auth.session import CurrentUser, get_current_user, require_login  # noqa: PLC0415
    from src.main import app  # noqa: PLC0415

    other = CurrentUser(id=user_id, github_login=login, email=f"{login}@test.com",
                        display_name=display_name or login, plaintext_token="gho_e2e_test_token",
                        **fields)
    saved = {k: app.dependency_overrides.get(k) for k in (require_login, get_current_user)}
    app.dependency_overrides[require_login] = lambda: other
    app.dependency_overrides[get_current_user] = lambda: other
    try:
        yield other
    finally:
        for key, prev in saved.items():
            if prev is None:
                app.dependency_overrides.pop(key, None)
            else:
                app.dependency_overrides[key] = prev


# ── 리포를 하나도 안 가진 사용자 ────────────────────────────────────────────
#
# 🔴 `?mode=insight` 의 `no_data`(dashboard.html:979)는 **분석이 0건**일 때만 나온다.
#    그 상태를 «신선한 캐시 행» 으로 위조할 수는 없다 — `record_error` 는 error 를
#    `expires_at=now` 로 적어 **절대 신선하지 않다**(앱이 못 내는 상태를 심는 셈).
# 🔴 소유 필터는 `Repository.user_id == me OR user_id IS NULL` 이라, NULL 소유 리포에
#    분석이 생기면 이 사용자도 그것을 본다. 지금 NULL 소유는 `owner/unclaimedrepo`
#    하나이고 분석이 없다 — 시험이 그 전제를 직접 단언한다(Grok `01a09a3b`).
EMPTY_USER_ID = 9001


def _seed_empty_user(db_path: str) -> int:
    """리포도 분석도 없는 사용자 한 명 → user_id."""
    from sqlalchemy import create_engine, text  # noqa: PLC0415

    engine = create_engine(f"sqlite:///{db_path}")
    try:
        with engine.connect() as conn:
            conn.execute(text(
                "INSERT OR IGNORE INTO users "
                "(id, github_id, github_login, github_access_token, email, display_name,"
                " created_at) VALUES (:id, :gid, :login, :token, :email, :name,"
                " datetime('now'))"
            ), {"id": EMPTY_USER_ID, "gid": EMPTY_USER_ID, "login": "e2e-empty",
                "token": "gho_e2e_empty", "email": "empty@test.com", "name": "E2E Empty"})
            conn.commit()
            owned = conn.execute(text(
                "SELECT COUNT(*) FROM repositories WHERE user_id = :uid"
            ), {"uid": EMPTY_USER_ID}).scalar()
            # 🔴 소유 필터가 `user_id == me OR user_id IS NULL` 이라, **NULL 소유 리포에
            #    분석이 하나라도 생기면** 이 사용자의 analysis_count 도 0 이 아니게 되고
            #    `?mode=insight` 는 `no_data` 가 아니라 `api_error` 로 간다. 그때 시험은
            #    red 가 되지만 이유가 멀다 — 여기서 바로 말한다.
            legacy = conn.execute(text(
                "SELECT COUNT(*) FROM analyses a JOIN repositories r ON r.id = a.repo_id"
                " WHERE r.user_id IS NULL"
            )).scalar()
        assert owned == 0, f"빈 사용자가 리포 {owned}개를 가졌다 — no_data 전제가 깨졌다"
        assert legacy == 0, (
            f"소유자 없는(user_id IS NULL) 리포에 분석이 {legacy}건 있다 — 모든 사용자가 "
            "그것을 보므로 «분석 0건» 사용자를 만들 수 없다. 그 분석을 소유자 있는 리포로 "
            "옮기거나, no_data 를 여는 다른 길을 찾아야 한다")
    finally:
        engine.dispose()
    return EMPTY_USER_ID


# ── delta 팔을 여는 전용 사용자 세 명 (#1639 · dashboard.html 564·1036·1153·1155) ──
#
# 🔴 그 다섯 노드는 전부 «부호» 를 묻는 elif 사슬이라, 팔을 다 열려면 **양수 · 음수 ·
#    정확히 0** 세 상태가 필요하다(뒤쪽 elif 의 «거짓» 팔은 앞 조건이 전부 거짓일 때만
#    도달한다 = delta == 0). 한 DB 에 세 상태를 동시에 두는 길은 **사용자를 나누는 것**뿐이다.
# 🔴 사용자 1 의 수치는 움직이지 않는다 — 소유 필터가 `user_id == me OR user_id IS NULL`
#    이라 새 사용자의 리포는 사용자 1 에게 안 보인다. 반대로 **NULL 소유 리포에는 아무것도
#    붙이지 않는다** — 그것은 모든 사용자에게 보인다(비용 서브쿼리도 마찬가지다,
#    `claude_api_cost_repo._owned_repo_ids_subquery`; Grok `01a09a3b` 이 이 대목을 정정했다).
# 🔴 창이 둘이다 — 점수는 `?days=N`, 비용은 **고정 30일**(`_kpi_cost`). 한 시각으로 둘을
#    채울 수 없어서 시험이 `?days=30` 으로 방문한다. 그러면 두 창이 겹친다:
#    현재 `[now-30d, now]` · 이전 `[now-60d, now-30d)`. 시드는 5일 전·45일 전에 둔다.
# 🔴 `score_unreliable` 은 server_default true 다 — 빠뜨리면 집계에서 통째로 빠진다.
DELTA_DAYS = 30
DELTA_USERS = {"mixed": 9101, "up": 9102, "down": 9103}
# {사용자: {리포 접미사: (이전 창 점수, 현재 창 점수)}} — 현재 점수가 등급을 정하고,
# 45 미만이면 F 라 «경고 리포» 가 된다(`dashboard.py:_REPORT_WARNING_GRADES`).
DELTA_REPO_SCORES = {
    "mixed": {"up": (20, 40), "down": (60, 30), "flat": (35, 35)},
    "up": {"even": (50, 50)},
    "down": {},
}
# {사용자: (이전 창 비용, 현재 창 비용)} — 셋 다 이전 창이 **비면 안 된다**(비면 delta 가
# None 이 되어 바깥 else 로 가고 elif 팔은 아예 평가되지 않는다).
DELTA_COSTS = {"mixed": (0.5, 0.5), "up": (0.5, 2.0), "down": (2.0, 0.5)}
# 🔴 `repo_insights.html:266`(`s.count > 1`)은 **같은 제안이 두 번 이상** 나와야 열린다.
#    `repo_ai_suggestions` 는 60자 prefix 로 묶고 `ai_review_status == "success"` 인
#    분석만 센다(`repo_insight_service.py`). 그래서 두 창의 분석에 **공통 제안 하나** 와
#    **각자 고유 제안 하나** 를 넣는다 — 전자가 «참» 팔(2회), 후자가 «거짓» 팔(1회)이다.
DELTA_SHARED_SUGGESTION = "e2e: 반복되는 제안 — 예외를 삼키지 말고 로그를 남기세요"
DELTA_UNIQUE_SUGGESTION = {"prev": "e2e: 이전 창에만 있는 제안 — 테스트를 추가하세요",
                           "cur": "e2e: 현재 창 A 의 제안 — 함수를 쪼개세요",
                           "cur2": "e2e: 현재 창 B 의 제안 — 상수를 이름으로 빼세요"}
# 30일 창 안에서 보이게 될 제안과 건수 — 시험이 이것과 대조한다.
DELTA_SUGGESTION_COUNTS = {
    DELTA_SHARED_SUGGESTION: 2,
    DELTA_UNIQUE_SUGGESTION["cur"]: 1,
    DELTA_UNIQUE_SUGGESTION["cur2"]: 1,
}


def delta_repo_name(kind: str, suffix: str) -> str:
    return f"owner/e2edelta-{kind}-{suffix}"


def expected_score_delta(kind: str, suffix: str) -> float:
    prev, cur = DELTA_REPO_SCORES[kind][suffix]
    return round(float(cur) - float(prev), 1)


def expected_avg_delta(kind: str) -> float | None:
    """그 사용자의 전역 평균 점수 delta — 분석 «건별» 평균이다(리포별 평균의 평균이 아니다)."""
    pairs = list(DELTA_REPO_SCORES[kind].values())
    if not pairs:
        return None
    cur = round(sum(c for _, c in pairs) / len(pairs), 1)
    prev = round(sum(p for p, _ in pairs) / len(pairs), 1)
    return round(cur - prev, 1)


def expected_cost_delta(kind: str) -> float:
    prev, cur = DELTA_COSTS[kind]
    return round(cur - prev, 6)


def _seed_delta_users(db_path: str) -> dict[str, int]:
    """세 사용자 + 각자의 리포·분석·비용 행 → {이름: user_id}."""
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.claude_api_call import ClaudeApiCall  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415
    from src.scorer.calculator import calculate_grade  # noqa: PLC0415

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    # 🔴 현재 창에 분석이 **둘** 필요하다 — `repo_ai_suggestions` 는 30일 창만 보므로
    #    이전 창 분석은 제안 집계에 안 들어간다. 같은 점수로 넣어 평균·delta 는 그대로 둔다.
    cur_at, cur2_at = now - timedelta(days=5), now - timedelta(days=6)
    prev_at = now - timedelta(days=45)
    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        for kind, uid in DELTA_USERS.items():
            session.execute(text(
                "INSERT OR IGNORE INTO users (id, github_id, github_login,"
                " github_access_token, email, display_name, created_at)"
                " VALUES (:id, :gid, :login, :tok, :mail, :name, datetime('now'))"
            ), {"id": uid, "gid": uid, "login": f"e2e-delta-{kind}",
                "tok": f"gho_e2e_delta_{kind}", "mail": f"delta-{kind}@test.com",
                "name": f"E2E delta {kind}"})
            for suffix, (prev_score, cur_score) in DELTA_REPO_SCORES[kind].items():
                name = delta_repo_name(kind, suffix)
                repo = session.query(Repository).filter_by(full_name=name).first()
                if repo is None:
                    repo = Repository(full_name=name, user_id=uid)
                    session.add(repo)
                    session.flush()
                for tag, score, at in (("prev", prev_score, prev_at),
                                       ("cur", cur_score, cur_at),
                                       ("cur2", cur_score, cur2_at)):
                    sha = f"delta-{kind}-{suffix}-{tag}"
                    if session.query(Analysis).filter_by(commit_sha=sha).first() is None:
                        session.add(Analysis(
                            repo_id=repo.id, commit_sha=sha,
                            commit_message=f"e2e delta {kind}/{suffix} {tag}",
                            score=score, grade=calculate_grade(score),
                            result={"summary": f"e2e delta {tag}", "issues": [],
                                    "ai_review_status": "success",
                                    "ai_suggestions": [DELTA_SHARED_SUGGESTION,
                                                       DELTA_UNIQUE_SUGGESTION[tag]]},
                            author_login="e2e-tester", score_unreliable=False,
                            created_at=at))
            prev_cost, cur_cost = DELTA_COSTS[kind]
            for tag, cost, at in (("prev", prev_cost, prev_at), ("cur", cur_cost, cur_at)):
                marker = f"e2e-delta-{kind}-{tag}"
                if session.query(ClaudeApiCall).filter_by(error_type=marker).first() is None:
                    # 🔴 `repo_id` 를 비운다 — NULL 소유 리포에 달면 모든 사용자에게 샌다.
                    session.add(ClaudeApiCall(
                        created_at=at, model="claude-haiku-4-5-20251001", status="success",
                        input_tokens=1, output_tokens=1, cost_usd=cost, duration_ms=1.0,
                        repo_id=None, user_id=uid, error_type=marker))
        session.commit()
        for kind, uid in DELTA_USERS.items():
            owned = session.query(Repository).filter_by(user_id=uid).count()
            assert owned == len(DELTA_REPO_SCORES[kind]), (
                f"{kind}: 리포 {owned}개 (기대 {len(DELTA_REPO_SCORES[kind])}) — "
                "시드가 어긋나면 부호가 바뀐다")
        # 🔴 제안 시드가 «두 팔» 을 열 수 있는지 못박는다 — 공통 제안이 없으면 `count > 1`
        #    팔이, 고유 제안이 없으면 그 «거짓» 팔이 안 열린다. 파생되지 않는 바닥이다.
        assert DELTA_SHARED_SUGGESTION not in DELTA_UNIQUE_SUGGESTION.values(), (
            "공통 제안과 고유 제안이 같다 — `:266` 의 두 팔이 갈라지지 않는다")
        assert len(set(DELTA_UNIQUE_SUGGESTION.values())) == 3, (
            "창마다 고유한 제안이 하나씩 있어야 «1회» 항목이 생긴다")
        assert len({s[:60] for s in
                    [DELTA_SHARED_SUGGESTION, *DELTA_UNIQUE_SUGGESTION.values()]}) == 4, (
            "60자 prefix 가 겹친다 — `repo_ai_suggestions` 가 그 단위로 묶으므로 "
            "겹치면 건수가 합쳐진다")
        assert set(DELTA_SUGGESTION_COUNTS.values()) == {1, 2}, (
            f"제안 건수가 {sorted(set(DELTA_SUGGESTION_COUNTS.values()))} — "
            "`repo_insights.html:266` 은 «2회 이상» 과 «1회» 가 **함께** 있어야 두 팔이 열린다")
        legacy = session.query(ClaudeApiCall).join(
            Repository, ClaudeApiCall.repo_id == Repository.id).filter(
            Repository.user_id.is_(None)).count()
        assert legacy == 0, (
            f"소유자 없는 리포에 비용 행이 {legacy}건 — 그 비용은 **모든** 사용자의 "
            "monthly_cost 에 들어가 이 시험의 부호를 무너뜨린다")
    finally:
        session.close()
        engine.dispose()
    return dict(DELTA_USERS)


@pytest.fixture(scope="session")
def delta_users(live_server):
    """delta 팔(+ · − · 정확히 0)을 여는 전용 사용자 세 명 → {이름: user_id}."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_delta_users(db_path)


@pytest.fixture(scope="session")
def empty_user(live_server):
    """리포가 없는 사용자 — `?mode=insight` 가 `no_data` 로 간다.

    🔴 **이름만큼 비어 있지 않다.** 리포 «목록» 을 만드는 `find_all_by_user` 는
       `user_id == me OR user_id IS NULL` 이라 이 사용자도 `owner/unclaimedrepo` 를
       본다 — `?mode=repos` 의 `total_repos` 는 0 이 아니다. 「분석이 0건」인 것은
       맞다(그것이 `no_data` 를 여는 조건이다). 사용량 모드의 `repo_count` 는
       `Repository.user_id == me` **직접** 이라 0 이 맞다.
    """
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_empty_user(db_path)


# ── 막 시작한 사용자의 리포 둘 (#1639 W12 · 분기 프로브 main `25ad2665`) ──────────
#
# 프로브가 «한 번도 안 그려졌다» 고 한 팔 가운데 새 표면을 내는 것들을 이 사용자가 연다:
# 첫 분석 상세(`analysis_detail.html` 추세 조건 거짓 — 차트와 Chart.js 스크립트가 빠진다) ·
# 점수가 하나도 기록 안 된 개요 카드(`overview.html` 의 `elif item.analysis_count`) ·
# repos 리포트 AI 제안(`dashboard.html` 의 `repo_report.ai_suggestions`) · 문제 파일 카드
# (`repo_insights.html` 의 `problem_files`) · 설정의 webhook 경고 배너와 텔레그램 «연결됨».
# 분석 0개 리포 상세는 `analysis_free_repo`(사용자 9105)가 이미 갖고 있다.
# 🔴 전용 사용자다 — 소유 필터가 `user_id == me OR user_id IS NULL` 이라 이 리포들은 사용자 1
#    에게 안 보인다(개요 카드 수 · KPI 그대로).
# 🔴 앱이 쓰는 모양으로 심는다 — 결과 JSON 은 운영 writer(`build_analysis_result_dict`)가 만들고,
#    점수·등급 NULL 여부는 파이프라인과 같은 규칙(`should_null_persist_score`)이 정한다. 손으로 쓴
#    부분집합은 `breakdown` 이 빠져 운영이 못 내는 화면(점수 상세 카드 없는 첫 분석)을 쟀다.
FRESH_USER_ID = 9201
FRESH_LOGIN = "e2e-fresh"
FRESH_FIRST_REPO = "owner/e2efresh-first"
FRESH_UNSCORED_REPO = "owner/e2efresh-unscored"
# 첫 리포에 등록된 훅 id — 설정 화면의 stale 판정(`_detect_stale_webhook`)은 id 가 있어야 돈다.
FRESH_WEBHOOK_ID = 920101
FRESH_SUGGESTION = "e2e: 첫 분석의 제안 — 함수 이름을 동사로 시작하세요"
FRESH_PROBLEM_FILE = "src/e2e_fresh/handler.py"


def _writer_analysis_fields(review, *, source: str = "push") -> dict:
    """분석 행의 열을 운영 writer 로 만든다 — 파이프라인 `_save_and_gate` 와 같은 순서 · 같은 식.

    채점(`calculate_score`) → 결과 dict(`build_analysis_result_dict`) → 점수·등급 NULL 저장 판정
    (`should_null_persist_score`) → 비용 열(리뷰어가 남긴 모델·토큰 — 실패 리뷰는 모델 None·토큰 0 이라 NULL).
    🔴 손으로 쓴 결과 JSON 은 운영이 못 내는 화면(점수 상세 카드 없는 첫 분석)을 쟀다.
    Analysis columns built through the production writer path, in the pipeline's order.
    """
    from src.scorer.calculator import calculate_score  # noqa: PLC0415
    from src.scorer.reliability import score_is_unreliable, should_null_persist_score  # noqa: PLC0415
    from src.worker.pipeline import build_analysis_result_dict  # noqa: PLC0415

    score_result = calculate_score([], review)
    result = build_analysis_result_dict(review, score_result, [], source=source)
    null = should_null_persist_score(result)
    return {
        "score": None if null else score_result.total,
        "grade": None if null else score_result.grade,
        "result": result,
        "score_unreliable": score_is_unreliable(result),
        "review_model": getattr(review, "used_model", None),
        "input_tokens": getattr(review, "input_tokens", None) or None,
        "output_tokens": getattr(review, "output_tokens", None) or None,
    }


def _recent_in_this_month():
    """어제 — 단 이번 달 안(매월 1일 UTC 에는 그달 1일 0시). 리포 상세의 «이번 달 비용» 창이 이 행을 센다."""
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return max(now - timedelta(days=1), now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))


def keep_fresh_analysis_in_this_month(db_path: str) -> bool:
    """«이번 달 비용» 팔의 전제를 요청 직전에 다시 세운다 — 첫 리뷰의 비용 기록이 지난달이면 이번 달로 옮긴다.

    `fresh_user` 는 세션 시작 때 한 번 «시드 시각의 이번 달» 에 심고, 리포 상세는 «요청 시각의 이번 달»
    (UTC 1일 0시부터)을 센다. 세션이 UTC 달 경계를 넘으면 그 행은 지난달이라 팔이 닫힌다. 옮겼으면 True.
    The session seed lands in the seed-time month; the page counts the request-time month. If the
    session crossed a UTC month boundary, move the first review's cost row into this month. True if moved.
    """
    from datetime import datetime, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine  # noqa: PLC0415
    from sqlalchemy.orm import Session  # noqa: PLC0415

    from src.models.claude_api_call import ClaudeApiCall  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415

    month_start = datetime.now(timezone.utc).replace(
        tzinfo=None, day=1, hour=0, minute=0, second=0, microsecond=0)
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        with Session(engine) as db:
            # 첫 리포의 리뷰 호출은 하나다(`_seed_fresh_user` 가 심는다) — 둘이면 `.one()` 이 멈춘다.
            row = db.query(ClaudeApiCall).join(Repository, ClaudeApiCall.repo_id == Repository.id).filter(
                Repository.full_name == FRESH_FIRST_REPO).one()
            if row.created_at >= month_start:
                return False
            row.created_at = _recent_in_this_month()
            db.commit()
            return True
    finally:
        engine.dispose()


def _seed_fresh_user(db_path: str) -> dict:
    """막 시작한 사용자 + 리포 둘(AI 리뷰 성공 분석 1 · 점수 없는 분석 1) → 좌표 dict."""
    from datetime import timedelta  # noqa: PLC0415

    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.analyzer.io.ai_review import AiReviewResult, _default_result  # noqa: PLC0415
    from src.config import settings  # noqa: PLC0415
    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.claude_api_call import ClaudeApiCall  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415
    from src.shared.claude_metrics import estimate_claude_cost_usd  # noqa: PLC0415

    at = _recent_in_this_month()
    reviews = {
        # AI 리뷰가 성공한 첫 분석 — 카테고리 피드백 다섯 칸과 제안·파일 피드백을 함께 낸다.
        # 성공 호출은 리뷰어가 쓴 모델과 토큰을 남긴다(파이프라인이 그 값을 비용 열로 옮긴다).
        FRESH_FIRST_REPO: AiReviewResult(
            used_model="claude-sonnet-5", input_tokens=3200, output_tokens=1400,
            commit_score=14, ai_score=16, test_score=8, summary="e2e: 첫 분석 요약",
            suggestions=[FRESH_SUGGESTION],
            commit_message_feedback="e2e: 커밋 메시지가 바꾼 이유를 말한다",
            code_quality_feedback="e2e: 함수가 짧고 이름이 분명하다",
            security_feedback="e2e: 입력 검증이 있다",
            direction_feedback="e2e: 구현 방향이 요구와 맞다",
            test_feedback="e2e: 경계값 시험이 하나 더 있으면 좋다",
            file_feedbacks=[{"file": FRESH_PROBLEM_FILE,
                             "issues": ["라인 3: 예외를 삼키지 말고 로그를 남기세요"]}]),
        # AI 호출이 예외로 끝난 분석 — 리뷰어의 실패 경로가 돌려주는 그 기본값이다.
        FRESH_UNSCORED_REPO: _default_result("api_error", error_type="APIConnectionError"),
    }
    seeds = {full_name: _writer_analysis_fields(review) for full_name, review in reviews.items()}
    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        session.execute(text(
            "INSERT OR IGNORE INTO users (id, github_id, github_login, github_access_token,"
            " email, display_name, telegram_user_id, created_at)"
            " VALUES (:id, :gid, :login, :tok, :mail, :name, :tg, datetime('now'))"
        ), {"id": FRESH_USER_ID, "gid": FRESH_USER_ID, "login": FRESH_LOGIN,
            "tok": "gho_e2e_fresh", "mail": f"{FRESH_LOGIN}@test.com", "name": "E2E Fresh",
            "tg": str(FRESH_USER_ID)})
        for full_name, fields in seeds.items():
            repo = session.query(Repository).filter_by(full_name=full_name).first()
            if repo is None:
                # 리포 행은 그 분석보다 먼저 생긴다(분석은 repo_id FK 로 리포 뒤에만 들어간다).
                repo = Repository(
                    full_name=full_name, user_id=FRESH_USER_ID, created_at=at - timedelta(hours=1),
                    webhook_id=FRESH_WEBHOOK_ID if full_name == FRESH_FIRST_REPO else None)
                session.add(repo)
                session.flush()
            sha = f"{full_name.split('/')[1]}-001"
            if session.query(Analysis).filter_by(commit_sha=sha).first() is None:
                session.add(Analysis(
                    repo_id=repo.id, commit_sha=sha, commit_message=f"e2e: {full_name} 첫 분석",
                    author_login=FRESH_LOGIN, created_at=at, **fields))
                if fields["input_tokens"]:
                    # 운영은 리뷰 호출마다 비용 행을 남긴다 — 리포 상세의 «이번 달 비용» 이 그것을 더한다.
                    used = {"model": fields["review_model"], "input_tokens": fields["input_tokens"],
                            "output_tokens": fields["output_tokens"]}
                    session.add(ClaudeApiCall(status="success", cost_usd=estimate_claude_cost_usd(**used),
                                              duration_ms=1.0, repo_id=repo.id, created_at=at, **used))
        session.commit()
        rows = {full_name: session.query(Analysis).join(Repository).filter(
                    Repository.full_name == full_name).all() for full_name in seeds}
        owned = session.query(Repository).filter_by(user_id=FRESH_USER_ID).count()
        shape = {name: [(a.score, a.grade, a.score_unreliable, a.input_tokens is not None) for a in got]
                 for name, got in rows.items()}
        first_id = rows[FRESH_FIRST_REPO][0].id if rows[FRESH_FIRST_REPO] else None
    finally:
        session.close()
        engine.dispose()
    # 🔴 팔을 여는 전제를 여기서 말한다 — 어긋나면 «재지 못한 초록» 대신 이유로 멈춘다.
    assert owned == 2, f"이 사용자의 리포가 {owned}개 — 다른 픽스처가 같은 사용자를 썼는지 볼 것"
    first = shape[FRESH_FIRST_REPO]
    assert (len(first) == 1 and first[0][0] is not None and first[0][1] and first[0][2:] == (False, True)
            and shape[FRESH_UNSCORED_REPO] == [(None, None, True, False)]), (
        f"분석 모양이 다르다 {shape!r} — 첫 리포는 점수·비용 열이 있는 분석이 «하나»(추세 차트 거짓 팔)여야 하고, "
        "점수 없는 리포는 점수·등급·비용 열 NULL 이어야 개요 카드가 «기록된 점수 없음» 으로 간다")
    return {"user_id": FRESH_USER_ID, "login": FRESH_LOGIN, "first_analysis_id": first_id}


@pytest.fixture(scope="session")
def fresh_user(live_server):
    """막 시작한 사용자 — 첫 분석만 있는 리포와 점수가 기록 안 된 리포를 가진다."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_fresh_user(db_path)


@contextlib.contextmanager
def stale_webhook_listing(hook_id: int = FRESH_WEBHOOK_ID):
    """이 창 동안 GitHub 훅 목록이 `check_suite` 를 구독하지 않은 옛 훅을 돌려준다.

    🔴 바꿔 끼우는 것은 GitHub 응답(`list_webhooks`)뿐이다 — stale 판정(`_detect_stale_webhook`)은
       진짜 코드가 돈다. 훅은 `check_suite` 가 `WEBHOOK_EVENTS` 에 들어가기 전에 등록된 모양이다.
    ⚠️ 앱 전역 상태다 — 순차 실행 전제(이 스위트가 그렇다).
    The GitHub hook listing returns a hook registered before `check_suite` was subscribed.
    """
    from unittest import mock  # noqa: PLC0415

    from src.github_client.repos import WEBHOOK_EVENTS  # noqa: PLC0415

    events = [e for e in WEBHOOK_EVENTS if e != "check_suite"]
    assert len(events) == len(WEBHOOK_EVENTS) - 1, (
        f"WEBHOOK_EVENTS 에 check_suite 가 없다({WEBHOOK_EVENTS!r}) — 옛 훅 모양을 못 만든다")

    async def _listing(token, repo_full_name):  # noqa: ARG001 — `list_webhooks` 서명
        return [{"id": hook_id, "events": events}]

    with mock.patch("src.ui.routes.settings.list_webhooks", _listing):
        yield


# ── 머지 이력이 쌓인 사용자 둘 (#1639 W12 «중간» · 분기 프로브 main `25ad2665`) ─────────────
#
# 머지 시도가 두 창에 걸쳐 쌓인 뒤에만 열리는 팔이다 — auto-merge KPI 의 증감 «▲»(`kpi__delta--up`)와
# «변화 없음»(`--flat`).
# 🔴 사용자 1 은 `_seed_merge_history` 가 «▼» 로 고정했고 다른 시험이 그 값을 단언한다 — 전용 사용자 둘에 심는다.
#    머지 시도는 «내 리포 또는 소유자 없는 리포» 로 걸러진다(`_apply_merge_attempt_user_filter`). 그래서 시드는
#    템플릿이 읽는 바로 그 함수(`auto_merge_kpi`)로 되읽어 값을 단언한다.
# 🔴 운영이 쓰는 모양으로 심는다 — 시도마다 그 PR 의 분석이 먼저 있고(게이트는 분석 저장 뒤에만 돈다),
#    리포에는 auto-merge 를 켠 설정 행이 있으며(없으면 기본값 auto_merge=False 라 시도 자체가 없다),
#    시도 행은 운영 writer(`log_merge_attempt`)가 쓴다. 시각만 그 창으로 옮긴다.
# 🔴 «알림은 있는데 열린 것 0» 보안 화면은 심지 않는다 — GitHub 에서 모두 닫히면 운영에서도 닿지만(회고 원장 L05
#    P1-35), 그 팔은 «최근 열린 alert» 이 빈 안내로 바뀌는 것뿐이라 단위(`test_dashboard_security.py`)가 맡는다.
# 🔴 머지 판정은 `success` 가 아니라 `_merge_attempt_states.is_merged(state, success)` 다.
SETTLED_UP_USER_ID = 9202
SETTLED_UP_LOGIN = "e2e-settled-up"
SETTLED_UP_REPO = "owner/e2esettled-up"
SETTLED_FLAT_USER_ID = 9203
SETTLED_FLAT_LOGIN = "e2e-settled-flat"
SETTLED_FLAT_REPO = "owner/e2esettled-flat"


def _seed_settled_users(db_path: str) -> dict:
    """머지 성공률이 오른 사용자(직전 창 0% → 현재 100%)와 그대로인 사용자(100% → 100%) → 좌표 dict."""
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.analyzer.io.ai_review import AiReviewResult  # noqa: PLC0415
    from src.config import settings  # noqa: PLC0415
    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.merge_attempt import MergeAttempt  # noqa: PLC0415
    from src.models.repo_config import RepoConfig  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415
    from src.services import dashboard_service  # noqa: PLC0415
    from src.shared import merge_metrics  # noqa: PLC0415

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cur_at, prev_at = now - timedelta(days=1), now - timedelta(days=10)
    # {리포: (사용자 id, 로그인, [(PR, success, 사유, state, 시각)])} — 창은 auto_merge_kpi 기본 7일.
    plan = {
        SETTLED_UP_REPO: (SETTLED_UP_USER_ID, SETTLED_UP_LOGIN, [
            (9301, False, "unstable_ci: state=unstable, merged=False", "legacy", prev_at),
            (9302, True, None, "direct_merged", cur_at)]),
        SETTLED_FLAT_REPO: (SETTLED_FLAT_USER_ID, SETTLED_FLAT_LOGIN, [
            (9311, True, None, "direct_merged", prev_at),
            (9312, True, None, "direct_merged", cur_at)]),
    }
    review = AiReviewResult(
        used_model="claude-sonnet-5", input_tokens=2100, output_tokens=900,
        commit_score=16, ai_score=17, test_score=8, summary="e2e: PR 리뷰",
        suggestions=["e2e: 실패 경로 시험을 하나 더 두세요"],
        commit_message_feedback="e2e: 이유가 드러난다", code_quality_feedback="e2e: 읽기 쉽다",
        security_feedback="e2e: 문제 없음", direction_feedback="e2e: 요구와 맞다",
        test_feedback="e2e: 경계값이 있다")
    fields = _writer_analysis_fields(review, source="pr")
    threshold = 75
    assert fields["score"] is not None and fields["score"] >= threshold, (
        f"PR 분석 점수 {fields['score']!r} 가 머지 기준 {threshold} 밑이다 — 운영 게이트는 그 PR 을 머지하려 하지 않는다")
    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        for full_name, (uid, login, attempts) in plan.items():
            session.execute(text(
                "INSERT OR IGNORE INTO users (id, github_id, github_login, github_access_token,"
                " email, display_name, created_at)"
                " VALUES (:id, :gid, :login, :tok, :mail, :name, datetime('now', '-12 days'))"
            ), {"id": uid, "gid": uid, "login": login, "tok": f"gho_{login}",
                "mail": f"{login}@test.com", "name": login})
            repo = session.query(Repository).filter_by(full_name=full_name).first()
            if repo is None:
                repo = Repository(full_name=full_name, user_id=uid, created_at=now - timedelta(days=11))
                session.add(repo)
                session.flush()
            if session.query(RepoConfig).filter_by(repo_full_name=full_name).first() is None:
                session.add(RepoConfig(repo_full_name=full_name, auto_merge=True, merge_threshold=threshold))
            session.commit()
            for pr, success, reason, state, at in attempts:
                if session.query(MergeAttempt).filter_by(repo_name=full_name, pr_number=pr).first() is not None:
                    continue
                # 그 PR 의 분석이 먼저 — 게이트는 분석을 저장한 뒤에만 돈다.
                analysis = Analysis(repo_id=repo.id, commit_sha=f"{full_name.split('/')[1]}-pr{pr}",
                                    commit_message=f"e2e: PR #{pr}", pr_number=pr, author_login=login,
                                    created_at=at - timedelta(minutes=2), **fields)
                session.add(analysis)
                session.commit()
                record = merge_metrics.log_merge_attempt(
                    session, analysis_id=analysis.id, repo_name=full_name, pr_number=pr,
                    score=analysis.score, threshold=threshold, success=success, reason=reason, state=state)
                assert record is not None, f"PR #{pr} 머지 시도 기록이 실패했다(log_merge_attempt → None)"
                # 운영에서 이 행은 그 시각에 쓰였다 — 창을 맞추려 시각만 옮긴다.
                record.attempted_at = at
                session.commit()
        # 🔴 되읽기는 «템플릿이 읽는 바로 그 함수» 로 한다 — 행 수만 세면 소유 필터나 창이 어긋나도 초록이다.
        up = dashboard_service.auto_merge_kpi(session, days=7, user_id=SETTLED_UP_USER_ID)
        flat = dashboard_service.auto_merge_kpi(session, days=7, user_id=SETTLED_FLAT_USER_ID)
        pairs = (session.query(MergeAttempt, Analysis).join(Analysis, MergeAttempt.analysis_id == Analysis.id)
                 .filter(MergeAttempt.repo_name.in_(list(plan))).all())
        out_of_order = [m.pr_number for m, a in pairs
                        if not (a.pr_number == m.pr_number and a.created_at < m.attempted_at)]
        configs = {c.repo_full_name: c.auto_merge for c in
                   session.query(RepoConfig).filter(RepoConfig.repo_full_name.in_(list(plan)))}
    finally:
        session.close()
        engine.dispose()
    # 🔴 운영 모양 — 시도마다 그 PR 의 분석이 먼저 있고, 그 리포는 auto-merge 가 켜져 있다.
    assert len(pairs) == 4 and not out_of_order, (
        f"머지 시도 {len(pairs)}건 · 분석과 PR·시각이 어긋난 시도 {out_of_order} — 게이트는 그 PR 분석을 저장한 뒤에만 돈다")
    assert configs == {name: True for name in plan}, (
        f"auto-merge 설정 {configs!r} — 설정이 꺼져 있으면 운영은 머지를 시도하지 않는다")
    assert up["delta"] is not None and up["delta"] > 0, (
        f"오른 사용자의 auto-merge delta 가 {up['delta']!r} — ▲ 팔이 닫힌 채다(창 · 소유 필터 확인)")
    assert flat["delta"] == 0, (
        f"그대로인 사용자의 auto-merge delta 가 {flat['delta']!r} — «변화 없음» 팔이 닫힌 채다")
    return {"up": (SETTLED_UP_USER_ID, SETTLED_UP_LOGIN), "flat": (SETTLED_FLAT_USER_ID, SETTLED_FLAT_LOGIN)}


@pytest.fixture(scope="session")
def settled_users(live_server):
    """머지 시도가 두 창에 쌓인 사용자 둘(auto-merge 증감 ▲ · 변화 없음)."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_settled_users(db_path)


# ── 오래 쓴 사용자 (#1639 W12 «낮음» · 분기 프로브 main `25ad2665`) ─────────────
#
# 피드백을 기준(`feedback_status` 의 threshold 10)만큼 남겨 대시보드의 피드백 CTA 가 사라진 사용자.
# 그 리포는 예전에 고정한 리뷰 모델이 카탈로그(`CLAUDE_MODELS`)에서 빠졌다 — 설정 화면이 그 값을
# «내린 모델» 선택지로 보여 준다(`settings.html` 의 저장값 보존). 내린 모델은 요율만 남은
# `CLAUDE_RETIRED_MODEL_PRICING` 의 id 다(설정을 안 바꾼 리포는 지금도 그 모델로 리뷰를 받는다).
# 🔴 피드백은 «내 리포 또는 소유자 없는 리포» 로 센다 — 시드는 템플릿이 읽는 `feedback_status` 로 되읽는다.
BUSY_USER_ID = 9204
BUSY_LOGIN = "e2e-busy"
BUSY_REPO = "owner/e2ebusy"
BUSY_RETIRED_MODEL = "claude-sonnet-4-6"


def _seed_busy_user(db_path: str) -> dict:
    """피드백 10건을 남긴 사용자 + 내린 모델을 고정한 리포 → 좌표 dict."""
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.analyzer.io.ai_review import AiReviewResult  # noqa: PLC0415
    from src.constants import CLAUDE_MODELS, CLAUDE_RETIRED_MODEL_PRICING  # noqa: PLC0415
    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.analysis_feedback import AnalysisFeedback  # noqa: PLC0415
    from src.models.repo_config import RepoConfig  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415
    from src.services import dashboard_service  # noqa: PLC0415

    assert BUSY_RETIRED_MODEL in CLAUDE_RETIRED_MODEL_PRICING and \
        BUSY_RETIRED_MODEL not in {m["id"] for m in CLAUDE_MODELS}, (
        f"{BUSY_RETIRED_MODEL} 이 «내린 모델» 이 아니다 — 카탈로그에 있거나 요율이 없다")
    threshold = 10
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    # 고정한 모델로 리뷰를 받았다 — 리뷰어가 그 모델 id 를 남긴다.
    fields = _writer_analysis_fields(AiReviewResult(
        used_model=BUSY_RETIRED_MODEL, input_tokens=1800, output_tokens=700,
        commit_score=15, ai_score=16, test_score=7, summary="e2e: 꾸준히 쓴 리포의 리뷰",
        suggestions=["e2e: 오류 경로를 기록하세요"], commit_message_feedback="e2e: 분명하다",
        code_quality_feedback="e2e: 읽기 쉽다", security_feedback="e2e: 문제 없음",
        direction_feedback="e2e: 요구와 맞다", test_feedback="e2e: 경계값이 있다"))
    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        session.execute(text(
            "INSERT OR IGNORE INTO users (id, github_id, github_login, github_access_token,"
            " email, display_name, created_at)"
            " VALUES (:id, :gid, :login, :tok, :mail, :name, datetime('now', '-40 days'))"
        ), {"id": BUSY_USER_ID, "gid": BUSY_USER_ID, "login": BUSY_LOGIN, "tok": "gho_e2e_busy",
            "mail": f"{BUSY_LOGIN}@test.com", "name": "E2E Busy"})
        repo = session.query(Repository).filter_by(full_name=BUSY_REPO).first()
        if repo is None:
            repo = Repository(full_name=BUSY_REPO, user_id=BUSY_USER_ID, created_at=now - timedelta(days=35))
            session.add(repo)
            session.flush()
        if session.query(RepoConfig).filter_by(repo_full_name=BUSY_REPO).first() is None:
            session.add(RepoConfig(repo_full_name=BUSY_REPO, review_model=BUSY_RETIRED_MODEL))
        for i in range(threshold):
            sha = f"e2ebusy-{i:03d}"
            analysis = session.query(Analysis).filter_by(commit_sha=sha).first()
            if analysis is None:
                analysis = Analysis(repo_id=repo.id, commit_sha=sha, commit_message=f"e2e: 변경 {i}",
                                    author_login=BUSY_LOGIN, created_at=now - timedelta(days=threshold - i),
                                    **fields)
                session.add(analysis)
                session.flush()
            if session.query(AnalysisFeedback).filter_by(
                    analysis_id=analysis.id, user_id=BUSY_USER_ID).first() is None:
                session.add(AnalysisFeedback(analysis_id=analysis.id, user_id=BUSY_USER_ID,
                                             thumbs=1 if i % 3 else -1,
                                             created_at=analysis.created_at + timedelta(hours=1)))
        session.commit()
        status = dashboard_service.feedback_status(session, user_id=BUSY_USER_ID)
        pinned = session.query(RepoConfig).filter_by(repo_full_name=BUSY_REPO).one().review_model
    finally:
        session.close()
        engine.dispose()
    assert status["count"] >= threshold and status["show_cta"] is False, (
        f"피드백 {status['count']}건 · show_cta={status['show_cta']!r} — 기준 {threshold}건을 넘어야 CTA 가 사라진다")
    assert pinned == BUSY_RETIRED_MODEL, f"리포 고정 모델이 {pinned!r} — «내린 모델» 선택지가 안 열린다"
    return {"user": (BUSY_USER_ID, BUSY_LOGIN), "repo": BUSY_REPO, "retired_model": BUSY_RETIRED_MODEL}


@pytest.fixture(scope="session")
def busy_user(live_server):
    """피드백 10건을 남긴 사용자 + 내린 모델을 고정한 리포."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_busy_user(db_path)


@pytest.fixture
def insight_success(live_server, seeded_analysis):
    """insight 성공 그리드가 열린 상태 — **이 시험 동안만** API 키를 켠다."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    payload = _seed_insight_success_cache(db_path)
    with insight_key_window():
        yield payload


@pytest.fixture(scope="session")
def absence_analysis(live_server, gated_settings_repo):
    """점수 NULL · 위치 없는 이슈를 가진 분석 id."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_absence_analysis(db_path)


@pytest.fixture(scope="session")
def gated_settings_repo(live_server):
    """`auto_merge=True`·`approve_mode='semi-auto'` 인 리포 — 숨은 게이트 블록이 열린다."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    _seed_repo(live_server, db_path)
    return _seed_gated_repo(db_path)


@pytest.fixture(scope="session")
def graded_analyses(live_server):
    """등급 A~F 분석을 심고 {등급: id} 를 돌려준다."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    _seed_repo(live_server, db_path)
    return _seed_graded_analyses(db_path)


@pytest.fixture(scope="session")
def seeded_analysis(live_server):
    """owner/testrepo + Analysis 레코드를 삽입하고 analysis_id를 반환하는 session fixture.
    Seeds owner/testrepo repo and Analysis record; returns analysis_id (session-scoped).
    """
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    _seed_repo(live_server, db_path)
    return _seed_analysis(db_path)


def _seed_paginated_history(db_path: str, count: int = 25, base: str = "now") -> int:
    """`PAGE_SIZE`(20)를 넘기는 점수 있는 분석 이력 — owner/testrepo 표에 페이지 버튼이 그려진다.

    고정 SHA 에 `INSERT OR IGNORE` 라 몇 번 불러도 한 벌이다. `base` 는 SQLite 시각 값
    (기본 `'now'`)이다 — 시각을 고정해 재는 시험이 넘긴다.
    `base` is an SQLite time value (default `'now'`); tests pin it to measure a fixed hour.
    """
    from sqlalchemy import create_engine, text  # noqa: PLC0415

    from src.scorer.reliability import score_is_unreliable  # noqa: PLC0415
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT id FROM repositories WHERE full_name='owner/testrepo'"
        )).fetchone()
        if row is None:
            raise RuntimeError("_seed_repo must run before _seed_paginated_history")
        repo_id = row[0]
        result = {"summary": "page"}
        # 🔴 «오늘»(UTC)과 겹치지 않게 25~49시간 전에 둔다. repos 추세는 UTC 날짜가 2개 이상일 때만
        #    차트를 그린다 — 이 25건이 «지금» 시드와 다른 날짜에 있어 언제 돌아도 2개 이상이다
        #    (시각 스윕 = test_repos_mode).
        # Keep these 25-49h back, off the current UTC day, so the repos trend always has a second
        # date beside the "now" seeds and its chart renders at any hour.
        for i in range(count):
            conn.execute(text("""
                INSERT OR IGNORE INTO analyses
                    (repo_id, commit_sha, commit_message, score, grade, result, author_login,
                     score_unreliable, created_at)
                VALUES
                    (:rid, :sha, :msg, :score, 'B', :res, 'e2e-tester',
                     :unrel, datetime(:base, :delta))
            """), {"rid": repo_id, "sha": f"page-sha-{i:03d}", "msg": f"feat: page seed {i}",
                   "score": 60 + (i * 7) % 35, "res": json.dumps(result),
                   "base": base, "delta": f"-{count - i + 24} hours",
                   "unrel": score_is_unreliable(result)})
        conn.commit()
    engine.dispose()
    return count


@pytest.fixture(scope="session")
def paginated_history(live_server):
    """owner/testrepo 에 페이지 버튼이 그려지는 분석 이력(25건) — 재렌더·hover 시험이 공유한다."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    _seed_repo(live_server, db_path)
    return _seed_paginated_history(db_path)


# ── skip 집합 게이트 (backlog R58 → 회고 2026-09-07 D) ──────────────────────
#
# 🔴 **수집 건수 baseline 만으로는 전건 skip 을 못 막는다.** `scripts/check_e2e_scope.py`
# 가 수집 건수를 확인해도, 그것이 전부 skip 되면 pytest 는 **exit 0** 이다 —
# `pytest.mark.skip`·`skipif`·픽스처 skip 어느 경로든 결말이 같다. 실제로 이 스위트는
# `live_server` 가 전건 skip 을 유발해 **앱이 부팅 못 해도 CI 초록**이었다(뮤테이션 실측).
#
# 🔴 종전 처방(통과 건수 **하한**)은 그 자체가 같은 부류의 결함이었다. 하한은 손으로 적은
# 상수라 스위트가 자라도 따라가지 않는다 — 실측: 수집이 122→200 으로 는 동안 CI 는
# `--e2e-min-passed=100` 에 머물러 **절반이 조용히 skip 돼도 초록**인 상태였다(분해능
# 82%→50%). 여유 칸(budget)을 둔 파생값도 같은 결함을 다시 만든다.
#
# 그래서 숫자가 아니라 **집합**으로 판정한다: 관측된 skip 노드 집합이 커밋된
# `e2e/SKIP_ALLOWLIST` 와 **양방향으로** 일치해야 한다. 목록 밖 skip 이 생기면 red,
# 목록에 있는데 skip 되지 않아도 red(낡은 예외는 다음 사람에게 거짓을 가르친다).
# 이 관용구의 정본은 `scripts/check_lint_js_nonvacuous.py` 의 커밋된 justified 집합이다.
#
# opt-in(`--e2e-strict-skips`)이라 로컬 부분 실행(`-k`)에는 영향이 없고, CI 만 건다.
# 🔴 값을 받지 않는 **불리언 플래그**다 — `=N` 형태면 `=0` 으로 조용히 끌 수 있고,
# CI 배선을 부분문자열로 재던 가드가 그것을 통과시켰다.
#
# A collection baseline cannot stop mass-skip, and a hand-written pass floor rots as the
# suite grows. Gate on the skip *set* against a committed allowlist, both directions.

_SKIP_ALLOWLIST = Path(__file__).resolve().parent / "SKIP_ALLOWLIST"


def _allowed_skips() -> set[str] | None:
    """커밋된 정당 skip 집합 — 파일이 없거나 못 읽으면 None(판정 불가)."""
    try:
        raw = _SKIP_ALLOWLIST.read_text(encoding="utf-8")
    except OSError:
        return None
    out = set()
    for line in raw.splitlines():
        entry = line.split("#", 1)[0].strip()
        if entry:
            out.add(entry)
    return out


def pytest_addoption(parser):
    parser.addoption(
        "--e2e-strict-skips", action="store_true",
        help="skip 집합이 e2e/SKIP_ALLOWLIST 와 다르면 세션을 실패시킨다(공허화 차단).",
    )
    parser.addoption("--e2e-shard", default=None, metavar="N/전체",
                     help="모은 시험을 차례로 나눠 N번째 몫만 돌린다(1부터).")
    parser.addoption("--e2e-shard-report", default=None, metavar="경로",
                     help="모은 시험과 실제로 돈 시험을 JSON 으로 남긴다 — scripts/e2e_shards.py 가 합쳐 잰다.")


def _parse_shard(raw: str) -> tuple[int, int]:
    """`N/전체` — 꼴이 틀리면 멈춘다(전부 돌거나 0건 도는 쪽으로 흘리지 않는다) / malformed stops the run."""
    match = re.fullmatch(r"([1-9][0-9]*)/([1-9][0-9]*)", raw)
    if not match or int(match[1]) > int(match[2]):
        raise pytest.UsageError(f"--e2e-shard 는 1/3 꼴이고 N 은 전체 이하여야 한다: {raw!r}")
    return int(match[1]), int(match[2])


def _node(item) -> str:
    return item.nodeid.replace("\\", "/")


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """시험을 차례로 하나씩 나눠 담는다 — 느린 시험이 몰린 파일도 샤드마다 고르게 갈린다.
    Deal the collected tests out one by one, so a slow file is spread across the shards."""
    config.e2e_collected = [_node(item) for item in items]
    raw = config.getoption("--e2e-shard")
    if raw is None:
        return
    shard, total = _parse_shard(raw)
    kept = items[shard - 1::total]
    if not kept:
        raise pytest.UsageError(f"--e2e-shard={raw}: 이 몫에 시험이 없다(모은 시험 {len(items)}건)")
    chosen = set(map(id, kept))
    config.hook.pytest_deselected(items=[item for item in items if id(item) not in chosen])
    items[:] = kept


def _write_shard_report(session, reporter) -> None:
    """모은 시험과 결과가 나온 시험을 남긴다 / write what was collected and what produced a result."""
    path = session.config.getoption("--e2e-shard-report")
    if not path:
        return
    shard, total = _parse_shard(session.config.getoption("--e2e-shard") or "1/1")
    ran = {_node(report) for kind in ("passed", "failed", "skipped", "error", "xfailed", "xpassed")
           for report in reporter.stats.get(kind, []) if hasattr(report, "nodeid")}
    Path(path).write_text(json.dumps({
        "shard": shard, "of": total, "collected": getattr(session.config, "e2e_collected", []), "ran": sorted(ran),
    }, ensure_ascii=False), encoding="utf-8")


def pytest_sessionfinish(session, exitstatus):  # noqa: ARG001
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        _write_shard_report(session, reporter)
    if not session.config.getoption("--e2e-strict-skips"):
        return
    if reporter is None:
        return

    def fail(msg: str) -> None:
        reporter.write_line(msg, red=True)
        session.exitstatus = 1

    allowed = _allowed_skips()
    if allowed is None:
        # 🔴 못 재면 초록이 아니라 red 다 — 목록이 사라지면 게이트가 통째로 사라진다.
        fail(f"e2e skip allowlist 를 읽지 못했다 ({_SKIP_ALLOWLIST}) — 판정 불가라 red 다.")
        return

    # xfail 도 skip 과 같이 센다 — 깨진 시험을 초록으로 만든다 / xfail counts like a skip: it turns a broken test green
    observed = {r.nodeid.replace("\\", "/") for kind in ("skipped", "xfailed", "xpassed")
                for r in reporter.stats.get(kind, [])}
    collected = {i.nodeid.replace("\\", "/") for i in getattr(session, "items", [])}
    unexpected = sorted(observed - allowed)
    # 🔴 stale 은 «이번에 수집된» 것만 본다 — `-k` 로 걸러진 항목까지 세면 부분 실행이
    #    거짓 red 가 된다. 목록에 있는데 **아예 사라진** 시험은 이 축이 아니라
    #    `test_skip_allowlist_is_committed_and_matches_the_measured_skip` 이 잡는다
    #    (파일·함수 실재를 정적으로 확인한다). 두 축이 겹치지 않게 나눈다.
    stale = sorted((allowed & collected) - observed)
    if unexpected:
        fail("e2e 에서 허용되지 않은 skip {}건 — 수집은 됐으나 검증되지 않았다:\n  {}".format(
            len(unexpected), "\n  ".join(unexpected)))
    if stale:
        fail("e2e/SKIP_ALLOWLIST 가 낡았다 — 이제 skip 되지 않는 항목 {}건, 지워라:\n  {}".format(
            len(stale), "\n  ".join(stale)))


# ── admin 도달 · 외부 이동 방지 (#1639 W10) ───────────────────────────────────
#
# 🔴 이 두 개는 «관용구» 다. 한 파일에만 있으면 다음 프로브가 같은 실수를 반복한다 —
#    실제로 admin 세션 쿠키 없이 `/admin/*` 을 연 프로브가 **github.com 을 72조합 측정**
#    하고, GitHub 로그인 페이지의 결함(이름 없는 아이콘 버튼 30·작은 타깃 37·중복 id 4)을
#    이 앱의 결함으로 집계했다. 남의 DOM 을 우리 것으로 적는 것이 가장 나쁜 오측이다.

def admin_session_cookie(user_id: int = 1) -> dict:
    """실제 서명 세션 쿠키 — `/admin/*` 을 여는 «유일한» 방법.

    🔴 의존성 override 로는 안 된다. `require_admin` 은 `require_login` 을 의존성이
    아니라 «평범한 함수» 로 부르기 때문에(`src/auth/session.py`), conftest 의
    `dependency_overrides[require_login]` 이 그 경로에는 적용되지 않는다.
    진짜 세션을 만들어 kill-switch → require_login → email allow-list 사슬을 그대로 태운다.

    🔴 비밀키를 여기 복제하지 않는다 — `live_server` 가 세운 값을 그대로 읽는다.
    복제하면 그 값을 바꾼 날 조용히 302 로 흘러간다.
    """
    import base64  # noqa: PLC0415
    import json as _json  # noqa: PLC0415

    import itsdangerous  # noqa: PLC0415
    secret = os.environ["SESSION_SECRET"]
    data = base64.b64encode(_json.dumps({"user_id": user_id}).encode())
    value = itsdangerous.TimestampSigner(secret).sign(data).decode()
    return {"name": "session", "value": value, "domain": "localhost", "path": "/"}


def _assert_still_on_our_app(page, path: str, resp=None) -> None:
    """🔴 «우리 앱을 재고 있는가» 를 먼저 확인한다 — 세 축을 다 본다.

    호스트만 보면 안 된다: 403/503 오류 페이지도 localhost 다(fail-open). 상태와
    «우리 마크업» 을 함께 봐야 「열렸다」가 「그 화면이다」가 된다.
    """
    assert "localhost" in page.url or "127.0.0.1" in page.url, (
        f"{path} 가 렌더되지 않고 {page.url[:70]} 로 이동했다 — "
        "인가 사슬이 막았다(세션 쿠키·SAAS_ADMIN_EMAILS 확인). 이 상태로 측정하면 "
        "«남의 페이지» 를 이 앱의 결함으로 적게 된다")
    if resp is not None:
        assert resp.status == 200, f"{path} status={resp.status} — 오류 페이지를 재고 있다"
    assert page.locator("nav").count() > 0, (
        f"{path} 에 우리 `nav` 가 없다 — localhost 이지만 우리 화면이 아니다")


def apply_theme(page, theme: str) -> None:
    """테마를 걸고 «실제로 걸렸는지» 확인한다 — 네 갈래가 같은 화면이 되지 않도록.

    🔴 `applyTheme` 은 모르는 이름을 **조용히 `dark` 로 되돌린다**(`base.html:770-771`).
       확인하지 않으면 `@parametrize("theme", [...4개...])` 가 같은 화면을 네 번 재고도
       초록이다 — 「안 쟀음」과 「통과」가 구별되지 않는다.
    🔴 실측(2026-09-12): 5개 경로 × 4테마가 **전부 서로 다른 팔레트**(4/4 고유)이고
       `data-theme` 도 일치했다. 즉 지금은 결함이 아니라 **그 상태를 유지시키는 장치**다.
       테마 목록이 바뀌는 날 이 단언이 유일한 관측자가 된다.

    🔴 **랜딩은 다른 길이다.** `landing.html` 은 `base.html` 을 상속하지 않아 `applyTheme`
       이 없고, 자기 스크립트가 **로드 시점에** `localStorage['sca-theme']` 를 읽어
       `<body data-theme>` 에 건다(`landing.html` 하단 초기화 스크립트). 그래서 저장하고
       다시 불러온 뒤 `body` 쪽을 확인한다. 두 길을 여기 한 곳에 둔다 — 시험이 각자
       테마를 거는 순간 「네 테마가 같은 화면」이 조용히 돌아온다.

    Applies the theme and verifies it stuck; an unknown name silently falls back to dark,
    which would make a four-theme parametrisation measure one screen four times.
    The landing page has no `applyTheme`: it reads localStorage at load and themes `<body>`.
    """
    if page.evaluate("() => typeof applyTheme === 'function'"):
        page.evaluate("(t) => applyTheme(t)", theme)
        applied = page.evaluate("() => document.documentElement.dataset.theme")
        where = "documentElement"
    else:
        page.evaluate("(t) => localStorage.setItem('sca-theme', t)", theme)
        page.reload()
        applied = page.evaluate("() => document.body.dataset.theme")
        where = "body(랜딩)"
    assert applied == theme, (
        f"테마가 {applied!r} 로 걸렸다({where}) — {theme!r} 을 재려 했는데 다른 화면을 "
        "잰다 (`applyTheme` 이 모르는 이름을 dark 로 되돌렸는지 볼 것)")


@pytest.fixture
def admin_page(seeded_page):
    """🔴 admin 화면을 여는 «유일한» 관용구 — 세션 쿠키가 붙은 페이지.

    이 픽스처를 쓰지 않고 `/admin/*` 을 열면 GitHub OAuth 로 나가고, 그 페이지를 재게 된다
    (실측: 프로브 72조합이 github.com 을 쟀다). 쿠키를 손으로 만들지 말 것.
    """
    seeded_page.context.add_cookies([admin_session_cookie()])
    return seeded_page


@pytest.fixture
def assert_still_on_our_app():
    """🔴 «우리 앱을 재고 있는가» 판정을 픽스처로 준다.

    conftest 의 함수는 시험 파일에서 직접 import 할 수 없다(pytest 는 conftest 를
    모듈로 노출하지 않는다). 픽스처로 주면 «쓰지 않으면 눈에 띈다» — 정의만 있고
    아무도 안 쓰는 헬퍼가 되는 것을 막는다(Grok `01a08b4a` 가 그 상태를 지적했다).
    """
    return _assert_still_on_our_app


# ── 점수 정합도 표를 «채우는» 피드백 (#1639 · overview.html:366) ──────────────
#
# 🔴 `{% for range_name, data in calibration.items() %}{% if data.count > 0 %}` 는
#    양쪽 팔 모두 미관측이었다 — e2e 에 피드백이 **0건**이라 다섯 구간이 전부 0 이었고,
#    그러면 «참» 팔은 물론 «거짓» 팔도… 는 아니다. 거짓 팔은 돌았어야 한다.
#    실제로는 로그인 사용자의 `/` 만 이 표를 그리는데 e2e 의 `/` 방문이 그 표까지
#    내려가 본 적이 없었다(첫 화면 아래).
# 🔴 등급 시드가 다섯 구간을 **전부** 덮는다(95·82·68·52·30). 그래서 둘에만 심는다 —
#    다섯 다 심으면 «거짓» 팔(count == 0)이 영영 안 열린다.
# 🔴 피드백은 (analysis_id, user_id) 유니크다. 한 분석에 둘을 달려면 사용자가 둘 있어야
#    한다 — `EMPTY_USER_ID` 를 빌린다(그 사용자는 리포가 없어야 하고, 피드백은 리포를
#    만들지 않는다).
CALIBRATION_SEED = {"A": ((1, +1), (EMPTY_USER_ID, -1)), "F": ((1, +1),)}


def _seed_calibration_feedback(db_path: str, graded: dict[str, int]) -> dict[str, dict]:
    """등급 A·F 분석에 피드백을 달고 → {구간 이름: {"count": n, "up_ratio": r}}.

    돌려주는 것은 **화면이 그려야 할 값**이다. 시험은 이것과 대조한다.
    """
    from sqlalchemy import create_engine, text  # noqa: PLC0415

    ranges = (("0-44", 0, 44), ("45-59", 45, 59), ("60-74", 60, 74),
              ("75-89", 75, 89), ("90-100", 90, 100))
    expected: dict[str, dict] = {}
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        with engine.connect() as conn:
            for grade, votes in CALIBRATION_SEED.items():
                analysis_id = graded[grade]
                score = conn.execute(text("SELECT score FROM analyses WHERE id=:i"),
                                     {"i": analysis_id}).scalar()
                assert score is not None, f"{grade} 분석에 점수가 없다 — 구간을 못 정한다"
                for user_id, thumbs in votes:
                    conn.execute(text(
                        "INSERT OR IGNORE INTO analysis_feedbacks"
                        " (analysis_id, user_id, thumbs, created_at, updated_at)"
                        " VALUES (:a, :u, :t, datetime('now'), datetime('now'))"
                    ), {"a": analysis_id, "u": user_id, "t": thumbs})
                name = next(n for n, lo, hi in ranges if lo <= score <= hi)
                ups = sum(1 for _, t in votes if t > 0)
                expected[name] = {"count": len(votes), "up_ratio": ups / len(votes)}
            conn.commit()
            got = conn.execute(text("SELECT COUNT(*) FROM analysis_feedbacks")).scalar()
        wanted = sum(len(v) for v in CALIBRATION_SEED.values())
        assert got == wanted, f"피드백 {got}건 (기대 {wanted}) — 유니크 충돌이 삼켰다"
    finally:
        engine.dispose()
    # 🔴 시드가 «양쪽 팔» 을 열 수 있는지 못박는다 — 다 채우면 count == 0 팔이,
    #    아무것도 안 채우면 count > 0 팔이 안 열린다. 파생되지 않는 바닥이다.
    assert 0 < len(expected) < len(ranges), (
        f"채운 구간이 {len(expected)}/{len(ranges)} — 하나 이상 채우고 하나 이상 비워야 "
        "`overview.html:366` 의 두 팔이 다 열린다")
    return expected


@pytest.fixture(scope="session")
def calibration_feedback(live_server, graded_analyses, empty_user):
    """점수 정합도 표의 «값이 있는 구간» 과 «빈 구간» 을 동시에 만든다."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_calibration_feedback(db_path, graded_analyses)


# ── 설정 화면의 «켜진» 상태를 다 가진 리포 (#1639 · settings 묶음) ────────────
#
# 🔴 리포가 **둘** 필요하다(Grok `01a09e76`). AI 리뷰를 끄면 CSS 가
#    `.ai-review-group:has(input[name="ai_review_enabled"]:not(:checked))` 로
#    `.ai-review-dependent` 와 `.ai-review-model` 을 `display:none` 한다 — 한 리포에서
#    「AI 리뷰 끔」과 「PR 코멘트·모델 선택이 보임」을 동시에 잴 수 없다.
# 🔴 **새 사용자**를 쓴다. delta 사용자에 리포를 더하면 `_seed_delta_users` 의 바닥 단언
#    (`owned == len(DELTA_REPO_SCORES[kind])`)이 red 가 된다 — 그 단언이 제 일을 한 것이다.
# 🔴 대조군도 **그 사용자가 볼 수 있는** 리포여야 한다. `get_accessible_repo` 는 남의
#    리포에 404 를 준다(`src/ui/_helpers.py`) — 그래서 «끈» 리포가 대조군을 겸한다.
CONFIG_USER_ID = 9104
CONFIG_REPO_ON = "owner/e2econf-on"
CONFIG_REPO_OFF = "owner/e2econf-off"
CONFIG_MODEL_ID = "claude-haiku-4-5"   # `src.constants.CLAUDE_MODELS` 의 실재 id(별칭)
CONFIG_ON_VALUES = {
    "ai_review_enabled": True,      # 켜야 그 아래 두 필드가 화면에 그려진다
    "pr_review_comment": False,     # 기본이 True — 꺼야 «미체크» 팔이 열린다
    "create_issue": True,           # 기본이 False — 켜야 «체크» 팔이 열린다
    "review_model": CONFIG_MODEL_ID,
    "discord_webhook_url": "https://discord.example.invalid/e2e",
    "slack_webhook_url": "https://slack.example.invalid/e2e",
    "email_recipients": "e2e@test.invalid",
    "custom_webhook_url": "https://custom.example.invalid/e2e",
    "n8n_webhook_url": "https://n8n.example.invalid/e2e",
    "railway_api_token": "e2e-not-a-real-token",   # 렌더는 `bool(...)` 만 본다
}


def _seed_configured_repos(db_path: str) -> dict[str, str]:
    """설정이 «다 켜진» 리포와 «AI 리뷰만 끈» 리포 → {이름: full_name}."""
    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.models.repo_config import RepoConfig  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415

    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        session.execute(text(
            "INSERT OR IGNORE INTO users (id, github_id, github_login,"
            " github_access_token, email, display_name, created_at)"
            " VALUES (:id, :gid, :login, :tok, :mail, :name, datetime('now'))"
        ), {"id": CONFIG_USER_ID, "gid": CONFIG_USER_ID, "login": "e2e-config",
            "tok": "gho_e2e_config", "mail": "config@test.com", "name": "E2E Config"})
        for full_name, values in ((CONFIG_REPO_ON, CONFIG_ON_VALUES),
                                  (CONFIG_REPO_OFF, {"ai_review_enabled": False})):
            if session.query(Repository).filter_by(full_name=full_name).first() is None:
                session.add(Repository(full_name=full_name, user_id=CONFIG_USER_ID))
            cfg = session.query(RepoConfig).filter_by(repo_full_name=full_name).first()
            if cfg is None:
                cfg = RepoConfig(repo_full_name=full_name)
                session.add(cfg)
            for k, v in values.items():
                setattr(cfg, k, v)
        session.commit()
        # 🔴 되읽어 확인한다 — 컬럼 이름이 바뀌면 `setattr` 은 조용히 새 속성을 만든다.
        for full_name, values in ((CONFIG_REPO_ON, CONFIG_ON_VALUES),
                                  (CONFIG_REPO_OFF, {"ai_review_enabled": False})):
            cfg = session.query(RepoConfig).filter_by(repo_full_name=full_name).first()
            assert cfg is not None, f"{full_name} 설정을 되읽지 못했다"
            wrong = {k: (getattr(cfg, k, "<없음>"), v) for k, v in values.items()
                     if getattr(cfg, k, "<없음>") != v}
            assert not wrong, f"{full_name} 시드가 되읽히지 않는다 {wrong}"
    finally:
        session.close()
        engine.dispose()
    return {"on": CONFIG_REPO_ON, "off": CONFIG_REPO_OFF}


@pytest.fixture(scope="session")
def configured_repos(live_server):
    """설정 화면의 «켜진» 상태를 다 가진 리포 + AI 리뷰만 끈 리포."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_configured_repos(db_path)


# ── 리포는 있는데 분석이 하나도 없는 사용자 (#1639 · dashboard 사용량 모드) ──
#
# 🔴 `empty_user`(리포 0)로는 `usage.last_analysis_at` / `usage.avg_score` 의 «없음» 팔에
#    **도달할 수 없다** — `{% if usage and usage.repo_count == 0 %}` 이 먼저 잡아 빈 상태
#    화면으로 가고, 그 아래 지표 블록은 아예 안 그려진다(Grok `01a09ea7`).
#    그래서 «리포는 있고 분석은 없는» 프로필이 따로 필요하다.
# 🔴 `dashboard_usage` 는 `Repository.user_id == user_id` **직접** 이다(NULL 예외 없음) —
#    그래서 이 사용자의 `repo_count` 는 정확히 1 이 된다.
NOANALYSIS_USER_ID = 9105
NOANALYSIS_REPO = "owner/e2enoanalysis"


def _seed_analysis_free_repo(db_path: str) -> str:
    """분석이 하나도 없는 리포를 가진 사용자 → 그 리포 full_name."""
    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415

    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        session.execute(text(
            "INSERT OR IGNORE INTO users (id, github_id, github_login,"
            " github_access_token, email, display_name, created_at)"
            " VALUES (:id, :gid, :login, :tok, :mail, :name, datetime('now'))"
        ), {"id": NOANALYSIS_USER_ID, "gid": NOANALYSIS_USER_ID,
            "login": "e2e-noanalysis", "tok": "gho_e2e_noanalysis",
            "mail": "noanalysis@test.com", "name": "E2E NoAnalysis"})
        repo = session.query(Repository).filter_by(full_name=NOANALYSIS_REPO).first()
        if repo is None:
            repo = Repository(full_name=NOANALYSIS_REPO, user_id=NOANALYSIS_USER_ID)
            session.add(repo)
            session.flush()
        session.commit()
        owned = session.query(Repository).filter_by(user_id=NOANALYSIS_USER_ID).count()
        assert owned == 1, f"리포가 {owned}개 — 정확히 하나여야 `repo_count == 0` 갈래를 지난다"
        n = session.query(Analysis).filter_by(repo_id=repo.id).count()
        assert n == 0, (
            f"이 리포에 분석이 {n}건 있다 — «분석 없음» 팔을 열 수 없다. 다른 픽스처가 "
            "이 리포에 분석을 심었는지 볼 것")
    finally:
        session.close()
        engine.dispose()
    return NOANALYSIS_REPO


@pytest.fixture(scope="session")
def analysis_free_repo(live_server):
    """리포는 있고 분석은 없는 사용자 — 사용량 모드의 «지표 없음» 팔이 열린다."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_analysis_free_repo(db_path)


# ── 분석 상세의 «필드가 있을 때» 팔들 (#1639 · analysis_detail 묶음) ─────────
#
# `:58`(PR 번호) · `:68`(source cli) · `:69`(source pr) · `:290`(AI 요약) ·
# `:345`(파일별 피드백) · `:384`(이슈에 줄번호가 «없을» 때).
#
# 🔴 `source` 는 컬럼이 아니라 `result["source"]` 이고, 없으면
#    `"pr" if pr_number else "push"` 로 떨어진다(`src/ui/routes/detail.py`). 그래서
#    cli 는 result 로, pr 은 `pr_number` 로 만든다 — 두 팔은 **다른 분석**이라야 한다
#    (`{% if cli %}{% elif pr %}` 이라 cli 면 pr 은 평가조차 안 된다).
# 🔴 `:52`(commit_sha 가 거짓)는 열지 않는다 — 컬럼이 `nullable=False` 이고 빈 문자열은
#    앱이 쓰는 값이 아니다. 「앱이 그 상태를 낼 수 있는가」에서 걸린다.
# 🔴 점수 NULL + `score_unreliable=True` 로 심는다 — 집계를 안 건드린다.
DETAIL_PR_NUMBER = 4242
DETAIL_AI_SUMMARY = "e2e: AI 한줄 요약 / one-line AI summary"
# 🔴 파일 피드백의 경로와 이슈의 경로를 **다르게** 둔다. 같게 두면 파일 피드백 블록을
#    죽여도 그 경로가 이슈 줄에 남아 시험이 통과한다(실측: 뮤테이션 D5 가 초록이었다).
#    «잡혀야 할» 표식이 두 곳에서 나오면 그것은 그 블록의 표식이 아니다.
DETAIL_FILE_FEEDBACK_PATH = "src/e2e_feedback_only.py"
DETAIL_ISSUE_PATH = "src/e2e_issue_only.py"
DETAIL_ISSUE_NO_LINE = "e2e: 줄번호가 없는 이슈 / issue without a line number"


def _seed_detail_field_variants(db_path: str) -> dict[str, int]:
    """분석 상세의 필드 팔들을 여는 분석 2건 → {이름: analysis_id}."""
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    common = {
        "summary": "e2e: 필드 변종 / field variant",
        "ai_review_status": "success",
        "ai_summary": DETAIL_AI_SUMMARY,
        # 🔴 템플릿은 `ff['file']` 과 `ff['issues']` 를 읽는다(`analysis_detail.html:353-356`).
        #    `path`/`feedback` 으로 넣으면 블록은 뜨지만 **경로가 안 그려진다** — 처음에
        #    그렇게 넣고도 통과했는데, 그건 같은 경로가 이슈 줄에 있어서였다(뮤테이션 D5).
        "file_feedbacks": [{"file": DETAIL_FILE_FEEDBACK_PATH,
                            "issues": ["e2e: 이 파일에 대한 의견 / per-file note"]}],
        # 🔴 `line` 을 **빼야** `:384` 의 거짓 팔이 열린다. 경로는 남긴다.
        "issues": [{"message": DETAIL_ISSUE_NO_LINE, "path": DETAIL_ISSUE_PATH,
                    "severity": "LOW", "category": "style"}],
    }
    rows = {
        # PR 번호가 있으면 source 가 "pr" 로 떨어진다 → `:58` 참 + `:69` 참
        "pr": {"commit_sha": "detail-field-pr", "pr_number": DETAIL_PR_NUMBER,
               "result": dict(common)},
        # result 가 source 를 직접 말하면 그것이 이긴다 → `:68` 참
        "cli": {"commit_sha": "detail-field-cli", "pr_number": None,
                "result": dict(common, source="cli")},
    }
    ids: dict[str, int] = {}
    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        repo = session.query(Repository).filter_by(full_name=GATED_REPO).first()
        if repo is None:
            raise RuntimeError("_seed_detail_field_variants: gated repo must exist first")
        for i, (name, spec) in enumerate(rows.items()):
            if session.query(Analysis).filter_by(commit_sha=spec["commit_sha"]).first() is None:
                session.add(Analysis(
                    repo_id=repo.id, commit_sha=spec["commit_sha"],
                    commit_message=f"e2e: detail field {name}",
                    pr_number=spec["pr_number"], score=None, grade=None,
                    result=spec["result"], author_login="e2e-tester",
                    score_unreliable=True, created_at=now - timedelta(minutes=20 + i)))
        session.commit()
        for name, spec in rows.items():
            row = session.query(Analysis).filter_by(commit_sha=spec["commit_sha"]).first()
            assert row is not None, f"시드한 {spec['commit_sha']} 를 되읽지 못했다"
            ids[name] = row.id
        # 🔴 시드가 «두 팔» 을 여는지 못박는다 — 하나가 둘 다 맡으면 `:68`/`:69` 중 하나는
        #    평가조차 안 된다(앞 조건이 잡으면 뒤 elif 는 안 돈다).
        assert rows["pr"]["pr_number"] and "source" not in rows["pr"]["result"], (
            "pr 쪽은 pr_number 로만 source 를 정해야 한다")
        assert rows["cli"]["result"].get("source") == "cli" and not rows["cli"]["pr_number"], (
            "cli 쪽은 result 로만 source 를 정해야 한다")
        assert all(ff.get("file") for ff in common["file_feedbacks"]), (
            "파일 피드백은 `file` 키로 경로를 넣어야 화면에 그려진다(`path` 가 아니다)")
        assert DETAIL_FILE_FEEDBACK_PATH != DETAIL_ISSUE_PATH, (
            "파일 피드백과 이슈가 같은 경로면 한쪽 블록을 죽여도 다른 쪽에 남아 "
            "판정이 공허해진다")
        assert all("line" not in i for i in common["issues"]), (
            "이슈에 `line` 이 있으면 `:384` 의 거짓 팔이 안 열린다")
    finally:
        session.close()
        engine.dispose()
    return ids


@pytest.fixture(scope="session")
def detail_field_variants(live_server, gated_settings_repo):
    """분석 상세의 PR 번호·소스 레이블·AI 요약·파일 피드백·줄번호 없는 이슈."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_detail_field_variants(db_path)


# ── 분석 «표» 의 출처 배지 (`repo_detail.html::renderSourceBadge`) — 2026-09-16 회고 P1-6 ──
#
# 🔴 표는 점수 없는 분석을 «점수 범위가 기본값일 때만» 보인다(2026-10-16 이전엔 언제나 걸렀다 —
#    `applyFilters` 가 NULL 을 `-1` 로 놓았다). 범위를 좁히면 빠지므로, 출처 배지를 «점수 있는»
#    pr·cli 행으로 따로 심어 둔다 — 점수 축 필터와 무관하게 배지가 그려진다.
# 🔴 `score_unreliable=True` 로 심는다 — 집계(평균·등급·repos 리포트)는 그 행을 빼므로,
#    같은 리포의 `variant-legacy-scored`(77점·unreliable)처럼 «분석 없음» 팔이 그대로다.
#    분석 «건수» 는 움직인다 — 그래서 이 픽스처는 마지막 파일의 마지막 시험만 쓴다.
SOURCE_BADGE_SCORES = {"pr": 72, "cli": 74}


def _seed_source_badge_rows(db_path: str) -> dict[str, int]:
    """표에 출처 pr·cli 배지를 그리는 «점수 있는» 분석 2건 → {출처: analysis_id}."""
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = {
        # pr 은 `pr_number` 로, cli 는 `result["source"]` 로 정해진다(`detail.py::_load_repo_analyses`).
        "pr": {"commit_sha": "source-badge-pr", "pr_number": DETAIL_PR_NUMBER + 1,
               "result": {"summary": "e2e: 출처 배지 / source badge"}},
        "cli": {"commit_sha": "source-badge-cli", "pr_number": None,
                "result": {"summary": "e2e: 출처 배지 / source badge", "source": "cli"}},
    }
    ids: dict[str, int] = {}
    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        repo = session.query(Repository).filter_by(full_name=GATED_REPO).first()
        if repo is None:
            raise RuntimeError("_seed_source_badge_rows: gated repo must exist first")
        for i, (name, spec) in enumerate(rows.items()):
            if session.query(Analysis).filter_by(commit_sha=spec["commit_sha"]).first() is None:
                session.add(Analysis(
                    repo_id=repo.id, commit_sha=spec["commit_sha"],
                    commit_message=f"e2e: source badge {name}",
                    pr_number=spec["pr_number"], score=SOURCE_BADGE_SCORES[name], grade="C",
                    result=spec["result"], author_login="e2e-tester",
                    score_unreliable=True, created_at=now - timedelta(minutes=30 + i)))
        session.commit()
        for name, spec in rows.items():
            row = session.query(Analysis).filter_by(commit_sha=spec["commit_sha"]).first()
            assert row is not None and row.score == SOURCE_BADGE_SCORES[name], (
                f"시드한 {spec['commit_sha']} 를 점수와 함께 되읽지 못했다 — 표가 거른다")
            ids[name] = row.id
    finally:
        session.close()
        engine.dispose()
    return ids


@pytest.fixture(scope="session")
def source_badge_rows(live_server, gated_settings_repo):
    """gatedrepo 분석 표에 출처 pr·cli 배지를 그리는 점수 있는 분석 2건."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_source_badge_rows(db_path)


# ── «줄어든» 사용자 — KPI 세 개가 동시에 음수 (#1639 · dashboard 1061·1076·1092) ──
#
# 🔴 세 delta 는 전부 **현재 창 − 이전 창** 개수다(점수/신뢰도 필터 없음 —
#    그것은 `_kpi_avg` 만 건다). 그래서 이전 창을 더 많게 심으면 셋이 함께 음수가 된다:
#      analysis_count = len(cur) - len(prev)
#      high_security  = HIGH 이슈 수(cur) - (prev)
#      active_repos   = 서로 다른 repo_id 수(cur) - (prev)
# 🔴 HIGH 이슈는 **`category == "security"` 정확히** + `severity.upper() in
#    ("HIGH","ERROR")` 라야 세어진다(`_count_high_security`). `"Security"` 나 LOW 는 안 센다.
# 🔴 창은 cur `[now-30d, now]` 포함 · prev `[now-60d, now-30d)` **배타** 다. 5일/45일은 안전.
# 🔴 `DELTA_USERS` 에 넣지 않는다 — E-11 이 그 dict 를 순회하며 부호 집합을 단언한다.
SHRINK_USER_ID = 9106
SHRINK_REPOS = ("owner/e2eshrink-a", "owner/e2eshrink-b")
# (현재 창 분석 수, 이전 창 분석 수) — 리포별
SHRINK_LAYOUT = {SHRINK_REPOS[0]: (1, 2), SHRINK_REPOS[1]: (0, 1)}
SHRINK_EXPECTED = {"analysis_count": -2, "high_security": -1, "active_repos": -1}


def _seed_shrinking_user(db_path: str) -> dict[str, int]:
    """이전 창이 더 풍성한 사용자 → 기대 delta dict."""
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    from src.models.analysis import Analysis  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cur_at, prev_at = now - timedelta(days=5), now - timedelta(days=45)
    high_issue = {"message": "e2e: 하드코딩된 비밀 / hardcoded secret",
                  "category": "security", "severity": "HIGH", "path": "src/e2e.py"}
    engine = create_engine(f"sqlite:///{db_path}")
    session = sessionmaker(bind=engine)()
    try:
        session.execute(text(
            "INSERT OR IGNORE INTO users (id, github_id, github_login,"
            " github_access_token, email, display_name, created_at)"
            " VALUES (:id, :gid, :login, :tok, :mail, :name, datetime('now'))"
        ), {"id": SHRINK_USER_ID, "gid": SHRINK_USER_ID, "login": "e2e-shrink",
            "tok": "gho_e2e_shrink", "mail": "shrink@test.com", "name": "E2E Shrink"})
        for full_name, (n_cur, n_prev) in SHRINK_LAYOUT.items():
            repo = session.query(Repository).filter_by(full_name=full_name).first()
            if repo is None:
                repo = Repository(full_name=full_name, user_id=SHRINK_USER_ID)
                session.add(repo)
                session.flush()
            for tag, n, at in (("cur", n_cur, cur_at), ("prev", n_prev, prev_at)):
                for i in range(n):
                    sha = f"shrink-{full_name.split('/')[-1]}-{tag}-{i}"
                    if session.query(Analysis).filter_by(commit_sha=sha).first():
                        continue
                    # 🔴 HIGH 이슈는 **이전 창의 첫 분석 하나에만** 넣는다 — 그래야
                    #    high_security delta 가 -1 이 된다.
                    issues = ([dict(high_issue)]
                              if tag == "prev" and full_name == SHRINK_REPOS[0] and i == 0
                              else [])
                    session.add(Analysis(
                        repo_id=repo.id, commit_sha=sha,
                        commit_message=f"e2e shrink {tag} {i}",
                        score=None, grade=None,
                        result={"summary": f"e2e shrink {tag}", "issues": issues},
                        author_login="e2e-tester", score_unreliable=True, created_at=at))
        session.commit()
        cur_n = sum(n for n, _ in SHRINK_LAYOUT.values())
        prev_n = sum(n for _, n in SHRINK_LAYOUT.values())
        cur_repos = sum(1 for n, _ in SHRINK_LAYOUT.values() if n)
        prev_repos = sum(1 for _, n in SHRINK_LAYOUT.values() if n)
        # 🔴 시드가 «셋 다 음수» 를 만드는지 못박는다 — 파생되지 않는 바닥이다.
        derived = {"analysis_count": cur_n - prev_n, "high_security": -1,
                   "active_repos": cur_repos - prev_repos}
        assert derived == SHRINK_EXPECTED, f"시드가 기대와 다르다 {derived}"
        assert all(v < 0 for v in SHRINK_EXPECTED.values()), (
            f"셋 다 음수여야 세 elif 팔이 한 화면에서 열린다 {SHRINK_EXPECTED}")
        assert high_issue["category"] == "security" and high_issue["severity"] == "HIGH", (
            "HIGH 이슈는 category 가 정확히 'security' 이고 severity 가 HIGH/ERROR 여야 "
            "`_count_high_security` 가 센다")
    finally:
        session.close()
        engine.dispose()
    return dict(SHRINK_EXPECTED)


@pytest.fixture(scope="session")
def shrinking_user(live_server):
    """분석 수·보안 이슈·활성 리포가 모두 «줄어든» 사용자 → 기대 delta dict."""
    db_path = os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")
    return _seed_shrinking_user(db_path)
