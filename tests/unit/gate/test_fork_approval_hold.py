"""fork PR 의 점수가 승인 기준에 닿으면 — 봇이 낸 «변경 요청» 만 걷고, 승인은 사람 몫이라고 남긴다.

GitHub 응답만 지어내고(httpx MockTransport) 판정 · 조회 · 게시는 진짜가 돈다.
When a fork's score reaches the approval threshold: lift only the change request this bot posted and say that a
person approves. Only GitHub's responses are made up.
"""
import asyncio
import json
from unittest.mock import MagicMock, patch

import httpx
import pytest

from src.config_manager.manager import RepoConfigData
from src.gate.actions import GateContext
from src.gate.actions.approve import ApproveAction
from src.gate.actions.auto_merge import AutoMergeAction
from src.gate.github_review import AUTO_REJECT_MARKER
from src.gate.pr_origin import get_pr_repo_ids  # conftest 가 바꾸기 전의 진짜 조회 / the real lookup, before the seed

_AUTO = f"{AUTO_REJECT_MARKER}\n❌ Auto-rejected: score 30 (threshold: below 50)"


def _review(number, body=_AUTO, state="CHANGES_REQUESTED"):
    return {"id": number, "state": state, "body": body}


class _GitHub:
    """PR 하나를 가진 GitHub — 쓰기 요청을 적는다 / one pull request; writes are recorded."""

    def __init__(self, reviews=(), head_repo=2, head_sha="abc", base_repo=1, refused=(), failing_lookups=(),
                 pushed_while_listing=False):
        self.pushed_while_listing = pushed_while_listing
        self.reviews, self.writes, self.lookups = list(reviews), [], 0
        self.refused, self.failing_lookups = refused, failing_lookups
        self.base_repo = base_repo
        self.head_repo, self.head_sha = head_repo, head_sha

    def __call__(self, request):
        path = request.url.path.removeprefix("/repos/o/r")
        if request.method != "GET":
            self.writes.append((request.method, path, json.loads(request.content)))
            refused = path.endswith("/dismissals") and int(path.split("/")[4]) in self.refused
            return httpx.Response(403 if refused else 200, json={})
        if path == "/pulls/7":
            self.lookups += 1
            if self.lookups in self.failing_lookups:
                return httpx.Response(503, json={})
            return httpx.Response(200, json={"head": {"sha": self.head_sha, "repo": {"id": self.head_repo}},
                                             "base": {"repo": {"id": self.base_repo}}, "mergeable_state": "clean"})
        assert path == "/pulls/7/reviews", path
        if self.pushed_while_listing:
            self.head_sha = "newer"
            self.reviews.append(_review(99))
            self.pushed_while_listing = False
        page, size = int(request.url.params.get("page", 1)), int(request.url.params.get("per_page", 30))
        return httpx.Response(200, json=self.reviews[(page - 1) * size:page * size])

    def dismissed(self):
        return [int(p.split("/")[4]) for m, p, _ in self.writes if m == "PUT" and p.endswith("/dismissals")]

    def comments(self):
        return [b["body"] for m, p, b in self.writes if m == "POST" and p == "/issues/7/comments"]

    def posted_reviews(self):
        return [b for m, p, b in self.writes if m == "POST" and p == "/pulls/7/reviews"]


async def _run(github, score=90, actions=(ApproveAction(),), **config):
    """액션을 엔진처럼 나란히 돌리고 판정 기록을 돌려준다 / run the actions side by side like the engine, return the recorded decisions."""
    settings = {"approve_mode": "auto", "auto_merge": False, "approve_threshold": 70,
                "reject_threshold": 50, "merge_threshold": 80, **config}
    ctx = GateContext(repo_name="o/r", pr_number=7, analysis_id=1, result={"score": score}, github_token="t",
                      config=RepoConfigData(repo_full_name="o/r", **settings), score=score, commit_sha="abc")
    async with httpx.AsyncClient(transport=httpx.MockTransport(github)) as client:
        with patch("src.gate.pr_origin.get_pr_repo_ids", new=get_pr_repo_ids), \
             patch("src.gate.pr_origin.get_http_client", return_value=client), \
             patch("src.gate.github_review.get_http_client", return_value=client), \
             patch("src.notifier.github_comment.get_http_client", return_value=client), \
             patch("src.gate.actions.approve.gate_decision_repo") as repo, \
             patch("src.gate.actions.approve.resolve_notification_language", return_value="en"), \
             patch("src.gate.actions.approve.SessionLocal", return_value=MagicMock()):
            await asyncio.gather(*(action.execute(ctx) for action in actions))
    return [call.args[2:4] for call in repo.upsert.call_args_list]


async def test_a_passing_fork_lifts_the_bot_change_request_and_says_a_person_approves():
    github = _GitHub([_review(11)])
    assert await _run(github) == [("skip", "auto")]
    assert github.dismissed() == [11]
    assert github.posted_reviews() == [], "fork 는 승인하지 않는다"
    [comment] = github.comments()
    assert "90" in comment and "fork" in comment
    [message] = [b["message"] for m, _, b in github.writes if m == "PUT"]
    assert message != comment, "걷을 때의 말도 PR 에 보인다 — 같은 글이 두 번 남는다"


