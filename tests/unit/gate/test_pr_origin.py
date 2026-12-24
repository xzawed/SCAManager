"""자동 승인 · 자동 머지는 이 리포 안의 브랜치에서 온 PR 에만 한다.

Automatic approval and merge apply only to pull requests whose branch lives in this repository.
"""
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.config_manager.manager import RepoConfigData
from src.gate.actions import GateContext
from src.gate.actions.approve import ApproveAction
from src.gate.actions.auto_merge import AutoMergeAction
from src.gate.pr_origin import get_pr_repo_ids, head_is_in_this_repo

_ARGS = {"github_token": "t", "repo_name": "o/r", "pr_number": 7}
_SAME = (1, 1)
_FORK = (2, 1)
_DELETED_FORK = (None, 1)


def _ctx(score=90, **config):
    settings = {"approve_mode": "auto", "auto_merge": True, "approve_threshold": 70,
                "reject_threshold": 50, "merge_threshold": 80, "notify_chat_id": "-100", **config}
    return GateContext(repo_name="o/r", pr_number=7, analysis_id=1, result={"score": score}, github_token="t",
                       config=RepoConfigData(repo_full_name="o/r", **settings), score=score, commit_sha="abc")


@contextmanager
def _origin(ids=None, error=None):
    """조회 한 곳만 바꾼다 — 판정과 배선은 진짜가 돈다 / only the lookup is replaced."""
    with patch("src.gate.pr_origin.get_pr_repo_ids", new=AsyncMock(return_value=ids, side_effect=error)):
        yield


@contextmanager
def _approve_seams():
    with patch("src.gate.actions.approve.post_github_review", new=AsyncMock()) as review, \
         patch("src.gate.actions.approve.send_gate_request", new=AsyncMock()) as request, \
         patch("src.gate.actions.approve.require_head", new=AsyncMock()), \
         patch("src.gate.actions.approve.find_auto_rejections", new=AsyncMock(return_value=[])), \
         patch("src.gate.actions.approve.dismiss_reviews", new=AsyncMock()), \
         patch("src.notifier.github_comment.post_plain_pr_comment", new=AsyncMock()), \
         patch("src.gate.actions.approve.gate_decision_repo"), \
         patch("src.gate.actions.approve.resolve_notification_language", return_value="en"), \
         patch("src.gate.actions.approve.SessionLocal", return_value=MagicMock()):
        yield review, request


@contextmanager
def _merge_seams():
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as merge, \
         patch("src.notifier.github_comment.post_plain_pr_comment", new=AsyncMock()) as comment:
        yield merge, comment


# ── 판정 / the judgement ──


@pytest.mark.parametrize("ids,expected", [
    (_SAME, True), (_FORK, False), (_DELETED_FORK, False), ((None, None), None), ((1, None), None),
])
async def test_the_judgement_compares_repository_ids(ids, expected):
    """head 리포가 base 리포와 같을 때만 True · base 를 모르면 판정하지 않는다(None)."""
    with _origin(ids):
        assert await head_is_in_this_repo(**_ARGS) is expected


@pytest.mark.parametrize("error", [httpx.ConnectError("down"), ValueError("not json")])
async def test_a_failed_lookup_is_undetermined(error):
    with _origin(error=error):
        assert await head_is_in_this_repo(**_ARGS) is None


@pytest.mark.parametrize("payload,expected", [
    ({"head": {"repo": {"id": 5}}, "base": {"repo": {"id": 5}}}, (5, 5)),
    ({"head": {"repo": None}, "base": {"repo": {"id": 5}}}, (None, 5)),
    ({"head": None, "base": {}}, (None, None)),
])
async def test_the_lookup_reads_both_repository_ids(payload, expected):
    """GitHub 응답의 `head.repo` 는 원본 리포가 지워지면 null 이다."""
    response = httpx.Response(200, json=payload, request=httpx.Request("GET", "https://api.github.com/x"))
    client = MagicMock(get=AsyncMock(return_value=response))
    with patch("src.gate.pr_origin.get_http_client", return_value=client):
        assert await get_pr_repo_ids("t", "o/r", 7) == expected
    assert client.get.await_args.args[0].endswith("/repos/o/r/pulls/7")


# ── 자동 승인 / automatic approval ──


async def test_a_branch_of_this_repository_is_approved():
    with _origin(_SAME), _approve_seams() as (review, _request):
        await ApproveAction().execute(_ctx())
    assert review.await_args.args[3] == "approve"


@pytest.mark.parametrize("origin", [{"ids": _FORK}, {"ids": _DELETED_FORK}, {"error": httpx.ConnectError("down")}],
                         ids=["fork", "deleted-fork", "lookup-failed"])
async def test_other_origins_are_not_approved(origin):
    with _origin(**origin), _approve_seams() as (review, _request):
        await ApproveAction().execute(_ctx())
    review.assert_not_awaited()


async def test_request_changes_does_not_depend_on_the_origin():
    """부정 통제 — 변경 요청은 막는 쪽이라 출처와 상관없이 그대로다."""
    with _origin(_FORK), _approve_seams() as (review, _request):
        await ApproveAction().execute(_ctx(score=10))
    assert review.await_args.args[3] == "reject"


async def test_a_human_decision_does_not_depend_on_the_origin():
    """부정 통제 — 반자동은 사람이 정하므로 요청을 그대로 보낸다."""
    with _origin(_FORK), _approve_seams() as (_review, request), \
         patch("src.gate.actions.approve._score_from_result", return_value=MagicMock()):
        await ApproveAction().execute(_ctx(approve_mode="semi-auto"))
    request.assert_awaited_once()


# ── 자동 머지 / automatic merge ──


async def test_a_branch_of_this_repository_goes_on_to_merge():
    with _origin(_SAME), _merge_seams() as (merge, comment):
        await AutoMergeAction().execute(_ctx())
    merge.assert_awaited_once()
    comment.assert_not_awaited()


@pytest.mark.parametrize("ids", [_FORK, _DELETED_FORK], ids=["fork", "deleted-fork"])
async def test_a_fork_is_not_merged_and_the_pull_request_says_so(ids):
    with _origin(ids), _merge_seams() as (merge, comment):
        await AutoMergeAction().execute(_ctx())
    merge.assert_not_awaited()
    assert "fork" in comment.await_args.args[3]


async def test_a_failed_lookup_holds_the_merge_without_naming_a_reason():
    """출처를 모르면 보류하되, PR 에 «fork» 라고 적지는 않는다."""
    with _origin(error=httpx.ConnectError("down")), _merge_seams() as (merge, comment):
        await AutoMergeAction().execute(_ctx())
    merge.assert_not_awaited()
    comment.assert_not_awaited()


async def test_a_failed_comment_still_holds_the_merge():
    with _origin(_FORK), _merge_seams() as (merge, comment):
        comment.side_effect = httpx.ConnectError("down")
        await AutoMergeAction().execute(_ctx())
    merge.assert_not_awaited()


async def test_a_score_below_the_threshold_gets_no_comment():
    """점수가 머지 기준 아래면 출처를 말할 일이 없다 — 댓글도 조회도 없다."""
    with _merge_seams() as (_merge, comment), \
         patch("src.gate.pr_origin.get_pr_repo_ids", new=AsyncMock(return_value=_FORK)) as lookup:
        await AutoMergeAction().execute(_ctx(score=60))
    lookup.assert_not_awaited()
    comment.assert_not_awaited()
