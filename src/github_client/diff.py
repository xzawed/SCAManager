"""GitHub API client for fetching changed files from PRs and push commits."""
import logging
import re
import time
from collections.abc import Callable
from pathlib import PurePosixPath

from github import Auth, BadAttributeException, Github, GithubException, GithubRetry
from requests.exceptions import RequestException

from src.analyzer.io.static import has_analyzer
from src.analyzer.pure.language import detect_language
from src.constants import HTTP_CLIENT_TIMEOUT
from src.github_client.models import ChangedFile
from src.shared.log_safety import sanitize_for_log

logger = logging.getLogger(__name__)


# 요청 하나의 재시도 — 횟수와, 한 번에 기다리는 시간의 상한(초). 파일 수집에는 따로 기한이 없고 파이프라인 슬롯은
# 몇 개뿐이라 여기서 묶는다. / Retries per request and the longest single wait (s); collection has no other deadline.
_RETRIES = 3
_MAX_WAIT = 60


class _BoundedRetry(GithubRetry):
    """상한보다 오래 기다리라는 응답이면 자지 않고 포기한다.

    `max_rate_limit_wait` 는 `Retry-After` 헤더에 걸리지 않는다. 상한까지만 자고 다시 물으면 GitHub 이 정한 시각보다
    이르므로, 줄이지 않고 그만둔다.
    Give up instead of sleeping past the limit: `max_rate_limit_wait` does not cover `Retry-After`, and waiting
    less than GitHub asked for would only retry too early.
    """

    def increment(self, method=None, url=None, response=None, *args, **kwargs):  # pylint: disable=keyword-arg-before-vararg
        """재시도를 하나 쓴다 — 기다릴 시간이 상한을 넘으면 `GithubException`."""
        if response is not None and (self.get_retry_after(response) or 0) > _MAX_WAIT:
            raise GithubException(response.status, "Retry-After exceeds the wait limit", dict(response.headers))
        return super().increment(method, url, response, *args, **kwargs)


# PR 의 head 가 웹훅의 커밋과 다를 때 다시 묻기 전에 기다리는 시간(초). 웹훅이 GitHub API 보다 먼저 와 옛 head 가 보일 수
# 있어, 한 번 보고 그만두면 최신 커밋의 분석을 잃는다.
# Waits (s) before asking again when the PR head is not the webhook's commit: the webhook can outrun the API, and
# giving up on a stale head would lose the newest commit's analysis.
_HEAD_WAITS = (5, 5)


def _make_github_client(token: str) -> Github:
    return Github(
        auth=Auth.Token(token),
        timeout=int(HTTP_CLIENT_TIMEOUT),
        retry=_BoundedRetry(total=_RETRIES, backoff_factor=1, max_rate_limit_wait=_MAX_WAIT),
    )


def get_pr_files(github_token: str, repo_name: str, pr_number: int, commit_sha: str | None = None) -> list[ChangedFile]:
    """PR 의 변경 파일을 모두 가져온다. `commit_sha` 를 주면 그것이 PR 의 head 일 때만 읽고, 아니면 `CommitSupersededError`.

    GitHub 은 PR 의 파일을 지금 head 것으로만 준다 — 앞 커밋의 이름으로 뒤 커밋을 재지 않게 한다. 목록을 받는 사이의
    push 도 보이도록 목록 뒤에 head 를 한 번 더 본다.
    Fetch all changed files of a PR; with `commit_sha`, only while it is the PR head. GitHub serves PR files for the
    current head only, so an older commit must not be scored on them. The head is read again after the list to notice
    a push that landed in between.
    """
    repo = _make_github_client(github_token).get_repo(repo_name)
    for wait in (*_HEAD_WAITS, None):
        pr = repo.get_pull(pr_number)
        head = pr.head.sha
        if commit_sha in (None, head):
            files = list(pr.get_files())
            head = repo.get_pull(pr_number).head.sha if commit_sha else head
            if commit_sha in (None, head):
                changed = _collect_changed_files(repo, files, head)
                return _mark_omitted_patches(changed, files, lambda: pr.additions + pr.deletions)
        if wait is not None:
            time.sleep(wait)
    raise CommitSupersededError(head)


