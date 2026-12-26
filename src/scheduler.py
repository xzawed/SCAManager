"""인앱 주기 작업 스케줄러 — Railway cron 미실행 사고(2026-07-19 P0)의 대체 기전.
In-app periodic job scheduler — replaces the Railway cron config that never ran.

🔴 사고 / Incident: `railway.toml` 의 `[[deploy.cronJobs]]` 는 **Railway 스키마에 없는 키**라
조용히 무시됐다. Railway cron 은 서비스당 **단일 `cronSchedule`** 이며 배열을 지원하지 않는다.
실측: SCAManager `cronSchedule=null`·`nextCronRunAt=null` → weekly/trend/retry/orphan/retention
5종이 **한 번도 실행되지 않았다**. 결정적 증거 = 20:00 UTC 스윕 3.5시간 경과 후에도 만료 캐시
8건 잔존(`purge_expired` 는 그때 `expires_at < now` 를 지웠으므로 실행됐다면 0이어야 함).
`[[deploy.cronJobs]]` is not a Railway key — silently ignored; all 5 crons had never run.

🔴 왜 인앱인가 / Why in-app: 대시보드·외부 cron 은 **저장소 밖 설정**이라 이번처럼 어긋나도
테스트가 못 잡는다. 인앱 스케줄러는 배선을 `tests/unit/test_scheduler.py` 가 단언한다
(job 등록·주기 값·호출 가능성). 의존성 추가 없이 stdlib 만 사용(정책 16).

🔴 한계 (의도적 수용) / Known limits:
- **재시작 시 daily/weekly 는 다음 주기로 밀린다.** 03:00 직후 재배포되면 그날 trend 는 건너뛴다
  (interval job 인 retry 1분·orphan 10분은 영향 없음). 상태 테이블 없이 얻는 단순성의 대가.
- **다중 인스턴스 시 중복 실행 가능.** 현재 단일 인스턴스 운영. retry 큐는 `FOR UPDATE SKIP
  LOCKED`, sweep/retention 은 멱등이라 안전하나 **weekly 리포트는 중복 발송 가능** — 수평 확장
  시 DB 잠금(advisory lock) 도입 의무.
"""
import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

from src.config import Settings
from src.config import settings as _app_settings

# 🔴 background/시스템 컨텍스트 — worker 세션(BYPASSRLS) alias 의무 (RLS Phase 2 옵션 A, db.md).
# 스케줄러 job 은 사용자 세션이 없으므로 bare SessionLocal 을 쓰면 `app.user_id` 미설정 상태로
# RLS 가 평가돼 **행이 0건으로 보이고 job 이 조용히 무동작**한다(HTTP 트리거인 `api/internal_cron`
# 이 이미 같은 이유로 background 분류). `tests/unit/test_worker_session_routing.py` 가 강제.
# Background/system context — must use the worker (BYPASSRLS) session alias; a bare SessionLocal
# would evaluate RLS with no app.user_id and silently return zero rows.
from src.database import WorkerSessionLocal as SessionLocal
from src.services.cron_service import (
    run_retention_sweep,
    run_trend_check,
    run_weekly_reports,
    sweep_analysis_attempts,
)
from src.services.db_heartbeat_service import run_db_heartbeat
from src.services.merge_retry_service import process_pending_retries
from src.services.model_catalog_service import refresh_catalog, send_daily_digest
from src.services.security_scan_service import scan_all_repos
from src.shared.off_loop import run_blocking, session_off_loop

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Job:
    """주기 작업 1건 — interval/daily/weekly 중 정확히 하나의 스케줄을 갖는다.
    One periodic job with exactly one schedule kind."""

    name: str
    run: Callable[[], Awaitable[None]]
    every_seconds: int | None = None
    daily_at: tuple[int, int] | None = None            # (hour, minute) UTC
    weekly_at: tuple[int, int, int] | None = None      # (weekday, hour, minute) UTC, 월=0
    # 기동 직후에도 한 번 돈다(그 뒤로는 주기대로) / also runs once right after start, then on schedule
    run_at_start: bool = False


# ── 순수 시각 계산 ────────────────────────────────────────────────────────
# Pure scheduling math


def next_daily_run(now, hour, minute):
    """`now` 이후 첫 번째 매일 hour:minute (UTC). 정확히 같은 시각이면 다음 날.
    Next daily occurrence strictly after `now` (equal time rolls to tomorrow)."""
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return candidate if candidate > now else candidate + timedelta(days=1)


