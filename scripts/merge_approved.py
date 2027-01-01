"""사용자가 승인한 head 로만 PR 을 squash 머지한다 — 승인 · 검사 · 화면 확인 · 트리를 기계로 확인한 뒤(회고 원장 L06).
Squash-merge a PR only at the head the user approved, after mechanical checks (retro ledger L06).

    py -3 scripts/merge_approved.py 1836 --head 9c01d5c2 --approval "머지 승인합니다"
    py -3 scripts/merge_approved.py 1836 --head 9c01d5c2 --approval "…" --visual "화면 확인했습니다"
    py -3 scripts/merge_approved.py 1836 --head 9c01d5c2 --approval "…" --check   # 조건 · 리뷰 상태만 본다

하나라도 못 재면 막는다(fail-closed):
  1. PR 이 열려 있고 초안이 아니며 base 가 main 이다 · --head 는 지금 head 의 앞자리일 뿐이다. 승인은 PR 댓글·리뷰의
     기록이다. 본문의 CRLF 를 LF 로 바꾸고 앞뒤를 뺀 뒤 첫 줄이 `**사용자 승인**` 이고, `- head:` 줄이 지금 head
     40자리, `- 발화:` 줄이 --approval 발화와 정확히 같고, `- 옮겨 적음 · 응답 시각: YYYY-MM-DDTHH:MMZ` 줄이 꼭 하나
     있어 그 시각(UTC · 사용자가 답한 때)이 기록을 올린 시각보다 늦지 않아야 한다. `**머지 승인 기록**` 이 있으면 세지 않는다.
     리뷰는 state 가 APPROVED 또는 COMMENTED 일 때만 센다. 승인 뒤 head 가 바뀌었으면 그 40자리로 다시 받는다.
  2. 그 head 의 검사가 모두 끝났고 실패 · 취소가 없다 · main 의 required 검사가 모두 그 안에서 통과했다.
  3. `src/templates/` · `src/static/` · `src/i18n/` 를 바꾼 PR 은 사용자가 화면을 본 발화(`--visual`)가 있다 — 정적
     시험 통과는 근거가 아니다. 문구도 화면이다(길이가 줄바꿈을 바꾼다). 바꾼 파일 목록을 다 못 읽으면 시각 변경으로 본다.
     같은 발화가 승인 기록에도 `- 화면을 본 발화: «…»` 줄로 있어야 한다(#2053 «정할 것» 19).
  4. main 과 합친 트리 = 시험한 트리(기본 = PR head 의 트리 · 합친 트리를 따로 돌렸으면 `--tested-tree`).
  5. 리뷰 스레드가 모두 resolved 다 — 판정 때와 기록 댓글 직전에 두 번 읽는다. 지난 head 에 단 스레드(outdated)도 센다.
     resolve 여부만 본다 — 답을 달았는지, 리뷰 본문 · 이슈 댓글로 단 지적은 보지 않는다. 다음 쪽이 있어(100개 넘음) 다 못
     읽었거나 꼴을 못 읽으면 막는다. 발화에 줄바꿈이 있으면 막는다(기록 댓글의 줄을 위조할 수 있다).
건 뒤에는 PR 에 승인 기록 댓글(상태 «머지 확인 전» · 발화 인용 · 근거 댓글 · 응답 시각 · head · 화면 확인 · 트리)을 남기고
`--match-head-commit` 으로 머지한 다음, 머지 커밋의 트리가 시험한 트리인지 다시 보고 그 댓글의 상태 줄만 «머지됨 <커밋>» 으로
고친다 — 어디서 끊겨도 기록이 거짓을 말하지 않는다. 발화는 사용자가 한 말을 그대로 옮긴다 — 지어내지 않는다.
종료: 0 머지 · 기록 완료 / 1 막음 / 2 못 읽음 · 머지 단계 실패(기록은 «확인 전») / 3 머지 커밋 트리 ≠ 시험한 트리 /
4 머지됐지만 기록 상태 줄을 못 고침(알린 주소의 댓글을 직접 고친다).
"""
import argparse
import itertools
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

# 머지 기록 댓글도 공개 쓰기다 — 게시 전 검사 훅은 도구 호출만 보고 이 스크립트의 subprocess 는 못 보므로, 올리기 전에 같은 꼴로 잰다(원장 #1940 M03 P2-16).
# The merge record is a public write the hook never sees; scan it with the same shapes before posting.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scan_publish import count_kinds  # noqa: E402  # pylint: disable=wrong-import-position
# 당길 때 할 일 — 세션 시작 점검과 같은 한 판정(원장 #1963 N06 P2-60) / the same pull judgement as the session-start check
from check_hook_surface_fresh import after_merge_notes  # noqa: E402  # pylint: disable=wrong-import-position

_BASE = "main"
# 화면을 정하는 파일 — 마크업 · 스타일 · 문구. 데이터 로직(`src/ui/`)은 단위 · e2e 가 잰다
# Files that define the screen: markup, style, text. Data logic (src/ui/) is measured by unit and e2e tests.
_VISUAL_PREFIXES = ("src/templates/", "src/static/", "src/i18n/")
# gh pr checks 의 bucket — 통과로 치는 것 / buckets that count as passed
_PASSED = frozenset({"pass", "skipping"})
# gh pr checks 는 실패면 1, 진행 중이면 8 로 끝난다 — 그때도 JSON 은 찍는다
# gh pr checks exits 1 on a failure and 8 while pending, still printing the JSON
_CHECKS_EXIT_OK = frozenset({0, 1, 8})
_HEX = re.compile(r"^[0-9a-f]{7,40}$")
_TREE = re.compile(r"^[0-9a-f]{40}$")
# 스크립트가 다는 기록의 표식 — 이 본문은 사용자 승인이 아니다
# Marker on the record this script posts; that body is not the user's approval.
_MARKER = "**머지 승인 기록**"
# 사용자가 PR 에 올리는 승인 기록의 첫 줄 / the first line of the user's approval record.
_USER_APPROVAL = "**사용자 승인**"
# 옮겨 적은 승인의 표기 — 사용자가 답한 시각(UTC · 분). 에이전트가 사용자 계정으로 옮겨 적으므로 사람이 단 글과 이 줄로
# 가른다(#1940 결정 3(B) · 원장 #1963 N05 P2-45 · P2-46). 올린 시각보다 늦을 수 없다.
# The transcription mark: the user's reply time (UTC, minutes); it cannot be later than the posting.
_TIME_LABEL = "- 옮겨 적음 · 응답 시각: "
_TIME_LINE = re.compile(r"- 옮겨 적음 · 응답 시각: (\d{4}-\d{2}-\d{2}T\d{2}:\d{2})Z")
_TIME_VALUE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z")
_TIME_PLACEHOLDER = "<YYYY-MM-DDTHH:MMZ — 사용자가 답한 시각(UTC) · 지금 시각이 아니다>"
# 기록 댓글의 상태 줄 — 처음엔 «확인 전», 머지 커밋을 확인한 뒤에만 «머지됨» 으로 고친다. 어디서 끊겨도(머지 실패 ·
# Ctrl+C · 터미널 종료) 기록이 거짓을 말하지 않는다(원장 #1963 N05 P2-47 · Grok 46f60a78).
# The record starts as pending and is marked merged only after the merge commit is confirmed.
_STATUS_PREFIX = "- 상태: "
_PENDING = _STATUS_PREFIX + "머지 확인 전 — 이 줄이 남아 있으면 머지되지 않았거나 머지 확인을 기록하지 못했다"
# gh pr comment 가 표준 출력 끝에 찍는 댓글 주소 / the comment URL gh prints last
_COMMENT_ID = re.compile(r"#issuecomment-(\d+)$")
# 외부 리뷰가 돌 틈 — 이보다 새 PR 은 승인 질문 전에 다시 본다(경고만 · #1944 는 연 지 16초에 물었다 · N05 P2-51)
# External reviews need time to run; a younger PR gets a warning before the approval question.
_REVIEW_SETTLE_MINUTES = 10
# 묻기 전 점검(`--check`)의 기록 — 이 PC 에만 둔다. 승인을 물은 head 로 점검했는지 머지 때 되짚는다
# Where `--check` runs are noted, on this PC only, so a merge can tell whether the asked head was checked first.
_CHECK_LOG = Path.home() / ".scamanager" / "merge-checks.jsonl"
# 세는 리뷰 state — 이 둘만. 빠짐 · 빈 값 · 대소문자 · 공백은 제출이 아니다
# Review states that count. Missing, empty, case, and padding do not.
_COUNTED_REVIEW_STATES = frozenset({"APPROVED", "COMMENTED"})
# 리뷰 스레드 — 읽기만 하는 질의다. 100개를 넘으면 다음 쪽을 읽지 않고 막는다(원장 #1963 N01 P1-2)
# Review threads: a read-only query. Past 100 the next page is not read; the gate refuses instead.
_THREADS_QUERY = (
    "query($owner:String!,$name:String!,$number:Int!){repository(owner:$owner,name:$name){"
    "pullRequest(number:$number){reviewThreads(first:100){pageInfo{hasNextPage}"
    "nodes{isResolved comments(first:1){nodes{author{login} url createdAt}}}}}}}"
)


class CommandFailed(RuntimeError):
    """외부 명령 실패 — 막는 쪽으로 간다 / an external command failed; callers fail closed."""

    def __init__(self, args, returncode):
        super().__init__(f"exit {returncode}: {' '.join(args[:4])} …")
        self.returncode = returncode


# 사실을 못 읽은 것 — 막는다(종료 2). 너무 깊은 JSON 도 여기다 / facts that could not be read; refuse with exit 2
_UNREADABLE = (CommandFailed, ValueError, AttributeError, TypeError, RecursionError)
# 올리기 · 머지 단계에서 잡는 실패 — Ctrl+C 같은 중단은 잡지 않는다(기록은 «확인 전» 이라 참으로 남는다)
# Failures caught while sending; interrupts are not caught (the record stays truthfully pending).
_SEND_ERRORS = (CommandFailed, ValueError, KeyError, TypeError, OSError)


def _run(args, ok_codes=frozenset({0})):
    """명령을 돌려 표준 출력을 돌려준다 / run a command and return its stdout."""
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          check=False)
    if proc.returncode not in ok_codes:
        raise CommandFailed(args, proc.returncode)
    return proc.stdout


