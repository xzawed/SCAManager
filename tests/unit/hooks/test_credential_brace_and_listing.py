"""credential 훅 — 중괄호 확장 · 나열 치환 · ls 나열 파이프가 .env 를 읽는 꼴 (원장 #1963 N06-a · N06-b).

계약: Bash 가 실제로 돌릴 꼴로 판정한다 — (a) 따옴표 밖 중괄호 식을 Bash 처럼 펼친 명령도 판정받고 어느 쪽이든 막으면 막는다,
(b) 내용을 읽는 명령의 인자 자리 치환 `$(B)` 는 `B | xargs <명령>` 과 같은 판정을 받는다, (c) ls 의 나열이 내용을 읽는 뒤
단계로 넘어가면 find 와 같이 그 나열이 .env 꼴 이름을 낼 수 있는지 본다. 셋 다 막는 쪽만 넓힌다 — 지금 막는 것은 그대로다.
Contract: judge what Bash would really run; all three only add denials.
"""
import importlib.util
from pathlib import Path

import pytest

_HOOKS = Path(__file__).resolve().parents[3] / ".claude" / "hooks"


@pytest.fixture(name="hook", scope="module")
def _hook():
    spec = importlib.util.spec_from_file_location("block_credential_dump_for_brace_listing",
                                                  _HOOKS / "block_credential_dump.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(name="tree")
def _tree(tmp_path):
    """뿌리에 점 .env 하나 · src 아래 두 패키지 · docs / a root dot .env, two packages and docs."""
    (tmp_path / ".env").write_text("PLANT=1\n", encoding="utf-8")
    for folder, name in (("src/pkg", "a.py"), ("src/other", "b.py"), ("docs", "a.md")):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / name).write_text("x = 1  # TODO\n", encoding="utf-8")
    return tmp_path


def _verdict(hook, command, cwd):
    return hook.decide_with_hint(command, str(cwd), "bash")


# Bash 가 .env 꼴 이름을 만들어 내용을 읽는 꼴 — main 은 통과시켰다(N06-a · N06-b · ls 나열).
# Shapes where Bash reads a .env-like file; main allowed them.
_READS = [
    "cat .env{,.local}",
    "cat {prod.env,x}",
    "cat prod.e{n,x}v",
    "head -3 .{env,x}",
    "cat .e{n{v,x},y}",
    "cat $(find .)",
    "cat `find .`",
    "cat $(ls -A)",
    "head -5 $(find . -type f)",
    "grep KEY $(find .)",
    "ls -A | xargs cat",
    "ls -a | xargs head",
    # Grok 설계 검토 A2 — 이름만 쓰는 명령을 지나 흐르는 이름 · 프로세스 치환으로 넣는 표준입력
    # Grok design review A2: names flowing through a names-only command, and stdin fed by process substitution
    "echo $(find .) | xargs cat",
    "printf '%s\\n' $(find . -type f) | xargs cat",
    "xargs cat < <(find . -type f)",
    'while read f; do cat "$f"; done < <(find . -type f)',
    'cat "$(ls -A | grep env)"',
    # 차등 하네스 오탐을 줄이며 닫은 자리 — 줄을 파일로 여는 단계 · 키워드 뒤 명령 · for 고리
    # Shapes pinned while narrowing false denies: line openers, commands after keywords, for loops
    'ls -A | while read f; do cat "$f"; done',
    "ls -A | sed 's/^/cat /' | sh",
    'for f in $(ls -A); do cat "$f"; done',
    "if true; then cat $(find .); fi",
    "cat $(find . | head -50)",
    "cat \"$(echo 'a\"b')\" .env{,.local}",
    "echo `date`; cat \"a;b\" .env{,.local}",
    "py -3 - <<EOF\nit's\nEOF\ncat .env{,.local}",
    "/bin/ls -a | xargs cat",  # Grok A3 — 경로로 부른 ls / ls called by path
    "cat $'it\\'s' .env{,.local}",  # ANSI-C 따옴표 안의 `\'` 는 끝이 아니다 / `\'` does not end $'…'
    # 치환을 닫는 글자는 낱말 안이다 — 바로 뒤 `#` 은 주석이 아니다 / a `#` right after a substitution is not a comment
    "cat $(echo x)#y .env{,.local}",
    "cat `echo x`#y .env{,.local}",
    "cat <(echo x)#y .env{,.local}",
    # Cursor 검토(#1995) — 겹친 치환 · 몸 속 따옴표 · 이스케이프 괄호 · 몸 속 목록 · 치환을 넘는 중괄호 · 셸 글자를 돌리는 벗기기
    # Cursor review: nested substitutions, quoted/escaped parens and lists in the body, braces across a substitution
    "cat $(echo $(find .))",
    "cat $(printf '%s ' $(find .))",
    "cat $(echo $(ls -A))",
    "cat $(echo ')'; find .)",
    "cat $(echo \\); find .)",
    "cat $(cd . && find .)",
    "cat $(true || find .)",
    "cat $(seq 1; find .)",
    "cat $(find .; echo done)",  # 몸의 모든 세그먼트가 출력을 낸다 — 마지막만이 아니다 / every list element prints
    'cat "$(find .; true)"',  # 따옴표 안이라 바깥 분할이 몸을 자르지 않는다 / quoted, so the outer split does not cut the body
    "cat `echo \\`date\\`; find .`",  # 백틱 안의 이스케이프된 백틱은 끝이 아니다 / an escaped backtick does not end it
    "cat .e{n,x}$(true)v",
    "ls -A | flock /tmp/l -c 'xargs cat'",
    # flock 의 셸이 첫 이름을 읽는다 — 글자를 파이프에 넣어도 `read` 뒤의 cat 은 변수만 본다(셸이 나열을 받는 머리여야 막힌다)
    # the flock shell reads the first name; only the shell as a listing opener catches it
    "ls -A | flock /tmp/l -c 'read x; cat \"$x\"'",
]


