import base64
from unittest.mock import MagicMock, patch

import pytest
from github import GithubException

from src.github_client.diff import CommitNotFoundError, get_pr_files, get_push_files
from src.constants import HTTP_CLIENT_TIMEOUT


def _make_mock_file(filename, patch_text, content_bytes):
    f = MagicMock()
    f.filename = filename
    f.patch = patch_text
    contents = MagicMock()
    contents.decoded_content = content_bytes
    return f, contents


def test_get_pr_files_returns_all_file_types():
    mock_file_py, mock_contents_py = _make_mock_file(
        "src/app.py", "@@ -1 +1 @@\n+import os", b"import os\n"
    )
    mock_file_md, mock_contents_md = _make_mock_file(
        "README.md", "@@ -1 +1 @@\n+# hi", b"# hi\n"
    )
    mock_pr = MagicMock()
    mock_pr.head.sha = "abc123"
    mock_pr.get_files.return_value = [mock_file_py, mock_file_md]
    mock_repo = MagicMock()
    mock_repo.get_pull.return_value = mock_pr
    mock_repo.get_contents.side_effect = [mock_contents_py, mock_contents_md]
    with patch("src.github_client.diff.Github") as MockGithub:
        MockGithub.return_value.get_repo.return_value = mock_repo
        result = get_pr_files("token", "owner/repo", 1)
    assert MockGithub.call_args.kwargs.get("timeout") == int(HTTP_CLIENT_TIMEOUT)
    assert len(result) == 2
    assert result[0].filename == "src/app.py"
    assert result[1].filename == "README.md"


def test_get_push_files_returns_all_file_types():
    mock_file_py, mock_contents_py = _make_mock_file("utils.py", "@@ +1 @@\n+x=1", b"x=1\n")
    mock_file_js, mock_contents_js = _make_mock_file("app.js", "@@ +1 @@\n+var a", b"var a\n")
    mock_commit = MagicMock()
    mock_commit.files = [mock_file_py, mock_file_js]
    mock_repo = MagicMock()
    mock_repo.get_commit.return_value = mock_commit
    mock_repo.get_contents.side_effect = [mock_contents_py, mock_contents_js]
    with patch("src.github_client.diff.Github") as MockGithub:
        MockGithub.return_value.get_repo.return_value = mock_repo
        result = get_push_files("token", "owner/repo", "abc123")
    assert MockGithub.call_args.kwargs.get("timeout") == int(HTTP_CLIENT_TIMEOUT)
    assert len(result) == 2
    assert result[0].filename == "utils.py"
    assert result[1].filename == "app.js"


@pytest.mark.parametrize(("status", "body", "expected"), [
    (422, {"message": "No commit found for SHA: abc123"}, CommitNotFoundError),
    (422, {"message": "Sorry, this diff is taking too long to generate."}, GithubException),
    (422, None, GithubException),
    (404, {"message": "Not Found"}, GithubException),
    (500, {"message": "No commit found for SHA: abc123"}, GithubException),
])
def test_only_a_missing_commit_is_reported_as_missing(status, body, expected):
    """그런 커밋이 없다는 422 만 «없음» 이다 — 다른 오류까지 조용히 건너뛰면 분석을 잃는다."""
    repo = MagicMock()
    repo.get_commit.side_effect = GithubException(status, body, {})
    with patch("src.github_client.diff.Github") as mock_github:
        mock_github.return_value.get_repo.return_value = repo
        with pytest.raises(expected):
            get_push_files("token", "owner/repo", "abc123")


def test_get_pr_files_handles_content_error():
    mock_file, _ = _make_mock_file("broken.py", "@@ +1 @@", b"")
    mock_pr = MagicMock()
    mock_pr.head.sha = "abc123"
    mock_pr.get_files.return_value = [mock_file]
    mock_repo = MagicMock()
    mock_repo.get_pull.return_value = mock_pr
    from github import GithubException
    mock_repo.get_contents.side_effect = GithubException(404, "Not found")
    with patch("src.github_client.diff.Github") as MockGithub:
        MockGithub.return_value.get_repo.return_value = mock_repo
        result = get_pr_files("token", "owner/repo", 1)
    assert result[0].content == ""


