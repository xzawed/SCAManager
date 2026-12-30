"""게시 전 검사 — 알아본 gh 호출 안에서 이름 붙은 변수 · 명령 치환이 통째로 인자로 펼쳐지는 꼴 (원장 #1940 M03 — 상세는 작성자 메모).
Publish scan: named variables and command substitutions that expand into whole arguments of a recognised gh call.

따옴표 밖의 펼침은 bash 가 낱말 여럿으로 나눠 플래그(`-F 파일`)를 끼워 넣을 수 있고, 따옴표 친 `"$X"` 낱말 하나도 재지 않는
자리에서는 그 자체가 플래그(`-F파일`)일 수 있다. 읽기 호출은 그대로다.
"""
import pytest

from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook, _reason


@pytest.fixture
def work(tmp_path, monkeypatch):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    (tmp_path / "@clean.md").write_text("clean body\n", encoding="utf-8")
    monkeypatch.delenv("EXTRA", raising=False)
    return tmp_path


@pytest.mark.parametrize(("command", "tool"), [
    pytest.param('X="-F dirty.md"; gh pr create -t t $X', "Bash", id="unquoted-variable-splits-into-a-flag"),
    pytest.param("gh pr create -t t $EXTRA", "Bash", id="unquoted-environment-variable"),
    pytest.param('X=-Fdirty.md; gh pr create -t t "$X"', "Bash", id="quoted-variable-is-a-flag"),
    pytest.param('X="-F dirty.md"; gh pr create -t t -d $X', "Bash", id="after-a-boolean-flag"),
    pytest.param('X="-F dirty.md"; gh pr create -t t ${X}', "Bash", id="braced-variable"),
    pytest.param("gh pr create -t t $(printf -- '-F dirty.md')", "Bash", id="command-substitution"),
    pytest.param('T="x -F dirty.md"; gh pr create -t $T', "Bash", id="unquoted-variable-in-a-text-slot-splits"),
    pytest.param("$X = @('-F', 'dirty.md'); gh pr create -t t $X", "PowerShell", id="powershell-array-variable"),
    pytest.param("$X = @{F = 'dirty.md'}; gh pr create -t t @X", "PowerShell", id="powershell-splat"),
    # 갈래마다 그것만 잡는 꼴 — 백틱 치환 · 값 플래그 뒤의 펼쳐 넘기기(값은 첫 원소뿐, 나머지는 인자가 된다)
    pytest.param("gh pr create -t t `cat args.txt`", "Bash", id="backtick-substitution"),
    pytest.param("$X = @('x', '-F', 'dirty.md'); gh pr create -t t --label @X", "PowerShell",
                 id="powershell-splat-after-a-value-flag"),
    # 큰따옴표 안의 배열 `"${a[@]}"` 도 원소마다 인자가 된다 — 값 플래그는 첫 원소만 먹는다(Grok e3eb5260 · 실측)
    # a double-quoted array expansion still yields one argument per element
    pytest.param('gh pr create -t t --base "${arr[@]}"', "Bash", id="quoted-array-after-a-value-flag"),
    pytest.param('gh release create v1 --target "${arr[@]}"', "Bash", id="quoted-array-adds-release-assets"),
    pytest.param('gh release upload v1 --repo "${arr[@]:1}"', "Bash", id="quoted-array-slice"),
    # Cursor #1962 — 펼침으로 시작하는 이어 붙임 · PowerShell 범위 이름 · api 필드에 붙은 펼침 · 읽기로 보이는 api
    pytest.param('gh pr create -t t "$X$Y"', "Bash", id="quoted-concatenation"),
    pytest.param('gh pr create -t t "${X}${Y}"', "Bash", id="quoted-braced-concatenation"),
    pytest.param('gh pr create -t t "$env:EXTRA"', "PowerShell", id="powershell-scoped-name"),
    pytest.param('gh api repos/o/r/issues -F"$X"', "Bash", id="api-field-glued-to-the-flag"),
    pytest.param('gh api repos/o/r/issues --field="$X"', "Bash", id="api-long-field-with-equals"),
    pytest.param('gh api repos/o/r/issues -Fbody="$X"', "Bash", id="api-field-value-may-read-a-file"),
    pytest.param("gh api repos/o/r/issues $X", "Bash", id="read-looking-api-with-unquoted-variable"),
    pytest.param('gh api repos/o/r/issues "$X"', "Bash", id="read-looking-api-with-quoted-variable"),
    # 원장 #1963 N01 P2-1 — 따옴표 없는 경로 안의 변수(낱말 중간)도 막는다(N=1 같은 글자 대입은 풀지 않는다 ·
    # 숫자뿐인 반복문은 통과한다 — test_scan_publish_honest_reads.py)
    pytest.param("N=1; gh api repos/o/r/issues/$N/comments", "Bash", id="unquoted-variable-inside-an-api-path"),
    pytest.param('for n in 1955 main; do gh api repos/o/r/issues/$n/comments --jq ".[]"; done', "Bash",
                 id="loop-variable-inside-an-unquoted-api-path"),
    # 작은따옴표 안의 백슬래시는 이스케이프가 아니다 — 따옴표는 둘째 `'` 에서 닫히고 `$FILES` 는 따옴표 밖이다(반박 고정)
    pytest.param("FILES='main dirty.md'; gh release create v1 --target 'x\\'$FILES", "Bash",
                 id="backslash-does-not-escape-inside-single-quotes"),
])
def test_variables_that_expand_into_arguments_are_unread(command, tool, work, monkeypatch, capsys):
    """🔴 이름 붙은 변수 · 명령 치환이 게시하는 gh 호출의 인자로 펼쳐지면 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command


# witness-corpus: 값을 받지 않는 플래그(불 플래그) — 그 뒤의 따옴표 친 변수는 값이 아니라 그 자체가 플래그(`-F파일`)일 수 있다
_BOOLEAN_FLAGS = ["-d", "--draft", "--web"]


@pytest.mark.parametrize("flag", _BOOLEAN_FLAGS)
def test_a_quoted_variable_after_a_boolean_flag_is_unread(flag, work, monkeypatch, capsys):
    """🔴 불 플래그 뒤의 `"$X"` 는 값으로 먹히지 않는다 — 플래그일 수 있다. 값을 받는 플래그(`--base` 등)의 값은 그대로다
    (`test_scan_publish.py` 의 `_NOT_PUBLISHED_FLAGS`)."""
    command = f'X=-Fdirty.md; gh pr create -t t {flag} "$X"'
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param('PR=1; gh pr comment "$PR" --body-file clean.md', id="quoted-variable-in-a-positional-slot"),
    pytest.param('X="body=@dirty.md"; gh api repos/o/r/issues/1/comments -F "$X"', id="api-field-reads-a-file"),
])
def test_a_quoted_variable_outside_a_value_flag_is_unread(command, work, monkeypatch, capsys):
    """🔴 위치 인자 자리 · api 필드(`키=@파일` 로 파일을 읽는다)의 `"$X"` 도 막는다(보수적 — 값을 글자로 적는다)."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize(("command", "tool"), [
    pytest.param('T=x; gh pr create -t "$T" --body-file clean.md', "Bash", id="quoted-variable-in-a-text-slot"),
    pytest.param('F=clean.md; gh pr create -t t --body-file "$F"', "Bash", id="quoted-variable-in-a-body-file-slot"),
    pytest.param("N=1; gh pr view $N", "Bash", id="read-only-call"),
    pytest.param("N=1; gh pr view $N; gh pr comment 1 --body-file clean.md", "Bash", id="read-only-call-mixed"),
    pytest.param('gh pr comment 1 --body-file clean.md --jq ".x | \\$y"', "Bash", id="escaped-dollar-is-literal"),
    pytest.param("gh pr comment 1 --body-file clean.md --jq \\$y", "Bash", id="unquoted-escaped-dollar-is-literal"),
    pytest.param("gh pr create -t t --base '${arr[@]}' --body-file clean.md", "Bash",
                 id="single-quoted-array-is-literal"),
    # 펼침이 낱말 머리가 아니면 플래그가 되지 못한다 · bash 에는 펼쳐 넘기기가 없다 · 따옴표 친 경로 안의 변수(읽기 api)
    pytest.param('gh pr create -t t --body-file clean.md "x$Y"', "Bash", id="expansion-after-a-literal-prefix"),
    pytest.param("gh gist create @clean.md", "Bash", id="bash-at-file-name-is-not-a-splat"),
    pytest.param('N=1; gh api "repos/o/r/pulls/$N/comments" --jq .x', "Bash", id="read-api-with-a-quoted-path-variable"),
    pytest.param('for n in 1955 1957; do gh api "repos/o/r/issues/$n/comments" --jq ".[]"; done', "Bash",
                 id="loop-variable-inside-a-quoted-api-path"),
])
def test_measured_slots_literals_and_reads_pass(command, tool, work, monkeypatch, capsys):
    """대조군 — 재는 값 자리의 따옴표 친 변수 · 읽기 호출 · 이스케이프는 그대로다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command


def test_a_blocked_api_path_variable_is_told_the_form_that_passes(work, monkeypatch, capsys):
    """🔴 막힘 사유가 통과하는 꼴(경로 낱말을 큰따옴표로)을 알려 준다 — 정직한 읽기가 막혀도 바로 고쳐 부른다(원장 #1963
    N01 P2-1). 알려 준 꼴을 그대로 적용한 명령은 통과한다(처방이 거짓이면 red)."""
    blocked = _hook(monkeypatch, capsys, "N=1; gh api repos/o/r/issues/$N --jq .x", work)
    hint = '"repos/o/r/issues/$N"'
    assert _denied(blocked) and hint in _reason(blocked), blocked
    assert not _denied(_hook(monkeypatch, capsys, f"N=1; gh api {hint} --jq .x", work))
    # 처방의 단서도 사실이어야 한다 — 변수로 시작하는 낱말은 감싸도 막힌다(축소 패스 wf_9048dd9c-2b8 의 반례)
    head = _hook(monkeypatch, capsys, 'R=repos/o/r; gh api "$R/issues/1" --jq .x', work)
    assert _denied(head) and "변수로 시작하는 낱말은 감싸도 막힌다" in _reason(head), head