def _json(run, args, ok_codes=frozenset({0})):
    return json.loads(run(args, ok_codes) or "null")


def _flatten_pages(data):
    """`gh api --paginate --slurp` 는 페이지 배열의 배열이다 — 한 목록으로 펼친다.
    Slurped pages are a list of arrays; flatten them into one list.
    """
    if not isinstance(data, list) or any(not isinstance(page, list) for page in data):
        raise ValueError("댓글·리뷰 페이지 꼴을 못 읽었다")
    return [item for page in data for item in page]


def _author(item: dict) -> str:
    user = item.get("user")
    if isinstance(user, dict) and isinstance(user.get("login"), str):
        return user["login"]
    return ""


def _text_field(item: dict, key: str) -> str:
    value = item.get(key)
    return value if isinstance(value, str) else ""


def _norm_comment(item) -> dict:
    """이슈 댓글에서 본문 · 작성자 · 시각만 남긴다 / keep body, author, and created time."""
    if not isinstance(item, dict):
        raise ValueError("댓글 항목이 객체가 아니다")
    return {"id": item.get("id"), "body": _text_field(item, "body"), "author": _author(item),
            "created_at": _text_field(item, "created_at"), "html_url": _text_field(item, "html_url")}


def _norm_review(item) -> dict:
    """리뷰에서 본문 · 작성자 · 제출 시각만 남긴다 / keep body, author, and submitted time."""
    if not isinstance(item, dict):
        raise ValueError("리뷰 항목이 객체가 아니다")
    return {"id": item.get("id"), "body": _text_field(item, "body"), "author": _author(item),
            "state": _text_field(item, "state"), "submitted_at": _text_field(item, "submitted_at"),
            "html_url": _text_field(item, "html_url")}


def _load_notes(run, path: str, norm) -> list:
    """GET 이다 — `-f` 를 붙이면 gh 가 POST 로 바꾼다. `--jq` 는 페이지마다 따로 돌아 한 JSON 이 아니게 된다.
    GET only: `-f` switches gh to POST. `--jq` runs per page, so it is not one JSON value.
    """
    data = _json(run, ["gh", "api", "--paginate", "--slurp", path])
    return [norm(item) for item in _flatten_pages(data)]


def _first_comment(node: dict) -> dict:
    """스레드의 첫 지적 — 작성자 · 주소 · 시각만. 꼴이 다르면 빈 값(알림 문구에만 쓴다).
    The thread's first comment: author, URL and time, empty when the shape differs (used in messages only).
    """
    comments = node.get("comments")
    nodes = comments.get("nodes") if isinstance(comments, dict) else None
    first = nodes[0] if isinstance(nodes, list) and nodes and isinstance(nodes[0], dict) else {}
    author = first.get("author")
    login = author.get("login") if isinstance(author, dict) else None
    return {"author": login if isinstance(login, str) else "", "url": _text_field(first, "url"),
            "created_at": _text_field(first, "createdAt")}


def _norm_thread(node) -> dict:
    """닫힘 여부는 bool 이어야 한다 — 빠짐 · 글자는 못 읽은 것이다.
    The resolution must be a bool; missing or text means unreadable.
    """
    if not isinstance(node, dict) or type(node.get("isResolved")) is not bool:
        raise ValueError("리뷰 스레드 항목을 못 읽었다")
    return {"resolved": node["isResolved"], **_first_comment(node)}


def _review_threads(run, pr: int) -> list:
    """PR 의 리뷰 스레드 전부 — 다음 쪽이 있으면(100개 넘음) 다 못 읽은 것이다.
    Every review thread of the PR; a next page (over 100) means not all were read.
    """
    data = _json(run, ["gh", "api", "graphql", "-f", f"query={_THREADS_QUERY}",
                       "-F", "owner={owner}", "-F", "name={repo}", "-F", f"number={pr}"])
    try:
        threads = data["data"]["repository"]["pullRequest"]["reviewThreads"]
        nodes, more = threads["nodes"], threads["pageInfo"]["hasNextPage"]
    except (KeyError, TypeError) as exc:
        raise ValueError("리뷰 스레드 답의 꼴을 못 읽었다") from exc
    if more is not False:
        raise ValueError("리뷰 스레드가 100개를 넘거나 다음 쪽 여부를 모른다 — 다 못 읽었다")
    if not isinstance(nodes, list):
        raise ValueError("리뷰 스레드 목록을 못 읽었다")
    return [_norm_thread(node) for node in nodes]


def gather(pr: int, run=_run) -> dict:
    """판정에 쓸 사실을 모은다 — 값만, 판정은 `decide` 가 한다 / collect the facts; `decide` judges them."""
    view = _json(run, ["gh", "pr", "view", str(pr), "--json",
                       "state,isDraft,baseRefName,headRefOid,changedFiles,files,createdAt,title,body"])
    head = view.get("headRefOid") or ""
    checks = _json(run, ["gh", "pr", "checks", str(pr), "--json", "name,bucket,startedAt"], _CHECKS_EXIT_OK)
    required = _json(run, ["gh", "api", f"repos/{{owner}}/{{repo}}/branches/{_BASE}/protection/required_status_checks",
                           "--jq", ".contexts"])
    notes = f"repos/{{owner}}/{{repo}}"
    comments = _load_notes(run, f"{notes}/issues/{pr}/comments", _norm_comment)
    reviews = _load_notes(run, f"{notes}/pulls/{pr}/reviews", _norm_review)
    threads = _review_threads(run, pr)
    run(["git", "fetch", "-q", "origin", _BASE, f"pull/{pr}/head"])
    head_tree = run(["git", "rev-parse", f"{head}^{{tree}}"]).strip() if head else ""
    # 충돌이면 merge-tree 가 1 로 끝난다 — 그때 합친 트리는 없다 / exit 1 = conflict: no merged tree
    try:
        merged_tree = run(["git", "merge-tree", "--write-tree", f"origin/{_BASE}", head]).splitlines()[0].strip()
    except (CommandFailed, IndexError):
        merged_tree = ""
    return {
        "state": view.get("state"), "draft": view.get("isDraft"), "base": view.get("baseRefName"),
        "head": head, "files": [f.get("path", "") for f in view.get("files") or []],
        "changed_files": view.get("changedFiles"), "checks": checks, "required": required,
        "skipped_titles": _skipped_titles(run, head, checks),
        "head_tree": head_tree, "merged_tree": merged_tree,
        "comments": comments, "reviews": reviews, "threads": threads,
        "created_at": view.get("createdAt"), "number": pr, "title": view.get("title"), "body": view.get("body"),
    }


def _outside_text(text, limit: int = 60) -> str:
    """바깥에서 온 이름 · 제목을 기록에 적을 한 토막으로 — 글자 · 숫자와 몇 기호만 남기고 자른다.

    게시 검사에 걸리는 글이면 빈 글자다 — 기록 한 줄 때문에 머지가 막히지 않는다.
    One safe fragment of outside text; empty when the publish scan would refuse it.
    """
    cleaned = " ".join(re.sub(r"[^\w .,:/()-]+", " ", str(text)).split())[:limit].strip()
    return "" if count_kinds(cleaned) else cleaned


def _skipped_titles(run, head: str, checks) -> dict[tuple[str, str], str]:
    """건너뛴 검사의 제목 — 돌지 못한 외부 리뷰가 까닭을 거기에 적는다. 못 읽으면 빈 사전이고 막지 않는다(판정이 아니라 기록).

    Titles of skipped checks (an external review says there why it did not run). Best effort, never blocks.
    """
    if not isinstance(checks, list) or not any(isinstance(c, dict) and c.get("bucket") == "skipping" for c in checks):
        return {}
    try:
        payload = _json(run, ["gh", "api", f"repos/{{owner}}/{{repo}}/commits/{head}/check-runs?per_page=100"])
        rows = [row for row in payload["check_runs"] if isinstance(row, dict)]
    except (*_SEND_ERRORS, RecursionError):
        return {}
    # 이름이 같은 검사나 앞서 돈 실행이 함께 온다 — 이름과 시작 시각이 맞는 건너뛴 실행만 보고, 그래도 다르면 적지 않는다.
    # Same-named checks and earlier runs come along: match name and start time, and write nothing if still ambiguous.
    titles: dict[tuple[str, str], set[str]] = {}
    for row in rows:
        output = row.get("output")
        title = output.get("title") if isinstance(output, dict) else None
        if row.get("conclusion") in ("neutral", "skipped") and isinstance(title, str):
            titles.setdefault((str(row.get("name")), str(row.get("started_at"))), set()).add(_outside_text(title))
    return {key: found.pop() for key, found in titles.items() if len(found) == 1}


# 이름을 적는 건너뛴 검사의 수 — 많으면 나머지는 개수만 / how many skipped checks are named; the rest are counted
_NAMED_SKIPS = 5
# 이름을 적는 바뀐 폴더의 수 / how many changed folders are named
_NAMED_FOLDERS = 8


def _check_tally(state: dict) -> str:
    """검사 수 — 통과와 건너뜀을 나누고, 건너뛴 것은 이름(과 제목)을 적는다. 건너뜀은 «검토해서 문제없음» 이 아니다.
    Passed and skipped counted apart; skipped ones are named, since a skip is not a clean review."""
    checks = state["checks"] if isinstance(state.get("checks"), list) else []
    checks = [c for c in checks if isinstance(c, dict)]
    skipped = [(str(c.get("name")), str(c.get("startedAt"))) for c in checks if c.get("bucket") == "skipping"]
    line = f"통과 {sum(1 for c in checks if c.get('bucket') == 'pass')}개"
    if not skipped:
        return line
    titles = state.get("skipped_titles") or {}
    named = []
    for key in skipped[:_NAMED_SKIPS]:
        label = _outside_text(key[0]) or "이름을 적지 않음"
        named.append(f"{label} — {titles[key]}" if titles.get(key) else label)
    if len(skipped) > _NAMED_SKIPS:
        named.append(f"외 {len(skipped) - _NAMED_SKIPS}개")
    counted = f"{line} · 건너뜀 {len(skipped)}개"
    detailed = f"{counted}({' · '.join(named)})"
    # 조각마다 깨끗해도 이어 붙이면 걸릴 수 있다 — 완성된 줄로 다시 잰다 / clean fragments can still trip once joined
    return counted if count_kinds(detailed) else detailed


