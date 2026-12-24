r"""credential 훅 — 같은 꼴로 두 번씩 난 오탐 셋 (원장 #2027 O04 · 사용자 결정 «오탐 꼴 셋만 풀기»).

계약: 세 꼴은 Bash 가 실제로 하는 일대로만 읽는다.
- 큰따옴표 안의 `\"` — 같은 뜻의 홑따옴표 꼴로 바꾼 명령이 같은 판정을 다시 받는다.
- 따옴표 안의 `*` · `?` · `[` — 앞뒤에 치환 · heredoc · 반복문이 있어도 글자다.
- `.{N}낱말.{N}` — 낱말의 앞뒤 문맥을 자르는 꼴은 비밀값 꼴이 아니다. 자격 이름이 들면 비밀값 꼴 그대로다.
Three false-positive shapes that recurred; each is read only as Bash (or grep) really behaves.
"""
import importlib.util
from pathlib import Path

import pytest

_HOOKS = Path(__file__).resolve().parents[3] / ".claude" / "hooks"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, _HOOKS / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(name="hook", scope="module")
def _hook():
    return _load("block_credential_dump_for_recurring_shapes", "block_credential_dump.py")


@pytest.fixture(name="shapes", scope="module")
def _shapes():
    return _load("credential_honest_shapes_for_requote", "credential_honest_shapes.py")


