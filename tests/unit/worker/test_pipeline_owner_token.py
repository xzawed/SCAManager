"""분석은 소유자가 있는 저장소만, 그 소유자의 토큰으로만 한다 ([WBS] #2053 A-4).

진짜 파이프라인을 파일 SQLite 위에서 돌린다 — 저장소 행 · 분석 행 · 소실 흔적을 DB 에서 읽어 판정한다.
Only a repository with an owner is analyzed, and only with that owner's token.
"""
# pylint: disable=redefined-outer-name,protected-access
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from github import BadCredentialsException, GithubException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import src.notifier.telegram as telegram
import src.worker.pipeline as pipeline
from src.analyzer.io.ai_review import AiReviewResult
from src.database import Base
from src.github_client.diff import ChangedFile
from src.models.analysis import Analysis
from src.models.analysis_attempt import AnalysisAttempt
from src.models.repository import Repository
from src.models.user import User
from src.scorer.calculator import ScoreResult

_REPO = "owner/repo"
_SHA = "cd" * 20
_PUSH = {"repository": {"full_name": _REPO}, "after": _SHA, "head_commit": {"id": _SHA, "message": "m"}}


@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'owner.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine)
    monkeypatch.setattr(pipeline, "SessionLocal", make)
    monkeypatch.setattr(pipeline, "_login_notice_at", {})
    score = ScoreResult(total=78, grade="B", code_quality_score=22, security_score=18, breakdown={
        "code_quality": 22, "security": 18, "commit_message": 13, "ai_review": 18, "test_coverage": 7})
    ai = AiReviewResult(commit_score=13, ai_score=18, test_score=7, summary="s", suggestions=[])
    told = []

    async def send(*args, **_kwargs):
        told.append((engine.pool.checkedout(), args[2]["text"]))
        return True

    monkeypatch.setattr(pipeline, "telegram_post_message", send)
    with (patch.object(pipeline, "get_push_files", return_value=[ChangedFile("a.py", "x = 1\n", "@@ +1 @@")]) as files,
          patch.object(pipeline, "review_code", new_callable=AsyncMock, return_value=ai) as review,
          patch.object(pipeline, "calculate_score", return_value=score),
          patch.object(pipeline, "build_notification_tasks", return_value=([], [])),
          patch.object(pipeline, "_run_static_analysis", new_callable=AsyncMock, return_value=[])):
        yield SimpleNamespace(make=make, files=files, review=review, told=told)
    engine.dispose()


def _add_repo(world, *, owner: bool, token: str | None = None) -> None:
    user = User(github_id="7", github_login="o", email="o@x.test", display_name="o", github_access_token=token)
    with world.make() as db:
        db.add(Repository(full_name=_REPO, owner=user if owner else None))
        db.commit()


def _rows(world) -> tuple[int, ...]:
    with world.make() as db:
        return tuple(db.query(model).count() for model in (Repository, Analysis, AnalysisAttempt))


@pytest.mark.parametrize("registered", [False, True], ids=["unregistered", "without-an-owner"])
async def test_a_repo_without_an_owner_is_not_analyzed(world, caplog, registered):
    """등록하지 않은 저장소의 이벤트는 행도 만들지 않고, 소유자가 없는 저장소는 그대로 둔다."""
    if registered:
        _add_repo(world, owner=False)
    await pipeline.run_analysis_pipeline("push", _PUSH)
    assert _rows(world) == (int(registered), 0, 0)
    assert (world.files.call_count, world.review.await_count, world.told) == (0, 0, [])
    assert "/repos/add" in caplog.text


@pytest.mark.parametrize("token", [None, ""])
async def test_an_owner_without_a_token_is_told_to_log_in(world, token):
    """다른 토큰으로 대신하지 않고, 흔적을 남기지 않으며, DB 연결을 놓은 뒤 알린다."""
    _add_repo(world, owner=True, token=token)
    await pipeline.run_analysis_pipeline("push", _PUSH)
    assert _rows(world) == (1, 0, 0)
    assert (world.files.call_count, world.review.await_count) == (0, 0)
    [(held, message)] = world.told
    assert held == 0, "Telegram 을 기다리며 DB 연결을 쥐었다"
    assert _REPO in message


async def test_after_the_owner_logs_in_the_same_commit_is_analyzed(world):
    """토큰이 생기면 같은 커밋도 분석한다 — 앞의 거절이 중복으로 남지 않는다."""
    _add_repo(world, owner=True)
    await pipeline.run_analysis_pipeline("push", _PUSH)
    with world.make() as db:
        db.query(User).one().github_access_token = "ghp_owner"
        db.commit()
    await pipeline.run_analysis_pipeline("push", _PUSH)
    assert _rows(world) == (1, 1, 0)
    assert world.files.call_args.args[0] == "ghp_owner"
    assert len(world.told) == 1


