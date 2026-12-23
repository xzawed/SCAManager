"""GitHub API client for fetching changed files from PRs and push commits."""
import logging

from github import Auth, BadAttributeException, Github, GithubException

from src.analyzer.pure.language import detect_language
from src.constants import HTTP_CLIENT_TIMEOUT
from src.github_client.models import ChangedFile
from src.shared.log_safety import sanitize_for_log

logger = logging.getLogger(__name__)


def _make_github_client(token: str) -> Github:
    return Github(auth=Auth.Token(token), timeout=int(HTTP_CLIENT_TIMEOUT))


def get_pr_files(github_token: str, repo_name: str, pr_number: int) -> list[ChangedFile]:
    """Fetch all changed files for a given pull request."""
    g = _make_github_client(github_token)
    repo = g.get_repo(repo_name)
    pr = repo.get_pull(pr_number)
    return _collect_changed_files(repo, pr.get_files(), pr.head.sha)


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


def get_push_files(github_token: str, repo_name: str, commit_sha: str) -> list[ChangedFile]:
    """Fetch all changed files for a given push commit SHA."""
    g = _make_github_client(github_token)
    repo = g.get_repo(repo_name)
    commit = repo.get_commit(commit_sha)
    return _collect_changed_files(repo, commit.files, commit_sha)


# 응답은 왔는데 글을 얻지 못했을 때 나는 예외 — PyGithub 는 본문을 싣지 않은 응답(1 MB 초과 등)에 AssertionError,
# 본문이 없거나 깨졌으면 TypeError · ValueError(base64) · BadAttributeException 을 낸다.
# What an answered request raises when it yields no text (PyGithub asserts on bodies GitHub did not inline).
_NO_TEXT_ERRORS = (AssertionError, BadAttributeException, TypeError, ValueError)


def _is_source(filename: str, head: str = "") -> bool:
    """우리가 분석하는 언어의 파일인가 — 이름으로, 이름이 말해 주지 않으면 첫 줄(shebang)로."""
    return detect_language(filename, head) != "unknown"


def _read_text(repo, filename: str, ref: str) -> tuple[str, bool]:
    """(내용, 미분석인가) — 글을 얻지 못하면 내용은 빈 글이고, 분석할 소스였으면 미분석이다.

    404(삭제된 파일)는 읽을 글이 없는 것이 정상이다. 그 밖의 API 오류(403 rate-limit · 5xx)와 서브모듈(가리키는
    코드가 이 리포 밖에 있다)은 무엇이 바뀌었는지 보지 못했으므로 이름과 상관없이 미분석이다.
    Returns (text, unanalyzed). Without text the content is empty, and a source file counts as unanalyzed.
    A 404 (deleted) legitimately has none; any other API error, or a submodule whose code lives outside this
    repository, always counts because we did not see what changed.
    """
    log_args = (sanitize_for_log(filename), sanitize_for_log(ref))
    try:
        entry = repo.get_contents(filename, ref=ref)
    except GithubException as exc:
        logger.debug("파일 내용 로드 실패 %s@%s: %s", *log_args, exc)
        return "", getattr(exc, "status", None) != 404
    if isinstance(entry, list):
        logger.debug("파일이 아니라 디렉터리 목록이 왔다 %s@%s", *log_args)
        return "", _is_source(filename)
    if entry.type == "submodule":
        return "", True
    head = ""
    try:
        raw = entry.decoded_content
        head = raw[:200].decode("latin-1")
        return raw.decode("utf-8"), False
    except _NO_TEXT_ERRORS as exc:
        logger.debug("파일의 글을 얻지 못했다 %s@%s: %s", *log_args, exc)
        return "", _is_source(filename, head)


def _collect_changed_files(repo, files, ref: str) -> list[ChangedFile]:
    """Collect file content and patch for each changed file in the given ref.

    글을 얻지 못한 소스는 `fetch_failed=True` 로 표시한다 — 파이프라인이 그 실행을 incomplete 로 잡는다.
    A source file without readable text is marked `fetch_failed=True`; the pipeline then marks the run incomplete.
    """
    result = []
    for f in files:
        content, fetch_failed = _read_text(repo, f.filename, ref)
        result.append(ChangedFile(
            filename=f.filename,
            content=content,
            patch=f.patch or "",
            fetch_failed=fetch_failed,
        ))
    return result