def next_weekly_run(now, weekday, hour, minute):
    """`now` 이후 첫 번째 주간 (weekday, hour:minute) (UTC, 월=0). 같은 시각이면 다음 주.
    Next weekly occurrence strictly after `now` (Monday=0; equal time rolls a week)."""
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    candidate += timedelta(days=(weekday - now.weekday()) % 7)
    return candidate if candidate > now else candidate + timedelta(days=7)


def scheduler_enabled(settings):
    """운영 환경이고 kill-switch 가 꺼져 있을 때만 기동.
    Start only in production with the kill-switch off.

    🔴 비운영에서 미기동 — TestClient 가 lifespan 을 돌릴 때 백그라운드 태스크가 뜨면
    단위 테스트가 비결정적이 된다.
    """
    return bool(settings.is_production) and not settings.scheduler_disabled


# ── job 본문 — 동기 DB 는 전부 워커 스레드에서 ─────────────────────────────
# Job bodies — every sync DB statement runs in a worker thread


def _worker_session():
    """job 세션 — 만들기·닫기(연결 반납 = 운영에서 ROLLBACK 왕복)까지 워커 스레드에서(`session_off_loop`).

    Job session; creating and closing it (returning the connection = a ROLLBACK round trip in
    production) also run in a worker thread. The internal cron endpoints use the same helper.

    🔴 루프 위의 동기 DB 는 왕복마다 프로세스 전체를 세운다 — DB 이전 전(왕복 ≈ 0.2 s, 뒤 ≈ 2 ms) 1분 주기
    retry job 이 **빈 큐**에서도 루프를 ≈ 0.78 s 막았다. 세션 안의 DB 도 서비스가 `run_blocking` 으로
    넘기고, 루프에는 GitHub·Telegram await 만 남는다. `run_blocking` 은 `stop()` 의 취소에도 스레드를
    기다리므로 close 가 아직 쓰이는 세션을 다른 스레드에서 만지지 않는다.
    Sync DB on the loop stalled the whole process per round trip. run_blocking waits for its thread
    even on stop()'s cancellation, so close never overlaps a thread still using the session.
    """
    return session_off_loop(SessionLocal)


async def _retry_pending_merges():
    settings = Settings()
    async with _worker_session() as db:
        counts = await process_pending_retries(db, limit=settings.merge_retry_worker_batch_size)
    logger.info("scheduler retry_pending_merges: counts=%s", counts)


async def _sweep_orphans():
    async with _worker_session() as db:
        surfaced = await sweep_analysis_attempts(db)
    logger.info("scheduler sweep_orphans: surfaced=%d", surfaced)


async def _retention_sweep():
    async with _worker_session() as db:
        counts = await run_blocking(run_retention_sweep, db)
    logger.info("scheduler retention_sweep: counts=%s", counts)


async def _trend_check():
    async with _worker_session() as db:
        sent = await run_trend_check(db)
    logger.info("scheduler trend_check: sent=%s", sent)


async def _weekly_reports():
    async with _worker_session() as db:
        sent = await run_weekly_reports(db)
    logger.info("scheduler weekly_reports: sent=%s", sent)


async def _scan_security():
    """GHAS Code/Secret Scanning alert 폴링 — 2026-07-19 사용자 결정으로 활성화.
    GHAS alert polling; enabled by user decision on 2026-07-19.

    🔴 이 job 은 **출시 이래 스케줄되지 않았다**(엔드포인트만 존재). 파리티 가드
    (`tests/unit/test_cron_scheduler_parity.py`)가 그 갭을 표면화해 결정으로 이어졌다.
    긴급 차단은 `SECURITY_AUTO_PROCESS_DISABLED=1` kill-switch.
    """
    async with _worker_session() as db:
        totals = await scan_all_repos(db)
    logger.info("scheduler scan_security: totals=%s", totals)


async def _db_heartbeat():
    """웹 · 워커 풀의 쓰기 경로 하트비트 — 세션 READ ONLY 는 되돌리고, 막히면 알린다(서비스가 알림까지 한다).
    Write-path heartbeat for the web and worker pools; the service heals and alerts on its own."""
    results = await run_db_heartbeat()
    if any(r != "ok" for r in results.values()):
        logger.info("scheduler db_heartbeat: %s", results)


