"""게시 전 검사 — 글자만 받는 명령의 따옴표 인자 속 gh 낱말은 호출이 아니다 (원장 #1940 M03 «따옴표 안 gh 낱말»).
Publish scan: a gh word inside a quoted argument of a text-only command is not a gh call.

검사는 따옴표를 가리지 않은 명령 글자에서 gh 호출의 시작을 찾아, 커밋 메시지 · echo 글 속의 `gh pr comment …` 를 호출로
읽고 (닫는 따옴표가 섞여 낱말을 못 나눠) «못 잰 것» 으로 막았다. 면제는 허락 목록이다 — 명령 전체가 글자만 다루는 명령이고
같은 명령 안에서 따옴표 글자가 실행될 길(치환 · 매개변수 · 괄호 · 쓰는 재지정 · 편집기 · git 설정 · 변수 첨자)이 없을 때만
echo · printf · grep 의 따옴표 인자와 git commit · tag 의 메시지 값을 글자로 본다. 대조군은 bash 에서 무해한 출력으로 실제
실행을 잰 꼴이다.
"""
import pytest

from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    return tmp_path


_PAYLOAD = "gh pr comment 1 --body-file dirty.md"


@pytest.mark.parametrize("command", [
    pytest.param('git commit -m "docs: gh pr comment 는 본문 파일로 부른다"', id="commit-message"),
    pytest.param('git add -A && git commit -q -m "fix: x" -m "- 실측: gh pr comment 1 -b<토큰> 은 통과했다" '
                 '-m "Co-Authored-By: a"', id="commit-several-messages"),
    pytest.param('git commit -m "use --body-file and gh pr create --body-file x.md"', id="commit-mentions-body-file"),
    pytest.param('git tag -a v9 -m "notes: gh release create 는 CHANGELOG 를 쓴다"', id="tag-message"),
    pytest.param('echo "use gh pr list to see"', id="echo"),
    pytest.param("printf '%s\\n' \"see gh pr view 1 --json body\"", id="printf"),
    pytest.param('grep -rn "the gh pr comment 1 --body-file" docs/', id="grep-pattern"),
    pytest.param('git --no-pager commit -m "docs: gh pr list 를 쓴다"', id="leading-no-pager"),
    pytest.param('git -C sub commit -q -m "docs: gh pr list 를 쓴다"', id="leading-C-folder"),
    pytest.param('git add -A && git commit -qam "docs: gh pr comment 는 본문 파일로"', id="clustered-message-flag"),
    pytest.param('git add -- docs/x.md && git commit -m "docs: gh pr list 를 쓴다"', id="pathspec-after-double-dash"),
    # 작은따옴표 안의 `$(` 는 글자다 / `$(` inside single quotes is literal
    pytest.param("git commit -m 'docs: $(gh pr view) 는 글자다'", id="single-quoted-dollar-is-literal"),
    pytest.param('cd /x && git add -A && git commit -q -m "fix: gh pr comment 오탐" -m "Co-Authored-By: a" '
                 '> /dev/null 2>&1; echo "COMMIT_EXIT=$?"; git log --oneline -1', id="commit-with-exit-echo-and-log"),
    # 원장 #1963 N06 P1-18 — 뒤에 허락 목록의 다른 구간이 붙어도 메시지는 글자다(파이프 · && · ;)
    # P1-18: the message stays text when another allowlisted part follows (pipe, &&, ;)
    pytest.param('git commit -m "docs: gh pr comment 는 본문 파일로" | tail -1', id="commit-piped-into-tail"),
    pytest.param('git commit -qm "docs: gh pr list 를 쓴다" && git log --oneline -1', id="commit-then-log"),
    pytest.param('git commit -m "docs: gh pr list 를 쓴다"; git status --short', id="commit-then-status"),
    # 원장 #2053 P1-2 — 검색할 글자 곁에 거르개나 읽기만 하는 gh 가 있어도 글자다
    # P1-2: the pattern stays text next to plain filters or a gh call that only reads
    pytest.param('grep -n "gh pr list" docs/x.md | cut -c1-200 | sort | uniq -c | tr a b', id="grep-into-filters"),
    pytest.param("grep -n 'gh pr comment 1' docs/x.md; sed -n 10,20p docs/x.md; sed -n '3p' docs/x.md",
                 id="grep-then-sed-lines"),
    pytest.param('gh pr view 7 --json title; grep -n "gh pr comment" docs/x.md', id="read-only-gh-then-grep"),
    pytest.param('gh api repos/o/r/pulls/7/comments --jq \'.[].id\'; grep -n "gh pr comment" docs/x.md',
                 id="read-only-api-then-grep"),
])
def test_a_gh_word_in_quoted_text_is_not_a_call(command, work, monkeypatch, capsys):
    """글자만 받는 명령의 따옴표 인자 속 `gh …` 글자는 게시가 아니다 — 막지 않는다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param(f'bash -c "{_PAYLOAD}"', id="shell-runs-the-text"),
    pytest.param(f'eval "{_PAYLOAD}"', id="eval-runs-the-text"),
    pytest.param(f'py -3 -c "import os; os.system(\'{_PAYLOAD}\')"', id="interpreter-runs-it"),
    pytest.param(f'echo "{_PAYLOAD}" | sh', id="echo-piped-into-a-shell"),
    pytest.param(f'echo "{_PAYLOAD}" > run.sh; bash run.sh', id="echo-written-then-run"),
    pytest.param(f'echo "{_PAYLOAD}" > .git/hooks/pre-commit && git commit -m x', id="text-written-into-a-git-hook"),
    pytest.param(f'git commit -m "$({_PAYLOAD})"', id="substitution-in-the-message"),
    pytest.param(f'echo `{_PAYLOAD}`', id="backtick-in-the-text-command"),
    pytest.param(f'echo "see `{_PAYLOAD}` now"', id="backtick-inside-the-quoted-text"),
    pytest.param(f'grep -f <({_PAYLOAD}) docs/', id="process-substitution"),
    # 실측 — 프로세스 치환 안의 따옴표 글자를 셸이 돌린다 / measured: a shell inside a process substitution runs it
    pytest.param(f'grep -f <(bash -c "{_PAYLOAD}") docs/', id="quoted-shell-in-a-process-substitution"),
    # 실측 — `cat () ( bash )` 가 cat 을 가리고 파이프의 글자를 돌린다 / measured: a function shadows a text command
    pytest.param(f"cat () ( bash ); echo '{_PAYLOAD}' | cat", id="function-shadows-a-text-command"),
    # 실측 — 배열 첨자는 산술로 평가돼 값 속 치환을 돌린다 / measured: subscripts evaluate a substitution in a value
    pytest.param(f"echo 'a[$''({_PAYLOAD})]' >/dev/null; echo \"${{b[$_]}}\"", id="subscript-of-the-last-argument"),
    pytest.param(f"printf -v x '%s' 'a[$''({_PAYLOAD})]'; printf -v 'b[x]' y", id="printf-v-evaluates-a-subscript"),
    # 실측(Cursor #1955) — 재지정 뒤의 -v 도 산다 / measured: -v after a redirection still assigns
    pytest.param(f"printf > /dev/null -v 'a[$({_PAYLOAD})]' x", id="printf-v-after-a-redirection"),
    pytest.param(f"printf 2>/dev/null -v 'a[$({_PAYLOAD})]' x", id="printf-v-after-a-glued-redirection"),
    # 거르개가 글자를 돌리거나 파일에 쓰는 옵션 · 게시하는 gh / filter options that run or write text, and a gh that publishes
    pytest.param(f"echo '{_PAYLOAD}' | sed -n 1e", id="sed-runs-its-input"),
    pytest.param(f"echo '{_PAYLOAD}' | sed -n 'w run.sh'; bash run.sh", id="sed-writes-a-script"),
    pytest.param(f"echo '{_PAYLOAD}' | sed -i 1p x", id="sed-in-place"),
    # 셸이 펼친 뒤에야 옵션이 되는 피연산자(중괄호 · 와일드카드) / operands that turn into options once expanded
    pytest.param(f"echo '{_PAYLOAD}' | sed -n 1p {{-e,e,-}}", id="sed-operand-brace-expansion"),
    pytest.param(f"echo '{_PAYLOAD}' | sed -n 1p *", id="sed-operand-glob"),
    pytest.param(f"echo '{_PAYLOAD}' | sort -o run.sh; . run.sh", id="sort-writes-a-script"),
    pytest.param(f"echo '{_PAYLOAD}' | sort --compress-program=sh", id="sort-runs-a-program"),
    pytest.param(f"echo '{_PAYLOAD}' | uniq - run.sh", id="uniq-writes-a-file"),
    pytest.param(f"echo x; {_PAYLOAD}; grep 'gh pr list' x", id="publishing-gh-beside-a-grep"),
    pytest.param(f"echo '{_PAYLOAD}' | gh api --input - repos/o/r/issues/1/comments", id="text-piped-into-gh"),
    # 실측 — 편집기가 메시지 파일을 돌린다(-e · -c core.editor · GIT_EDITOR) / measured: the editor runs the message
    pytest.param(f"git -c core.editor=bash commit --allow-empty -e -m '{_PAYLOAD}'", id="editor-runs-the-message"),
    pytest.param(f"git commit -e -m '{_PAYLOAD}'", id="edit-flag-with-the-configured-editor"),
    pytest.param(f"git commit -qem '{_PAYLOAD}'", id="edit-letter-in-a-cluster"),
    pytest.param(f"git commit --edit -m '{_PAYLOAD}'", id="long-edit-flag"),
    pytest.param(f"git commit -m'{_PAYLOAD}' -e", id="stuck-message-then-edit"),
    pytest.param(f"git tag -a v9 -e -m '{_PAYLOAD}'", id="tag-edit"),
    pytest.param(f"GIT_EDITOR=bash git commit -e -m '{_PAYLOAD}'", id="editor-prefix-assignment"),
    pytest.param(f"printf '{_PAYLOAD}' | git -c core.editor=bash commit --allow-empty -e -F -",
                 id="printf-into-an-editing-commit"),
    # 실측 — -c core.fsmonitor 가 커밋이 쓴 메시지 파일을 돌린다 / measured: fsmonitor runs the written message file
    pytest.param(f"git commit -m '{_PAYLOAD}' && git -c core.fsmonitor='bash .git/COMMIT_EDITMSG' status",
                 id="git-config-runs-the-written-message"),
    pytest.param(f'git -c core.editor="{_PAYLOAD}" commit', id="git-config-value"),
    pytest.param(f'git -c core.editor="{_PAYLOAD}" commit -m x', id="git-config-value-with-a-message"),
    # `--config-env` 도 -c 처럼 설정을 바꾼다(값은 환경 변수에서) / --config-env changes config like -c
    pytest.param(f"git --config-env=core.editor=EDITOR commit -m 'docs: {_PAYLOAD}'", id="leading-config-env"),
    pytest.param(f'git commit -F "{_PAYLOAD}"', id="git-file-option-is-not-a-message"),
    pytest.param(f"git commit -m '{_PAYLOAD}' && git log -1 --output=run.sh", id="git-writes-to-a-file"),
    pytest.param(f"git commit -m '{_PAYLOAD}' && git push origin HEAD", id="push-is-not-a-text-command"),
    pytest.param(f'S=x; git commit -m "docs: {_PAYLOAD}"', id="assignment-statement"),
    pytest.param(f'./echo "{_PAYLOAD}"', id="a-path-that-names-a-text-command"),
    pytest.param(f"echo '{_PAYLOAD}' | gh alias set --shell x -", id="text-piped-into-a-gh-alias"),
    pytest.param(f'git commit -m "fix: {_PAYLOAD}" && gh pr view 1', id="a-gh-call-next-to-the-text"),
    pytest.param(f'echo "note" && {_PAYLOAD}', id="a-real-call-next-to-text"),
])
def test_quoted_text_that_can_run_or_a_real_call_is_still_judged(command, work, monkeypatch, capsys):
    """🔴 대조군 — 따옴표 글자가 같은 명령 안에서 실행될 수 있거나(셸 · 실행기 · 파이프 · 쓴 파일 · 치환 · 함수 · 변수 첨자 ·
    편집기 · git 설정), 허락 목록 밖 명령 · 진짜 gh 호출이 곁에 있으면 지금처럼 막힌다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


