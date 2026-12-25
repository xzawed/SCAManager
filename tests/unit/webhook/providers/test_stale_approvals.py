"""새 커밋이 오거나 대상 브랜치가 바뀌면 이 앱이 앞서 붙인 승인을 걷는다 — 사람이 낸 승인은 건드리지 않는다.

GitHub 응답만 지어내고(httpx MockTransport) 조회 · 판정 · 걷기는 진짜가 돈다.
Lift the approvals this app posted once the PR's commit or base changes; never one a person wrote.
"""
import json
from unittest.mock import patch

import httpx
import pytest
from fastapi import BackgroundTasks

from src.gate import github_review
from src.gate.github_review import HeadMovedError, approval_marker, post_github_review
from src.webhook.providers import github as gh

_OLD, _NEW = "a" * 40, "b" * 40


def _approval(number, commit=_OLD, body=None, state="APPROVED", listed_on=None):
    body = f"{approval_marker(commit)}\n✅" if body is None else body
    return {"id": number, "state": state, "body": body, "commit_id": listed_on or commit}


class _GitHub:
    """PR 하나를 가진 GitHub — 쓰기 요청을 적는다 / one pull request; writes are recorded."""

    def __init__(self, reviews=(), base="main", status=200):
        self.reviews, self.base, self.status, self.writes = list(reviews), base, status, []

    def __call__(self, request):
        path = request.url.path.removeprefix("/repos/o/r/pulls/7")
        if request.method != "GET":
            self.writes.append((request.method, path, json.loads(request.content)))
            return httpx.Response(200, json={})
        if path == "/reviews":
            return httpx.Response(self.status, json=self.reviews)
        return httpx.Response(200, json={"head": {"sha": _NEW}, "base": {"ref": self.base}, "mergeable_state": "clean"})

    def dismissed(self):
        return [int(p.split("/")[2]) for m, p, _ in self.writes if m == "PUT" and p.endswith("/dismissals")]


async def _lift(github, new_sha):
    async with httpx.AsyncClient(transport=httpx.MockTransport(github)) as client:
        with patch.object(github_review, "get_http_client", return_value=client), \
                patch.object(gh, "SessionLocal"), patch.object(gh, "get_repo_config"), \
                patch.object(gh, "resolve_notification_language", return_value="ko"), \
                patch.object(gh, "_owner_token", return_value="t"):
            await gh._lift_stale_approvals("o/r", 7, new_sha)


async def _post(github, decision="approve", **binding):
    async with httpx.AsyncClient(transport=httpx.MockTransport(github)) as client:
        with patch.object(github_review, "get_http_client", return_value=client):
            await post_github_review("t", "o/r", 7, decision, "본문", **binding)


async def test_a_new_commit_lifts_only_our_approvals_of_older_commits():
    github = _GitHub([
        _approval(1), _approval(2, commit=_NEW), _approval(3, body="LGTM"), _approval(4, state="DISMISSED"),
        _approval(5, state="COMMENTED"), _approval(6, body=""), _approval(7, body=f"> {approval_marker(_OLD)}\n인용"),
        {**_approval(8), "body": None},
    ])
    await _lift(github, _NEW)
    assert github.dismissed() == [1]


async def test_the_analysed_commit_is_read_from_our_own_marker():
    """GitHub 이 옛 리뷰의 `commit_id` 를 새 head 로 바꿔 보여 줘도 옛 분석의 승인은 걷는다."""
    github = _GitHub([_approval(1, listed_on=_NEW), _approval(2, commit=_NEW, listed_on=_OLD)])
    await _lift(github, _NEW)
    assert github.dismissed() == [1]


async def test_nothing_is_written_when_no_approval_is_stale():
    github = _GitHub([_approval(1, commit=_NEW), _approval(2, body="LGTM")])
    await _lift(github, _NEW)
    assert github.writes == []


async def test_a_base_change_lifts_our_approval_of_the_same_commit_too():
    github = _GitHub([_approval(1), _approval(2, commit=_NEW), _approval(3, body="LGTM", commit=_NEW),
                       _approval(4, commit=None)])
    await _lift(github, None)
    assert github.dismissed() == [1, 2, 4]


@pytest.mark.parametrize("status", [403, 503])
async def test_a_failed_lookup_does_not_stop_the_analysis(status):
    """걷기는 분석보다 먼저 돈다 — 여기서 예외가 새면 뒤의 분석이 사라진다."""
    github = _GitHub([_approval(1)], status=status)
    await _lift(github, _NEW)
    assert github.writes == []


async def test_an_unexpected_error_does_not_stop_the_analysis():
    with patch.object(gh, "_owner_token", side_effect=RuntimeError("boom")), patch.object(gh, "SessionLocal"):
        await gh._lift_stale_approvals("o/r", 7, _NEW)


async def test_only_approvals_carry_the_marker():
    """표식이 있어야 다음 커밋 때 걷을 수 있다 — 자동 승인과 텔레그램 승인이 같은 함수를 지난다."""
    github = _GitHub()
    await _post(github, commit_id=_NEW)
    await _post(github, decision="reject", commit_id=_NEW)
    approve, reject = (body for _, _, body in github.writes)
    assert approve["body"] == f"<!-- scamanager:approve {_NEW} -->\n본문" and reject["body"] == "본문"


@pytest.mark.parametrize(("live", "posted"), [("main", 1), ("release", 0), ("", 0)], ids=["그대로", "바뀜", "못 읽음"])
async def test_a_review_is_posted_only_onto_the_analysed_base(live, posted):
    """예전 대상으로 돌던 분석이 걷기 뒤에 승인을 다시 붙이지 못한다."""
    github = _GitHub(base=live)
    if posted:
        await _post(github, commit_id=_NEW, base_ref="main")
    else:
        with pytest.raises(HeadMovedError):
            await _post(github, commit_id=_NEW, base_ref="main")
    assert len(github.writes) == posted


def _event(action, **extra):
    return {"action": action, "number": 7, "repository": {"full_name": "o/r"},
            "pull_request": {"number": 7, "head": {"sha": _NEW}, "base": {"ref": "main"}}, **extra}


@pytest.mark.parametrize(("event", "args"), [
    (_event("synchronize"), [("o/r", 7, _NEW)]),
    (_event("edited", changes={"base": {"ref": {"from": "x"}}}), [("o/r", 7, None)]),
    (_event("edited", changes={"title": {"from": "x"}}), []),
    (_event("opened"), []),
], ids=["새 커밋", "대상 변경", "제목 수정", "열림"])
async def test_which_events_lift_approvals(event, args):
    tasks = BackgroundTasks()
    with patch.object(gh, "SessionLocal"), patch.object(gh.merge_retry_repo, "abandon_stale_for_pr", return_value=0):
        await gh._preprocess_pull_request(event, tasks)
    assert [t.args for t in tasks.tasks if t.func is gh._lift_stale_approvals] == args
