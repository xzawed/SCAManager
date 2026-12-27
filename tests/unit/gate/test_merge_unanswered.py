"""머지 요청의 답을 못 받았으면 PR 을 다시 읽고 정한다 — 이미 머지됐으면 성공, 아니면 다시 시도한다.

An unanswered merge request is settled by re-reading the PR: merged is success, anything else is retried.
"""
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from src.gate import merge_reasons
from src.gate.github_review import merge_pr
from src.gate.merge_failure_advisor import get_advice
from src.gate.retry_policy import parse_reason_tag, should_retry

_URL = "https://api.github.com/repos/o/r/pulls/5"


def _res(status: int, body: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json=body or {}, request=httpx.Request("GET", _URL))


_READY = _res(200, {"mergeable_state": "clean", "head": {"sha": "abc"}, "merged": False})
_MERGED = _res(200, {"mergeable_state": "unknown", "head": {"sha": "abc"}, "merged": True})
_SILENCE = [httpx.ReadTimeout("t"), httpx.RemoteProtocolError("r"), _res(500), _res(502), _res(429)]


async def _merge(*, gets: list, put=None):
    client = AsyncMock()
    client.get = AsyncMock(side_effect=gets)
    client.put = AsyncMock(side_effect=[put])
    with patch("src.gate.github_review.get_http_client", return_value=client), \
         patch("src.gate.github_review.settings.merge_unknown_retry_delay", 0), \
         patch("src.gate.github_review.settings.merge_unknown_retry_limit", 2):
        return await merge_pr("t", "o/r", 5, expected_sha="abc"), client


def _name(value) -> str:
    return str(getattr(value, "status_code", type(value).__name__))


@pytest.mark.parametrize("put", _SILENCE, ids=_name)
async def test_a_merge_that_went_through_is_a_success(put):
    result, client = await _merge(gets=[_READY, _MERGED], put=put)
    assert result == (True, None, "abc")
    assert client.put.await_count == 1


@pytest.mark.parametrize("put", _SILENCE, ids=_name)
@pytest.mark.parametrize("reread", [_READY, httpx.ReadTimeout("t"), _res(503)], ids=_name)
async def test_an_unsettled_merge_is_retried(put, reread):
    (ok, reason, sha), _ = await _merge(gets=[_READY, reread], put=put)
    assert (ok, parse_reason_tag(reason), sha) == (False, merge_reasons.GITHUB_UNANSWERED, "abc")


@pytest.mark.parametrize("status, tag", [(403, "permission_denied"), (405, "not_mergeable"), (409, "conflict_sha_changed")])
async def test_a_refused_merge_is_not_read_again(status, tag):
    (ok, reason, _), client = await _merge(gets=[_READY], put=_res(status))
    assert (ok, parse_reason_tag(reason), client.get.await_count) == (False, tag, 1)


async def test_an_unreadable_state_is_silence_not_a_verdict():
    (ok, reason, _), client = await _merge(gets=[_res(503), httpx.ConnectError("c")])
    assert (ok, reason) == (False, merge_reasons.GITHUB_UNANSWERED)
    client.put.assert_not_awaited()


async def test_a_state_github_is_still_computing_stays_its_own_reason():
    unknown = _res(200, {"mergeable_state": "unknown", "head": {"sha": "abc"}})
    (_, reason, _), _ = await _merge(gets=[_res(503), unknown])
    assert reason == merge_reasons.UNKNOWN_STATE_TIMEOUT


@pytest.mark.parametrize("ci, expected", [("running", True), ("passed", True), ("unknown", True), ("failed", False)])
def test_silence_is_waited_out_unless_ci_failed(ci, expected):
    assert should_retry(merge_reasons.GITHUB_UNANSWERED, ci) is expected


@pytest.mark.parametrize("tag", ["github_unanswered", "max_attempts_exceeded"])
@pytest.mark.parametrize("language", ["ko", "en", "ja"])
def test_new_reasons_have_their_own_advice(tag, language):
    assert get_advice(tag, language) != get_advice(None, language)


@pytest.mark.parametrize("language, promise", [("ko", "자동으로"), ("en", "automatically"), ("ja", "自動で")])
def test_the_silence_advice_promises_no_retry(language, promise):
    """조언은 그만둘 때 나간다 — 다시 시도한다고 말하면 반대로 알리는 것이다."""
    assert promise not in get_advice("github_unanswered", language)