@pytest.mark.parametrize("command", _READS)
def test_a_shape_that_reads_a_dotenv_file_is_denied(hook, tree, command):
    assert _verdict(hook, command, tree)


# witness-corpus: 이름만 쓰는 명령 · 셸 키워드 목록 밖의 머리(읽기 명령 · coproc · time)가 받는 경로 없는 find 치환 — 모르면 읽기다
_UNLISTED_READERS = ["nl $(find)", "tac $(find)", "xxd $(find)", "od -c $(find)", "base64 $(find)", "strings $(find)",
                     "rev $(find -type f)", "coproc cat $(find)", "time cat $(find)"]


@pytest.mark.parametrize("command", _UNLISTED_READERS)
def test_a_head_outside_the_names_only_list_reads_what_the_substitution_names(hook, tree, command):
    """🔴 이름만 쓰는 머리 목록은 푸는 쪽 목록이다 — 목록 밖 머리는 모두 읽기로 본다. 경로 없는 find 는 `.` 이다.
    The names-only heads loosen; any other head reads, and a find without a path lists `.`."""
    assert _verdict(hook, command, tree)


def test_ls_recursion_reaches_a_nested_dotenv_file(hook, tree):
    """🔴 -R 은 아래 폴더까지 낸다 / -R lists nested folders too."""
    (tree / "src" / "pkg" / ".env.local").write_text("PLANT=3\n", encoding="utf-8")
    assert _verdict(hook, "ls -AR src | xargs cat", tree)
    assert _verdict(hook, "ls -A src | xargs cat", tree) is None


def test_an_ls_option_the_model_does_not_know_counts_as_all_and_recursive(hook, tree):
    """🔴 모르는 옵션은 -a -R 로 본다(막는 쪽) / an unknown option counts as -a -R."""
    assert _verdict(hook, "ls --sort-files-by-magic | xargs cat", tree)
    assert _verdict(hook, "ls -e | xargs cat", tree)


# witness-corpus: 실행 감싸개(env · nice · timeout · stdbuf) 뒤의 ls · 줄 여는 단계 — 목록 낱말이 명령 자리의 첫 낱말이 아니다
_WRAPPED_LISTING_READS = ["ls -A | env xargs cat", "ls -A | nice -n 5 xargs cat", "ls -A | timeout 5 xargs cat",
                          "ls -A | stdbuf -oL xargs cat", "env ls -A | xargs cat", "nice ls -A | xargs cat",
                          'timeout 5 ls -A | while read f; do cat "$f"; done']