def _check_problems(state: dict) -> list[str]:
    checks, required = state["checks"], state["required"]
    if not isinstance(checks, list) or not checks:
        return ["검사가 하나도 안 보인다 — 아직 안 붙었거나 못 읽었다"]
    if not all(isinstance(c, dict) for c in checks):
        return ["검사 목록의 꼴을 못 읽었다"]
    if not isinstance(required, list) or not required:
        return ["main 의 required 검사 목록을 못 읽었다"]
    problems = [f"검사 «{c.get('name')}» = {c.get('bucket')}" for c in checks if c.get("bucket") not in _PASSED]
    passed = {c.get("name") for c in checks if c.get("bucket") in _PASSED}
    problems += [f"required 검사 «{name}» 가 통과 목록에 없다" for name in required if name not in passed]
    return problems


def _thread_problems(state: dict) -> list[str]:
    """열린 리뷰 스레드마다 막을 이유 하나 — 못 읽으면 막는다. True 만 닫힘이다.
    One reason per open review thread; unreadable refuses. Only True is resolved.
    """
    threads = state.get("threads")
    if not isinstance(threads, list) or not all(isinstance(t, dict) for t in threads):
        return ["리뷰 스레드를 못 읽었다 — 못 읽으면 머지하지 않는다"]
    return [f"리뷰 스레드가 열려 있다 — {t.get('author') or '?'} · {t.get('url') or '?'} "
            "(지적을 읽고 답해 resolve 한 뒤 머지한다)"
            for t in threads if t.get("resolved") is not True]


def _note_records(state: dict) -> list | None:
    """댓글·리뷰를 못 읽으면 None — 빈 목록과 구별한다 / None means unreadable, not an empty list."""
    comments, reviews = state.get("comments"), state.get("reviews")
    if not isinstance(comments, list) or not isinstance(reviews, list):
        return None
    records = []
    for item in [*comments, *reviews]:
        if not isinstance(item, dict) or not isinstance(item.get("body"), str):
            return None
        records.append(item)
    return records


def _when_key(rec: dict) -> tuple:
    when = rec.get("created_at") or rec.get("submitted_at") or ""
    ident = rec.get("id")
    return (when if isinstance(when, str) else "", ident if isinstance(ident, int) else 0)


def _visual_line(visual: str) -> str:
    """승인 기록의 «화면을 본 발화» 줄 / the record's line quoting the user who saw the screens."""
    return f"- 화면을 본 발화: «{visual.strip()}»"


def _user_approval_text(head: str, utterance: str, responded_at: str | None = None, visual: str | None = None) -> str:
    """올릴 승인 기록 — 응답 시각을 모르면 자리표시, 화면이 바뀌면 그 발화 줄까지 / the approval record to post."""
    return "\n".join([_USER_APPROVAL, f"- head: `{head}`", f"- 발화: «{utterance}»",
                      _TIME_LABEL + (responded_at or _TIME_PLACEHOLDER), *([_visual_line(visual)] if visual else [])])


def _parse_utc(value, fmt: str) -> datetime | None:
    """글자 시각을 UTC(시간대 없는 값)로 — 꼴이 다르거나 없는 날이면 None / None when the shape or date is invalid."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, fmt)
    except ValueError:
        return None


def _posted_at(value) -> datetime | None:
    """GitHub 의 created_at · submitted_at(`2026-12-03T14:05:07Z`) / GitHub's ISO-8601 posting time."""
    return _parse_utc(value, "%Y-%m-%dT%H:%M:%SZ")


def _normalized_lines(body: str) -> list[str]:
    """CRLF · CR 을 LF 로 바꾸고 앞뒤를 벗긴 줄들 — 판정과 기록이 같은 줄을 본다(Cursor #1981).
    Lines after CRLF/CR → LF and an outer strip; the gate and the record read the same lines."""
    return body.replace("\r\n", "\n").replace("\r", "\n").strip().split("\n")


def _approval_lines(body: str, head: str, utterance: str) -> list[str] | None:
    """CRLF 를 LF 로 바꾸고 strip 한 기록이 지금 head · 발화와 정확히 맞으면 그 줄들, 아니면 None.
    The normalized lines when they match this head and utterance exactly, else None.
    """
    if _MARKER in body.replace("\r\n", "\n").replace("\r", "\n"):
        return None
    lines = _normalized_lines(body)
    if not lines or lines[0] != _USER_APPROVAL:
        return None
    if f"- head: `{head}`" in lines and f"- 발화: «{utterance}»" in lines:
        return lines
    return None


def _time_problem(lines: list[str], posted_at) -> str | None:
    """«옮겨 적음 · 응답 시각» 줄이 꼭 하나 · 꼴이 맞고 · 올린 시각보다 늦지 않은가 — 아니면 그 이유.
    Exactly one well-formed transcription-time line, not later than the posting; otherwise why not.
    """
    found = [line for line in lines if line.startswith("- 옮겨 적음")]
    if len(found) != 1:
        return "«옮겨 적음 · 응답 시각» 줄이 없거나 둘 이상이다"
    match = _TIME_LINE.fullmatch(found[0])
    responded = _parse_utc(match.group(1), "%Y-%m-%dT%H:%M") if match else None
    if responded is None:
        return "응답 시각이 YYYY-MM-DDTHH:MMZ(UTC · 분) 꼴이 아니다"
    posted = _posted_at(posted_at)
    if posted is None:
        return "기록을 올린 시각을 못 읽어 응답 시각이 그보다 늦지 않은지 못 잰다"
    if responded > posted:
        return "응답 시각이 기록을 올린 시각보다 늦다"
    return None


def _candidates(state: dict, head: str, text: str) -> list[tuple[dict, list[str], object]]:
    """head · 발화가 맞는 기록과 그 줄 · 올린 시각. 리뷰는 state 가 APPROVED · COMMENTED 일 때만.
    Records matching head and utterance, with their lines and posting time.
    """
    out = []
    # 댓글과 리뷰는 어느 목록에 있었는지로 가른다 — 항목 안의 필드로 추정하지 않는다
    # Comments and reviews are told apart by which list they came from, not by a field.
    for rec in state["comments"]:
        lines = _approval_lines(rec["body"], head, text)
        if lines is not None:
            out.append((rec, lines, rec.get("created_at")))
    for rec in state["reviews"]:
        lines = _approval_lines(rec["body"], head, text) if rec.get("state") in _COUNTED_REVIEW_STATES else None
        if lines is not None:
            out.append((rec, lines, rec.get("submitted_at")))
    return out


def matching_approval(state: dict, approval: str) -> dict | None:
    """사용자 승인 기록 중 가장 이른 것 — head · 발화 · 응답 시각이 모두 맞아야 한다.
    Earliest record whose head, utterance and transcription time all hold.
    """
    text = approval.strip()
    head = state.get("head") if isinstance(state.get("head"), str) else ""
    if _note_records(state) is None or len(head) != 40 or not text:
        return None
    found = [rec for rec, lines, posted in _candidates(state, head, text) if _time_problem(lines, posted) is None]
    return min(found, key=_when_key) if found else None


def _approval_refusal(state: dict, approval: str, responded_at: str | None = None, visual: str | None = None) -> str | None:
    """사용자 승인이 PR 에 없으면 막을 이유 / why the PR has no usable user approval."""
    if _note_records(state) is None:
        return "PR 댓글·리뷰를 못 읽었다 — 못 읽으면 머지하지 않는다"
    if matching_approval(state, approval) is not None:
        return None
    text = approval.strip()
    if any(mark in text for mark in "\r\n"):
        # 여러 줄 발화로 만든 양식은 이 관문을 통과할 수 없다 — 양식을 내밀지 않는다(원장 #1963 N05 P2-52)
        # A record built from a multi-line utterance can never pass; offer none.
        return "PR 에 쓸 수 있는 사용자 승인이 없다 — 발화에 줄바꿈이 있어 승인 기록을 만들 수 없다 · 사용자에게 한 줄 발화로 다시 받는다"
    head = state.get("head") if isinstance(state.get("head"), str) else ""
    shown = head if len(head) == 40 else (head[:12] or "?")
    record = _user_approval_text(shown, text, responded_at, visual)
    issues = ([_time_problem(lines, posted) for _rec, lines, posted in _candidates(state, head, text)]
              if len(head) == 40 and text else [])
    if issues:
        return (f"PR 의 사용자 승인 기록을 쓸 수 없다 — {issues[0]}. 같은 head · 발화로 고친 기록을 올린다"
                "(응답 시각은 사용자가 답한 시각이다).\n" + record)
    return (
        "PR 에 사용자 승인이 없다 — 사용자가 이 head 에 대해 그 발화를 한 뒤에만 "
        "`gh pr comment <PR> --body-file <파일>` 로 올린다. 응답 시각은 사용자가 답한 시각(UTC · 분)이다. "
        "승인 뒤에 head 가 바뀌었으면 사용자에게 다시 받는다.\n"
        + record
    )


