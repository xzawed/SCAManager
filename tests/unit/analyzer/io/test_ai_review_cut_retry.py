"""출력 상한에서 잘린 리뷰는 effort 를 낮춰 한 번만 더 부른다 (Issue #2119 P2-9 · 사용자 결정 2027-01-01).

A review cut at the output cap is asked once more at a lower effort, inside the existing total time.
응답은 SDK 의 실제 타입(Message)으로 만든다 / responses are real SDK Message objects.
"""
import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import anthropic
import httpx
import pytest
from anthropic.types import Message

from src.analyzer.io import ai_review
from src.analyzer.io.ai_review import review_code

_SONNET = "claude-sonnet-5"
_HAIKU = "claude-haiku-4-5"  # effort 를 받지 않는 판 / takes no effort
_CUT_TEXT = '{"commit_message_score": 18, "direction_score"'


def _review_json(summary: str) -> str:
    return json.dumps({"commit_message_score": 18, "direction_score": 17, "test_score": 10,
                       "summary": summary, "suggestions": []})


def _message(text: str | None, *, stop_reason: str = "end_turn", model: str = _SONNET,
             output_tokens: int = 5) -> Message:
    return Message.model_validate({
        "id": "msg", "type": "message", "role": "assistant", "model": model,
        "content": [{"type": "text", "text": text}] if text is not None else [],
        "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 12, "output_tokens": output_tokens, "cache_read_input_tokens": 0,
                  "cache_creation_input_tokens": 0},
    })


def _cut(text: str = _CUT_TEXT, *, model: str = _SONNET) -> Message:
    return _message(text, stop_reason="max_tokens", model=model, output_tokens=12000)


class _Run:  # pylint: disable=too-few-public-methods
    """한 번의 리뷰 — 결과 · 비용 행 · 보낸 effort · 두 번째 호출의 옵션 / one review and what it sent."""

    def __init__(self, result, client, cost_row):
        self.result = result
        self.efforts = [c.kwargs["output_config"].get("effort") for c in client.messages.create.await_args_list]
        self.rows = [(c.kwargs["status"], c.kwargs.get("error_type", ""), c.kwargs["output_tokens"])
                     for c in cost_row.call_args_list]
        self.models = [c.kwargs["model"] for c in client.messages.create.await_args_list]
        self.options = [c.kwargs for c in client.with_options.call_args_list]


async def _review(answers, *, effort="high", model=_SONNET):
    client = MagicMock()
    client.messages.create = AsyncMock(side_effect=answers)
    client.with_options.return_value = client
    with patch("src.analyzer.io.ai_review.new_async_anthropic", return_value=client), \
         patch("src.analyzer.io.ai_review.aclose_anthropic_client", AsyncMock()), \
         patch("src.analyzer.io.ai_review.log_claude_api_call") as cost_row:
        result = await review_code("sk-test", "feat: add", [("app.py", "+ x = 1")], model=model, effort=effort)
    return _Run(result, client, cost_row)


async def test_a_cut_review_is_asked_again_at_medium_and_the_second_answer_is_used():
    run = await _review([_cut(), _message(_review_json("second"))])
    assert (run.result.status, run.result.summary, run.result.truncated) == ("success", "second", False)
    assert run.efforts == ["high", "medium"]
    # 호출마다 비용 행 하나 — 버린 답의 토큰도 남는다 / one row per call, the discarded one included
    assert run.rows == [("error", "max_tokens", 12000), ("success", "", 5)]


async def test_a_cut_answer_that_still_parses_is_also_asked_again():
    run = await _review([_cut(_review_json("partial")), _message(_review_json("second"))])
    assert (run.result.summary, run.result.truncated) == ("second", False)


async def test_a_finished_review_is_not_asked_again():
    run = await _review([_message(_review_json("first"))])
    assert (run.result.summary, run.efforts, run.rows) == ("first", ["high"], [("success", "", 5)])


@pytest.mark.parametrize("effort, model", [("medium", _SONNET), ("low", _SONNET), ("high", _HAIKU)])
async def test_no_second_call_when_it_would_not_lower_the_effort(effort, model):
    """같은 단계로 다시 부르면 같은 자리에서 잘린다 / the same effort would be cut at the same place."""
    run = await _review([_cut(model=model)], effort=effort, model=model)
    assert run.result.status == "parse_error"
    assert len(run.efforts) == 1 and len(run.rows) == 1


async def test_the_second_call_goes_to_the_model_that_was_cut():
    """Haiku 가 거절해 Sonnet 이 답하다 잘리면 Sonnet 에 다시 묻는다 — 거절한 판을 또 부르지 않는다.
    When Haiku refused and Sonnet's answer was cut, Sonnet is asked again, not the model that refused."""
    run = await _review([_message(None, stop_reason="refusal", model=_HAIKU), _cut(), _message(_review_json("second"))],
                        model=_HAIKU)
    assert (run.result.summary, run.result.used_model) == ("second", _SONNET)
    assert run.models == [_HAIKU, _SONNET, _SONNET]
    assert [row[0] for row in run.rows] == ["refused", "error", "success"]


