"""게시 전 검사의 fail-closed 갈래 — 갈래마다 «지우면 막힘이 통과로 뒤집히는» 입력 (원장 #1940 M03 P1-15).
The publish scan's fail-closed branches: for each, an input whose denial flips to ALLOW when the branch is removed.

분기 커버리지로 보니 시험이 닿지 않는 fail-closed 갈래(본문 · 경로를 못 읽거나 못 푸는 자리, 모르는 gh 무리, 잘못된 훅 입력)는
지워도 시험이 전부 초록이었다. 갈래마다 그 갈래만 막는 입력을 심는다 — 다른 갈래가 대신 막지 않도록, 갈래를 지우면 검사가
읽게 될 «깨끗한» 파일을 일부러 둔다(지우면 그 파일을 재고 통과한다 · 뮤턴트로 쟀다).
"""
import io
import json
import sys

import pytest

from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook, _reason, scan


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    return tmp_path


def test_an_api_field_flag_without_a_value_is_unread(work, monkeypatch, capsys):
    """🔴 `gh api … -f` 처럼 값이 빠진 필드 플래그는 다른 명령이 덧붙인 글이 게시될 수 있다 — 못 잰 것으로 막는다."""
    assert _denied(_hook(monkeypatch, capsys, "gh api repos/o/r/issues/1/comments -f", work))
    assert not _denied(_hook(monkeypatch, capsys, "gh api repos/o/r/issues/1/comments -f body=clean", work))


def test_a_backtick_body_path_is_unread(work, monkeypatch, capsys):
    """🔴 본문 경로의 백틱은 bash 가 명령으로 돌려 그 출력이 경로가 된다 — 글자 그대로의 이름(`` `x` ``)을 재면 엉뚱한 파일이다.
    글자 그대로 그 이름인 깨끗한 파일을 둔다: 갈래를 지우면 그것을 재고 통과한다."""
    (work / "`x`").write_text("clean\n", encoding="utf-8")
    assert _denied(_hook(monkeypatch, capsys, "gh pr comment 1 --body-file `x`", work))


def test_a_path_git_bash_cannot_place_is_unread(work, monkeypatch, capsys):
    """🔴 Git Bash 가 어디를 여는지 모르는 경로(`git_bash_to_windows` → None)는 다른 자리의 파일을 재지 않고 막는다."""
    monkeypatch.setattr(scan, "git_bash_to_windows", lambda path: None)
    assert _denied(_hook(monkeypatch, capsys, "gh pr comment 1 --body-file clean.md", work))


def test_stdin_from_another_descriptor_is_unread(work, monkeypatch, capsys):
    """🔴 `<&3` 의 stdin 은 다른 서술자에서 온다 — `3` 이라는 파일이 아니다. 그 이름의 깨끗한 파일을 두어도 막는다."""
    (work / "3").write_text("clean\n", encoding="utf-8")
    assert _denied(_hook(monkeypatch, capsys, "gh pr comment 1 --body-file - <&3", work))


def test_an_unreadable_stdin_file_is_unread(work, monkeypatch, capsys):
    """🔴 `<` 로 넘긴 본문 파일을 못 읽으면(없음) 못 잰 것이다 — 게시 직전에 생길 수 있다."""
    assert _denied(_hook(monkeypatch, capsys, "gh pr comment 1 --body-file - < missing.md", work))
    assert not _denied(_hook(monkeypatch, capsys, "gh pr comment 1 --body-file - < clean.md", work))


def test_a_body_file_flag_without_a_value_is_unread(work, monkeypatch, capsys):
    """🔴 값이 빠진 `--body-file`(맨 끝)은 다른 명령이 덧붙인 파일이 게시될 수 있다 — 막는다."""
    assert _denied(_hook(monkeypatch, capsys, "gh pr create --title t --body-file", work))
    assert not _denied(_hook(monkeypatch, capsys, "gh pr create --title t --body-file clean.md", work))


# witness-corpus: 읽기 전용 목록에 없는 gh 무리 — 쓰기일 수 있어 본문을 잰다(목록에 넣지 않았다)
_UNLISTED_GH_GROUPS = ["variable set NAME --body", "secret set NAME --body", "project item-edit --text"]


@pytest.mark.parametrize("call", _UNLISTED_GH_GROUPS)
def test_an_unlisted_gh_group_is_measured_as_a_write(call, work, monkeypatch, capsys):
    """🔴 읽기 전용 목록에 없는 gh 무리는 쓰기로 보고 글을 잰다 — 모르는 무리를 읽기로 보면 꼴이 든 글이 지나간다."""
    command = f"gh {call} \"{_PLANTED['github-token']}\""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


def test_a_command_that_is_not_text_is_denied(work, monkeypatch, capsys):
    """🔴 훅 입력의 명령이 글자가 아니면 판정 불가로 막는다 — 판정 함수에 넘기면 훅이 죽고, 죽은 훅은 하네스가 통과시킨다."""
    payload = {"tool_name": "Bash", "tool_input": {"command": 123}, "cwd": str(work)}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert scan.main(["--hook"]) == 0
    assert _denied(json.loads(capsys.readouterr().out))


def test_a_git_directory_option_value_is_not_the_subcommand(work, monkeypatch, capsys):
    """🔴 `git -C 폴더` 의 폴더 이름은 하위 명령이 아니다 — 폴더 이름이 읽기 명령(`status`)이어도 뒤의 `checkout` 이 본문을
    다시 쓴다. 이름을 하위 명령으로 읽으면 «쓰지 않는 git» 으로 보고 통과한다."""
    command = "git -C status checkout HEAD -- clean.md && gh pr comment 1 --body-file clean.md"
    assert _denied(_hook(monkeypatch, capsys, command, work))