# 위임 범위 · 사용자 몫 · 마지막 외부 판정(원장 #1963 N04 P1-12 · P1-14 · P2-22 · P2-26 · P2-29) — 승인 기록이 위임이면
# (`- 위임:` 줄) 그 원장의 실재 항목 id 를 `- 원장 항목:` 줄로 적어야 하고, PR 의 사용자 확인 항목이 원장 «사용자 몫» 에 먼저
# 올라 있어야 한다. 이 관문은 기록의 «꼴» 을 잴 뿐 누가 썼는지는 모른다(에이전트가 사용자 계정으로 일한다 — 알려진 한계).
# Delegated merges name existing ledger item ids and carry the PR's human checks into the ledger share first.
_DELEGATION_PREFIX = "- 위임:"
_LEDGER_REF = re.compile(r"원장 #(\d+)")
_TITLE_LEDGER = re.compile(r"(?:\[WBS\]|원장) #(\d+)")
_ITEMS_PREFIX = "- 원장 항목:"
_FINDING_ID = re.compile(r"P\d-\d+")
_QUESTION_ID = re.compile(r"«정할 것» (\d+)")
_AGENT_ADDED = "(에이전트 추가)"
_HEADING = re.compile(r"^#{1,2}\s")
_CHECKS_HEADER = re.compile(r"^##+\s*(?:🔍\s*)?(?:사용자 검증 필요|사람이 (?:눈으로 )?확인할 것)\s*$")
_SHARE_HEADER = re.compile(r"^##\s*사용자 몫\s*$")
# CommonMark 목록 표지 — 글머리 `-` · `*` · `+`(체크 상자 포함) · 번호 `1.` · `1)` / CommonMark list markers
_CHECK_ITEM = re.compile(r"^(?:[-*+]\s*\[[ xX]\]\s*|\d+[.)]\s+|[-*+]\s+)(?P<text>\S.*)$")
# 질문에 그대로 옮길 절 — 제목은 사람이 쓰는 대로 넓게 받는다. 원장 대조는 `_CHECKS_HEADER` 만 쓴다
# Sections quoted into the question; headings are matched loosely. The ledger check keeps using `_CHECKS_HEADER`.
_ASK_CHECKS = re.compile(r"^##+\s.*(?:사람|사용자).*(?:확인|검증)")
_ASK_SCORE = re.compile(r"^##+\s.*점수")
_ASK_LIMITS = re.compile(r"^##+\s.*(?:한계|대가|남긴 것)")
# 점수를 정하는 코드 / the code that decides scores
_SCORING_PATHS = ("src/analyzer/", "src/scorer/", "src/constants.py")
# SCAManager 가 단 분석 댓글(언어와 무관한 꼴) — 제목 줄과 총점 줄. 경고 인용문이 앞설 수 있다 / SCAManager's own analysis comment, in any language
_SELF_REVIEW = re.compile(r"^## \S+ SCAManager ", re.M)
_SELF_SCORE = re.compile(r"^\*\*[^*\n]+: (\d{1,3})/100\*\*", re.M)
# 조건을 단 승인과 그 이행 줄 / a conditional approval, and the line that records its outcome
_CONDITION = re.compile(r"[하되나이오으]면(?! *(?:됩|된|돼))|[한된난] (?:뒤|다음)")
_OUTCOME_LINE = re.compile(r"^- 이행: \S", re.M)
# 외부 판정 — CI 가드(check_claim_review_trace.py)와 같은 꼴: session 이 Grok sessionId 나 워크플로 run id 인 항목만 센다
# External verdicts, same shapes as the CI guard: only entries whose session is a Grok id or a workflow run id count.
_REVIEW_HEADER = re.compile(r"^##+\s*Grok claim-review\s*$")
_SESSION_LINE = re.compile(r"^[-*|\s]*session\s*[:|]")
_GROK_SESSION = re.compile(r"^[-*|\s]*session\s*[:|]\s*[`'\"]?[0-9a-f]{8}-[0-9a-f]{4}")
# 검토 run id — Grok 세션(uuid) · 고정 검토 워크플로(wf_…) / review run ids
_RUN_ID = re.compile(r"\b(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|wf_[a-z0-9]{6,}(?:-[a-z0-9]+)*)\b")
# 위임의 범위 줄 — 채우지 않은 본보기(`<물을 때> → <실제>`)는 아니다 / a delegated scope line; the unfilled template is not one
_SCOPE_LINE = re.compile(r"^- 범위: (?!<물을 때>)\S.* → (?!<실제>)\S", re.M)
_WORKFLOW_SESSION = re.compile(r"^[-*|\s]*session\s*[:|]\s*[`'\"]?wf_[a-z0-9-]{6,}")
_DECISIONS_HEADER = re.compile(r"^##\s*정할 것")
_VERDICT_LINE = re.compile(r"^[-*|\s]*verdict\s*[:|]\s*(SURVIVES|WEAKENED|BROKEN|CONFIRMED|REFUTED|HOLDS)\b")
# 사용자 수락 — 승인 기록처럼 발화와 응답 시각을 옮겨 적는다 / the user's acceptance, transcribed with its time
_BROKEN_ACCEPTED = re.compile(r"- BROKEN 수락: «[^»\n]+» · 옮겨 적음 · 응답 시각: \d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z")


_HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_FENCE = re.compile(r"^\s*(```|~~~)")
# 인라인 코드 — 그 안의 `<!--` · `-->` 는 글이다(GitHub 렌더링 · 자기 PR 본문에서 실측) / inline code text, never a comment
# CommonMark 코드 구간 — 길이 n 의 백틱은 같은 길이 n 의 백틱으로만 닫힌다 / a run of n backticks closes only with n
_INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`)[^\n]*?(?<!`)\1(?!`)")


def _without_comments(text: str) -> str:
    """HTML 주석을 걷는다 — 인라인 코드 안의 표지는 주석으로 세지 않는다(같은 길이로 가린 사본에서 자리를 찾는다).
    Strip HTML comments; markers inside inline code spans are text (found on a same-length masked copy)."""
    masked = _INLINE_CODE.sub(lambda m: "\0" * len(m.group()), text)
    spans = [m.span() for m in _HTML_COMMENT.finditer(masked)]
    for start, end in reversed(spans):
        text = text[:start] + text[end:]
    return text


def _visible_lines(text: str) -> list[str]:
    """렌더되는 줄만 — HTML 주석 · 코드 울타리 안은 뺀다(템플릿 주석 속 머리가 진짜 절을 가리지 않게 · Cursor #1985).
    Only rendered lines: HTML comments and fenced code blocks are dropped."""
    lines, _open = _walk_fences(_without_comments(text.replace("\r\n", "\n").replace("\r", "\n")))
    return lines


def _walk_fences(text: str) -> tuple[list[str], str | None]:
    """울타리 밖의 줄과, 끝까지 닫히지 않은 울타리 기호 — 울타리는 같은 기호로만 닫힌다(CommonMark · ``` 는 ~~~ 로 안 닫힌다).
    Lines outside fences, and the marker of a fence left open; a fence closes only with its own marker."""
    lines, opened = [], None
    for line in text.split("\n"):
        fence = _FENCE.match(line)
        if fence and opened is None:
            opened = fence.group(1)
            continue
        if fence and fence.group(1) == opened:
            opened = None
            continue
        if opened is None:
            lines.append(line)
    return lines, opened


def _unclosed_markup(text: str) -> str | None:
    """닫히지 않은 HTML 주석 · 코드 울타리 — 그 뒤를 통째로 숨겨 판정 절을 못 읽는다(Grok c0a9bef4) / an unclosed block hides the rest."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if re.search(r"<!--(?![\s\S]*?-->)", _INLINE_CODE.sub(lambda m: "\0" * len(m.group()), text)):
        return "HTML 주석(`<!--`)"
    _lines, opened = _walk_fences(_without_comments(text))
    return f"코드 울타리({opened})" if opened else None


def _section_lines(text: str, header: re.Pattern) -> list[str] | None:
    """`header` 줄 뒤부터 다음 `#`/`##` 머리 앞까지의 줄 — 같은 머리가 여럿이면 모두 잇는다 · 머리가 없으면 None.
    Lines under every `header` up to the next level-1/2 heading; None when the header is absent."""
    lines = _visible_lines(text)
    found = None
    for i, line in enumerate(lines):
        if header.match(line.strip()):
            found = (found or []) + list(itertools.takewhile(lambda nxt: not _HEADING.match(nxt), lines[i + 1:]))
    return found


def _squash(text: str) -> str:
    return " ".join(text.split())


def _check_items(body: str) -> list[str]:
    """PR 본문의 사용자 확인 절 항목(체크 여부와 상관없이) — 절이 없으면 빈 목록 / the human-check items, checked or not."""
    items = []
    for line in _section_lines(body, _CHECKS_HEADER) or []:
        match = _CHECK_ITEM.match(line.strip())
        if match:
            items.append(_squash(match.group("text")))
    return items


def _scope_problems(items: list[str] | None, ledger: str) -> list[str]:
    """위임 범위 — 적은 항목 id 마다 원장에 있고, 에이전트가 덧붙인 줄이 아니며, «정할 것» 은 결정이 났다.
    Each named id exists in the ledger, is not agent-added, and a «정할 것» question is decided."""
    if not items:
        return ["위임 승인 기록에 «- 원장 항목: P1-12 · «정할 것» 17» 꼴 줄이 없다 — 위임 범위는 원장 항목 id 로 적는다"]
    lines = ledger.replace("\r\n", "\n").split("\n")
    decisions = _section_lines(ledger, _DECISIONS_HEADER) or []
    problems = []
    for item in items:
        if _FINDING_ID.fullmatch(item):
            hits = [line for line in lines if f"**{item}**" in line]  # 굵은 표지까지 — P1-1 은 P1-12 가 아니다
        elif question := _QUESTION_ID.fullmatch(item):
            # «정할 것» 절 안의 번호 줄만 — 다른 절의 같은 번호는 그 질문이 아니다 / only numbered lines of that section
            hits = [line for line in decisions if re.match(rf"{question.group(1)}\.\s+\*\*", line)]
            if hits and not all("✅ 결정" in line for line in hits):
                problems.append(f"원장 항목 «{item}» 은 아직 결정되지 않았다 — 사용자가 정한 뒤에만 위임 범위다")
                continue
        else:
            problems.append(f"원장 항목 «{item}» 은 항목 id(P1-12 · «정할 것» 17)가 아니다 — 묶음 머리 · 산문은 범위가 아니다")
            continue
        if not hits:
            problems.append(f"원장 항목 «{item}» 이 원장에 없다")
        elif any(_AGENT_ADDED in line for line in hits):
            problems.append(f"원장 항목 «{item}» 은 «{_AGENT_ADDED}» 줄이다 — 사용자가 정하기 전에는 위임 범위가 아니다")
    return problems


def _share_problems(number, body: str, ledger: str) -> list[str]:
    """PR 의 사용자 확인 항목이 원장 «사용자 몫» 의 `#PR` 줄에 원문으로 있는가 — 없으면 붙일 줄을 찍는다(게시하지 않는다).
    The PR's human checks must already sit verbatim on a `#PR` line of the ledger share; otherwise print the line."""
    items = _check_items(body)
    if not items:
        return ["위임 머지 PR 본문에 «사람이 눈으로 확인할 것» 항목 1~3개가 없다(CLAUDE.md 협업 규칙) — 넣은 뒤 원장에 옮긴다"]
    missing = _uncarried(number, items, ledger)
    if missing is None:
        return ["원장에 «## 사용자 몫» 절이 없다 — 못 찾으면 머지하지 않는다"]
    if not missing:
        return []
    line = f"- (#{number} · 위임 머지) " + " · ".join(items)
    return [f"원장 «사용자 몫» 에 이 PR 의 사용자 확인 항목 {len(missing)}개가 없다 — 머지 전에 이 줄을 원장에 올린다"
            f"(우회 꼴 · 비밀은 «상세는 작성자 메모» 로 바꿔 적는다):\n{line}"]


