"""읽지 못한 파일은 그것을 읽을 분석기가 실제로 있을 때만 자동 승인 · 머지를 막는다 ([WBS] #2119 P2-55).

이미지에 분석기가 없는 언어의 파일은 읽었어도 «미커버» 로 통과한다 — 읽지 못했을 때도 같아야 한다.
A file we could not read blocks only when an analyzer that would read it is really there; otherwise it is reported as
not covered, exactly as if it had been read.
"""
from __future__ import annotations

import shutil
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from github import GithubException

from src.analyzer.io import static
from src.github_client import diff
from src.worker import pipeline

_ABSENT = {"src/lib.rs": "rust", "web/index.php": "php", "ops/run.ps1": "powershell", "web/site.css": "css",
           "app/main.dart": "dart", "api/a.proto": "protobuf", "web/index.html": "html"}
_PRESENT = ["src/a.py", "web/a.ts", "db/a.sql", "ops/a.sh", "Dockerfile", "infra/main.tf", "src/A.java"]


@pytest.fixture(autouse=True)
def nothing_installed(monkeypatch):
    """실행하는 기계에 무엇이 깔렸든 같게 — 조달 계약 안의 도구는 없어도 «있어야 하는 것» 이다."""
    monkeypatch.setattr(shutil, "which", lambda *_a, **_k: None)


def _too_big(name, patch="+x"):
    return _read(name, SimpleNamespace(type="file", decoded_content=b"a" * (512 * 1024 + 1)), patch)


def _not_utf8(name, patch="+x"):
    return _read(name, SimpleNamespace(type="file", decoded_content=b"\xff\xfe\x00a"), patch)


def _github_error(name, patch="+x"):
    return _read(name, GithubException(502, {}, {}), patch)


def _over_the_limit(name, patch="+x"):
    names = [f"notes{i}.txt" for i in range(200)] + [name]
    return _collect(names, SimpleNamespace(type="file", decoded_content=b"a"), patch)[-1]


def _read(name, answer, patch):
    return _collect([name], answer, patch)[0]


def _collect(names, answer, patch):
    repo = MagicMock()
    repo.get_contents.side_effect = lambda *_a, **_k: _give(answer)
    files = [SimpleNamespace(filename=n, patch=patch, status="modified") for n in names]
    return diff._collect_changed_files(repo, files, "sha")  # pylint: disable=protected-access


def _give(answer):
    if isinstance(answer, Exception):
        raise answer
    return answer


_CAUSES = pytest.mark.parametrize("unread", [_too_big, _not_utf8, _github_error, _over_the_limit])


@_CAUSES
@pytest.mark.parametrize("name", _ABSENT)
def test_a_language_the_image_has_no_analyzer_for_does_not_block(unread, name):
    got = unread(name)
    assert (got.content, got.fetch_failed, got.uncovered_language) == ("", False, _ABSENT[name])


@_CAUSES
@pytest.mark.parametrize("name", _PRESENT)
def test_a_language_the_image_promises_to_analyze_still_blocks(unread, name):
    """조달하기로 한 도구가 지금 없더라도 막는다 — 부재는 배포 회귀다."""
    got = unread(name)
    assert (got.content, got.fetch_failed, got.uncovered_language) == ("", True, None)


@_CAUSES
@pytest.mark.parametrize("name, incomplete", [("web/site.css", False), ("src/a.py", True)])
async def test_the_whole_run_is_incomplete_only_for_a_language_we_analyze(unread, name, incomplete):
    """게이트가 보는 값까지 — 실행 전체의 «정적 분석 미완료» 다. AI 리뷰의 diff 절단은 따로 막는다."""
    _results, got = await pipeline._run_static_with_timeout([unread(name)])  # pylint: disable=protected-access
    assert got is incomplete


@_CAUSES
@pytest.mark.parametrize("name", _ABSENT)
def test_a_file_nobody_saw_blocks(unread, name):
    """글도 diff 도 없으면 분석기도 AI 도 보지 못한 것이다 — 분석기가 없는 언어라도 막는다(예: UTF-16 `.ps1`)."""
    got = unread(name, patch="")
    assert (got.content, got.fetch_failed, got.uncovered_language) == ("", True, None)


_BUMP = "@@ -1 +1 @@\n-Subproject commit " + "a" * 40 + "\n+Subproject commit " + "b" * 40


@pytest.mark.parametrize("patch, blocked", [
    (_BUMP, True),
    ("@@ -0,0 +1 @@\n+Subproject commit " + "b" * 40, True),
    ("@@ -1 +1,2 @@\n a{}\n+/* Subproject commit */", False),
], ids=["bumped", "added", "a-stylesheet-that-mentions-it"])
@pytest.mark.parametrize("name", ["vendor/normalize.css", "vendor/highlight.php"])
@pytest.mark.parametrize("position", ["error", "after-an-outage", "over-the-limit"])
def test_a_submodule_named_like_a_file_blocks_even_unread(position, name, patch, blocked):
    """서브모듈의 코드는 이 리포 밖에 있다 — GitHub 에 묻지 못했어도 diff 로 알아보고 막는다."""
    before = {"error": 0, "after-an-outage": 2, "over-the-limit": 200}[position]
    answer = SimpleNamespace(type="file", decoded_content=b"a") if before == 200 else GithubException(502, {}, {})
    repo = MagicMock()
    repo.get_contents.side_effect = lambda *_a, **_k: _give(answer)
    files = [SimpleNamespace(filename=f"notes{i}.txt", patch="+x", status="modified") for i in range(before)]
    files.append(SimpleNamespace(filename=name, patch=patch, status="modified"))
    got = diff._collect_changed_files(repo, files, "sha")[-1]  # pylint: disable=protected-access
    assert got.fetch_failed is blocked
    assert bool(got.uncovered_language) is not blocked


# witness-corpus: 조달 목록에 없지만 자가 호스팅이 직접 깔 수 있는 도구 — 목록만 보면 «분석기 없음» 으로 잘못 센다
_SELF_INSTALLED = {"cargo": "src/lib.rs", "phpstan": "web/index.php", "stylelint": "web/site.css", "htmlhint": "web/index.html",
                   "dart": "app/main.dart", "buf": "api/a.proto"}


@_CAUSES
@pytest.mark.parametrize("tool", _SELF_INSTALLED)
def test_an_analyzer_installed_by_a_self_hoster_still_blocks(monkeypatch, unread, tool):
    """이미지에 없는 도구를 직접 깐 서버에서는 읽었으면 검사했을 파일이다 — 전처럼 막는다."""
    monkeypatch.setattr(shutil, "which", lambda name, *_a, **_k: f"/usr/bin/{tool}" if name == tool else None)
    got = unread(_SELF_INSTALLED[tool])
    assert (got.fetch_failed, got.uncovered_language) == (True, None)


@pytest.mark.parametrize("name", [*_ABSENT, *_PRESENT])
def test_the_answer_agrees_with_a_file_that_was_read(name):
    """대조 — 같은 이름의 작은 파일을 실제로 분석했을 때의 «미커버» 와 같은 답이다."""
    language = _ABSENT.get(name)
    if language is None:
        assert not static.analyze_file(name, "x\n").uncovered_language
        return
    read = static.analyze_file(name, "x\n")
    assert (read.uncovered_language, read.incomplete) == (language, False)
