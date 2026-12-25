"""cron_service 단위 테스트 — TDD Red 단계.
Unit tests for cron_service — TDD Red phase.

In-memory SQLite + Base.metadata.create_all 자체 fixture 사용.
Uses in-memory SQLite with Base.metadata.create_all — no conftest dependency.
telegram_post_message 는 AsyncMock 으로 격리 (실제 HTTP 호출 방지).
telegram_post_message is isolated via AsyncMock to prevent real HTTP calls.
"""
# pylint: disable=redefined-outer-name
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.database import Base
from src.models.analysis import Analysis
from src.models.repository import Repository
from src.models.user import User


# ---------------------------------------------------------------------------
# Fixtures — in-memory SQLite DB
# ---------------------------------------------------------------------------


@pytest.fixture()
def db():
    """모든 ORM 테이블이 생성된 in-memory SQLite 세션을 제공한다.
    Provide an in-memory SQLite session with all ORM tables created.
    """
    # 서비스가 동기 DB 를 워커 스레드로 넘긴다 — 스레드 사이에서 같은 인메모리 DB 를 보게 한다.
    # The service hands sync DB work to worker threads; share one in-memory DB across threads.
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture()
def repo(db):
    """테스트용 Repository 레코드(chat_id 있음)를 생성하고 반환한다.
    Create and return a test Repository record with a chat_id.
    """
    user = User(github_id=1, github_login="tester", email="t@x.com", display_name="Tester")
    db.add(user)
    db.commit()
    db.refresh(user)

    repository = Repository(
        full_name="owner/testrepo",
        user_id=user.id,
        telegram_chat_id="-100111222",
    )
    db.add(repository)
    db.commit()
    db.refresh(repository)
    return repository


@pytest.fixture()
def repo_no_chat(db):
    """chat_id 없는 Repository 레코드를 생성하고 반환한다.
    Create and return a Repository record without any chat_id.
    """
    user = User(github_id=2, github_login="nochat", email="nc@x.com", display_name="NoChat")
    db.add(user)
    db.commit()
    db.refresh(user)

    repository = Repository(
        full_name="owner/nochatrepo",
        user_id=user.id,
        telegram_chat_id=None,
    )
    db.add(repository)
    db.commit()
    db.refresh(repository)
    return repository


def _make_analysis(
    db: Session,
    repo_id: int,
    score: int | None,
    offset_hours: int = 0,
) -> Analysis:
    """테스트용 Analysis 레코드를 생성하는 헬퍼 함수.
    Helper to create a test Analysis record.
    """
    created = datetime.now(timezone.utc) - timedelta(hours=offset_hours)
    analysis = Analysis(
        repo_id=repo_id,
        commit_sha=f"sha-{score}-{offset_hours}-{id(object())}",
        score=score,
        grade="B",
        created_at=created,
    )
    db.add(analysis)
    db.commit()
    db.refresh(analysis)
    return analysis


# ---------------------------------------------------------------------------
# Test: run_weekly_reports
# ---------------------------------------------------------------------------