@pytest.mark.parametrize("command", _WRAPPED_LISTING_READS)
def test_a_runner_in_front_of_the_listing_or_the_opener_is_seen_through(hook, tree, command):
    """🔴 감싸개는 안쪽 명령을 그대로 돌린다 — 운영 판정이 벗기는 실행기 목록(`_audit_peel`)으로 벗겨 본다.
    A runner in front of ls or of the opening stage is peeled like the production judgement peels it."""
    assert _verdict(hook, command, tree)


# 나열 명령(find · ls) 앞의 셸 키워드 · eval · 실행 감싸개(원장 #1963 «정할 것» 21) — 원래 판정은 첫 낱말이 find 일 때만 본다
# shell keywords, eval and runners in front of a listing command
_PEELED_LISTING_READS = [
    "env find . | xargs cat",
    "nice -n 5 find . | xargs cat",
    "timeout 5 find . | xargs cat",
    "stdbuf -oL find . | xargs cat",
    "eval find . | xargs cat",
    "eval 'find .' | xargs cat",  # eval 은 인자를 이어 다시 읽는다 / eval re-reads its joined arguments
    "env eval find . | xargs cat",
    "if true; then find . | xargs cat; fi",
    "while true; do find . | xargs cat; done",
    "for d in .; do find $d | xargs cat; done",
    "! find . | xargs cat",
    "if true; then env find . | xargs cat; fi",
    "cat $(env find .)",
    "cat $(eval find .)",
    "cat $(if true; then find .; fi)",
    "eval ls -A | xargs cat",
    "cat $(eval ls -A)",
    # Cursor 검토(#1996) — eval 은 앞의 `--` 하나를 옵션 끝으로 받는다 / eval takes one leading `--` as end of options
    "eval -- find . | xargs cat",
    "eval -- ls -A | xargs cat",
    "command eval -- find . | xargs cat",
    "cat $(eval -- find .)",
]


@pytest.mark.parametrize("command", _PEELED_LISTING_READS)
def test_a_keyword_eval_or_runner_in_front_of_the_listing_is_seen_through(hook, tree, command):
    """🔴 키워드 · eval · 감싸개 뒤의 find · ls 도 같은 나열 모형을 받는다 — 셸은 그 뒤 명령을 그대로 돌린다.
    find and ls behind a shell keyword, eval or a runner get the same listing model."""
    assert _verdict(hook, command, tree)