def test_collect_changed_files_marks_fetch_failed_on_transient_403():
    """transient 403(rate-limit) fetch 실패 시 fetch_failed=True (content='' 인플레 방어, #6).
    Transient 403 (rate limit) marks fetch_failed=True so the pipeline can fail-closed (#6)."""
    from github import GithubException
    from src.github_client.diff import _collect_changed_files
    mock_repo = MagicMock()
    mock_repo.get_contents.side_effect = GithubException(403, "rate limit")
    f = MagicMock(); f.filename = "src/app.py"; f.patch = "@@"
    result = _collect_changed_files(mock_repo, [f], "abc123")
    assert result[0].content == ""
    assert result[0].fetch_failed is True


def test_collect_changed_files_marks_fetch_failed_on_5xx():
    """transient 5xx fetch 실패 시 fetch_failed=True (#6)."""
    from github import GithubException
    from src.github_client.diff import _collect_changed_files
    mock_repo = MagicMock()
    mock_repo.get_contents.side_effect = GithubException(502, "bad gateway")
    f = MagicMock(); f.filename = "src/app.py"; f.patch = "@@"
    result = _collect_changed_files(mock_repo, [f], "abc123")
    assert result[0].fetch_failed is True


def test_collect_changed_files_404_not_fetch_failed():
    """404(삭제 파일)는 정상 — fetch_failed=False (content='' 적절, 인플레 아님, #6).
    404 (deleted file) is legitimate — fetch_failed=False (empty content is correct, #6)."""
    from github import GithubException
    from src.github_client.diff import _collect_changed_files
    mock_repo = MagicMock()
    mock_repo.get_contents.side_effect = GithubException(404, "Not found")
    f = MagicMock(); f.filename = "deleted.py"; f.patch = "@@"
    result = _collect_changed_files(mock_repo, [f], "abc123")
    assert result[0].content == ""
    assert result[0].fetch_failed is False


def test_collect_changed_files_unicode_decode_not_fetch_failed():
    """바이너리/비-UTF8 파일 decode 실패는 정상(분석 불가) — fetch_failed=False (#6)."""
    from src.github_client.diff import _collect_changed_files
    mock_repo = MagicMock()
    contents = MagicMock(); contents.decoded_content = b"\xff\xff"  # UTF-8 decode 실패
    mock_repo.get_contents.return_value = contents
    f = MagicMock(); f.filename = "bin.dat"; f.patch = "@@"
    result = _collect_changed_files(mock_repo, [f], "abc123")
    assert result[0].content == ""
    assert result[0].fetch_failed is False


def test_collect_changed_files_success_not_fetch_failed():
    """정상 fetch 시 fetch_failed=False (#6)."""
    from src.github_client.diff import _collect_changed_files
    mock_repo = MagicMock()
    contents = MagicMock(); contents.decoded_content = b"import os\n"
    mock_repo.get_contents.return_value = contents
    f = MagicMock(); f.filename = "src/app.py"; f.patch = "@@"
    result = _collect_changed_files(mock_repo, [f], "abc123")
    assert result[0].content == "import os\n"
    assert result[0].fetch_failed is False


def test_collect_changed_files_log_sanitizes_filename_and_ref(caplog):
    """파일 로드 실패 debug 로그가 filename·ref 를 sanitize 해 CR/LF 로그 인젝션을 차단한다.
    The file-load-failure log sanitizes filename/ref so CR/LF cannot inject fake log lines."""
    import logging
    from github import GithubException
    from src.github_client.diff import _collect_changed_files

    mock_repo = MagicMock()
    mock_repo.get_contents.side_effect = GithubException(404, "Not found")
    f = MagicMock()
    f.filename = "evil.py\nINJECTED-FAKE-LOG-LINE"
    f.patch = ""

    with caplog.at_level(logging.DEBUG, logger="src.github_client.diff"):
        _collect_changed_files(mock_repo, [f], "main\nINJECTED-REF")

    msgs = [r.getMessage() for r in caplog.records]
    assert msgs, "파일 로드 실패 시 debug 로그가 기록되어야 함"
    # 개행이 그대로 들어가면 가짜 로그 라인 주입 가능 — sanitize_for_log 가 제거해야 함
    # Raw newlines would allow fake log-line injection — sanitize_for_log must strip them.
    for m in msgs:
        assert "\n" not in m, f"로그 라인에 개행 주입됨 (sanitize 누락): {m!r}"


