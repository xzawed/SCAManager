"""같은 인사이트를 겹쳐 요청해도 Claude 는 한 번만 부른다 (원장 #1940 P2-76).

Overlapping requests for the same insight make one Claude call (ledger #1940 P2-76).

서술은 최대 45초 걸린다. 그동안 새로 고침 · 탭 두 개 · 뒤로 가기로 같은 조각을 다시 요청하면 캐시가 아직 비어 있어
요청마다 유료 호출이 나갔다. 계기 — 실제 SQLite 파일 + `QueuePool`, 요청마다 제 세션, 문이 열릴 때까지 답하지 않는 가짜 Claude.
A narrative takes up to 45 s; a reload, a second tab or Back found the cache still empty and paid again.
Real SQLite file + QueuePool, one session per request, and a fake Claude that answers only once its gate opens.
"""
# pylint: disable=redefined-outer-name,unused-argument
from __future__ import annotations

import asyncio
import gc
from types import SimpleNamespace
from unittest.mock import AsyncMock

import anthropic
import httpx
import pytest

from src.services import dashboard_service, insight_cost_guard, repo_insight_service
from src.services.repo_insight_service import repo_kpi, repo_recurring_issues
from tests.unit.services import test_insight_releases_db_connection as _db

world = _db.world  # 실제 파일 SQLite(QueuePool) + 시드 — 연결을 재는 시험과 같은 픽스처 / the same fixture
pytestmark = pytest.mark.asyncio
_SITES = pytest.mark.parametrize("site", ["dashboard", "repo"])


@pytest.fixture
def claude(world, monkeypatch):
    """문이 열릴 때까지 답하지 않는 Claude — 부른 수를 센다 / a gated Claude that counts its calls."""
    c = SimpleNamespace(calls=0, gate=asyncio.Event(), reply=None)

    async def create(**_kwargs):
        c.calls += 1
        await c.gate.wait()
        if c.reply is None:
            raise anthropic.APIConnectionError(
                request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
        return c.reply

    monkeypatch.setattr(anthropic, "AsyncAnthropic", lambda *_a, **_k: SimpleNamespace(
        messages=SimpleNamespace(create=create), close=AsyncMock()))
    return c


async def _request(world, site, *, days=7, language="ko", user_id="owner", call_claude=True):
    """요청 하나 — 제 세션으로, 라우트와 같은 순서로 / one request on its own session, in the routes' order."""
    user_id = world.user_id if user_id == "owner" else user_id
    with world.make() as db:
        if site == "dashboard":
            return await dashboard_service.insight_narrative(
                db, days, api_key="sk-test", user_id=user_id, language=language, call_claude=call_claude)
        return await repo_insight_service.repo_insight_narrative(
            db, world.repo_id, days, repo_full_name="o/r", kpi=repo_kpi(db, world.repo_id, days),
            recurring=repo_recurring_issues(db, world.repo_id, days), user_id=user_id, language=language,
            call_claude=call_claude)


async def _until(condition, timeout=10.0):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


async def _first_is_out(world, claude, site):
    """첫 요청이 Claude 를 기다리는 중 / the first request is waiting on Claude."""
    claude.reply = _db._text_response(  # pylint: disable=protected-access
        _db._OK_CARDS if site == "dashboard" else _db._OK_REPO)  # pylint: disable=protected-access
    first = asyncio.create_task(_request(world, site))
    await _until(lambda: claude.calls == 1)
    return first


@_SITES
@pytest.mark.parametrize("outcome", ["success", "api_error"])
async def test_overlapping_requests_for_one_insight_pay_once(world, claude, site, outcome):
    """🔴 수정 전 — 요청마다 Claude 를 불렀고, 늦은 쪽은 캐시 저장의 유일 제약에 걸려 500 이었다. 기다린 쪽은 먼저 끝난 결과(실패면 그 실패)를 받는다.
    기다리는 동안 DB 연결을 쥐지 않는다."""
    first = await _first_is_out(world, claude, site)
    if outcome == "api_error":
        claude.reply = None
    others = [asyncio.create_task(_request(world, site)) for _ in range(2)]
    await asyncio.sleep(0.5)
    held = world.engine.pool.checkedout()
    claude.gate.set()
    results = await asyncio.gather(first, *others)

    assert claude.calls == 1
    assert [r["status"] for r in results] == [outcome] * 3
    assert held == 0, f"기다리는 요청이 DB 연결 {held}개를 쥐었다"


@_SITES
@pytest.mark.parametrize("other", [
    pytest.param({"days": 30}, id="other-window"), pytest.param({"language": "en"}, id="other-language"),
    pytest.param({"user_id": 999}, id="other-user"), pytest.param({"user_id": None}, id="no-user"),
])
async def test_a_different_insight_does_not_wait(world, claude, site, other):
    """대조군 — 기간 · 언어 · 사용자가 다르면 다른 결과다. 앞 요청을 기다리지 않는다."""
    first = await _first_is_out(world, claude, site)
    if site == "dashboard" and other.get("user_id") == 999:
        # 다른 사용자는 데이터가 없어 부르지 않고 끝난다 — 기다리지 않는 것만 본다 / no data: ends without a call
        async with asyncio.timeout(10):
            assert (await _request(world, site, **other))["status"] == "no_data"
        claude.gate.set()
        await first
        return
    second = asyncio.create_task(_request(world, site, **other))
    await _until(lambda: claude.calls == 2)
    claude.gate.set()
    assert [r["status"] for r in await asyncio.gather(first, second)] == ["success"] * 2


@_SITES
async def test_the_page_does_not_wait_for_a_running_generation(world, claude, site):
    """페이지(`call_claude=False`)는 자리만 그리고 바로 끝난다 — 생성 중이어도 첫 화면이 늦지 않는다."""
    first = await _first_is_out(world, claude, site)
    async with asyncio.timeout(10):
        assert (await _request(world, site, call_claude=False))["status"] == "pending"
    claude.gate.set()
    await first


@_SITES
async def test_the_next_request_takes_over_when_the_first_is_cancelled(world, claude, site):
    """앞 요청이 취소되면 결과도 실패 기록도 없다 — 기다리던 요청이 이어받아 부르고, 잠금은 남지 않는다."""
    first = await _first_is_out(world, claude, site)
    second = asyncio.create_task(_request(world, site))
    await asyncio.sleep(0.3)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    claude.gate.set()
    assert (await second)["status"] == "success"
    assert claude.calls == 2
    # 취소 예외의 추적 정보가 풀린 잠금을 GC 까지 붙들 수 있다 / the cancel traceback may keep the freed lock until GC
    del first, second
    gc.collect()
    assert not insight_cost_guard._generating  # pylint: disable=protected-access


async def test_the_window_is_snapped_before_requests_are_matched(world, claude):
    """화면 값으로 맞춘 기간이 같으면 같은 인사이트다 — 6일과 7일은 같은 결과를 쓴다."""
    first = await _first_is_out(world, claude, "dashboard")
    second = asyncio.create_task(_request(world, "dashboard", days=6))
    await asyncio.sleep(0.3)
    claude.gate.set()
    assert [r["status"] for r in await asyncio.gather(first, second)] == ["success"] * 2
    assert claude.calls == 1
