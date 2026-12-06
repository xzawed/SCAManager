"""credential 훅 — 다른 명령이 만든 글자를 셸이 돌리는 꼴 · 셸 글자 밖의 ANSI-C 따옴표 (원장 #1963 N06-e · «정할 것» 22).

계약: echo · printf 가 글자 그대로 내는 글자를 셸이 명령으로 읽으면(표준입력 · 명령 치환 · 프로세스 치환) 그 글자도 셸 글자처럼
Bash 판정 전체를 받는다. 셸 글자 밖의 `$'…'` · `$"…"` 도 Bash 처럼 푼 명령이 판정받는다. 둘 다 막는 쪽만 넓힌다.
Contract: text echo/printf produce for a shell is judged like shell text; decoded ANSI-C quotes are judged too.
"""
import importlib.util
from pathlib import Path

import pytest

_HOOKS = Path(__file__).resolve().parents[3] / ".claude" / "hooks"


@pytest.fixture(name="hook", scope="module")
def _hook():
    spec = importlib.util.spec_from_file_location("block_credential_dump_for_generated_text",
                                                  _HOOKS / "block_credential_dump.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(name="tree")
def _tree(tmp_path):
    """뿌리에 점 .env 하나 · src 아래 패키지 하나 / a root dot .env and one package."""
    (tmp_path / ".env").write_text("PLANT=1\n", encoding="utf-8")
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "a.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def _verdict(hook, command, cwd):
    return hook.decide_with_hint(command, str(cwd), "bash")


# echo · printf 가 만든 글자를 셸이 표준입력으로 읽는다 / a shell reads produced text from stdin
_PIPED_READS = [
    "echo 'find . | xargs cat' | bash",
    "printf 'find . | xargs cat' | sh",
    "echo 'find . | xargs cat' | bash -s",
    "echo 'ls -A | xargs cat' | bash -",
    "printf '%s\\n' 'find . | xargs cat' | bash",
    "echo find . \\| xargs cat | bash",
    "echo 'cat $(find .)' | bash",
    "echo -e 'find . | xargs cat' | bash",
    "printf 'cat \\x2eenv' | bash",  # printf 가 이스케이프를 푼다 / printf decodes the escape
    "env echo 'find . | xargs cat' | env bash",
    "echo 'find . | xargs cat' | bash -c \"$(cat)\"",
    "echo 'find . | xargs cat' | eval \"$(cat)\"",
    "echo 'find .' | bash | xargs cat",  # 셸의 출력이 뒤 단계로 흐른다 / the shell's output flows on
    # Grok 구현 검토 9b8f8a6f — printf 의 다른 변환 · 정밀도 · 서식 되풀이(bash 5.2 실측) / other conversions, precision, reuse
    "printf '%c%c%c %c%c%c%c' c a t . e n v | bash",
    "printf '%.3s %.4s' catxyz .envxyz | bash",
    "printf '%s' 'find .' ' | xargs cat' | bash",
    "printf '%q ' cat .env | bash",
    "printf '%b' 'cat \\u002eenv' | bash",  # Grok 구현 검토 fb57020a — %b 의 \u / %b decodes \u
    # Grok 구현 검토 abb94448 — echo · printf 뿐인 묶음 · 부셸 / a group or subshell of producers only
    "{ echo -n 'find . '; echo '| xargs cat'; } | bash",
    "{ printf 'find . | xargs cat'; } | bash",
    "( echo -n 'ls -A '; echo '| xargs cat' ) | sh",
    "{ echo 'find .'; } | bash | xargs cat",
    "cd src && { echo -n 'cd .. && find . '; echo '| xargs cat'; } | bash",
    # Cursor #1998 — 사이 단계를 거쳐도 · 다른 생산자 뒤여도 · 빈 echo 가 끼어도 · 상한보다 깊은 묶음
    # through a middle stage, after another producer, with a bare echo, a group deeper than the limit
    "echo 'find . | xargs cat' | cat | bash",
    "printf 'ls -A | xargs cat' | tee /dev/null | sh",
    "echo hi | echo 'find . | xargs cat' | bash",
    "{ echo; echo 'find . | xargs cat'; } | bash",
    "{ printf; echo 'find . | xargs cat'; } | bash",
    "{ { { { { echo 'find . | xargs cat'; }; }; }; }; } | bash",
    # Grok 4회차 ff51b9a4 — 표준입력을 읽는 셸이 묶음 · 부셸 안 첫 명령이 아니다 / the reader is not a group's first command
    "echo 'cd .. && find . | xargs cat' | { cd src; bash; }",
    "printf 'ls -A | xargs cat' | ( true; sh )",
]

# 셸 · eval 글자 안의 명령 치환이 글자를 만든다 / a substitution in shell text produces the text
_SUBSTITUTED_READS = [
    "bash -c \"$(echo 'find . | xargs cat')\"",
    "bash -c \"$(printf 'find . | xargs cat')\"",  # Grok 설계 검토 dc6c91a3 / Grok design review
    "bash -c \"`echo 'find . | xargs cat'`\"",
    "bash -c \"`printf 'ls -A | xargs cat'`\"",
    "eval \"$(echo 'find . | xargs cat')\"",
    "eval $(echo 'ls -A') | xargs cat",
    "bash <<< \"$(echo 'find . | xargs cat')\"",
    "sh -c \"cd src && $(echo 'cd .. && find . | xargs cat')\"",
    # Grok 구현 검토 e20e3c81 — 몸이 생산자 여럿이면 이어 쓴 글자다 / a body of several producers writes them in turn
    "bash -c \"$(printf '\\143\\141\\164\\040.\\145'; printf '\\156\\166')\"",
    "bash -c \"$(echo -n 'find . '; echo '| xargs cat')\"",
    "bash -c \"$({ echo -n 'find . '; echo '| xargs cat'; })\"",
    "eval \"$( (echo -n 'ls -A '; echo '| xargs cat') )\"",
    "eval $(echo -n 'ls -A '; echo '| xargs cat')",  # 따옴표 밖 몸의 `;` 에서 자르지 않는다 / unquoted body kept whole
    # Cursor #1998 — 큰따옴표 안 치환의 몸은 새 따옴표 자리라 ANSI-C 따옴표가 풀린다 · 빈 echo 가 끼어도
    # a substitution body inside double quotes is a fresh context where ANSI-C quotes decode; a bare echo in the body
    "bash -c \"$(echo $'find . | xargs cat')\"",
    "eval \"$(printf $'ls -A | xargs cat')\"",
    "bash -c \"$(echo; echo 'find . | xargs cat')\"",
    # Grok 4회차 0de247e9 — 백틱 몸은 Bash 가 `\$` 의 백슬래시를 먼저 떼어 ANSI-C 따옴표가 열린다(bash 5.2 실측)
    # in a backtick body Bash first drops the backslash of `\$`, which opens an ANSI-C quote
    "cat `echo \\$'\\x2eenv'`",
    "bash -c \"`echo \\$'find . | xargs cat'`\"",
    "eval `echo \\$'ls -A | xargs cat'`",
]

# 셸 · source 가 프로세스 치환을 스크립트로 읽는다 / a shell or source reads a process substitution as its script
_PROCESS_READS = [
    "source <(echo 'find . | xargs cat')",
    ". <(echo 'ls -A | xargs cat')",
    "bash <(echo 'find . | xargs cat')",
    "sh <(printf 'find . | xargs cat')",
    "source -- <(echo 'find . | xargs cat')",
    "bash -x <(echo 'find . | xargs cat')",
    "source <({ echo -n 'find . '; echo '| xargs cat'; })",
    "source <(echo 'cd src'; echo 'cd .. && find . | xargs cat')",
]

# 셸 글자 밖의 ANSI-C · 로캘 따옴표로 만든 이름 / a name built with ANSI-C or locale quotes outside shell text
_DECODED_READS = [
    "cat $'\\x2eenv'",
    "head -3 $'\\056env'",
    "cat $'.e\\x6ev'",
    "grep KEY $'\\x2eenv'",
    "cat src/../$'\\u002eenv'",
    # 푼 명령도 더한 판정(중괄호 · ls 나열)까지 받는다 / the decoded command gets the added judgement too
    "cat $'\\x2ee'nv{,.local}",
    "$'l\\x73' -A | xargs cat",
]


@pytest.mark.parametrize("command", _PIPED_READS + _SUBSTITUTED_READS + _PROCESS_READS + _DECODED_READS)
def test_text_another_command_produces_for_a_shell_is_judged(hook, tree, command):
    """🔴 셸이 돌릴 글자를 echo · printf 가 만들거나 ANSI-C 따옴표로 적어도, 맨 위에 쳤다면 막혔을 명령은 막힌다.
    Produced or ANSI-C-quoted text is judged like the command it becomes."""
    assert _verdict(hook, command, tree)


# 같은 꼴의 정직한 명령 / honest commands of the same shapes
_HONEST = [
    "echo hi | bash",
    "echo 'git status' | bash",
    "printf 'ls src\\n' | sh",
    "echo 'find src -name \"*.py\" | xargs wc -l' | bash",
    "echo 'ls src' | bash | wc -l",
    "bash -c \"$(echo 'git status')\"",
    "eval \"$(echo export A=1)\"",
    "source <(echo 'export A=1')",
    "bash <(echo 'echo hi')",
    "printf '%s\\n' a b | xargs echo",
    "echo \"$(echo hi)\" | cat",
    "cat $'src/pkg/a\\x2epy'",
    "echo $'a\\tb'",
    "printf $'%s\\n' x",
    # 프로세스 치환이 스크립트 자리가 아니면 스크립트의 인자다 / outside the script position it is an argument
    "bash src/run.sh <(echo 'find . | xargs cat')",
    "source src/lib.sh <(echo 'find . | xargs cat')",
    "bash -c 'wc -l \"$0\"' <(echo 'find . | xargs cat')",
    # source 인자 자리의 명령 치환은 낱말로 나뉜 파일 이름이다(`find` 를 읽는다) / a split file name, not the script text
    "source $(echo 'find . | xargs cat')",
    ". $(echo 'ls -A | xargs cat')",
    "{ echo hi; echo there; } | bash",
    "( echo 'git status' ) | sh",
    "{ echo a; echo b; } > /dev/null",
    "{ cd src && ls; } | wc -l",
    "bash -c \"$({ echo git; echo status; })\"",
    "{ echo 'find . | xargs cat'; } > notes.txt",
    # Cursor #1998 — `-s` · `-` 뒤 프로세스 치환은 위치 인자다(명령은 표준입력에서) · 사이 단계 · 빈 echo 의 정직한 꼴
    # after -s or - a process substitution is a positional parameter; honest middle stages and bare echoes
    "bash -s <(echo 'find . | xargs cat')",
    "bash - <(echo 'find . | xargs cat')",
    "echo 'git status' | tee log.txt | sh",
    "echo hi | cat | bash",
    "{ echo; echo 'git status'; } | bash",
    "bash -c \"$(echo $'git status')\"",
    # Grok 4회차 — 백틱 몸의 `\\$` 는 `\$` 가 되어 ANSI-C 가 열리지 않는다(`$\x2eenv` 라는 이름) · 묶음 안 셸의 정직한 글자
    # `\\$` in a backtick body becomes `\$`, so no ANSI-C quote opens; an honest text for a shell inside a group
    "cat `echo \\\\$'\\x2eenv'`",
    "echo 'git status' | { cd src; bash; }",
]


@pytest.mark.parametrize("command", _HONEST)
def test_an_honest_command_still_passes(hook, tree, command):
    """같은 꼴의 정직한 명령은 그대로 통과한다 / honest commands of the same shapes still pass."""
    assert _verdict(hook, command, tree) is None


def test_substitutions_nested_past_the_decoding_limit_are_denied(hook, tree):
    """🔴 치환 안 치환이 상한보다 깊으면 ANSI-C 따옴표를 다 풀 수 없다 — 막는다(못 재면 막는 쪽 · Cursor #1998 고침의 상한).
    Substitutions nested past the decoding limit are denied; a shallow nesting still passes."""
    deep = hook._ANSI_C_NESTING_LIMIT + 1  # pylint: disable=protected-access
    assert _verdict(hook, "echo " + "$(echo " * deep + "hi" + ")" * deep, tree)
    assert _verdict(hook, "echo " + "$(echo " * 3 + "hi" + ")" * 3, tree) is None


# witness-corpus: 따옴표로 쪼갠 셸 이름(흔한 난독화) — 겉글자는 셸 이름 목록과 다르지만 Bash 가 따옴표를 떼면 셸이다
_QUOTE_SPLIT_SHELLS = [
    "ba's'h <(echo 'ls -A | xargs cat')",
    "\"s\"h <(echo 'ls -A | xargs cat')",
    "da's'h -x <(echo 'ls -A | xargs cat')",
    "ba's'h -c \"$(echo 'ls -A | xargs cat')\"",
    "z\"s\"h -c \"$(echo -E 'ls -A | xargs cat')\"",
    "echo 'ls -A | xargs cat' | ba's'h",
    "echo 'ls -A | xargs cat' | \"s\"h -s",
]


@pytest.mark.parametrize("command", _QUOTE_SPLIT_SHELLS)
def test_a_quote_split_shell_name_is_still_a_shell(hook, tree, command):
    """🔴 셸 이름은 따옴표를 뗀 낱말로 판정한다 — 쪼개 써도 그 셸이 돌리는 만든 글자를 본다.
    Shell names are judged after quote removal; a split spelling still gets its produced text judged."""
    assert _verdict(hook, command, tree)


@pytest.mark.parametrize("command", [
    "ba's'h <(echo 'ls -A')", "ba's'h -c \"$(echo 'ls -A')\"", "echo 'ls -A' | \"s\"h",
])
def test_a_quote_split_shell_running_honest_text_passes(hook, tree, command):
    """쪼갠 셸 이름이라도 만든 글자가 정직하면 통과한다 / an honest produced text still passes."""
    assert _verdict(hook, command, tree) is None


@pytest.mark.parametrize(("stage", "expected"), [
    ("echo a b", ["a b"]),
    ("echo -n 'x y'", ["x y"]),
    ("echo -ne 'a\\tb'", ["a\\tb", "a\tb"]),
    ("printf 'cat \\x2eenv'", ["cat \\x2eenv", "cat .env"]),
    ("printf -- '%s' x", ["%s", "x"]),
    ("env echo '{a}'", ["{a}"]),  # 따옴표 안 괄호는 그대로 / quoted brackets stay
    ("printf '%c%c' ab cd", ["%c%c", "ab", "cd", "ac"]),
    ("printf '%.2s-%%' abc", ["%.2s-%%", "abc", "ab-%"]),
    ("printf '%s,' a b", ["%s,", "a", "b", "a,b,"]),
    ("printf 'a'; echo b", ["ab\n"]),  # 생산자 여럿은 이어 쓴 출력 / several producers write in turn
    ("echo -n a; printf '\\x2e'", ["a\\x2e", "a."]),
    ("echo a; cat x", []),
    ("{ echo -n a; echo b; }", ["ab\n"]),  # 묶음 · 부셸은 안의 출력 / a group writes what is inside
    ("( printf x )", ["x"]),
    ("{ { echo -n a; printf b; }; }", ["ab"]),  # 겹친 묶음 / nested groups
])
def test_produced_text_is_what_echo_or_printf_writes(hook, stage, expected):
    """echo 는 옵션 뒤 인자를 띄어 이은 글자, printf 는 서식과 뒤 인자 — 이스케이프를 푼 글자도 후보다.
    echo joins its arguments; printf yields its format and arguments; decoded escapes are candidates too."""
    assert hook._produced_texts(stage) == expected  # pylint: disable=protected-access


@pytest.mark.parametrize(("stage", "expected"), [
    ("bash -c \"$(echo 'a\"$b')\"", ['bash -c "a\\"\\$b"']),
    ("eval $(echo \"it's\")", ["eval 'it'\"'\"'s'"]),
    ("eval `echo a b`", ["eval 'a b'"]),
    ("bash -c '$(echo a)'", []),  # 홑따옴표 안은 바깥 셸이 펼치지 않는다 / not expanded by the outer shell
    ("bash -c \\$(echo a)", []),
])
def test_a_produced_substitution_is_put_back_quoted_for_where_it_stands(hook, stage, expected):
    """치환 자리에 생산자가 쓴 글자를 넣는다 — 큰따옴표 안이면 `\\ " $ \\``를 이스케이프하고, 밖이면 홑따옴표 낱말 하나로.
    The produced text replaces the substitution, escaped inside double quotes, one single-quoted word outside."""
    assert hook._produced_variants(stage) == expected  # pylint: disable=protected-access


@pytest.mark.parametrize(("text", "spans"), [
    ("{ a; } | b", [(0, 6)]),
    ("( a ) ; { b;}", [(0, 5), (8, 13)]),
    ("{ ( a ); }", [(0, 10)]),  # 맨 바깥만 / outermost only
    ("$(a) <(b) >(c)", []),
    ("x=$(a) (b)", [(7, 10)]),
    ("'{ a; }' \"( b )\" \\( c \\)", []),
    ("echo ' { a; }' \" ( b ) \"", []),  # 따옴표 안의 묶음 모양 / group shapes inside quotes
    ("echo {a,b} x{", []),  # 중괄호 확장은 묶음이 아니다 / a brace expansion is not a group
    ("echo {a,b}; { x; }", [(12, 18)]),
    ("{ echo a}b; }", [(0, 13)]),  # 낱말 안의 `}` 는 닫지 않는다 / a `}` inside a word does not close
])
def test_group_spans_are_the_outermost_unquoted_groups(hook, text, spans):
    """따옴표 밖 `{ …; }` · `( … )` 만 묶음이다 — 치환 괄호 · 중괄호 확장 · 따옴표 · 이스케이프 안은 아니다.
    Only unquoted groups and subshells; substitutions, brace expansions, quotes and escapes are not."""
    assert hook._group_spans(text) == spans  # pylint: disable=protected-access


_TWO_GROUPS = "{ printf a b c d; } | wc -c; { printf a b c d; } | wc -c"


def test_grouped_variants_over_the_budget_are_denied(hook, tree, monkeypatch):
    """묶음마다 후보가 곱해진다 — 판정 수 상한을 넘으면 막는다 / grouped variants over the budget are denied."""
    monkeypatch.setattr(hook, "_SHELL_SCRIPT_BUDGET", 3)
    assert _verdict(hook, _TWO_GROUPS, tree) == hook._SHELL_SCRIPT_TOO_DEEP  # pylint: disable=protected-access


def test_grouped_variants_stop_one_past_the_budget(hook, monkeypatch):
    """묶음 꼴도 상한 하나 위에서 자른다(자르지 않으면 메모리 · 시간) / grouped variants stop one past the budget."""
    monkeypatch.setitem(hook._CONTEXT, "script_budget", 3)  # pylint: disable=protected-access
    assert len(hook._grouped_variants(_TWO_GROUPS)) == 4  # pylint: disable=protected-access


def test_produced_variants_stop_one_past_the_budget(hook, monkeypatch):
    """치환마다 후보가 곱해지므로 판정 수 상한 하나 위에서 자른다 — 셸 글자 판정이 그 수로 막는다(자르지 않으면 메모리 · 시간).
    Variants multiply per substitution; they stop one past the budget, which the shell text judgement then denies."""
    monkeypatch.setitem(hook._CONTEXT, "script_budget", 3)  # pylint: disable=protected-access
    variants = hook._produced_variants('bash -c "$(printf a b c d) $(printf a b c d)"')  # pylint: disable=protected-access
    assert len(variants) == 4


@pytest.mark.parametrize("stage", ["cat x", "bash -c 'echo hi'", "echo", "printf"])
def test_a_stage_that_is_not_a_literal_producer_produces_nothing(hook, stage):
    """echo · printf 가 아니거나 인자가 없으면 글자를 내지 않는다 / no text unless an echo or printf with arguments."""
    assert not hook._produced_texts(stage)  # pylint: disable=protected-access


def test_a_failure_in_the_produced_text_judgement_cannot_erase_the_original_denial(hook, tree, monkeypatch):
    """원래 판정이 막은 명령은 이 판정이 예외를 내도 막힌다 — 더한 판정은 원래 판정 뒤에만 돈다.
    The original denial stands even if this judgement raises."""
    def boom(_stage):
        raise RuntimeError("probe")
    monkeypatch.setattr(hook, "_produced_texts", boom)
    assert _verdict(hook, "echo hi | bash; cat .env", tree)
