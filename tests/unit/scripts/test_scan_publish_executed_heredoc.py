"""게시 전 검사 — 셸이 실행하는 heredoc 안의 gh · 복합 명령 안의 대입 (원장 #1963 «정할 것» 17 · 사용자 12-04 결정).

1. 셸(bash · sh · `source /dev/stdin` …)이 stdin 으로 받아 **실행하는** heredoc 본문은 글이 아니라 명령이다. 그 안의 gh 가
   읽는 본문 파일 · 치환은 그 본문을 명령으로 다시 판정해 잰다. 파일에 쓰는 heredoc · gh 가 본문으로 받는 heredoc ·
   `-c` 나 스크립트 파일을 받은 셸의 stdin 은 데이터라 지금처럼 글로만 센다.
2. 복합 명령(`if … fi` · `{ … }` · `while … done` · `( … )`) 안의 대입은 돌았는지 · 남는지 모른다 — 그 이름의 경로는 못 잰다.
   같은 줄(`then F=x`)이든 여러 줄이든 같다.
"""
import pytest

from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook, _reason


@pytest.fixture
def bodies(tmp_path):
    """깨끗한 본문 · 꼴이 든 본문, 하위 폴더에는 이름이 같은 꼴 든 본문 / clean and dirty bodies; `sub/clean.md` is dirty."""
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["email"] + "\n", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "clean.md").write_text(_PLANTED["email"] + "\n", encoding="utf-8")
    return tmp_path


def _script(opener: str, *lines: str, closer: str = "EOF") -> str:
    return "\n".join([opener, *lines, closer])


_POST_DIRTY = "gh pr comment 1 --body-file dirty.md"
_POST_CLEAN = "gh pr comment 1 --body-file clean.md"

# --- 1. 셸이 실행하는 heredoc ------------------------------------------------------------------------------------

