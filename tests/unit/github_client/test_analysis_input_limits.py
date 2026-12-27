"""한 번의 분석이 GitHub 에서 읽는 파일의 수와 크기에는 상한이 있다 — 넘은 파일은 «미분석» 으로 남는다.
One analysis reads a bounded number and size of files; whatever is over the limit stays marked as unanalyzed.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from github import GithubException
from github.ContentFile import ContentFile

from src.github_client import diff


def _files(*names, status="modified"):
    return [SimpleNamespace(filename=n, patch=f"+{n}", status=status) for n in names]


def _collect(files, sizes=None, default=1):
    """`sizes` = 이름 → 바이트 수. `(결과, 물은 이름들)` 을 돌려준다."""
    sizes, asked = sizes or {}, []

    def get_contents(name, ref):
        asked.append(name)
        return SimpleNamespace(type="file", decoded_content=b"a" * sizes.get(name, default))

    repo = MagicMock()
    repo.get_contents.side_effect = get_contents
    return diff._collect_changed_files(repo, files, "sha"), asked


def test_files_past_the_count_limit_are_not_read():
    """200개까지 읽고, 나머지는 묻지 않고 미분석으로 남긴다. 순서 · 이름 · patch 는 그대로다."""
    names = [f"m{i}.py" for i in range(203)]
    got, asked = _collect(_files(*names))
    assert asked == names[:200]
    assert [c.filename for c in got] == names
    assert [c.fetch_failed for c in got] == [False] * 200 + [True] * 3
    assert (got[200].content, got[200].patch) == ("", "+m200.py")


def test_exactly_the_count_limit_is_read_in_full():
    got, asked = _collect(_files(*[f"m{i}.py" for i in range(200)]))
    assert len(asked) == 200
    assert not any(c.fetch_failed for c in got)


def test_deleted_files_are_neither_read_nor_counted():
    """지운 파일은 읽을 글이 없다 — 묻지 않고, 상한에 넣지 않고, 미분석도 아니다."""
    got, asked = _collect(_files(*[f"d{i}.py" for i in range(300)], status="removed") + _files("a.py"))
    assert asked == ["a.py"]
    assert not any(c.fetch_failed for c in got)
    assert (got[0].content, got[0].patch, got[-1].content) == ("", "+d0.py", "a")


def test_deleted_files_stay_normal_after_the_limit_or_an_outage():
    files = _files(*[f"m{i}.py" for i in range(200)]) + _files("late.py") + _files("gone.py", status="removed")
    assert [c.fetch_failed for c in _collect(files)[0][-2:]] == [True, False]
    repo = MagicMock()
    repo.get_contents.side_effect = GithubException(500, {}, {})
    got = diff._collect_changed_files(repo, _files("a.py", "b.py", "c.py") + _files("gone.py", status="removed"), "sha")
    assert [c.fetch_failed for c in got] == [True, True, True, False]


@pytest.mark.parametrize("name, size, content, failed, uncovered", [
    ("a.py", 512 * 1024, 512 * 1024, False, None),
    ("a.py", 512 * 1024 + 1, 0, True, None),
    ("package-lock.json", 512 * 1024 + 1, 0, False, None),
    ("logo.png", 512 * 1024 + 1, 0, False, None),
], ids=["상한", "넘은 소스", "넘은 잠금 파일", "넘은 그림"])
def test_a_file_past_the_size_limit_is_not_analyzed(name, size, content, failed, uncovered):
    """너무 큰 소스는 미분석이다. 분석기가 없는 파일은 커도 막지 않는다."""
    (got,), _ = _collect(_files(name), {name: size})
    assert (len(got.content), got.fetch_failed, got.uncovered_language) == (content, failed, uncovered)


@pytest.mark.parametrize("name, failed", [
    ("bin/tool", True), (".profile-x", True), ("bin/logo.png", False), ("package-lock.json", False), ("LICENSE.md", False),
])
def test_a_file_github_did_not_send_is_unanalyzed_when_its_kind_is_unknown(name, failed):
    """1MB 를 넘으면 GitHub 이 내용을 싣지 않는다 — 확장자도 없으면 무엇인지 보지 못했으므로 미분석이다."""
    entry = ContentFile(MagicMock(), {}, {"type": "file", "encoding": "none", "content": "", "size": 1_500_000},
                        completed=True)
    repo = MagicMock()
    repo.get_contents.return_value = entry
    (got,) = diff._collect_changed_files(repo, _files(name), "sha")
    assert (got.content, got.fetch_failed) == ("", failed)


@pytest.mark.parametrize("path", ["/usr/bin/env ", "/" + "a" * 400 + "/"], ids=["짧은 첫 줄", "긴 첫 줄"])
def test_a_large_script_is_recognized_by_its_whole_first_line(path):
    """확장자가 없으면 첫 줄로 언어를 안다 — 첫 줄이 길어도 끝까지 본다."""
    repo = MagicMock()
    repo.get_contents.return_value = SimpleNamespace(
        type="file", decoded_content=f"#!{path}python3\n".encode() + b"a" * (600 * 1024))
    (got,) = diff._collect_changed_files(repo, _files("bin/run"), "sha")
    assert (got.content, got.fetch_failed) == ("", True)


def test_deleted_files_do_not_break_a_run_of_failures():
    """지운 파일은 묻지 않으므로 «잇달아 실패» 를 끊지 않는다."""
    repo = MagicMock()
    repo.get_contents.side_effect = GithubException(500, {}, {})
    files = _files("a.py") + _files("gone.py", status="removed") + _files("b.py", "c.py")
    got = diff._collect_changed_files(repo, files, "sha")
    assert repo.get_contents.call_count == 2
    assert [c.fetch_failed for c in got] == [True, False, True, True]


def test_one_large_file_does_not_stop_the_rest():
    got, asked = _collect(_files("big.py", "a.py"), {"big.py": 600 * 1024})
    assert asked == ["big.py", "a.py"]
    assert [c.fetch_failed for c in got] == [True, False]


def test_reading_stops_once_the_total_reaches_its_limit():
    """읽은 합이 10MB 에 이르면 남은 파일은 묻지 않는다 — 500KB 짜리 21개째에서 넘는다."""
    names = [f"m{i}.py" for i in range(25)]
    got, asked = _collect(_files(*names), default=500 * 1024)
    assert asked == names[:21]
    assert [c.fetch_failed for c in got] == [False] * 21 + [True] * 4


def test_a_discarded_large_file_still_counts_toward_the_total():
    """버린 파일도 받은 것이다 — 큰 파일만 이어져도 합의 상한에서 멈춘다."""
    names = [f"m{i}.py" for i in range(20)]
    _, asked = _collect(_files(*names), default=1000 * 1024)
    assert asked == names[:11]


def test_the_limit_is_logged_once(caplog):
    with caplog.at_level("WARNING", logger="src.github_client.diff"):
        _collect(_files(*[f"m{i}.py" for i in range(205)]))
    assert [r.getMessage() for r in caplog.records if "상한" in r.getMessage()] == [
        "분석할 파일의 상한에 이르러 남은 파일 5개를 읽지 않았다"]
