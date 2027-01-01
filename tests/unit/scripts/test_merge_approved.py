"""사용자가 승인한 head 로만 머지하는 스크립트 (회고 원장 L06).
Merge only at the head the user approved (retro ledger L06).

판정(`decide`)은 표로 돌리고 — 막는 값과 통과하는 값을 같은 표에 심는다 — `main` 은 가짜 실행기로 «조건이 하나라도
안 맞으면 댓글도 머지도 나가지 않는다» 와 «맞으면 승인 기록 댓글 뒤 승인한 head 로 정확히 한 번 머지한다» 를 잰다.
실제 gh · git 은 부르지 않는다. --head 가 지금 head 의 앞자리인 것만으로는 승인이 아니다 — 본문은
`**사용자 승인**` 으로 시작하는 기록이어야 하고, 스크립트 자신의 «머지 승인 기록» 은 세지 않는다.
decide() is table-tested; main() is wired against a fake runner (no real gh/git calls).
"""
import json
from pathlib import Path
import sys
from datetime import datetime, timezone

import pytest

from scripts import merge_approved as ma

_HEAD = "9c01d5c2" + "0" * 32
_TREE = "1" * 40
_MERGE = "f" * 40
_REQUIRED = ["E2E (Playwright)", "pytest + Codecov + SonarCloud"]
_GREEN = [{"name": "E2E (Playwright)", "bucket": "pass"},
          {"name": "pytest + Codecov + SonarCloud", "bucket": "pass"},
          {"name": "codecov/patch", "bucket": "skipping", "startedAt": "2026-11-01T00:00:00Z"}]