class TestRunWeeklyReports:
    """run_weekly_reports — 주간 요약 전송 함수 테스트."""

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    async def test_run_weekly_reports_sends_for_repos_with_analyses(
        self, mock_tg, db, repo, monkeypatch
    ):
        """분석이 있는 리포 → telegram_post_message 가 1회 이상 호출된다.
        Repo with analyses → telegram_post_message is called at least once.
        """
        # 전역 chat_id fallback 을 비워 repo.telegram_chat_id 가 사용되도록 한다
        # Clear global chat_id fallback so repo.telegram_chat_id is used
        import src.services.cron_service as cs
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "")

        now = datetime.now(timezone.utc)

        # 7일 이내 분석 5개 삽입 (min_samples 충족)
        # Insert 5 analyses within 7 days (satisfies min_samples)
        for i in range(5):
            _make_analysis(db, repo.id, score=75, offset_hours=i * 10)

        sent = await cs.run_weekly_reports(db, now=now)

        # telegram_post_message 가 호출되어야 한다
        # telegram_post_message must have been called
        assert mock_tg.called
        assert sent == 1

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    async def test_run_weekly_reports_skips_repo_without_chat_id(
        self, mock_tg, db, repo_no_chat, monkeypatch
    ):
        """chat_id 없는 리포 → 전송 skip, 반환값 0.
        Repo without chat_id → skip sending, returns 0.
        """
        import src.services.cron_service as cs

        # 전역 fallback 도 비움 → resolve_chat_id 가 None 반환
        # Clear global fallback too → resolve_chat_id returns None
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "")

        now = datetime.now(timezone.utc)

        # 분석 삽입 (chat_id 없이도 weekly_summary 는 실행됨을 검증)
        # Insert analyses (weekly_summary runs even without chat_id — skipped after resolve)
        for i in range(5):
            _make_analysis(db, repo_no_chat.id, score=80, offset_hours=i * 5)

        sent = await cs.run_weekly_reports(db, now=now)

        # chat_id 없으므로 전송하지 않아야 한다
        # Must not send since chat_id is absent
        mock_tg.assert_not_called()
        assert sent == 0

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    async def test_run_weekly_reports_isolates_per_repo_failure(
        self, mock_tg, db, monkeypatch
    ):
        """첫 번째 리포에서 HTTPError → 두 번째 리포는 정상 전송된다.
        HTTPError on first repo → second repo is still sent successfully.
        """
        import src.services.cron_service as cs
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "")

        # 두 번째 repo 를 User 1로 만든다
        # Create two distinct repositories with chat_ids
        user1 = User(github_id=10, github_login="u1", email="u1@x.com", display_name="U1")
        user2 = User(github_id=11, github_login="u2", email="u2@x.com", display_name="U2")
        db.add_all([user1, user2])
        db.commit()

        repo1 = Repository(
            full_name="owner/repo-fail",
            user_id=user1.id,
            telegram_chat_id="-100aaa",
        )
        repo2 = Repository(
            full_name="owner/repo-ok",
            user_id=user2.id,
            telegram_chat_id="-100bbb",
        )
        db.add_all([repo1, repo2])
        db.commit()
        db.refresh(repo1)
        db.refresh(repo2)

        now = datetime.now(timezone.utc)

        # 두 리포 모두 분석 데이터 삽입
        # Insert analyses for both repos
        for i in range(5):
            _make_analysis(db, repo1.id, score=70, offset_hours=i * 5)
            _make_analysis(db, repo2.id, score=80, offset_hours=i * 5)

        # 첫 번째 호출에서 HTTPError, 두 번째는 정상
        # HTTPError on first call, second call succeeds
        mock_tg.side_effect = [
            httpx.HTTPError("timeout"),
            None,
        ]

        sent = await cs.run_weekly_reports(db, now=now)

        # 두 번 호출 — 첫 번째 실패, 두 번째 성공 → sent=1
        # Called twice — first fails, second succeeds → sent=1
        assert mock_tg.call_count == 2
        assert sent == 1

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    async def test_run_weekly_reports_does_not_log_bot_token_on_failure(
        self, mock_tg, db, monkeypatch, caplog
    ):
        """🔴 계층1 근본통제 (종합감사 P2) — Telegram 발신 실패 로그가 raw exc(=bot-token URL)를
        남기지 않는다. httpx 예외 메시지는 요청 URL 전문을 담으므로 type(exc).__name__ 만 로깅해야 한다.
        The failure log must not carry the raw exception (which embeds the bot-token URL).
        """
        import logging as _logging
        import src.services.cron_service as cs
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "")

        user = User(github_id=20, github_login="u", email="u@x.com", display_name="U")
        db.add(user)
        db.commit()
        repo = Repository(full_name="owner/leak", user_id=user.id, telegram_chat_id="-100x")
        db.add(repo)
        db.commit()
        db.refresh(repo)
        for i in range(5):
            _make_analysis(db, repo.id, score=70, offset_hours=i * 5)

        # httpx 예외 메시지가 봇 토큰 URL 을 담은 실제 형태 재현 (중립 tail — 필터 무관 call-site 검증)
        # Reproduce a real httpx message embedding the bot-token URL (neutral tail = call-site only)
        leak_url = "https://api.telegram.org/botTOKENTAIL999/sendMessage"
        mock_tg.side_effect = httpx.ConnectError(f"Connection failed for url '{leak_url}'")

        with caplog.at_level(_logging.WARNING, logger="src.services.cron_service"):
            await cs.run_weekly_reports(db, now=datetime.now(timezone.utc))

        logged = "\n".join(r.getMessage() for r in caplog.records)
        assert "TOKENTAIL999" not in logged, (
            f"봇 토큰이 cron 실패 로그에 raw exc 로 남았다.\n로그: {logged!r}"
        )
        assert "ConnectError" in logged, "예외 타입명이 로깅되지 않았다 — 진단 관측 소실"

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    @patch("src.services.cron_service._format_weekly_message", return_value="msg")
    @patch("src.services.cron_service.weekly_summary")
    async def test_run_weekly_reports_rolls_back_on_db_error(
        self, mock_ws, _mock_fmt, mock_tg, db, monkeypatch
    ):
        """첫 repo 에서 SQLAlchemyError → db.rollback() 호출 + 다음 repo 정상 처리 (세션 격리).
        SQLAlchemyError on first repo → db.rollback() called + next repo still processed.
        """
        import src.services.cron_service as cs
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "")
        u1 = User(github_id=20, github_login="r1", email="r1@x.com", display_name="R1")
        u2 = User(github_id=21, github_login="r2", email="r2@x.com", display_name="R2")
        db.add_all([u1, u2])
        db.commit()
        r1 = Repository(full_name="owner/db-fail", user_id=u1.id, telegram_chat_id="-100a")
        r2 = Repository(full_name="owner/db-ok", user_id=u2.id, telegram_chat_id="-100b")
        db.add_all([r1, r2])
        db.commit()

        # 첫 repo weekly_summary 가 DB 에러, 둘째는 정상 summary 반환
        # First repo's weekly_summary raises a DB error; second returns a valid summary
        mock_ws.side_effect = [SQLAlchemyError("db boom"), {"avg_score": 80.0, "count": 5}]
        rollback_spy = MagicMock(side_effect=db.rollback)
        monkeypatch.setattr(db, "rollback", rollback_spy)

        sent = await cs.run_weekly_reports(db, now=datetime.now(timezone.utc))

        rollback_spy.assert_called()  # DB 에러 시 rollback 호출됨
        assert sent == 1  # 둘째 repo 정상 처리 (연쇄 실패 없음)

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    async def test_run_weekly_reports_batches_config_lookup(self, _mock_tg, db, monkeypatch):
        """config 조회는 루프 진입 전 batch 1회 — per-repo find_by_full_name 미호출 (N+1 방지).
        Config lookup is a single pre-loop batch — per-repo find_by_full_name is not called (no N+1).
        """
        import src.services.cron_service as cs
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "")
        u1 = User(github_id=30, github_login="b1", email="b1@x.com", display_name="B1")
        u2 = User(github_id=31, github_login="b2", email="b2@x.com", display_name="B2")
        db.add_all([u1, u2])
        db.commit()
        db.add_all([
            Repository(full_name="owner/b1", user_id=u1.id, telegram_chat_id="-100a"),
            Repository(full_name="owner/b2", user_id=u2.id, telegram_chat_id="-100b"),
        ])
        db.commit()

        with patch.object(
            cs.repo_config_repo, "find_by_full_names",
            wraps=cs.repo_config_repo.find_by_full_names,
        ) as batch_spy, patch.object(cs.repo_config_repo, "find_by_full_name") as per_repo_spy:
            await cs.run_weekly_reports(db, now=datetime.now(timezone.utc))

        batch_spy.assert_called_once()      # batch 조회 1회
        per_repo_spy.assert_not_called()    # 루프 내 per-repo 조회 없음 (N+1 제거)