# ── 내용을 글로 얻지 못한 파일 — 소스면 «미분석», 아니면 정상 / files whose text could not be obtained ──


def _content_file(**attributes):
    """설치된 PyGithub 의 진짜 `ContentFile` — 라이브러리가 내는 예외를 더블로 흉내 내지 않는다."""
    from github.ContentFile import ContentFile
    return ContentFile(MagicMock(), {}, attributes, completed=True)


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def _collect_one(filename, entry):
    from src.github_client.diff import _collect_changed_files
    repo = MagicMock()
    repo.get_contents.return_value = entry
    f = MagicMock(); f.filename = filename; f.patch = "@@"
    return _collect_changed_files(repo, [f], "abc123")[0]


_NOT_INLINED = {"type": "file", "encoding": "none", "content": "", "size": 1_500_000}
_SUBMODULE = {"type": "submodule", "submodule_git_url": "https://example.com/lib.git", "size": 0}


@pytest.mark.parametrize("filename,attributes", [
    ("src/app.py", _NOT_INLINED),
    ("src/Main.java", {"type": "file", "encoding": "base64", "content": _b64("// 주석\nclass A {}".encode("euc-kr"))}),
    ("bin/deploy", {"type": "file", "encoding": "base64", "content": _b64(b"#!/bin/bash\necho \xff\n")}),
    ("src/app.py", {"type": "file", "encoding": "base64", "content": None}),
    ("src/app.py", {"type": "file", "encoding": "base64", "content": "abc"}),
    ("src/app.py", {"type": "file", "encoding": "base64", "content": 3}),
    ("vendor/lib", _SUBMODULE),
], ids=["not-inlined", "other-encoding", "shebang-only", "no-content", "broken-base64", "wrong-type", "submodule"])
def test_source_we_could_not_read_is_unanalyzed(filename, attributes):
    """소스의 글을 얻지 못했거나 코드가 리포 밖(서브모듈)이면 `fetch_failed=True` — 파이프라인이 «미완료» 로 잡는다."""
    result = _collect_one(filename, _content_file(**attributes))
    assert (result.content, result.fetch_failed) == ("", True)


@pytest.mark.parametrize("filename,attributes", [
    ("package-lock.json", _NOT_INLINED),
    ("docs/diagram.png", _NOT_INLINED),
    ("logo.png", {"type": "file", "encoding": "base64", "content": _b64(b"\x89PNG\r\n\xff")}),
], ids=["large-data", "large-binary", "binary"])
def test_a_non_source_file_without_text_is_not_unanalyzed(filename, attributes):
    """부정 통제 — 분석할 소스가 아니면 막지 않는다(자료 파일 · 바이너리)."""
    result = _collect_one(filename, _content_file(**attributes))
    assert (result.content, result.fetch_failed) == ("", False)


def test_unreadable_text_without_an_analyzer_is_surfaced_not_blocked():
    """등록된 분석기가 없는 언어의 글을 못 얻으면 막지 않고 «미커버» 로 남긴다(사용자 결정 — 미커버 언어는 막지 않는다)."""
    result = _collect_one("conf/big.lua", _content_file(**_NOT_INLINED))
    assert (result.fetch_failed, result.uncovered_language) == (False, "lua")
    assert _collect_one("src/app.py", _content_file(**_NOT_INLINED)).uncovered_language is None