_APPROVAL = "머지 승인합니다"
_COMMENT_URL = "https://github.com/example/repo/pull/1836#issuecomment-1917"
_REVIEW_URL = "https://github.com/example/repo/pull/1836#pullrequestreview-1918"
# 사용자가 답한 시각 — 이 파일의 어떤 기록 시각보다 이르다 / earlier than every posting time in this file
_RESPONDED = "2026-10-31T23:59Z"
# 스크립트가 올린 기록 댓글의 주소 — gh pr comment 가 표준 출력에 찍는다 / printed by gh pr comment
_POSTED_URL = "https://github.com/example/repo/pull/1836#issuecomment-5555"
_NOW = datetime(2026, 11, 27, 1, 30, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _check_log(tmp_path, monkeypatch):
    """묻기 전 점검 기록은 이 PC 의 홈에 쌓인다 — 시험은 임시 폴더에 쓴다 / keep tests out of the home folder."""
    path = tmp_path / "merge-checks.jsonl"
    monkeypatch.setattr(ma, "_CHECK_LOG", path)
    return path


def _approval_body(head=_HEAD, approval=_APPROVAL, responded=_RESPONDED, visual=None):
    """사용자 승인 기록 — 첫 줄 · head 줄 · 발화 줄 · 옮겨 적음 · 응답 시각 줄 · (화면이 바뀌면) 화면을 본 발화 줄."""
    return "\n".join(["**사용자 승인**", f"- head: `{head}`", f"- 발화: «{approval}»",
                      f"- 옮겨 적음 · 응답 시각: {responded}", *([f"- 화면을 본 발화: «{visual}»"] if visual else [])])


def _record(body, *, kind="comment", ident=1917, author="owner",
            when="2026-11-27T01:02:03Z", url=_COMMENT_URL, state="APPROVED"):
    """decide 가 읽는 기록 — gather 가 gh 응답에서 만드는 꼴."""
    rec = {"id": ident, "body": body, "author": author, "html_url": url}
    if kind == "review":
        rec["submitted_at"] = when
        rec["state"] = state
    else:
        rec["created_at"] = when
    return rec


def _raw_comment(body, *, ident=1917, author="owner", created_at="2026-11-27T01:02:03Z", url=_COMMENT_URL):
    """gh 이슈 댓글 원형 / a raw issue-comment payload."""
    return {"id": ident, "body": body, "user": {"login": author}, "created_at": created_at, "html_url": url}


def _raw_review(body, *, ident=1918, author="owner", submitted_at="2026-11-27T02:03:04Z",
                url=_REVIEW_URL, state="APPROVED"):
    """gh 리뷰 원형 / a raw pull-request review payload."""
    return {"id": ident, "body": body, "user": {"login": author}, "state": state,
            "submitted_at": submitted_at, "html_url": url}


def _state(**over):
    state = {
        "state": "OPEN", "draft": False, "base": "main", "head": _HEAD,
        "files": ["src/services/x.py", "tests/unit/test_x.py"], "changed_files": 2,
        "checks": [dict(c) for c in _GREEN], "required": list(_REQUIRED),
        "head_tree": _TREE, "merged_tree": _TREE,
        # 통과 기준선 — 사용자 승인 기록. --head 짧은 SHA 는 승인이 아니다.
        "comments": [_record(_approval_body())], "reviews": [],
        # 리뷰 스레드 없음 — 열린 스레드가 있으면 막는다(원장 #1963 N01 P1-2)
        "threads": [],
    }
    state.update(over)
    return state


def _decide(state, *, head=_HEAD[:8], approval=_APPROVAL, visual=None, tested_tree=None, responded_at=None):
    return ma.decide(state, head=head, approval=approval, visual=visual, tested_tree=tested_tree,
                     responded_at=responded_at)


def _with_bucket(name, bucket):
    return [dict(c, bucket=bucket) if c["name"] == name else dict(c) for c in _GREEN]


_THREAD_URL = "https://github.com/example/repo/pull/1836#discussion_r2001"


def _thread(resolved, *, author="cursor", url=_THREAD_URL):
    """decide 가 읽는 스레드 — gather 가 GraphQL 응답에서 만드는 꼴."""
    return {"resolved": resolved, "author": author, "url": url}


def _raw_thread(resolved, *, author="cursor", url=_THREAD_URL):
    """GraphQL reviewThreads 의 노드 원형 / a raw reviewThreads node."""
    return {"isResolved": resolved, "comments": {"nodes": [{"author": {"login": author}, "url": url}]}}


def _thread_payload(nodes, *, more=False):
    """`gh api graphql` 응답 전체 / the whole GraphQL answer."""
    return {"data": {"repository": {"pullRequest": {"reviewThreads": {
        "pageInfo": {"hasNextPage": more}, "nodes": nodes}}}}}


# --- 1. 판정 — 머지해도 되는 때 ---------------------------------------------------


def test_approved_head_with_green_checks_may_merge():
    """승인 기록이 지금 head 와 발화를 적고, 짧은 --head 는 그 앞자리일 뿐이며, 검사·트리가 맞으면 통과."""
    assert _decide(_state()) == []


def test_full_sha_head_is_accepted():
    assert _decide(_state(), head=_HEAD) == []


def test_combined_tree_tested_separately_may_merge():
    """main 이 앞서 합친 트리가 head 트리와 다를 때 — 그 합친 트리를 돌렸으면(`--tested-tree`) 머지한다."""
    combined = "2" * 40
    assert _decide(_state(merged_tree=combined), tested_tree=combined) == []


# --- 2. 판정 — 막아야 하는 때 (값 하나만 바꾼다 — 나머지는 위의 통과 상태) --------------


@pytest.mark.parametrize("over,kwargs,needle", [
    # 승인 뒤 push — 승인은 그 순간의 head 에 묶인다
    ({"head": "a" * 40}, {}, "승인 뒤 바뀌었다"),
    ({"head": ""}, {}, "승인 뒤 바뀌었다"),
    # 닫힘 · 머지됨 · 초안 · 초안 여부를 못 읽음 · base 가 main 이 아님
    ({"state": "MERGED"}, {}, "열린 비초안"),
    ({"state": "CLOSED"}, {}, "열린 비초안"),
    ({"draft": True}, {}, "열린 비초안"),
    ({"draft": None}, {}, "열린 비초안"),
    ({"base": "develop"}, {}, "base"),
    # 검사 — 진행 중 · 실패 · 취소 · 비어 있음 · 못 읽음 · required 가 통과 목록에 없음 · required 목록을 못 읽음
    ({"checks": _with_bucket("E2E (Playwright)", "pending")}, {}, "pending"),
    ({"checks": _with_bucket("codecov/patch", "fail")}, {}, "fail"),
    ({"checks": _with_bucket("E2E (Playwright)", "cancel")}, {}, "cancel"),
    ({"checks": []}, {}, "하나도"),
    ({"checks": None}, {}, "하나도"),
    ({"checks": {"name": "E2E (Playwright)", "bucket": "pass"}}, {}, "하나도"),
    ({"checks": [*_GREEN, "E2E (Playwright)"]}, {}, "꼴을 못 읽었다"),
    ({"checks": [c for c in _GREEN if c["name"] != "E2E (Playwright)"]}, {}, "required 검사 «E2E"),
    ({"required": []}, {}, "required 검사 목록"),
    ({"required": None}, {}, "required 검사 목록"),
    # 승인 발화 · head 꼴
    ({}, {"approval": "   "}, "승인 발화"),
    ({}, {"head": "9c01d5"}, "16진수"),
    ({}, {"head": "zzzzzzzz"}, "16진수"),
    ({}, {"head": ""}, "16진수"),
    # 트리 — 합친 트리 ≠ 시험한 트리 · 충돌 · 시험한 트리를 모름
    ({"merged_tree": "2" * 40}, {}, "합친 트리"),
    ({"merged_tree": ""}, {}, "(충돌)"),
    ({"head_tree": ""}, {}, "시험한 트리를 모른다"),
    ({}, {"tested_tree": "2" * 40}, "합친 트리"),
    # 끝 줄바꿈 — `$` 는 그 앞에서도 맞는다(Grok da1b75aa 반례 그대로)
    ({"merged_tree": "a" * 40 + "\n"}, {"tested_tree": "a" * 40 + "\n"}, "시험한 트리를 모른다"),
    ({}, {"head": _HEAD[:8] + "\n"}, "16진수"),
])
def test_refuses_when_one_condition_fails(over, kwargs, needle):
    problems = _decide(_state(**over), **kwargs)
    assert problems, f"막아야 하는데 통과했다: {over} {kwargs}"
    assert any(needle in p for p in problems), problems


# --- 3. 시각 변경 — 위임으로 덮지 않는다 ------------------------------------------------


# witness-corpus: 시각 결함 사고 PR 이 실제로 바꾼 화면 파일 — #1791(375px 줄바꿈 · 원인은 한국어 문구 길이) · #1792 · #1755 · #1795
_INCIDENT_VISUAL_PATHS = [
    "src/i18n/translations/ko.json",   # #1791 — 머지 뒤 처음 본 375px 줄바꿈의 원인이 문구 길이
    "src/templates/dashboard.html",    # #1791
    "src/static/css/components.css",   # #1792 — 그 줄바꿈의 수정
    "src/templates/overview.html",     # #1755
    "src/templates/settings.html",     # #1795 — 승인 뒤 더한 시각 변경
]


@pytest.mark.parametrize("path", _INCIDENT_VISUAL_PATHS)
def test_visual_change_needs_the_users_visual_confirmation(path):
    state = _state(files=["src/services/x.py", path], changed_files=2,
                   comments=[_record(_approval_body(visual="화면 확인했습니다"))])
    assert any("시각 변경" in p for p in _decide(state)), "화면 확인 발화 없이 시각 변경 PR 이 통과했다"
    assert _decide(state, visual="화면 확인했습니다") == []
    assert any("시각 변경" in p for p in _decide(state, visual="  ")), "빈 발화가 화면 확인으로 읽혔다"


@pytest.mark.parametrize("recorded", [None, "다른 화면을 봤습니다", "화면 확인했습니다 "])
def test_the_visual_utterance_must_be_on_the_approval_record(recorded):
    """🔴 `--visual` 은 명령을 치는 쪽이 적는다 — 승인 기록에 같은 발화가 없으면 PR 에서 되짚을 수 없다."""
    state = _state(files=["src/templates/base.html"], changed_files=1,
                   comments=[_record(_approval_body(visual=recorded))])
    problems = _decide(state, visual="화면 확인했습니다")
    assert len(problems) == 1 and "- 화면을 본 발화: «화면 확인했습니다»" in problems[0], problems


def test_a_corrected_record_with_the_visual_line_is_enough():
    """줄을 빠뜨린 기록 뒤에 고친 기록을 올리면 된다 — 앞의 것을 지우지 않아도 막히지 않는다."""
    state = _state(files=["src/templates/base.html"], changed_files=1, comments=[
        _record(_approval_body()), _record(_approval_body(visual="봤습니다"), ident=1918, when="2026-11-27T01:05:03Z")])
    assert _decide(state, visual="봤습니다") == []


def test_the_offered_record_carries_the_visual_line_only_for_a_visual_change():
    """승인 기록 양식 — 화면이 바뀌는 PR 이면 그 줄까지 내민다."""
    screen = _decide(_state(files=["src/templates/base.html"], changed_files=1, comments=[]), visual="봤습니다")
    plain = _decide(_state(comments=[]))
    assert any("- 화면을 본 발화: «봤습니다»" in p for p in screen)
    assert not any("화면을 본 발화" in p for p in plain)


# witness-corpus: 화면 데이터를 바꾸지만 시각 변경으로 치지 않는 경계 — 라우트 로직(#1755 · #1840 이 실제로 바꿨다)
_UI_LOGIC_PATHS = ["src/ui/routes/overview.py", "src/ui/error_page.py"]


@pytest.mark.parametrize("path", _UI_LOGIC_PATHS)
def test_ui_route_logic_is_the_visual_boundary(path):
    """데이터 로직만 바꾼 PR 은 화면 확인을 요구하지 않는다 — 넓히려면 이 경계를 일부러 옮긴다."""
    assert _decide(_state(files=[path], changed_files=1)) == []


def test_visual_prefix_is_anchored_to_the_src_directories():
    """`docs/templates/` 처럼 같은 이름의 다른 폴더는 시각 변경이 아니다 — 앞에서부터 맞춘다."""
    state = _state(files=["docs/templates/pr.md", "tests/unit/static/x.py"], changed_files=2)
    assert _decide(state) == []


@pytest.mark.parametrize("changed", [150, None, "2", True])
def test_unreadable_file_list_counts_as_a_visual_change(changed):
    """바꾼 파일 수와 읽은 목록이 다르거나 수를 못 읽으면 — 못 잰 것은 시각 변경으로 본다.
    목록이 한 개라 `True == 1` 이 «다 읽음» 으로 새는지도 함께 본다(bool 은 int 가 아니다)."""
    state = _state(changed_files=changed, files=["src/services/x.py"],
                   comments=[_record(_approval_body(visual="화면 확인했습니다"))])
    assert any("다 못 읽었다" in p for p in _decide(state)), changed
    assert _decide(state, visual="화면 확인했습니다") == []


# --- 4. main — 가짜 실행기 ---------------------------------------------------------


class _Fake:
    """명령 앞머리로 답을 고르는 가짜 실행기 — 부른 명령을 모두 적는다 / a fake runner that records every call."""

    def __init__(self, *, view=None, checks=None, merged_tree=_TREE, merge_commit_tree=_TREE, fail=None,
                 comments=None, reviews=None, comment_pages=None, threads=None, thread_payload=None,
                 thread_payloads=None, raise_on=None, posted_url=_POSTED_URL, check_runs=None):
        self.view = view or {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD,
                             "changedFiles": 1, "files": [{"path": "src/services/x.py"}]}
        self.checks = _GREEN if checks is None else checks
        self.merged_tree, self.merge_commit_tree, self.fail = merged_tree, merge_commit_tree, fail
        # None = 지금 head 40자리와 발화를 담은 댓글 한 건. 빈 목록은 «승인 댓글 없음».
        self.comments, self.reviews, self.comment_pages = comments, reviews, comment_pages
        # 리뷰 스레드 — None 은 스레드 없음. thread_payload 는 GraphQL 응답 전체를 바꾼다.
        self.thread_payload = thread_payload if thread_payload is not None else _thread_payload(threads or [])
        # 읽을 때마다 다음 답 — 판정 뒤에 스레드가 생기는 꼴 / successive answers, for a thread opened after the check
        self.thread_payloads = list(thread_payloads) if thread_payloads is not None else None
        # (명령 앞 세 낱말, 예외) — 그 명령을 띄우다 난 예외 / an exception raised when that command starts
        self.raise_on = raise_on
        self.posted_url = posted_url
        self.check_runs = check_runs  # check-runs 응답 전체 — None 은 읽을 수 없는 꼴 / None = an unreadable payload
        self.worktrees = ""
        self.ledger = None
        self.calls = []

    def _comment_json(self):
        """`--paginate --slurp` 꼴 — 바깥 배열이 페이지, 안쪽이 댓글."""
        if self.comment_pages is not None:
            return json.dumps(self.comment_pages)
        page = [_raw_comment(_approval_body())] if self.comments is None else self.comments
        return json.dumps([page])

    def _review_json(self):
        page = [] if self.reviews is None else self.reviews
        return json.dumps([page])

    def __call__(self, args, ok_codes=frozenset({0})):
        self.calls.append(list(args))
        if self.fail and args[:3] == self.fail:
            raise ma.CommandFailed(args, 1)
        if self.raise_on and args[:3] == self.raise_on[0]:
            raise self.raise_on[1]
        head = args[:3]
        if head == ["gh", "pr", "view"]:
            return json.dumps({"mergeCommit": {"oid": _MERGE}} if args[-1] == "mergeCommit" else self.view)
        if head == ["gh", "pr", "checks"]:
            assert 8 in ok_codes, "진행 중(8)일 때도 JSON 을 읽어야 한다"
            return json.dumps(self.checks)
        if head == ["gh", "issue", "view"]:
            return json.dumps({"body": self.ledger or _LEDGER})  # 원장 본문 — 4f 절의 표본 / the ledger sample of section 4f
        if head == ["gh", "pr", "comment"]:
            return self.posted_url + "\n"
        if args[:4] == ["gh", "api", "-X", "PATCH"]:
            return "{}"
        if head == ["gh", "api", "graphql"]:
            if self.thread_payloads:
                return json.dumps(self.thread_payloads.pop(0))
            # 묻지 않은 값은 주지 않는다 — 진짜 GraphQL 처럼 / like the real API, only what the query asks for
            asked = json.dumps(self.thread_payload)
            return asked if any("createdAt" in part for part in args) else asked.replace('"createdAt"', '"unasked"')
        if args[:2] == ["gh", "api"]:
            endpoint = next((part for part in args if part.startswith("repos/")), "")
            if endpoint.endswith("/comments"):
                return self._comment_json()
            if endpoint.endswith("/reviews"):
                return self._review_json()
            if "/check-runs" in endpoint:
                return json.dumps(self.check_runs)
            return json.dumps(_REQUIRED)
        if head == ["git", "rev-parse", f"{_HEAD}^{{tree}}"]:
            return _TREE + "\n"
        if head == ["git", "rev-parse", f"{_MERGE}^{{tree}}"]:
            return self.merge_commit_tree + "\n"
        if head == ["git", "merge-tree", "--write-tree"]:
            return self.merged_tree + "\n"
        if args == ["git", "worktree", "list", "--porcelain"]:
            return self.worktrees
        return ""

    def sent(self, verb):
        return [c for c in self.calls if c[:3] == ["gh", "pr", verb]]


def _main(fake, *extra, approval=_APPROVAL, now=_NOW):
    lines = []
    code = ma.main(["1836", "--head", _HEAD[:8], "--approval", approval, *extra], run=fake, out=lines.append,
                   now=now)
    return code, "\n".join(lines)


def test_a_merge_with_an_unexpected_tree_still_gives_the_pull_command():
    code, out = _main(_Fake(merge_commit_tree="d" * 40))
    assert code == 3 and "git pull --ff-only" in out, out


@pytest.mark.parametrize(("worktrees", "command"), [
    ("worktree F:/repo main\nHEAD 1\nbranch refs/heads/main\n\nworktree F:/wt/a\nHEAD 2\n",
     '`git -C "F:/repo main" switch main && git -C "F:/repo main" pull --ff-only`'),
    ("", "`git switch main && git pull --ff-only`"),
], ids=["known", "unreadable"])
def test_every_merge_ends_with_the_command_that_updates_the_main_checkout(worktrees, command):
    """🔴 어느 파일을 바꿨든 당기는 명령을 준다 — 리포 훅은 주 체크아웃의 파일로 돈다. 기능 브랜치에 있으면 pull 만으로는 main 이 안 온다."""
    fake = _Fake()
    fake.worktrees = worktrees
    code, out = _main(fake)
    assert code == 0 and command in out, out


@pytest.mark.parametrize("path", [".claude/settings.json", "CLAUDE.md", "scripts/check_main_red.py"])
@pytest.mark.parametrize("tree", [_TREE, "d" * 40], ids=["same-tree", "other-tree"])
def test_every_pull_the_gate_prints_names_the_main_checkout(path, tree):
    """🔴 훅 표면 안내도 같은 경로를 쓴다 — 워크트리에서 그대로 치면 경로 없는 명령은 그 워크트리를 옮긴다."""
    fake = _Fake(view={"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD,
                       "changedFiles": 1, "files": [{"path": path}]}, merge_commit_tree=tree)
    fake.worktrees = "worktree F:/repo main\nHEAD 1\nbranch refs/heads/feat/x\n"
    code, out = _main(fake)
    assert code == (0 if tree == _TREE else 3), out
    assert out.count("pull --ff-only") == out.count('git -C "F:/repo main" pull --ff-only') >= 1, out
    assert out.count("switch main") == out.count('git -C "F:/repo main" switch main'), out


@pytest.mark.parametrize(("files", "needle"), [
    ([".claude/settings.json", "src/x.py"], "다음 호출부터"),
    ([".claude/hooks/block_credential_dump.py"], "git pull --ff-only"),
    (["scripts/check_main_red.py"], "git pull --ff-only"),
])
def test_after_merge_notes_point_at_the_main_checkout(files, needle):
    """🔴 훅 표면을 바꾼 머지는 주 체크아웃을 당겨야 적용된다 — 11-15~21 10 PR 이 4~6일 꺼져 있었다(원장 #1917 M01)."""
    notes = ma.after_merge_notes(files)
    assert len(notes) == 1 and needle in notes[0]


# witness-corpus: 11-15~21 창에서 실제로 바뀐 경로 — 주 체크아웃이 낡아 꺼져 있던 훅 표면(원장 #1917 P1-2 증거 diff)과 같은 창의 세션 무관 경로(CI · 운영 이미지 · 앱 · 문서)
_WINDOW_PATHS = [
    (".claude/hooks/block_credential_dump.py", True),
    (".claude/workflows/retrospective.mjs", True),
    (".claude/hooks/posttool_pytest_smoke.py", True),
    ("scripts/retro_scope.py", True),
    ("CLAUDE.md", True),
    ("requirements-semgrep.txt", False),
    ("src/config.py", False),
    (".github/workflows/ci.yml", False),
    ("docs/workflow/verify.md", False),
]


@pytest.mark.parametrize(("path", "needs_note"), _WINDOW_PATHS)
def test_window_paths_get_a_note_exactly_when_they_feed_the_session(path, needs_note):
    """🔴 경계를 사건 쪽에서 잰다 — 세션에 먹히는 경로는 안내가 나오고, 같은 창의 세션 무관 경로는 조용하다."""
    assert bool(ma.after_merge_notes([path])) is needs_note, path


def test_settings_note_says_hooks_apply_from_the_next_call_not_after_a_restart():
    """settings.json 의 훅 · permissions 는 당기면 다음 호출부터 돌았다(관측 3회 — 원장 #1963 N05 P2-53 · N06 P2-59).
    «재시작해야 적용» 은 그 관측과 어긋난 거짓 🔴 였다. 그 밖의 키(model · env · plugins)는 재지 않았다고 말한다(Grok e0459854 WEAKENED).
    Hooks and permissions applied on the next call; other keys are stated as unmeasured."""
    note = ma.after_merge_notes([".claude/settings.json"])[0]
    assert "다음 호출부터" in note and "미끼" in note, note
    assert "재지 않았다" in note, note
    assert "다시 시작해야 적용" not in note and "🔴" not in note, note


def test_claude_md_note_claims_nothing_it_did_not_measure():
    """CLAUDE.md — 하네스가 디스크 변경을 알린 관측은 있지만 규칙이 지금 세션에 적용되는지는 재지 않았다(Grok e0459854)."""
    note = ma.after_merge_notes(["CLAUDE.md"])[0]
    assert "재지 않았다" in note and "git pull --ff-only" in note, note
    assert "적용된다" not in note, note


def test_hook_and_script_note_claims_only_the_observed_staleness():
    """관측된 것은 «당기기 전엔 옛 판이 돈다» 다 — «다음 호출부터 적용» 은 재지 않았다(Grok e0459854 2차 WEAKENED).
    settings.json 쪽도 관측한 키(훅 matcher · permissions.deny)만 «돌았다» 고 말한다."""
    note = ma.after_merge_notes(["scripts/merge_approved.py"])[0]
    assert "옛 판" in note and "다음 호출부터" not in note and "적용된다" not in note, note
    # 11-15~21 에 주 체크아웃은 기능 브랜치에 있었다 — pull 만으로는 main 이 안 온다(Grok e0459854 3차)
    assert "git switch main && git pull --ff-only" in note, note
    settings = ma.after_merge_notes([".claude/settings.json"])[0]
    assert "permissions.deny" in settings and "permissions.allow" in settings, settings


def test_both_session_files_get_one_note_each():
    notes = ma.after_merge_notes([".claude/settings.json", "CLAUDE.md", "scripts/x.py"])
    assert len(notes) == 2 and "settings.json" in notes[0] and "CLAUDE.md" in notes[1], notes


def test_after_merge_notes_are_silent_outside_the_hook_surface():
    """부정 통제 — 앱 · 문서만 바꾼 머지는 주 체크아웃을 당길 이유가 없다(소음이 되면 아무도 안 읽는다)."""
    assert ma.after_merge_notes(["src/services/x.py", "docs/workflow/verify.md", "tests/unit/scripts/test_x.py"]) == []


def test_main_prints_the_restart_note_after_merging_a_hook_registration_change():
    fake = _Fake(view={"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD,
                       "changedFiles": 1, "files": [{"path": ".claude/settings.json"}]})
    code, out = _main(fake)
    assert code == 0, out
    assert out.index("✅") < out.index("다음 호출부터"), "머지 성공 줄 뒤에 와야 한다"


def test_main_comments_then_merges_once_at_the_approved_head():
    fake = _Fake()
    code, out = _main(fake)
    assert code == 0, out
    comments, merges = fake.sent("comment"), fake.sent("merge")
    assert len(comments) == 1 and len(merges) == 1, fake.calls
    assert fake.calls.index(comments[0]) < fake.calls.index(merges[0]), "승인 기록보다 머지가 먼저 나갔다"
    assert merges[0][merges[0].index("--match-head-commit") + 1] == _HEAD, "승인한 head 전체로 묶지 않았다"
    assert "--squash" in merges[0]
    body = comments[0][comments[0].index("--body") + 1]
    assert "«머지 승인합니다»" in body and _HEAD in body and _SCREEN_FILES_UNCHANGED in body


def test_main_does_not_post_an_approval_record_with_a_secret_or_personal_shape():
    """🔴 머지 기록 댓글도 공개 쓰기다 — 게시 전 검사 훅은 gh 로 시작하는 명령만 보므로 이 스크립트가 올리기 전에 잰다.
    꼴이 있으면 댓글도 머지도 하지 않고, 종류 · 개수만 알린다(원장 #1940 M03 P2-16).
    The merge record is a public write the hook never sees; it is scanned here and nothing is sent on a hit."""
    approval = "머지 승인합니다 " + "someone.private" + "@" + "mailhost.io"
    fake = _Fake(comments=[_raw_comment(_approval_body(approval=approval))])
    code, out = _main(fake, approval=approval)
    assert code == 1, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls
    assert "email 1" in out and "mailhost" not in out, out


def test_check_mode_reports_a_secret_shaped_record_too():
    """`--check` 도 같은 막힘을 알린다 — 조건만 보는 실행이 «충족» 이라고 말하면 실제 머지에서 처음 막힌다."""
    approval = "머지 승인합니다 " + "someone.private" + "@" + "mailhost.io"
    fake = _Fake(comments=[_raw_comment(_approval_body(approval=approval))])
    code, out = _main(fake, "--check", approval=approval)
    assert code == 1 and "email 1" in out, out


@pytest.mark.parametrize("fake_kwargs", [
    {"view": {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": "a" * 40,
              "changedFiles": 1, "files": [{"path": "src/services/x.py"}]}},
    {"checks": _with_bucket("E2E (Playwright)", "pending")},
    {"view": {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD,
              "changedFiles": 1, "files": [{"path": "src/templates/base.html"}]}},
    {"merged_tree": "2" * 40},
])
def test_main_sends_nothing_when_a_condition_fails(fake_kwargs):
    fake = _Fake(**fake_kwargs)
    code, out = _main(fake)
    assert code == 1, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


def test_merge_tree_conflict_refuses():
    """merge-tree 가 충돌(종료 1)이면 합친 트리가 없다 — 막는다."""
    fake = _Fake(fail=["git", "merge-tree", "--write-tree"])
    code, out = _main(fake)
    assert code == 1 and "(충돌)" in out, out
    assert not fake.sent("merge")


def test_check_mode_sends_nothing():
    fake = _Fake()
    code, out = _main(fake, "--check")
    assert code == 0, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


def test_unreadable_facts_refuse_before_anything_is_sent():
    fake = _Fake(fail=["gh", "pr", "view"])
    code, out = _main(fake)
    assert code == 2, out
    assert not fake.sent("comment") and not fake.sent("merge")


def test_merge_commit_tree_mismatch_is_reported_loudly():
    fake = _Fake(merge_commit_tree="3" * 40)
    code, out = _main(fake)
    assert code == 3 and "≠ 시험한 트리" in out, out


def _posted(fake):
    sent = fake.sent("comment")
    assert len(sent) == 1, fake.calls
    return sent[0][sent[0].index("--body") + 1]


# 화면 확인 줄 — 관문이 잰 것(세 접두의 파일 변경 없음)만 말한다(원장 #1963 N05 P2-49 · Grok e0459854 SURVIVES)
_SCREEN_FILES_UNCHANGED = "화면 파일(src/templates · src/static · src/i18n) 변경 없음 — 그 밖의 시각 변경은 재지 않았다"


def test_record_does_not_claim_no_visual_change_for_a_docs_and_screenshot_pr():
    """README · 스크린샷만 바꾼 PR(#1954)에도 «시각 변경 없음» 이 남았다 — 잰 것은 세 접두뿐이다."""
    view = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD,
            "changedFiles": 2, "files": [{"path": "README.md"}, {"path": "docs/screenshots/overview.png"}]}
    fake = _Fake(view=view)
    code, out = _main(fake)
    assert code == 0, out
    body = _posted(fake)
    assert _SCREEN_FILES_UNCHANGED in body and "시각 변경 없음" not in body, body


# --- 4a. 리뷰 스레드 — 열린 지적을 읽지 않고 머지하지 않는다 (원장 #1963 N01 P1-2) ------------


def test_resolved_review_threads_may_merge():
    assert _decide(_state(threads=[_thread(True), _thread(True, author="owner")])) == []