async def _sync_claude_models():
    """Claude 모델 목록 동기화 · 쓰는 계열의 새 판 시험(#1905) — 기동 직후 한 번, 그 뒤 6시간마다.

    Sync the Claude model listing and probe newer in-use models (#1905); once at start, then every 6 hours.
    키가 없으면 부를 것이 없다 — 동기화하지 않는다. / Without an API key there is nothing to call, so skip.
    """
    api_key = _app_settings.anthropic_api_key
    if not api_key:
        logger.info("scheduler sync_claude_models: skipped — ANTHROPIC_API_KEY is not set")
        return
    await refresh_catalog(api_key=api_key, session_factory=SessionLocal)


async def _claude_model_digest():
    """어제의 Claude 모델 소식 요약(#1905) — 알릴 것이 있을 때만 / yesterday's Claude model news, only when there is any."""
    sent = await send_daily_digest(session_factory=SessionLocal)
    logger.info("scheduler claude_model_digest: sent=%s", sent)


# 🔴 구 railway.toml `[[deploy.cronJobs]]` 5종과 **동일 주기** — 값 변경은 운영 동작 변경이다.
# Same schedules as the (inert) railway.toml cron blocks; guarded by tests.
JOBS = (
    Job("retry-pending-merges", _retry_pending_merges, every_seconds=60),        # * * * * *
    Job("sweep-orphans", _sweep_orphans, every_seconds=600),                     # */10 * * * *
    Job("trend", _trend_check, daily_at=(3, 0)),                                 # 0 3 * * *
    Job("retention-sweep", _retention_sweep, daily_at=(20, 0)),                  # 0 20 * * *
    Job("weekly-reports", _weekly_reports, weekly_at=(0, 0, 0)),                 # 0 0 * * 1
    Job("scan-security", _scan_security, daily_at=(4, 0)),                       # 0 4 * * *
    # 회고 원장 L02 3층 — 풀 연결에 남은 세션 READ ONLY(2026-10-25 25시간 장애)를 1분 안에 / within a minute
    Job("db-heartbeat", _db_heartbeat, every_seconds=60),
    # Claude 모델 목록 · 새 판 시험(#1905) — 기동 직후 한 번, 그 뒤 6시간마다 / at start, then every 6 hours
    Job("sync-claude-models", _sync_claude_models, every_seconds=21600, run_at_start=True),
    # 어제(UTC) 모델 소식 — 날이 바뀐 뒤 한 번 / yesterday's (UTC) model news, once after the day turns
    Job("claude-model-digest", _claude_model_digest, daily_at=(0, 30)),          # 30 0 * * *
)


# 🔴 cron 엔드포인트 경로 ↔ JOBS job 이름 매핑 (**단일 출처**).
# 이름이 다른 쌍이 있으므로(`weekly` ↔ `weekly-reports`) 테스트에 복제하면 drift 한다.
# Single source of truth for endpoint-path → job-name (some names differ; never duplicate this
# mapping into a test).
CRON_PATH_TO_JOB = {
    "weekly": "weekly-reports",
    "trend": "trend",
    "retry-pending-merges": "retry-pending-merges",
    "sweep-orphans": "sweep-orphans",
    "retention-sweep": "retention-sweep",
    "scan-security": "scan-security",
    "db-heartbeat": "db-heartbeat",
    "sync-claude-models": "sync-claude-models",
    "claude-model-digest": "claude-model-digest",
}

# 🔴 의도적으로 주기 실행하지 **않는** cron 경로 → 사유 (2026-07-19 회고 P1).
# 사유를 주석이 아니라 **값**으로 두는 이유: 주석은 검증할 수 없어 "왜 예외인지 아무도 기억
# 못 하는" 상태로 부패한다. `test_every_unscheduled_path_documents_its_reason` 가 강제한다.
# Reasons live as values, not comments — a comment cannot be enforced and decays.
#
# 🔴 이 목록이 존재하는 진짜 이유: `scan-security` 는 엔드포인트가 있는데 스케줄러 job 이 없어
# **출시 이래 주기 실행 0회**였고, 문서는 실행된다고 단언했다 — 2026-07-19 P0(Railway cron 5종
# 전면 미실행)과 **정확히 같은 실패 모드**다. 파리티 가드가 이 갭을 구조로 고정한다.
# 🔴 현재 비어 있다 — cron 경로가 전부 스케줄된다(`scan-security` 는 2026-07-19 사용자 결정으로 편입).
# 빈 dict 를 남겨두는 이유: 향후 미스케줄 엔드포인트가 생기면 **여기 등재가 강제**되고
# (파리티 가드가 CI FAIL), 사유를 값으로 남기게 된다.
# Intentionally empty — every cron path is scheduled as of 2026-07-19. Kept so any future
# unscheduled endpoint must be registered here with a reason (the parity guard enforces it).
UNSCHEDULED_CRON_PATHS = {}


