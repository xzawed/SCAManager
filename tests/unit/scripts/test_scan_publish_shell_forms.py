"""게시 전 검사 — 남은 셸 꼴: 재지정 · ANSI-C 따옴표 · 중괄호 확장 · 이스케이프로 푼 이름 · gist edit 위치 인자
(원장 #1963 «정할 것» 6 «한 번 더 고치고 멈춤» — 상세는 작성자 메모).
Publish scan: redirections between arguments, `$'…'` arguments, brace expansion, escaped names and gist edit files.
"""
import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook, _reason

_EP = "gh api repos/o/r/issues/1/comments"


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "a.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    return tmp_path


def _unread_with(command, work, monkeypatch, capsys, reason):
    assert _denied(_hook(monkeypatch, capsys, command, work)), command
    _counts, unread = scan.judge_command(command, str(work), "bash")
    assert any(reason in note for note in unread), unread


@pytest.mark.parametrize("command", [
    pytest.param(f"{_EP} -F >/dev/null body=@dirty.md", id="redirection-in-a-value-slot"),
    pytest.param("gh gist create -d >/dev/null clean.md <dirty.md", id="redirection-shifts-the-gist-files"),
    pytest.param(f"{_EP} -F 2> /dev/null body=@dirty.md", id="separate-target-in-a-value-slot"),
    pytest.param(f"{_EP} -F>/dev/null body=@dirty.md", id="redirection-glued-to-the-flag"),
    pytest.param("gh issue create -t x --body-file<clean.md dirty.md", id="input-redirection-glued-to-a-flag"),
])
def test_a_redirection_in_a_value_slot_is_not_measured(command, work, monkeypatch, capsys):
    """🔴 재지정 낱말은 argv 에서 빠진다 — 플래그 바로 뒤(값 자리)에 끼면 그 값이 이 검사와 달라진다. 못 잰 것으로 막는다."""
    _unread_with(command, work, monkeypatch, capsys, "재지정이 빠진 argv")


@pytest.mark.parametrize("command", [
    pytest.param("gh pr create -t x 2>&1 -F dirty.md", id="duplicated-stderr"),
    pytest.param("gh issue create -t x &>/dev/null -F dirty.md", id="both-streams"),
    pytest.param("gh release create v1 -t x 2>&1 dirty.md", id="release-asset-after-it"),
    pytest.param("gh gist edit abc123 2>&1 -a dirty.md", id="gist-add-after-it"),
    pytest.param("gh pr comment 1 >|out.txt --body-file dirty.md", id="clobber"),
])
def test_an_ampersand_or_bar_inside_a_redirection_does_not_end_the_call(command, work, monkeypatch, capsys):
    """🔴 `2>&1` · `&>` · `>|` 는 재지정이다 — 호출이 거기서 끝나지 않으니 뒤의 파일을 잰다."""
    result = _hook(monkeypatch, capsys, command, work)
    assert _denied(result) and "github-token 1" in _reason(result), result


@pytest.mark.parametrize("command", [
    pytest.param("gh issue create -t x $'-F' dirty.md", id="ansi-c-flag"),
    pytest.param(f"{_EP} $'-F' body=@dirty.md", id="ansi-c-flag-in-a-read-looking-api-call"),
    pytest.param('gh issue create -t x $"--body-file" dirty.md', id="locale-quoted-flag"),
    pytest.param("gh pr comment 1 {--body-file,dirty.md}", id="brace-expansion"),
    pytest.param(f"{_EP} {{-F,body=@dirty.md}}", id="brace-expansion-in-a-read-looking-api-call"),
    pytest.param("gh release create v1 dirty{1..2}.md", id="brace-sequence"),
])
def test_ansi_c_quotes_and_brace_expansion_in_arguments_are_not_measured(command, work, monkeypatch, capsys):
    """🔴 `$'…'` · `$"…"` · 중괄호 확장은 이 검사의 낱말 나누기가 모른다 — 숨은 플래그 · 파일이 될 수 있어 못 잰 것이다."""
    _unread_with(command, work, monkeypatch, capsys, "낱말 나누기가 모르는 꼴")