def _uncarried(number, items: list[str], ledger: str) -> list[str] | None:
    """원장 «사용자 몫» 의 `#PR` 줄에 없는 항목 — 절이 없으면 None / items missing from the share, None without one."""
    share = _section_lines(ledger, _SHARE_HEADER)
    if share is None:
        return None
    token = re.compile(rf"#{number}(?!\d)")
    carried = [_squash(line) for line in share if token.search(line)]
    # 항목은 ` · ` 로 나뉜 한 조각이어야 한다 — 더 긴 글의 일부로 맞는 것은 옮긴 것이 아니다. 앞 경계는 줄 머리 · ` · ` ·
    # `(#PR …)` 표지의 닫는 괄호뿐이다(글 속 `) ` 뒤는 조각이 아니다 · Grok c0a9bef4)
    # each item must be a whole ` · `-separated piece; a piece starts only at the line head, ` · ` or the `(#PR …) ` label
    start = rf"(?:^|\(#{number}(?!\d)[^)]*\) | · )"
    return [item for item in items
            if not any(re.search(start + re.escape(item) + r"(?: · |$)", line) for line in carried)]


def _title_ledger(run, state: dict) -> tuple[int | None, str | None]:
    """(PR 제목의 원장 번호, 그 본문) — 한 번만 읽는다 / the ledger named in the title and its body, read once."""
    named = _TITLE_LEDGER.search(state.get("title") or "")
    if named and "title_ledger" not in state:
        state["title_ledger"] = _ledger_body(run, int(named.group(1)))
    return (int(named.group(1)), state["title_ledger"]) if named else (None, None)


def _direct_merge_notes(run, state: dict, record: dict | None) -> list[str]:
    """직접 승인한 머지 — 원장에 옮기지 않은 사용자 확인 항목을 알린다(막지 않는다 · 원장 #2027 O05 P2-14).
    For a directly approved merge, name the human checks the ledger does not carry; never refuses."""
    if _delegation(record)[0]:
        return []
    kind = "직접 승인" if record else "승인 전"
    keep = "승인하며 확인받은 것을 빼고 옮긴다" if record else "직접 승인이면 확인받은 것을 빼고, 위임이면 모두 옮긴다"
    items = _check_items(state.get("body") or "")
    if not items:
        return [f"⚠️ {kind} — PR 본문에서 사용자 확인 항목을 못 찾았다(«사람이 눈으로 확인할 것» 절) — 원장에 옮길 것이 있는지 직접 본다"]
    number = state.get("number")
    named, ledger = _title_ledger(run, state)
    missing = None if ledger is None else _uncarried(number, items, ledger)
    if missing is None:
        reason = f"원장 #{named} 의 «사용자 몫» 을 못 읽어" if named else "PR 제목에 원장 번호가 없어"
        head = f"⚠️ {kind} — {reason} 사용자 확인 항목을 대조하지 못했다. {keep}"
    elif missing:
        head = (f"⚠️ {kind} — 원장 #{named} «사용자 몫» 에 없는 사용자 확인 항목 {len(missing)}개. "
                f"{keep}(우회 꼴 · 비밀은 «상세는 작성자 메모»)")
    else:
        return []
    return [f"{head}:\n- (#{number}) " + " · ".join(items if missing is None else missing)]


def _last_external_verdict(body: str) -> str | None:
    """마지막 외부 판정만 / the verdict alone."""
    return _last_external(body)[0]


def _last_external(body: str) -> tuple[str | None, str]:
    """`## Grok claim-review` 절의 마지막 외부 판정 — Grok 판정이 있으면 Grok 판정의 마지막, 없을 때만 워크플로 판정의
    마지막(고정 검토 워크플로가 생기기 전에는 워크플로 판정이 Grok 의 BROKEN 을 지우지 못한다 · Grok c0a9bef4). 다른 자리 ·
    외부 id 없는 항목은 세지 않는다.
    The last Grok verdict of the claim-review section, else the last workflow verdict; other entries never count."""
    last: dict[str, str | None] = {"grok": None, "workflow": None}
    kind = None
    for line in _section_lines(body, _REVIEW_HEADER) or []:
        text = line.strip()
        if _SESSION_LINE.match(text):
            kind = ("grok" if _GROK_SESSION.match(text) else "workflow" if _WORKFLOW_SESSION.match(text) else None)
            continue
        verdict = _VERDICT_LINE.match(text)
        if verdict and kind:
            last[kind] = verdict.group(1)
        if verdict:
            kind = None  # 판정 하나에 session 하나 — 이어 붙인 verdict 는 출처를 물려받지 않는다(Cursor #1985)
    return (last["grok"], "Grok") if last["grok"] else (last["workflow"], "고정 검토 워크플로")


def _delegation(record: dict | None) -> tuple[bool, int | None, list[str] | None]:
    """(위임인가, 원장 번호, 원장 항목 id) — 승인 기록의 `- 위임:` · `- 원장 항목:` 줄에서.
    (delegated?, ledger number, item ids) from the approval record."""
    lines = _normalized_lines((record or {}).get("body") or "")
    delegation = next((line for line in lines if line.startswith(_DELEGATION_PREFIX)), None)
    if delegation is None:
        return False, None, None
    ledger = _LEDGER_REF.search(delegation)
    named = next((line for line in lines if line.startswith(_ITEMS_PREFIX)), None)
    items = None if named is None else [part.strip() for part in re.split(r"[·,]", named[len(_ITEMS_PREFIX):])
                                        if part.strip()]
    return True, int(ledger.group(1)) if ledger else None, items


def _ledger_problems(state: dict, record: dict | None) -> list[str]:
    delegated, ledger_no, items = _delegation(record)
    if not delegated:
        return []
    if ledger_no is None:
        return ["위임 승인 기록의 «- 위임:» 줄에 원장 #N 이 없다 — 위임 범위는 원장 하나의 항목이다"]
    ledger = state.get("ledger")
    if not isinstance(ledger, str):
        return [f"원장 #{ledger_no} 본문을 못 읽었다 — 위임 머지는 원장을 읽은 뒤에만 한다"]
    named = f"{state.get('title') or ''}\n{state.get('body') or ''}"
    # 승인 기록에 적은 항목은 PR 에도 적혀 있어야 한다 — 범위를 승인 기록만 말하면 무관한 PR 도 그 이름을 빌린다(Grok c0a9bef4)
    # every listed item must also be named on the PR itself
    unnamed = [f"원장 항목 «{item}» 이 PR 제목 · 본문에 없다 — 이 PR 이 그 항목을 고친다고 PR 에 적는다"
               for item in items or [] if not re.search(rf"(?<![\w-]){re.escape(item)}(?![\w-])", named)]
    return (_scope_problems(items, ledger) + unnamed
            + _share_problems(state.get("number"), state.get("body") or "", ledger))


def _read_ledger(run, record: dict | None) -> str | None:
    """위임 승인일 때만 그 원장 본문을 읽는다 — 못 읽으면 None(판정이 막는다) · 위임이 아니면 읽지 않는다.
    Read the ledger body only for a delegated approval; None when unreadable or not needed."""
    delegated, ledger_no, _items = _delegation(record)
    if not delegated or ledger_no is None:
        return None
    return _ledger_body(run, ledger_no)


def _ledger_body(run, ledger_no: int) -> str | None:
    """원장 본문 — 못 읽으면 None / the ledger body, None when unreadable."""
    try:
        body = _json(run, ["gh", "issue", "view", str(ledger_no), "--json", "body"]).get("body")
    except _UNREADABLE:
        return None
    return body if isinstance(body, str) else None


def _broken_problem(state: dict, record: dict | None) -> str | None:
    if _last_external_verdict(state.get("body") or "") != "BROKEN":
        return None
    if any(_BROKEN_ACCEPTED.fullmatch(line) for line in _normalized_lines((record or {}).get("body") or "")):
        return None
    return ("마지막 외부 판정(## Grok claim-review 에서 session id 가 있는 마지막 항목)이 BROKEN 이다 — 고친 뒤 다시 판정받거나, "
            "사용자의 수락을 승인 기록에 «- BROKEN 수락: «발화» · 옮겨 적음 · 응답 시각: …» 으로 남긴다(작성자의 반박은 세지 않는다)")


def _visual_problem(state: dict, approval: str, visual: str | None, recorded: bool) -> str | None:
    """시각 변경인데 화면을 본 발화가 없거나 승인 기록에 없으면 그 이유(#2053 «정할 것» 19) — 시각 변경이 아니면 None.
    A visual change needs the user's utterance about the screens, quoted on an approval record as well."""
    files_seen = type(state["changed_files"]) is int and state["changed_files"] == len(state["files"])
    if files_seen and not any(path.startswith(_VISUAL_PREFIXES) for path in state["files"]):
        return None
    if not (visual or "").strip():
        why = "바꾼 파일 목록을 다 못 읽었다" if not files_seen else "templates/ · static/ · i18n/ 을 바꿨다"
        return f"시각 변경 PR 이다({why}) — 사용자가 화면을 본 발화(--visual) 없이는 머지하지 않는다"
    line = _visual_line(visual)
    # 기록 자체가 없으면 그 까닭이 이미 나갔다 / a missing record is already reported
    if not recorded or any(line in lines and _time_problem(lines, posted) is None
                           for _rec, lines, posted in _candidates(state, state["head"], approval.strip())):
        return None
    return f"승인 기록에 화면을 본 발화가 없다 — 사용자가 한 말 그대로 이 줄을 넣어 기록을 다시 올린다:\n{line}"