def test_an_unresolved_thread_refuses_and_says_where_it_is():
    """열린 스레드 하나 — 막고, 누가 어디에 단 지적인지 알린다(읽으러 갈 곳)."""
    problems = _decide(_state(threads=[_thread(True), _thread(False)]))
    assert len(problems) == 1, problems
    assert "리뷰 스레드가 열려 있다" in problems[0] and _THREAD_URL in problems[0] and "cursor" in problems[0]


def test_every_unresolved_thread_is_listed():
    other = _THREAD_URL.replace("2001", "2002")
    problems = _decide(_state(threads=[_thread(False), _thread(False, url=other)]))
    assert [p for p in problems if _THREAD_URL in p] and [p for p in problems if other in p], problems


@pytest.mark.parametrize("resolved", [None, "true", "True", 1])
def test_a_resolution_that_is_not_exactly_true_refuses(resolved):
    """True 만 닫힘이다 — 빠짐 · 글자 · 1 은 닫혔다는 기록이 아니다(1 == True 로 새지 않게)."""
    assert any("리뷰 스레드가 열려 있다" in p for p in _decide(_state(threads=[_thread(resolved)])))


@pytest.mark.parametrize("threads", [None, {}, "[]", [None], [["x"]]])
def test_unreadable_threads_refuse(threads):
    assert any("리뷰 스레드를 못 읽었다" in p for p in _decide(_state(threads=threads)))


def test_missing_threads_refuse():
    """판정 입력에 스레드가 아예 없으면 — 빈 목록(«스레드 없음»)과 구별해 막는다."""
    state = _state()
    del state["threads"]
    assert any("리뷰 스레드를 못 읽었다" in p for p in _decide(state))


def test_main_reads_threads_with_read_only_queries_and_records_the_count():
    """판정 때 한 번, 기록 댓글 직전에 한 번 — 둘 다 읽기 질의다. 기록은 다시 읽은 수를 적는다."""
    fake = _Fake(threads=[_raw_thread(True), _raw_thread(True)])
    code, out = _main(fake)
    assert code == 0, out
    calls = [c for c in fake.calls if c[:3] == ["gh", "api", "graphql"]]
    assert len(calls) == 2, fake.calls
    for call in calls:
        query = next(part for part in call if part.startswith("query="))
        assert "reviewThreads" in query and "mutation" not in query, query
        assert "number=1836" in call, call
    assert fake.calls.index(calls[1]) < fake.calls.index(fake.sent("comment")[0]), "다시 읽기가 기록 댓글보다 늦다"
    assert "- 리뷰 스레드: 2개 모두 resolved(기록 직전에 다시 읽음)" in _posted(fake)


def test_no_threads_are_recorded_as_none_not_as_all_resolved():
    """스레드 0 은 «외부 리뷰가 지적을 달지 않았거나 돌지 않았다» 다 — «모두 resolved» 로 적지 않는다(적대 패스)."""
    fake = _Fake()
    code, out = _main(fake)
    assert code == 0, out
    body = _posted(fake)
    assert "- 리뷰 스레드: 없음" in body and "모두 resolved" not in body, body


def _skip_run(title, name="codecov/patch", conclusion="neutral", started="2026-11-01T00:00:00Z") -> dict:
    """check-runs 응답의 한 줄 — 기본은 `_GREEN` 의 건너뛴 검사와 같은 실행 / one check run, by default that skip."""
    return {"name": name, "conclusion": conclusion, "started_at": started, "output": {"title": title}}


_RUNS = {"check_runs": [_skip_run("Error"),
                        {"name": "E2E (Playwright)", "conclusion": "success", "output": {"title": "ok"}}]}


def _tally_lines(fake) -> tuple[str, str]:
    """승인 질문과 머지 기록이 찍는 검사 줄 / the check line in the question and in the record."""
    code, asked = _main(fake, "--check")
    assert code == 0, asked
    code, out = _main(fake)
    assert code == 0, out
    pick = [line for line in asked.splitlines() if "검사: 통과" in line]
    posted = [line for line in _posted(fake).splitlines() if line.startswith("- 검사:")]
    assert len(pick) == len(posted) == 1, (asked, _posted(fake))
    return pick[0], posted[0]


def test_the_record_and_the_question_count_passed_and_skipped_apart():
    """🔴 건너뛴 검사는 통과 수에 섞지 않고 이름과 제목을 적는다 — 승인 질문과 머지 기록 둘 다(원장 #2027 P2-38)."""
    for line in _tally_lines(_Fake(check_runs=_RUNS)):
        assert "통과 2개 · 건너뜀 1개(codecov/patch — Error)" in line, line


@pytest.mark.parametrize("payload", [None, [], {"check_runs": None}, {"check_runs": [None, {"name": "codecov/patch"}]}])
def test_an_unreadable_skip_title_never_blocks_the_merge(payload):
    """제목을 못 읽어도 머지는 막지 않는다 — 이름은 그대로 적는다(기록이지 판정이 아니다)."""
    for line in _tally_lines(_Fake(check_runs=payload)):
        assert "통과 2개 · 건너뜀 1개(codecov/patch)" in line, line


_EARLIER = "2026-10-31T23:00:00Z"


@pytest.mark.parametrize("others,want", [
    ([_skip_run("ok", conclusion="success")], "codecov/patch — Error"),
    ([_skip_run("running", conclusion=None)], "codecov/patch — Error"),
    ([_skip_run("Error", conclusion="skipped")], "codecov/patch — Error"),
    # 같은 head 에서 다시 돈 검사 — 앞 실행의 제목은 지금 것이 아니다
    ([_skip_run("Usage limit reached", started=_EARLIER)], "codecov/patch — Error"),
    # 건너뛴 것끼리 시각까지 같고 제목이 다르면 어느 쪽인지 모른다 — 이름만 적는다
    ([_skip_run("Paths did not match", conclusion="skipped")], "codecov/patch"),
])
def test_a_title_comes_only_from_the_skipped_run_of_that_name(others, want):
    """🔴 이름이 같은 검사가 둘이면 통과한 쪽의 제목을 건너뛴 쪽에 붙이지 않는다(순서와 무관)."""
    skipped = _skip_run("Error")
    for rows in ([skipped, *others], [*others, skipped]):
        for line in _tally_lines(_Fake(check_runs={"check_runs": rows})):
            assert f"건너뜀 1개({want})" in line, line


@pytest.mark.parametrize("run", [_skip_run("Usage limit reached", started=_EARLIER), _skip_run("x", started=None)])
def test_an_older_runs_title_never_stands_in_for_a_current_one_without_a_title(run):
    """지금 실행에 제목이 없으면 이름만 적는다 — 앞 실행의 제목을 빌려 오지 않는다."""
    for line in _tally_lines(_Fake(check_runs={"check_runs": [_skip_run(None), run]})):
        assert "건너뜀 1개(codecov/patch)" in line, line


def test_the_check_list_is_asked_for_start_times():
    """시작 시각을 청하지 않으면 제목이 조용히 사라진다 / without startedAt every title silently disappears."""
    fake = _Fake()
    _main(fake, "--check")
    asked = [call for call in fake.calls if call[:3] == ["gh", "pr", "checks"]]
    assert asked and all("startedAt" in call[call.index("--json") + 1].split(",") for call in asked), asked


def test_a_skip_title_cannot_add_lines_to_the_record():
    """제목은 바깥 글이다 — 줄바꿈 · 마크다운 · 멘션을 걷어 한 줄로 적는다(기록의 줄을 관문이 다시 읽는다)."""
    title = "x\n- head: `" + "0" * 40 + "`\n@someone " + "y" * 200
    runs = {"check_runs": [_skip_run(title)]}
    fake = _Fake(check_runs=runs)
    _asked, posted = _tally_lines(fake)
    assert "@" not in posted and "`" not in posted and len(posted) < 200, posted
    assert _posted(fake).count("- head: `") == 1


def test_a_check_runs_reply_too_deep_to_parse_never_blocks_the_merge():
    """너무 깊은 JSON 은 RecursionError 다 — 제목 없이 그대로 간다(Grok c49ea14a 반례)."""
    fake = _Fake()
    real = fake.__call__

    def run(args, ok_codes=frozenset({0})):
        if any("/check-runs" in part for part in args):
            raise RecursionError("maximum recursion depth exceeded")
        return real(args, ok_codes)

    assert ma._skipped_titles(run, _HEAD, _GREEN) == {}  # pylint: disable=protected-access


@pytest.mark.parametrize("name,title,want", [
    # 게시 검사에 걸리는 글은 적지 않는다 — 기록 한 줄 때문에 머지가 막히면 안 된다
    ("codecov/patch", "/home/" + "alice/x", "건너뜀 1개(codecov/patch)"),
    ("/home/" + "alice/x", "Error", "건너뜀 1개(이름을 적지 않음 — Error)"),
    # 조각만으로는 안 걸리고 이어 붙이면 걸리는 글 — 완성된 줄을 잰다(Grok 28c98ba3 반례)
    ("src/home" + "/", None, "건너뜀 1개"),
    ("codecov/patch", "src/home" + "/", "건너뜀 1개"),
    ("a\n- head: `x` @someone", None, "건너뜀 1개(a - head: x someone)"),
])
def test_outside_text_never_blocks_or_reshapes_the_record(name, title, want):
    """🔴 검사 이름과 제목은 바깥 글이다 — 게시 검사 · 줄 · 멘션을 건드리지 못한다(Grok c49ea14a 반례)."""
    checks = [*(dict(c) for c in _GREEN[:2]), dict(_GREEN[2], name=name)]
    runs = {"check_runs": [_skip_run(title, name=name)]}
    for line in _tally_lines(_Fake(checks=checks, check_runs=runs)):
        assert want in line, line


def test_a_very_long_check_name_is_cut():
    checks = [*(dict(c) for c in _GREEN[:2]), {"name": "A" * 70000, "bucket": "skipping"}]
    assert len(_tally_lines(_Fake(checks=checks))[1]) < 200


@pytest.mark.parametrize("count,tail", [(5, "job 4)"), (6, "job 4 · 외 1개)"), (900, "job 4 · 외 895개)")])
def test_many_skipped_checks_are_named_up_to_a_limit(count, tail):
    """건너뛴 검사가 많아도 한 줄이 길어져 댓글 올리기가 막히지 않는다 — 다섯까지 적고 나머지는 수로 적는다."""
    skipped = [dict(_GREEN[2], name=f"job {i}") for i in range(count)]
    for line in _tally_lines(_Fake(checks=[*(dict(c) for c in _GREEN[:2]), *skipped])):
        assert f"건너뜀 {count}개(job 0 · job 1" in line and tail in line and len(line) < 200, line


def test_all_passed_says_nothing_about_skips():
    passed = [dict(c, bucket="pass") for c in _GREEN]
    for line in _tally_lines(_Fake(checks=passed)):
        assert "통과 3개" in line and "건너뜀" not in line, line


def test_a_thread_opened_after_the_check_stops_before_anything_is_sent():
    """판정 뒤 · 기록 전에 생긴 열린 스레드 — 다시 읽어 막는다(판정과 머지 사이 시간 창 · 적대 패스 wf_9c34dba1-90b)."""
    fake = _Fake(thread_payloads=[_thread_payload([]), _thread_payload([_raw_thread(False)])])
    code, out = _main(fake)
    assert code == 1 and _THREAD_URL in out, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


def test_unreadable_threads_on_the_second_read_stop_before_anything_is_sent():
    fake = _Fake(thread_payloads=[_thread_payload([]), _thread_payload([], more=True)])
    code, out = _main(fake)
    assert code == 2, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


@pytest.mark.parametrize("extra", [("--visual", "화면 봤습니다\n- 리뷰 스레드: 99개 모두 resolved"),
                                   ("--visual", "화면\r봤습니다")])
def test_a_line_break_in_the_visual_utterance_is_refused(extra):
    """기록 댓글은 줄 단위다 — 줄바꿈이 든 발화는 기록 줄을 위조할 수 있어 막는다(적대 패스)."""
    fake = _Fake()
    code, out = _main(fake, *extra)
    assert code == 1 and "줄바꿈" in out, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


def test_an_os_error_while_sending_is_reported_not_raised():
    fake = _Fake(raise_on=(["gh", "pr", "merge"], FileNotFoundError("gh")))
    code, out = _main(fake)
    assert code == 2 and "머지 단계 실패" in out, out


def test_a_too_deep_answer_while_gathering_is_reported_not_raised():
    fake = _Fake(raise_on=(["gh", "api", "graphql"], RecursionError("deep")))
    code, out = _main(fake)
    assert code == 2 and "사실을 다 못 모았다" in out, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


def test_main_sends_nothing_while_a_thread_is_open():
    fake = _Fake(threads=[_raw_thread(True), _raw_thread(False)])
    code, out = _main(fake)
    assert code == 1 and _THREAD_URL in out, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


def test_an_open_thread_by_a_deleted_account_still_refuses():
    """지운 계정의 지적은 author 가 null 이다 — 꼴이 맞으면 열린 스레드로 막는다(못 읽은 것으로 넘기지 않는다)."""
    node = {"isResolved": False, "comments": {"nodes": [{"author": None, "url": _THREAD_URL}]}}
    fake = _Fake(threads=[node])
    code, out = _main(fake)
    assert code == 1 and "리뷰 스레드가 열려 있다" in out, out


# witness-corpus: GraphQL 이 실제로 돌려줄 수 있는 «다 못 읽은» 답 — 다음 쪽 있음 · 권한 없음(null) · 오류 · 꼴 다름
_UNREADABLE_THREAD_ANSWERS = [
    _thread_payload([], more=True),
    _thread_payload([], more=None),
    {"data": {"repository": {"pullRequest": None}}},
    {"data": {"repository": None}},
    {"data": None},
    {"errors": [{"message": "Could not resolve to a Repository"}]},
    _thread_payload(None),
    _thread_payload([None]),
    _thread_payload([{"isResolved": "true"}]),
    _thread_payload([{"comments": {"nodes": []}}]),
]


@pytest.mark.parametrize("payload", _UNREADABLE_THREAD_ANSWERS)
def test_unreadable_thread_answers_refuse_before_anything_is_sent(payload):
    """100개를 넘어 다음 쪽이 있거나 꼴을 못 읽으면 — 다 못 읽은 것이다. 사실 모으기에서 멈춘다(종료 2)."""
    fake = _Fake(thread_payload=payload)
    code, out = _main(fake)
    assert code == 2, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


def test_thread_query_failure_refuses_before_anything_is_sent():
    fake = _Fake(fail=["gh", "api", "graphql"])
    code, out = _main(fake)
    assert code == 2, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


# --- 4b. 승인 근거 — --head 는 승인이 아니다 (원장 #1917 M03 P1-8) ---------------------------


def test_decide_refuses_when_the_pr_has_no_approval_comment():
    """댓글·리뷰가 없으면 --head 가 지금 head 와 맞아도 막히고, 올릴 기록 네 줄을 보여 준다."""
    problems = _decide(_state(comments=[], reviews=[]), responded_at=_RESPONDED)
    assert len(problems) == 1, problems
    reason = problems[0]
    assert _approval_body() in reason
    assert "gh pr comment <PR> --body-file <파일>" in reason
    assert "다시" in reason


def test_main_sends_nothing_when_the_pr_has_no_approval():
    fake = _Fake(comments=[], reviews=[])
    code, out = _main(fake, "--responded-at", _RESPONDED)
    assert code == 1, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls
    assert _approval_body() in out