# witness-corpus: 허락 목록 밖의 명령 머리 · git 하위 명령 — 따옴표 글자를 실행 · 대입 · 파일 쓰기로 넘길 수 있어 면제가 꺼져야 한다
_OUTSIDE_THE_ALLOWLIST = ["bash", "eval", "test", "xargs", "tee", "push", "show", "notes", "merge", "fetch"]


@pytest.mark.parametrize("word", _OUTSIDE_THE_ALLOWLIST)
def test_a_command_outside_the_allowlist_disables_the_exemption(word, work, monkeypatch, capsys):
    """🔴 목록 밖 명령이 하나라도 있으면 면제가 꺼진다 — 머리(`bash x`)든 git 하위 명령(`git push x`)이든."""
    for command in (f'{word} x; git commit -m "docs: {_PAYLOAD}"', f'git {word} x; git commit -m "docs: {_PAYLOAD}"'):
        assert _denied(_hook(monkeypatch, capsys, command, work)), command


# witness-corpus: 따옴표처럼 보이지만 bash 가 따옴표로 읽지 않는 글자 쌍 — 그 안의 gh 낱말은 글자 자리가 아니다
_NOT_QUOTES = ["«»", "“”"]


@pytest.mark.parametrize("pair", _NOT_QUOTES)
def test_quote_lookalikes_do_not_make_a_text_span(pair, work, monkeypatch, capsys):
    """🔴 bash 의 따옴표는 `'` · `"` 뿐이다 — 닮은 글자 안의 gh 낱말은 지금처럼 호출로 잰다."""
    command = f"echo {pair[0]}{_PAYLOAD}{pair[1]}"
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


