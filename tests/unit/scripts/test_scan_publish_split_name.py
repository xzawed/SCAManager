"""게시 전 검사 — 따옴표 · 이스케이프로 쪼갠 gh 이름 (원장 #1963 N01 — 상세는 작성자 메모).
Publish scan: a gh name split by quotes or escapes still runs gh.

셸은 `g""h` · `g''h` · `g\\h` 를 gh 로 돌린다. «gh 낱말이 없으면 게시가 아니다» 의 지름길은 따옴표 · 이스케이프를 걷은
글자로 판정한다 — 거기서 gh 낱말이 생기면 알아보지 못한 꼴이라 못 잰 것이다.
"""
import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook, _reason

_SPLIT = "쪼갠 gh 이름"


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("tool", ["Bash", "Monitor"])
@pytest.mark.parametrize("command", [
    pytest.param('g""h pr comment 1 --body-file dirty.md', id="empty-double-quotes"),
    pytest.param("g''h pr comment 1 --body-file dirty.md", id="empty-single-quotes"),
    pytest.param("g\\h pr comment 1 --body-file dirty.md", id="backslash"),
    pytest.param("$'g'h pr comment 1 --body-file dirty.md", id="ansi-c-quote"),
    pytest.param("g``h pr comment 1 --body-file dirty.md", id="empty-backtick-substitution"),
    pytest.param("g$''h pr comment 1 --body-file dirty.md", id="empty-ansi-c-quote"),
    pytest.param('g$""h pr comment 1 --body-file dirty.md', id="empty-locale-quote"),
    pytest.param('"g"h api repos/o/r/issues/1/comments -F body=@dirty.md', id="quoted-first-letter"),
])
def test_a_gh_name_split_by_quotes_or_escapes_is_not_passed(command, tool, work, monkeypatch, capsys):
    """🔴 따옴표 · 이스케이프를 걷으면 gh 다 — «gh 낱말 없음» 으로 지나가지 않고 못 잰 것으로 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command
    _counts, unread = scan.judge_command(command, str(work), "bash")
    assert any(_SPLIT in note for note in unread), unread


@pytest.mark.parametrize("command", [
    pytest.param('g""h pr create -F dirty.md -R o/gh', id="a-gh-word-elsewhere"),
    pytest.param('gh auth status && g""h pr create -F dirty.md', id="a-recognised-call-beside-it"),
])
def test_a_split_name_is_found_word_by_word(command, work, monkeypatch, capsys):
    """🔴 명령 어딘가에 gh 낱말이 있어도, 걷어야만 gh 가 되는 낱말이 있으면 그 이름을 못 잰 것으로 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command
    _counts, unread = scan.judge_command(command, str(work), "bash")
    assert any(_SPLIT in note for note in unread), unread


def test_a_name_joined_by_a_line_continuation_is_a_call(work, monkeypatch, capsys):
    """🔴 `g\\` + 줄바꿈 + `h` 는 bash 가 이어 gh 다 — 호출로 읽어 본문을 잰다."""
    result = _hook(monkeypatch, capsys, "g\\\nh pr create -F dirty.md", work)
    assert _denied(result) and "github-token 1" in _reason(result), result


@pytest.mark.parametrize("command", [
    pytest.param('g""h pr comment 1 --body-file dirty.md', id="ascii-quotes"),
    pytest.param("g‘’h pr comment 1 --body-file dirty.md", id="smart-single-quotes"),
    pytest.param("g“”h pr comment 1 --body-file dirty.md", id="smart-double-quotes"),
])
def test_a_split_name_in_powershell_is_refused_too(command, work, monkeypatch, capsys):
    """🔴 PowerShell 도구도 쪼갠 이름을 gh 로 본다(스마트 따옴표도 PowerShell 의 따옴표다) — 통째로 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool="PowerShell")), command


@pytest.mark.parametrize("command", [
    pytest.param("git status --short", id="no-gh"),
    pytest.param('echo "g h"', id="separated-letters"),
    pytest.param('git log --grep=a"g"h', id="gh-glued-to-a-word"),
])
def test_commands_without_a_gh_name_pass(command, work, monkeypatch, capsys):
    """대조군 — 걷어도 gh 낱말이 생기지 않으면 게시가 아니다."""
    assert _hook(monkeypatch, capsys, command, work, tool="Monitor") is None
    assert scan.judge_command(command, str(work), "bash") == ({}, [])