async def test_a_token_github_refuses_is_treated_as_a_missing_one(world):
    """소유자가 GitHub 에서 앱 연결을 풀면 토큰은 남아 있어도 401 이다 — 똑같이 다시 로그인하라고 알린다."""
    _add_repo(world, owner=True, token="ghp_revoked")
    world.files.side_effect = BadCredentialsException(401, {"message": "Bad credentials"}, {})
    await pipeline.run_analysis_pipeline("push", _PUSH)
    assert _rows(world) == (1, 0, 0)
    [(held, message)] = world.told
    assert held == 0 and _REPO in message


async def test_another_github_failure_is_still_a_lost_analysis(world):
    """대조 — 401 이 아닌 실패는 로그인 문제가 아니다. 흔적이 남아 다시 돌릴 수 있다."""
    _add_repo(world, owner=True, token="ghp_owner")
    world.files.side_effect = GithubException(502, {"message": "Bad gateway"}, {})
    await pipeline.run_analysis_pipeline("push", _PUSH)
    assert (_rows(world), world.told) == ((1, 0, 1), [])


def _event(sha: str) -> dict:
    return {**_PUSH, "after": sha, "head_commit": {"id": sha, "message": "m"}}


async def _push(*shas: str) -> None:
    for sha in shas:
        await pipeline.run_analysis_pipeline("push", _event(sha * 40))


async def test_the_same_repo_is_told_once_a_day_not_once_per_event(world, caplog):
    """로그인이 풀린 저장소에 이벤트가 이어져도 알림은 하루 한 번이다 — 건너뛴 이벤트는 로그에 남는다.
    One notice a day however many events arrive; every skipped event is still logged."""
    _add_repo(world, owner=True)
    await _push("a", "b", "c")
    assert len(world.told) == 1
    assert caplog.text.count("owner must log in") == 3
    pipeline._login_notice_at[_REPO] -= pipeline._LOGIN_NOTICE_INTERVAL_SECONDS
    await _push("d", "e")
    assert len(world.told) == 2


async def test_another_repo_still_gets_its_own_notice(world):
    """한 저장소의 알림이 다른 저장소의 알림을 막지 않고, 하루 지난 표식은 함께 치워진다."""
    _add_repo(world, owner=True)
    now = pipeline.time.monotonic()
    pipeline._login_notice_at.update({"owner/other": now, "owner/old": now - pipeline._LOGIN_NOTICE_INTERVAL_SECONDS})
    await _push("a")
    assert len(world.told) == 1
    assert set(pipeline._login_notice_at) == {"owner/other", _REPO}


async def test_a_login_that_breaks_again_is_told_at_once(world):
    """다시 로그인해 분석이 된 뒤 또 풀리면 하루를 기다리지 않고 알린다. / A working login resets the interval."""
    _add_repo(world, owner=True, token="ghp_owner")
    refused = BadCredentialsException(401, {"message": "Bad credentials"}, {})
    world.files.side_effect = refused
    await _push("a")
    world.files.side_effect = None
    await _push("b")
    world.files.side_effect = refused
    await _push("c")
    assert len(world.told) == 2


async def test_a_notice_that_was_not_sent_is_tried_again(world, monkeypatch):
    """전송에 실패한 알림은 보낸 것으로 세지 않는다. / A failed send does not start the interval."""
    _add_repo(world, owner=True)
    send = AsyncMock(side_effect=[httpx.ConnectError("down"), True])
    monkeypatch.setattr(pipeline, "telegram_post_message", send)
    await _push("a", "b", "c")
    assert send.await_count == 2


@pytest.mark.parametrize("refusal", [403, 400, 500], ids=["bot-blocked", "bad-request", "server-error"])
async def test_a_notice_telegram_refused_is_tried_again(world, monkeypatch, refusal):
    """진짜 전송 함수로 잰다 — 봇 차단(403)은 예외 없이 끝나지만 전달된 것이 아니다.
    Measured with the real sender: a blocked bot (403) raises nothing, yet nothing was delivered."""
    _add_repo(world, owner=True)
    request = httpx.Request("POST", "https://telegram.test")
    client = SimpleNamespace(post=AsyncMock(side_effect=[httpx.Response(code, request=request) for code in (refusal, 200)]))
    monkeypatch.setattr(pipeline, "telegram_post_message", telegram.telegram_post_message)
    monkeypatch.setattr(telegram, "get_http_client", lambda: client)
    monkeypatch.setattr(telegram, "_telegram_bot_blocked_streak", 0)
    await _push("a", "b", "c")
    assert client.post.await_count == 2


async def test_events_that_arrive_together_send_one_notice(world, monkeypatch):
    """전송을 기다리는 사이 온 이벤트도 다시 보내지 않는다. / Events arriving while the send is pending stay silent."""
    _add_repo(world, owner=True)
    sent = []

    async def slow(*_args, **_kwargs):
        sent.append(1)
        await asyncio.sleep(0.05)
        return True

    monkeypatch.setattr(pipeline, "telegram_post_message", slow)
    await asyncio.gather(*(pipeline._tell_owner_to_log_in(_REPO) for _ in range(3)))
    assert len(sent) == 1