# ---------------------------------------------------------------------------
# Test: run_trend_check
# ---------------------------------------------------------------------------


class TestRunTrendCheck:
    """run_trend_check — 트렌드 경고 전송 함수 테스트.

    moving_average 를 mock 으로 대체한다. 실제 DB 집계 로직은
    TestMovingAverage(analytics_service) 에서 검증하므로 이 테스트는
    cron_service 의 제어 흐름(임계값 판정, 알림 발송, skip 조건)만 검증한다.
    moving_average is mocked. Actual DB aggregation logic is covered by
    TestMovingAverage in analytics_service tests. These tests only verify
    cron_service control flow: threshold judgment, alert dispatch, skip conditions.
    """

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    @patch("src.services.cron_service.moving_average")
    async def test_run_trend_check_triggers_on_drop_10_points(
        self, mock_ma, mock_tg, db, repo, monkeypatch
    ):
        """prev_avg=80, current_avg=70 → drop=10 ≥ threshold → 알림 발송.
        prev_avg=80, current_avg=70 → drop=10 >= threshold → alert sent.
        """
        import src.services.cron_service as cs
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "")

        now = datetime.now(timezone.utc)

        # moving_average 반환값: 첫 호출=current(70), 두 번째=prev(80)
        # moving_average return values: first call=current(70), second=prev(80)
        mock_ma.side_effect = [70.0, 80.0]

        alerted = await cs.run_trend_check(db, now=now)

        # drop=80-70=10 ≥ _TREND_DROP_THRESHOLD=10 → 알림 발송
        # drop=80-70=10 >= _TREND_DROP_THRESHOLD=10 → alert sent
        assert mock_tg.called
        assert alerted == 1

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    @patch("src.services.cron_service.moving_average")
    async def test_run_trend_check_skips_below_min_samples(
        self, mock_ma, mock_tg, db, repo, monkeypatch
    ):
        """current moving_average=None (min_samples 미충족) → skip.
        current moving_average=None (below min_samples) → skip.
        """
        import src.services.cron_service as cs
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "")

        now = datetime.now(timezone.utc)

        # current_avg=None → min_samples 미충족 분기
        # current_avg=None → triggers the min_samples insufficient branch
        mock_ma.return_value = None

        alerted = await cs.run_trend_check(db, now=now)

        # min_samples 미충족 → Telegram 호출 없음
        # Below min_samples → no Telegram call
        mock_tg.assert_not_called()
        assert alerted == 0

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    @patch("src.services.cron_service.moving_average")
    async def test_run_trend_check_no_trigger_on_small_drop(
        self, mock_ma, mock_tg, db, repo, monkeypatch
    ):
        """prev_avg=80, current_avg=71 → drop=9 < 10 → 알림 미발송.
        prev_avg=80, current_avg=71 → drop=9 < 10 → no alert sent.
        """
        import src.services.cron_service as cs
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "")

        now = datetime.now(timezone.utc)

        # moving_average 반환값: current=71, prev=80 → drop=9
        # moving_average return values: current=71, prev=80 → drop=9
        mock_ma.side_effect = [71.0, 80.0]

        alerted = await cs.run_trend_check(db, now=now)

        # drop=9 < _TREND_DROP_THRESHOLD=10 → 알림 없음
        # drop=9 < _TREND_DROP_THRESHOLD=10 → no alert
        mock_tg.assert_not_called()
        assert alerted == 0

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    @patch("src.services.cron_service.moving_average")
    async def test_run_trend_check_rolls_back_on_db_error(
        self, mock_ma, mock_tg, db, monkeypatch
    ):
        """첫 repo 에서 SQLAlchemyError → db.rollback() 호출 + 다음 repo 정상 경고 발송.
        SQLAlchemyError on first repo → db.rollback() called + next repo's alert still sent.
        """
        import src.services.cron_service as cs
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "")
        u1 = User(github_id=40, github_login="t1", email="t1@x.com", display_name="T1")
        u2 = User(github_id=41, github_login="t2", email="t2@x.com", display_name="T2")
        db.add_all([u1, u2])
        db.commit()
        db.add_all([
            Repository(full_name="owner/t-fail", user_id=u1.id, telegram_chat_id="-100a"),
            Repository(full_name="owner/t-ok", user_id=u2.id, telegram_chat_id="-100b"),
        ])
        db.commit()

        # 첫 repo: moving_average DB 에러 / 둘째 repo: current=70, prev=80 → drop=10 경고
        # First repo: moving_average DB error / second: current=70, prev=80 → drop=10 alert
        mock_ma.side_effect = [SQLAlchemyError("db boom"), 70.0, 80.0]
        rollback_spy = MagicMock(side_effect=db.rollback)
        monkeypatch.setattr(db, "rollback", rollback_spy)

        alerted = await cs.run_trend_check(db, now=datetime.now(timezone.utc))

        rollback_spy.assert_called()  # DB 에러 시 rollback 호출됨
        assert alerted == 1  # 둘째 repo 정상 경고 (연쇄 실패 없음)


