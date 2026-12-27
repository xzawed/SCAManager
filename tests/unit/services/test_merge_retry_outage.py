"""머지 재시도 — GitHub 이 답하지 않은 때 · 횟수가 다한 때 · 닫힌 PR 을 나눠 다룬다.

Merge retry: outages, exhausted attempts and closed PRs are handled apart.
"""
# pylint: disable=redefined-outer-name
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.config_manager.manager import RepoConfigData
from src.database import Base
from src.models.analysis import Analysis
from src.models.merge_attempt import MergeAttempt
from src.models.merge_retry import MergeRetryQueue
from src.models.repository import Repository
from src.services.merge_retry_service import process_pending_retries

_SVC = "src.services.merge_retry_service."
_NOW = datetime(2026, 12, 27, 3, 0, tzinfo=timezone.utc)
_OPEN = {"merged": False, "state": "open", "head": {"sha": "abc123"}, "base": {"ref": "main"}}


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _queue(db, *, attempts: int = 5, age: timedelta = timedelta(minutes=10), last: str | None = None):
    repo = Repository(full_name="owner/repo")
    db.add(repo)
    db.commit()
    analysis = Analysis(repo_id=repo.id, commit_sha="abc123", score=85, grade="B", result={})
    db.add(analysis)
    db.commit()
    naive = _NOW.replace(tzinfo=None)
    row = MergeRetryQueue(
        repo_full_name="owner/repo", pr_number=42, analysis_id=analysis.id, commit_sha="abc123", score=85,
        threshold_at_enqueue=75, status="pending", attempts_count=attempts, max_attempts=30,
        next_retry_at=naive - timedelta(seconds=10), notify_chat_id="-100999", created_at=naive - age,
        last_failure_reason=last,
    )
    db.add(row)
    db.commit()
    return row


def _answer(status: int, body: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json=body or {}, request=httpx.Request("GET", "https://api.github.com/x"))


async def _run(db, row, *, get, token="ghp_x", config: dict | None = None, merge=None):
    """워커를 한 번 돌린다 — GitHub 의 PR 조회는 진짜 `_get_pr_data` 를 지난다 / run the worker once."""
    cfg = RepoConfigData(repo_full_name="owner/repo", auto_merge=True, merge_threshold=75, **(config or {}))
    client = AsyncMock()
    client.get = AsyncMock(side_effect=get if isinstance(get, Exception) else None, return_value=get)
    with patch(_SVC + "get_http_client", return_value=client), \
         patch(_SVC + "_resolve_github_token", return_value=token), \
         patch(_SVC + "get_repo_config", return_value=cfg), \
         patch(_SVC + "resolve_notification_language", return_value="ko"), \
         patch(_SVC + "_get_ci_status_safe", new=AsyncMock(return_value="unknown")), \
         patch(_SVC + "merge_pr", new=AsyncMock(return_value=merge)) as merge_call, \
         patch(_SVC + "settings.telegram_bot_token", "1:x"), \
         patch(_SVC + "telegram_post_message", new=AsyncMock()) as told, \
         patch(_SVC + "create_merge_failure_issue", new=AsyncMock()) as issue:
        counts = await process_pending_retries(db, now=_NOW, only_ids=[row.id])
    db.refresh(row)
    return counts, merge_call, [c.args[2]["text"] for c in told.await_args_list], issue


# ── GitHub 이 답하지 않은 때 / outages ──

_SILENCE = [httpx.ConnectTimeout("t"), httpx.ConnectError("c"), httpx.RemoteProtocolError("r"),
            _answer(502), _answer(503), _answer(429)]


@pytest.mark.parametrize("get", _SILENCE, ids=lambda g: str(getattr(g, "status_code", type(g).__name__)))
async def test_an_unanswered_read_does_not_spend_an_attempt(db, get):
    row = _queue(db, attempts=5)
    counts, merge_call, told, _ = await _run(db, row, get=get)
    assert (row.status, row.attempts_count, row.claimed_at) == ("pending", 5, None)
    assert counts["released"] == 1 and not told
    merge_call.assert_not_awaited()


@pytest.mark.parametrize("status", [401, 403, 404])
async def test_a_refusal_spends_an_attempt(db, status):
    """거절은 답이다 — 기다려도 바뀌지 않을 수 있으므로 상한이 끝낸다 / a refusal is an answer."""
    row = _queue(db, attempts=5)
    await _run(db, row, get=_answer(status))
    assert (row.status, row.attempts_count) == ("pending", 6)


async def test_silence_past_the_maximum_age_spends_attempts_again(db):
    """나이 상한을 넘기면 다시 센다 — 답 없는 저장소를 끝없이 두드리지 않는다 / the age bound ends it."""
    row = _queue(db, attempts=5, age=timedelta(hours=25))
    await _run(db, row, get=_answer(503))
    assert row.attempts_count == 6


async def test_an_outage_at_the_last_attempt_does_not_give_up(db):
    row = _queue(db, attempts=29)
    _, _, told, _ = await _run(db, row, get=_answer(503))
    assert (row.status, row.attempts_count) == ("pending", 29) and not told