def _seconds_until_next(job, now):
    """다음 실행까지 남은 초 — 스케줄 종류별 계산.
    Seconds until this job's next run."""
    if job.every_seconds is not None:
        return job.every_seconds
    if job.daily_at is not None:
        return (next_daily_run(now, *job.daily_at) - now).total_seconds()
    return (next_weekly_run(now, *job.weekly_at) - now).total_seconds()


async def _run_job_once(job):
    """job 1회 실행 — 실패는 로그로만 남기고 삼킨다(취소는 그대로 올린다). 주기 루프와 기동 직후 실행이 같이 쓴다.
    Run a job once; failures are logged and swallowed, cancellation propagates (shared by the loop and start)."""
    try:
        await job.run()
    # 🔴 disable 은 `except` 줄 끝에 둔다 — 그 앞의 독립 줄 disable 을 pylint 4.1 은 적용하지 않는다(4.0 은 적용).
    # Keep each disable on its except line; pylint 4.1 ignores a standalone disable line before it.
    # W0706 의도적 — 아래 `except Exception` 이 취소까지 삼키는 것을 막는 **순서 장치**다.
    # 이 분기를 지우면 stop() 의 task.cancel() 이 job 격리 핸들러에 먹혀 종료가 멈춘다.
    # Intentional: this arm exists so the broad handler below cannot swallow cancellation.
    except asyncio.CancelledError:  # pylint: disable=try-except-raise
        raise
    # W0718 의도적 — job 격리. 어떤 job 의 어떤 실패도 스케줄러 루프를 멈춰선 안 된다.
    # Intentional: job isolation — no job's failure may kill the scheduler loop.
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.exception("scheduler job failed: %s", job.name)


async def _run_job_forever(job):
    """단일 job 루프 — 실행 실패가 루프를 죽이지 않는다(다음 주기 계속).
    Per-job loop; a failing run must never kill the loop."""
    # 기동 직후 한 번 — 그 job 의 태스크 안에서 돌아 start() 를 막지 않고 stop() 의 취소도 그대로 받는다.
    # Run once right after start inside the job's own task: start() is not blocked and stop() still cancels it.
    if job.run_at_start:
        await _run_job_once(job)
    while True:
        delay = _seconds_until_next(job, datetime.now(timezone.utc))
        await asyncio.sleep(delay)
        await _run_job_once(job)


def start(settings):
    """스케줄러 기동 → 생성된 태스크 목록(미기동 시 빈 목록).
    Start the scheduler; returns the created tasks (empty when disabled)."""
    if not scheduler_enabled(settings):
        logger.info("scheduler disabled (production=%s)", settings.is_production)
        return []
    tasks = [asyncio.create_task(_run_job_forever(j), name=f"scheduler:{j.name}") for j in JOBS]
    logger.info("scheduler started — %d jobs: %s", len(tasks), ", ".join(j.name for j in JOBS))
    return tasks


async def stop(tasks):
    """스케줄러 정지 — 태스크 취소 후 정리 대기.
    Cancel scheduler tasks and await their teardown."""
    for task in tasks:
        task.cancel()
    for task in tasks:
        try:
            await task
        # W0718 의도적 — 종료 경로에서 한 job 의 예외가 **나머지 job 의 정리를 막으면 안 된다**.
        # `CancelledError` 는 3.8+ 에서 BaseException 상속이라 `Exception` 과 함께 명시해야 둘 다 잡힌다.
        # Intentional: during teardown, one job's exception must not block cleanup of the others.
        # CancelledError derives from BaseException (3.8+), so both must be listed explicitly.
        except (asyncio.CancelledError, Exception):  # noqa: BLE001  # pylint: disable=broad-exception-caught
            pass  # 종료 중 예외는 무시 / ignore teardown errors
