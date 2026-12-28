"""AI 인사이트 생성 한도 — 기간을 화면 값으로 맞추고, 사용자별 하루 생성 수를 묶고, 같은 것을 겹쳐 만들지 않는다.

AI insight generation limits: snap the window to on-screen values, cap generations per user per day, and never
generate the same insight twice at once.

생성 기간은 화면이 주는 값 가운데 요청을 덮는 가장 작은 값이다(가장 큰 값보다 크면 가장 큰 값).
하루 한도는 호출 기록(`claude_api_calls`)의 `user_id` 로 센다 — 인사이트 경로만 사용자에게 귀속한다(리뷰 경로는 `repo_id`).
The window is the smallest on-screen value covering the request (the largest when beyond them). The daily cap is
counted from the call log's `user_id` (only insight calls are attributed to a user; review calls carry `repo_id`).
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Hashable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from weakref import WeakValueDictionary

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from src import constants
from src.repositories import claude_api_cost_repo
from src.shared.claude_metrics import release_session_before_claude
from src.shared.time_utils import to_naive_utc


# 만드는 중인 인사이트의 잠금 — 쥐거나 기다리는 요청이 없으면 항목이 사라진다(약한 참조). 프로세스마다 따로다.
# Locks for insights being generated; an entry vanishes once nobody holds or awaits it. Per process.
_generating: WeakValueDictionary[Hashable, asyncio.Lock] = WeakValueDictionary()


@asynccontextmanager
async def generation_turn(db: Session, key: Hashable | None) -> AsyncIterator[None]:
    """같은 인사이트(`key`)는 한 번에 한 요청만 만든다 — 겹친 요청은 앞 요청이 끝난 뒤 들어와 캐시를 읽는다.

    `key=None` 이면 기다리지 않는다(캐시하지 않는 호출 · 유료 호출 전에 멈추는 페이지). 기다리기 전에 요청 세션의
    연결을 돌려준다. 앞 요청이 취소됐으면 캐시가 비어 있으니 다음 요청이 이어받아 부른다.
    One request at a time generates a given insight; overlapping ones enter afterwards and read the cache. None never
    waits. The pooled connection is returned before waiting, and a cancelled leader is taken over by the next request.
    """
    if key is None:
        yield
        return
    lock = _generating.setdefault(key, asyncio.Lock())
    # 잠겼는지 보고 가르지 않는다 — 막 풀려 다음 대기자가 깨기 전에는 안 잠긴 것으로 보이는데도 기다린다.
    # Not conditional on locked(): just after a release it reads unlocked while a woken waiter is still ahead.
    await run_in_threadpool(release_session_before_claude, db)
    async with lock:
        yield


def snap_days(days: int, allowed: tuple[int, ...]) -> int:
    """`days` 를 덮는 가장 작은 화면 값 — 그보다 크면 가장 큰 화면 값. 화면 값은 그대로 돌려준다.

    The smallest on-screen value covering `days`, or the largest one when `days` exceeds them all.
    """
    return min((value for value in allowed if value >= days), default=max(allowed))


def daily_limit_reached(db: Session, *, user_id: int, now: datetime | None = None) -> bool:
    """오늘(UTC 자정부터) 이 사용자에게 귀속된 Claude 호출이 하루 한도에 닿았는가.

    Whether today's (UTC) Claude calls attributed to this user reached the daily cap.
    """
    current = to_naive_utc(now or datetime.now(timezone.utc))
    day_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    used = claude_api_cost_repo.count_user_calls_since(db, user_id=user_id, since=day_start)
    return used >= constants.INSIGHT_GENERATIONS_PER_USER_PER_DAY


def limited(latest: dict | None, fallback: dict) -> dict:
    """상한에 닿았을 때의 응답 — 마지막 결과가 있으면 그것에 «오늘 한도» 표시를, 없으면 `fallback`(한도 상태)을.

    The response at the cap: the latest result flagged as limited, or `fallback` (the limit status) when none.
    """
    cap = constants.INSIGHT_GENERATIONS_PER_USER_PER_DAY
    if latest:
        return {**latest, "daily_limit": True, "daily_cap": cap}
    return {**fallback, "daily_cap": cap}