def decide(state: dict, *, head: str, approval: str, visual: str | None, tested_tree: str | None,
           responded_at: str | None = None) -> list[str]:
    """막을 이유 목록 — 비면 머지해도 된다 / reasons to refuse; empty means the merge may go ahead."""
    problems = []
    if not approval.strip():
        problems.append("승인 발화(--approval)가 비었다")
    if any(mark in (text or "") for text in (approval, visual) for mark in "\r\n"):
        problems.append("발화(--approval · --visual)에 줄바꿈이 있다 — 기록 댓글은 줄 단위라 줄을 위조할 수 있다 · 한 줄로 받는다")
    if responded_at is not None and not (_TIME_VALUE.fullmatch(responded_at)
                                         and _parse_utc(responded_at, "%Y-%m-%dT%H:%MZ")):
        problems.append("--responded-at 은 사용자가 답한 시각 YYYY-MM-DDTHH:MMZ(UTC · 분)다")
        responded_at = None
    # fullmatch — `$` 는 끝 줄바꿈 앞에서도 맞는다(Grok da1b75aa) / `$` also matches before a trailing newline
    if not _HEX.fullmatch(head):
        problems.append("--head 는 7~40자리 16진수다")
    if state["state"] != "OPEN" or state["draft"] is not False:
        problems.append(f"PR 이 열린 비초안이 아니다(state={state['state']}, draft={state['draft']})")
    if state["base"] != _BASE:
        problems.append(f"base 가 {_BASE} 가 아니다({state['base']})")
    if not state["head"] or not state["head"].startswith(head):
        problems.append(f"지금 head {state['head'][:12] or '?'} ≠ 승인한 head {head[:12]} — 승인 뒤 바뀌었다, 다시 받는다")
    refusal = _approval_refusal(state, approval, responded_at, visual)
    if refusal:
        problems.append(refusal)
    record = None if refusal else matching_approval(state, approval)
    unclosed = _unclosed_markup(state.get("body") or "")
    if unclosed:
        problems.append(f"PR 본문에 닫히지 않은 {unclosed} 이 있다 — 그 뒤를 숨겨 판정 · 확인 절을 못 읽는다 · 닫은 뒤 다시 돌린다")
    problems += _ledger_problems(state, record)
    broken = _broken_problem(state, record)
    if broken:
        problems.append(broken)
    problems += _check_problems(state)
    problems += _thread_problems(state)
    unseen = _visual_problem(state, approval, visual, recorded=not refusal)
    if unseen:
        problems.append(unseen)
    expected = tested_tree or state["head_tree"]
    if not _TREE.fullmatch(expected or ""):
        problems.append("시험한 트리를 모른다 — head 트리를 못 읽었거나 --tested-tree 가 40자리 16진수가 아니다")
    elif state["merged_tree"] != expected:
        problems.append(f"main 과 합친 트리 {state['merged_tree'][:8] or '(충돌)'} ≠ 시험한 트리 {expected[:8]}"
                        " — rebase 하고 다시 시험하거나 합친 트리를 돌린 뒤 --tested-tree")
    return problems


def _verdict_label(state: dict) -> str:
    """마지막 외부 판정과 그 출처 — 없으면 없다고 적는다(막지 않는다 · 원장 #1999 M03).
    The last external verdict and its source, or that there is none; a fact for the reader, not a refusal."""
    verdict, source = _last_external(state.get("body") or "")
    return f"외부 판정: {verdict}({source})" if verdict else "외부 판정: 없음 — 이 관문이 PR 본문에서 읽은 판정이 없다"


def _change_label(state: dict) -> str:
    """제목 옆에 바뀐 파일을 폴더 두 마디까지로 묶어 적는다 — 뒤에 더한 커밋이 제목을 벗어났는지 사람이 본다.
    원문과 다르게 적었거나 파일 목록을 일부만 읽었으면 그렇다고 적는다.
    The title beside the changed files by folder; says so when text was altered or the file list is partial."""
    folders: dict[str, int] = {}
    files = state.get("files") or []
    for path in files:
        parts = str(path).split("/")
        name = "/".join(parts[:2]) if len(parts) > 2 else parts[0]
        folders[name] = folders.get(name, 0) + 1
    ranked = sorted(folders.items(), key=lambda kv: (-kv[1], kv[0]))
    named = " · ".join(f"{_outside_text(name) or '?'} {count}" for name, count in ranked[:_NAMED_FOLDERS])
    more = f" · 외 {len(ranked) - _NAMED_FOLDERS}곳" if len(ranked) > _NAMED_FOLDERS else ""
    title = str(state.get("title") or "")
    # 기호를 걷기 전의 글로 잰다 — 걷고 나면 걸릴 꼴이 안 걸린다 / scan the raw title, before symbols are dropped
    shown = "" if count_kinds(title) else _outside_text(title, 120)
    altered = shown != title.strip() or any(_outside_text(name) != name for name, _ in ranked[:_NAMED_FOLDERS])
    note = "(기호를 빼거나 잘라 적어 원문 그대로가 아니다)" if altered else ""
    # gh 는 파일 목록을 100개까지만 준다 / gh lists at most 100 files
    read = f" 중 목록으로 읽은 {len(files)}개" if len(files) != state.get("changed_files") else ""
    head = f"제목 ↔ 바뀐 파일: «{shown or '적지 않음'}»"
    line = f"{head} ↔ {state.get('changed_files')}개{read} — {named}{more}{note}"
    return f"제목 ↔ 바뀐 파일: {state.get('changed_files')}개" if count_kinds(line) else line


def _gate_tree(run) -> tuple[str, bool]:
    """(이 관문이 돈 트리, 주 체크아웃인가) — 고치는 PR 의 워크트리에서 돌리면 새 관문이 자기 머지를 판정한다.
    Which tree this gate ran from, and whether that is the main checkout."""
    here = str(Path(__file__).resolve().parent)
    try:
        lines = run(["git", "-C", here, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir",
                     "HEAD"]).split("\n")
        own, common, commit = (line.strip() for line in lines[:3])
    except _SEND_ERRORS:
        return "관문: 어느 트리의 판인지 못 읽음", False
    if own == common:
        return f"관문: 주 체크아웃 `{commit[:12]}`", True
    return f"관문: 다른 워크트리 `{commit[:12]}` — 주 체크아웃의 판이 아니다", False


def _evidence_label(evidence: dict) -> str:
    """근거로 URL 을 적고, 없으면 id / cite the comment URL, or its id when the URL is missing."""
    url = evidence.get("html_url")
    if isinstance(url, str) and url.strip():
        return url.strip()
    return str(evidence.get("id"))


def _responded_label(evidence: dict) -> str | None:
    """근거 기록의 «옮겨 적음 · 응답 시각» 값 / the transcription time on the cited record."""
    body = evidence.get("body")
    for line in _normalized_lines(body if isinstance(body, str) else ""):
        match = _TIME_LINE.fullmatch(line)
        if match:
            return match.group(1) + "Z"
    return None


# 화면 확인을 받지 않은 머지가 잰 것 — 세 접두 밖의 시각 변경(README · 스크린샷 등)은 재지 않았다(원장 #1963 N05 P2-49)
# What a merge without --visual measured: only the three prefixes.
_SCREEN_FILES_UNCHANGED = (
    f"- 화면 확인: 화면 파일({' · '.join(p.rstrip('/') for p in _VISUAL_PREFIXES)}) 변경 없음 — 그 밖의 시각 변경은 재지 않았다"
)


def merged_status(merge_commit: str, merged_tree: str, expected_tree: str) -> str:
    """머지 커밋을 확인한 뒤의 상태 줄 / the status line once the merge commit is confirmed."""
    if merged_tree == expected_tree:
        return f"{_STATUS_PREFIX}머지됨 `{merge_commit}` · 머지 커밋 트리 = 시험한 트리"
    return (f"{_STATUS_PREFIX}머지됨 `{merge_commit}` — 🔴 머지 커밋 트리 {merged_tree[:8]} ≠ 시험한 트리 "
            f"{expected_tree[:8]} · main 을 다시 시험한다")


def comment_body(state: dict, *, approval: str, visual: str | None, evidence=None, status: str = _PENDING) -> str:
    """승인 기록 댓글 — GitHub 에서 승인 주체 · 범위를 되짚을 수 있게 / an approval record on the PR."""
    lines = [
        f"{_MARKER} (`scripts/merge_approved.py`)",
        "",
        status,
        f"- 승인: «{approval.strip()}»",
    ]
    if evidence is not None:
        lines.append(f"- 근거 댓글: {_evidence_label(evidence)}")
        responded = _responded_label(evidence)
        if responded:
            lines.append(f"- 응답 시각: {responded}")
    lines += [
        f"- head: `{state['head']}` — 승인한 head 로만 머지한다(`--match-head-commit`)",
        f"- 화면 확인: «{visual.strip()}»" if (visual or "").strip() else _SCREEN_FILES_UNCHANGED,
        f"- 검사: {_check_tally(state)} · required {len(state['required'])}개 포함",
        (f"- 리뷰 스레드: {len(state['threads'])}개 모두 resolved(기록 직전에 다시 읽음)" if state["threads"]
         else "- 리뷰 스레드: 없음 — 외부 리뷰가 스레드를 달지 않았거나 돌지 않았다"),
        f"- 트리: `{state['merged_tree'][:8]}` = 시험한 트리",
        f"- {_verdict_label(state)}",
        f"- {_change_label(state)}",
    ]
    if state.get("gate"):
        lines.append(f"- {state['gate']}")
    return "\n".join(lines) + "\n"


def _shown(text: str, limit: int = 200) -> str:
    """본문 한 토막 — 한 줄로 잇고 자른다. 게시 검사에 걸리는 글이면 가린다 / one line of body text, withheld if unsafe."""
    line = _squash(text)
    return "(비밀값 · 개인정보 꼴이라 적지 않음)" if count_kinds(line) else line[:limit] + ("…" if len(line) > limit else "")


def _self_review_line(state: dict) -> str:
    """가장 늦은 SCAManager 분석 댓글의 점수와 주소 / the score and URL of the latest SCAManager comment."""
    found = [(rec, score) for rec in state.get("comments") or []
             if _SELF_REVIEW.search(rec.get("body") or "") and (score := _SELF_SCORE.search(rec["body"]))]
    if not found:
        return "SCAManager 자기 리뷰: 없음 — 없다고 질문에 적는다"
    rec, score = max(found, key=lambda pair: pair[0].get("created_at") or "")
    # 제목 앞의 인용문은 점수를 읽는 법이다(«일부만 분석» · «신뢰할 수 없다») / quotes above the title qualify the score
    above = rec["body"][:_SELF_REVIEW.search(rec["body"]).start()].splitlines()
    warned = "".join(f" · {_shown(line.lstrip('> '))}" for line in above if line.startswith(">"))
    return (f"SCAManager 자기 리뷰: {score.group(1)}점{warned}(올린 계정 {rec.get('author') or '?'}) — "
            f"처리하지 않은 지적을 읽고 질문에 적는다: {rec.get('html_url')}")