_EXECUTED = [
    pytest.param(_script("bash <<'EOF'", _POST_DIRTY), id="bash-stdin"),
    pytest.param(_script("bash -s <<'EOF'", _POST_DIRTY), id="bash-dash-s"),
    pytest.param(_script("sh -s -- a b <<'EOF'", _POST_DIRTY), id="sh-dash-s-with-positional-arguments"),
    pytest.param(_script("bash -e -o pipefail <<'EOF'", _POST_DIRTY), id="bash-options-with-a-value"),
    pytest.param(_script("bash 2>/dev/null <<'EOF'", _POST_DIRTY), id="redirection-is-not-a-script-file"),
    # `-` 는 `--` 처럼 옵션 끝이다 — 뒤에 파일이 없으면 stdin 을 실행한다(Grok aac95f30)
    pytest.param(_script("bash - <<'EOF'", _POST_DIRTY), id="single-dash-ends-options"),
    pytest.param(_script("/usr/bin/BASH.exe <<'EOF'", _POST_DIRTY), id="path-and-case"),
    pytest.param(_script("cat <<'EOF' | bash", _POST_DIRTY), id="cat-piped-into-bash"),
    pytest.param(_script("bash -c \"$(cat <<'EOF'", _POST_DIRTY, closer="EOF\n)\""), id="substitution-into-bash-c"),
    pytest.param(_script("source /dev/stdin <<'EOF'", _POST_DIRTY), id="source-dev-stdin"),
    pytest.param(_script(". /dev/stdin <<'EOF'", _POST_DIRTY), id="dot-dev-stdin"),
    pytest.param(_script("bash <<EOF", _POST_DIRTY), id="unquoted-delimiter"),
    pytest.param(_script("bash <<'EOF'", 'gh pr comment 1 --body "$(cat dirty.md)"'), id="substitution-inside"),
    # Cursor #1984 — stdin 경로를 스크립트 파일로 받는 셸 · `source -- …` · 옵션 달린 투명한 앞붙임 · `|&`
    pytest.param(_script("bash /dev/stdin <<'EOF'", _POST_DIRTY), id="shell-reading-the-stdin-path"),
    pytest.param(_script("bash -- /dev/stdin <<'EOF'", _POST_DIRTY), id="shell-reading-the-stdin-path-after-dashes"),
    pytest.param(_script("sh /dev/fd/0 <<'EOF'", _POST_DIRTY), id="shell-reading-fd-0"),
    pytest.param(_script("source -- /dev/stdin <<'EOF'", _POST_DIRTY), id="source-with-double-dash"),
    pytest.param(_script("command -p bash <<'EOF'", _POST_DIRTY), id="command-p-prefix"),
    pytest.param(_script("env -i bash <<'EOF'", _POST_DIRTY), id="env-i-prefix"),
    pytest.param(_script("env -u HOME bash <<'EOF'", _POST_DIRTY), id="env-option-with-a-value"),
    pytest.param(_script("exec -a sh bash <<'EOF'", _POST_DIRTY), id="exec-a-prefix"),
    pytest.param(_script("cat <<'EOF' |& bash", _POST_DIRTY), id="pipe-and"),
    # 권한을 바꿔 실행하는 앞붙임 · 그 옵션(Grok aac95f30 재판정) / privilege-changing prefixes and their options
    pytest.param(_script("sudo bash <<'EOF'", _POST_DIRTY), id="sudo-prefix"),
    pytest.param(_script("sudo -E -u root bash <<'EOF'", _POST_DIRTY), id="sudo-options-with-a-value"),
    pytest.param(_script("sudo -- bash <<'EOF'", _POST_DIRTY), id="sudo-double-dash"),
    pytest.param(_script("doas bash <<'EOF'", _POST_DIRTY), id="doas-prefix"),
    pytest.param(_script("time -p bash <<'EOF'", _POST_DIRTY), id="time-boolean-option"),
    pytest.param(_script("/usr/bin/time -o t.txt bash <<'EOF'", _POST_DIRTY), id="time-binary-option-with-a-value"),
    pytest.param("gh pr view 1 && " + _script("sudo bash <<'EOF'", _POST_DIRTY), id="read-only-gh-outside-sudo"),
    # 읽기만 하는 gh 가 바깥에 있어도 셸 heredoc 은 다시 잰다(읽기 지름길보다 먼저 · Cursor #1984 High)
    pytest.param("gh pr view 1 --json title && " + _script("bash <<'EOF'", _POST_DIRTY), id="read-only-gh-outside"),
    # 안쪽 cd 는 안쪽 판정이 따라간다 — `sub/clean.md` 는 꼴이 든 파일이다(Grok bce99c18)
    pytest.param(_script("bash <<'EOF'", "cd sub", _POST_CLEAN), id="inner-cd"),
    # 바깥 cd 는 안쪽 판정의 기준 폴더다 / an outer cd sets the inner base
    pytest.param("cd sub && " + _script("bash <<'EOF'", _POST_CLEAN), id="outer-cd"),
    # 따라가지 못하는 디렉터리 바꾸기 뒤의 상대 경로는 못 잰다 / unmodelled dir change: relative paths unread
    pytest.param("pushd sub && " + _script("bash <<'EOF'", _POST_CLEAN), id="unmodelled-dir-change"),
]


@pytest.mark.parametrize("command", _EXECUTED)
def test_a_gh_call_in_a_heredoc_a_shell_runs_is_judged_as_a_command(command, bodies, monkeypatch, capsys):
    """🔴 셸이 실행하는 heredoc 안의 gh — 본문 파일을 읽어 재거나 못 잰 것으로 막는다(오늘까지는 글로만 세어 통과했다)."""
    result = _hook(monkeypatch, capsys, command, bodies)
    assert _denied(result), command