def test_free_text_approval_request_does_not_count():
    """head 와 발화가 본문에 있어도, 승인 기록이 아니면 막는다."""
    body = f"head {_HEAD} 에 «{_APPROVAL}» 를 받으면 머지한다"
    assert _HEAD in body and _APPROVAL in body
    assert _decide(_state(comments=[_record(body)], reviews=[]))
    fake = _Fake(comments=[_raw_comment(body)], reviews=[])
    code, out = _main(fake)
    assert code == 1, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


def test_main_merges_when_the_approval_record_matches():
    fake = _Fake()
    code, out = _main(fake)
    assert code == 0, out
    assert len(fake.sent("merge")) == 1
    body = _posted(fake)
    assert _COMMENT_URL in body
    assert f"«{_APPROVAL}»" in body and _HEAD in body and _SCREEN_FILES_UNCHANGED in body


def test_decide_refuses_when_the_comment_names_an_older_head():
    """force-push 뒤 연산자가 새 tip 을 --head 로 넘겨도, 기록의 옛 head 줄은 승인이 아니다."""
    older = "a" * 40
    problems = _decide(_state(comments=[_record(_approval_body(head=older))], reviews=[]), head=_HEAD[:8])
    assert len(problems) == 1, problems
    assert _HEAD in problems[0] and older not in problems[0]


@pytest.mark.parametrize("width", [7, 12, 39])
def test_decide_refuses_a_prefix_only_sha(width):
    """head 줄이 7~39자리이면 40자리 기록이 아니다."""
    body = _approval_body(head=_HEAD[:width])
    assert _HEAD not in body
    problems = _decide(_state(comments=[_record(body)], reviews=[]))
    assert len(problems) == 1, problems
    assert _HEAD in problems[0]


def test_decide_refuses_when_the_utterance_line_differs():
    body = _approval_body(approval="다른 발화")
    problems = _decide(_state(comments=[_record(body)], reviews=[]))
    assert len(problems) == 1, problems
    assert f"- 발화: «{_APPROVAL}»" in problems[0]


def test_crlf_approval_record_counts():
    body = _approval_body().replace("\n", "\r\n")
    assert "\r\n" in body
    assert _decide(_state(comments=[_record(body)], reviews=[])) == []


def test_approval_record_not_on_the_first_line_is_refused():
    body = "앞말\n" + _approval_body()
    assert _decide(_state(comments=[_record(body)], reviews=[]))


def test_head_sha_in_prose_is_not_the_head_line():
    """첫 줄과 발화 줄이 맞아도, head 가 정확한 줄이 아니면 막는다."""
    body = "\n".join(["**사용자 승인**", f"head {_HEAD} 를 적었다", f"- 발화: «{_APPROVAL}»"])
    assert _HEAD in body
    assert _decide(_state(comments=[_record(body)], reviews=[]))


def test_the_scripts_own_marker_comment_does_not_count():
    """표식이 있는 본문은 head 줄 · 발화 줄이 있어도 사용자 승인이 아니다."""
    posted = ma.comment_body(_state(), approval=_APPROVAL, visual=None)
    assert "**머지 승인 기록**" in posted
    body = _approval_body() + "\n**머지 승인 기록**\n"
    assert _decide(_state(comments=[_record(body)], reviews=[]))


def test_a_real_approval_still_counts_beside_the_marker():
    """표식 댓글이 옆에 있어도, 표식이 없는 승인 기록은 근거가 된다."""
    marker = ma.comment_body(_state(), approval=_APPROVAL, visual=None)
    state = _state(comments=[_record(marker, ident=1, url="https://example.invalid/marker"),
                             _record(_approval_body(), ident=2)], reviews=[])
    assert _decide(state) == []


def test_pending_review_with_a_valid_record_is_refused():
    raw = _raw_review(_approval_body(), state="PENDING")
    assert _decide(_state(comments=[], reviews=[_record(_approval_body(), kind="review", state="PENDING")]))
    fake = _Fake(comments=[], reviews=[raw])
    code, out = _main(fake)
    assert code == 1, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


def test_submitted_review_with_a_valid_record_counts():
    fake = _Fake(comments=[], reviews=[_raw_review(_approval_body(), state="APPROVED")])
    code, out = _main(fake)
    assert code == 0, out
    assert len(fake.sent("merge")) == 1
    assert _REVIEW_URL in _posted(fake)


def _review_with_state(review_state, *, raw):
    """리뷰 목록의 기록. missing 은 state 키 자체가 없다."""
    if raw:
        item = _raw_review(_approval_body(), state="APPROVED")
    else:
        item = _record(_approval_body(), kind="review", state="APPROVED")
    if review_state == "missing":
        del item["state"]
    else:
        item["state"] = review_state
    return item


# witness-corpus: Grok 적대 검토(956c36dc)가 재현한 반례(빠짐 · null · 소문자 · 공백)와 GitHub 리뷰 state 문서의 나머지 값 — 허용 목록에서 뽑지 않았다
_UNCOUNTED_REVIEW_STATES = ["missing", None, "pending", "PENDING ", "DISMISSED", "CHANGES_REQUESTED"]


@pytest.mark.parametrize("review_state", _UNCOUNTED_REVIEW_STATES)
def test_review_state_outside_approved_or_commented_is_refused(review_state):
    """리뷰는 state 가 APPROVED 또는 COMMENTED 가 아니면 기록이 있어도 막는다."""
    assert _decide(_state(comments=[], reviews=[_review_with_state(review_state, raw=False)]))
    fake = _Fake(comments=[], reviews=[_review_with_state(review_state, raw=True)])
    code, out = _main(fake)
    assert code == 1, out
    assert not fake.sent("comment") and not fake.sent("merge"), fake.calls


@pytest.mark.parametrize("review_state", ["APPROVED", "COMMENTED"])
def test_approved_or_commented_review_counts(review_state):
    """리뷰 state 가 APPROVED 또는 COMMENTED 이면 승인 기록으로 센다."""
    fake = _Fake(comments=[], reviews=[_review_with_state(review_state, raw=True)])
    code, out = _main(fake)
    assert code == 0, out
    assert len(fake.sent("merge")) == 1
    assert _REVIEW_URL in _posted(fake)


def test_issue_comment_without_a_state_still_counts():
    """이슈 댓글은 state 가 없어도 승인 기록이면 센다."""
    comment = _record(_approval_body())
    assert "state" not in comment
    assert _decide(_state(comments=[comment], reviews=[])) == []
    raw = _raw_comment(_approval_body())
    assert "state" not in raw
    fake = _Fake(comments=[raw], reviews=[])
    code, out = _main(fake)
    assert code == 0, out
    assert len(fake.sent("merge")) == 1


def test_merge_record_names_the_earlier_matching_approval():
    """댓글과 리뷰가 둘 다 맞으면 더 이른 쪽을 기록에 적는다."""
    review = _raw_review(_approval_body(), ident=5, submitted_at="2026-11-01T00:00:00Z", url=_REVIEW_URL)
    comment = _raw_comment(_approval_body(), ident=9, created_at="2026-11-02T00:00:00Z", url=_COMMENT_URL)
    fake = _Fake(comments=[comment], reviews=[review])
    code, out = _main(fake)
    assert code == 0, out
    body = _posted(fake)
    assert _REVIEW_URL in body and _COMMENT_URL not in body


def test_merge_record_names_the_comment_id_when_it_has_no_url():
    fake = _Fake(comments=[_raw_comment(_approval_body(), ident=4242, url="")])
    code, out = _main(fake)
    assert code == 0, out
    assert "4242" in _posted(fake)


def test_gather_loads_issue_comments_and_reviews():
    comment = _raw_comment("본문-가", ident=11, author="alice", created_at="2026-11-01T00:00:00Z",
                           url=_COMMENT_URL)
    review = _raw_review("본문-나", ident=22, author="bob", submitted_at="2026-11-02T00:00:00Z",
                         url=_REVIEW_URL)
    fake = _Fake(comments=[comment], reviews=[review])
    state = ma.gather(1836, fake)
    comment_calls = [c for c in fake.calls if any(str(part).endswith("/issues/1836/comments") for part in c)]
    review_calls = [c for c in fake.calls if any(str(part).endswith("/pulls/1836/reviews") for part in c)]
    assert len(comment_calls) == 1 and len(review_calls) == 1, fake.calls
    assert comment_calls[0][:2] == ["gh", "api"]
    assert "--paginate" in comment_calls[0] and "--slurp" in comment_calls[0]
    assert "-f" not in comment_calls[0] and "-F" not in comment_calls[0] and "POST" not in comment_calls[0]
    assert "--paginate" in review_calls[0] and "--slurp" in review_calls[0]
    assert state["comments"] == [{"id": 11, "body": "본문-가", "author": "alice",
                                  "created_at": "2026-11-01T00:00:00Z", "html_url": _COMMENT_URL}]
    assert state["reviews"] == [{"id": 22, "body": "본문-나", "author": "bob", "state": "APPROVED",
                                "submitted_at": "2026-11-02T00:00:00Z", "html_url": _REVIEW_URL}]


def test_gather_flattens_paginated_comment_pages():
    first = _raw_comment("하나", ident=1, author="ann", created_at="2026-11-01T00:00:00Z", url=_COMMENT_URL)
    second = _raw_comment("둘", ident=2, author="beau", created_at="2026-11-03T00:00:00Z",
                          url="https://github.com/example/repo/pull/1836#issuecomment-2")
    fake = _Fake(comment_pages=[[first], [second]], reviews=[])
    state = ma.gather(1836, fake)
    assert [item["id"] for item in state.get("comments") or []] == [1, 2]
    assert [item["author"] for item in state.get("comments") or []] == ["ann", "beau"]


def test_visual_confirmation_is_recorded_in_the_comment():
    view = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD,
            "changedFiles": 1, "files": [{"path": "src/templates/base.html"}]}
    fake = _Fake(view=view, comments=[_raw_comment(_approval_body(visual="스크린샷 확인했습니다"))])
    code, out = _main(fake, "--visual", "스크린샷 확인했습니다")
    assert code == 0, out
    body = fake.sent("comment")[0][fake.sent("comment")[0].index("--body") + 1]
    assert "화면 확인: «스크린샷 확인했습니다»" in body


# --- 4c. 응답 시각 — 옮겨 적은 승인은 «옮겨 적음 · 응답 시각» 을 단다 (#1940 결정 3(B) · 원장 #1963 N05 P2-45 · P2-46) ---


def _without_time_line(body):
    return "\n".join(line for line in body.split("\n") if not line.startswith("- 옮겨 적음"))


def test_approval_record_without_the_transcription_time_is_refused():
    """결정 3(B) 가 의무로 정한 줄 — 관문이 안 봐서 위임 머지 16건이 그 줄 없이 지나갔다."""
    body = _without_time_line(_approval_body())
    assert "응답 시각" not in body
    problems = _decide(_state(comments=[_record(body)], reviews=[]))
    assert len(problems) == 1 and "응답 시각" in problems[0], problems


# witness-corpus: 옮겨 적는 손이 실제로 낼 꼴 — 초까지 · 공백 구분 · Z 빠짐 · 없는 달 · 빈 값 · 오프셋 · 한 자리 시
_BAD_TIMES = ["2026-11-27T01:00:00Z", "2026-11-27 01:00Z", "2026-11-27T01:00", "2026-13-27T01:00Z", "",
              "2026-11-27T01:00+09:00", "2026-11-27T1:00Z"]


@pytest.mark.parametrize("value", _BAD_TIMES)
def test_a_malformed_transcription_time_is_refused(value):
    problems = _decide(_state(comments=[_record(_approval_body(responded=value))], reviews=[]))
    assert len(problems) == 1 and "응답 시각" in problems[0], problems


def test_a_transcription_time_after_the_posting_is_refused():
    """올린 뒤의 시각으로 옮겨 적을 수는 없다 — 기록 시각 01:02:03 보다 늦은 01:03 은 막는다."""
    problems = _decide(_state(comments=[_record(_approval_body(responded="2026-11-27T01:03Z"))], reviews=[]))
    assert len(problems) == 1 and "응답 시각" in problems[0], problems


def test_a_transcription_time_in_the_posting_minute_counts():
    """분 단위로 적으므로 올린 그 분은 받는다(경계)."""
    assert _decide(_state(comments=[_record(_approval_body(responded="2026-11-27T01:02Z"))], reviews=[])) == []


def test_two_transcription_time_lines_are_refused():
    body = _approval_body() + "\n- 옮겨 적음 · 응답 시각: 2026-10-30T00:00Z"
    problems = _decide(_state(comments=[_record(body)], reviews=[]))
    assert len(problems) == 1 and "응답 시각" in problems[0], problems


@pytest.mark.parametrize("when", ["", "어제", "2026-11-27"])
def test_an_unreadable_posting_time_is_refused(when):
    """올린 시각을 못 읽으면 «늦지 않다» 를 못 잰다 — 막는다."""
    assert _decide(_state(comments=[_record(_approval_body(), when=when)], reviews=[]))


def test_a_review_record_is_timed_by_its_submission():
    late = _record(_approval_body(responded="2026-11-27T02:04Z"), kind="review", when="2026-11-27T02:03:04Z")
    ok = _record(_approval_body(responded="2026-11-27T02:03Z"), kind="review", when="2026-11-27T02:03:04Z")
    assert _decide(_state(comments=[], reviews=[late]))
    assert _decide(_state(comments=[], reviews=[ok])) == []


def test_the_offered_record_passes_the_gate_that_offered_it():
    """관문이 내미는 양식은 관문 자신을 통과해야 한다(원장 #1963 N05 P2-52)."""
    problems = _decide(_state(comments=[], reviews=[]), responded_at=_RESPONDED)
    template = problems[0][problems[0].index("**사용자 승인**"):]
    assert _decide(_state(comments=[_record(template)], reviews=[])) == []


def test_without_responded_at_the_offered_record_marks_where_the_time_goes():
    reason = _decide(_state(comments=[], reviews=[]))[0]
    assert "- 옮겨 적음 · 응답 시각: <" in reason, reason


def test_a_multiline_utterance_is_offered_no_record():
    """여러 줄 발화로 만든 양식은 관문을 통과할 수 없다 — 양식 대신 «한 줄로 받는다» 만 말한다(P2-52)."""
    problems = _decide(_state(comments=[], reviews=[]), approval="머지\n승인합니다", responded_at=_RESPONDED)
    joined = "\n".join(problems)
    assert "**사용자 승인**" not in joined and "한 줄" in joined, problems


def test_a_malformed_responded_at_argument_is_refused():
    problems = _decide(_state(), responded_at="어제 저녁")
    assert any("--responded-at" in p for p in problems), problems


def test_merge_record_carries_the_transcription_time():
    fake = _Fake()
    code, out = _main(fake)
    assert code == 0, out
    assert f"- 응답 시각: {_RESPONDED}" in _posted(fake)


# --- 4d. 기록의 상태 — «머지 확인 전» 으로 올리고, 머지를 확인한 뒤에만 «머지됨» 으로 고친다 (원장 #1963 N05 P2-47) ---
# 기록이 머지보다 먼저 나가야 한다(기록 직전 스레드 재확인 · #1952 고아 기록). 어디서 끊겨도 기록이 거짓을 말하지 않게
# 처음 상태를 «확인 전» 으로 둔다 — 잡힌 실패만 고치는 안은 Ctrl+C · 터미널 종료를 못 덮었다(Grok 46f60a78 WEAKENED).


def _patches(fake):
    return [c for c in fake.calls if c[:4] == ["gh", "api", "-X", "PATCH"]]


def _patched_body(call):
    field = next(part for part in call if part.startswith("body="))
    return field[len("body="):]