# ---------------------------------------------------------------------------
# sweep_analysis_attempts — 소실 탐지 sweep (#1060 find_orphaned 배선, 준비도 감사 #11)
# ---------------------------------------------------------------------------

from datetime import timedelta as _td  # noqa: E402


def _insert_orphan(db, repo_id, sha, minutes_ago):
    from src.models.analysis_attempt import AnalysisAttempt  # noqa: PLC0415
    db.add(AnalysisAttempt(
        repo_id=repo_id, commit_sha=sha, pr_number=None, event="push",
        started_at=datetime.now(timezone.utc).replace(tzinfo=None) - _td(minutes=minutes_ago),
    ))
    db.commit()


class TestSweepAnalysisAttempts:
    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    async def test_sweep_surfaces_and_purges_orphans(self, mock_tg, db, repo, monkeypatch):
        """🔴 소실(orphan) 탐지 → Telegram 알림 + 로그 + 삭제. 반환 = orphan 수."""
        import src.services.cron_service as cs  # noqa: PLC0415
        monkeypatch.setattr(cs.settings, "telegram_bot_token", "123:ABC")
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "-100999")
        _insert_orphan(db, repo.id, "vanished-60", minutes_ago=60)
        _insert_orphan(db, repo.id, "vanished-45", minutes_ago=45)
        _insert_orphan(db, repo.id, "inflight-2", minutes_ago=2)  # 진행 중 — 미대상

        surfaced = await cs.sweep_analysis_attempts(db)

        assert surfaced == 2, "orphan 2건 표면화 실패"
        mock_tg.assert_awaited_once()  # 운영자 알림 1회
        # 삭제 확인 — orphan 은 지워지고 진행 중 행만 남는다 (재알림·누적 방지)
        from src.models.analysis_attempt import AnalysisAttempt  # noqa: PLC0415
        remaining = [r.commit_sha for r in db.query(AnalysisAttempt).all()]
        assert remaining == ["inflight-2"]

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    async def test_sweep_noop_when_no_orphans(self, mock_tg, db, repo, monkeypatch):
        """소실 후보 0 → 알림·삭제 없음, 0 반환 (정상 상태 무해)."""
        import src.services.cron_service as cs  # noqa: PLC0415
        monkeypatch.setattr(cs.settings, "telegram_bot_token", "123:ABC")
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "-100999")
        _insert_orphan(db, repo.id, "inflight", minutes_ago=1)

        surfaced = await cs.sweep_analysis_attempts(db)

        assert surfaced == 0
        mock_tg.assert_not_awaited()

    @patch("src.services.cron_service.telegram_post_message", new_callable=AsyncMock)
    async def test_sweep_still_purges_when_no_telegram_configured(self, mock_tg, db, repo, monkeypatch):
        """🔴 Telegram 미설정이어도 로그 표면화 + 삭제는 수행 (durable 로그가 기록)."""
        import src.services.cron_service as cs  # noqa: PLC0415
        monkeypatch.setattr(cs.settings, "telegram_bot_token", "")
        monkeypatch.setattr(cs.settings, "telegram_chat_id", "")
        _insert_orphan(db, repo.id, "vanished", minutes_ago=60)

        surfaced = await cs.sweep_analysis_attempts(db)

        assert surfaced == 1
        mock_tg.assert_not_awaited()  # 미설정 → 알림 skip
        from src.models.analysis_attempt import AnalysisAttempt  # noqa: PLC0415
        assert db.query(AnalysisAttempt).count() == 0  # 그래도 삭제됨


