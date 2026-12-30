"""GitHub 호출이 실패했을 때의 로그 — 예외 종류와 상태 코드만 남고 예외 문구(토큰이 섞일 수 있다)는 남지 않는다.

What a failed GitHub call logs: the exception type and the status, never the message, which may hold the token.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.gate import engine, github_review, native_automerge
from src.github_client import graphql
from src.notifier import github_commit_comment, github_issue, merge_failure_issue, railway_issue

_TOKEN = "gho_secret"
_REQUEST = httpx.Request("POST", "https://api.github.com")

# httpx 는 헤더 값이 깨지면 그 값을 문구에 싣는다 / httpx puts a malformed header value into the message
_FAILURES = [
    (httpx.HTTPStatusError(f"x {_TOKEN}", request=_REQUEST, response=httpx.Response(403)), "HTTPStatusError 403"),
    (httpx.LocalProtocolError(f"Illegal header value b'Bearer {_TOKEN}'"), "LocalProtocolError"),
]


async def _engine():
    with patch.object(engine, "_merge_into_analysed_base", AsyncMock(return_value=None)):
        await engine._run_auto_merge_retry(MagicMock(), _TOKEN, "o/r", 7, 90)  # pylint: disable=protected-access


async def _comment():
    await github_commit_comment.post_commit_comment(github_token=_TOKEN, repo_name="o/r", commit_sha="abc", result={})


async def _issue():
    await github_issue.create_low_score_issue(
        github_token=_TOKEN, repo_name="o/r", commit_sha="abc", analysis_id=1, result={})


async def _merge():
    with patch.object(github_review, "get_pr_mergeable_state", AsyncMock(return_value=("clean", "abc"))), \
         patch.object(github_review, "_went_through", AsyncMock(return_value=False)):
        await github_review.merge_pr(_TOKEN, "o/r", 7)


async def _merge_failure_issue():
    await merge_failure_issue.create_merge_failure_issue(
        github_token=_TOKEN, repo_name="o/r", pr_number=7, score=60, threshold=75, reason="r", advice="a")


async def _deploy_failure_issue():
    await railway_issue.create_deploy_failure_issue(
        github_token=_TOKEN, repo_full_name="o/r", event=MagicMock(), logs_tail=None)


_STATE, _CLIENT = "get_pr_mergeable_state", "get_http_client"
_SITES = {
    "자동 머지의 head 조회": (engine, _STATE, _engine, "get_pr_mergeable_state 실패 (pr=7): "),
    "네이티브 자동 머지의 head 조회": (
        native_automerge, _STATE, lambda: native_automerge.enable_or_fallback_with_path(_TOKEN, "o/r", 7),
        "get_pr_mergeable_state 실패 (pr=7): "),
    "머지 가능 여부 조회": (
        github_review, _STATE, lambda: github_review.merge_pr(_TOKEN, "o/r", 7), "mergeable_state 조회 실패 (pr=7): "),
    "커밋 댓글": (github_commit_comment, _CLIENT, _comment, "post_commit_comment 실패 (o/r@abc): "),
    "낮은 점수 이슈": (github_issue, _CLIENT, _issue, "create_low_score_issue 실패 (o/r@abc): "),
    "머지 실패 이슈": (
        merge_failure_issue, _CLIENT, _merge_failure_issue, "create_merge_failure_issue 실패 (o/r, pr=7): "),
    "배포 실패 이슈": (railway_issue, _CLIENT, _deploy_failure_issue, "create_deploy_failure_issue 실패 (o/r): "),
}


@pytest.mark.parametrize("exc, reason", _FAILURES, ids=["거절", "깨진 헤더"])
@pytest.mark.parametrize("site", _SITES)
async def test_a_failed_github_call_logs_the_reason_and_not_the_message(site, exc, reason, caplog):
    module, name, call, line = _SITES[site]
    failing = AsyncMock(side_effect=exc)
    double = failing if name == _STATE else MagicMock(return_value=MagicMock(post=failing, get=failing))
    with patch.object(module, name, double), patch("asyncio.sleep", AsyncMock()):
        await call()
    assert line + reason in [r.getMessage() for r in caplog.records]
    assert _TOKEN not in caplog.text


async def test_an_unanswered_merge_request_logs_the_reason_and_not_the_message(caplog):
    client = MagicMock(put=AsyncMock(side_effect=_FAILURES[1][0]))
    with patch.object(github_review, "get_http_client", return_value=client):
        await _merge()
    assert "PR Merge 실패 (repo=o/r, pr=7): github_unanswered: LocalProtocolError" in [
        r.getMessage() for r in caplog.records]
    assert _TOKEN not in caplog.text


@pytest.mark.parametrize("exc, detail", [
    (httpx.HTTPStatusError(f"x {_TOKEN}", request=_REQUEST, response=httpx.Response(502)), "HTTPStatusError 502"),
    (_FAILURES[1][0], "network: LocalProtocolError"),
], ids=["거절", "깨진 헤더"])
async def test_a_failed_auto_merge_request_keeps_the_message_out_of_its_detail(exc, detail):
    with patch.object(graphql, "graphql_request", AsyncMock(side_effect=exc)):
        result = await graphql.enable_pull_request_auto_merge(_TOKEN, "PR_1")
    assert (result.status, result.detail) == (graphql.ENABLE_API_ERROR, detail)