@pytest.mark.parametrize("get", _SILENCE, ids=lambda g: str(getattr(g, "status_code", type(g).__name__)))
async def test_an_outage_outlasting_the_row_still_ends_it(db, get):
    """횟수도 나이도 다 쓴 행은 GitHub 이 답하지 않아도 끝내고 알린다 — 아니면 매분 영영 되풀이한다."""
    row = _queue(db, attempts=29, age=timedelta(hours=25))
    counts, _, told, _ = await _run(db, row, get=get)
    assert (row.status, counts["abandoned"], counts["released"]) == ("abandoned", 1, 0)
    assert len(told) == 1


_GARBLED = [httpx.Response(200, text="<html>", request=httpx.Request("GET", "https://api.github.com/x")), _answer(200, [])]


@pytest.mark.parametrize("get", _GARBLED, ids=["html", "list"])
async def test_an_unusable_answer_still_ends_an_exhausted_row(db, get):
    """200 이어도 PR 로 읽을 수 없는 답 — 횟수를 다 쓴 행이 매분 되풀이되면 안 된다."""
    row = _queue(db, attempts=29)
    _, _, told, _ = await _run(db, row, get=get)
    assert row.status == "abandoned" and len(told) == 1


@pytest.mark.parametrize("last, attempts, age, kept", [
    ("unstable_ci", 5, 1, "unstable_ci"), (None, 5, 1, "github_unanswered"), ("unstable_ci", 5, 25, "github_unanswered"),
], ids=["세지 않음 — 앞 까닭을 둔다", "앞 까닭이 없음", "센 시도 — 새 까닭"])
async def test_silence_does_not_overwrite_the_last_reason(db, last, attempts, age, kept):
    """세지 않은 조회가 까닭을 덮으면 포기 알림이 틀린 까닭을 말한다."""
    row = _queue(db, attempts=attempts, last=last, age=timedelta(hours=age))
    await _run(db, row, get=_answer(503))
    assert row.last_failure_reason == kept


async def test_an_unanswered_merge_request_is_tried_again(db):
    row = _queue(db, attempts=5)
    counts, _, told, _ = await _run(
        db, row, get=_answer(200, _OPEN), merge=(False, "github_unanswered: HTTP 502", "abc123"))
    assert (row.status, row.attempts_count, row.last_failure_reason) == ("pending", 6, "github_unanswered")
    assert counts["released"] == 1 and not told


# ── 횟수가 다한 때 / attempts used up ──

async def test_giving_up_tells_the_operator_with_the_last_reason(db):
    row = _queue(db, attempts=29, last="unstable_ci")
    counts, merge_call, told, issue = await _run(db, row, get=_answer(200, _OPEN))
    assert (row.status, row.last_failure_reason, counts["abandoned"]) == ("abandoned", "max_attempts_exceeded", 1)
    assert len(told) == 1 and "PR #42" in told[0] and "unstable_ci" in told[0]
    merge_call.assert_not_awaited()
    issue.assert_not_awaited()


async def test_giving_up_opens_an_issue_only_when_the_repo_asked(db):
    row = _queue(db, attempts=29)
    *_, issue = await _run(db, row, get=_answer(200, _OPEN), config={"auto_merge_issue_on_failure": True})
    issue.assert_awaited_once()


async def test_giving_up_without_a_token_still_tells(db):
    row = _queue(db, attempts=29, last="no_token")
    _, _, told, issue = await _run(db, row, get=_answer(200, _OPEN), token=None,
                                   config={"auto_merge_issue_on_failure": True})
    assert row.status == "abandoned" and len(told) == 1 and "no_token" in told[0]
    issue.assert_not_awaited()


async def test_giving_up_when_github_refuses_the_pr_still_tells(db):
    row = _queue(db, attempts=29)
    _, _, told, _ = await _run(db, row, get=_answer(404))
    assert row.status == "abandoned" and len(told) == 1


async def test_the_last_attempt_finding_a_merged_pr_is_a_success(db):
    row = _queue(db, attempts=29)
    _, _, told, _ = await _run(db, row, get=_answer(200, {**_OPEN, "merged": True, "state": "closed"}))
    assert row.status == "succeeded" and not told


# ── 닫힌 PR / closed PRs ──

@pytest.mark.parametrize("attempts", [5, 29])
async def test_a_closed_pr_ends_quietly(db, attempts):
    row = _queue(db, attempts=attempts)
    counts, merge_call, told, issue = await _run(
        db, row, get=_answer(200, {**_OPEN, "state": "closed"}), config={"auto_merge_issue_on_failure": True})
    assert (row.status, row.last_failure_reason, counts["abandoned"]) == ("abandoned", "pr_closed", 1)
    assert not told
    merge_call.assert_not_awaited()
    issue.assert_not_awaited()
    assert [(a.success, a.failure_reason) for a in db.query(MergeAttempt)] == [(False, "pr_closed")]