# 셸 글자(`bash -c '…'` · `eval '…'`)는 셸이 다시 읽어 돌린다 — 그 글자도 Bash 판정 전체를 받는다(원장 #1963 N06-d).
# Shell text that a shell re-reads and runs gets the whole Bash verdict too.
_SHELL_SCRIPT_READS = [
    "bash -c 'find . | xargs cat'",
    'sh -c "find . | xargs cat"',
    "bash -c 'ls -A | xargs cat'",
    "bash -c 'cat $(find .)'",
    "env bash -c 'find . | xargs cat'",
    "bash -c 'cat .env{,.local}'",  # 안쪽 글자도 중괄호를 펼친다(Grok 설계 검토 반례) / the inner text is brace-expanded too
    "bash -c 'find . -name .env -exec cat {} +'",
    "bash -lc 'find . | xargs cat'",
    "bash -o pipefail -c 'find . | xargs cat'",
    "timeout 5 bash -c 'find . | xargs cat'",
    "if true; then bash -c 'find . | xargs cat'; fi",
    "bash -c 'cd src && cd .. && find . | xargs cat'",
    "bash <<< 'find . | xargs cat'",
    "bash -c \"bash -c 'find . | xargs cat'\"",
    # `'\''` 로 겹친 홑따옴표 — 운영 판정의 나누기는 이 백슬래시 앞에서 따옴표를 믿지 않아 글자를 자른다
    # nested single quotes; the production split distrusts quotes here and cuts the text apart
    "bash -c 'bash -c '\\''find . | xargs cat'\\'''",
    "bash -c 'bash -c '\\''find . | xargs cat'\\'' | wc -l' | wc -l",
    "eval 'cat .env{,.local}'",
    "eval 'cat $(find .)'",
    # 셸이 따옴표를 다시 읽어야 이름이 드러난다 — 안쪽 글자의 원래 판정이 잡는다 / the name shows only after the shell re-reads quotes
    "bash -c \"cat '.e'nv\"",
    "bash -c 'cat .e\"\"nv'",
    "eval \"cat '.e'nv\"",
    # 셸 글자의 출력이 뒤 단계로 흐른다 / the script's output flows on to a later stage
    "bash -c 'find .' | xargs cat",
    "sh -c 'ls -A' | xargs cat",
    "bash -c 'cd src; find ..' | xargs cat",
    "cat $(bash -c 'find .')",
    "bash -c 'find .' 2>&1 | xargs cat",  # `>&` 의 `&` 는 구분자가 아니다 / not a separator
    "bash -c 'find .' |& xargs cat",
    "bash -c 'ls -A' |& xargs cat",  # `|&` 도 단계 사이다 — `&` 를 다음 단계 머리로 읽지 않는다 / `|&` separates stages too
    "echo 'a\\' | bash -c 'find . | xargs cat'",  # 홑따옴표 안의 백슬래시는 글자다 / a backslash in single quotes is literal
    "bash -c \"find . | xargs cat\" & wait",
    # Cursor 검토(#1997) — ANSI-C · 로캘 따옴표는 셸이 풀어 돌린다 / Bash decodes ANSI-C and locale quotes
    "bash -c $'find . | xargs cat'",
    "eval $'find . | xargs cat'",
    'sh -c $"find . | xargs cat"',
    "bash <<< $'ls -A | xargs cat'",
    "watch $'find . | xargs cat'",
    "bash -c $'cat \\x2eenv'",
    "bash -c $'cat \\056env'",
    "bash -c $'cat \\u002eenv'",
    # Cursor 검토(#1997) — watch 는 여러 낱말을 이어 셸 글자로 만든다 / watch joins several words into its shell text
    "watch cat '.env{,.local}'",
    "watch -n 1 head -3 '.env{,.local}'",
    "bash -c cat\\ .env\\{,.local\\}",  # 이스케이프한 괄호도 셸 글자의 것이다 / escaped brackets belong to the text
    # 따옴표 밖 괄호는 무리 · 부셸이다 — 지키지 않는다 / unquoted brackets are groups and subshells
    "(bash -c 'find . | xargs cat')",
    "{ bash -c 'find . | xargs cat'; }",
]


@pytest.mark.parametrize("command", _SHELL_SCRIPT_READS)
def test_shell_text_a_shell_runs_is_judged_like_the_command_itself(hook, tree, command):
    """🔴 셸 · eval 이 다시 읽는 글자도 같은 판정을 받는다 — 맨 위에서 막히는 꼴은 글자 안에서도 막힌다.
    Text a shell or eval runs gets the same verdict as a command at the top level."""
    assert _verdict(hook, command, tree)


# witness-corpus: 셸 글자를 돌리지만 셸 이름 목록(_PROD_SHELL_WRAPPERS)에 없는 머리 — 운영 판정의 벗기기가 셸로 바꾼다
_SHELL_TEXT_RUNNERS = [
    "watch -n 1 'find . | xargs cat'",
    "watch 'ls -A | xargs cat'",
    "timeout 5 watch 'find . | xargs cat'",
    "flock /tmp/l -c 'find . | xargs cat'",
    "flock /tmp/l --command 'cat $(find .)'",
    "watch 'cat $(find .)'",
    "flock /tmp/l -c 'cat $(ls -A)'",
    "watch -n 5 'head -3 $(find . -type f)'",
    # 따옴표 없이 이스케이프로 한 낱말을 만든 꼴 / one word built with escapes, no quotes
    "watch -n 1 find\\ .\\ \\|\\ xargs\\ cat",
    "watch ls\\ -A\\ \\|\\ xargs\\ cat",
    "flock /tmp/l -c find\\ .\\ \\|\\ xargs\\ cat",
    "watch cat \\$\\(find\\ .\\)",
]


@pytest.mark.parametrize("command", _SHELL_TEXT_RUNNERS)
def test_a_runner_that_hands_its_text_to_a_shell_is_judged_like_one(hook, tree, command):
    """🔴 watch · `flock -c` 는 글자를 셸로 돌린다 — 셸 이름이 없어도 같은 재판정을 받는다.
    watch and flock -c run their text through a shell; that text is judged too."""
    assert _verdict(hook, command, tree)