def test_powershell_quoted_text_is_unchanged(work, monkeypatch, capsys):
    """🔴 PowerShell 은 따옴표 규칙이 달라 이 면제를 쓰지 않는다 — 지금 판정 그대로(막힘)."""
    command = f'git commit -m "{_PAYLOAD}"'
    assert _denied(_hook(monkeypatch, capsys, command, work, tool="PowerShell"))


@pytest.mark.parametrize(("text", "expands"), [
    ("git commit -m 'a $(b) `c` $d'", False),       # 작은따옴표 안은 글자 / literal in single quotes
    ('echo "COMMIT_EXIT=$?"', False),               # 종료 상태만 / the exit status only
    ('echo \\$x', False),                           # 이스케이프한 `$` / an escaped dollar
    ('echo "a\\$b"', False),
    ('git commit -m "$x"', True),
    ('echo "${a[$_]}"', True),
    ("echo $'x'", True),
    ('echo "`x`"', True),
    ("echo 'a'\"$b\"", True),                        # 작은따옴표가 닫힌 뒤 / after a closed single quote
])
def test_expansion_outside_single_quotes(text, expands):
    """함수 계약 — 작은따옴표 밖의 `$`(`$?` 밖) · 백틱만 펼침으로 본다."""
    import scripts.scan_publish as scan

    assert scan._expands(text) is expands, text