def get_pr_filenames(github_token: str, repo_name: str, pr_number: int) -> list[str]:
    """PR 변경 파일의 **이름만** 조회 — 내용은 받지 않는다.

    Fetch only the changed filenames of a PR (no blob contents).

    🔴 `get_pr_files` 를 재사용하지 않는 이유: 그쪽은 파일 **내용**까지 받아온다.
    경로만 판정하면 되는 자리에서 전 파일 콘텐츠를 끌어오면 레이트리밋·지연이 커진다
    (정책 16 — 비용 프로파일이 다르면 별 함수가 맞다).
    """
    g = _make_github_client(github_token)
    pr = g.get_repo(repo_name).get_pull(pr_number)
    return [f.filename for f in pr.get_files()]


class CommitNotFoundError(Exception):
    """push 의 커밋이 GitHub 에 없다 — 강제 push 로 사라진 커밋처럼 / the pushed commit is not on GitHub."""


class CommitSupersededError(Exception):
    """PR 의 head 가 이 커밋이 아니다 — 뒤에 다른 커밋이 push 됐다. 인자는 지금 head / the PR head has moved on."""


def _is_missing_commit(exc: GithubException) -> bool:
    """422 가운데 «그런 커밋 없음» 만 — diff 를 못 만들었다는 422 도 있어 상태만으로는 가르지 못한다.

    Only the 422 that says there is no such commit; GitHub also answers 422 when it cannot build a diff.
    """
    message = exc.data.get("message") if isinstance(exc.data, dict) else None
    return exc.status == 422 and str(message or "").startswith("No commit found")


def get_push_files(github_token: str, repo_name: str, commit_sha: str) -> list[ChangedFile]:
    """push 커밋의 변경 파일을 모두 가져온다. 커밋이 없으면 `CommitNotFoundError`.

    Fetch all changed files for a push commit; raises `CommitNotFoundError` when it does not exist.
    """
    g = _make_github_client(github_token)
    repo = g.get_repo(repo_name)
    try:
        commit = repo.get_commit(commit_sha)
        files = list(commit.files)
    except GithubException as exc:
        if _is_missing_commit(exc):
            raise CommitNotFoundError(commit_sha) from exc
        raise
    changed = _collect_changed_files(repo, files, commit_sha)
    return _mark_omitted_patches(changed, files, lambda: commit.stats.total)


def _mark_omitted_patches(changed: list[ChangedFile], files: list, total_lines: Callable[[], int]) -> list[ChangedFile]:
    """GitHub 이 diff 를 빼고 준 파일에 표시한다 — `changed` 와 `files` 는 같은 순서다.

    한 파일이 너무 크면 줄 수는 있고 `patch` 만 없다. 응답 전체가 커지면 뒤쪽 파일은 줄 수까지 0 으로 온다 — 파일만
    봐서는 그림 · 이름만 바꾼 파일과 같으므로, 전체 줄 수가 파일별 합과 다르면 `patch` 없는 파일을 모두 빠진 것으로 본다.
    Mark files whose diff GitHub left out. An oversized file keeps its line count and loses only `patch`; when the
    whole response is too large, later files arrive with zero counts and look just like images or pure renames, so a
    mismatch between the overall line count and the per-file sum marks every file without a patch.
    """
    without = [(c, f) for c, f in zip(changed, files, strict=True) if not f.patch]
    if without:
        short = total_lines() != sum(f.changes for f in files)
        for item, f in without:
            item.patch_omitted = short or f.changes > 0
        omitted = sum(c.patch_omitted for c, _ in without)
        if omitted:
            logger.warning("GitHub 이 파일 %d/%d개의 diff 를 빼고 주었다 — AI 리뷰는 일부만 본다", omitted, len(files))
    return changed