def _quoted_section(body: str, header: re.Pattern) -> list[str]:
    """`header` 절을 제목까지 그대로 — 항목을 고르거나 세지 않는다. 도입 문장 · 안쪽 목록도 뜻의 일부다.
    The section verbatim, heading included: picking or counting items is what loses meaning."""
    out, inside = [], False
    for line in _visible_lines(body):
        if header.match(line.strip()):
            inside = True
        elif _HEADING.match(line) or line.startswith("🤖 Generated with"):
            inside = False  # 서명 뒤는 봇이 붙인 글이다 / past the signature is bot text
        if inside and line.strip():
            out.append(f"  {line[:len(line) - len(line.lstrip())]}{_shown(line, 400)}")
    return out


def _body_facts(state: dict) -> list[str]:
    """본문에서 질문에 옮길 절 — 확인 항목 · 점수 영향 · 한계 / the body sections the question must carry over."""
    body = state.get("body") or ""
    checks, score, limits = (_quoted_section(body, header) for header in (_ASK_CHECKS, _ASK_SCORE, _ASK_LIMITS))
    lines = ["확인 항목(본문 그대로):", *checks] if checks else ["확인 항목: 못 찾았다"]
    if score:
        lines += ["점수에 주는 영향(본문 그대로):", *score]
    elif any(str(path).startswith(_SCORING_PATHS) for path in state.get("files") or []):
        lines.append("⚠️ 점수를 움직일 수 있는 파일인데 본문에 «## 점수에 주는 영향» 이 없다 — 방향과 «쟀다 / 안 쟀다» 를 적는다")
    return lines + (["한계(본문 그대로) — 받아들일 대가로 질문에 싣는다:", *limits] if limits else ["알려진 한계: 본문에 절이 없다"])


def _main_ci_line(run) -> str:
    """main 끝 커밋의 CI — 초록이 아니면 ⚠️ 를 붙인다(막지 않는다) / main's tip CI; anything but green is flagged."""
    try:
        runs = _json(run, ["gh", "run", "list", "--branch", _BASE, "--workflow=ci.yml", "--limit", "1", "--json",
                           "status,conclusion,headSha"])
        tip = run(["git", "rev-parse", f"origin/{_BASE}"]).strip()
        if not isinstance(runs, list):
            raise ValueError("실행 목록이 배열이 아니다")
        latest = runs[0] if runs else {}
        if not runs or latest["headSha"] != tip:
            return "⚠️ main 의 CI: 끝 커밋의 실행이 아직 없다"
        if latest["status"] != "completed":
            return "⚠️ main 의 CI: 도는 중"
        return "main 의 CI: 초록" if latest["conclusion"] == "success" else f"⚠️ main 의 CI: {latest['conclusion']}"
    except (*_UNREADABLE, *_SEND_ERRORS):
        return "⚠️ main 의 CI: 못 읽었다"


def _condition_notes(state: dict, approval: str, recorded: bool) -> list[str]:
    """조건을 달아 받은 승인 — 맞는 기록 어디에도 이행 줄이 없으면 알리고(다시 올린 기록도 본다), 있으면 관문이 잰 것과
    나란히 보인다: 글자만 보고는 결과인지 계획인지 모른다.
    A conditional approval needs its outcome on some matching record; when present it is shown next to what was measured,
    because the text alone does not tell an outcome from a plan."""
    if not recorded or not _CONDITION.search(approval):
        return []
    matching = [rec["body"] for rec, _lines, _posted in _candidates(state, state["head"], approval.strip())]
    told = [_shown(line.removeprefix("- 이행: ")) for body in matching for line in _visible_lines(body)
            if _OUTCOME_LINE.match(line)]
    if told:
        return ["이행 줄을 관문이 잰 것과 견준다 — 결과가 아니라 계획이면 고쳐 다시 올린다:\n"
                + "\n".join(f"  {line}" for line in dict.fromkeys(told)) + f"\n  관문이 잰 검사: {_check_tally(state)}"]
    return ["⚠️ 조건이 달린 승인인데 승인 기록에 이행 줄이 없다 — 조건마다 적어 기록을 다시 올린다:\n- 이행: <조건> → <결과>"]


def _late_findings(state: dict, record: dict | None) -> list[str]:
    """사용자가 답한 뒤에 온 지적 — 질문에 없던 것이라 닫힌 스레드라도 보인다. 응답 시각은 분까지라 같은 분은 세지 않는다.
    Findings newer than the user's answer were not in the question, so they are shown even when resolved."""
    answered = _responded_label(record or {})
    if answered is None:
        return []
    found = [(t.get("created_at"), t.get("author"), t.get("url")) for t in state.get("threads") or []]
    found += [(r.get("submitted_at"), r.get("author"), r.get("html_url")) for r in state.get("reviews") or []
              if (r.get("body") or "").strip() and r["body"].strip().splitlines()[0].rstrip() != _USER_APPROVAL]
    found += [(c.get("created_at"), "SCAManager 자기 리뷰", c.get("html_url")) for c in state.get("comments") or []
              if _SELF_REVIEW.search(c.get("body") or "")]
    late = [f"  - {who or '?'} {url or ''}" for when, who, url in found if (when or "")[:16] > answered[:16]]
    if not late:
        return []
    return [f"⚠️ 사용자가 답한 뒤에 온 지적 {len(late)}개 — 맞는 지적이면 머지하지 않고 다시 묻는다:\n" + "\n".join(late)]


def _log_check(state: dict, now: datetime) -> str | None:
    """`--check` 를 돌린 때와 head 를 적는다 — 못 적으면 그 말만 돌려준다 / note a check; say so when it cannot be written."""
    entry = {"at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "pr": state.get("number"),
             "head": state["head"]}
    try:
        _CHECK_LOG.parent.mkdir(parents=True, exist_ok=True)
        with _CHECK_LOG.open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry) + "\n")
    except OSError as exc:
        return f"⚠️ 점검 기록을 남기지 못했다({type(exc).__name__}) — 머지할 때 «묻기 전 점검 기록이 없다» 로 보인다"
    return None


def _unasked_note(state: dict, record: dict | None) -> list[str]:
    """답을 받기 전에 이 head 로 `--check` 를 돌린 기록이 없으면 알린다 — 위임은 머지를 묻지 않으므로 뺀다.
    Says when this head was not checked before the answer; a delegated merge asks nothing, so it is left out."""
    answered = _responded_label(record or {})
    if answered is None or _delegation(record)[0]:
        return []
    try:
        lines = _CHECK_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            entry = json.loads(line)
            if (entry["pr"], entry["head"]) == (state.get("number"), state["head"]) and entry["at"] <= answered:
                return []
        except (ValueError, KeyError, TypeError, RecursionError):
            continue
    return ["⚠️ 이 head 의 묻기 전 점검 기록이 없다(이 PC 의 `--check`) — 질문에 빠진 확인 항목 · 지적 · 한계가 없었는지 본다"]


def _review_id_note(run, state: dict) -> list[str]:
    """본문의 검토 run id 가운데 원장에 없는 것 — 검토 횟수는 원장에서 센다 / run ids the ledger does not carry."""
    section = "\n".join(_section_lines(state.get("body") or "", _REVIEW_HEADER) or [])
    ids = list(dict.fromkeys(_RUN_ID.findall(section)))
    number, ledger = _title_ledger(run, state) if ids else (None, None)
    if number is None:
        return []
    if ledger is None:
        return [f"⚠️ 원장 #{number} 을 못 읽어 검토 id 를 대조하지 못했다"]
    missing = [i for i in ids if i not in ledger]
    if not missing:
        return []
    return [f"⚠️ 원장 #{number} 에 없는 검토 id {len(missing)}개 — 항목 줄 끝에 옮긴다: {' · '.join(missing)}"]


def _delegated_scope_note(record: dict | None) -> list[str]:
    """위임 머지인데 범위 줄이 없으면 알린다 — 물을 때보다 넓어졌는지는 사람이 본다.
    A delegated merge should say what was asked and what was done; only a reader can tell whether it grew."""
    if not _delegation(record)[0] or _SCOPE_LINE.search("\n".join(_visible_lines((record or {}).get("body") or ""))):
        return []
    return ["⚠️ 위임 승인 기록에 범위 줄이 없다 — 넓어졌으면 머지하지 않고 다시 묻는다:\n- 범위: <물을 때> → <실제>"]