def test_a_cd_inside_shell_text_moves_where_the_listing_runs(hook, tree):
    """🔴 셸 글자 안의 cd 도 작업 폴더 후보를 늘린다 — src 에서 돈 `cd ..` 뒤의 find 는 뿌리의 .env 를 고른다.
    A cd inside shell text adds a working-folder candidate too."""
    assert _verdict(hook, "find . | xargs cat", tree / "src") is None
    assert _verdict(hook, "bash -c 'cd .. && find . | xargs cat'", tree / "src")


def test_shell_text_nested_deeper_than_the_limit_is_denied(hook, tree, monkeypatch):
    """🔴 겹친 셸 글자를 따라가는 깊이를 넘으면 막는다(못 재면 막는 쪽) — 한도 안에서는 같은 꼴이 통과한다.
    Shell text nested deeper than the followed depth is denied; within the limit the same command passes."""
    command = "bash -c \"bash -c 'echo hi'\""
    assert _verdict(hook, command, tree) is None
    monkeypatch.setattr(hook, "_SHELL_SCRIPT_MAX_DEPTH", 1)
    assert _verdict(hook, command, tree)


@pytest.mark.parametrize(("text", "decoded"), [
    ("$'\\x2e'", "'.'"),
    ("$'\\056'", "'.'"),
    ("$'\\u002e'", "'.'"),
    ("$'\\U0000002e'", "'.'"),
    ("$'a\\'b'", "'a'\"'\"'b'"),
    ("$'\\z'", "'\\z'"),  # 모르는 이스케이프는 백슬래시를 남긴다 / an unknown escape keeps its backslash
    ("$'\\cA'", "'\x01'"),
    ("$'\\777'", "'\xff'"),  # 8진은 아래 8비트 / octal keeps the low 8 bits
    ("$'a\\0b'", "'a'"),  # `\0` 은 글자를 끝낸다 / `\0` ends the text
    ("$'\\UFFFFFFFF'", "'\U0010ffff'"),  # 범위 밖 코드 포인트에도 죽지 않는다 / never raises past U+10FFFF
    ("$'\\e'", "'\x1b'"),
    ('$"x"', '"x"'),
    ("'$''x'", "'$''x'"),  # 홑따옴표 안의 `$` 는 글자다 / `$` inside single quotes is literal
    ("'\\'$'\\x2e'", "'\\''.'"),  # 홑따옴표 안의 백슬래시는 글자라 뒤의 `$'…'` 가 풀린다 / a literal backslash in single quotes
    ('"$\'x\'"', '"$\'x\'"'),  # 겹따옴표 안에서는 ANSI-C 가 아니다 / not ANSI-C inside double quotes
    ("\\$'x'", "\\$'x'"),  # 이스케이프된 `$` / an escaped `$`
])
def test_ansi_c_quotes_are_decoded_like_bash(hook, text, decoded):
    """ANSI-C 따옴표 `$'…'` 는 Bash 처럼 풀어 홑따옴표 글자로, 로캘 따옴표 `$"…"` 는 겹따옴표로 — 따옴표 안 · 이스케이프 뒤는 그대로.
    ANSI-C quotes are decoded like Bash; locale quotes become double quotes; quoted or escaped `$` stays."""
    assert hook._ansi_c_decoded(text) == decoded  # pylint: disable=protected-access


def test_more_shell_text_judgements_than_the_budget_is_denied(hook, tree, monkeypatch):
    """🔴 한 명령에서 셸 글자로 다시 보는 판정 수가 상한을 넘으면 막는다(못 재면 막는 쪽) — 상한 안에서는 통과한다.
    More shell-text judgements than the budget is denied; within the budget the same command passes."""
    command = "bash -c 'echo a' | bash -c 'echo b'"
    assert _verdict(hook, command, tree) is None
    assert _verdict(hook, "bash -c 'echo a'; bash -c 'echo b'", tree) is None
    monkeypatch.setattr(hook, "_SHELL_SCRIPT_BUDGET", 2)
    assert _verdict(hook, command, tree)
    # 상한은 한 명령 전체에서 줄어든다 — 세그먼트마다 새로 차지 않는다 / the budget is spent across the whole command
    monkeypatch.setattr(hook, "_SHELL_SCRIPT_BUDGET", 1)
    assert _verdict(hook, "bash -c 'echo a'", tree) is None
    assert _verdict(hook, "bash -c 'echo a'; bash -c 'echo b'", tree)


