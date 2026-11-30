"""게시 전 검사 — PowerShell 이 맨낱말 안의 따옴표 조각을 이어 붙여 넘기는 꼴 (원장 #1963 N01 P1-2 — 상세는 작성자 메모).
Publish scan: PowerShell joins the quoted pieces inside a bare word, so `body="@./f"` reaches gh as `body=@./f`.

PowerShell 낱말 나누기가 낱말 안쪽 따옴표를 남겨 두면, gh 가 파일을 읽는 값(`@파일`)을 글로 잘못 읽는다.
"""
import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook, _reason


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("command", [
    pytest.param('gh api repos/o/r/issues/1/comments -F body="@./dirty.md"', id="double-quoted-field-file"),
    pytest.param("gh api repos/o/r/issues/1/comments -F body='@./dirty.md'", id="single-quoted-field-file"),
    pytest.param('gh api repos/o/r/issues/1/comments --field body="@./dirty.md"', id="long-field-flag"),
    pytest.param('gh api repos/o/r/issues/1/comments -F body="@sub/dirty.md"', id="field-file-in-a-folder"),
    pytest.param('gh pr comment 1 --body-file="dirty.md"', id="quoted-body-file-value"),
    # 맨글자로 시작하는 낱말만 이어 붙는다 — `"dir"ty.md` 는 PowerShell 에서 인자 둘이다
    pytest.param('gh pr comment 1 --body-file dir"ty.md"', id="quoted-piece-inside-a-path"),
    # 갈래마다 그것만 잡는 꼴 — 백틱 이스케이프(작은따옴표 안 `''` 는 아래 함수 계약 시험)
    pytest.param("gh pr comment 1 --body-file dirty`.md", id="backtick-escaped-character-in-a-path"),
])
def test_quoted_pieces_inside_a_powershell_word_are_joined_and_measured(command, work, monkeypatch, capsys):
    """🔴 PowerShell 은 맨낱말 안의 따옴표 조각을 이어 붙인다 — 그 파일을 읽어 재고, 비밀값이 있으면 개수로 막는다."""
    result = _hook(monkeypatch, capsys, command, work, tool="PowerShell")
    assert _denied(result) and "github-token 1" in _reason(result), result


@pytest.mark.parametrize(("word", "value"), [
    pytest.param('body="@./f.md"', "body=@./f.md", id="double-quoted-piece"),
    pytest.param("x'it''s.md'", "xit's.md", id="doubled-single-quote-mid-word"),
    pytest.param("dirty`.md", "dirty.md", id="backtick-escape"),
    pytest.param("'say \"hi\"'", 'say "hi"', id="double-quote-inside-single-quotes"),
])
def test_the_value_of_a_powershell_bare_word(word, value):
    """함수 계약 — 맨낱말의 값은 따옴표 조각을 이어 붙인 것이다. 따옴표로 시작하는 `'it''s.md'` 는 낱말 나누기가 먼저 둘로
    자르므로(PowerShell 쪽 비-POSIX 나누기) `''` 갈래는 낱말 중간에서만 쓰인다 — 그 꼴은 파일을 못 찾아 못 잰 것이 된다."""
    assert scan._powershell_word(word) == value


def test_a_word_starting_with_a_quote_is_split_and_fails_closed(work, monkeypatch, capsys):
    """대조군(fail-closed) — `'it''s.md'` 는 두 낱말로 잘려 파일을 못 찾고 못 잰 것으로 막힌다(우회가 아니다)."""
    (work / "it's.md").write_text("clean body\n", encoding="utf-8")
    assert _denied(_hook(monkeypatch, capsys, "gh pr comment 1 --body-file 'it''s.md'", work, tool="PowerShell"))


@pytest.mark.parametrize("command", [
    pytest.param('gh api repos/o/r/issues/1/comments -F body="@./clean.md"', id="clean-field-file"),
    pytest.param("gh pr comment 1 --body \"it's fine\"", id="apostrophe-inside-double-quotes-stays"),
    pytest.param("gh pr comment 1 --body 'say \"hi\"'", id="double-quote-inside-single-quotes-stays"),
    pytest.param("gh pr comment 1 --body 'it''s fine'", id="doubled-single-quote-is-one-quote"),
])
def test_clean_and_literal_quotes_pass(command, work, monkeypatch, capsys):
    """대조군 — 깨끗한 파일 · 따옴표 안의 다른 따옴표 · 작은따옴표 안 `''` 는 그대로 통과한다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work, tool="PowerShell")), command