@pytest.fixture(name="tree")
def _tree(tmp_path):
    (tmp_path / ".env").write_text("PLANT=1\n", encoding="utf-8")
    (tmp_path / "prod.env").write_text("PLANT=1\n", encoding="utf-8")
    for name in ("src/a.py", "src/vendor/htmx.min.js", "docs/a.md", "README.md", "README.ko.md"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def _denied(hook, command, cwd):
    return hook.decide_with_hint(command, str(cwd), "bash")


# 실제 세션에서 막힌 명령(폴더 이름만 줄였다) / commands real sessions were denied, folder names shortened
_REAL = [
    pytest.param(
        'py -3.12 -m pip show semgrep 2>&1 | grep -E "^(Name|Version|Location|Requires|Required-by)"; '
        'echo "--- Scripts 안 semgrep 관련:"; ls /c/Python312/Scripts/ | grep -i semgrep; '
        'grep -rn -E "which\\(\\"semgrep|SEMGREP_(BIN|PATH)|\\"semgrep\\"" src/ --include=*.py | head -8',
        id="escaped-quote-1214"),
    pytest.param(
        'p(){ echo; echo "=================== $1 [$2,$3]"; awk -v s="$2" -v e="$3" '
        '\'NR>=s && NR<=e {printf "%d\\t%s\\n", NR, $0}\' "$1"; }; echo "== fork/author grep (src)"; '
        'grep -rn -i "author_association\\|\\bfork\\b\\|is_fork\\|head_repo\\|\\"fork\\"" src --include=*.py | head -10; '
        'echo "(end grep)"; p src/a.py 40 118; p src/a.py 1 30',
        id="escaped-quote-1223"),
    pytest.param(
        'for f in README.md README.ko.md; do echo "$f: h2=$(grep -c \'^## \' $f) tablerows=$(grep -c \'^|\' $f) '
        'mermaid=$(grep -c \'^```mermaid\' $f) imgs=$(grep -c \'<img\' $f)"; done; echo "== numbers per file"; '
        'for f in README.md README.ko.md; do grep -oE \'\\*\\*[0-9]+\\*\\*|[0-9]+ ?(점|points)|0\\.[0-9]+\\.[0-9]+\' $f '
        '| sort | uniq -c | tr \'\\n\' \';\'; echo; done; echo "== backticked tokens only in one README"; '
        'diff <(grep -oE \'`[^`]+`\' README.md | sort -u) <(grep -oE \'`[^`]+`\' README.ko.md | sort -u) | head -40',
        id="quoted-star-loop"),
    pytest.param(
        "S=C:/scratch; grep -n '\\*\\*P2-17\\*\\*' $S/led_1963.md | cut -c1-160; "
        '"$S/venv312/Scripts/python.exe" -X utf8 - "$S" <<\'EOF\'\nimport json, sys\nprint(len(sys.argv))\nEOF\n'
        "grep -n '실행 종료\\|종료 (UTC)\\|종료(UTC)' docs/a.md | head",
        id="quoted-star-before-heredoc"),
    pytest.param(
        'echo "--- defaultPrevented occurrences in htmx (count + 90-char context)"; '
        'grep -o ".\\{90\\}defaultPrevented.\\{60\\}" src/vendor/htmx.min.js | head -5; '
        'grep -c "defaultPrevented" src/vendor/htmx.min.js; '
        'git grep -n "dialog\\|dismiss\\|onsubmit\\|hx-confirm" -- e2e 2>/dev/null | cut -c1-200 | head -30',
        id="context-window-double-quoted"),
    pytest.param(
        "grep -o 'version:\"[0-9.]*\"' src/vendor/htmx.min.js | head -2; echo \"defaultPrevented ctx:\"; "
        "grep -o '.\\{120\\}defaultPrevented.\\{60\\}' src/vendor/htmx.min.js | head -3",
        id="context-window-single-quoted"),
]

# 짝 — 같은 글자를 쓰지만 읽거나 비밀값을 고르는 명령 / same characters, but a read or a secret-shaped search
_STILL_DENIED = [
    # 큰따옴표 안 `\"` / escaped quotes
    pytest.param('grep -rn "a\\"b" .', id="requoted-search-still-recursive-over-dotenv"),
    pytest.param('echo "a\\"b"; cat .env', id="requoted-then-a-read"),
    pytest.param('bash -c "cat \\".env\\""', id="requoted-shell-text-reads"),
    pytest.param('echo \\"; cat .env', id="escaped-quote-outside-quotes"),
    pytest.param('echo "a\\"$(cat .env)"', id="escaped-quote-beside-a-substitution"),
    pytest.param('echo "x\\\\"; cat .env #"', id="escaped-backslash-closes-the-quote"),
    # 따옴표 안 `*` / quoted globs
    pytest.param("for f in a; do cat *env; done", id="loop-with-an-unquoted-glob"),
    pytest.param("for f in a; do grep '\\*' $f; done; cat *env", id="quoted-star-then-an-unquoted-glob"),
    pytest.param("for f in a; do find . -name '*env' | xargs cat; done", id="loop-find-expands-its-own-glob"),
    pytest.param("for f in a; do grep -h '.e*' $f; done | sh", id="loop-output-into-a-shell"),
    pytest.param("grep -h x '.e*' | while echo x; do sh; done", id="search-output-into-a-loop"),
    pytest.param("for f in a; do grep -h '.e*' $f; done <<E | sh\nx\nE", id="loop-end-hidden-by-a-heredoc"),
    pytest.param("echo \"$(case x in a) echo \" .e* \";; esac)\"; cat \".e\"*", id="case-branch-paren"),
    pytest.param("echo \"$(cat *env)\"; grep '\\*' docs/a.md", id="substitution-reads-a-glob"),
    pytest.param("diff <(cat *env) docs/a.md; grep '\\*' docs/a.md", id="process-substitution-reads-a-glob"),
    pytest.param("grep '\\*' docs/a.md; bash <<'EOF'\ncat *env\nEOF", id="heredoc-body-reads-a-glob"),
    # 문맥 창 / context windows
    pytest.param("grep -o '.\\{40\\}' docs/a.md", id="bare-long-repeat"),
    pytest.param("grep -oE 'TOKEN=.{40}' docs/a.md", id="name-then-value"),
    pytest.param("grep -oE '.{5}password.{40}' docs/a.md", id="credential-word-window"),
    pytest.param("grep -oE '.{5}apiKey.{40}' docs/a.md", id="credential-camel-window"),
    pytest.param("grep -oE '.{5}Authorization.{40}' docs/a.md", id="authorization-window"),
    pytest.param("grep -oE '.{5}eyJhbGciOi.{99}' docs/a.md", id="jwt-window"),
    pytest.param("grep -oE '.{0}defaultPrevented.{60}' docs/a.md", id="empty-side-is-a-one-sided-window"),
    pytest.param("grep -oE '.{40}defaultPrevented.{0}' docs/a.md", id="empty-right-side-is-one-sided-too"),
    pytest.param("grep -oE '.{5}ConnectionString.{120}' docs/a.md", id="connection-string-window"),
    pytest.param("grep -oE '.{5}databaseUrl.{100}' docs/a.md", id="database-url-window"),
    pytest.param("grep -oE '.{5}mnemonic.{160}' docs/a.md", id="seed-phrase-window"),
    pytest.param("grep -oE '.{1}sntrys.{80}' docs/a.md", id="token-head-window"),
    pytest.param("grep -oE '.{5}defaultPrevented[a-z0-9]{40}' docs/a.md", id="class-repeat-after-a-word"),
    pytest.param("grep -oE 'defaultPrevented.{40}' docs/a.md", id="window-on-one-side-only"),
    pytest.param("grep -o '.\\{90\\}defaultPrevented.\\{60\\}' .env", id="window-over-dotenv"),
]


@pytest.mark.parametrize("command", _REAL)
def test_a_command_real_sessions_were_denied_now_passes(hook, tree, command):
    """실제로 막혔던 정직한 명령 — 비밀값을 내지 않으므로 연다."""
    assert _denied(hook, command, tree) is None


@pytest.mark.parametrize("command", _STILL_DENIED)
def test_a_read_or_a_secret_shaped_search_stays_denied(hook, tree, command):
    """🔴 짝 — 같은 글자를 써도 읽기 · 비밀값 꼴 검색은 막힌다."""
    assert _denied(hook, command, tree)


@pytest.mark.parametrize("command,marked", [
    ("grep 'a*' f; echo \"$(cat g)\"", True),                      # 치환은 다른 단계에 있다 / substitution elsewhere
    ("diff <(cat g) f; grep 'a*' f", True),
    ("for f in a; do grep 'a*' $f; done", True),
    ("grep 'a*' f; sh <<'E'\nx\nE", True),                         # 히어독 앞 파이프라인 / before the heredoc
    ("grep 'a*' \"$(cat g)\"", False),                             # 같은 단계의 치환 / in the same stage
    ("grep 'a*' <(cat g)", False),
    ("grep 'a*' f | sh <<'E'\nx\nE", False),                       # 히어독이 든 파이프라인 / the heredoc's own pipeline
    ("echo \"$(case x in a) echo \" y \";; esac)\"; grep 'a*' f", False),  # `case` 의 `)` / a case branch's paren
    ("grep 'a*' f; echo $((1+2))", False),
    ("grep 'a*' f; echo ${x}", False),
    ("exec > >(sh); grep 'a*' f", False),
    # 셸 자체의 출력을 돌리거나 이름 붙인 묶음 — 고리 안 출력이 어디로 가는지 이 줄만 봐서는 모른다(Grok 반례)
    # the shell's own output is redirected, or the compound is named and piped later
    ("exec >out; if true; then echo 'a*'; fi; sh out", False),
    ("function f if true; then echo 'a*'; fi; f | sh", False),
    ("coproc if true; then echo 'a*'; fi; sh <&3", False),
    # 치환이 만든 글자를 지금 셸이 돌린다 — 무엇을 돌리는지 이 줄에서 읽을 수 없다(Grok 2차 반례)
    # this shell runs text a substitution made, so the line cannot tell what happens to later output
    ("eval \"$(echo 'exec >out')\"; echo 'a*'; sh out", False),
    (". <(echo 'exec >out'); if true; then echo 'a*'; fi", False),
    ("source <(cat g); echo 'a*'", False),
    ("trap \"$(cat g)\" DEBUG; echo 'a*'", False),
    ("$(echo exec) >out; echo 'a*'; sh out", False),
    ("command \"$(echo exec)\" >out; echo 'a*'; sh out", False),
    ("X=$(cat g) 2>/dev/null; echo 'a*'", True),
    # 치환 · 히어독이 있어 새로 읽는 줄 — 명령 이름을 못 읽거나 지금 셸을 바꾸는 단계가 하나라도 있으면 예전 판정(Cursor #2035)
    # lines read only since substitutions and heredocs are skipped: every stage must be a readable, harmless command
    ("exec >out; echo 'a*'; echo \"$(cat g)\"; sh out", False),
    ("exec >out; echo 'a*'; sh <<'E'\nx\nE", False),
    ("$(echo eval) 'exec >out'; echo 'a*'; sh out", False),
    ("command \"$(echo eval)\" 'exec >out'; echo 'a*'; sh out", False),
    ("builtin \"$(echo eval)\" 'exec >out'; echo 'a*'; sh out", False),
    ("X=$(echo eval); $X 'exec >out'; echo 'a*'; sh out", False),
    ("X=$(echo eval); if $X 'exec >out'; then echo 'a*'; fi; sh out", False),
    ("time $(echo eval) 'exec >out'; echo 'a*'", False),
    ("mapfile -C \"$(echo eval)\" -c 1 a <g; echo 'a*'", False),
    (". ./x; echo 'a*'; sh <<'E'\nx\nE", False),
    ("f() { exec >out; }; f; echo 'a*'; echo \"$(cat g)\"", False),
    ("for f in $(ls); do grep 'a*' $f; done", True),
    ("if [ -f \"$(cat g)\" ]; then grep 'a*' f; fi", True),
    ("grep 'a*' f; echo $(cat g", False),
])
def test_quoted_globs_are_marked_only_where_the_quoting_is_read(hook, monkeypatch, command, marked):
    """🔴 따옴표를 Bash 규칙으로 끝까지 읽은 자리에서만 글자로 본다 — 두 결과가 다 심겨 있다."""
    monkeypatch.setitem(hook._CONTEXT, "shell", "bash")  # pylint: disable=protected-access
    assert (hook._mark_quoted_literals(command) != command) is marked  # pylint: disable=protected-access


# witness-corpus: Bash 문법에서 뒤에 명령이 오지만 키워드 목록에 없는 낱말 — 목록 밖은 예전 판정(막는 쪽)이어야 한다
# Words Bash lets precede a command that the keyword list does not know; they must keep the old, fail-closed reading.
_UNLISTED_LEADING_WORDS = ("time", "!", "command", "nohup", "env")


@pytest.mark.parametrize("word", _UNLISTED_LEADING_WORDS)
def test_a_leading_word_outside_the_keyword_list_keeps_the_old_reading(hook, monkeypatch, word):
    """키워드 목록은 닫힌 허용 목록이다 — 모르는 낱말 뒤의 따옴표 글자는 표지하지 않는다."""
    monkeypatch.setitem(hook._CONTEXT, "shell", "bash")  # pylint: disable=protected-access
    command = f"for f in a; do {word} grep 'a*' $f; done"
    assert hook._mark_quoted_literals(command) == command  # pylint: disable=protected-access


@pytest.mark.parametrize("command,expected", [
    (r'grep "a\"b" f', "grep 'a\"b' f"),
    (r'grep "x\|\"y\"\b" f "z"', "grep 'x\\|\"y\"\\b' f \"z\""),
    (r"""awk '{print "a\"b"}' f; echo "c\"d" """, """awk '{print "a\\"b"}' f; echo 'c"d' """),
])
def test_requote_keeps_the_meaning(shapes, command, expected):
    """큰따옴표 안에서 백슬래시가 푸는 것은 `\\"` 뿐이다 — 나머지 백슬래시는 글자로 남는다."""
    assert shapes.requote(command) == expected


@pytest.mark.parametrize("command", [
    'grep "ab" f',                     # 바꿀 것이 없다 / nothing to change
    r'grep "a\"b' + "'" + r'c" f',     # 홑따옴표가 든 글자 / holds a single quote
    r'grep "a\"\`" f',                 # 큰따옴표 안 `\\`` 도 Bash 가 푼다(Grok 반례) / an escaped backtick is unescaped too
    r'grep "a\"$X" f', r'grep "a\"`x`" f', r'grep "a\"\\" f', r'grep "a\"b" $(x)', r'grep "a\"b" ${x}',
    # 다른 큰따옴표 안의 치환은 따옴표를 새로 연다 / a substitution in another string reopens quoting
    r'grep "a\"b" "$(echo "x")"', r'grep "a\"b" "${x}"', r'grep "a\"b" "`x`"',
    r'grep "a\"b" `x`', r'grep "a\"b" \x', 'grep "a\\"b" f\ncat x', r'grep "a\"b" f # c', r'''grep "a\"b" $'x' ''',
    r'''cat <<E "a\"b"''', r'grep "a\"b', r'''grep "a\"b" 'c''',
])
def test_requote_refuses_what_it_cannot_read(shapes, command):
    """🔴 뜻이 같다고 못 믿는 꼴은 바꾸지 않는다 — 원래 판정이 선다."""
    assert shapes.requote(command) is None


def test_a_failure_in_requote_keeps_the_original_verdict(hook, tree, monkeypatch):
    """🔴 바꿔 쓰기의 예외는 원래 판정을 지우지 않는다."""
    command = 'grep -rn "a\\"b\\|c" src/'
    assert _denied(hook, command, tree) is None

    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(hook.honest_shapes, "requote", broken)
    assert _denied(hook, command, tree)
