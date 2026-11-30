"""게시 전 검사 — PowerShell 이 gh 에 넘기는 인자를 그 판대로 읽는다 (원장 #1963 N01 P1-2 — 상세는 작성자 메모).
Publish scan: read the arguments PowerShell passes to gh the way PowerShell 5.1 and 7 actually pass them.

낱말 나누기 · 따옴표 · 백틱은 5.1 · 7 실측대로 셈하고, Windows PowerShell 5.1 이 gh 에 다르게 넘기는 인자(gh 가 다시
나눈다)는 못 잰 것으로 막는다.
"""
import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook, _reason

_EP = "gh api repos/o/r/issues/1/comments"


def _assert_resplit(command, work, monkeypatch, capsys):
    """훅이 막고, 그 사유가 «gh 가 다시 나눈다» 다 — 거부 문구는 사유를 다 싣지 않아 판정 함수로 확인한다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool="PowerShell")), command
    _counts, unread = scan.judge_command(command, str(work), "powershell")
    assert any("gh 가 다시 나눈다" in note for note in unread), unread


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    for name in ("dirty.md", "sub/dirty.md", "it's.md", "my dirty.md"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(("text", "words"), [
    pytest.param('-F body="@./f.md"', ["-F", "body=@./f.md"], id="double-quoted-piece"),
    pytest.param('-F k[a" b]=@f.md"', ["-F", "k[a b]=@f.md"], id="space-inside-a-mid-word-quote"),
    pytest.param("k[a` b]=@f.md", ["k[a b]=@f.md"], id="backtick-space"),
    pytest.param('"dir"ty.md', ["dir", "ty.md"], id="quote-led-word-ends-at-its-quote"),
    pytest.param("\"a\"'b'", ["a", "b"], id="quote-led-word-then-another-quote"),
    pytest.param("x'it''s.md'", ["xit's.md"], id="doubled-single-quote-mid-word"),
    pytest.param("'it''s.md'", ["it's.md"], id="doubled-single-quote-in-a-quote-led-word"),
    pytest.param('a"b""c"', ['ab"c'], id="doubled-double-quote"),
    pytest.param("a`nb", ["a\nb"], id="backtick-special-character"),
    pytest.param("dirty`.md", ["dirty.md"], id="backtick-ordinary-character"),
    pytest.param("'say \"hi\"'", ['say "hi"'], id="double-quote-inside-single-quotes"),
    pytest.param("“@f.md” ‘x’", ["@f.md", "x"], id="smart-quotes"),
    pytest.param("k[a“ b]=@f.md”", ["k[a b]=@f.md"], id="smart-quote-mid-word-with-space"),
    pytest.param("''", [""], id="empty-quoted-word"),
    pytest.param("x,y", ["x,y"], id="comma-stays-in-the-word"),
    pytest.param('"open', None, id="unclosed-quote"),
    pytest.param("ab`", None, id="trailing-backtick-continues-the-line"),
])
def test_powershell_words_match_what_powershell_passes(text, words):
    """함수 계약 — PowerShell 5.1 · 7 이 네이티브 명령에 넘긴 인자(실측)와 같다."""
    assert scan._powershell_words(text) == words


@pytest.mark.parametrize("command", [
    pytest.param(f'{_EP} -F body="@./dirty.md"', id="double-quoted-field-file"),
    pytest.param(f"{_EP} -F body='@./dirty.md'", id="single-quoted-field-file"),
    pytest.param(f'{_EP} --field body="@./dirty.md"', id="long-field-flag"),
    pytest.param(f'{_EP} -F body="@sub/dirty.md"', id="field-file-in-a-folder"),
    pytest.param(f'{_EP} -F k[a" b]=@dirty.md"', id="space-inside-a-mid-word-quote"),
    pytest.param('gh pr comment 1 --body-file="dirty.md"', id="quoted-body-file-value"),
    pytest.param('gh pr comment 1 --body-file dir"ty.md"', id="quoted-piece-inside-a-path"),
    pytest.param("gh pr comment 1 --body-file dirty`.md", id="backtick-escaped-character-in-a-path"),
    pytest.param("gh pr comment 1 --body-file 'it''s.md'", id="doubled-single-quote-in-a-path"),
    pytest.param("gh pr comment 1 --body-file my` dirty.md", id="backtick-space-in-a-path"),
    pytest.param("gh pr comment 1 --body-file “dirty.md”", id="smart-double-quotes"),
    pytest.param("gh pr comment 1 --body-file ‘dirty.md’", id="smart-single-quotes"),
    pytest.param("gh pr comment 1 --body-file my“ dirty.md”", id="smart-quote-with-space-mid-word"),
])
def test_quoted_files_are_read_the_way_powershell_passes_them(command, work, monkeypatch, capsys):
    """🔴 PowerShell 이 넘기는 값대로 파일을 읽어 잰다 — 비밀값이 있으면 개수로 막는다."""
    result = _hook(monkeypatch, capsys, command, work, tool="PowerShell")
    assert _denied(result) and "github-token 1" in _reason(result), result


@pytest.mark.parametrize("command", [
    pytest.param(f"{_EP} -H 'x:a\"b' 'c\" -F body=@dirty.md'", id="double-quote-reveals-a-flag"),
    pytest.param(f"{_EP} -H 'x: a\\' ' -F body=@dirty.md'", id="trailing-backslash-reveals-a-flag"),
    pytest.param(f"{_EP} -H '' -f -F body=@dirty.md", id="empty-argument-shifts-the-flags"),
    pytest.param(f"{_EP} -f --% a=b; -F body=@dirty.md", id="stop-parsing-passes-the-separator"),
    # 보이는 인자로는 읽기(GET)다 — 다시 나눈 인자가 쓰기로 바꾼다(읽기 지름길보다 먼저 잰다)
    pytest.param("gh api repos/o/r/issues -H 'x:a\"b' 'c\" -X POST -F body=@dirty.md'", id="read-turned-into-a-write"),
    pytest.param('gh pr comment 1 --body-file clean.md --repo "own`"er/x"', id="backtick-escaped-double-quote"),
])
def test_arguments_windows_powershell_resplits_are_not_measured(command, work, monkeypatch, capsys):
    """🔴 Windows PowerShell 5.1 은 큰따옴표 · 빈 인자 · 공백과 끝 백슬래시를, `--%` 뒤는 두 판 모두 그대로 넘긴다(실측) —
    gh 가 다시 나눈 인자는 이 검사가 본 것과 다르다. 못 잰 것으로 막는다."""
    _assert_resplit(command, work, monkeypatch, capsys)


def test_a_read_with_a_double_quote_is_blocked_by_decision(work, monkeypatch, capsys):
    """결정(fail-closed) — 읽기만 하는 호출도 큰따옴표가 든 인자는 막는다(jq 식 등). 5.1 에서 다시 나뉜 인자가 쓰기로 바꿀 수
    있다. 비용: PowerShell 도구에서 큰따옴표가 든 jq 식은 Bash 도구로 돌리거나 작은따옴표 식으로 적는다."""
    _assert_resplit("gh pr view 1 --json title --jq '.title | \"x\"'", work, monkeypatch, capsys)


@pytest.mark.parametrize("command", [
    pytest.param(f'{_EP} -F body="@./clean.md"', id="clean-field-file"),
    pytest.param("gh pr comment 1 --body \"it's fine\"", id="apostrophe-inside-double-quotes"),
    pytest.param("gh pr comment 1 --body 'it''s fine'", id="doubled-single-quote"),
    pytest.param("gh pr comment 1 --body-file clean.md --repo 'own\\er/x'", id="backslash-without-a-space"),
    pytest.param("gh pr view 1 --json title --jq '.title'", id="read-without-a-double-quote"),
])
def test_clean_and_literal_quotes_pass(command, work, monkeypatch, capsys):
    """대조군 — 깨끗한 파일 · 큰따옴표 없는 값 · 공백 없는 백슬래시는 그대로 통과한다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work, tool="PowerShell")), command
