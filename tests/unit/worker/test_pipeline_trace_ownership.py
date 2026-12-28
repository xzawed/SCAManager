"""소실 흔적은 그것을 대신할 수 있는 실행만 지운다 (회고 2026-12-25 P2-1).

흔적은 (리포, 커밋) 하나를 여러 실행이 나눠 쓴다. push 분석은 PR 전체를 보지 않고, 옛 대상 브랜치의 분석은 새 대상의
판정이 아니다 — 그런 실행이 먼저 끝나며 흔적을 지우면, 아직 도는 분석이 배포 · 재시작에 사라져도 고아 정리가 모른다.
진짜 파이프라인을 파일 SQLite 위에서 겹쳐 돌리고, 도는 쪽을 취소해(배포 · 재시작) 흔적이 남는지 본다.
A breadcrumb is cleared only by a run whose analysis stands in for the one that left it.
"""
# pylint: disable=redefined-outer-name
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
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
from src.repositories import analysis_attempt_repo
from src.scorer.calculator import ScoreResult

_REPO = "owner/trace"
_SHA = "ab" * 20

_PUSH = ("push", {"repository": {"full_name": _REPO}, "after": _SHA, "head_commit": {"id": _SHA, "message": "m"}})


def _pr(number: int = 42, **extra) -> tuple[str, dict]:
    return "pull_request", {"repository": {"full_name": _REPO}, "number": number, "action": "opened",
                            "pull_request": {"head": {"sha": _SHA, "ref": "f"}, "title": "t", "body": ""}, **extra}


_NEW_BASE = _pr(action="edited", changes={"base": {"ref": {"from": "main"}}})


class _World:
    """겹쳐 도는 실행들 — 실행마다 AI 리뷰에서 멈추고, 시험이 끝내거나 취소한다."""

    def __init__(self, make):
        self.make = make
        self._reviewing: asyncio.Queue = asyncio.Queue()

    async def review(self, *_args, **_kwargs):
        gate = asyncio.Event()
        await self._reviewing.put(gate)
        await gate.wait()
        return AiReviewResult(commit_score=13, ai_score=18, test_score=7, summary="s", suggestions=[])

    async def start(self, event):
        """실행을 띄워 AI 리뷰에 들어간 순간 돌려준다 — (태스크, 끝내기 신호)."""
        task = asyncio.create_task(pipeline.run_analysis_pipeline(*event))
        return task, await asyncio.wait_for(self._reviewing.get(), timeout=10)

    @staticmethod
    async def until(cond) -> None:
        async with asyncio.timeout(10):
            while not cond():
                await asyncio.sleep(0.01)

    def traces(self) ->list[tuple[str | None, int | None]]:
        with self.make() as db:
            return [(row.commit_sha, row.pr_number) for row in db.query(AnalysisAttempt).all()]


@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'trace.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine)
    with make() as db:
        owner = User(github_id="7", github_login="o", email="o@x.test", display_name="o", github_access_token="ghp_test")
        db.add(Repository(full_name=_REPO, owner=owner))
        db.commit()
    w = _World(make)
    score = ScoreResult(total=78, grade="B", code_quality_score=22, security_score=18, breakdown={
        "code_quality": 22, "security": 18, "commit_message": 13, "ai_review": 18, "test_coverage": 7})
    files = [ChangedFile("app.py", "x = 1\n", "@@ +1 @@")]
    monkeypatch.setattr(pipeline, "SessionLocal", make)
    monkeypatch.setattr(pipeline, "review_code", w.review)
    with (patch.object(pipeline, "get_pr_files", return_value=files),
          patch.object(pipeline, "get_push_files", return_value=files),
          patch.object(pipeline, "calculate_score", return_value=score),
          patch.object(pipeline, "run_gate_check", new_callable=AsyncMock),
          patch.object(pipeline, "build_notification_tasks", return_value=([], [])),
          patch.object(pipeline, "_run_static_analysis", new_callable=AsyncMock, return_value=[])):
        yield w
    engine.dispose()


async def _finish(run) -> None:
    task, gate = run
    gate.set()
    await asyncio.wait_for(task, timeout=10)


async def _lose(run) -> None:
    task, _gate = run
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.parametrize("lost_first", [True, False], ids=["lost-run-started-first", "lost-run-started-second"])
@pytest.mark.parametrize(("lost", "other"), [(_pr(), _PUSH), (_NEW_BASE, _pr()), (_NEW_BASE, _PUSH)],
                         ids=["pr-vs-push", "new-base-vs-old-base", "new-base-vs-push"])
