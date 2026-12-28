"""분석은 소유자가 있는 저장소만, 그 소유자의 토큰으로만 한다 ([WBS] #2053 A-4).

진짜 파이프라인을 파일 SQLite 위에서 돌린다 — 저장소 행 · 분석 행 · 소실 흔적을 DB 에서 읽어 판정한다.
Only a repository with an owner is analyzed, and only with that owner's token.
"""
# pylint: disable=redefined-outer-name
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from github import BadCredentialsException, GithubException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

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
    score = ScoreResult(total=78, grade="B", code_quality_score=22, security_score=18, breakdown={
        "code_quality": 22, "security": 18, "commit_message": 13, "ai_review": 18, "test_coverage": 7})
    ai = AiReviewResult(commit_score=13, ai_score=18, test_score=7, summary="s", suggestions=[])
    told = []

    async def telegram(*args, **_kwargs):
        told.append((engine.pool.checkedout(), args[2]["text"]))

    monkeypatch.setattr(pipeline, "telegram_post_message", telegram)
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
