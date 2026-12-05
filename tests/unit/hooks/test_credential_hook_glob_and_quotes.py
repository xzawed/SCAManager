"""credential 훅 — 폴더 자리 와일드카드 · 따옴표 안 `#` · 백틱의 오탐 (원장 #1963 N06 P2-56 · P2-58).

## 이 파일이 잠그는 것

1. P2-56 — 폴더 자리의 와일드카드(`src/*/`)는 셸 규칙대로 펼쳐 본다(Bash 는 점 이름을 건너뛰고, PowerShell 은 집는다).
   펼친 폴더 아래에 .env 꼴 파일이 없으면 통과하고, 있으면 막는다. 펼치지 못하면(변수 · 없는 폴더) 지금처럼 막되, 사유는
   «.env 를 읽는다» 가 아니라 «펼치지 못해 무엇을 읽는지 모른다» 다.
2. P2-58 — Bash 에서 홑따옴표 안 · 낱말 가운데의 `#`, 홑따옴표 안 · 이스케이프한 백틱은 따옴표 판정을 무너뜨리지 않는다.
   따옴표 밖 낱말 머리의 `#`(주석)는 그 뒤를 걷는다 — 단 `${…}` · `((…))` · 치환 뒤라 주석이 아닐 수 있으면 걷지 않는다
   (Git Bash 실측: `echo ${x:- #a}; echo AFTER` · `(( y = 2 #3 )); echo AFTER` 는 뒤 명령이 돈다).
3. 계기 뒤집기 — 같은 꼴의 위험한 짝(펼친 폴더 아래의 .env · 따옴표 밖 · 큰따옴표 안 백틱 치환 · 주석이 아닌 `#` 뒤의 읽기)은
   그대로 막는다. 판정은 .env 가 있는 임시 작업 폴더에서 잰다.
"""
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_ROOT / ".claude" / "hooks"))

import block_credential_dump as hook  # noqa: E402

from tests.unit.hooks.test_block_credential_dump import _decide  # noqa: E402