async def test_a_lesser_run_finishing_does_not_erase_the_trace(world, lost, other, lost_first):
    """🔴 본체 — 덜 본 실행이 끝난 뒤 더 본 실행이 사라지면 흔적이 남는다. 시작 순서와 무관하다."""
    runs = {}
    for name, event in (("lost", lost), ("other", other)) if lost_first else (("other", other), ("lost", lost)):
        runs[name] = await world.start(event)
    await _finish(runs["other"])
    await _lose(runs["lost"])
    assert world.traces() == [(_SHA, 42)], "사라진 PR 분석의 흔적이 없다 — 고아 정리가 못 찾는다"


async def test_a_redelivered_push_does_not_erase_a_running_prs_trace(world):
    """🔴 «이미 분석함» 으로 끝나는 push(재전송)도 도는 PR 분석의 흔적을 지우지 않는다."""
    await _finish(await world.start(_PUSH))
    pr = await world.start(_pr())
    await asyncio.wait_for(pipeline.run_analysis_pipeline(*_PUSH), timeout=10)
    await _lose(pr)
    assert world.traces() == [(_SHA, 42)]


async def test_a_pr_waiting_for_a_slot_keeps_its_trace_when_the_push_finishes(world):
    """🔴 줄을 선 PR 도 같다 — 앞의 push 가 끝나 다른 커밋이 먼저 들어가도, 기다리다 사라진 PR 을 찾는다."""
    with patch.object(pipeline, "PIPELINE_MAX_CONCURRENCY", 1):
        push = await world.start(_PUSH)
        next_up = asyncio.create_task(world.start(("push", {**_PUSH[1], "after": "cd" * 20})))
        await world.until(lambda: len(world.traces()) == 2)
        waiting = asyncio.create_task(pipeline.run_analysis_pipeline(*_pr()))
        await world.until(lambda: pipeline._current_slots().waiting == 2)  # pylint: disable=protected-access
        await asyncio.sleep(0.2)  # 대기 전 흔적 쓰기(워커 스레드)가 끝날 시간
        await _finish(push)
        running = await next_up
        await _lose((waiting, None))
        await _finish(running)
    assert world.traces() == [(_SHA, 42)]


@pytest.mark.parametrize("order", [(0, 1), (1, 0)], ids=["first-ends-first", "second-ends-first"])
@pytest.mark.parametrize("events", [(_PUSH, _pr()), (_pr(), _PUSH), (_pr(), _NEW_BASE), (_PUSH, _NEW_BASE)],
                         ids=["push-pr", "pr-push", "pr-newbase", "push-newbase"])
async def test_runs_that_all_finish_leave_no_trace(world, events, order):
    """대조군 — 모두 정상으로 끝나면 어떤 순서로도 흔적이 0개다(고아 오탐 없음)."""
    runs = [await world.start(e) for e in events]
    for i in order:
        await _finish(runs[i])
    assert world.traces() == []
    with world.make() as db:
        assert db.query(Analysis).one().pr_number == 42


async def test_a_push_lost_after_the_pr_finished_is_not_a_loss(world):
    """대조군 — PR 분석이 저장됐으면 그 커밋은 분석됐다. push 가 사라져도 알리지 않는다."""
    push, pr = await world.start(_PUSH), await world.start(_pr())
    await _finish(pr)
    await _lose(push)
    assert world.traces() == []


async def test_a_lost_prs_trace_survives_another_pr_on_the_same_commit(world):
    """한 커밋에 PR 둘 — 다른 PR 의 실행이 끝나도 사라진 PR 의 흔적은 남는다."""
    lost = await world.start(_pr(7))
    other = await world.start(_pr(42))
    await _lose(lost)
    await _finish(other)
    assert world.traces() == [(_SHA, 7)]


@pytest.mark.parametrize("step", ["queued", "body"])
def test_a_push_finishing_during_the_takeover_leaves_the_prs_trace(world, monkeypatch, step):
    """🔴 PR 이 «흔적이 이미 있다» 를 본 뒤 넘겨받기 전에 push 가 끝나 행을 지워도, PR 의 흔적은 남는다."""
    # pylint: disable=protected-access
    with world.make() as db:
        repo_id = db.query(Repository).one().id
    pipeline._begin_attempt(repo_id, _SHA, None, "push")
    real_restart = analysis_attempt_repo.restart_attempt
    calls = []

    def _push_finishes_first(db, **kwargs):
        if not calls:
            pipeline._finish_attempt(repo_id, _SHA, None, "push")
        calls.append(kwargs)
        return real_restart(db, **kwargs)

    monkeypatch.setattr(analysis_attempt_repo, "restart_attempt", _push_finishes_first)
    if step == "queued":
        pipeline._begin_queued_attempt(_REPO, _SHA, 42, "pull_request")
    else:
        pipeline._begin_attempt(repo_id, _SHA, 42, "pull_request")
    assert calls, "끼어드는 자리를 지나지 않았다 — 이 시험이 재는 것이 없다"
    assert world.traces() == [(_SHA, 42)]