async def test_a_second_cut_is_the_last_one():
    run = await _review([_cut(), _cut()])
    assert run.result.status == "parse_error"
    assert run.efforts == ["high", "medium"]
    assert run.rows == [("error", "max_tokens", 12000)] * 2


@pytest.mark.parametrize("second, row", [
    (_message(None, stop_reason="refusal"), ("refused", "", 5)),
    (anthropic.APITimeoutError(request=httpx.Request("POST", "http://x")), ("error", "APITimeoutError", 0)),
])
async def test_when_the_second_call_gives_nothing_the_first_answer_is_kept(second, row):
    """두 번째가 실패해도 지금보다 나빠지지 않는다 — 읽히는 첫 답은 절단 표시를 달고 쓴다.
    A failed second call never makes things worse: a parsable first answer is used and stays marked as cut."""
    run = await _review([_cut(_review_json("partial")), second])
    assert (run.result.status, run.result.summary, run.result.truncated) == ("success", "partial", True)
    assert run.rows == [("error", "max_tokens", 12000), row]


async def test_the_second_call_stays_inside_the_existing_total_time(monkeypatch, caplog):
    """합계는 첫 호출부터 180초(지금의 최악 90초 × 2)다 — 남은 시간만 주고 SDK 재시도는 끈다.
    The total is 180 s from the first call; the second call gets what is left, without SDK retries."""
    now = {"t": 1000.0}
    monkeypatch.setattr(ai_review.time, "perf_counter", lambda: now["t"])

    def first_took(seconds):
        async def _answer(**_kwargs):
            now["t"] += seconds
            return _cut()
        return _answer

    async def run(seconds):
        now["t"] = 1000.0
        calls = iter([first_took(seconds), AsyncMock(return_value=_message(_review_json("second")))])

        async def _create(**kwargs):
            return await next(calls)(**kwargs)
        return await _review(_create)

    assert (await run(80)).options == [{"timeout": 90.0, "max_retries": 0}]
    assert (await run(120)).options == [{"timeout": 60.0, "max_retries": 0}]
    with caplog.at_level("INFO", logger=ai_review.logger.name):
        late = await run(150)
    assert late.options == [] and late.result.status == "parse_error", "남은 시간이 모자라면 다시 부르지 않는다"
    assert "not asked again (30s left, lower effort possible=True)" in caplog.text, "부르지 않은 까닭이 로그에 남는다"

    async def slow_write(*_args, **_kwargs):
        now["t"] += 30
    monkeypatch.setattr(ai_review, "record_response", slow_write)
    assert (await run(80)).options == [{"timeout": 70.0, "max_retries": 0}], "행을 쓴 시간도 합계에 든다"


async def test_a_second_call_that_hangs_is_stopped_and_leaves_its_row(monkeypatch):
    monkeypatch.setattr(ai_review, "_REVIEW_TOTAL_SECONDS", 0.05)
    monkeypatch.setattr(ai_review, "_CUT_RETRY_MIN_SECONDS", 0.0)
    calls = iter([0, 30])

    async def _create(**_kwargs):
        await asyncio.sleep(next(calls))
        return _cut(_review_json("partial"))
    run = await asyncio.wait_for(_review(_create), timeout=5)
    assert (run.result.summary, run.result.truncated) == ("partial", True)
    assert run.rows == [("error", "max_tokens", 12000), ("error", "TimeoutError", 0)]


async def test_cancelling_the_second_call_keeps_both_rows():
    started = asyncio.Event()
    calls = iter([0, 30])
    rows = []

    async def _create(**_kwargs):
        wait = next(calls)
        if wait:
            started.set()
        await asyncio.sleep(wait)
        return _cut()
    client = MagicMock()
    client.messages.create = _create
    client.with_options.return_value = client
    with patch("src.analyzer.io.ai_review.new_async_anthropic", return_value=client), \
         patch("src.analyzer.io.ai_review.aclose_anthropic_client", AsyncMock()), \
         patch("src.analyzer.io.ai_review.log_claude_api_call",
               side_effect=lambda **kw: rows.append((kw["status"], kw["output_tokens"]))):
        task = asyncio.create_task(
            review_code("sk-test", "feat: add", [("a.py", "+ x = 1")], model=_SONNET, effort="high"))
        await asyncio.wait_for(started.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert rows == [("error", 12000), ("error", 0)]


async def test_the_second_client_keeps_the_retry_after_cap():
    """`with_options` 로 만든 클라이언트도 Retry-After 상한 미들웨어와 연결 풀을 그대로 쓴다(실제 SDK).
    The derived client keeps the Retry-After cap middleware and the connection pool (real SDK)."""
    client = ai_review.new_async_anthropic(
        api_key="sk-test", timeout=90.0, max_retries=1, caller="t", retry_after_cap=60.0)
    try:
        second = client.with_options(timeout=60.0, max_retries=0)
        assert (second.timeout, second.max_retries) == (60.0, 0)
        assert second._middleware == client._middleware and client._middleware  # pylint: disable=protected-access
        assert second._client is client._client  # pylint: disable=protected-access
    finally:
        await client.close()