_TOKEN = _PLANTED["github-token"].split()[-1]


# 실측(이 PR 이 찾음): 따옴표 · 이스케이프를 벗겨 조각이 이어지면 명령 글자에는 없던 꼴이 생긴다 — bash 는 이은 값을 게시한다.
# 예전 검사는 «글자 그대로의 값은 명령 글자에서 이미 쟀다» 고 보고 홈 경로만 다시 재 다섯 꼴을 모두 통과시켰다.
# Measured: removing quotes/escapes joins pieces into a shape the command text lacks; bash posts the joined value.
@pytest.mark.parametrize("command", [
    pytest.param(f"gh pr comment 1 --body-file - <<< {_TOKEN[:12]}\\{_TOKEN[12:]}", id="here-string-escape"),
    pytest.param(f"gh pr comment 1 --body-file - <<< {_TOKEN[:12]}'{_TOKEN[12:20]}'{_TOKEN[20:]}",
                 id="here-string-quote-split"),
    pytest.param(f"gh pr comment 1 --body {_TOKEN[:12]}\\{_TOKEN[12:]}", id="inline-escape"),
    pytest.param(f"gh pr comment 1 --body {_TOKEN[:12]}'{_TOKEN[12:20]}'{_TOKEN[20:]}", id="inline-single-quote-split"),
    pytest.param(f"gh pr comment 1 --body \"{_TOKEN[:12]}\"\"{_TOKEN[12:]}\"", id="inline-double-quote-pieces"),
    # 붙여 쓴 짧은 플래그 — 명령 글자에서는 `b` 와 토큰 사이에 경계가 없다(main 도 통과시켰다)
    # a short flag glued to the value: no boundary between `b` and the token in the command text (main passed it too)
    pytest.param(f"gh pr comment 1 -b{_TOKEN}", id="glued-short-flag"),
    pytest.param(f"gh issue create -t x -b{_TOKEN}", id="glued-short-flag-issue"),
])
def test_a_secret_joined_by_quote_or_escape_removal_is_measured(command, work, monkeypatch, capsys):
    """🔴 따옴표 · 이스케이프로 쪼갠 비밀값은 bash 가 이어 붙여 게시한다 — 게시될(이은) 값을 모든 꼴로 잰다. 안내의 개수는
    한 번만 센다(명령 글자에 그대로 있는 값은 거기서 쟀다)."""
    result = _hook(monkeypatch, capsys, command, work)
    assert _denied(result) and "github-token 1" in _reason(result), command


@pytest.mark.parametrize("command", [
    pytest.param("gh pr comment 1 --body-file - <<< clean\\ body", id="here-string-escaped-space"),
    pytest.param("gh pr comment 1 --body-file - <<< 'clean body'", id="here-string-quoted"),
    pytest.param("gh pr comment 1 --body 'it'\\''s clean'", id="inline-quote-dance"),
    pytest.param("gh pr comment 1 --body \"clean\"\" body\"", id="inline-double-quote-pieces"),
])
def test_quoted_or_escaped_clean_values_pass(command, work, monkeypatch, capsys):
    """대조군 — 따옴표 · 이스케이프가 든 깨끗한 값은 통과한다(모든 꼴로 재도 오탐이 없다)."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


# --- 판정 전체 경로에서는 앞단의 층이 먼저 막는 갈래 — 함수 계약으로 단언한다(앞단이 바뀌면 이 갈래가 마지막 방어다) ----------
# Branches an earlier layer masks on the full path: pinned as function contracts (the last line of defence if that layer moves).

def test_resolve_never_resolves_substitution_text(tmp_path):
    """🔴 `_resolve` 는 명령 치환 글자(`$(` · 백틱)가 든 경로를 풀지 않는다 — 판정 경로에서는 치환 감지 층이 먼저 막는다."""
    (tmp_path / "`x`").write_text("clean\n", encoding="utf-8")
    assert scan._resolve("`x`", {}, tmp_path, "bash") is None
    assert scan._resolve("$(echo clean.md)", {}, tmp_path, "bash") is None
    assert scan._resolve("clean.md", {}, tmp_path, "bash") is not None  # 대조군 / control


def test_a_duplicated_descriptor_is_never_read_as_a_file(tmp_path):
    """🔴 `<&3` 출처는 `3` 이라는 파일로 재지 않는다 — 판정 경로에서는 gh 호출 범위가 `&` 에서 잘려 낱말 없는 `<` 로 막힌다."""
    (tmp_path / "3").write_text("clean\n", encoding="utf-8")
    counts, unread = {}, []
    scan._measure_stdin("pr comment 1 --body-file - <&3", "", {}, {}, tmp_path, counts, unread)
    assert unread and not counts
    counts, unread = {}, []
    scan._measure_stdin("pr comment 1 --body-file - < 3", "", {}, {}, tmp_path, counts, unread)
    assert not unread  # 대조군 — 같은 이름의 `<` 파일은 잰다 / control: the same name as a `<` file is measured


def test_an_escaped_character_in_a_body_path_is_unescaped(work, monkeypatch, capsys):
    """🔴 본문 경로의 이스케이프(`dirty\\.md`)는 bash 가 푼 이름(`dirty.md`)의 파일을 잰다 — 꼴이 들었으면 막는다."""
    assert _denied(_hook(monkeypatch, capsys, "gh pr comment 1 --body-file dirty\\.md", work))
    assert not _denied(_hook(monkeypatch, capsys, "gh pr comment 1 --body-file clean\\.md", work))
