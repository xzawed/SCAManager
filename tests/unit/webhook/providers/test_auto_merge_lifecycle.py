"""Phase 3 PR-B1 — pull_request.closed/auto_merge_disabled 라이프사이클 핸들러 테스트.

webhook → state 전이 (mark_actually_merged / mark_disabled_externally) 검증.
"""
# pylint: disable=redefined-outer-name,import-outside-toplevel
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import BackgroundTasks

# src 임포트 전 환경변수 주입
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GITHUB_WEBHOOK_SECRET", "test_secret")
os.environ.setdefault("GITHUB_TOKEN", "ghp_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123:ABC")
os.environ.setdefault("TELEGRAM_CHAT_ID", "-100123")
os.environ.setdefault("ANTHROPIC_API_KEY", "")


# ────────────────── pull_request.closed merged=true ──────────────────


@pytest.fixture
def attempts_db():
    """핸들러가 여는 세션을 메모리 DB 로 바꾼다 — 어느 행이 바뀌는지는 mock 으로 볼 수 없다.
    The handler's sessions go to an in-memory DB; a mock cannot show which rows change."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from src.database import Base

    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with patch("src.webhook.providers.github.SessionLocal", factory):
        yield factory
    engine.dispose()


def _seed_attempts(factory, states, pr_number=7):
    """상태를 옛것부터 1분 간격으로 쌓는다 / one attempt per state, oldest first, a minute apart."""
    from src.models.merge_attempt import MergeAttempt

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with factory() as db:
        for minute, (state, success) in enumerate(states):
            db.add(MergeAttempt(
                analysis_id=1, repo_name="o/r", pr_number=pr_number, score=80, threshold=75,
                success=success, state=state, attempted_at=start + timedelta(minutes=minute),
            ))
        db.commit()


def _attempts(factory, pr_number=7):
    from src.models.merge_attempt import MergeAttempt

    with factory() as db:
        rows = db.query(MergeAttempt).filter_by(pr_number=pr_number).order_by(MergeAttempt.id).all()
        return [(row.state, row.merged_at is not None) for row in rows]


_ARMED = ("enabled_pending_merge", True)
_MERGED = ("actually_merged", True)


@pytest.mark.parametrize(("states", "expected"), [
    ([_ARMED], [_MERGED]),
    ([_ARMED, ("legacy", False)], [_MERGED, ("legacy", False)]),
    ([_ARMED, ("disabled_externally", True)], [_MERGED, ("disabled_externally", False)]),
    ([_ARMED, ("direct_merged", True)], [_MERGED, ("direct_merged", False)]),
    ([_ARMED, ("legacy", False), _ARMED], [_MERGED, ("legacy", False), _MERGED]),
    ([("legacy", False), ("disabled_externally", True)], [("legacy", False), ("disabled_externally", False)]),
    ([], []),
], ids=["예약 하나", "뒤에 실패한 시도", "뒤에 풀린 예약", "뒤에 직접 머지", "예약 둘", "예약 없음", "기록 없음"])
async def test_a_merge_closes_every_armed_attempt(attempts_db, states, expected):
    """머지되면 걸어 둔 예약을 모두 머지로 닫는다 — 뒤에 쌓인 기록에 가려 «대기 중» 으로 남지 않는다.
    A merge closes every armed attempt; later records must not leave one pending."""
    from src.webhook.providers.github import _handle_merged_pr_event

    _seed_attempts(attempts_db, states)
    _seed_attempts(attempts_db, [_ARMED], pr_number=8)
    data = {
        "pull_request": {"merged": True, "number": 7, "body": ""},
        "repository": {"full_name": "o/r"},
    }

    assert await _handle_merged_pr_event(data, BackgroundTasks()) == {"status": "accepted"}
    assert _attempts(attempts_db) == expected
    # 다른 PR 의 예약은 그대로다 / another PR's armed attempt is untouched
    assert _attempts(attempts_db, pr_number=8) == [("enabled_pending_merge", False)]


@pytest.mark.asyncio
async def test_handle_merged_pr_event_isolates_db_failure():
    """DB 오류로 state 전이 실패해도 webhook 응답은 정상 (관측 격리)."""
    from sqlalchemy.exc import SQLAlchemyError

    from src.webhook.providers.github import _handle_merged_pr_event

    data = {
        "pull_request": {"merged": True, "number": 7, "body": ""},
        "repository": {"full_name": "o/r"},
    }

    with patch(
        "src.webhook.providers.github.SessionLocal",
        side_effect=SQLAlchemyError("connection lost"),
    ):
        # SQLAlchemyError 가 _record_actual_merge 안 try/except 에서 격리됨
        result = await _handle_merged_pr_event(data, BackgroundTasks())

    # body 없어 close_issue 단계도 ignored — but record_actual_merge 격리 검증
    assert result["status"] in {"accepted", "ignored"}


# ────────────────── pull_request.auto_merge_disabled ──────────────────


@pytest.mark.asyncio
async def test_handle_auto_merge_disabled_user_inferred_reason():
    """sender.type=User 면 inferred_reason='auto_merge_disabled_by_user'."""
    from src.webhook.providers.github import _handle_auto_merge_disabled_event

    data = {
        "repository": {"full_name": "o/r"},
        "pull_request": {"number": 7},
        "sender": {"login": "xzawed", "type": "User"},
    }

    fake_attempt = MagicMock()
    fake_attempt.id = 42
    with patch("src.webhook.providers.github.SessionLocal") as mock_session_cls, \
         patch(
             "src.webhook.providers.github.merge_attempt_repo.list_armed_for_pr",
             return_value=[fake_attempt],
         ), \
         patch(
             "src.webhook.providers.github.merge_attempt_repo.mark_disabled_externally",
             return_value=True,
         ) as mock_mark:
        mock_session_cls.return_value.__enter__.return_value = MagicMock()
        mock_session_cls.return_value.__exit__.return_value = None

        result = await _handle_auto_merge_disabled_event(data)

    assert result["status"] == "accepted"
    mock_mark.assert_called_once()
    assert mock_mark.call_args.kwargs["reason"] == "auto_merge_disabled_by_user"


@pytest.mark.asyncio
async def test_handle_auto_merge_disabled_bot_inferred_reason():
    """sender.type=Bot 면 inferred_reason='auto_merge_disabled_by_check_or_force_push'."""
    from src.webhook.providers.github import _handle_auto_merge_disabled_event

    data = {
        "repository": {"full_name": "o/r"},
        "pull_request": {"number": 7},
        "sender": {"login": "github-actions[bot]", "type": "Bot"},
    }

    fake_attempt = MagicMock()
    fake_attempt.id = 42
    with patch("src.webhook.providers.github.SessionLocal") as mock_session_cls, \
         patch(
             "src.webhook.providers.github.merge_attempt_repo.list_armed_for_pr",
             return_value=[fake_attempt],
         ), \
         patch(
             "src.webhook.providers.github.merge_attempt_repo.mark_disabled_externally",
             return_value=True,
         ) as mock_mark:
        mock_session_cls.return_value.__enter__.return_value = MagicMock()
        mock_session_cls.return_value.__exit__.return_value = None

        await _handle_auto_merge_disabled_event(data)

    assert mock_mark.call_args.kwargs["reason"] == "auto_merge_disabled_by_check_or_force_push"


@pytest.mark.asyncio
async def test_handle_auto_merge_disabled_returns_ignored_when_no_attempt():
    """걸어 둔 기록이 없으면 ignored 반환."""
    from src.webhook.providers.github import _handle_auto_merge_disabled_event

    data = {
        "repository": {"full_name": "o/r"},
        "pull_request": {"number": 7},
        "sender": {"login": "xzawed", "type": "User"},
    }

    with patch("src.webhook.providers.github.SessionLocal") as mock_session_cls, \
         patch(
             "src.webhook.providers.github.merge_attempt_repo.list_armed_for_pr",
             return_value=[],
         ), \
         patch(
             "src.webhook.providers.github.merge_attempt_repo.mark_disabled_externally",
         ) as mock_mark:
        mock_session_cls.return_value.__enter__.return_value = MagicMock()
        mock_session_cls.return_value.__exit__.return_value = None

        result = await _handle_auto_merge_disabled_event(data)

    assert result["status"] == "ignored"
    mock_mark.assert_not_called()


@pytest.mark.asyncio
async def test_handle_auto_merge_disabled_missing_repo_or_pr_returns_ignored():
    """repo_name 또는 pr_number 없으면 ignored."""
    from src.webhook.providers.github import _handle_auto_merge_disabled_event

    # repo 누락
    result1 = await _handle_auto_merge_disabled_event({
        "pull_request": {"number": 7}, "sender": {"login": "x", "type": "User"},
    })
    assert result1["status"] == "ignored"

    # pr_number 누락
    result2 = await _handle_auto_merge_disabled_event({
        "repository": {"full_name": "o/r"},
        "pull_request": {},
        "sender": {"login": "x", "type": "User"},
    })
    assert result2["status"] == "ignored"


@pytest.mark.asyncio
async def test_handle_auto_merge_disabled_isolates_db_failure():
    """DB 오류로 mark_disabled_externally 실패해도 webhook 응답은 ignored (격리)."""
    from sqlalchemy.exc import SQLAlchemyError

    from src.webhook.providers.github import _handle_auto_merge_disabled_event

    data = {
        "repository": {"full_name": "o/r"},
        "pull_request": {"number": 7},
        "sender": {"login": "xzawed", "type": "User"},
    }

    with patch(
        "src.webhook.providers.github.SessionLocal",
        side_effect=SQLAlchemyError("connection lost"),
    ):
        result = await _handle_auto_merge_disabled_event(data)

    assert result["status"] == "ignored"


# ── 대상 브랜치 변경 / base change ───────────────────────────────────────────


def _edited(changes):
    return {
        "action": "edited", "changes": changes, "number": 42,
        "repository": {"full_name": "owner/repo"},
        "pull_request": {"number": 42, "title": "t", "head": {"sha": "a" * 40}, "base": {"ref": "release"}},
    }


async def test_only_a_base_change_among_edits_is_analyzed():
    """제목 · 본문만 고친 `edited` 는 무시한다 — 고칠 때마다 AI 리뷰가 돌면 안 된다."""
    from src.webhook.providers import github as gh

    with patch.object(gh.merge_retry_repo, "abandon_stale_for_pr", return_value=0) as abandon, \
            patch.object(gh, "SessionLocal"):
        tasks = BackgroundTasks()
        assert await gh._preprocess_pull_request(_edited({"title": {"from": "x"}}), tasks) == {"status": "ignored"}
        assert (tasks.tasks, abandon.call_count) == ([], 0)

        assert await gh._preprocess_pull_request(_edited({"base": {"ref": {"from": "main"}}}), tasks) is None
    # 예전 점수로 기다리던 머지를 재분석보다 먼저 취소한다 / the waiting merge is cancelled before reanalysis
    assert abandon.call_args.kwargs["current_sha"] is None
    assert [t.func for t in tasks.tasks] == [gh._cancel_native_auto_merge, gh._lift_stale_approvals]


@pytest.mark.parametrize(("state", "cancelled"), [
    ("enabled_pending_merge", True), ("disabled_externally", False), (None, False),
], ids=["우리가 예약함", "이미 풀림", "예약한 적 없음"])
async def test_native_auto_merge_is_cancelled_only_when_we_armed_it(state, cancelled):
    """GitHub 에 걸어 둔 자동 머지는 우리가 건 것만 푼다 — 사람이 직접 켠 것은 건드리지 않는다."""
    from src.webhook.providers import github as gh

    armed = [MagicMock(state=state)] if state == "enabled_pending_merge" else []
    with patch.object(gh, "SessionLocal"), \
            patch.object(gh.merge_attempt_repo, "list_armed_for_pr", return_value=armed), \
            patch.object(gh, "_owner_token", return_value="t"), \
            patch.object(gh, "disable_native_auto_merge", new=AsyncMock(return_value=True)) as disable:
        await gh._cancel_native_auto_merge("owner/repo", 42)
    assert disable.await_count == int(cancelled)


async def test_a_new_commit_cancels_the_waiting_merge_before_reanalysis():
    """새 커밋은 새로 받은 점수로만 머지한다 — 옛 예약을 재분석보다 먼저 푼다."""
    from src.webhook.providers import github as gh

    event = {**_edited({}), "action": "synchronize"}
    tasks = BackgroundTasks()
    with patch.object(gh.merge_retry_repo, "abandon_stale_for_pr", return_value=0), patch.object(gh, "SessionLocal"):
        assert await gh._preprocess_pull_request(event, tasks) is None
    assert [(t.func, t.args) for t in tasks.tasks] == [
        (gh._cancel_native_auto_merge, ("owner/repo", 42, "a" * 40)),
        (gh._lift_stale_approvals, ("owner/repo", 42, "a" * 40)),
    ]


@pytest.mark.parametrize(("analysed", "cancelled"), [
    ("b" * 40, True), ("a" * 40, False), (None, True),
], ids=["앞 커밋의 예약", "이 커밋의 예약", "분석이 지워짐"])
async def test_a_redelivered_push_keeps_the_merge_armed_for_that_commit(analysed, cancelled):
    """같은 push 가 다시 배달돼도 그 커밋으로 걸어 둔 예약은 둔다 — 풀면 다시 걸 분석이 돌지 않는다."""
    from src.webhook.providers import github as gh

    analysis = MagicMock(commit_sha=analysed) if analysed else None
    with patch.object(gh, "SessionLocal"), \
            patch.object(gh.merge_attempt_repo, "list_armed_for_pr", return_value=[MagicMock(analysis_id=3)]), \
            patch.object(gh.analysis_repo, "find_by_id", return_value=analysis), \
            patch.object(gh, "_owner_token", return_value="t"), \
            patch.object(gh, "disable_native_auto_merge", new=AsyncMock(return_value=True)) as disable:
        await gh._cancel_native_auto_merge("owner/repo", 42, "a" * 40)
    assert disable.await_count == int(cancelled)


async def test_a_failed_cancel_does_not_stop_the_reanalysis():
    """취소 작업은 재분석보다 먼저 돈다 — 여기서 예외가 새면 뒤의 분석이 통째로 사라진다."""
    from src.webhook.providers import github as gh

    with patch.object(gh, "SessionLocal"), \
            patch.object(gh.merge_attempt_repo, "list_armed_for_pr", return_value=[MagicMock()]), \
            patch.object(gh, "_owner_token", return_value="t"), \
            patch.object(gh, "disable_native_auto_merge", new=AsyncMock(side_effect=ValueError("not json"))):
        await gh._cancel_native_auto_merge("owner/repo", 42)


async def test_without_an_owner_token_github_is_not_called(caplog):
    """소유자의 토큰이 없으면 예약 취소도 옛 승인 걷기도 GitHub 을 부르지 않고, 못 했다고 남긴다."""
    from src.webhook.providers import github as gh

    with patch.object(gh, "SessionLocal"), \
            patch.object(gh.merge_attempt_repo, "list_armed_for_pr", return_value=[MagicMock()]), \
            patch.object(gh, "_owner_token", return_value=None), \
            patch.object(gh, "disable_native_auto_merge", new=AsyncMock()) as disable, \
            patch.object(gh, "find_app_approvals", new=AsyncMock()) as find:
        await gh._cancel_native_auto_merge("owner/repo", 42)
        await gh._lift_stale_approvals("owner/repo", 42, None)
    assert (disable.await_count, find.await_count) == (0, 0)
    assert "could not cancel" in caplog.text and "approvals not checked" in caplog.text


async def test_every_armed_record_is_closed_when_github_disables_it():
    """예약 기록이 여럿이면 모두 닫는다 — 하나라도 남으면 나중에 사람이 켠 것을 우리 것으로 안다."""
    from src.webhook.providers import github as gh

    event = {**_edited({}), "action": "auto_merge_disabled", "sender": {"login": "u", "type": "User"}}
    with patch.object(gh, "SessionLocal"), \
            patch.object(gh.merge_attempt_repo, "list_armed_for_pr", return_value=[MagicMock(id=9), MagicMock(id=4)]), \
            patch.object(gh.merge_attempt_repo, "mark_disabled_externally", return_value=True) as mark:
        assert await gh._handle_auto_merge_disabled_event(event) == {"status": "accepted"}
    assert [c.kwargs["attempt_id"] for c in mark.call_args_list] == [9, 4]