_STAYS_ALLOWED = [
    # 짝 대조군 — 같은 꼴에서 본문이 깨끗하면 통과한다(«셸 heredoc 이면 다 막기» 가 아니다)
    pytest.param(_script("bash <<'EOF'", _POST_CLEAN), id="executed-clean-body"),
    pytest.param(_script("cat <<'EOF' | bash", _POST_CLEAN), id="piped-clean-body"),
    pytest.param(_script("bash <<'EOF'", "gh pr view 1 --json title"), id="executed-read-only"),
    pytest.param("gh pr view 1 --json title && " + _script("bash <<'EOF'", "gh pr view 2 --json title"),
                 id="read-only-outside-and-inside"),
    pytest.param("cd sub && " + _script("bash <<'EOF'", "gh pr view 1 --json title"), id="outer-cd-read-only"),
    pytest.param("pushd sub && " + _script("bash <<'EOF'", "gh pr view 1 --json title"), id="unmodelled-dir-read-only"),
    # 데이터인 heredoc — 실행하지 않는다 / data heredocs are not run
    pytest.param(_script("cat > run.sh <<'EOF'", _POST_DIRTY), id="written-to-a-file"),
    pytest.param(_script("bash -c 'cat > run.sh' <<'EOF'", _POST_DIRTY), id="stdin-of-bash-dash-c-is-data"),
    pytest.param(_script("bash -sc 'cat > run.sh' <<'EOF'", _POST_DIRTY), id="dash-c-wins-over-dash-s"),
    pytest.param(_script("bash -e run.sh <<'EOF'", _POST_DIRTY), id="script-file-operand-gets-stdin-as-data"),
    pytest.param(_script("bash -- run.sh <<'EOF'", _POST_DIRTY), id="script-file-after-double-dash"),
    # 앞붙임의 `--` 뒤 낱말은 `-` 로 시작해도 실행할 프로그램이다 — 그 프로그램의 stdin 은 데이터(Grok aac95f30)
    pytest.param(_script("sudo -- -x bash <<'EOF'", _POST_DIRTY), id="program-named-like-an-option-after-double-dash"),
    pytest.param(_script("bash 3<<'EOF'", _POST_DIRTY), id="heredoc-on-another-fd-is-not-stdin"),
    pytest.param(_script("gh pr comment 1 --body-file - <<'EOF'", "use gh pr comment --body-file dirty.md"),
                 id="published-text-mentioning-gh"),
    pytest.param(_script("py -3 - <<'EOF'", "print('gh pr view 1')"), id="python-heredoc-out-of-scope"),
]


@pytest.mark.parametrize("command", _STAYS_ALLOWED)
def test_honest_and_data_heredocs_stay_allowed(command, bodies, monkeypatch, capsys):
    result = _hook(monkeypatch, capsys, command, bodies)
    assert not _denied(result), _reason(result)


# witness-corpus: 셸 · source 를 목록 글자와 다르게 부르는 꼴(경로 · 따옴표 · 대소문자 · 투명한 앞붙임 · 이스케이프)과 목록 밖의 복합 명령 낱말 — 셸 문법에서 고른 것
_SPELLED_OUTSIDE_THE_LISTS = [
    _script("/bin/sh -s <<'EOF'", _POST_DIRTY),
    _script('"/usr/bin/bash" <<\'EOF\'', _POST_DIRTY),
    _script("SH.EXE <<'EOF'", _POST_DIRTY),
    _script("env bash <<'EOF'", _POST_DIRTY),
    _script("command source /dev/stdin <<'EOF'", _POST_DIRTY),
    _script("\\. \"/dev/stdin\" <<'EOF'", _POST_DIRTY),
    'F=clean.md; function w { F=dirty.md; }; w; gh pr comment 1 --body-file "$F"',
    'F=clean.md; coproc { F=dirty.md; }; gh pr comment 1 --body-file "$F"',
]


@pytest.mark.parametrize("command", _SPELLED_OUTSIDE_THE_LISTS)
def test_shells_and_compound_words_spelled_outside_the_lists_are_still_caught(command, bodies, monkeypatch, capsys):
    """목록 글자에 없는 꼴도 정규화(이름 · 앞붙임)나 다른 판정(목록 밖 머리 = 쓰기)으로 막힌다."""
    assert _denied(_hook(monkeypatch, capsys, command, bodies)), command


def test_heredocs_nested_too_deep_are_not_measured(bodies, monkeypatch, capsys):
    """셸 heredoc 을 다시 판정하는 깊이에는 상한이 있다 — 넘으면 못 잰 것이다(얕은 중첩은 대조군으로 통과)."""
    def nested(depth: int) -> str:
        text = "gh pr view 1 --json title"
        for level in range(depth):
            text = _script(f"bash <<'L{level}'", text, closer=f"L{level}")
        return text

    assert not _denied(_hook(monkeypatch, capsys, nested(2), bodies))
    result = _hook(monkeypatch, capsys, nested(5), bodies)
    assert _denied(result) and "heredoc" in _reason(result)


# --- 2. 복합 명령 안의 대입 --------------------------------------------------------------------------------------