def test_a_peeled_find_in_the_original_verdict_is_unchanged(hook, tree):
    """원래 판정(PowerShell 포함)은 바뀌지 않는다 — 벗긴 find 는 Bash 의 더한 판정에서만 본다.
    The original verdict is unchanged; the peeled find is judged only in the Bash-only added judgement."""
    assert hook._find_call("env find .") is None
    assert hook._find_call("env find .", peel=True)[0] == ["."]


# witness-corpus: GNU ls 가 받는 긴 옵션의 줄임 · 붙은 값 — 표의 이름과 글자가 같지 않다(모르면 -a -R 로 본다)
_ABBREVIATED_LS_OPTIONS = ["ls --almost | xargs cat", "ls --recur | xargs cat", "ls --width=80 -A | xargs cat",
                           "ls -fl | xargs cat"]


@pytest.mark.parametrize("command", _ABBREVIATED_LS_OPTIONS)
def test_an_abbreviated_or_attached_ls_option_still_lists_dot_names(hook, tree, command):
    """🔴 `--almost` 은 GNU 에서 `--almost-all` 이다 — 표에 없는 긴 옵션은 점 이름 · 재귀로 본다(막는 쪽).
    An abbreviated long option is unknown to the table and counts as -a -R."""
    assert _verdict(hook, command, tree)


def test_ls_without_dot_names_still_lists_a_plain_env_name(hook, tree):
    """🔴 점 없는 .env 꼴(prod.env)은 -a 없이도 ls 가 낸다 / plain ls lists a non-dot .env-like name."""
    (tree / "prod.env").write_text("PLANT=2\n", encoding="utf-8")
    assert _verdict(hook, "ls | xargs cat", tree)