@pytest.mark.parametrize("tool", ["Bash", "Monitor"])
@pytest.mark.parametrize("command", [
    pytest.param("$'\\x67h' pr comment 1 --body-file dirty.md", id="hex-escape"),
    pytest.param("$'\\147\\150' pr comment 1 --body-file dirty.md", id="octal-escape"),
    pytest.param("$'\\u0067h' pr comment 1 --body-file dirty.md", id="unicode-escape"),
    pytest.param("g$'\\x68' api repos/o/r/issues/1/comments -F body=@dirty.md", id="escape-in-the-second-letter"),
])
def test_a_name_spelled_with_ansi_c_escapes_is_not_passed(command, tool, work, monkeypatch, capsys):
    """🔴 bash 는 `$'\\x67h'` 를 gh 로 푼다 — 쪼갠 이름으로 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command
    _counts, unread = scan.judge_command(command, str(work), "bash")
    assert any("쪼갠 gh 이름" in note for note in unread), unread


def test_a_powershell_name_spelled_with_a_code_point_is_refused(work, monkeypatch, capsys):
    """🔴 PowerShell 7 은 `` `u{67} `` 를 g 로 푼다 — PowerShell 도구의 gh 로 막는다."""
    assert _denied(_hook(monkeypatch, capsys, '& "`u{67}h" pr comment 1 --body-file dirty.md', work, tool="PowerShell"))


@pytest.mark.parametrize("command", [
    # 퇴행 회귀 — 구간이 `2>&1` 너머로 늘자 fd `00` 의 문자열 비교가 stdin 출처를 빠뜨렸다(main 은 막았다)
    pytest.param("gh pr comment 1 --body-file - 2>&1 <<<ok 00<dirty.md", id="zero-padded-fd-after-a-duplication"),
    pytest.param("gh pr comment 1 --body-file - <clean.md 00<dirty.md", id="zero-padded-fd-overrides-a-file"),
    pytest.param("gh pr comment 1 --body-file - <<<ok 000<dirty.md", id="triple-zero-fd"),
])
def test_a_zero_padded_stdin_fd_is_a_stdin_source(command, work, monkeypatch, capsys):
    """🔴 bash 는 `00<` · `000<` 도 fd 0(stdin)으로 연다 — 출처가 여럿이니 못 잰 것으로 막는다."""
    _unread_with(command, work, monkeypatch, capsys, "stdin 출처가 여럿")


@pytest.mark.parametrize("command", [
    pytest.param("gh issue create --title '>' --body-file dirty.md", id="single-quoted"),
    pytest.param('gh issue create --title ">" --body-file dirty.md', id="double-quoted"),
    pytest.param("gh issue create --title \\> --body-file dirty.md", id="escaped"),
    pytest.param("gh pr create -t '&' -F dirty.md", id="quoted-ampersand"),
    pytest.param("gh release create '&' dirty.md", id="quoted-ampersand-as-a-tag"),
    pytest.param("gh pr create --title '>' --body-file clean.md", id="clean-body-is-refused-by-decision"),
])
def test_a_quoted_redirection_lookalike_is_not_measured(command, work, monkeypatch, capsys):
    """🔴 결정(막는 쪽) — 따옴표 · 이스케이프 안의 `>` · `&` 낱말을 이 검사는 재지정으로 읽어 뒤 인자를 놓칠 수 있다. 본문이
    깨끗해도 못 잰 것으로 막는다(제목이 `<` · `>` · `&` 로 시작하는 정직한 명령의 오탐을 받아들인다)."""
    _unread_with(command, work, monkeypatch, capsys, "재지정 꼴 글자")


@pytest.mark.parametrize("command", [
    pytest.param("gh release create {1}>/dev/null dirty.md", id="numeric-brace-before-a-redirection"),
    pytest.param("gh gist edit abc123 {1}>/dev/null", id="numeric-brace-hides-the-gist-file"),
])
def test_a_brace_word_that_is_not_an_fd_variable_is_a_glued_redirection(command, work, monkeypatch, capsys):
    """🔴 bash 는 `{이름}` 이 식별자일 때만 fd 변수로 본다 — `{1}>f` 는 낱말 `{1}` 과 재지정이다."""
    _unread_with(command, work, monkeypatch, capsys, "재지정이 빠진 argv")