def review_summary(state: dict, now: datetime) -> list[str]:
    """승인 질문에 실을 외부 리뷰 상태 — 판정이 아니라 묻는 쪽에 주는 사실이다(원장 #1963 N05 P2-51).

    #1941 은 이미 달린 외부 리뷰 지적을 빼고 물었고, #1944 는 PR 을 연 지 16초 만에 물었다.
    The external review state to carry into the approval question: facts for the asker, not a verdict.
    """
    lines = ["승인 질문에 싣는 리뷰 상태:", f"  - 검사: {_check_tally(state)}", f"  - {_verdict_label(state)}",
             f"  - {_change_label(state)}", f"  - {_self_review_line(state)}",
             *(f"  - {line}" if not line.startswith("  ") else f"  {line}" for line in _body_facts(state))]
    threads = state.get("threads")
    if isinstance(threads, list) and all(isinstance(t, dict) for t in threads):
        still_open = sum(1 for t in threads if t.get("resolved") is not True)
        lines.append(f"  - 리뷰 스레드 {len(threads)}개 · 열림 {still_open}개")
    else:
        lines.append("  - 리뷰 스레드를 못 읽었다")
    reviews = state.get("reviews")
    if isinstance(reviews, list) and all(isinstance(r, dict) for r in reviews):
        named = [f"{r.get('author') or '?'}:{r.get('state') or '?'}" for r in reviews]
        lines.append(f"  - 리뷰 {len(named)}개" + (f" — {' · '.join(named)}" if named else ""))
    else:
        lines.append("  - 리뷰를 못 읽었다")
    opened = _posted_at(state.get("created_at"))
    if opened is None:
        lines.append("  - PR 연 시각을 못 읽었다 — 외부 리뷰가 돌 틈이 있었는지 직접 본다")
        return lines
    minutes = int((now.astimezone(timezone.utc).replace(tzinfo=None) - opened).total_seconds() // 60)
    lines.append(f"  - PR 연 지 {minutes}분")
    if minutes < _REVIEW_SETTLE_MINUTES:
        lines.append(f"  - ⚠️ 연 지 {_REVIEW_SETTLE_MINUTES}분이 안 됐다 — 외부 리뷰가 아직 돌지 않았을 수 있다 · 묻기 전에 다시 본다")
    return lines


def _pull_command(run) -> str:
    """주 체크아웃을 당기는 명령 — `git worktree list` 의 첫 줄이 주 체크아웃이다. 못 읽으면 경로 없이 적는다.
    The command that updates the main checkout (first entry of `git worktree list`); no path when unreadable."""
    try:
        first = run(["git", "worktree", "list", "--porcelain"]).partition("\n")[0].strip()
    except _SEND_ERRORS:
        first = ""
    path = first.removeprefix("worktree ") if first.startswith("worktree ") else ""
    git = f'git -C "{path}"' if path else "git"
    # 기능 브랜치에 있으면 pull 만으로는 main 이 안 온다 / a pull alone does not bring main to a feature branch
    return f"{git} switch {_BASE} && {git} pull --ff-only"


def _mark_merged(run, out, url: str, final_body: str) -> bool:
    """기록 댓글의 상태 줄을 «머지됨» 으로 고친다 — 못 고치면 어디를 고칠지 알리고 False.
    Mark the record merged; on any failure say where it is and return False.
    """
    match = _COMMENT_ID.search(url)
    if not match:
        out("⚠️ 머지됐지만 기록 댓글 주소를 못 읽어 상태 줄을 못 고쳤다 — PR 의 «머지 승인 기록» 상태 줄을 직접 고친다")
        return False
    if count_kinds(final_body):
        out(f"⚠️ 머지됐지만 고친 기록에 비밀값 · 개인정보 꼴이 있어 올리지 않았다(값은 열지 않는다) — 상태 줄을 직접 고친다: {url}")
        return False
    try:
        run(["gh", "api", "-X", "PATCH", f"repos/{{owner}}/{{repo}}/issues/comments/{match.group(1)}",
             "-f", f"body={final_body}"])
    except _SEND_ERRORS as exc:
        out(f"⚠️ 머지됐지만 기록 상태 줄을 못 고쳤다 — 직접 고친다: {url} ({exc})")
        return False
    return True


def main(argv=None, *, run=_run, out=print, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pr", type=int)
    parser.add_argument("--head", required=True, help="지금 head 의 앞자리(7~40) — 승인은 PR 에 올린 기록")
    parser.add_argument("--approval", required=True, help="사용자의 승인 발화 그대로")
    parser.add_argument("--responded-at", help="사용자가 답한 시각 YYYY-MM-DDTHH:MMZ(UTC) — 승인 기록이 없을 때 내미는 양식에 넣는다")
    parser.add_argument("--visual", help="시각 변경 PR — 사용자가 화면을 본 발화 그대로")
    parser.add_argument("--tested-tree", help="합친 트리를 따로 돌렸을 때 그 트리(40자리)")
    parser.add_argument("--check", action="store_true", help="조건과 승인 질문에 실을 리뷰 상태만 본다(댓글 · 머지 없음)")
    args = parser.parse_args(argv)
    head = args.head.strip().lower()
    tested_tree = (args.tested_tree or "").strip() or None
    responded_at = (args.responded_at or "").strip() or None
    try:
        state = gather(args.pr, run)
    except _UNREADABLE as exc:
        out(f"⛔ 사실을 다 못 모았다 — 머지하지 않는다: {exc}")
        return 2
    evidence = matching_approval(state, args.approval)
    state["ledger"] = _read_ledger(run, evidence)
    state["gate"], from_main = _gate_tree(run)
    if not from_main:
        out(f"⚠️ {state['gate']} — 머지는 주 체크아웃에서 돌린다")
    problems = decide(state, head=head, approval=args.approval, visual=args.visual, tested_tree=tested_tree,
                      responded_at=responded_at)
    body = comment_body(state, approval=args.approval, visual=args.visual, evidence=evidence)
    found = count_kinds(body)
    if found:
        shapes = " · ".join(f"{kind} {n}" for kind, n in sorted(found.items()))
        problems.append(f"머지 기록 댓글에 비밀값 · 개인정보 꼴 {shapes}(값은 열지 않는다) — 발화 · 화면 확인 글에서 "
                        "그 부분을 뺀 발화를 다시 받는다")
    main_ci = _main_ci_line(run)
    now = now or datetime.now(timezone.utc)
    if args.check:
        unlogged = _log_check(state, now)
        for line in (review_summary(state, now) + [f"  - {main_ci}"] + _direct_merge_notes(run, state, evidence)
                     + ([unlogged] if unlogged else [])):
            out(line)
    elif main_ci.startswith("⚠️"):
        out(main_ci)
    for note in (_condition_notes(state, args.approval, evidence is not None) + _late_findings(state, evidence)
                 + _unasked_note(state, evidence) + _review_id_note(run, state) + _delegated_scope_note(evidence)):
        out(note)
    if problems:
        out(f"⛔ PR #{args.pr} 머지하지 않는다:")
        for problem in problems:
            out(f"  - {problem}")
        return 1
    if args.check:
        out(f"✅ PR #{args.pr} 조건 충족(--check — 댓글 · 머지 안 함)")
        return 0
    # 판정 뒤에 생긴 스레드 — 기록 댓글 직전에 다시 읽는다. 창은 댓글 · 머지 한 번으로 줄 뿐 닫히지 않는다(서버 쪽은 ruleset 의
    # 스레드 해결 요구 · 적대 패스 wf_9c34dba1-90b). / Re-read right before the record; the window narrows, it does not close.
    try:
        state["threads"] = _review_threads(run, args.pr)
    except _UNREADABLE as exc:
        out(f"⛔ 기록 직전 리뷰 스레드를 다 못 읽었다 — 머지하지 않는다: {exc}")
        return 2
    late = _thread_problems(state)
    if late:
        out(f"⛔ PR #{args.pr} 판정 뒤에 열린 리뷰 스레드 — 머지하지 않는다:")
        for problem in late:
            out(f"  - {problem}")
        return 1
    body = comment_body(state, approval=args.approval, visual=args.visual, evidence=evidence)
    if count_kinds(body):
        out("⛔ 머지 기록 댓글에 비밀값 · 개인정보 꼴 — 머지하지 않는다(값은 열지 않는다)")
        return 1
    expected = tested_tree or state["head_tree"]
    # 머지 전에 찍는다 — 머지 · 확인이 어디서 끊겨도 옮길 항목이 남는다 / printed first, so no later exit drops it
    for note in _direct_merge_notes(run, state, evidence):
        out(note)
    # 기록은 «머지 확인 전» 으로 먼저 올린다 — 머지 · 확인이 어디서 끊겨도 기록이 거짓을 말하지 않는다(N05 P2-47)
    # Post the record as pending first, so an interruption anywhere leaves it truthful.
    try:
        posted = run(["gh", "pr", "comment", str(args.pr), "--body", body])
    except _SEND_ERRORS as exc:
        out(f"⛔ 머지 단계 실패 — 기록 댓글을 못 올려 머지하지 않았다 · PR 상태를 직접 본다: {exc}")
        return 2
    url = (posted or "").strip().splitlines()[-1].strip() if (posted or "").strip() else ""
    try:
        run(["gh", "pr", "merge", str(args.pr), "--squash", "--match-head-commit", state["head"]])
        merge_commit = _json(run, ["gh", "pr", "view", str(args.pr), "--json", "mergeCommit"])["mergeCommit"]["oid"]
        run(["git", "fetch", "-q", "origin", _BASE])
        merged = run(["git", "rev-parse", f"{merge_commit}^{{tree}}"]).strip()
    except _SEND_ERRORS as exc:
        out(f"⛔ 머지 단계 실패 — PR 상태를 직접 본다. 기록 댓글은 «머지 확인 전» 으로 남는다({url or '주소 모름'}): {exc}")
        return 2
    final = comment_body(state, approval=args.approval, visual=args.visual, evidence=evidence,
                         status=merged_status(merge_commit, merged, expected))
    recorded = _mark_merged(run, out, url, final)
    pull = f"`{_pull_command(run)}`"
    out(f"주 체크아웃을 당긴다: {pull} — 리포 훅은 주 체크아웃의 파일로 돈다")
    if merged != expected:
        out(f"🔴 머지됐지만 머지 커밋 트리 {merged[:8]} ≠ 시험한 트리 {expected[:8]} — main 을 다시 시험한다")
        return 3
    out(f"✅ PR #{args.pr} 머지 {merge_commit[:8]} · 트리 {merged[:8]} = 시험한 트리 — 다음은 배포 확인: "
        f"`py -3 scripts/verify_deploy.py {merge_commit}`(주 체크아웃에서 · 0 이 나와야 «배포 확인»)")
    for note in after_merge_notes(state["files"], pull):
        out(note)
    if not recorded:
        # 끝난 것처럼 보이지 않게 마지막 줄은 남은 일이다(Cursor #1981) / end on the unfinished step, not the banner
        out(f"⚠️ 끝나지 않았다(종료 4) — 머지 기록의 상태 줄이 «머지 확인 전» 으로 남았다. "
            f"{url or 'PR 의 «머지 승인 기록» 댓글'} 을 «머지됨 `{merge_commit}`» 으로 직접 고친 뒤 배포를 확인한다")
        return 4
    return 0


def _make_stdout_safe() -> None:
    """한글 · 기호를 찍으므로 두 출력을 UTF-8 로 — Windows(cp949) 콘솔에서 찍는 순간 죽지 않게.

    Print streams as UTF-8 so Korean text and symbols never crash a cp949 console.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            # 캡처 · 대체된 스트림에는 reconfigure 가 없다 — 그 스트림은 이미 호출자가 인코딩을 정했다.
            # Captured or replaced streams lack reconfigure; their owner already chose the encoding.
            continue


if __name__ == "__main__":
    _make_stdout_safe()
    sys.exit(main())