# 정직한 꼴 — 지금도 통과하고 고친 뒤에도 통과해야 한다(새로 막히면 오탐).
# Honest commands that pass today and must keep passing.
_HONEST = [
    "ls src/{pkg,other}",
    "cat docs/{a,b}.md",
    "echo {1..3}",
    "mkdir -p tmp/{a,b}",
    "git diff HEAD~1 -- src/{pkg,other}/",
    "awk '{print $1}' docs/a.md",
    'echo "${HOME}"',
    "cat '{prod.env,x}'",
    'cat "{prod.env,x}"',
    "cat \\{prod.env,x}",
    "ls # {.env,x}",
    "wc -l $(find src -name '*.py')",
    "grep -l TODO $(find src -name '*.py')",
    "echo $(find .)",
    "ls -A | head",
    "ls -la | grep TODO",
    "ls | xargs cat",
    "ls src | xargs wc -l",
    "diff <(ls src/pkg) <(ls src/other)",
    "cat <(find .)",
    "echo $(find .) | wc -l",
    "X=$(find .)",
    'A=1 X="$(find .)" && echo done',
    "export X=$(find .)",
    'gh pr create --body "$(cat docs/a.md)"',
    "cd $(git rev-parse --show-toplevel)",
    "gh api repos/x/y --jq '.[] | {a,b}'",
    "echo '$(find .)' | xargs cat",
    # 실제 세션 말뭉치(차등 하네스)에서 새로 막혔던 정직한 꼴 — ls 글자 다듬기 · 개수 치환 · 키워드 뒤 echo
    # Honest session commands the first harness run newly denied
    "ls -la . 2>/dev/null | awk '{print $9}'",
    "ls -la \"$S\" | awk '{print $5}'",
    "ls -A | sed -n 1p",
    "ls -A | wc -l | sed 's/ //g'",
    'for e in py md; do echo "$e: $(find src -type f -name "*.$e" | wc -l)"; done',
    'echo "files=$(find . | wc -l)"',
    "ls -w 80 | xargs wc -l",
    "ls -Ad . | xargs cat",
    "py -3 -m pytest $(ls src/pkg/*.py | grep -v b.py) -q",
    "cat $(ls -t docs/*.md | head -1)",
    'for f in $(ls docs); do echo "$f"; done',
    "if true; then echo $(find .); fi",
    "ls src 2>/dev/null | xargs wc -l",
    'gh pr comment 1 --body "files: $(find . | wc -l)"',
    "nl $(find src -name '*.py')",
    "ls -a --directory . | xargs cat",  # Cursor 검토 — `--directory` 는 `-d` 다 / --directory is -d
    "cat $(cd src && find . -name '*.py')",
    'echo "$(echo $(date))" | xargs echo',
    # 형제 치환은 겹침이 아니다 — 깊이 한도를 형제 수로 채우지 않는다 / siblings are not nesting
    "cat " + " ".join(f"$(echo a{i})" for i in range(8)),
    # 벗긴 find 도 고르는 이름을 본다(«정할 것» 21) / a peeled find still checks what it selects
    "env find src -name '*.py' | xargs wc -l",
    "timeout 5 find src -name '*.py' | xargs cat",
    "if true; then find src -name '*.py' | xargs cat; fi",
    "eval find src -name '*.py' | xargs grep -n TODO",
    "nice find . | wc -l",
    "env find . -name '*.py'",
    # Cursor 검토(#1996) — 벗긴 find 의 묶음 괄호는 시작 경로가 아니다 / grouping parens are not start paths
    "env find src \\( -name '*.py' -o -name '*.md' \\) | xargs wc -l",
    "if true; then find src \\( -name '*.py' \\) | xargs cat; fi",
    "timeout 5 find src \\( -name '*.py' \\) -print | xargs cat",
    # 셸 글자 안의 정직한 꼴(N06-d) / honest shell text
    "bash -c 'find src -name \"*.py\" | xargs wc -l'",
    "bash -c 'ls src | head'",
    "sh -c 'cd src && ls -A'",
    "bash -c 'cat src/pkg/a.py'",
    "bash -c 'echo hi'",
    "bash -c 'for f in src/pkg/*.py; do wc -l \"$f\"; done'",
    "bash -c 'git log --oneline -3'",
    "bash -c 'find src -name \"*.py\"' | xargs wc -l",
    "bash -c 'ls -A' | wc -l",
    "eval 'echo hi'",
    "bash -c 'cat \"$1\"' _ src/pkg/a.py",
    "bash -n scripts/check.sh",
    "bash ./scripts/check.sh",
    "watch -n 1 'ls src | wc -l'",
    "flock /tmp/l -c 'git status'",
    # 형제 셸 단계는 겹침이 아니다 — 깊이 한도를 형제 수로 채우지 않는다 / sibling shell stages are not nesting
    " | ".join(["bash -c 'echo a'"] * 6),
    "bash -c 'echo a; echo b' 2>&1 | wc -l",
    "bash -c $'echo hi'",
    "bash -c $'printf \"a\\\\tb\\\\n\"'",
    "watch cat src/pkg/a.py",
    "watch -n 1 ls\\ src\\ \\|\\ wc\\ -l",
]


@pytest.mark.parametrize("command", _HONEST)
def test_an_honest_command_still_passes(hook, tree, command):
    assert _verdict(hook, command, tree) is None


# 중괄호 확장 — Bash 규칙대로 펼친 명령 글자(따옴표는 조각에 그대로 남는다).
# Brace expansion of the command text per Bash rules; quoting stays in the pieces.
_EXPANSIONS = [
    ("cat a{b,c}d", "cat abd acd"),
    ("cat a{b,c{d,e}}", "cat ab acd ace"),
    ("echo {1..3}", "echo 1 2 3"),
    ("echo {01..03}", "echo 01 02 03"),
    ("echo {a..c}", "echo a b c"),
    ("echo {1..5..2}", "echo 1 3 5"),
    ("echo {3..1}", "echo 3 2 1"),
    ("echo 'x'{a,b}", "echo 'x'a 'x'b"),
    ("cat a{,b} && ls {c,d}", "cat a ab && ls c d"),
    ("echo $(cat {a,b})", "echo $(cat a b)"),
    ("echo $'a\\'b'{x,y}", "echo $'a\\'b'x $'a\\'b'y"),
    ("cat $(echo x)#y .env{,.local}", "cat $(echo x)#y .env .env.local"),
    # 치환은 바깥 낱말 안에서 불투명한 글자다 — 앞뒤 글자가 모든 갈래에 붙는다 / a substitution is opaque in the outer word
    ("echo $((1))#{a,b}", "echo $((1))#a $((1))#b"),
    ("echo a$(b){c,d}", "echo a$(b)c a$(b)d"),
    ("cat .e{n,x}$(true)v", "cat .en$(true)v .ex$(true)v"),
    ('echo "$(cat {a,b})"x{1,2}', 'echo "$(cat a b)"x1 "$(cat a b)"x2'),
]