# 응답은 왔는데 글을 얻지 못했을 때 나는 예외 — PyGithub 는 본문을 싣지 않은 응답(1 MB 초과 등)에 AssertionError,
# 본문이 없거나 깨졌으면 TypeError · ValueError(base64) · BadAttributeException 을 낸다.
# What an answered request raises when it yields no text (PyGithub asserts on bodies GitHub did not inline).
_NO_TEXT_ERRORS = (AssertionError, BadAttributeException, TypeError, ValueError)


# 파일 하나를 읽다 나는 API 오류 — PyGithub 는 5xx 재시도를 다 쓰거나 시간을 넘기면 `requests` 의 예외를 그대로 낸다.
# API failures while reading one file; exhausted 5xx retries and timeouts surface as `requests` exceptions.
_API_ERRORS = (GithubException, RequestException)

# 잇달아 이만큼 실패하면 GitHub 장애로 보고 남은 파일은 묻지 않는다 — 파일마다 재시도를 되풀이하면 슬롯이 묶인다.
# After this many consecutive failures, treat it as an outage and stop asking.
_MAX_CONSECUTIVE_FAILURES = 2

# 한 번의 분석이 읽는 양의 상한 — 파일 수, 파일 하나의 바이트, 읽은 바이트의 합. 넘은 파일은 «미분석» 으로 남는다.
# What one analysis reads at most: files, bytes per file, bytes in total. The rest stays marked as unanalyzed.
_MAX_FILES = 200
_MAX_FILE_BYTES = 512 * 1024
_MAX_TOTAL_BYTES = 10 * 1024 * 1024


# 서브모듈이 가리키는 커밋을 바꾸는 diff 줄 — 파일의 종류를 GitHub 에 묻지 못했을 때 이것으로 안다.
# The diff line that moves a submodule; tells one apart when GitHub never said what the entry is.
_SUBMODULE_PATCH = re.compile(r"^\+Subproject commit [0-9a-f]{40}", re.MULTILINE)


def _unread(filename: str, patch: str, *, answered: bool, head: str = "") -> ChangedFile:
    """글을 얻지 못한 파일 — 분석기가 읽었을 파일이면 «미분석» 이고, 돌릴 분석기가 없는 언어면 막지 않고 «미커버» 다.
    다만 diff 도 없으면 AI 리뷰도 보지 못한 것이라 분석기가 없는 언어라도 미분석이다.

    언어는 이름으로, 이름이 말해 주지 않으면 첫 줄(shebang)로 안다. 끝내 모르면 GitHub 이 답했는지(`answered`)로
    가른다: 답했으면 소스가 아닌 파일이고, 답하지 않았으면(내용도 확장자도 없는 답 포함) 무엇인지 보지 못했으므로 미분석이다.
    A file without text: unanalyzed if an analyzer would have read it, merely uncovered if none exists for its
    language, unless the diff is missing too and so the AI review saw nothing either.
    When the language stays unknown, an answered request means a non-source file; an unanswered one means we never
    saw what it was, so it counts as unanalyzed. A submodule is unanalyzed whatever its name.
    """
    if not answered and _SUBMODULE_PATCH.search(patch):  # 이름이 `normalize.css` 같아도 / even if named like a file
        return ChangedFile(filename=filename, content="", patch=patch, fetch_failed=True)
    language = detect_language(filename, head)
    if language == "unknown":
        failed, uncovered = not answered, None
    else:
        failed = not patch or has_analyzer(filename, language)
        uncovered = None if failed else language
    return ChangedFile(filename=filename, content="", patch=patch, fetch_failed=failed, uncovered_language=uncovered)


