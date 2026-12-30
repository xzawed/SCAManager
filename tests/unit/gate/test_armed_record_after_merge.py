"""자동 머지를 건 뒤 기록을 남기기 전에 머지 이벤트가 먼저 처리돼도 기록이 «대기 중» 으로 남지 않는다 ([WBS] #2119 P2-64).

머지 웹훅은 그때 있는 기록만 닫는다. 기록을 커밋한 뒤 PR 을 한 번 더 읽어, 이미 머지됐으면 우리가 닫는다.
The merge webhook closes only rows that exist when it runs. After committing ours we read the PR once more and close
the row ourselves if it was merged meanwhile.
"""
# pylint: disable=redefined-outer-name
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.config_manager.manager import RepoConfigData
from src.database import Base
from src.gate import engine
from src.gate.native_automerge import PATH_NATIVE_ENABLE, PATH_REST_FALLBACK, MergeOutcome
from src.models.merge_attempt import MergeAttempt
from src.webhook.providers import github as webhook

_SHA = "a" * 40


@pytest.fixture
def world():
    """GitHub 의 PR 한 개와 메모리 DB — `on_read` 는 PR 을 n번째 읽기 직전에 할 일이다."""
    db_engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(db_engine)
    state = MagicMock(pull={"mergeable_state": "blocked", "merged": False,
                            "head": {"sha": _SHA}, "base": {"ref": "main"}}, answer=None, reads=0, on_read={})
    state.sessions = sessionmaker(bind=db_engine)

    async def get(url, **_kwargs):
        state.reads += 1
        if step := state.on_read.get(state.reads):
            await step()
        if isinstance(state.answer, Exception):
            raise state.answer
        return httpx.Response(200, json=state.answer or state.pull, request=httpx.Request("GET", url))

    client = MagicMock(get=AsyncMock(side_effect=get))
    with patch("src.gate.engine.SessionLocal", state.sessions), \
         patch("src.webhook.providers.github.SessionLocal", state.sessions), \
         patch("src.gate.github_review.get_http_client", return_value=client), \
         patch("src.gate.sensitive_paths.sensitive_paths_block_merge", AsyncMock(return_value=False)), \
         patch("src.gate.merge_verifier.verifier_blocks_merge", AsyncMock(return_value=False)), \
         patch("src.gate.engine._notify_merge_failure", AsyncMock()) as state.notified:
        yield state
    db_engine.dispose()


async def _gate(world, *, retry, path=PATH_NATIVE_ENABLE, arming=None):
    async def arm(*_args, **_kwargs):
        if arming:
            await arming()
        return MergeOutcome(ok=True, reason=None, head_sha=_SHA, path=path)

    config = RepoConfigData(repo_full_name="o/r", auto_merge=True, merge_threshold=75, notify_chat_id="-1")
    with patch("src.gate.engine.native_enable_with_path", arm), \
         patch.object(engine.settings, "merge_retry_enabled", retry):
        await engine._run_auto_merge(  # pylint: disable=protected-access
            config, "tok", "o/r", 7, 80, analysis_id=1, result={"pr_base_ref": "main"}, analyzed_sha=_SHA)
    with world.sessions() as db:
        return [(row.state, row.merged_at) for row in db.query(MergeAttempt).order_by(MergeAttempt.id)]


def _github_merges(world):
    """GitHub 이 머지하고 머지 이벤트가 곧바로 처리된다."""
    async def step():
        world.pull["merged"] = True
        await webhook._record_actual_merge("o/r", 7)  # pylint: disable=protected-access
    return step


_MODES = pytest.mark.parametrize("retry", [True, False], ids=["retry", "legacy"])


@_MODES
async def test_a_merge_handled_before_our_record_closes_it(world, retry):
    """예약하자마자 머지됐고, 웹훅은 닫을 기록을 찾지 못했다 — 뒤에 적힌 기록을 우리가 닫는다."""
    [(state, merged_at)] = await _gate(world, retry=retry, arming=_github_merges(world))
    assert state == "actually_merged"
    assert merged_at is not None
    world.notified.assert_not_awaited()


@_MODES
async def test_every_moment_of_the_merge_ends_closed(world, retry):
    """머지가 우리의 어느 PR 조회 직전에 끼어들어도 «대기 중» 으로 남지 않는다."""
    await _gate(world, retry=retry)
    reads = world.reads
    assert reads >= 3
    for moment in range(1, reads + 1):
        with world.sessions() as db:
            db.query(MergeAttempt).delete()
            db.commit()
        world.pull["merged"] = False
        world.reads, world.on_read = 0, {moment: _github_merges(world)}
        assert [state for state, _at in await _gate(world, retry=retry)] == ["actually_merged"], moment


@_MODES
async def test_an_open_pr_stays_pending(world, retry):
    assert await _gate(world, retry=retry) == [("enabled_pending_merge", None)]


@_MODES
@pytest.mark.parametrize("answer", [
    httpx.ConnectTimeout("slow"), ["not", "a", "pr"], {"message": "Not Found"},
], ids=["no-answer", "not-an-object", "not-a-pr"])
async def test_an_unreadable_answer_leaves_the_record_as_it_was(world, retry, answer):
    """마지막 확인을 읽지 못하면 «대기 중» 그대로다 — 아직 안 온 머지는 웹훅이 닫고, 이미 지나간 머지는 남는다. 예외도 실패 알림도 없다."""
    await _gate(world, retry=retry)
    last = world.reads
    with world.sessions() as db:
        db.query(MergeAttempt).delete()
        db.commit()

    async def break_it():
        world.answer = answer
    world.reads, world.on_read = 0, {last: break_it}
    assert await _gate(world, retry=retry) == [("enabled_pending_merge", None)]
    world.notified.assert_not_awaited()


@_MODES
async def test_a_direct_merge_is_not_read_again(world, retry):
    """우리가 직접 머지했으면 기다리는 것이 없다 — 조회를 더하지 않는다."""
    [(state, _merged_at)] = await _gate(world, retry=retry, path=PATH_REST_FALLBACK)
    direct = world.reads
    world.reads = 0
    await _gate(world, retry=retry)
    assert state == "direct_merged"
    assert world.reads > direct