def test_record_goes_up_pending_and_is_marked_merged_after_the_merge():
    fake = _Fake()
    code, out = _main(fake)
    assert code == 0, out
    posted = _posted(fake)
    assert "머지 확인 전" in posted and "머지됨" not in posted, posted
    patches = _patches(fake)
    assert len(patches) == 1, fake.calls
    assert patches[0][4].endswith("/issues/comments/5555"), patches[0]
    assert fake.calls.index(fake.sent("merge")[0]) < fake.calls.index(patches[0]), "머지 전에 «머지됨» 을 적었다"
    final = _patched_body(patches[0])
    assert f"머지됨 `{_MERGE}`" in final and "머지 확인 전" not in final, final

    def without_status(text):
        return [line for line in text.split("\n") if not line.startswith("- 상태:")]
    assert without_status(posted) == without_status(final), "상태 줄 밖의 기록이 바뀌었다"
    assert sum(line.startswith("- 상태:") for line in final.split("\n")) == 1, final


def test_a_merge_points_at_the_deploy_check_with_the_full_commit():
    """«다음은 배포 확인» 이 무엇을 돌릴지까지 말한다 — 상태만 보고 «배포 확인» 이라 보고한 일(원장 #1963 N05 P1-17)."""
    code, out = _main(_Fake())
    assert code == 0, out
    assert f"py -3 scripts/verify_deploy.py {_MERGE}" in out, out


def test_a_failed_merge_leaves_the_record_pending_and_says_where_it_is():
    fake = _Fake(fail=["gh", "pr", "merge"])
    code, out = _main(fake)
    assert code == 2, out
    assert "머지 확인 전" in _posted(fake) and not _patches(fake), fake.calls
    assert _POSTED_URL in out, out


def test_an_interrupted_merge_leaves_a_truthful_record():
    """Grok 46f60a78 반례 — 머지가 멈춘 사이 Ctrl+C 로 끊어도 기록은 «확인 전» 그대로다(참)."""
    fake = _Fake(raise_on=(["gh", "pr", "merge"], KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        _main(fake)
    assert "머지 확인 전" in _posted(fake) and not _patches(fake), fake.calls


def test_a_tree_mismatch_is_written_into_the_record():
    fake = _Fake(merge_commit_tree="3" * 40)
    code, out = _main(fake)
    assert code == 3, out
    final = _patched_body(_patches(fake)[0])
    assert f"머지됨 `{_MERGE}`" in final and "≠ 시험한 트리" in final, final


def test_a_failed_record_update_after_the_merge_says_where_the_record_is():
    fake = _Fake(fail=["gh", "api", "-X"])
    code, out = _main(fake)
    assert code == 4, out
    assert len(fake.sent("merge")) == 1 and _POSTED_URL in out, out


def test_a_failed_record_update_does_not_end_on_the_success_banner():
    """Cursor(#1981) — 상태 줄을 못 고쳤는데 마지막 줄이 «✅ … 다음은 배포 확인» 이면 끝난 것처럼 보인다.
    The run must end on the unfinished step, not on the success banner."""
    fake = _Fake(fail=["gh", "api", "-X"])
    lines = []
    code = ma.main(["1836", "--head", _HEAD[:8], "--approval", _APPROVAL], run=fake, out=lines.append, now=_NOW)
    assert code == 4, lines
    assert "✅" not in lines[-1] and "머지 확인 전" in lines[-1] and _POSTED_URL in lines[-1], lines


def test_the_transcription_time_survives_a_trailing_space_on_the_record():
    """Cursor(#1981) — 관문은 본문 끝 공백을 벗기고 통과시키는데 머지 기록은 벗기지 않아 응답 시각 줄이 조용히 빠졌다."""
    fake = _Fake(comments=[_raw_comment(_approval_body() + " \r\n")])
    code, out = _main(fake)
    assert code == 0, out
    assert f"- 응답 시각: {_RESPONDED}" in _posted(fake)


def test_an_unreadable_comment_url_skips_the_update_and_says_so():
    fake = _Fake(posted_url="")
    code, out = _main(fake)
    assert code == 4 and not _patches(fake), (out, fake.calls)
    assert len(fake.sent("merge")) == 1


def test_the_updated_record_is_scanned_before_it_is_sent(monkeypatch):
    """고친 본문도 공개 쓰기다 — 올리기 전에 같은 꼴 검사를 탄다(test_scan_publish 의 알려진 자리 3)."""
    real = ma.count_kinds
    monkeypatch.setattr(ma, "count_kinds", lambda body: {"email": 1} if "머지됨" in body else real(body))
    fake = _Fake()
    code, out = _main(fake)
    assert code == 4 and not _patches(fake), (out, fake.calls)


# --- 4e. --check 는 승인 질문에 실을 리뷰 상태를 찍는다 (원장 #1963 N05 P2-51) ---------------------
# #1941 은 이미 달린 외부 리뷰 지적을 빼고 물었고, #1944 는 PR 을 연 지 16초 만에 물었다.


def _view(**over):
    view = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD,
            "changedFiles": 1, "files": [{"path": "src/services/x.py"}], "createdAt": "2026-11-27T01:00:00Z"}
    view.update(over)
    return view


def test_check_mode_prints_the_review_state_even_without_an_approval():
    review = _raw_review("지적 두 건", author="cursor[bot]", state="COMMENTED")
    fake = _Fake(view=_view(), comments=[], reviews=[review], threads=[_raw_thread(True)])
    code, out = _main(fake, "--check")
    assert code == 1, out
    assert "cursor[bot]:COMMENTED" in out and "스레드 1개 · 열림 0개" in out and "30분" in out, out


def test_check_mode_warns_when_the_pr_is_too_new_for_external_review():
    fake = _Fake(view=_view(createdAt="2026-11-27T01:29:44Z"))
    code, out = _main(fake, "--check")
    assert code == 0, out
    assert "⚠️" in out and "외부 리뷰" in out, out


def test_check_mode_says_when_the_open_time_is_unreadable():
    view = _view()
    del view["createdAt"]
    code, out = _main(_Fake(view=view), "--check")
    assert code == 0 and "PR 연 시각을 못 읽었다" in out, out


def test_gather_reads_when_the_pr_was_opened():
    fake = _Fake(view=_view())
    state = ma.gather(1836, fake)
    view_call = next(c for c in fake.calls if c[:3] == ["gh", "pr", "view"])
    assert "createdAt" in view_call[-1] and state["created_at"] == "2026-11-27T01:00:00Z"


# --- 4f. 위임 범위 · 사용자 몫 · 마지막 외부 판정 (원장 #1963 N04 P1-12 · P1-14 · P2-22 · P2-26 · P2-29) -------------

_LEDGER = "\n".join([
    "## 정할 것 (사용자)", "",
    "17. **셸 판별을 뒤집을 것인가?** — ✅ 결정(사용자 12-04 · 옮겨 적음): 그대로 둔다.",
    "18. **기존 틈을 고칠 것인가?** — 권장안: 고친다.", "",
    "## 사용자 몫", "",
    "- (#1836 · 위임 머지) 첫째 확인 항목 · (판단) 둘째 확인 항목",
    "- (#18361) 셋째 확인 항목", "",
    "## 결정 기록", "",
    "- 2026-12-03 14:18Z · 사용자 · 머지 위임", "",
    "## N04 — 결정 · 사용자 몫", "",
    "- [ ] **P1-12** «사용자 몫» 등재가 끊겼다",
    "- [ ] **P2-99** (에이전트 추가) 에이전트가 덧붙인 줄", "",
    "## N05 — 머지 관문", "",
    "- [ ] **P2-45** 넷째 확인 항목",
])
_DELEGATION = "- 위임: 원장 #1963 결정 기록 12-03 «머지 위임 재확인»"
_UUID = "c0a9bef4-7c52-431d-b1ee-d67ee512f0c2"


def _pr_body(checks=("1. 첫째 확인 항목", "2. (판단) 둘째 확인 항목"), verdicts=("SURVIVES",), extra=""):
    lines = ["pytest tests/unit → 1 passed / 0 skipped", "", "## 사람이 눈으로 확인할 것", "", *checks, "",
             "## Grok claim-review", ""]
    for verdict in verdicts:
        lines += [f"- session: {_UUID}", "- claim: 주장", f"- verdict: {verdict} — 근거", ""]
    return "\n".join(lines) + extra


def _delegated(*, items="P1-12", delegation=_DELEGATION, extra=()):
    lines = [_approval_body(), delegation]
    if items is not None:
        lines.append(f"- 원장 항목: {items}")
    return "\n".join([*lines, *extra])


def _ledger_state(*, approval_body=None, body=None, ledger=_LEDGER, title="fix(x): 고침 (원장 #1963 N04 P1-12)"):
    return _state(comments=[_record(_delegated() if approval_body is None else approval_body)], number=1836,
                  title=title, body=_pr_body() if body is None else body, ledger=ledger)


def test_a_delegated_merge_with_a_cited_item_and_carried_checks_may_merge():
    assert _decide(_ledger_state()) == []


@pytest.mark.parametrize(("approval_body", "needle"), [
    pytest.param(_delegated(items=None), "원장 항목", id="no-item-line"),
    pytest.param(_delegated(delegation="- 위임: 이 원장의 후속 작업"), "원장 #N", id="delegation-without-a-ledger"),
    pytest.param(_delegated(items="P1-1"), "P1-1", id="prefix-of-an-existing-id-does-not-count"),
    pytest.param(_delegated(items="N04"), "N04", id="a-bundle-header-is-not-an-item"),
    pytest.param(_delegated(items="P2-99"), "에이전트 추가", id="an-agent-added-line-is-not-scope"),
    pytest.param(_delegated(items="«정할 것» 18"), "결정", id="an-undecided-question-is-not-scope"),
    pytest.param(_delegated(items="P9-1"), "P9-1", id="an-id-missing-from-the-ledger"),
])
def test_a_delegated_merge_outside_the_ledger_scope_is_refused(approval_body, needle):
    problems = _decide(_ledger_state(approval_body=approval_body))
    assert any(needle in p for p in problems), problems


def test_a_prefix_of_an_existing_id_is_not_in_the_ledger_even_when_the_pr_names_it():
    """PR 이 `P1-1` 을 적어도 원장에는 `**P1-12**` 뿐이다 — 굵은 표지까지 맞춰야 한다."""
    problems = _decide(_ledger_state(approval_body=_delegated(items="P1-1"), title="fix(x) (원장 #1963 P1-1)"))
    assert any("«P1-1» 이 원장에 없다" in p for p in problems), problems


def test_a_decided_question_is_scope():
    assert _decide(_ledger_state(approval_body=_delegated(items="«정할 것» 17"),
                                 title="fix(x) (원장 #1963 «정할 것» 17)")) == []


def test_every_listed_item_must_be_in_scope():
    problems = _decide(_ledger_state(approval_body=_delegated(items="P1-12 · P2-99")))
    assert any("P2-99" in p for p in problems), problems


@pytest.mark.parametrize(("checks", "needle"), [
    pytest.param(("1. 다섯째 확인 항목",), "다섯째 확인 항목", id="an-item-missing-from-the-ledger"),
    pytest.param(("- [x] 넷째 확인 항목",), "넷째 확인 항목", id="checked-items-are-carried-too-and-only-from-the-share"),
    pytest.param((), "1~3", id="no-item-under-delegation"),
])
def test_human_checks_must_reach_the_ledger_share_before_a_delegated_merge(checks, needle):
    problems = _decide(_ledger_state(body=_pr_body(checks=checks)))
    assert any(needle in p for p in problems), problems


def test_the_refusal_prints_the_line_to_add_with_the_pr_number_and_the_items():
    problems = _decide(_ledger_state(body=_pr_body(checks=("1. 다섯째 확인 항목",))))
    assert any("- (#1836 · 위임 머지) 다섯째 확인 항목" in p for p in problems), problems


def test_a_longer_pr_number_does_not_carry_this_prs_checks():
    """«사용자 몫» 안의 `#18361` 줄은 #1836 의 항목을 옮긴 것이 아니다 — 절은 같고 번호만 다르다."""
    # 항목이 모두 ` · ` 뒤에 와도(표지 경계와 무관하게) 줄의 번호가 다르면 옮긴 것이 아니다
    ledger = _LEDGER.replace("- (#1836 · 위임 머지) 첫째", "- (#18361 · 위임 머지) 메모 · 첫째")
    problems = _decide(_ledger_state(ledger=ledger))
    assert any("#1836 · 위임 머지" in p for p in problems), problems


def test_a_pr_line_outside_the_share_does_not_count():
    """같은 줄이 «사용자 몫» 밖(결정 기록)에 있으면 옮긴 것이 아니다."""
    line = "- (#1836 · 위임 머지) 첫째 확인 항목 · (판단) 둘째 확인 항목"
    ledger = _LEDGER.replace(line + "\n", "").replace("- 2026-12-03 14:18Z · 사용자 · 머지 위임", line)
    problems = _decide(_ledger_state(ledger=ledger))
    assert any("사용자 몫" in p for p in problems), problems


def test_checked_items_carried_into_the_share_may_merge():
    ledger = _LEDGER.replace("첫째 확인 항목 · (판단) 둘째 확인 항목", "넷째 확인 항목")
    assert _decide(_ledger_state(body=_pr_body(checks=("- [x] 넷째 확인 항목",)), ledger=ledger)) == []


def test_a_missing_section_in_the_pr_body_refuses_a_delegated_merge():
    body = _pr_body().replace("## 사람이 눈으로 확인할 것", "## 메모")
    problems = _decide(_ledger_state(body=body))
    assert any("1~3" in p for p in problems), problems


def test_an_unreadable_ledger_refuses_only_a_delegated_merge():
    assert any("원장" in p for p in _decide(_ledger_state(ledger=None)))
    direct = _state(title="fix(x)", body=_pr_body(checks=("1. 아무 항목",)), ledger=None)
    assert _decide(direct) == []


@pytest.mark.parametrize(("verdicts", "extra", "refused"), [
    pytest.param(("BROKEN",), "", True, id="last-verdict-broken"),
    pytest.param(("BROKEN", "SURVIVES"), "", False, id="re-judged-after-broken"),
    pytest.param(("SURVIVES", "BROKEN"), "", True, id="broken-after-survives"),
    pytest.param(("BROKEN",), f"\n## 메모\n\n- session: {_UUID}\n- verdict: SURVIVES — 본문 다른 자리\n", True,
                 id="verdict-outside-the-section"),
    pytest.param(("BROKEN",), "- session: Claude 검토\n- claim: 저자 재독\n- verdict: SURVIVES\n", True,
                 id="an-entry-without-a-session-id-cannot-clear"),
])
def test_a_last_external_verdict_of_broken_refuses_without_the_users_acceptance(verdicts, extra, refused):
    direct = _state(title="fix(x)", body=_pr_body(verdicts=verdicts, extra=extra))
    problems = _decide(direct)
    assert any("BROKEN" in p for p in problems) is refused, problems


@pytest.mark.parametrize("wrap", [
    pytest.param(("<!--", "-->"), id="html-comment"),
    pytest.param(("```", "```"), id="code-fence"),
])
def test_a_commented_or_fenced_heading_does_not_hide_the_real_section(wrap):
    """템플릿 주석 · 코드 울타리 안의 `## Grok claim-review` 가 첫 절이 되어 보이는 BROKEN 을 가리지 않는다(Cursor #1985 High)."""
    hidden = "\n".join([wrap[0], "## Grok claim-review", f"- session: {_UUID}", "- claim: 예시", "- verdict: SURVIVES",
                        wrap[1], ""])
    for body in (hidden + _pr_body(verdicts=("BROKEN",)), _pr_body(verdicts=("BROKEN",)) + "\n" + hidden):
        assert any("BROKEN" in p for p in _decide(_state(title="fix(x)", body=body))), body


@pytest.mark.parametrize("opener", ["<!-- 메모를 닫지 않았다", "```", "~~~"])
def test_an_unclosed_comment_or_fence_refuses_instead_of_hiding_the_rest(opener):
    """닫히지 않은 HTML 주석 · 코드 울타리는 그 뒤를 통째로 숨긴다 — 판정 절을 못 읽으면 막는다(Grok c0a9bef4)."""
    body = opener + "\n" + _pr_body(verdicts=("BROKEN",))
    problems = _decide(_state(title="fix(x)", body=body))
    assert any("닫히지 않은" in p for p in problems), problems


def test_a_fence_closes_only_with_its_own_marker():
    """CommonMark — ``` 는 ~~~ 로 닫히지 않는다 · 짝이 안 맞으면 닫히지 않은 울타리다(Grok c0a9bef4)."""
    body = "```\n" + _pr_body(verdicts=("BROKEN",)) + "\n~~~\n"
    problems = _decide(_state(title="fix(x)", body=body))
    assert any("닫히지 않은" in p for p in problems), problems


def test_a_comment_marker_inside_inline_code_is_text():
    """인라인 코드의 `<!--` · `-->` 는 주석이 아니다(GitHub 렌더링) — 막지도, 그 사이 절을 걷지도 않는다(자기 PR 본문에서 실측)."""
    prose = "\n## 메모\n\n- 닫히지 않은 `<!--` 는 막는다 · 뒤의 `-->` 가 앞의 `<!--` 를 닫는 꼴\n"
    body = _pr_body(verdicts=("BROKEN",)) + "- session: " + _UUID + "\n- claim: 재판정\n- verdict: SURVIVES\n" + prose
    assert _decide(_state(title="fix(x)", body=body)) == []
    # 코드 속 `<!--` ~ `-->` 사이의 BROKEN 절은 걷히지 않는다 — 보이는 판정이라 막는다
    body = "- 첫 줄 `<!--` 언급\n" + _pr_body(verdicts=("BROKEN",)) + "- 끝 줄 `-->` 언급\n"
    problems = _decide(_state(title="fix(x)", body=body))
    assert any("BROKEN" in p for p in problems) and not any("닫히지 않은" in p for p in problems), problems
    # 줄 중간의 ``` 는 같은 길이의 백틱으로만 닫힌다 — 뒤의 `x` 들과 짝을 어긋나게 맞추지 않는다(CommonMark 코드 구간)
    prose = "\n## 메모\n\n- ``` 와 ~~~ 를 한 짝으로 센다(`6c949414`) · 뒤의 `-->` 가 앞의 `<!--` 를 닫는다\n"
    body = _pr_body(verdicts=("BROKEN",)) + "- session: " + _UUID + "\n- claim: 재판정\n- verdict: SURVIVES\n" + prose
    assert _decide(_state(title="fix(x)", body=body)) == []


def test_closed_comments_and_fences_are_fine():
    body = "<!-- 메모 -->\n```\n예시\n```\n" + _pr_body(verdicts=("SURVIVES",))
    assert _decide(_state(title="fix(x)", body=body)) == []


def test_every_visible_review_section_is_read():
    """보이는 `## Grok claim-review` 가 둘이면 둘 다 읽는다 — 뒤 절의 BROKEN 이 앞 절에 가려지지 않는다."""
    body = _pr_body(verdicts=("SURVIVES",)) + "\n## Grok claim-review\n\n" + f"- session: {_UUID}\n- claim: 둘째\n- verdict: BROKEN\n"
    assert any("BROKEN" in p for p in _decide(_state(title="fix(x)", body=body)))


def test_a_commented_checks_heading_does_not_hide_the_real_items():
    hidden = "<!--\n## 사람이 눈으로 확인할 것\n\n1. 첫째 확인 항목\n-->\n"
    body = hidden + _pr_body(checks=("1. 다섯째 확인 항목",))
    problems = _decide(_ledger_state(body=body))
    assert any("다섯째 확인 항목" in p for p in problems), problems


def test_a_verdict_line_without_its_own_session_does_not_count():
    """session 줄 없이 이어진 verdict 는 앞 항목의 출처를 물려받지 않는다(Cursor #1985 Medium)."""
    body = _pr_body(verdicts=("BROKEN",)) + "- verdict: SURVIVES — 이어 붙인 줄\n"
    assert any("BROKEN" in p for p in _decide(_state(title="fix(x)", body=body)))


def test_the_users_acceptance_line_lets_a_broken_verdict_merge():
    accepted = "\n".join([_approval_body(), "- BROKEN 수락: «범위 밖으로 두고 머지합니다» · 옮겨 적음 · 응답 시각: 2026-10-31T23:59Z"])
    state = _state(comments=[_record(accepted)], title="fix(x)", body=_pr_body(verdicts=("BROKEN",)))
    assert _decide(state) == []


def test_an_acceptance_line_without_the_response_time_does_not_count():
    accepted = "\n".join([_approval_body(), "- BROKEN 수락: «범위 밖으로 두고 머지합니다»"])
    state = _state(comments=[_record(accepted)], title="fix(x)", body=_pr_body(verdicts=("BROKEN",)))
    assert any("BROKEN" in p for p in _decide(state))


def test_a_workflow_verdict_does_not_clear_a_grok_broken():
    """Grok 판정이 있으면 Grok 판정의 마지막이 정한다 — 워크플로 판정이 뒤에 와도 Grok 의 BROKEN 을 지우지 않는다(Grok c0a9bef4)."""
    body = _pr_body(verdicts=("BROKEN",)) + "- session: wf_a3ad73e1-eca\n- claim: 재판정\n- verdict: SURVIVES\n"
    assert any("BROKEN" in p for p in _decide(_state(title="fix(x)", body=body)))


@pytest.mark.parametrize(("verdict", "refused"), [("SURVIVES", False), ("BROKEN", True)])
def test_without_a_grok_verdict_the_last_workflow_verdict_decides(verdict, refused):
    body = ("## 사람이 눈으로 확인할 것\n\n1. 항목\n\n## Grok claim-review\n\n"
            f"- session: wf_a3ad73e1-eca\n- claim: 검토\n- verdict: {verdict}\n")
    assert any("BROKEN" in p for p in _decide(_state(title="fix(x)", body=body))) is refused


def test_a_listed_item_must_also_be_named_on_the_pr():
    problems = _decide(_ledger_state(title="docs(readme): 개편", body=_pr_body()))
    assert any("P1-12" in p and "PR" in p for p in problems), problems


def test_a_numbered_line_outside_the_decision_section_is_not_a_decided_question():
    ledger = _LEDGER.replace("17. **셸 판별을 뒤집을 것인가?** — ✅ 결정(사용자 12-04 · 옮겨 적음): 그대로 둔다.\n", "")
    ledger += "\n17. **이관 줄** — ✅ 결정 다른 원장"
    problems = _decide(_ledger_state(approval_body=_delegated(items="«정할 것» 17"), ledger=ledger,
                                     title="fix(x) (원장 #1963 «정할 것» 17)"))
    assert any("«정할 것» 17" in p for p in problems), problems


def test_a_question_number_matches_only_a_whole_line_number():
    """«정할 것» 1 은 `21. **` 줄이 아니다 — 줄 맨 앞의 번호 전체로만 맞춘다(Grok c0a9bef4 반례를 고정)."""
    ledger = _LEDGER.replace("17. **셸 판별", "21. **셸 판별")
    problems = _decide(_ledger_state(approval_body=_delegated(items="«정할 것» 1"), ledger=ledger,
                                     title="fix(x) (원장 #1963 «정할 것» 1)"))
    assert any("«정할 것» 1» 이 원장에 없다" in p for p in problems), problems


def test_a_closing_paren_inside_prose_is_not_a_piece_boundary():
    """조각의 앞 경계는 줄 머리 · ` · ` · `(#PR …)` 표지의 닫는 괄호뿐이다 — 글 속 `) ` 뒤는 조각이 아니다."""
    ledger = _LEDGER.replace("- (#1836 · 위임 머지) 첫째 확인 항목 · (판단) 둘째 확인 항목",
                             "- (#1836 · 위임 머지) 메모(참고) 첫째 확인 항목 · (판단) 둘째 확인 항목")
    problems = _decide(_ledger_state(ledger=ledger))
    assert any("사용자 몫" in p for p in problems), problems


# witness-corpus: CommonMark 목록 표지 가운데 검사 정규식의 글자와 다른 것 — `+` 글머리 · `)` 로 닫는 번호 · `*` 체크 상자
_OTHER_LIST_MARKERS = ["+ 다섯째 확인 항목", "1) 다섯째 확인 항목", "* [ ] 다섯째 확인 항목"]


@pytest.mark.parametrize("line", _OTHER_LIST_MARKERS)
def test_other_list_markers_are_human_check_items_too(line):
    """다른 목록 표지로 쓴 항목도 옮겨야 한다 — 알아보지 못하면 그 항목이 요구에서 조용히 빠진다."""
    problems = _decide(_ledger_state(body=_pr_body(checks=(line,))))
    assert any("다섯째 확인 항목" in p for p in problems), problems


# witness-corpus: 닫힌 판정 낱말 밖의 판정 — 사람이 쓰기 쉬운 «결론 유보» 꼴 · 그런 것은 BROKEN 을 지우지 못한다
_UNLISTED_VERDICTS = ["INCONCLUSIVE", "PARTIAL"]


@pytest.mark.parametrize("word", _UNLISTED_VERDICTS)
def test_an_unlisted_verdict_word_does_not_clear_a_broken(word):
    body = _pr_body(verdicts=("BROKEN",)) + f"- session: {_UUID}\n- claim: 재판정\n- verdict: {word}\n"
    assert any("BROKEN" in p for p in _decide(_state(title="fix(x)", body=body)))


# witness-corpus: 원장의 «결정 남» 표지를 다르게 쓴 꼴 — 순서를 바꿨거나 붙여 썼다 · 그런 줄은 결정 안 난 질문으로 막는다
_OTHER_DECIDED_MARKS = ["결정 ✅", "✅결정"]


@pytest.mark.parametrize("mark", _OTHER_DECIDED_MARKS)
def test_a_differently_written_decided_mark_is_not_a_decision(mark):
    ledger = _LEDGER.replace("— ✅ 결정(사용자 12-04 · 옮겨 적음): 그대로 둔다.", f"— {mark}(사용자 12-04): 그대로 둔다.")
    problems = _decide(_ledger_state(approval_body=_delegated(items="«정할 것» 17"), ledger=ledger,
                                     title="fix(x) (원장 #1963 «정할 것» 17)"))
    assert any("결정되지 않았다" in p for p in problems), problems


def test_an_item_matching_only_part_of_a_longer_piece_is_not_carried():
    ledger = _LEDGER.replace("첫째 확인 항목 · (판단) 둘째 확인 항목", "첫째 확인 항목을 넘어선 글 · (판단) 둘째 확인 항목")
    problems = _decide(_ledger_state(ledger=ledger))
    assert any("사용자 몫" in p for p in problems), problems


def test_main_reads_the_ledger_a_delegation_names_and_none_without_checks():
    delegated = _Fake(comments=[_raw_comment(_delegated())], view=_view_with(body=_pr_body()))
    code, _out = _main(delegated, "--check")
    assert code == 0, _out
    assert ["gh", "issue", "view", "1963", "--json", "body"] in [c[:6] for c in delegated.calls]
    # 대조할 확인 항목도 검토 id 도 없으면 읽지 않는다 / nothing to compare, nothing to read
    direct = _Fake(view=_view_with(body=_pr_body(checks=(), verdicts=())))
    _main(direct, "--check")
    assert not [c for c in direct.calls if c[:3] == ["gh", "issue", "view"]]


def _view_with(**over):
    view = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD,
            "changedFiles": 1, "files": [{"path": "src/services/x.py"}], "title": "fix(x) (원장 #1963 N04 P1-12)",
            "body": ""}
    view.update(over)
    return view


