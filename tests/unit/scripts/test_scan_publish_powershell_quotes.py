"""게시 전 검사 — PowerShell 이 gh 에 넘기는 인자를 그 판대로 읽는다 (원장 #1963 N01 P1-2 — 상세는 작성자 메모).
Publish scan: read the arguments PowerShell passes to gh the way PowerShell 5.1 and 7 actually pass them.

단순한 꼴(ASCII 따옴표 · 맨낱말)은 5.1 · 7 실측대로 나눠 재고, 이 모델이 PowerShell 대로 읽지 못하는 꼴과 Windows
PowerShell 5.1 이 gh 에 다르게 넘기는 인자(gh 가 다시 나눈다)는 못 잰 것으로 막는다.
"""
import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook, _reason

_EP = "gh api repos/o/r/issues/1/comments"
_UNMODELLED = "PowerShell 이 이 검사와 다르게 읽는 꼴"
_RESPLIT = "gh 가 다시 나눈다"


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    for name in ("dirty.md", "sub/dirty.md", "it's.md"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    return tmp_path


def _assert_unread(command, work, monkeypatch, capsys, reason):
    """훅이 막고, 그 사유가 reason 이다 — 거부 문구는 사유를 다 싣지 않아 판정 함수로 확인한다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool="PowerShell")), command
    _counts, unread = scan.judge_command(command, str(work), "powershell")
    assert any(reason in note for note in unread), unread


@pytest.mark.parametrize(("text", "words"), [
    pytest.param('-F body="@./f.md"', ["-F", "body=@./f.md"], id="double-quoted-piece"),
    pytest.param('-F k[a" b]=@f.md"', ["-F", "k[a b]=@f.md"], id="space-inside-a-mid-word-quote"),
    pytest.param('"dir"ty.md', ["dir", "ty.md"], id="quote-led-word-ends-at-its-quote"),
    pytest.param("\"a\"'b'", ["a", "b"], id="quote-led-word-then-another-quote"),
    pytest.param("x'it''s.md'", ["xit's.md"], id="doubled-single-quote-mid-word"),
    pytest.param("'it''s.md'", ["it's.md"], id="doubled-single-quote-in-a-quote-led-word"),
    pytest.param('a"b""c"', ['ab"c'], id="doubled-double-quote"),
    pytest.param("'say \"hi\"'", ['say "hi"'], id="double-quote-inside-single-quotes"),
    pytest.param("''", [""], id="empty-quoted-word"),
    pytest.param("x,y", ["x,y"], id="comma-stays-in-the-word"),
    pytest.param('"open', None, id="unclosed-quote"),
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
    pytest.param("gh pr comment 1 --body-file 'it''s.md'", id="doubled-single-quote-in-a-path"),
    # `\`+줄바꿈은 bash 의 줄 이음이다 — PowerShell 에서는 두 줄이 두 명령이라 둘째 호출을 따로 잰다(여러 줄이라 못 잰
    # 것이기도 하다 — 둘째 호출의 꼴까지 센다)
    pytest.param("gh pr view 1\\\ngh issue comment 1 -F dirty.md", id="backslash-newline-is-two-commands"),
])
def test_quoted_files_are_read_the_way_powershell_passes_them(command, work, monkeypatch, capsys):
    """🔴 PowerShell 이 넘기는 값대로 파일을 읽어 잰다 — 비밀값이 있으면 개수로 막는다."""
    result = _hook(monkeypatch, capsys, command, work, tool="PowerShell")
    assert _denied(result) and "github-token 1" in _reason(result), result


@pytest.mark.parametrize("command", [
    pytest.param("gh pr comment 1 --body-file dirty`.md", id="backtick"),
    pytest.param("gh pr comment 1 --body-file `$`.md", id="backtick-after-an-allowed-backtick-dollar"),
    pytest.param('gh issue comment 1 "`u{2D}F" dirty.md', id="backtick-unicode-escape"),
    pytest.param("gh issue comment 1 `\r\n-F dirty.md", id="backtick-line-continuation"),
    pytest.param("gh pr comment 1 --body-file “dirty.md”", id="smart-double-quotes"),
    pytest.param("gh pr comment 1 --body-file ‘dirty.md’", id="smart-single-quotes"),
    pytest.param("gh release create v1 -n\x1c dirty.md", id="control-character"),
    pytest.param("gh pr view 1\rgh issue comment 1 -F dirty.md", id="lone-carriage-return"),
    pytest.param("gh pr comment 1 --body-file dirty.md", id="non-ascii-space"),
    pytest.param("gh issue comment 1 <#c#>-F dirty.md", id="block-comment"),
    pytest.param("gh issue comment 1 <#\n#> -F dirty.md", id="block-comment-across-lines"),
    pytest.param("gh issue comment 1 ('-F','dirty.md')", id="parenthesised-array"),
    pytest.param("gh issue comment 1 {-F dirty.md}", id="script-block"),
    pytest.param("gh pr create -t x ,--body-file ,dirty.md", id="unary-comma"),
    pytest.param(f"{_EP} -F 'a',b'=@dirty.md'", id="comma-next-to-a-quote"),
    pytest.param("gh release upload v1 -Ro/r.\\dirty.md", id="dash-word-with-a-dot"),
    # 여러 줄 — here-string 의 값이 따로 선 플래그가 되거나, 안의 따옴표가 이 모델의 따옴표를 일찍 닫는다
    pytest.param("gh pr comment 1 @'\n--body-file\n'@ dirty.md", id="single-quoted-here-string"),
    pytest.param('gh issue comment 1 @"\n-F\n"@ dirty.md', id="double-quoted-here-string"),
    pytest.param("gh pr create --title @'\nit's\n'@ -F dirty.md", id="here-string-hiding-the-next-line"),
    pytest.param("gh pr comment 1 --body 'a\nb' --body-file clean.md", id="quote-across-lines"),
    pytest.param("gh pr comment 1 -F body=@'dirty.md'", id="at-sign-before-a-quote"),
    # 따옴표로 시작한 낱말 뒤에 붙은 글자 — `'x'.Length` 는 식이라 gh 는 그 값(파일 이름)을 받는다
    pytest.param("gh issue comment 1 -F 'clean.md'.Length", id="member-access-on-a-quoted-word"),
    pytest.param("gh pr comment 1 --body-file \"dir\"ty.md", id="quote-led-word-with-a-tail"),
])
def test_forms_powershell_reads_differently_are_not_measured(command, work, monkeypatch, capsys):
    """🔴 이 모델이 PowerShell 대로 읽지 못하는 꼴(5.1 · 7 실측으로 gh 가 그 파일을 받는다)은 못 잰 것으로 막는다."""
    _assert_unread(command, work, monkeypatch, capsys, _UNMODELLED)


# witness-corpus: PowerShell 특수 글자가 들었지만 5.1 · 7 실측으로 글자 그대로 넘어가 모델 밖으로 보지 않는 값
_LITERAL_IN_POWERSHELL = ["[int]5", "-a+b", "x,y", "-a:b"]


@pytest.mark.parametrize("value", _LITERAL_IN_POWERSHELL)
def test_powershell_characters_passed_literally_are_measured_not_refused(value):
    """부류의 경계 — 형식 리터럴 · `+` · 낱말 안 쉼표 · `:` 는 5.1 · 7 이 글자 그대로 넘긴다(실측). 모델 안에서 잰다."""
    assert not scan._powershell_unmodelled(f"gh pr list --search {value}")
    assert scan._powershell_words(f"--search {value}") == ["--search", value]


@pytest.mark.parametrize("command", [
    pytest.param(f"{_EP} -H 'x:a\"b' 'c\" -F body=@dirty.md'", id="double-quote-reveals-a-flag"),
    pytest.param(f"{_EP} -H 'x: a\\' ' -F body=@dirty.md'", id="trailing-backslash-reveals-a-flag"),
    pytest.param(f"{_EP} -H '' -f -F body=@dirty.md", id="empty-argument-shifts-the-flags"),
    pytest.param(f"{_EP} -f --% a=b; -F body=@dirty.md", id="stop-parsing-passes-the-separator"),
    # 보이는 인자로는 읽기(GET)다 — 다시 나눈 인자가 쓰기로 바꾼다(읽기 지름길보다 먼저 잰다)
    pytest.param("gh api repos/o/r/issues -H 'x:a\"b' 'c\" -X POST -F body=@dirty.md'", id="read-turned-into-a-write"),
])
def test_arguments_windows_powershell_resplits_are_not_measured(command, work, monkeypatch, capsys):
    """🔴 Windows PowerShell 5.1 은 큰따옴표 · 빈 인자 · 공백과 끝 백슬래시를, `--%` 뒤는 두 판 모두 그대로 넘긴다(실측) —
    gh 가 다시 나눈 인자는 이 검사가 본 것과 다르다. 못 잰 것으로 막는다."""
    _assert_unread(command, work, monkeypatch, capsys, _RESPLIT)


def test_a_read_with_a_double_quote_is_blocked_by_decision(work, monkeypatch, capsys):
    """결정(fail-closed) — 읽기만 하는 호출도 큰따옴표가 든 인자는 막는다(jq 식 등). 5.1 에서 다시 나뉜 인자가 쓰기로 바꿀 수
    있다. 비용: PowerShell 도구에서 큰따옴표가 든 jq 식은 Bash 도구로 돌린다."""
    _assert_unread("gh pr view 1 --json title --jq '.title | \"x\"'", work, monkeypatch, capsys, _RESPLIT)


@pytest.mark.parametrize("command", [
    pytest.param(f'{_EP} -F body="@./clean.md"', id="clean-field-file"),
    pytest.param("gh pr comment 1 --body \"it's fine\"", id="apostrophe-inside-double-quotes"),
    pytest.param("gh pr comment 1 --body 'it''s fine'", id="doubled-single-quote"),
    pytest.param("gh pr comment 1 --body-file clean.md --repo 'own\\er/x'", id="backslash-without-a-space"),
    pytest.param("gh pr view 1 --json title,body --jq '.title'", id="field-list-comma"),
    pytest.param('gh pr create --title "fix(x): #1 a.b, c" --body-file clean.md', id="quoted-parens-hash-comma-dot"),
    pytest.param("gh pr comment 1 --body-file clean.md\r\n", id="crlf-line-end"),
    pytest.param('gh pr list --search "`$args"', id="backtick-dollar-is-literal"),
])
def test_clean_and_plain_forms_pass(command, work, monkeypatch, capsys):
    """대조군 — 깨끗한 파일 · 큰따옴표 없는 값 · 따옴표 안의 괄호 · # · 쉼표 · 점 · 필드 목록 쉼표 · CRLF 는 그대로 통과한다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work, tool="PowerShell")), command