async def test_only_the_change_requests_this_bot_posted_are_lifted():
    """부정 통제 — 사람이 낸 것(Telegram 반려 · 주인의 직접 리뷰 · 봇 글을 인용한 리뷰)과 이미 걷힌 것은 그대로 둔다.

    봇은 저장소 주인의 토큰으로 글을 올리므로 작성자로는 가르지 못한다.
    """
    github = _GitHub([
        _review(1, "❌ Rejected by @owner"), _review(2, "Please add tests"), _review(3, f"> {_AUTO}\nI agree"),
        _review(4, None), _review(5, state="DISMISSED"), _review(6, state="COMMENTED"), _review(7),
    ])
    await _run(github)
    assert github.dismissed() == [7]


async def test_change_requests_on_later_pages_are_found():
    github = _GitHub([_review(n, "note", "COMMENTED") for n in range(1, 251)] + [_review(999)])
    await _run(github)
    assert github.dismissed() == [999]


async def test_a_moved_head_leaves_everything_as_it_is():
    """분석한 커밋이 더는 head 가 아니면 걷지 않는다 — 새 커밋은 아직 아무도 보지 않았다."""
    github = _GitHub([_review(11)], head_sha="newer")
    assert await _run(github) == []
    assert github.writes == []


async def test_a_push_while_listing_keeps_the_newer_change_request():
    """🔴 목록을 읽는 사이 새 커밋이 분석돼 «변경 요청» 이 달렸으면, 늦은 분석이 그것을 걷지 않는다."""
    github = _GitHub([_review(11)], pushed_while_listing=True)
    assert await _run(github) == []
    assert github.writes == []


async def test_an_unknown_head_leaves_everything_as_it_is():
    """head 를 물어보지 못했으면 움직였는지 모른다 — 걷기 · 알림 · 기록 모두 하지 않는다."""
    github = _GitHub([_review(11)], failing_lookups=(2,))
    assert await _run(github) == []
    assert (github.lookups, github.writes) == (2, [])


async def test_a_refused_dismissal_does_not_stop_the_rest():
    """하나를 걷지 못해도(권한 · 그사이 걷힘) 나머지를 걷고, 알림과 판정 기록을 남긴다."""
    github = _GitHub([_review(11), _review(22)], refused=(11,))
    assert await _run(github) == [("skip", "auto")]
    assert github.dismissed() == [11, 22]
    assert len(github.comments()) == 1


async def test_the_merge_action_already_explains_the_hold():
    """자동 머지도 같은 PR 에 보류 댓글을 남기는 설정이면 승인 쪽은 댓글을 겹쳐 달지 않는다."""
    github = _GitHub([_review(11)])
    assert await _run(github, auto_merge=True) == [("skip", "auto")]
    assert (github.dismissed(), github.comments()) == ([11], [])


@pytest.mark.parametrize("failing", [1, 2, 3])
async def test_a_failed_lookup_never_lifts_without_an_explanation(failing):
    """🔴 승인과 자동 머지가 나란히 돌 때 조회 하나가 실패해도, 걷기만 하고 말이 없는 PR 은 생기지 않는다."""
    github = _GitHub([_review(11)], failing_lookups=(failing,))
    await _run(github, actions=(ApproveAction(), AutoMergeAction()), auto_merge=True)
    assert bool(github.dismissed()) <= bool(github.comments()), github.writes
    assert github.posted_reviews() == []


async def test_both_actions_together_explain_once():
    github = _GitHub([_review(11)])
    assert await _run(github, actions=(ApproveAction(), AutoMergeAction()), auto_merge=True) == [("skip", "auto")]
    assert (github.dismissed(), len(github.comments())) == ([11], 1)


async def test_auto_merge_below_its_threshold_does_not_explain_it():
    """부정 통제 — 자동 머지 기준에 못 미치면 그쪽은 말이 없으므로 승인 쪽이 남긴다."""
    github = _GitHub([_review(11)])
    await _run(github, score=75, auto_merge=True)
    assert len(github.comments()) == 1


async def test_an_undetermined_origin_changes_nothing():
    """base 리포를 알 수 없으면 fork 라고 단정하지 않는다 — 승인도, 걷기도, 알림도 하지 않는다."""
    github = _GitHub([_review(11)], base_repo=None)
    assert await _run(github) == []
    assert github.writes == []


@pytest.mark.parametrize("score", [30, 60], ids=["below-reject", "between"])
async def test_a_fork_below_the_approval_threshold_keeps_the_change_request(score):
    github = _GitHub([_review(11)])
    await _run(github, score=score)
    assert (github.dismissed(), github.comments()) == ([], [])


async def test_an_automatic_change_request_carries_the_marker():
    """다음 분석이 자기가 낸 것을 알아볼 수 있게 표식을 맨 앞에 둔다."""
    github = _GitHub()
    await _run(github, score=30)
    [review] = github.posted_reviews()
    assert review["event"] == "REQUEST_CHANGES" and review["body"].startswith(AUTO_REJECT_MARKER)


async def test_a_branch_of_this_repository_is_approved_without_touching_reviews():
    """부정 통제 — 이 리포의 브랜치는 전처럼 승인한다(승인이 앞선 변경 요청을 대신한다)."""
    github = _GitHub([_review(11)], head_repo=1)
    assert await _run(github) == [("approve", "auto")]
    assert github.dismissed() == [] and github.posted_reviews()[0]["event"] == "APPROVE"