# --- 5. 반례 코퍼스 — gh 문서가 적은 값 중 검사 목록 밖의 것 ------------------------------------

# witness-corpus: gh pr checks --help 가 적은 bucket 값 중 통과가 아닌 것 — 머지를 막아야 한다
_GH_NOT_PASSED_BUCKETS = ["fail", "pending", "cancel"]


@pytest.mark.parametrize("bucket", _GH_NOT_PASSED_BUCKETS)
def test_gh_documented_non_passing_buckets_refuse(bucket):
    assert _decide(_state(checks=_with_bucket("E2E (Playwright)", bucket))) == [
        f"검사 «E2E (Playwright)» = {bucket}", "required 검사 «E2E (Playwright)» 가 통과 목록에 없다"]


# witness-corpus: gh help exit-codes 의 코드 중 JSON 을 믿을 수 없는 것 — 2 취소 · 4 인증 필요
_GH_UNTRUSTED_EXIT_CODES = [2, 4]


@pytest.mark.parametrize("code", _GH_UNTRUSTED_EXIT_CODES)
def test_gh_exit_codes_without_trustworthy_json_raise(code):
    probe = [sys.executable, "-c", f"import sys; print('[]'); sys.exit({code})"]
    with pytest.raises(ma.CommandFailed):
        ma._run(probe, ma._CHECKS_EXIT_OK)  # noqa: SLF001


# --- 6. 실행기 — 종료 코드 -------------------------------------------------------------


def test_run_accepts_listed_exit_codes_and_rejects_others():
    """gh pr checks 는 진행 중이면 8 로 끝나도 JSON 을 찍는다 — 허용한 코드만 받고 나머지는 실패로."""
    probe = [sys.executable, "-c", "import sys; print('[]'); sys.exit(8)"]
    assert ma._run(probe, frozenset({0, 1, 8})).strip() == "[]"  # noqa: SLF001
    with pytest.raises(ma.CommandFailed):
        ma._run(probe)  # noqa: SLF001


# --- 4g. 직접 승인한 머지의 사용자 확인 항목 (원장 #2027 O05 P2-14) — 알릴 뿐 막지 않는다 ---------------------------

def _direct(*, checks=("1. 첫째 확인 항목", "2. 옮기지 않은 항목"), title="fix(x): 고침 ([WBS] #1963 N04)", **kwargs):
    view = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD, "changedFiles": 1,
            "files": [{"path": "src/services/x.py"}], "title": title, "body": _pr_body(checks=checks)}
    return _Fake(view=view, **kwargs)


@pytest.mark.parametrize("extra", [(), ("--check",)], ids=["merge", "check"])
def test_a_direct_merge_says_which_human_checks_are_not_in_the_ledger(extra):
    code, out = _main(_direct(), *extra)
    assert code == 0, out
    note = out.partition("⚠️ 직접 승인")[2]  # --check 는 그 앞에 확인 항목을 모두 싣는다 / --check lists every item before it
    assert "- (#1836) 옮기지 않은 항목" in note and "#1963" in note, out
    assert "첫째 확인 항목" not in note, out


def test_a_direct_merge_with_nothing_left_to_carry_is_silent():
    code, out = _main(_direct(checks=("1. 첫째 확인 항목", "2. (판단) 둘째 확인 항목")))
    assert code == 0 and "직접 승인" not in out, out


def test_a_direct_merge_without_a_readable_checks_section_says_so():
    """🔴 절 이름이 달라 못 찾은 것과 항목이 없는 것을 가르지 못한다 — 조용히 지나가지 않는다."""
    code, out = _main(_direct(checks=()))
    assert code == 0 and "사용자 확인 항목을 못 찾았다" in out, out


def test_a_merge_with_an_unexpected_tree_still_names_uncarried_checks():
    """머지는 이미 됐다 — 트리가 어긋나 3 으로 끝나도 옮길 항목은 남는다."""
    code, out = _main(_direct(merge_commit_tree="d" * 40))
    assert code == 3 and "- (#1836) 옮기지 않은 항목" in out, out