def _read_file(repo, filename: str, patch: str, ref: str) -> tuple[ChangedFile, int]:
    """파일 하나를 읽어 `(파일, 받은 바이트 수)` 를 준다. 404 가 아닌 API 오류는 그대로 올린다(`_collect_changed_files` 가 받는다).

    404(삭제된 파일)는 읽을 글이 없는 것이 정상이다. 서브모듈은 가리키는 코드가 이 리포 밖에 있어 이름과 상관없이 미분석이다.
    Read one file and report the bytes received; API errors other than 404 propagate to the caller.
    A deleted file legitimately has no text, and a submodule always counts as unanalyzed because its code lives
    outside this repository.
    """
    log_args = (sanitize_for_log(filename), sanitize_for_log(ref))
    try:
        entry = repo.get_contents(filename, ref=ref)
    except GithubException as exc:
        if exc.status != 404:
            raise
        logger.debug("파일이 없다(삭제) %s@%s", *log_args)
        return ChangedFile(filename=filename, content="", patch=patch), 0
    if isinstance(entry, list):
        logger.debug("파일이 아니라 디렉터리 목록이 왔다 %s@%s", *log_args)
        return _unread(filename, patch, answered=True), 0
    if entry.type == "submodule":
        return ChangedFile(filename=filename, content="", patch=patch, fetch_failed=True), 0
    raw = b""
    try:
        raw = entry.decoded_content
        if len(raw) <= _MAX_FILE_BYTES:
            return ChangedFile(filename=filename, content=raw.decode("utf-8"), patch=patch), len(raw)
        logger.warning("파일이 상한보다 커서 분석하지 않는다 %s@%s: %d바이트", *log_args, len(raw))
    except _NO_TEXT_ERRORS as exc:
        logger.debug("파일의 글을 얻지 못했다 %s@%s: %s", *log_args, exc)
    # 내용을 한 바이트도 못 받았고 확장자도 없으면 무엇인지 보지 못한 것이다 / nothing received and no extension to go by
    seen = bool(raw or PurePosixPath(filename).suffix)
    return _unread(filename, patch, answered=seen, head=raw.partition(b"\n")[0].decode("latin-1")), len(raw)


def _collect_changed_files(repo, files, ref: str) -> list[ChangedFile]:
    """Collect file content and patch for each changed file in the given ref.

    읽지 못한 파일 하나가 나머지를 멈추지 않는다 — `_unread` 로 표시하고 계속하고, 파이프라인이 그 실행을
    incomplete 로 잡는다. 잇달아 `_MAX_CONSECUTIVE_FAILURES` 번 실패하거나 읽은 양이 상한(`_MAX_FILES` ·
    `_MAX_TOTAL_BYTES`)에 이르면 남은 파일은 묻지 않고 같은 표시를 한다. 지운 파일은 읽을 글이 없어 묻지도 세지도 않는다.
    One unreadable file never stops the rest: it is marked via `_unread` and the pipeline marks the run incomplete.
    After `_MAX_CONSECUTIVE_FAILURES` in a row, or once the file or byte limit is reached, the remaining files are
    marked without asking. Deleted files have no text, so they are neither asked for nor counted.
    """
    result: list[ChangedFile] = []
    failures = asked = total = after_outage = over_limit = 0
    for f in files:
        patch = f.patch or ""
        if f.status == "removed":
            result.append(ChangedFile(filename=f.filename, content="", patch=patch))
            continue
        if failures >= _MAX_CONSECUTIVE_FAILURES:
            after_outage += 1
            result.append(_unread(f.filename, patch, answered=False))
            continue
        if asked >= _MAX_FILES or total >= _MAX_TOTAL_BYTES:
            over_limit += 1
            result.append(_unread(f.filename, patch, answered=False))
            continue
        asked += 1
        try:
            item, size = _read_file(repo, f.filename, patch, ref)
            result.append(item)
            total += size
            failures = 0
        except _API_ERRORS as exc:
            failures += 1
            logger.debug("파일 내용 로드 실패 %s@%s: %s (status=%s)", sanitize_for_log(f.filename),
                         sanitize_for_log(ref), type(exc).__name__, getattr(exc, "status", None))
            result.append(_unread(f.filename, patch, answered=False))
    if after_outage:
        logger.warning("GitHub 이 잇달아 %d번 실패해 남은 파일 %d개를 묻지 않았다", failures, after_outage)
    if over_limit:
        logger.warning("분석할 파일의 상한에 이르러 남은 파일 %d개를 읽지 않았다", over_limit)
    return result