@pytest.mark.parametrize("command", [
    pytest.param("gh pr list -S gh;$'\\x67h' pr comment 1 -F dirty.md", id="after-a-separator"),
    pytest.param("$'\\x67h'>gh.log gist edit abc123 dirty.md", id="before-a-redirection"),
    pytest.param('(gh pr list -S gh);g""h pr comment 1 -F dirty.md', id="after-a-subshell"),
])
def test_a_split_name_glued_to_a_metacharacter_is_found(command, work, monkeypatch, capsys):
    """🔴 bash 는 메타문자에서 낱말을 끊는다 — 구분자 · 재지정에 붙은 쪼갠 이름도 낱말로 본다."""
    _unread_with(command, work, monkeypatch, capsys, "쪼갠 gh 이름")


@pytest.mark.parametrize("command", [
    pytest.param("gh issue create {-t,x{},-F,dirty.md}", id="inner-empty-braces"),
    pytest.param("gh issue create {-t,a b,-F,dirty.md}", id="no-break-space-inside"),
])
def test_brace_expansions_with_inner_braces_or_no_break_spaces_are_not_measured(command, work, monkeypatch, capsys):
    """🔴 안쪽 `{}` · NBSP(bash 의 빈칸이 아니다)가 든 중괄호 확장도 낱말 나누기가 모르는 꼴이다."""
    _unread_with(command, work, monkeypatch, capsys, "낱말 나누기가 모르는 꼴")


# witness-corpus: 셸 확장(글로브 · 변수)으로 gh 이름을 만들어 이 검사가 알아보지 못하는 꼴 — 알려진 한계(결정 6)
_NAMES_BUILT_BY_EXPANSION = ["g?", "g*", "[g]h", "$c$h"]


@pytest.mark.parametrize("name", _NAMES_BUILT_BY_EXPANSION)
def test_names_built_by_expansion_are_a_known_limit(name):
    """알려진 한계(원장 #1963 결정 6 «한 번 더 고치고 멈춤») — 글로브 · 변수로 만든 이름은 낱말 검사로 보지 못한다. 이 시험은
    그 경계를 고정한다(고치면 이 시험을 바꾼다)."""
    assert not scan._mentions_gh(f"{name} pr list")


@pytest.mark.parametrize("command", [
    pytest.param("gh gist edit abc123 -f a.md dirty.md", id="short-filename-flag"),
    pytest.param("gh gist edit abc123 --filename a.md dirty.md", id="long-filename-flag"),
    pytest.param("gh gist edit -d desc abc123 dirty.md", id="flag-before-the-id"),
])
def test_a_local_file_given_to_gist_edit_is_measured(command, work, monkeypatch, capsys):
    """🔴 `gh gist edit <id> [<파일>]` 의 파일은 그 gist 파일을 바꿀 로컬 파일이다 — 재고 막는다."""
    result = _hook(monkeypatch, capsys, command, work)
    assert _denied(result) and "github-token 1" in _reason(result), result


@pytest.mark.parametrize("command", [
    pytest.param("gh pr create --title x --body-file clean.md 2>&1", id="trailing-redirection"),
    pytest.param("gh pr comment 1 --body-file clean.md >/dev/null 2>&1", id="two-trailing-redirections"),
    pytest.param("gh pr create --body-file - <<'EOF' --title ok\nclean body\nEOF", id="heredoc-marker-after-a-value"),
    pytest.param("gh pr create --title='a>b' --body-file clean.md", id="quoted-angle-bracket-inside-a-word"),
    pytest.param("gh pr comment 1 --body-file clean.md 2>&1 1>/dev/null", id="fd-numbers-before-the-operator"),
    pytest.param("gh pr view 1 2>/dev/null --json title", id="read-with-a-middle-redirection"),
    pytest.param('gh pr create --title "a {b,c} $\'x\'" --body-file clean.md', id="quoted-brace-and-dollar-quote"),
    pytest.param("gh gist edit abc123 -f a.md clean.md", id="clean-gist-edit-file"),
    pytest.param("echo $'\\x41' && gh pr view 1", id="ansi-c-outside-the-call"),
])
def test_plain_forms_pass(command, work, monkeypatch, capsys):
    """대조군 — 끝의 재지정 · 읽기 호출 · 따옴표 안의 중괄호 · 깨끗한 gist 파일은 그대로 통과한다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command