def test_an_empty_source_file_is_analyzed():
    """부정 통제 — 빈 파일(`__init__.py`)은 읽은 것이다."""
    result = _collect_one("src/__init__.py", _content_file(type="file", encoding="base64", content="", size=0))
    assert (result.content, result.fetch_failed) == ("", False)


def test_a_directory_listing_is_not_text():
    """경로가 디렉터리를 가리키면 목록이 온다 — 소스 이름이면 «미분석»."""
    assert _collect_one("src/app.py", [_content_file(type="file")]).fetch_failed is True


def test_one_unreadable_file_does_not_drop_the_others():
    """한 파일을 못 읽어도 나머지는 그대로 모은다 / the other files are still collected."""
    from src.github_client.diff import _collect_changed_files
    repo = MagicMock()
    repo.get_contents.side_effect = [
        _content_file(**_NOT_INLINED),
        _content_file(type="file", encoding="base64", content=_b64(b"import os\n")),
    ]
    files = []
    for name in ("src/big.py", "src/app.py"):
        f = MagicMock(); f.filename = name; f.patch = "@@"
        files.append(f)
    result = _collect_changed_files(repo, files, "abc123")
    assert [(r.filename, r.content, r.fetch_failed) for r in result] == [
        ("src/big.py", "", True), ("src/app.py", "import os\n", False)]


# ── GitHub 이 빼고 준 patch / patches GitHub left out ─────────────────────────


def _gh_file(filename, status="modified", changes=0, patch=None):
    """GitHub 응답 그대로 만든 진짜 PyGithub `File` — 없는 `patch` 가 무엇으로 읽히는지는 흉내로 정하지 않는다."""
    from github.File import File
    raw = {"filename": filename, "status": status, "additions": changes, "deletions": 0, "changes": changes}
    if patch is not None:
        raw["patch"] = patch
    return File(MagicMock(), {}, raw)


_TEXT = _gh_file("a.py", changes=1, patch="@@ +1 @@")


@pytest.mark.parametrize(("files", "total", "omitted"), [
    ([_TEXT, _gh_file("big.lock", changes=4949)], 4950, ["big.lock"]),
    ([_TEXT, _gh_file("late.py")], 60, ["late.py"]),
    ([_TEXT, _gh_file("gone.py", status="removed")], 264, ["gone.py"]),
    ([_TEXT, _gh_file("logo.png", status="added"), _gh_file("new.py", status="renamed")], 1, []),
    ([_TEXT, _gh_file("pkg/__init__.py", status="added")], 1, []),
    ([_TEXT], 1, []),
], ids=["파일 하나가 너무 큼", "뒤쪽 파일은 줄 수까지 0", "지운 파일", "그림 · 이름만 바꿈", "빈 파일", "평범한 PR"])
def test_files_whose_patch_github_left_out_are_marked(files, total, omitted):
    """GitHub 은 큰 diff 에서 patch 를 빼고, 뒤쪽 파일은 줄 수도 0 으로 준다 — 전체 줄 수와 견줘야 보인다.

    그림 · 이름만 바꾼 파일 · 빈 파일도 patch 가 없지만 전체 줄 수가 맞으면 빠진 것이 아니다.
    GitHub drops patches from large diffs and zeroes the later files' counts; only the PR total reveals it.
    Images, pure renames and empty files also lack a patch, but then the totals agree.
    """
    text = _content_file(type="file", encoding="base64", content=_b64(b"x = 1\n"))
    for kind in ("pr", "push"):
        with patch("src.github_client.diff.Github") as gh:
            repo = gh.return_value.get_repo.return_value
            repo.get_contents.return_value = text
            pr = repo.get_pull.return_value
            pr.get_files.return_value, pr.additions, pr.deletions = files, total, 0
            commit = repo.get_commit.return_value
            commit.files, commit.stats.total = files, total
            got = get_pr_files("t", "o/r", 1) if kind == "pr" else get_push_files("t", "o/r", "abc")
        assert [f.filename for f in got] == [f.filename for f in files]
        assert [f.filename for f in got if f.patch_omitted] == omitted, kind