def test_a_merge_whose_confirmation_fails_still_names_uncarried_checks():
    """머지 명령 뒤의 확인이 끊겨 2 로 끝나도 옮길 항목은 남는다(Cursor #2036)."""
    code, out = _main(_direct(fail=["git", "rev-parse", f"{_MERGE}^{{tree}}"]))
    assert code == 2 and "- (#1836) 옮기지 않은 항목" in out, out


def test_a_ledger_without_a_share_section_is_not_read_as_all_carried():
    """🔴 «사용자 몫» 절이 없으면 옮긴 것이 아니라 못 잰 것이다 — 직접 승인은 알리고 위임은 막는다."""
    items = ["첫째 확인 항목"]
    assert ma._uncarried(1836, items, "## 결정 기록\n\n- (#1836) 첫째 확인 항목") is None
    fake = _direct()
    fake.ledger = "## 결정 기록\n\n- (#1836) 첫째 확인 항목"
    code, out = _main(fake)
    assert code == 0 and "대조하지 못했다" in out, out
    ledger = _LEDGER.replace("## 사용자 몫", "## 다른 절")
    assert any("«## 사용자 몫» 절이 없다" in p for p in _decide(_ledger_state(ledger=ledger)))


def test_check_mode_names_uncarried_checks_before_any_approval():
    """승인을 묻기 전에 보는 화면이다 — 승인 기록이 없어 막힌 때에도 알린다."""
    code, out = _main(_direct(comments=[]), "--check")
    assert code == 1 and "- (#1836) 옮기지 않은 항목" in out, out
    # 아직 직접 승인인지 위임인지 모른다 — 위임이면 확인받은 것도 모두 옮긴다(Cursor #2036)
    # the approval kind is still unknown; a delegated one must carry every item
    assert "승인 전" in out and "위임이면 모두" in out and "직접 승인 —" not in out, out


@pytest.mark.parametrize("kwargs", [{"fail": ["gh", "issue", "view"]}, {"title": "fix(x): 원장 없는 고침"}],
                         ids=["unreadable-ledger", "no-ledger-named"])
def test_a_direct_merge_that_cannot_compare_says_so_and_lists_every_check(kwargs):
    """🔴 못 재면 조용하지 않다 — 비교하지 못했다고 말하고 항목을 모두 보인다."""
    code, out = _main(_direct(**kwargs))
    assert code == 0 and "대조하지 못했다" in out, out
    assert "첫째 확인 항목" in out and "옮기지 않은 항목" in out, out


def test_a_delegated_merge_gets_no_direct_merge_note():
    fake = _direct(checks=("1. 첫째 확인 항목", "2. (판단) 둘째 확인 항목"), title="fix(x): 고침 (원장 #1963 N04 P1-12)",
                   comments=[_raw_comment(_delegated())])
    code, out = _main(fake)
    assert code == 0 and "직접 승인" not in out, out


# --- 관문이 남기는 사실 — 외부 판정 · 제목과 바뀐 파일 · 관문의 판 (원장 #1999 M03 · M05) ---

_GROK_BODY = ("## Grok claim-review\n\n- session: 0d51302a-b70d-4c18-b1f7-141ac6c1ab91\n- claim: x\n"
              "- verdict: WEAKENED — 까닭\n")


@pytest.mark.parametrize(("body", "want"), [
    (_GROK_BODY, "- 외부 판정: WEAKENED"),
    ("", "- 외부 판정: 없음"),
    ("- verdict: HOLDS\n", "- 외부 판정: 없음"),
])
def test_the_record_and_the_question_say_whether_an_external_verdict_exists(body, want):
    """🔴 외부 판정이 하나도 없는 머지는 그 사실이 기록과 질문에 남는다 — 막지는 않는다."""
    view = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD, "changedFiles": 1,
            "files": [{"path": "src/services/x.py"}], "title": "fix: x", "body": body}
    fake = _Fake(view=view)
    _code, asked = _main(fake, "--check")
    assert want.removeprefix("- ") in asked, asked
    code, out = _main(fake)
    assert code == 0, out
    assert any(line.startswith(want) for line in _posted(fake).splitlines()), _posted(fake)


def test_the_record_puts_the_title_next_to_what_changed():
    """제목 옆에 바뀐 파일을 폴더별로 적는다 — 뒤에 더한 커밋이 제목을 벗어났는지 사람이 본다."""
    view = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD, "changedFiles": 4,
            "files": [{"path": p} for p in ("src/gate/a.py", "src/gate/b.py", "tests/unit/x.py", "README.md")],
            "title": "fix(gate): 판정을 고친다", "body": ""}
    fake = _Fake(view=view)
    code, out = _main(fake)
    assert code == 0, out
    line = next(ln for ln in _posted(fake).splitlines() if ln.startswith("- 제목 ↔ 바뀐 파일:"))
    assert "fix(gate): 판정을 고친다" in line, line
    assert "4개 — src/gate 2 · README.md 1 · tests/unit 1" in line, line


def _change_line(title: str, files: list[str], changed: int) -> str:
    return ma._change_label({"title": title, "files": files, "changed_files": changed})


@pytest.mark.parametrize(("title", "files", "altered"), [
    ("fix(gate): 판정을 고친다", ["src/gate/a.py"], False),
    ("fix(x): 고침 (원장 #1963)", ["src/gate/a.py"], True),
    ("fix: " + "가" * 200, ["src/gate/a.py"], True),
    ("fix: x", ["C++/src/a.py"], True),
    ("!!!", ["src/gate/a.py"], True),
], ids=["as-is", "symbol-dropped", "cut", "folder-symbol", "nothing-left"])
def test_a_rewritten_title_or_folder_is_said_to_be_rewritten(title, files, altered):
    """🔴 기호를 빼거나 자른 글을 원문처럼 인용하지 않는다."""
    line = _change_line(title, files, 1)
    assert ("그대로가 아니다" in line) is altered, line


def test_a_partial_file_list_is_said_to_be_partial():
    """🔴 gh 는 파일 목록을 100개까지만 준다 — 폴더별 수가 전체의 것처럼 보이면 안 된다."""
    line = _change_line("fix: x", ["src/gate/a.py"] * 100, 144)
    assert "144개 중 목록으로 읽은 100개 — src/gate 100" in line, line
    assert "중 목록" not in _change_line("fix: x", ["src/gate/a.py"], 1)


def test_an_unread_verdict_is_not_called_absent_from_the_body():
    """관문이 못 읽은 꼴일 수도 있다 — 본문에 없다고 단정하지 않는다."""
    label = ma._verdict_label({"body": _GROK_BODY.replace("0d51302a", "0D51302A")})
    assert "읽은 판정이 없다" in label, label


def test_a_title_the_publish_scan_refuses_never_blocks_the_merge():
    view = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": _HEAD, "changedFiles": 1,
            "files": [{"path": "src/services/x.py"}], "title": "fix: someone@corp.example.org", "body": ""}
    fake = _Fake(view=view)
    code, out = _main(fake)
    assert code == 0, out
    assert "corp.example.org" not in _posted(fake)


@pytest.mark.parametrize(("answer", "want", "warned"), [
    ("F:/repo/.git\nF:/repo/.git\n" + "a" * 40 + "\n", "주 체크아웃", False),
    ("F:/repo/.git/worktrees/w\nF:/repo/.git\n" + "a" * 40 + "\n", "다른 워크트리", True),
    ("", "못 읽음", True),
])
def test_the_record_names_the_tree_the_gate_ran_from(answer, want, warned):
    """🔴 관문이 어느 트리의 판으로 돌았는지 적는다 — 고치는 PR 의 관문이 자기 머지를 판정한 적이 있다."""
    class _Gate(_Fake):
        def __call__(self, args, ok_codes=frozenset({0})):
            if args[:2] == ["git", "-C"]:
                self.calls.append(list(args))
                return answer
            return super().__call__(args, ok_codes)

    fake = _Gate()
    _code, asked = _main(fake, "--check")
    assert ("⚠️ 관문" in asked) is warned, asked
    code, out = _main(fake)
    assert code == 0, out
    line = next(ln for ln in _posted(fake).splitlines() if ln.startswith("- 관문:"))
    assert want in line, line