_CONDITIONAL_REBIND = [
    pytest.param('F=clean.md; if true; then F=dirty.md; fi; gh pr comment 1 --body-file "$F"', id="then-same-line"),
    pytest.param('F=dirty.md\nif false; then\nF=clean.md\nfi\ngh pr comment 1 --body-file "$F"', id="then-own-line"),
    pytest.param('F=clean.md; { F=dirty.md; }; gh pr comment 1 --body-file "$F"', id="group"),
    pytest.param('F=clean.md; while true; do F=dirty.md; break; done; gh pr comment 1 --body-file "$F"', id="loop"),
    pytest.param('F=clean.md; if false; then :; else F=dirty.md; fi; gh pr comment 1 --body-file "$F"', id="else"),
    # 게시될 인라인 글 — 복합 명령 안의 다른 명령(`read`)도 그때까지의 값을 모두 잊게 한다
    pytest.param('T=hello; if true; then read T; fi; gh pr comment 1 --body "$T"', id="inline-text-read-inside"),
    # case 갈래의 `패턴 )` 는 서브셸을 닫지 않는다 — 갈래 안의 대입도 모른다(Grok aac95f30 · 인라인 글은 경로 판정이 없다)
    pytest.param('T="$(cat dirty.md)"\ncase y in\nx )\nT=hello\n;;\nesac\ngh pr comment 1 --body "$T"',
                 id="case-arm-with-a-spaced-paren"),
]


def test_a_subshell_assignment_is_unknown_too(bodies, monkeypatch, capsys):
    """`( F=x )` 는 바깥 F 를 바꾸지 않지만 모르는 것으로 둔다 — 드문 오탐을 받아들인다(Grok bce99c18). 닫힌 뒤의 대입은 잰다."""
    assert _denied(_hook(monkeypatch, capsys, 'F=clean.md; ( F=dirty.md ); gh pr comment 1 --body-file "$F"', bodies))
    after = _hook(monkeypatch, capsys, '( F=dirty.md ); F=clean.md; gh pr comment 1 --body-file "$F"', bodies)
    assert not _denied(after), _reason(after)


@pytest.mark.parametrize("command", _CONDITIONAL_REBIND)
def test_a_path_assigned_inside_a_compound_command_is_not_measured(command, bodies, monkeypatch, capsys):
    """🔴 복합 명령 안의 대입 — 마지막 글자 대입으로 잰 파일이 bash 가 올리는 파일이 아닐 수 있다."""
    assert _denied(_hook(monkeypatch, capsys, command, bodies)), command


_TRACKED = [
    # 대조군 — 복합 명령 밖의 대입은 지금처럼 마지막 글자 값으로 잰다
    pytest.param('F=dirty.md; F=clean.md; gh pr comment 1 --body-file "$F"', id="last-literal-at-top-level"),
    pytest.param('if true; then echo ok; fi; F=clean.md; gh pr comment 1 --body-file "$F"', id="after-the-compound-closes"),
    pytest.param('F=clean.md\nif test -f clean.md; then\necho ok\nfi\ngh pr comment 1 --body-file "$F"',
                 id="compound-without-assignment"),
    pytest.param('( ( true ) ); F=clean.md; gh pr comment 1 --body-file "$F"', id="nested-subshells-close-on-one-line"),
    # 닫는 괄호 뒤의 재지정은 그 묶음에 붙는다 — 묶음은 닫혔다(Grok aac95f30 재판정)
    pytest.param('( true ) >/dev/null 2>&1; F=clean.md; gh pr comment 1 --body-file "$F"',
                 id="subshell-closed-before-its-redirections"),
    pytest.param('{ true; } > /dev/null; F=clean.md; gh pr comment 1 --body-file "$F"',
                 id="group-closed-before-a-spaced-redirection"),
    pytest.param('( true ) > /dev/null; F=clean.md; gh pr comment 1 --body-file "$F"',
                 id="subshell-closed-before-a-spaced-redirection"),
]


@pytest.mark.parametrize("command", _TRACKED)
def test_a_top_level_assignment_is_still_measured(command, bodies, monkeypatch, capsys):
    result = _hook(monkeypatch, capsys, command, bodies)
    assert not _denied(result), _reason(result)