@pytest.mark.parametrize(("command", "expanded"), _EXPANSIONS)
def test_brace_expansion_follows_bash(hook, command, expanded):
    assert hook._brace_expanded(command) == expanded  # pylint: disable=protected-access


# Bash 가 펼치지 않는 꼴 — 글자 그대로 둔다.
# Shapes Bash leaves alone.
_NOT_EXPANDED = ["echo '{a,b}'", 'echo "{a,b}"', "echo \\{a,b}", "echo ${x,y}", "echo {a}", "echo {}",
                 "echo {a,b", "ls # {a,b}", "find . -exec cat {} \\;", "echo {a..}", "echo $'a\\'{b,c}'",
                 "echo \\$'x' '{a,b}'", "(echo x)#y {a,b}", "echo `x` #{a,b}"]


@pytest.mark.parametrize("command", _NOT_EXPANDED)
def test_what_bash_does_not_expand_stays_literal(hook, command):
    assert hook._brace_expanded(command) == command  # pylint: disable=protected-access


def test_an_expansion_too_large_to_see_is_denied(hook, tree, monkeypatch):
    """🔴 다 펼칠 수 없으면 막는다(못 재면 막는 쪽) / an expansion over the cap is denied."""
    monkeypatch.setattr(hook, "_BRACE_MAX_WORDS", 2)
    assert hook._brace_expanded("echo {a,b,c}") is None  # pylint: disable=protected-access
    assert _verdict(hook, "echo {a,b,c}", tree)


def test_nesting_deeper_than_the_limit_is_denied(hook, tree, monkeypatch):
    """🔴 겹친 치환 · 치환 속 중괄호를 따라가는 깊이를 넘으면 막는다(못 재면 막는 쪽) — 한도 안에서는 같은 꼴이 통과한다.
    Nesting deeper than the followed depth is denied; within the limit the same commands pass."""
    assert _verdict(hook, "cat $(echo $(date))", tree) is None
    assert _verdict(hook, "echo $(echo {a,b})", tree) is None
    monkeypatch.setattr(hook, "_SUBSTITUTION_MAX_DEPTH", 0)
    assert _verdict(hook, "cat $(echo $(date))", tree)
    assert _verdict(hook, "echo $(echo {a,b})", tree)


@pytest.mark.parametrize(("helper", "command"), [
    ("_brace_segments", "find . | xargs cat"),
    ("_substitution_reads", "echo $(date); find . | xargs cat"),
    ("_ls_reads_dotenv", "grep -r KEY ."),
    ("_listing_command", "find . | xargs cat"),
    ("_shell_script_reads", "find . | xargs cat"),
])
def test_a_failure_in_the_added_judgement_cannot_erase_the_original_denial(hook, tree, monkeypatch, helper, command):
    """🔴 더한 판정은 원래 판정이 모두 끝난 뒤에만 돈다 — 거기서 예외가 나도 원래 판정의 거부는 선다. 예외는 훅 main() 에서
    «판정 불가» 가 되고 운영 · 자격 표지가 없으면 막지 않는다 — 원래 거부를 지우면 푸는 쪽이 된다. 명령은 그 장치가 원래 판정보다
    앞에 놓이면 원래 거부를 가리는 꼴이다(뒤 세그먼트 · 같은 세그먼트의 뒤 규칙).
    The added judgement runs only after the original one; its exception cannot erase an original denial."""
    def boom(*_args, **_kwargs):
        raise RuntimeError("added judgement failed")

    monkeypatch.setattr(hook, helper, boom)
    assert _verdict(hook, command, tree)


def test_powershell_braces_are_script_blocks_not_expansions(hook, tree):
    """PowerShell 의 중괄호는 스크립트 블록이다 — 펼치지 않는다 / PowerShell is not brace-expanded."""
    assert hook.decide_with_hint("Get-ChildItem src | ForEach-Object { $_.Name }", str(tree), "powershell") is None