# ---------------------------------------------------------------------------
# run_retention_sweep — 만료 캐시 + 종결 큐 GC (준비도 감사 #12·#20)
# ---------------------------------------------------------------------------

class TestRetentionSweep:
    def test_purges_expired_cache_and_terminal_queue(self, db, repo):
        """만료 캐시 + retention 초과 종결 큐 행을 정리하고 카운트 반환."""
        import src.services.cron_service as cs  # noqa: PLC0415
        from src.models.merge_retry import MergeRetryQueue  # noqa: PLC0415
        from src.repositories import insight_narrative_cache_repo  # noqa: PLC0415
        base = datetime.now(timezone.utc)

        # 만료된 지 보존 기간이 지난 캐시 행 1 / one cache row expired past the retention
        insight_narrative_cache_repo.upsert(
            db, user_id=1, days=7, response={"s": 1}, ttl_seconds=60,
            now=base - timedelta(days=insight_narrative_cache_repo.EXPIRED_RETENTION_DAYS),
        )
        # 종결 큐 행 1 (10일 전 succeeded) — repo.id 참조
        an = Analysis(repo_id=repo.id, commit_sha="rq1", score=80, grade="B")
        db.add(an)
        db.commit()
        row = MergeRetryQueue(
            repo_full_name=repo.full_name, pr_number=1, analysis_id=an.id,
            commit_sha="rq1", score=80, threshold_at_enqueue=75, status="succeeded",
            next_retry_at=base.replace(tzinfo=None),
        )
        db.add(row)
        db.commit()
        row.updated_at = base.replace(tzinfo=None) - timedelta(days=10)
        db.commit()

        # 만료(60s) + 보존 기간을 넘긴 시점으로 sweep / past the 60 s expiry plus the retention
        result = cs.run_retention_sweep(db, now=base + timedelta(seconds=120))

        assert result["expired_cache"] == 1
        assert result["terminal_queue"] == 1
        assert db.query(MergeRetryQueue).count() == 0

    def test_noop_when_nothing_to_purge(self, db):
        """정리 대상 0 → 카운트 0 (정상 상태 무해)."""
        import src.services.cron_service as cs  # noqa: PLC0415
        result = cs.run_retention_sweep(db)
        assert result == {"expired_cache": 0, "terminal_queue": 0}