@pytest.fixture(name="tree")
def _tree(tmp_path):
    """루트에 .env(합성 값) · src 아래 보통 폴더 둘 · 점 폴더 하나(그 안에만 .env) · docs."""
    (tmp_path / ".env").write_text("SYNTHETIC_KEY=not-a-real-value\n", encoding="utf-8")
    for folder, name in (("src/pkg", "a.py"), ("src/other", "b.py"), ("docs", "a.md")):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / name).write_text("x = 1  # TODO\n", encoding="utf-8")
    (tmp_path / "src" / ".cache").mkdir()
    (tmp_path / "src" / ".cache" / ".env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    return tmp_path


def _bash(command, cwd):
    return hook.decide_with_hint(command, str(cwd), "bash")


# --- 1. P2-56 폴더 자리 와일드카드 -------------------------------------------------------------------------------

_GLOB_PASSES = [
    pytest.param("grep -rn TODO src/*/", id="recursive-folder-glob"),
    pytest.param("grep -rn TODO src/*/ --include='*.py'", id="recursive-folder-glob-with-include"),
    pytest.param("grep -rn TODO src/p*/ docs/", id="partial-folder-glob-and-a-folder"),
    pytest.param("cat src/*/*", id="direct-read-through-a-folder-glob"),
    pytest.param("head -3 src/*/*.py", id="name-glob-under-a-folder-glob"),
]


@pytest.mark.parametrize("command", _GLOB_PASSES)
def test_a_folder_glob_without_a_dotenv_under_it_passes(tree, command):
    """Bash 의 `*` 는 점 폴더(`src/.cache`)를 집지 않는다 — 펼친 폴더 아래에 .env 꼴이 없으면 읽을 .env 가 없다."""
    assert _bash(command, tree) is None, command


@pytest.mark.parametrize("command", [
    pytest.param("grep -rn TODO src/*/", id="recursive-folder-glob"),
    pytest.param("grep -rn TODO src/p*/ docs/", id="partial-folder-glob-and-a-folder"),
    pytest.param("cat src/*/*", id="direct-read-through-a-folder-glob"),
])
def test_the_same_glob_is_denied_once_a_dotenv_sits_under_an_expanded_folder(tree, command):
    """🔴 짝 — 펼친 폴더(`src/pkg`) 안에 .env 꼴 파일을 심으면 같은 명령이 막힌다(펼친 결과를 실제로 본다)."""
    (tree / "src" / "pkg" / "prod.env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    assert _bash(command, tree) is not None, command


@pytest.mark.parametrize("command", [
    pytest.param("grep -rn DATABASE_URL apps/*/{src,config}/", id="recursive-search"),
    pytest.param("cat apps/*/{config,secrets}/.env*", id="direct-read"),
    pytest.param("cat apps/{web,api}*/config/.env*", id="brace-inside-the-glob-part"),
    pytest.param("find apps/*/{src,config} -type f -exec cat {} +", id="find-start-path"),
    pytest.param("find apps/{web,api}*/ -type f | xargs cat", id="find-start-path-into-xargs"),
])
def test_bash_braces_next_to_a_folder_glob_stay_unknown(tree, command):
    """🔴 고정 검토 wf_71728fd8-bf0(PLAUSIBLE) — Bash 는 중괄호를 글롭보다 먼저 펼친다. 중괄호가 든 경로를 글자로 이어 붙여
    «없음» 으로 읽으면 main 이 막던 모노레포 검색이 열린다 — 대 보지 않고 막는다."""
    for folder in ("apps/web/config", "apps/web/src", "apps/api/src"):
        (tree / folder).mkdir(parents=True)
    (tree / "apps" / "web" / "config" / ".env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    assert _bash(command, tree) is not None, command


@pytest.mark.parametrize("command", [
    pytest.param("find . -name .env > envs.txt && xargs cat < envs.txt", id="names-redirected-to-a-file"),
    pytest.param("find . -name .env -fprint envs.txt; xargs cat < envs.txt", id="names-fprinted-to-a-file"),
    # 커밋 보안 검토 — 뒤 단계 · 다른 세그먼트가 이름을 파일로 남겨도 같다 / a later stage or segment persisting the names
    pytest.param("find . -name .env | sort > envs.txt; xargs cat < envs.txt", id="later-stage-redirects"),
    pytest.param("find . -name .env | tee envs.txt; xargs cat < envs.txt", id="later-stage-tees"),
    pytest.param("exec > envs.txt; find . -name .env; exec > /dev/tty; xargs cat < envs.txt", id="exec-redirect"),
    # 커밋 보안 검토 5차 — 이름만 다루는 단계의 출력 파일 · 끝나지 않은 무해 재지정 꼴
    pytest.param("find . -name .env | sort -o envs.txt; xargs cat < envs.txt", id="sort-output-option"),
    pytest.param("find . -name .env | uniq - envs.txt; xargs cat < envs.txt", id="uniq-output-argument"),
    pytest.param("find . -name .env >&envs.txt; xargs cat < envs.txt", id="ampersand-redirect-to-a-file"),
    pytest.param("find . -name .env >/dev/null.x; xargs cat < /dev/null.x", id="dev-null-lookalike"),
    # 커밋 보안 검토 6차 — 옵션 줄임 · 따옴표 친 옵션 · 값을 받는 uniq 옵션 뒤의 피연산자 둘
    pytest.param("find . -name .env | sort --outp=envs.txt; xargs cat < envs.txt", id="sort-output-abbreviation"),
    pytest.param("find . -name .env | sort '-o' envs.txt; xargs cat < envs.txt", id="sort-quoted-output-option"),
    pytest.param("find . -name .env | uniq -f 1 - envs.txt; xargs cat < envs.txt", id="uniq-value-option-then-output"),
    # 커밋 보안 검토 7차 — 낱말 가운데 `#` · 입력 재지정 뒤의 출력 옵션
    pytest.param("find . -name .env | sort -t# -o envs.txt; xargs cat < envs.txt", id="sort-hash-separator"),
    pytest.param("find . -name .env > /dev/null; find . -name .env | sort < /dev/stdin -o envs.txt; xargs cat < envs.txt",
                 id="sort-output-after-an-input-redirect"),
    # 커밋 보안 검토 8차 — 프로세스 치환 · 따옴표 친 연산자 글자 뒤의 출력 옵션
    pytest.param("find . -name .env | sort <(cat) -o envs.txt; xargs cat < envs.txt", id="sort-after-process-substitution"),
    pytest.param("find . -name .env | sort '|' -o envs.txt; xargs cat < envs.txt", id="sort-quoted-bar-argument"),
    # 커밋 보안 검토 9차 — 따옴표로 쪼갠 명령 이름 · 옵션
    pytest.param("find . -name .env | 's'ort -o envs.txt; xargs cat < envs.txt", id="split-quoted-command-name"),
    pytest.param("find . -name .env | sort '-'o envs.txt; xargs cat < envs.txt", id="split-quoted-option"),
])
def test_a_find_that_writes_names_to_a_file_keeps_its_pattern_values(tree, command):
    """🔴 고정 검토 wf_71728fd8-bf0(EXOTIC) — 고른 이름을 파일로 남기면 다른 세그먼트가 읽는다. 패턴 값을 빼지 않는다(main 처럼)."""
    assert _bash(command, tree) is not None, command


# witness-corpus: uniq 가 둘째 피연산자를 출력 파일로 쓰는 꼴 — 값 옵션 · 표준 입력 표시 · 입력 파일 뒤에도 출력이다
_UNIQ_WRITES = ["uniq -c - names.txt", "uniq -w 3 - names.txt", "uniq -d in.txt names.txt"]


@pytest.mark.parametrize("uniq", _UNIQ_WRITES)
def test_a_uniq_output_operand_keeps_find_pattern_values(tree, uniq):
    """🔴 커밋 보안 검토 6차 — uniq 의 둘째 피연산자는 출력 파일이다. 그 파일을 다른 세그먼트가 읽을 수 있어 패턴 값을 빼지 않는다."""
    assert _bash(f"find . -name .env | {uniq}; xargs cat < names.txt", tree) is not None, uniq


def test_a_find_with_stderr_discarded_still_drops_pattern_values(tree):
    """짝 — 표준 오류를 버리는 재지정은 이름을 파일로 남기지 않는다(P2-57 통과 그대로)."""
    for command in ("find . -name '*.py' -not -path './node_modules/*' 2>/dev/null",
                    "find . -name '*.py' -not -path './x/*' 2>/dev/null | sort | head",
                    "find . -name '*.py' -not -path './x/*' | sort -u | uniq -c | head"):
        assert _bash(command, tree) is None, command


def test_powershell_bang_class_is_literal(tree):
    """🔴 고정 검토 wf_71728fd8-bf0(EXOTIC) — PowerShell 와일드카드엔 부정이 없다. `[!s]` 는 «! 또는 s» 라 services 를 집는다."""
    (tree / "services" / "api").mkdir(parents=True)
    (tree / "services" / "api" / ".env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    for command in ("Get-Content [!s]*\\*\\.env*", "Get-Content [!-x]*\\*\\.env*"):  # 둘째는 `!`..`x` 범위 / a range
        decision, _ = _decide(command, "PowerShell", tree)
        assert decision == "deny", command


def test_a_find_start_path_with_a_folder_glob_is_expanded_too(tree):
    """find 의 시작 경로 · 나열 대상도 같은 펼치기를 쓴다 — 펼친 폴더 아래에 .env 꼴이 없으면 통과, 심으면 막는다(짝)."""
    command = "find src/*/ -type f -exec cat {} +"
    assert _bash(command, tree) is None, "점 폴더(src/.cache)는 Bash `*` 가 집지 않는다"
    (tree / "src" / "other" / "prod.env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    assert _bash(command, tree) is not None


@pytest.mark.parametrize("command", [
    pytest.param("cat src/[^x]kg/*", id="negated-class-in-a-folder"),
    pytest.param("cat src/pkg/[^x]rod.env", id="negated-class-in-the-name"),
    pytest.param("grep -rn TODO s[^x]c/", id="negated-class-recursive"),
])
def test_a_caret_class_is_a_negation_in_bash(tree, command):
    """🔴 Bash 의 `[^x]` 는 «x 가 아닌 글자» 다 — fnmatch 처럼 «`^` 또는 x» 로 읽으면 펼친 결과를 놓친다(커밋 보안 검토)."""
    (tree / "src" / "pkg" / "prod.env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    assert _bash(command, tree) is not None, command


# witness-corpus: 셸 · GNU 글롭이 이름을 집는데 fnmatch 는 그대로 못 읽는 괄호 식 — POSIX 모임 · 동치 모임 · 대조 원소 · 부정
_GLOB_BEYOND_FNMATCH = ["[[:alpha:]]rod.env", "[[:lower:]]rod.env", "[[=p=]]rod.env", "[[.p.]]rod.env",
                        "[^x]rod.env", "[!x]rod.env"]


@pytest.mark.parametrize("name", _GLOB_BEYOND_FNMATCH)
def test_a_glob_beyond_fnmatch_never_opens_a_read(tree, name):
    """🔴 Git Bash 실측 — 이 꼴들은 모두 prod.env 를 집는다. 펼치는 자리 · find 이름 시험 · grep 포함 글롭 어디서든 열리지 않는다."""
    (tree / "src" / "pkg" / "prod.env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    for command in (f"cat src/pkg/{name}", f"find src -name '{name}' -exec cat {{}} +",
                    f"grep -rn KEY --include='{name}' src/"):
        assert _bash(command, tree) is not None, command


# witness-corpus: 셸이 아니라 도구(GNU find · grep · rg)가 푸는 글롭 이스케이프 — 다음 글자를 글자로 읽어 prod.env 를 집는다
_ESCAPED_TOOL_GLOBS = ["prod\\.env", "pr\\od.env", "prod.e\\nv"]
# witness-corpus: rg 글롭의 중괄호 교대 — 펼친 갈래 하나가 prod.env 를 집는다(겹친 중괄호 포함)
_RG_BRACE_GLOBS = ["{prod.env,x}", "{x,{prod,y}.env}", "p{r,s}od.env"]


@pytest.mark.parametrize("glob", _ESCAPED_TOOL_GLOBS)
def test_an_escaped_tool_glob_never_opens_a_read(tree, glob):
    """🔴 커밋 보안 검토 — 패턴 값이 경로 판정에서 빠진 뒤로는 find 모형 · 포함 글롭만 판정한다. 역빗금 이스케이프는 대 보지 않고 막는다."""
    (tree / "src" / "pkg" / "prod.env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    for command in (f"find src -name '{glob}' | xargs cat", f"find src -name '{glob}' -print0 | xargs -0 cat",
                    f"grep -rn KEY --include='{glob}' src/", f"rg -u -g '{glob}' KEY src"):
        assert _bash(command, tree) is not None, command


@pytest.mark.parametrize("glob", _RG_BRACE_GLOBS)
def test_an_rg_brace_glob_is_expanded(tree, glob):
    """🔴 rg 는 `{a,b}` 를 푼다 — 펼친 갈래 하나라도 .env 꼴을 집으면 막는다(커밋 보안 검토)."""
    (tree / "src" / "pkg" / "prod.env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    assert _bash(f"rg -u -g '{glob}' KEY src", tree) is not None


@pytest.mark.parametrize("command", [
    # 글자 모임 안의 쉼표는 교대가 아니다 — 중괄호와 `[` 가 함께면 대 보지 않는다(커밋 보안 검토)
    pytest.param("rg -u -g '{prod.en[v,]}' KEY src", id="comma-inside-a-class"),
    # 두 낱말 나누기가 어긋나면(이스케이프한 공백) 글롭 값을 원래대로 못 읽는다 — 막는 쪽
    pytest.param("rg -u -g x\\ y KEY src", id="tokenizations-disagree"),
])
def test_an_rg_glob_the_hook_cannot_read_as_written_is_denied(tree, command):
    """🔴 글롭 값을 도구가 읽는 그대로 못 읽으면 막는다."""
    (tree / "src" / "pkg" / "prod.env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    assert _bash(command, tree) is not None, command


@pytest.mark.parametrize("command", [
    pytest.param("(cd apps/web && grep -rn DATABASE_URL . --include='*.env*')", id="grep-include-before-a-closing-paren"),
    pytest.param("(cd apps/web; grep -rn DATABASE_URL . --include=*.env*)", id="grep-unquoted-include-before-paren"),
    pytest.param("(cd apps && rg -n DATABASE_URL -g '*.env')", id="rg-glob-before-a-closing-paren"),
])
def test_a_subshell_paren_never_hides_a_glob_value(tree, command):
    """🔴 고정 검토 wf_f6f05372-76a(PLAUSIBLE) — 서브셸의 닫는 괄호가 원래 낱말의 글롭 값에 붙는다. main 의 읽기와 합쳐 막는다."""
    (tree / "apps" / "web").mkdir(parents=True)
    for name in (".env", ".env.local"):
        (tree / "apps" / "web" / name).write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    assert _bash(command, tree) is not None, command


@pytest.mark.parametrize("command", [
    pytest.param("grep -rn KEY apps/ --exclude='*.env)' --exclude='.env*)'", id="grep-quoted-paren-in-an-exclusion"),
    pytest.param("rg -uu KEY apps -g '!*.env)' -g '!.env*)'", id="rg-quoted-paren-in-an-exclusion"),
])
def test_a_quoted_paren_in_an_exclusion_is_not_peeled(tree, command):
    """🔴 커밋 보안 검토 10차 — 제외 글롭의 글자 `)` 를 벗기면 제외가 넓어져 실제로 읽히는 .env 를 뺀다. 제외는 쓴 그대로 대 본다."""
    (tree / "apps" / "web").mkdir(parents=True)
    (tree / "apps" / "web" / ".env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    assert _bash(command, tree) is not None, command


def test_a_bracket_named_folder_is_not_reread_as_a_glob(tree):
    """🔴 Cursor #1991 — 펼친 실제 폴더 이름(`x[1]`)을 다시 글롭으로 읽으면 자기 자신과 맞지 않아 그 안의 .env 를 놓친다."""
    (tree / "x[1]").mkdir()
    (tree / "x[1]" / ".env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    assert _bash("grep -rn KEY x*/", tree) is not None


@pytest.mark.parametrize("command", [
    pytest.param("find $DIR -name x -exec cat {} +", id="find-start"),
])
def test_an_unexpandable_find_start_gives_an_honest_reason(tree, command):
    """Cursor #1991 — 펼치지 못한 find 시작 경로도 «펼치지 못해» 사유로 막는다(«find 가 고른 .env» 가 아니다)."""
    found = _bash(command, tree)
    assert found is not None and "펼치지 못해" in found[0], found


def test_an_rg_brace_glob_that_misses_passes(tree):
    """짝 — 펼친 갈래가 모두 .env 꼴을 못 집으면 통과한다(중괄호를 통째로 «모름» 으로 막지 않는다)."""
    (tree / "src" / "pkg" / "prod.env").write_text("SYNTHETIC_KEY=x\n", encoding="utf-8")
    assert _bash("rg -u -g '*.{py,md}' KEY src", tree) is None


def test_a_caret_class_that_misses_reads_nothing(tree):
    """짝 — `s[^r]c` 는 src 를 집지 않는다(셸은 글자 그대로 넘기고 grep 은 없는 경로라 아무것도 안 읽는다)."""
    assert _bash("grep -rn TODO s[^r]c/", tree) is None


def test_powershell_star_takes_the_dot_folder(tree):
    """🔴 PowerShell 의 `*` 는 점 이름도 집는다 — 같은 꼴이 `src/.cache/.env` 를 읽으니 막는다."""
    decision, _ = _decide("grep -rn TODO src/*/", "PowerShell", tree)
    assert decision == "deny"


@pytest.mark.parametrize("command", [
    pytest.param("grep -rn TODO $DIR/*", id="variable-folder"),
    pytest.param("grep -rn TODO nowhere/*/", id="missing-folder"),
    pytest.param("cat $DIR/*", id="variable-folder-direct-read"),
    pytest.param("grep -rn TODO src/**/", id="double-star"),
    pytest.param("grep -rn TODO $DIR", id="variable-search-target"),
])
def test_an_unexpandable_glob_is_denied_with_an_honest_reason(tree, command):
    """🔴 펼치지 못하면 지금처럼 막는다 — 사유는 «펼치지 못해 무엇을 읽는지 모른다» 이고 «.env 를 읽는다» 가 아니다."""
    found = _bash(command, tree)
    assert found is not None, command
    assert "펼치지 못해" in found[0] and ".env 읽기" not in found[0], found


def test_an_expansion_past_the_cap_is_unknown(tree, monkeypatch):
    """펼친 항목이 상한을 넘으면 «모름» 이다(막는 쪽) — 큰 폴더를 끝없이 펼치지 않는다."""
    monkeypatch.setattr(hook, "_MAX_GLOB_MATCHES", 1)
    found = _bash("grep -rn TODO src/*/", tree)
    assert found is not None and "펼치지 못해" in found[0], found


def test_a_definite_dotenv_keeps_its_reason_next_to_an_unexpandable_glob(tree):
    """같은 단계에 .env 가 글자로 있으면 그 사유가 이긴다 — «모름» 이 «읽는다» 를 가리지 않는다."""
    found = _bash("cat $DIR/* .env", tree)
    assert found is not None and ".env 읽기" in found[0], found


def test_the_deny_message_of_an_unexpandable_glob_does_not_claim_a_value_leak(tree):
    """훅 출력(에이전트 채널)도 «값을 남긴다» 고 주장하지 않는다 — 펼쳐 볼 길을 안내한다."""
    decision, reason = _decide("grep -rn TODO $DIR/*", cwd=tree)
    assert decision == "deny"
    assert "펼치지 못해" in reason and "평문으로 남깁니다" not in reason, reason


# --- 2. P2-58 따옴표 안 `#` · 백틱 -------------------------------------------------------------------------------

_QUOTE_PASSES = [
    pytest.param("gh issue view '#1940' | sed -E 's/.*(a|b)/\\1/'", id="quoted-issue-number"),
    pytest.param("grep -n 'x' docs/a.md | sed -E 's/.*(a|b)/\\1/'  # trailing comment", id="trailing-comment"),
    pytest.param("echo 'a`b' | sed -E 's/.*(a\\|b)/\\1/'", id="backtick-inside-single-quotes"),
    pytest.param("echo a\\`b | sed -E 's/.*(a|b)/\\1/'", id="escaped-backtick"),
    pytest.param("grep -n 'v1#2' docs/a.md | sed -E 's/.*(a|b)/\\1/'", id="hash-inside-a-word"),
    pytest.param("cat docs/a.md  # .env is not read here", id="comment-mentions-dotenv"),
]


@pytest.mark.parametrize("command", _QUOTE_PASSES)
def test_a_quoted_hash_or_backtick_keeps_the_quotes_trusted(tree, command):
    """따옴표 안의 `|` 는 파이프가 아니다 — `s/.*` 조각을 .env 글롭으로 읽지 않는다. 주석 안 글자는 실행되지 않는다."""
    assert _bash(command, tree) is None, command


@pytest.mark.parametrize("command", [
    pytest.param("echo `cat .env`", id="backtick-substitution"),
    pytest.param('echo "`cat .env`"', id="backtick-inside-double-quotes"),
    pytest.param("echo ${#HOME}; cat .env", id="hash-in-a-parameter-length"),
    # Git Bash 실측 — 이 `#` 는 주석이 아니라 뒤 명령이 돈다 / measured: not a comment, the next command runs
    pytest.param("echo ${x:- #a}; cat .env", id="hash-inside-a-parameter-expansion"),
    pytest.param("(( y = 2 #3 )); cat .env", id="hash-inside-arithmetic"),
    pytest.param('echo "$(echo #)"; cat .env', id="hash-after-a-substitution"),
    pytest.param("ls # c\ncat .env", id="next-line-after-a-comment"),
    # 따옴표는 줄을 넘는다 — 둘째 줄의 `#` 는 메시지 글자이고 닫는 따옴표 뒤 읽기가 돈다 / quotes span lines
    pytest.param('git commit -m "a\n# x" ; cat .env', id="hash-line-inside-a-multi-line-quote"),
    # 이스케이프한 공백 뒤의 `#` 는 낱말 가운데다 — 주석이 아니다 / after an escaped space `#` is mid-word
    pytest.param("echo a\\ #b; cat .env", id="hash-after-an-escaped-space"),
    pytest.param("echo \\ #b; cat .env", id="hash-after-a-word-start-escaped-space"),
    # Git Bash 실측(커밋 보안 검토) — `$'…'` 안의 `\'` 는 따옴표를 닫지 않아 `#` 가 따옴표 안이다
    pytest.param("echo $'a\\' #' ; cat .env", id="hash-inside-ansi-c-quotes"),
    # 고정 검토 wf_ced8aa10-f14(PLAUSIBLE) — `[[ =~ ]]` 정규식 · `[[ == ]]` extglob 의 `(` · `|` 뒤 `#` 는 글자다
    pytest.param("while IFS='=' read -r k v; do [[ $k =~ ^(#|$) ]] && continue; echo \"$k=$v\"; done < .env",
                 id="regex-skip-comment-lines-idiom"),
    pytest.param("[[ $v =~ ^(#|$) ]] || printenv", id="regex-hash-then-a-dump"),
    pytest.param("[[ $x == @(a|#b) ]]; cat .env", id="extglob-hash-inside-double-brackets"),
    # 같은 검토(EXOTIC) — `"${x#'"'}"` 의 패턴 따옴표 / pattern quotes inside a parameter expansion
    pytest.param("echo \"${x#'\"'}\" ; cat .env ; echo \"${x#'\"'}\"", id="pattern-quotes-in-a-parameter-expansion"),
    # 고정 검토 wf_1a33fd4a-432(PLAUSIBLE) — 여러 줄 메시지의 닫는 줄을 줄 단위로 읽으면 축약형 홑따옴표가 `&&` 를 삼킨다
    pytest.param("gh pr comment 5 --body \"Updated `config.py` as discussed.\nIt's ready for another look\" && cat .env"
                 "  # don't commit this", id="multi-line-message-with-contractions"),
    pytest.param("echo \"Summary:\nIt's ready\" && cat .env  # don't commit this", id="multi-line-echo-with-contractions"),
    # 같은 검토(EXOTIC) — 줄 잇기 · 연관 배열 첨자 · 큰따옴표 안 `$(…)` 의 홑따옴표
    pytest.param("echo $\\\n'a\\' #' ; cat .env", id="line-continuation-splits-ansi-c"),
    pytest.param("declare -A m; m[a #b]=1; cat .env", id="hash-inside-a-subscript"),
    pytest.param("echo \"$(printf '#\"')\" ; cat .env ; echo \"$(printf '\"')\"", id="quotes-inside-a-substitution"),
    pytest.param("railway variables --kv # | cut -d= -f1", id="comment-eats-the-neutralizer"),
])
def test_a_real_substitution_or_a_non_comment_hash_is_still_denied(tree, command):
    """🔴 짝 — 따옴표 밖 · 큰따옴표 안의 백틱 치환과, 주석이 아닐 수 있는 `#` 뒤의 읽기는 그대로 막힌다."""
    assert _bash(command, tree) is not None, command


def test_powershell_find_keeps_its_arguments_as_paths(tree):
    """🔴 PowerShell 의 `find` 는 글자를 찾아 파일 줄을 내는 find.exe 다 — `-path` 뒤 낱말도 읽을 파일이라 빼지 않는다(P2-57 은 Bash 만)."""
    decision, _ = _decide("find -path .env", "PowerShell", tree)
    assert decision == "deny"


def test_the_trust_rule_is_bash_only(tree):
    """PowerShell 의 백틱은 이스케이프다 — 그 셸의 따옴표 판정은 바꾸지 않는다(백틱 · `#` 가 있으면 믿지 않는다)."""
    hook._CONTEXT.update(shell="powershell")
    try:
        assert not hook._quotes_trustworthy("echo 'a`b' | x")
        assert not hook._quotes_trustworthy("echo '#1' | x")
    finally:
        hook._CONTEXT.update(shell="bash")