def test_the_plain_merge_command_is_denied_to_the_agent():
    """관문을 거치지 않는 `gh pr merge` 를 두 셸 모두에서 막는다(#2053 «정할 것» 19) — 관문은 제 안에서 부르므로 걸리지 않는다."""
    settings = json.loads((Path(__file__).resolve().parents[3] / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert {"Bash(gh pr merge:*)", "PowerShell(gh pr merge:*)"} <= set(settings["permissions"]["deny"])


# --- 승인 질문에 실을 사실 — 확인 항목 · 판정 출처 · 자기 리뷰 · 점수 영향 · 한계 · main 의 CI (원장 #2119) ---
_QUESTION_BODY = (
    "## 점수에 주는 영향\n\n주로 오르는 방향이다. 폭은 재지 않았다.\n\n## 알려진 한계\n\n- **첫 한계** 는 이렇다.\n- 둘째 한계\n\n"
    "## Grok claim-review\n\n- session: wf_a892d3a1-fe0\n- claim: 주장 하나를 열여섯 자 넘게 적는다\n- verdict: BROKEN — 고쳤다\n\n"
    "## 사람이 눈으로 확인할 것\n\n1. 새 표가 읽기에 자연스러운지 (화면)\n")
_SELF_REVIEW = "## 🔵 SCAManager 분석 결과\n\n**총점: {}/100** (등급 B)\n"


def _question(**over):
    return "\n".join(ma.review_summary(_state(**{"body": _QUESTION_BODY, **over}), _NOW))


@pytest.mark.parametrize("needle", [
    "외부 판정: BROKEN(고정 검토 워크플로)", "새 표가 읽기에 자연스러운지 (화면)", "주로 오르는 방향이다. 폭은 재지 않았다.",
    "**첫 한계** 는 이렇다.", "둘째 한계",
])
def test_the_question_carries_what_the_body_says(needle):
    """🔴 묻는 쪽이 본문을 다시 열지 않아도 질문에 실을 것이 한자리에 나온다."""
    assert needle in _question()


def test_a_body_without_the_sections_says_so():
    out = _question(body="")
    for needle in ("확인 항목: 못 찾았다", "알려진 한계: 본문에 절이 없다", "외부 판정: 없음"):
        assert needle in out, out


@pytest.mark.parametrize(("files", "body", "warned"), [
    (["src/scorer/calculator.py"], "", True), (["src/analyzer/io/ai_review.py"], "", True),
    (["src/constants.py"], "", True),
    (["src/ui/routes/settings.py"], "", False), (["tests/unit/analyzer/test_x.py"], "", False),
    (["src/scorer/calculator.py"], _QUESTION_BODY, False),
])
def test_a_scoring_change_without_the_score_section_is_named(files, body, warned):
    """점수를 움직일 수 있는 파일인데 본문이 방향을 말하지 않으면 알린다."""
    assert ("점수를 움직일 수 있는 파일" in _question(files=files, body=body)) is warned


def test_the_latest_self_review_score_is_shown():
    """🔴 자기 리뷰는 가장 늦은 것의 점수와 주소를 싣는다 — 없으면 없다고 적는다."""
    reviews = [_record(_SELF_REVIEW.format(61), ident=1, when="2026-11-27T01:10:00Z", url=_COMMENT_URL + "1"),
               _record(_SELF_REVIEW.format(82), ident=2, when="2026-11-27T01:20:00Z", url=_COMMENT_URL + "2"),
               _record("점수 이야기: **총점: 99/100**", ident=3, when="2026-11-27T01:25:00Z")]
    out = _question(comments=reviews)
    assert "SCAManager 자기 리뷰: 82점" in out and _COMMENT_URL + "2" in out and "99" not in out, out
    assert "SCAManager 자기 리뷰: 없음" in _question()


def test_a_self_review_that_starts_with_a_warning_is_found():
    """🔴 일부만 분석한 댓글은 경고 인용문이 제목보다 앞선다(#2147 실측) — 그것도 자기 리뷰다."""
    warned = "> ⚠️ **변경의 일부만 분석해 자동 승인과 자동 머지를 하지 않습니다** — 직접 확인하세요\n\n" + _SELF_REVIEW.format(92)
    assert "SCAManager 자기 리뷰: 92점" in _question(comments=[_record(warned)])


def test_the_self_review_line_names_who_posted_it():
    """꼴만 보고 고르므로 누가 올렸는지 함께 적는다 — 남이 흉내 낸 점수를 알아볼 수 있게."""
    posted = {**_record("## 🟢 SCAManager 분석 결과\n\n**총점: 92/100** (등급 A)"), "author": "someone"}
    assert "92점(올린 계정 someone)" in _question(comments=[posted])


_TIP = "a" * 40


@pytest.mark.parametrize(("runs", "needle"), [
    ([{"status": "completed", "conclusion": "success", "headSha": _TIP}], "main 의 CI: 초록"),
    ([{"status": "in_progress", "conclusion": "", "headSha": _TIP}], "⚠️ main 의 CI: 도는 중"),
    ([{"status": "completed", "conclusion": "failure", "headSha": _TIP}], "⚠️ main 의 CI: failure"),
    ([{"status": "completed", "conclusion": "success", "headSha": "b" * 40}], "⚠️ main 의 CI: 끝 커밋의 실행이 아직 없다"),
    ([], "⚠️ main 의 CI: 끝 커밋의 실행이 아직 없다"),
    ({"message": "x"}, "⚠️ main 의 CI: 못 읽었다"),
])
@pytest.mark.parametrize("extra", [["--check"], []], ids=["check", "merge"])
def test_the_state_of_main_ci_is_told_but_never_refuses(runs, needle, extra):
    """🔴 main 끝 커밋의 CI 가 초록이 아니면 질문할 때와 머지할 때 알린다 — 막지는 않는다."""
    class _Ci(_Fake):
        def __call__(self, args, ok_codes=frozenset({0})):
            if args[:3] == ["gh", "run", "list"]:
                return json.dumps(runs)
            if args[:3] == ["git", "rev-parse", "origin/main"]:
                return _TIP + "\n"
            return super().__call__(args, ok_codes)

    code, out = _main(_Ci(), *extra)
    assert code == 0, out
    assert (needle in out) is (bool(extra) or needle.startswith("⚠️")), out


@pytest.mark.parametrize(("approval", "line", "warned"), [
    ("CI 통과하면 머지 (Recommended)", "", True),
    ("화면 확인했습니다, CI 끝나면 머지 진행해주세요", "", True), ("CI 초록이면 머지", "", True), ("문제 없으면 머지", "", True),
    ("CI 통과하면 머지 (Recommended)", "- 이행: CI 통과 → 19개 통과", False),
    ("화면 확인 · 머지 승인 (Recommended)", "", False), ("권장안대로 하면 됩니다", "", False),
    ("머지 승인 (Recommended)", "", False),
])
def test_a_conditional_approval_without_its_outcome_is_named(approval, line, warned):
    """🔴 조건을 달아 받은 승인인데 기록에 이행 줄이 없으면 알린다."""
    fake = _Fake(comments=[_raw_comment(_approval_body(approval=approval) + "\n" + line)])
    code, out = _main(fake, approval=approval)
    assert code == 0 and ("- 이행:" in out) is warned, out


# witness-corpus: 조건을 단 승인이지만 어미가 달라 글자로는 못 알아보는 꼴 — 알림이 빠진다는 한계를 기록한다
_MISSED_CONDITIONS = ["배포 확인 후 머지", "CI 초록 확인되는 대로 머지", "단위 시험까지 보고 머지"]


@pytest.mark.parametrize("approval", _MISSED_CONDITIONS)
def test_a_condition_worded_another_way_is_not_seen(approval):
    """알려진 한계 — 이 꼴은 사람이 이행 줄을 챙긴다. 막는 판정이 아니라 알림이라 놓쳐도 머지 조건은 그대로다."""
    code, out = _main(_Fake(comments=[_raw_comment(_approval_body(approval=approval))]), approval=approval)
    assert code == 0 and "- 이행:" not in out, out


@pytest.mark.parametrize("extra", [["--check"], []], ids=["check", "merge"])
def test_an_outcome_on_a_reposted_record_counts(extra):
    """🔴 안내대로 기록을 다시 올리면 알림이 사라진다 — 가장 이른 기록만 보면 계속 뜬다(#2150 고정 검토)."""
    said = "CI 통과하면 머지 (Recommended)"
    fake = _Fake(comments=[
        _raw_comment(_approval_body(approval=said), ident=1, created_at="2026-11-27T01:02:03Z"),
        _raw_comment(_approval_body(approval=said) + "\n- 이행: CI 통과 → 19개 통과", ident=2, created_at="2026-11-27T01:12:03Z")])
    code, out = _main(fake, *extra, approval=said)
    assert code == 0 and "이행 줄이 없다" not in out, out


# witness-corpus: 최근 머지된 PR 60개가 한계 · 점수 절에 실제로 쓴 제목 — 규칙이 정한 이름이 아니다(#2150 고정 검토가 셈)
_REAL_LIMIT_HEADINGS = ["알려진 한계", "받아들인 한계", "받아들일 대가", "남긴 한계", "남긴 것", "이 PR 이 남긴 한계"]
_REAL_CHECK_HEADINGS = ["사람이 눈으로 확인할 것", "사람이 확인할 것", "🔍 사용자 검증 필요", "사용자 확인"]
_REAL_SCORE_HEADINGS = ["점수에 주는 영향", "점수에 미치는 영향", "점수가 움직이는 방향"]


@pytest.mark.parametrize("heading", _REAL_LIMIT_HEADINGS)
def test_every_heading_used_for_limits_is_read(heading):
    out = _question(body=f"## {heading}\n\n- 첫 한계\n")
    assert f"## {heading}" in out, out
    assert "첫 한계" in out and "절이 없다" not in out, out


@pytest.mark.parametrize("heading", _REAL_CHECK_HEADINGS)
def test_every_heading_used_for_the_human_checks_is_read(heading):
    out = _question(body=f"## {heading}\n\n1. 표가 읽히는지\n")
    assert "표가 읽히는지" in out and "못 찾았다" not in out, out


def test_a_section_is_quoted_whole_and_not_counted():
    """🔴 도입 문장을 한계로 세거나 점수 절의 첫 줄만 실으면 뜻이 뒤집힌다 — 절을 그대로 싣는다(#2150 고정 검토)."""
    out = _question(body="## 점수에 미치는 영향\n\n- 이 꼴은 점수가 바뀌지 않는다\n- 저 꼴은 게이트가 움직인다\n\n"
                         "## 알려진 한계\n\n둘 다 전부터 있던 틈이다.\n\n- 하나\n- 둘\n\n## 다음 절\n\n싣지 않는 줄\n")
    for needle in ("- 이 꼴은 점수가 바뀌지 않는다", "- 저 꼴은 게이트가 움직인다", "둘 다 전부터 있던 틈이다.", "- 하나", "- 둘"):
        assert needle in out, out
    assert "한계 3개" not in out and "한계 2개" not in out and "싣지 않는 줄" not in out, out


def test_the_signature_and_what_bots_append_are_not_quoted():
    """본문 끝의 서명 뒤는 봇이 붙인 글이다 — 확인 항목으로 싣지 않는다(#2131 의 실제 꼴)."""
    out = _question(body="## 사람이 눈으로 확인할 것\n\n1. 표가 읽히는지\n\n🤖 Generated with [Claude Code](https://x)\n\n---\n\n> [!NOTE]\n> **Medium Risk**\n")
    assert "표가 읽히는지" in out and "Generated with" not in out and "Medium Risk" not in out, out


@pytest.mark.parametrize("heading", _REAL_SCORE_HEADINGS)
def test_every_heading_used_for_the_score_is_read(heading):
    out = _question(files=["src/analyzer/x.py"], body=f"## {heading}\n\n오른다. 비교했다.\n")
    assert "오른다. 비교했다." in out and "점수를 움직일 수 있는 파일" not in out, out


@pytest.mark.parametrize("limits", ["- 첫 한계\n  - 안쪽 한계\n", "1. 첫 한계\n2. 안쪽 한계\n", "* 첫 한계\n* 안쪽 한계\n", "첫 한계\n안쪽 한계\n",
                                    "- 첫 한계\n  안쪽 한계\n"], ids=["nested", "numbered", "star", "prose", "wrapped"])
def test_no_limit_is_dropped_by_its_shape(limits):
    """🔴 안쪽 항목 · 번호 · 문장 · 이어진 줄도 싣는다."""
    out = _question(body=f"## 알려진 한계\n\n{limits}")
    assert "첫 한계" in out and "안쪽 한계" in out, out


@pytest.mark.parametrize("error", [RecursionError("deep"), AttributeError("x"), OSError("gone")])
def test_a_failing_ci_lookup_never_stops_the_merge(error):
    code, out = _main(_Fake(raise_on=(["gh", "run", "list"], error)))
    assert code == 0 and "main 의 CI: 못 읽었다" in out, out


# witness-corpus: 점수를 움직일 수 있지만 경로로는 못 알아보는 파일 — 분석기 판과 설정을 담는다
_MISSED_SCORING_FILES = ["package.json", "requirements.txt", "Dockerfile"]


@pytest.mark.parametrize("path", _MISSED_SCORING_FILES)
def test_a_dependency_file_that_can_move_scores_is_not_seen(path):
    """알려진 한계 — 분석기 판을 올리면 점수가 달라질 수 있지만 이 알림은 코드 경로만 본다."""
    assert "점수를 움직일 수 있는 파일" not in _question(files=[path], body="")


# --- 알림 — 막지 않고, 묻거나 머지할 때 빠진 것을 보인다([WBS] #2119) ---------------------

_LATER = "2026-11-27T01:20:00Z"   # 아래 승인(01:10Z) 뒤 / after the answer below
_EARLIER = "2026-11-27T01:05:00Z"


def _answered(extra="", approval=_APPROVAL):
    """01:10Z 에 답하고 01:12Z 에 옮겨 적은 승인 / an approval answered at 01:10Z."""
    return _raw_comment(_approval_body(approval=approval, responded="2026-11-27T01:10Z") + extra, ident=7,
                        created_at="2026-11-27T01:12:03Z")


def _dated_thread(when):
    node = _raw_thread(True)
    node["comments"]["nodes"][0]["createdAt"] = when
    return node


_SELF_BODY = "## 🟢 SCAManager 분석 결과\n\n**총점: 90/100** (등급 A)\n"


@pytest.mark.parametrize("fake, late", [
    ({"threads": [_dated_thread(_LATER)]}, _THREAD_URL),
    ({"threads": [_dated_thread(_EARLIER)]}, None),
    ({"reviews": [_raw_review("지적", submitted_at=_LATER, state="COMMENTED")]}, _REVIEW_URL),
    ({"reviews": [_raw_review("지적", submitted_at=_EARLIER, state="COMMENTED")]}, None),
    ({"reviews": [_raw_review("", submitted_at=_LATER, state="COMMENTED")]}, None),
    ({"reviews": [_raw_review("> **사용자 승인**\n새 지적", submitted_at=_LATER, state="COMMENTED")]}, _REVIEW_URL),
    ({"reviews": [_raw_review("**사용자 승인** 뒤에 온 지적", submitted_at=_LATER, state="COMMENTED")]}, _REVIEW_URL),
    ({"reviews": [_raw_review("**사용자 승인**\n- head: `x`", submitted_at=_LATER, state="COMMENTED")]}, None),
    ({"threads": [_dated_thread("2026-11-27T01:11:00Z")]}, _THREAD_URL),
    ({"comments": [_answered(), _raw_comment(_SELF_BODY, ident=8, created_at=_LATER, url="https://x/self")]},
     "https://x/self"),
    ({"comments": [_answered(), _raw_comment("사람이 단 말", ident=8, created_at=_LATER, url="https://x/talk")]}, None),
], ids=["뒤 스레드", "앞 스레드", "뒤 리뷰", "앞 리뷰", "빈 리뷰", "표지를 인용한 뒤 리뷰", "표지로 시작하는 뒤 리뷰", "승인 기록인 리뷰", "바로 다음 분", "뒤 자기 리뷰", "뒤 잡담"])
def test_a_finding_that_came_after_the_answer_is_shown(fake, late):
    """🔴 사용자가 답한 뒤에 온 지적은 질문에 없었다 — 닫힌 스레드라도 보인다. 막지는 않는다.
    A finding newer than the user's answer was not in the question; it is shown, resolved or not, without blocking."""
    code, out = _main(_Fake(**{"comments": [_answered()], **fake}))
    assert code == 0, out
    assert ("답한 뒤에 온 지적" in out) is (late is not None) and (late is None or late in out), out


def test_a_finding_in_the_same_minute_as_the_answer_is_not_called_late():
    """응답 시각은 분까지만 안다 — 같은 분이면 앞뒤를 모른다. / The answer time has no seconds."""
    _code, out = _main(_Fake(comments=[_answered()], threads=[_dated_thread("2026-11-27T01:10:59Z")]))
    assert "답한 뒤에 온 지적" not in out


@pytest.mark.parametrize("checked_at, noted", [
    (datetime(2026, 11, 27, 1, 5, tzinfo=timezone.utc), False),
    (datetime(2026, 11, 27, 1, 15, tzinfo=timezone.utc), True),
    (None, True),
], ids=["답하기 전에 점검", "답한 뒤에 점검", "점검 없음"])
def test_a_merge_says_when_this_head_was_not_checked_before_the_answer(checked_at, noted):
    """🔴 묻기 전에 그 head 로 `--check` 를 돌린 기록이 없으면 알린다 — 질문에 빠진 것이 있을 수 있다."""
    fake = _Fake(comments=[_answered()])
    if checked_at:
        _main(fake, "--check", now=checked_at)
    code, out = _main(fake)
    assert code == 0 and ("묻기 전 점검 기록이 없다" in out) is noted, out


def test_a_check_of_another_head_or_pr_does_not_count(_check_log):
    _check_log.write_text("".join(json.dumps({"at": "2026-11-27T01:00Z", "pr": pr, "head": head}) + "\n"
                                  for pr, head in ((1836, "a" * 40), (1837, _HEAD))) + "끊긴 줄\n" + "[" * 200_000 + "\n", encoding="utf-8")
    assert "묻기 전 점검 기록이 없다" in _main(_Fake(comments=[_answered()]))[1]


def test_an_unwritable_check_log_is_said_and_never_blocks(monkeypatch, tmp_path):
    monkeypatch.setattr(ma, "_CHECK_LOG", tmp_path)  # 폴더라 쓸 수 없다 / a folder, so it cannot be written
    code, out = _main(_Fake(), "--check")
    assert code == 0 and "점검 기록을 남기지 못했다" in out


@pytest.mark.parametrize("warning", ["> ⚠️ **변경의 일부만 분석해 자동 승인과 자동 머지를 하지 않습니다**",
                                     "> ⚠️ **AI 리뷰에 실패해 이 점수를 신뢰할 수 없습니다**"])
def test_the_self_review_line_carries_the_warning_above_the_score(warning):
    """🔴 점수만 옮기면 «일부만 봤다» · «믿을 수 없다» 가 빠진다 — 제목 앞의 인용문을 함께 찍는다."""
    body = f"{warning}\n\n{_SELF_BODY}\n> 본문 속 인용\n"
    _code, out = _main(_Fake(comments=[_answered(), _raw_comment(body, ident=8, created_at=_EARLIER)]), "--check")
    line = next(x for x in out.split("\n") if "자기 리뷰: 90점" in x)
    assert warning.removeprefix("> ") in line and "본문 속 인용" not in line
    _code, plain = _main(_Fake(comments=[_answered(), _raw_comment(_SELF_BODY, ident=8, created_at=_EARLIER)]), "--check")
    assert "⚠️" not in next(x for x in plain.split("\n") if "자기 리뷰: 90점" in x), "대조 — 경고가 없으면 붙이지 않는다"


_GROK_ID, _WF_ID = "019f5a10-1111-7000-8000-000000000001", "wf_0a1b2c3d-4e5"


@pytest.mark.parametrize("ledger_has, missing", [((), (_GROK_ID, _WF_ID)), ((_GROK_ID,), (_WF_ID,)),
                                                 ((_GROK_ID, _WF_ID), ())])
def test_review_run_ids_missing_from_the_ledger_are_listed(ledger_has, missing):
    """🔴 본문의 검토 run id 가 원장에 없으면 그 id 를 적는다 — 검토 횟수를 원장에서 센다."""
    fake = _Fake()
    fake.view.update(title="fix: x ([WBS] #2119)", body="\n".join([
        "## Grok claim-review", "", f"- session: {_WF_ID}", "- claim: 열여섯 글자를 넘기는 주장 한 줄이다",
        "- verdict: SURVIVES — 없음", f"- session: {_GROK_ID}", "- claim: 열여섯 글자를 넘기는 주장 한 줄이다",
        "- verdict: SURVIVES — 없음"]))
    fake.ledger = _LEDGER + "\n" + " ".join(ledger_has)
    code, out = _main(fake)
    noted = [line for line in out.split("\n") if "원장 #2119 에 없는 검토 id" in line]
    assert code == 0 and bool(noted) is bool(missing), out
    assert all((i in noted[0]) is (i in missing) for i in (_GROK_ID, _WF_ID)) if noted else True


def test_the_outcome_lines_are_shown_next_to_what_the_gate_measured():
    """🔴 이행 줄에 계획이 적혀도 글자만 있으면 통과했다 — 관문이 잰 검사와 나란히 보인다."""
    said = "CI 통과하면 머지 (Recommended)"
    fake = _Fake(comments=[_answered("\n- 이행: CI 통과 → 끝나면 머지한다", approval=said)])
    code, out = _main(fake, approval=said)
    shown = next((block for block in out.split("\n") if "끝나면 머지한다" in block), "")
    assert code == 0 and "관문이 잰 검사" in out and shown, out
    assert "관문이 잰 검사" not in _main(_Fake())[1], "대조 — 조건 없는 승인에는 찍지 않는다"
    hidden = _Fake(comments=[_answered("\n<!--\n- 이행: CI 통과 → 통과\n-->", approval=said)])
    assert "이행 줄이 없다" in _main(hidden, approval=said)[1], "보이지 않는 줄은 이행이 아니다"


@pytest.mark.parametrize("extra, noted", [((), True), (("- 범위: 네 꼴 · 한 줄 → 네 꼴 · 두 줄",), False),
                                          (("- 범위: 네 꼴",), True),
                                          (("- 범위: <물을 때> → <실제>",), True),
                                          (("- 범위: 네 꼴 → <실제>",), True),
                                          (("- 범위: <br> 꼴 하나 → <br> · <hr> 꼴 둘",), False),
                                          (("<!--", "- 범위: 네 꼴 → 다섯 꼴", "-->"), True)])
def test_a_delegated_merge_is_asked_for_its_scope_line(extra, noted):
    """🔴 물을 때보다 넓어진 위임은 사용자가 머지 뒤에야 안다 — «물을 때 → 실제» 줄이 없으면 알린다."""
    fake = _Fake(comments=[_raw_comment(_delegated(extra=extra))])
    fake.view.update(title="fix(x): 고침 (원장 #1963 N04 P1-12)", body=_pr_body())
    code, out = _main(fake)
    assert code == 0 and ("범위 줄이 없다" in out) is noted, out
    assert "묻기 전 점검 기록이 없다" not in out, "위임은 머지를 묻지 않는다"
