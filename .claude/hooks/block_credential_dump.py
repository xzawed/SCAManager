"""셸 credential 덤프 차단 훅 — 정책 12 위반의 **기계 집행면**(Bash · PowerShell 도구).
PreToolUse hook that blocks shell commands (Bash and PowerShell tools) which dump credential *values*.

🔴 왜 존재하는가 (2026-07-19 회고 P0): Claude 가 정책 12 를 위반해 credential 을 대화
기록에 평문 출력했다. 의도는 변수 **이름만** 보는 것이었으나 grep 패턴이 값까지 매칭했다:

    railway variables --service SCAManager --kv | grep -iE "SCHEDULER|ENVIRONMENT|LOG_LEVEL|CRON"
                                                                                       ^^^^
                                                       INTERNAL_CRON_API_KEY 의 **값**까지 출력

그 뒤 재발 방지책으로 남긴 것은 **산문뿐**이었다(owed 원장 표 셀 + 로컬 메모리). 2차 회고
(168 에이전트)가 이를 P0 로 확정했다 — "credential 유출 벡터(Bash stdout)에 훅 커버리지 0",
"인지 의존 산문 5회차". 이 파일이 그 시정이다.
The recurrence-prevention rule previously existed only as prose; this hook is the enforcement.

🔴 훅은 실행이 아니라 **명령 글자**를 본다. 그래서 같은 값을 쏟는 다른 이름(CLI 별칭 ·
`railway environment config` · PowerShell 고유 명령)은 목록에 없으면 통과한다 — 별칭은 CLI 도움말에서
옮긴다. PowerShell 도구도 같은 판정을 받는다(이 PC 의 기본 셸 도구다). 셸 밖의 같은 덤프인
Railway MCP `list_variables` 는 도구 이름으로 막는다.
The hook reads command text, not execution: every alias that dumps the same values must be listed.
The Railway MCP list_variables tool is denied by name.

🔴 이 훅 밖의 길 — 파일 도구(Read · Grep · Glob)로 .env 꼴을 여는 길과 Grok 의 셸 위임(위임 · 검증 · CLI 도구)은
`.claude/settings.json` 의 `permissions.deny` 가 막는다(원장 #1940 M08 · 시험 = `test_file_tool_dotenv_deny.py`).
.env 꼴 이름을 넓히면 그 거부 목록도 같이 고친다 — 시험이 이 파일의 이름 판정과 대조한다. Monitor 도구는 이 훅이 Bash 처럼
판정하고, 위임(AntiGravity · Grok)은 .env 꼴이 없는 폴더의 계획 모드만 통과시킨다(`decide_delegation` · 원장 #1940 «정할 것» 7).
Outside this hook: file-tool reads of .env-like names and Grok's shell-running tools are denied in settings; Monitor
gets the Bash verdict here and delegation passes only in plan mode, in a folder without a .env-like file.

🔴 설계 원칙 — **대안 없는 차단은 훅을 무력화시킨다.** 차단 시 반드시 안전한 관용구를
안내한다(이름만 → `cut -d= -f1`, 배포 설정 → `scripts/railway_config.py`). 그래야 다음 세션이 훅을
우회하지 않는다.
Blocking without an alternative gets hooks disabled; every denial teaches the safe idiom.

🔴 위협 모형 — **실수로 값을 찍는 정직한 세션**이다. 그런 세션이 칠 만한 꼴(별칭 · 접두어 · 경로 ·
괄호 · 따옴표 · 파이프라인 · 리디렉션)은 막고, 중화(이름만 자르기 · 쓰기)는 읽을 수 없으면 인정하지
않는다. 의도적 우회(`sh -c` 간접 실행 · 임의 코드 · 파일 경유)는 글자 훅이 망라할 수 없다 — 그 경로는
운영 접근 자체의 사전 승인이 맡는다.
Threat model: an honest session dumping by accident. Deliberate evasion (indirection, arbitrary code)
cannot be enumerated by a text hook; prior approval of production access covers it.

🔴 운영 접근(회고 2026-11-06 원장 L02, P0) — 같은 훅이 그 «사전 승인» 을 기계로 집행한다. 운영은 SQL 동사가
아니라 행위로 가른다: railway 는 읽기(배포 목록 · 로그 · 상태 · 지표 · 도움말)만 통과시키는 허용 목록이고,
운영 컨테이너 코드 실행 · 운영 변수를 넣은 실행 · 배포 · 변수 · 환경 변경과 Railway · Supabase MCP 의 변경 ·
SQL 도구, 사용자 몫 스크립트(관측 역할 설정 `observer_setup` · 운영 DB 쓰기 `backfill_repository_user_id --apply`)는
막는다 — 사용자가 `!` 로 직접 실행한다. 훅을 하나 더 띄우지 않고 이 파일에 둔 것은 셸 명령마다
드는 훅 고정 비용 때문이다(회고 L11) — 해석기(세그먼트 · 단계 · 명령 자리)도 같이 쓴다.
The same hook enforces that prior approval: production is judged by action (railway reads only; code in
the production container, runs with production variables, deploy/variable/environment changes, the
changing or SQL MCP tools and the user-only scripts are denied — the user runs them with `!`). Kept in
this file to avoid a second hook process per shell call; it reuses the same parser.

🔴 판정하지 못한 호출 — 훅 프로세스가 시작하지 못하거나 · 0/2 밖의 코드로 끝나거나 · 시간을 넘기면 settings 의
`onFailure: "block"` 이 그 호출을 막는다. 판정 중 예외 · JSON 객체가 아닌 입력은 «판정 불가» 로 받아 운영 · 자격 표지
(`_UNJUDGED_MARKERS`)가 있는 호출만 deny 하고, 나머지는 막지 않되 판정 불가를 알린다(`_emit_unjudged` ·
시험 = `test_credential_hook_failure_contract.py`).
Unjudged calls: a hook process that cannot start, exits outside 0/2 or times out is blocked by
`onFailure: "block"`; an exception in the verdict or a non-object payload denies only marked calls and
reports the rest.
"""
import fnmatch
import functools
import hashlib
import itertools
import json
import math
import os
import posixpath
import re
import shlex
import subprocess
import sys
import time

# Git Bash 경로 — 게시 전 검사와 함께 쓰는 도우미(원장 #1940 M06 P1-24). 못 불러오면 Windows 의 `/…` 경로는 어디를 여는지
# 모르는 것으로 본다(막는 쪽) — 이 훅의 실패는 통과가 되기 때문이다.
# Shared Git Bash path helper; without it Windows `/…` paths count as unknown (fail closed), since a crash here allows.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
try:
    from git_bash_paths import git_bash_to_windows  # noqa: E402
except ImportError:  # pragma: no cover — 같은 폴더의 파일이다 / it ships beside this hook
    def git_bash_to_windows(path):
        return path if os.name != "nt" or not path.startswith("/") or path.startswith("//") else None
# 정직한 평평한 명령의 허락 목록(원장 #1963 N06 P2-56 · P2-57 · P2-58) — 못 불러오면 바꿔 쓰지 않는다(원래 판정 그대로).
# The honest-shapes allowlist; without it nothing is rewritten and the original verdict stands.
try:
    import credential_honest_shapes as honest_shapes  # noqa: E402
except ImportError:  # pragma: no cover — 같은 폴더의 파일이다 / it ships beside this hook
    honest_shapes = None

# 판정하는 셸 도구 — Monitor 도 `command` 로 셸을 돌린다(원장 #1940 «정할 것» 7) / shell tools this hook judges
_SHELL_TOOLS = ("Bash", "PowerShell", "Monitor")
# 셸을 거치지 않는 같은 덤프 — Railway MCP `list_variables` 는 «KEY=VALUE 쌍을 반환» 한다(도구 설명).
# 값 개수만 내는 `get_service_config` 는 대상이 아니다.
# The same dump without a shell: Railway MCP list_variables returns KEY=VALUE pairs.
# claude.ai 커넥터는 서버 이름이 대문자로 시작하고 도구 이름이 하이픈이다(`mcp__claude_ai_Railway__list-variables`)
# the claude.ai connector capitalizes the server and hyphenates the tool
_MCP_DUMP_TOOLS = re.compile(r"mcp__.*railway.*__list[-_]variables", re.IGNORECASE)

# railway 낱말 — 경로 · 대소문자 · npm shim 확장자(.cmd .exe .ps1) · 따옴표와 무관하게 본다(보안 리뷰 지적).
# PowerShell 은 명령 이름 대소문자를 가리지 않고, Windows 의 npm 설치본은 railway.cmd / railway.ps1 shim 이다.
# The railway word regardless of path, case, npm shim extension or quotes.
# 패키지 실행기로 부른 꼴(`npx @railway/cli variables` · `pnpm dlx @railway/cli@4 …`)도 같은 실행 파일이다 — `railway` 바로
# 뒤에 공백을 요구해 그 꼴의 변수 덤프가 판정을 비켜 갔다(워크플로 wf_8b259a5e-212 C3 렌즈 · main 때부터).
# The package-runner spelling is the same executable; requiring whitespace right after `railway` let its dump through.
_RW = r"(?:@railway/cli(?:@[\w.^~-]+)?|\brailway(?:\.(?:cmd|exe|ps1))?)[\"']?"


def _is_railway(tok):
    """토큰이 railway 실행 파일인가(경로 · 확장자 · 대소문자 무관) / Is this token the railway executable?"""
    base = tok.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for ext in (".cmd", ".exe", ".ps1"):
        if base.endswith(ext):
            base = base[: -len(ext)]
    return base == "railway"


def _is_railway_cli(tok):
    """`_is_railway` 에 패키지 실행기 이름 `@railway/cli` 를 더한 판정 — credential 층(변수 덤프 · 안쪽 명령)만 쓴다. 운영
    판정 순회는 main 그대로 `_is_railway` 를 쓴다(이것을 거기 쓰면 `if npm ls -g @railway/cli` 가 막혔다 — 워크플로 셋째 패스).
    `_is_railway` plus the `@railway/cli` package name; the credential layer only."""
    if tok.lower().startswith("@railway/cli"):
        return True
    base = tok.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for ext in (".cmd", ".exe", ".ps1"):
        if base.endswith(ext):
            base = base[: -len(ext)]
    return base == "railway"


_SAFE_IDIOM = ('railway variables --kv | cut -d= -f1 | grep -i CRON\n'
               "  무해 이름(PYTHON* · LANG · LC_* · CLAUDE_PROJECT_* · MSYS* · TEMP/TMP/TMPDIR · TERM · SHELL · PATH)의 값은 줄 머리에 "
               "고정해 고르면 된다: env | grep '^PYTHON' · env | grep '^LANG=' · printenv PYTHONUTF8")
_SAFE_CONFIG = "py -3 scripts/railway_config.py"
_SAFE_ENV = "$env:NAME  (YAML 의 env: 키를 찾는 grep 이면 콜론을 빼고 개수 · 파일만: grep -c 'env' <파일>)"
# settings 의 Read 거부가 .env 를 이름으로 적은 셸 읽기(cat · grep · ls)도 막는다 — 남는 확인은 존재뿐이다(11-28 실측).
# The settings Read deny also blocks shell reads that name .env (cat, grep, ls); only existence checks remain.
_SAFE_DOTENV = "test -f .env  (있는지만 본다 — 이름 · 개수는 사용자에게 `! grep -c NAME .env` 를 부탁한다)"
# 검색 안내는 개수 · 파일 목록 꼴만 — 줄을 찍는 꼴을 권하지 않는다(사용자 결정 #1917-7 · 원장 #1963 N04 P2-42)
# Search guidance names count/file-list forms only, never line-printing ones.
_SAFE_SEARCH = ("Grep 도구(files_with_matches · count) · git grep -l KEY · "
                "grep -rl --exclude='.env*' --exclude='*.env' KEY <폴더>")
_SAFE_VALUE_SEARCH = ("grep -c · grep -l · git grep -l <패턴> · git log -G<패턴> --format=%H "
                      "(커밋 목록에서 멈춘다 — git show <해시> 는 그 값을 다시 낸다)")

# ── 무엇이 덤프를 «중화» 하는가 ─────────────────────────────────────────────
# What neutralizes a dump.
# - "names": 덤프 **바로 다음** 단계가 정확히 `cut -d= -f1` 이고, 덤프가 KEY=VALUE 줄일 때만.
#   JSON·표 출력에는 `=` 가 없어 cut 이 줄을 통째로 내보낸다.
# - "write": 그 단계 자체가 쓰기(값을 넣거나 지움)일 때만 — 옆 단계를 덮지 않는다.
# - None: 중화 수단 없음(안전 대체로 보낸다).
# "names": the very next stage is exactly `cut -d= -f1`, KEY=VALUE output only. "write": the stage writes.
_NAMES, _WRITE = "names", "write"
# 무해 이름만 고르는 grep 이 다음 단계면 중화 — 셸 env 나열 항목만 이 표지를 가진다(railway 변수는 아니다 · 사용자 결정 11-28)
# Neutralized by a next-stage grep selecting only harmless names; only the shell env listing carries this tag.
_SAFE_NAMES = "safe-names"
# 개수만 내는 다음 단계(wc · grep -c · Measure-Object)만 중화 — 값을 내는 검색 항목만 이 표지를 가진다
# Neutralized by a count-only next stage; only the value-producing search carries this tag.
_COUNT = "count"
# PowerShell 의 개수 — 맨 Measure-Object(줄 수 `-Line` 까지)만. `-Maximum` 은 글자 최댓값 = 값을 낸다.
# PowerShell's count: a bare Measure-Object (or -Line); -Maximum returns the largest string, a value.
_MEASURE_COUNT = re.compile(r"\s*(?:measure-object|measure)(?:\s+-line)?\s*", re.IGNORECASE)

# 🔴 파이프라인 단계 **전체**가 정확히 이 관용구일 때만 — `-f1-` · `-f1,2` · `--complement` 는 값을 그대로
#    낸다(Grok G1 반례). 구분자 `=` 의 따옴표 변형과 -d/-f 순서 바꿈만 허용한다.
# The whole stage must be exactly the idiom: -f1-, -f1,2 and --complement still print values.
_CUT_IDIOM = re.compile(
    r"""\s*cut\s+(?:-d\s*(?P<q1>['"]?)=(?P=q1)\s+-f\s*1|-f\s*1\s+-d\s*(?P<q2>['"]?)=(?P=q2))\s*"""
)
# 개수만 내는 grep 단계 — cut 관용구처럼 **단계 통째** 가 이 꼴일 때만: 안전한 플래그(개수 c · 존재 q · 이름 l 중 하나는
# 반드시)와 패턴 하나, 파일 · 앞뒤 군더더기 없음(`} grep -c K` · `grep -c K .env` 는 아니다 — 커밋 보안 검토).
# A count-only grep stage, matched whole like the cut idiom: safe flags (one of c/q/l required), one pattern, no files.
_COUNT_ONLY_GREP_STAGE = re.compile(
    r"""\s*grep(?:\s+-(?=[A-Za-z]*[cql])[EFGPiwxvnHhsIcql]+|\s+-[EFGPiwxvnHhsI]+)*?(?:\s+-(?=[A-Za-z]*[cql])[EFGPiwxvnHhsIcql]+)"""
    r"""(?:\s+-[EFGPiwxvnHhsIcql]+)*(?:\s+(?:'[^']*'|"[^"$`\\]*"|[^\s'"|;&<>()$`{}\\]+))?\s*"""
)
# 개수만 내는 wc — 개수 플래그뿐일 때만. `--files0-from=-` 는 stdin 을 파일 이름으로 읽어 오류에 그 줄(값)을 찍는다.
# A count-only wc: count flags only (`--files0-from=-` reads stdin as file names and echoes them in errors).
_WC_COUNT_ONLY = re.compile(r"\s*wc(?:\s+(?:-[lcwmL]+|--(?:lines|bytes|words|chars|max-line-length)))*\s*")
# 줄 머리의 이름만 고르는 grep -o — 패턴이 `^[이름 글자]*=` 꼴(글자 모임에 `=` 이 없다)이고 플래그는 o · i · E · P · w 뿐.
# `^` 가 없으면 값 속의 `NAME=` 조각까지 고른다. A grep -o that picks only the leading name: `^[name chars]*=`.
#   끝의 `=` 를 요구하고, 글자 모임은 펼쳐서 이름 글자(영문 · 숫자 · `_` · `-`)뿐인지 본다 — `[0-z]` 같은 범위는 `=` 를
#   품어 값 조각까지 고른다(커밋 보안 검토 HIGH).
#   The trailing `=` is required and the class is expanded: a range such as `[0-z]` spans `=` and picks value pieces.
_NAMES_ONLY_GREP = re.compile(
    r"""\s*grep(?=(?:\s+-[oiEPw]+)*?\s+-[iEPw]*o)(?:\s+-[oiEPw]+)+\s+(?P<q>['"]?)\^\[(?P<body>[A-Za-z0-9_-]+)\][*+]=(?P=q)\s*"""
)
_NAME_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")


def _class_chars(body):
    """글자 모임 본문의 글자 집합 — `X-Y` 범위를 펼친다(앞뒤 `-` 는 글자). 거꾸로 된 범위는 None.
    Characters of a bracket-class body with X-Y ranges expanded; None for a reversed range."""
    chars, i = set(), 0
    while i < len(body):
        if i + 2 < len(body) and body[i + 1] == "-":
            lo, hi = ord(body[i]), ord(body[i + 2])
            if lo > hi:
                return None
            chars.update(chr(c) for c in range(lo, hi + 1))
            i += 3
        else:
            chars.add(body[i])
            i += 1
    return chars


def _names_only_grep(stage):
    """줄 머리의 이름만 고르는 grep -o 인가 — 모임을 펼친 글자가 이름 글자뿐일 때만.
    Is this a grep -o that keeps only the leading name (class expands to name characters only)?"""
    m = _NAMES_ONLY_GREP.fullmatch(stage)
    chars = _class_chars(m.group("body")) if m else None
    return chars is not None and chars <= _NAME_CHARS
# ── `railway variable` 호출을 «토큰으로» 읽는다 — 중화(쓰기 · --kv) 판정 전용 ──────────────────
# 🔴 정규식은 셸의 따옴표·주석을 모른다. `--service "x set" --kv` 의 `set` 을 하위 명령으로,
#    `# --set` 주석을 쓰기로, `--service "--kv x"` 의 `--kv` 를 KV 출력으로 읽었다(Grok G1 반례).
#    그래서 탐지는 넓은 정규식(막는 쪽)으로 두고, **중화**만 shlex 토큰으로 판정한다. 토큰을 못 읽으면
#    (따옴표 불균형) 중화를 인정하지 않는다.
# Regexes do not know shell quoting or comments, so neutralizers (write, --kv) are judged on shlex tokens;
# unreadable tokens never neutralize.
_VARIABLE_ALIASES = frozenset({"variable", "variables", "var", "vars"})
# 값을 받는 옵션(CLI 도움말) / options that take a value
_VARIABLE_VALUE_OPTIONS = frozenset({"-s", "--service", "-e", "--environment", "-p", "--project"})
_VARIABLE_SET_OPTIONS = frozenset({"--set", "--set-from-stdin"})
_VARIABLE_WRITE_SUBCOMMANDS = frozenset({"set", "delete", "rm", "remove"})


def _railway_variable_call(stage, main_reading=False):
    """단계 안 `railway variable` 호출의 (쓰기인가, 플래그 집합) — 없거나 못 읽으면 None. main_reading 이면 main 그대로
    읽는다(PowerShell 백슬래시도 이스케이프 · `@railway/cli` 는 railway 가 아니다).
    (is_write, flags) of the `railway variable` call in this stage, or None; main_reading reads it as main did."""
    # 백틱은 PowerShell 에선 이스케이프(`x` set` = 인자 하나), Bash 에선 명령 치환 — shlex 가 모른다.
    # A backtick escapes in PowerShell and substitutes in Bash; shlex knows neither, so never neutralize.
    if "`" in stage:
        return None
    try:
        toks = shlex.split(stage if main_reading else _ps_literal_backslashes(stage), comments=True, posix=True)
    except ValueError:
        return None
    is_railway = _is_railway if main_reading else _is_railway_cli
    for i in range(len(toks) - 1):
        if not is_railway(toks[i]) or toks[i + 1].lower() not in _VARIABLE_ALIASES:
            continue
        write, flags, sub = False, set(), None
        j = i + 2
        while j < len(toks):
            tok = toks[j]
            name, has_eq = (tok.split("=", 1)[0], "=" in tok) if tok.startswith("--") else (tok, False)
            if name in _VARIABLE_SET_OPTIONS:
                write = write or has_eq or j + 1 < len(toks)
                j += 1 if has_eq else 2
            elif name in _VARIABLE_VALUE_OPTIONS:
                j += 1 if has_eq else 2
            elif tok.startswith("-"):
                flags.add(tok)
                j += 1
            else:
                if sub is None:
                    sub = tok
                    write = write or tok in _VARIABLE_WRITE_SUBCOMMANDS
                j += 1
        return write, flags
    return None


# ── 셸 환경 전체 나열 — 토큰으로 본다 ─────────────────────────────────────────────
# 🔴 단계 전체를 정규식으로 맞추면 `command env` · `/usr/bin/env` · `(env)` · `"env"` · `FOO=1 env` 가
#    빠진다(보안 리뷰 지적). 그래서 명령 자리(앞쪽 대입 · 실행 접두어 · 괄호 · 경로를 걷어 낸 첫 낱말)를
#    토큰으로 읽는다. `env` 는 옵션·대입 뒤에 **실행할 명령이 남을 때만** 실행기다 — 그 밖은 나열이다.
# Whole-environment listings, read as tokens at the command position (leading assignments, exec
# prefixes, parentheses and paths stripped). `env` is a runner only when a command follows.
_LISTING_PREFIXES = frozenset({"command", "builtin", "exec", "sudo", "nohup", "time"})
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*")


def _command_words(stage, ps_literal=False):
    """명령 자리의 (첫 낱말 소문자, 나머지 낱말) — 앞쪽 대입 · 실행 접두어 · 괄호 · 경로 · .exe 를 걷어 낸다.
    ps_literal 이면 PowerShell 에서 백슬래시를 글자로 읽는다 — 감사 채널의 스크립트 경로(`scripts\\observe_db.py`) 전용이다.
    판정에 쓰면 안 된다: 낱말의 백슬래시를 모두 바꾸면 find 의 정규식 이스케이프(`\\.`)가 `/.` 가 되어 .env 를 고르는 find 가
    통과했다(워크플로 wf_8b259a5e-212 C3 렌즈).
    (head lower-cased, rest) at the command position; assignments, prefixes, parens, paths and .exe stripped.
    ps_literal reads PowerShell backslashes literally, for the audit's script paths only — never for verdicts."""
    text = _ps_literal_backslashes(stage) if ps_literal else stage
    try:
        toks = shlex.split(text, posix=True)
    except ValueError:
        toks = text.split()
    words = [w for w in (t.strip("(){}") for t in toks) if w]
    i = 0
    while i < len(words) and (words[i].lower() in _LISTING_PREFIXES or _ASSIGNMENT.fullmatch(words[i])):
        i += 1
    if i >= len(words):
        return "", []
    # PowerShell · Windows 의 명령 찾기는 대소문자를 가리지 않는다(`ENV` 도 env.exe) — 소문자로 비교한다.
    # Command lookup is case-insensitive in PowerShell / on Windows; compare lower-cased.
    head = words[i].replace("\\", "/").rsplit("/", 1)[-1].lower()
    head = head[:-4] if head.endswith(".exe") else head
    return head, words[i + 1:]


def _lists_environment(stage):
    """단계가 환경 전체를 찍는가 / Does this stage list the whole environment?"""
    head, rest = _command_words(stage)
    if head == "env":
        # 값을 받는 옵션(-u/--unset NAME · -C/--chdir DIR)의 값은 명령이 아니다. -S 의 값은 실행할 명령이다.
        # Values of -u/--unset and -C/--chdir are not commands; -S carries the command itself.
        k = 0
        while k < len(rest):
            w = rest[k]
            if w in ("-u", "--unset", "-C", "--chdir"):
                k += 2
            elif w.startswith(("-S", "--split-string")):
                return False
            elif w.startswith("-") or _ASSIGNMENT.fullmatch(w):
                k += 1
            else:
                return False  # 실행할 명령이 남았다 — 실행기 / a command follows: a runner
        return True
    if head == "set":
        return not rest
    if head == "export":
        return not rest or rest == ["-p"]
    if head in ("declare", "typeset"):
        # 이름 없이 플래그만이면 해당 변수들을 **값과 함께** 나열한다(-x · -p 만이 아니라 -i · -r · -a 등도).
        # 함수만 내는 -f · -F 뿐일 때만 나열이 아니다(증거집합 가드 지적 — 첫 판은 x · p 두 글자만 봤다).
        # 이름이 있어도 -p · +p 는 그 값을 찍는다(`declare -p SECRET` 은 `printenv SECRET` 과 같다 — bash 5.2 실측).
        # -f · -F 가 있으면 함수 본문이라 이 덤프가 아니고, 무해 이름만이면 printenv 와 같이 통과한다.
        # With flags only, declare lists matching variables WITH values; only -f/-F (functions) do not.
        # A named -p/+p still prints that variable's value, same as printenv, unless every name is harmless.
        named = _declare_named_dump(rest)
        if named is not None:
            return named
        if not all(w.startswith("-") for w in rest):
            return False
        letters = {ch for w in rest for ch in w.lstrip("-")}
        return not rest or not letters <= {"f", "F"}
    if head == "local":
        # declare 와 달리 `-f` 만이어도 지역 변수 값을 찍고, `-F` 만 이름을 낸다(bash 5.2 · 5.3 실측).
        # Unlike declare, `-f` alone still prints values; only `-F` prints names.
        return _lists_values(rest, "F")
    if head == "readonly":
        # `-f` 만이면 함수라 값이 아니다 / `-f` alone lists functions, not values.
        return _lists_values(rest, "f")
    return False


def _lists_values(rest, names_only):
    """local · readonly 가 변수 값을 찍는가 — 인자가 없거나 플래그뿐이면 나열이고(`names_only` 플래그가 있으면 아니다),
    이름이 있으면 `-p` · `+p` 일 때만 찍는다(무해 이름만이면 통과). 대입은 찍지 않는다. `--` 뒤는 이름이다.
    Whether local/readonly prints values: flags-only or bare lists them (except `names_only`); with names, only
    -p/+p prints, unless every name is harmless; assignments print nothing. Words after `--` are names.
    """
    if rest[:1] == ["--help"]:
        return False  # 도움말이다 / help text
    letters, operands, options = set(), [], True
    for word in rest:
        # 맨 `-` 는 플래그가 아니라 인자다 — `local -` 는 셸 옵션을 함수 안에 가둔다 / a lone `-` is an operand
        if options and word[:1] in "-+" and word not in ("-", "--"):
            letters.update(word[1:])
            continue
        options = False
        if word != "--":
            operands.append(word)
    if names_only in letters:
        return False
    if not operands:
        return True
    names = [word for word in operands if "=" not in word]
    return "p" in letters and any(
        not (_ENV_NAME.fullmatch(name) and _harmless_env_name(name, exact=True)) for name in names)


def _declare_named_dump(rest):
    """이름이 있는 declare · typeset 이 변수 값을 찍는가 — 찍으면 참, 대입 · 함수 · 무해 이름만이면 거짓.

    이름이 하나도 없으면 None(플래그만인 나열은 호출자가 본다). bash 5.2 에서 `declare -p SECRET` ·
    `declare +p SECRET` · `typeset -p SECRET` 은 `declare -- SECRET="값"` 을 낸다. `-f` · `-F` 는 함수
    본문이라 환경 값 덤프가 아니다(`declare -pf func`) — 단 첫 이름 · 대입 · `--` 보다 앞에 빼기로 왔을 때만이다.
    `+f` 나 그 뒤의 `-f` 는 값을 찍는다(Bash 5.3 실측). 대입(`SECRET=value`)은 값을 찍지 않는다.
    True when a named declare/typeset prints variable values; only a minus-form -f/-F given before the first
    operand selects functions instead. None when there is no name (flags only)."""
    flags, names, functions, options = [], [], False, True
    for word in rest:
        if word[:1] in "-+" and word != "--":
            flags.append(word)
            functions = functions or (options and word[0] == "-" and bool(set(word) & {"f", "F"}))
            continue
        options = False
        if word != "--" and "=" not in word:
            names.append(word)
    if not names:
        return None
    if functions or not any("p" in word for word in flags):
        return False
    return not all(_ENV_NAME.fullmatch(name) and _harmless_env_name(name, exact=True) for name in names)


# ── 인자를 글자로만 받는 명령 · 무해 env 이름 (원장 #1940 M06 P1-23 · P1-25) ─────────────────────────────────
# 회고 창의 거부를 세션 기록에 대 보니 정직한 명령이 대부분이었다: grep 의 패턴 `popd` 를 디렉터리 되돌리기로, 패턴 속
# `printenv` 를 덤프로 읽었다. 인자를 글자로만 받고 실행하지 않는 명령의 인자 속 낱말은 실행이 아니다 — 단 그 출력을 뒤
# 단계의 셸 · 실행기가 돌리면 다시 실행이다. 인자를 실행할 수 있는 명령(find -exec · sed 의 e · awk system() · rg --pre ·
# sort --compress-program · git 별칭)은 넣지 않는다.
# Commands that take arguments as plain data and never run them. The exemption holds only when EVERY stage of the
# pipeline is one of them — a denylist of runners never ends (awk system(), sed e, $SHELL, iex — Cursor #1949).
_DATA_ARGUMENT_COMMANDS = frozenset({"grep", "egrep", "fgrep", "findstr", "echo", "printf", "ls", "dir", "cat", "head",
                                     "tail", "wc", "uniq", "cut", "tr"})
# 사용자 결정(11-28 «무해 이름 목록만 허용») — 값이 비밀이 아닌 이름 · 접두사. 정확한 이름은 그 이름만, 접두사는 그 아래 전부.
# `TMPDIR` 은 결정 목록 밖이다 — (에이전트 추가 · TEMP/TMP 의 POSIX 이름, 원장 #1963 N04 P2-43).
# User decision 2026-11-28: names and prefixes whose values are not secret; TMPDIR was added by the agent.
_HARMLESS_ENV_NAMES = frozenset({"LANG", "TEMP", "TMP", "TMPDIR", "TERM", "SHELL", "PATH"})
_HARMLESS_ENV_PREFIXES = ("PYTHON", "LC_", "CLAUDE_PROJECT_", "MSYS")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# 무해 이름만 고르는 grep 의 옵션 — 고르기를 넓히거나(-v · 앞뒤 줄 · -z) 패턴을 파일에서 읽는(-f) 옵션은 없다
# grep options that keep the selection as narrow as its pattern
_HARMLESS_GREP_FLAGS = frozenset("iEFwxnchsqo")


def _data_argument_stages(stages):
    """인자를 글자로만 받는 단계의 번호 — 파이프라인의 **모든** 단계가 글자 명령일 때만 전부, 아니면 하나도 없다. 실행기를
    목록으로 막으면 끝이 없다(`| awk '{system($0)}'` · `| sed e` · `| $SHELL` · `| env bash` — Grok 8b065704 · Cursor #1949).
    PowerShell 은 인자 속 `(…)` 를 실행하므로(`echo (printenv)`) 쓰지 않는다.
    Indices of plain-data stages: all of them only when every stage is a data command, else none; never in PowerShell."""
    if _CONTEXT["shell"] != "bash":
        return frozenset()
    if all(_command_words(stage)[0] in _DATA_ARGUMENT_COMMANDS for stage in stages):
        return frozenset(range(len(stages)))
    return frozenset()


def _harmless_env_name(name, exact):
    """무해 이름인가 — exact 면 이름 그대로(`LANG`), 아니면 고르는 머리(`^PYTHON` 은 PYTHON* 전부)로 본다.
    Is this env name harmless? exact: the name itself; otherwise a leading selector."""
    upper = name.upper()
    if upper.startswith(_HARMLESS_ENV_PREFIXES):
        return True
    return exact and upper in _HARMLESS_ENV_NAMES


def _harmless_names_grep(stage):
    """env 나열 바로 다음의 grep 이 무해 이름만 고르는가 — 패턴마다 `^이름` 꼴이고 그 이름이 무해 접두사 아래이거나, 무해한
    정확한 이름에 `=` 까지 붙었을 때(`^LANG=` — `^LANG` 은 LANGUAGE 도 고른다). 뒤집기 · 앞뒤 줄 · 파일 인자 · 여러 갈래는 아니다.
    Does this grep select only harmless names (each pattern `^NAME`, exact names need the `=`)?"""
    try:
        words = shlex.split(stage, posix=True)
    except ValueError:
        return False
    if not words or words[0] not in ("grep", "egrep"):
        return False
    patterns, plain, k = [], [], 1
    while k < len(words):
        word = words[k]
        if word in ("-e", "--regexp"):
            if k + 1 >= len(words):
                return False
            patterns.append(words[k + 1])
            k += 2
            continue
        if word.startswith("--regexp="):
            patterns.append(word.split("=", 1)[1])
        elif word.startswith("-") and len(word) > 1 and not word.startswith("--"):
            if not set(word[1:]) <= _HARMLESS_GREP_FLAGS:
                return False
        elif word.startswith("--"):
            if word not in ("--ignore-case", "--extended-regexp", "--word-regexp", "--line-regexp", "--line-number"):
                return False
        else:
            plain.append(word)
        k += 1
    if not patterns:
        if len(plain) != 1:
            return False  # 패턴 하나 — 그 밖은 파일 인자(stdin 대신 파일을 읽는다) / one pattern; extras are files
        patterns = plain
    elif plain:
        return False
    for pattern in patterns:
        m = re.fullmatch(r"\^([A-Za-z_][A-Za-z0-9_]*)(=?)", pattern)
        if not m or not _harmless_env_name(m.group(1), exact=bool(m.group(2))):
            return False
    return True


def _runs_printenv(stage):
    """단계가 printenv 로 값을 내는가 — 무해 이름만 정확히 고르면(`printenv PYTHONUTF8`) 덤프가 아니다(사용자 결정 11-28).
    인자를 글자로만 받는 단계의 인자 속 printenv 는 `_decide_segment` 가 건너뛴다.
    Does this stage print values with printenv? Naming only harmless variables is not a dump."""
    if not re.search(r"\bprintenv\b", stage, re.IGNORECASE):
        return False
    head, rest = _command_words(stage)
    if head == "printenv" and rest and all(_ENV_NAME.fullmatch(w) and _harmless_env_name(w, exact=True) for w in rest):
        return False
    return True


def _railway_inner_lists_environment(stage):
    """`railway ssh|run|local [옵션] [--] <안쪽 명령>` 의 안쪽 명령이 환경 전체를 찍는가.
    Does the inner command of `railway ssh|run|local` list the whole environment?"""
    if not re.search(_RW + r"\s+(?:ssh|run|local)\b", stage, re.IGNORECASE):
        return False
    try:
        toks = shlex.split(stage, posix=True)
    except ValueError:
        # 못 읽으면 나열 낱말이 글자로 있는지로 — 막는 쪽 / unreadable: fall back to the words, failing closed
        return bool(re.search(r"\b(?:env|set|export|declare|typeset)\b", stage))
    for i in range(len(toks) - 1):
        if not _is_railway_cli(toks[i]) or toks[i + 1].lower() not in ("ssh", "run", "local"):
            continue
        # 옵션 값 개수를 세지 않는다 — ssh 는 -d · -i · --session[=값] 처럼 옵션마다 달라 셈이 틀리면 안쪽 명령을
        # 놓친다(보안 리뷰 지적). 안쪽 토큰의 모든 접미 구간을 본다(막는 쪽).
        # Do not count option arity (it differs per option); test every suffix of the inner tokens.
        inner = toks[i + 2:]
        return any(_lists_environment(" ".join(shlex.quote(t) for t in inner[k:]))
                   for k in range(len(inner)))
    return False


# ── .env 읽기 — 판정을 뒤집는다: .env 꼴 경로가 나오면 막고, 안전한 꼴만 통과 ──────────────────
# 🔴 읽기 도구를 열거하면 늘 빠진다(cat · type → grep · head → diff · base64 · tac · cut …, 보안 리뷰 지적 2회).
#    경로 변형(.env.local · .env.production.local · .env-old · prod.env)도 같다. 그래서 «.env 꼴 경로가 남아
#    있으면 읽기» 로 보고, 안전한 꼴만 통과시킨다:
#    - 값 없는 템플릿 — 마지막 경로 이름이 정확히 .env.example · .env.sample · .env.template
#    - .env 가 쓰기 대상(`>` · `>>`)으로만 나오는 꼴
#    - 개수 · 존재 · 파일 이름만 내는 grep 계열(-c · -q · -l) — 사용자 관행(값은 열지 않는다)
#    - 옮기기 · 지우기 · 정보 보기 · 쓰기 명령(아래 목록) · git 의 상태 확인
#    - 바로 다음 단계의 `cut -d= -f1`(이름만) — 중화 판정이 맡는다
# Inverted: any .env-like path counts as a read unless the form is known safe.
_PATHISH = re.compile(r"[^\s'\";|&()<>]+")
# 쓰기 리디렉션의 대상 — 이스케이프한 `\>`(글자) · 읽기-쓰기 `<>`(읽는다)의 `>` 는 아니다(AntiGravity 2차).
# A write redirection target; an escaped `\>` (a literal) and the read-write `<>` (it reads) are not writes.
_REDIRECT_TARGET = re.compile(r"(?<![\\<])>>?\s*(['\"]?)[^\s'\";|&()<>]+\1")
# 출력 리디렉션 통째(앞 fd 번호 · `&>` · `>&2` 포함) — 검색 대상을 셀 때 걷는다. 입력(`<`)은 읽기라 남긴다.
# A whole output redirection (fd number, &>, >&N); stripped before counting search targets. Input `<` stays.
_OUTPUT_REDIRECT = re.compile(r"(?:(?<=\s)\d+|&)?(?<![\\<])>>?(?:&\d+|\s*(['\"]?)[^\s'\";|&()<>]+\1)")
# 입력 리디렉션이 읽는 낱말(`<` · `<>` 바로 뒤 · 따옴표로 감싸도) / the word an input redirection reads
_REDIRECT_READ_TARGET = re.compile(r"""<>?\s*(['"]?)([^\s'"<>|;&()]+)\1""")
# 백슬래시 — 짝(`\\`)이거나 따옴표 글자 앞이 아닌 것. 따옴표 앞의 것(`\"`)은 Bash 의 이스케이프라 / 로 바꾸지 않는다.
# A backslash pair, or a backslash not before a quote; in Bash `\"` is an escape and stays.
_SLASHABLE = re.compile(r"\\\\|\\(?!['\"])")


def _slashed(text):
    """백슬래시를 / 로(Windows 경로). Bash 에서는 따옴표 글자 앞의 것(`\\"`)이 이스케이프라 남긴다 — 바꾸면
    `-e "K=\\"" .env -e "S=\\""` 의 따옴표 짝이 뒤집혀 .env 가 따옴표 안으로 삼켜진다(AntiGravity 2차). PowerShell 의
    백슬래시는 이스케이프가 아니라(백틱이 이스케이프다) 전부 바꾼다 — 남기면 `"docs\\" , .env , "src\\"` 의 짝이 거꾸로
    뒤집힌다(3차). Backslashes become slashes; in Bash a backslash before a quote is an escape and stays, in
    PowerShell a backslash is never an escape."""
    if _CONTEXT["shell"] == "powershell":
        return _ps_literal_backslashes(text)
    return _SLASHABLE.sub(lambda m: "/" * len(m.group()), text)


def _ps_literal_backslashes(text):
    """PowerShell 에서는 백슬래시가 이스케이프가 아니다 — shlex(Bash 규칙)에 넘기기 전에 / 로 바꿔 따옴표 짝 · 경로를
    지킨다(`"docs\\"` 는 그 셸에서 닫힌 문자열 · `scripts\\x.py` 는 경로). Bash 모드는 그대로 — 그 셸에서는 이스케이프다.
    쓰는 곳은 `_slashed` · `_railway_variable_call` 과 감사 순회(`_audit_words` · `_command_words(ps_literal=True)`)다 —
    판정용 명령 자리 해석에는 쓰지 않는다(find 정규식 이스케이프가 바뀐다 · 워크플로 C3).
    In PowerShell a backslash is never an escape; Bash text is returned unchanged. Not used for verdict tokenizing."""
    return text.replace("\\", "/") if _CONTEXT["shell"] == "powershell" else text


def _unquoted_lt(text):
    """따옴표 밖 `<` 의 자리 — 따옴표를 믿을 수 없으면 모든 `<`(막는 쪽). Positions of `<` outside quotes."""
    if not _quotes_trustworthy(text):
        return [i for i, ch in enumerate(text) if ch == "<"]
    found, quote = [], None
    for i, ch in enumerate(text):
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "<":
            found.append(i)
    return found


def _input_redirect_targets(text):
    """따옴표 밖 입력 리디렉션(`<` · `0<` · `<>` — 붙여 써도: `cat<.env.local` · `grep -i<.env K`)이 읽는 낱말.
    `<<` · `<<<`(글자를 넘긴다) · `<(`(프로세스 치환 — 안쪽은 따로 판정한다)은 아니다. 따옴표 안의 `<`(`'<.env.local'`
    패턴)는 리디렉션이 아니다(교차 검토 2 · 3차). Words read by unquoted input redirections, attached or not."""
    targets = []
    for i in _unquoted_lt(text):
        if text.startswith(("<<", "<("), i) or (i and text[i - 1] == "<"):
            continue
        m = _REDIRECT_READ_TARGET.match(text, i)
        if m:
            targets.append(m.group(2))
    return targets
_DOTENV_TEMPLATES = frozenset({".env.example", ".env.sample", ".env.template"})
_DOTENV_SAFE_HEADS = frozenset({
    "cp", "mv", "ls", "dir", "rm", "del", "touch", "test", "[", "[[", "stat", "chmod", "attrib",
    "test-path", "copy-item", "move-item", "remove-item", "new-item", "get-item", "get-childitem",
    "set-content", "add-content", "out-file",
})
# 파일 내용을 내지 않는 git 하위 명령 — 상태 확인과, ref 이름 · 패턴만 받는 명령(branch · for-each-ref · show-ref:
# `git branch --list "x/*"` 의 글롭은 ref 이름과 맞출 뿐 파일을 읽지 않는다). tag 는 `-F 파일` 로 파일을 읽고, ls-remote 는
# `--upload-pack` 으로 명령을 돌리므로 넣지 않는다. / git subcommands that print no file contents.
_GIT_SAFE_SUBCOMMANDS = frozenset({"check-ignore", "ls-files", "status", "branch", "for-each-ref", "show-ref"})
# 글롭 값을 받는 옵션. 제외 글롭의 값만 경로 후보에서 뺀다 — 포함 글롭(`--include=.env` · `-Filter .env`)의
# 값은 그 파일을 읽겠다는 뜻이라 후보로 남긴다(보안 리뷰 HIGH). rg 의 -g/--glob/--iglob 은 `!` 가 붙으면 제외.
# 🔴 `-exclude` 는 PowerShell 매개변수다 — grep 에선 `-e xclude`(패턴) 라 뒤 토큰이 읽을 파일이 된다(14차 HIGH).
# Glob-valued options: only exclusion values leave the path candidates; inclusion values stay (they select
# files to read). rg's -g/--glob/--iglob exclude when prefixed with `!`. `-exclude` is PowerShell-only:
# for grep it parses as `-e xclude`, so the next token is a file to read.
_GREP_EXCLUDE_OPTIONS = frozenset({"--exclude", "--exclude-dir"})
_PS_EXCLUDE_OPTIONS = frozenset({"-exclude"})
_RG_GLOB_OPTIONS = frozenset({"-g", "--glob", "--iglob"})

# 훅 입력의 작업 폴더 후보와 셸 — decide_with_hint 가 정한다. 경로 · 와일드카드를 실제 폴더에 대 볼 때 쓴다.
# 🔴 작업 폴더는 «하나» 가 아니라 «후보 전부» 다 — 처음 폴더 + 명령 안의 모든 cd 대상(서브셸 · 조건부 포함).
#    cd 추적이 틀려도 판정이 느슨해지지 않도록, 상대 경로는 후보 모두에서 깨끗해야 통과한다(13차 HIGH).
# Session cwd candidates and shell from the hook input. The cwd is a SET: the starting folder plus every cd
# target in the command (subshells and conditionals too), so a wrong guess about cd can never loosen a verdict.
_CONTEXT = {"cwds": [None], "shell": "bash", "dotglob": False, "certified": False, "script_depth": 0,
            "script_budget": 0}
_MAX_CWDS = 8
# Bash 의 `*` 가 점 파일을 집게 하는 설정 — 명령에 있으면 셸별 규칙을 PowerShell 처럼 본다(14차).
# Settings that make Bash `*` match dot-files; when present, treat globs like PowerShell's.
_DOTGLOB = re.compile(r"dotglob|globdots|GLOBIGNORE", re.IGNORECASE)


def _bases():
    """작업 폴더 후보들(None = 훅 프로세스의 cwd) / candidate working directories."""
    return [cwd or os.getcwd() for cwd in _CONTEXT["cwds"]]


def _native(path):
    """셸이 여는 자리 — Bash 이면 Git Bash 경로(`/c/…` · `/tmp/…`)를 Windows 경로로 바꾸고, 어디를 여는지 모르면 None.
    PowerShell 은 그대로다(원장 #1940 M06 P1-24). / Where the shell opens `path`; None when Bash's target is unknown."""
    path = os.path.expanduser(path)
    return git_bash_to_windows(path) if _CONTEXT["shell"] == "bash" else path


def _resolve_all(path):
    """작업 폴더 후보마다의 절대 경로 — 셸이 어디를 여는지 모르면 빈 목록(호출자가 막는 쪽으로).
    Absolute path against every cwd candidate; empty when the shell's target is unknown (callers fail closed)."""
    native = _native(path)
    if native is None:
        return []
    return [native] if os.path.isabs(native) else [os.path.join(base, native) for base in _bases()]


def _cwd_unknown():
    """작업 폴더 후보 중에 훅이 모르는 것이 있는가 / Is any cwd candidate unknown to the hook?"""
    return any(_unresolvable(base) for base in _bases())


def _unresolvable(path):
    """셸이 펼칠 값(`$VAR` · `%VAR%` · `~user` · 폴더 부분의 와일드카드)이라 훅이 실제 경로를 알 수 없는가.
    Does the path hold something only the shell can expand (variables, ~user, a wildcard in a folder part)?"""
    folder = path.replace("\\", "/").rpartition("/")[0]
    return bool(re.search(r"[$%]|^~[^/]", path) or any(ch in folder for ch in "*?["))


def _star_hits_dotfiles(pattern):
    """와일드카드가 점 파일을 집는가 — PowerShell · dotglob 이면 늘, Bash 는 패턴이 점으로 시작할 때만.
    Does the glob match dot-files? Always in PowerShell or with dotglob; in Bash only for a leading dot."""
    return _CONTEXT["shell"] == "powershell" or _CONTEXT["dotglob"] or pattern.startswith(".")


def _name_glob_may_hit_dotenv(pattern):
    """폴더를 읽을 수 없을 때의 막는 쪽 판정 — 이름 와일드카드가 .env 꼴 이름을 집을 수 있는가.
    Fail-closed fallback when the folder cannot be read: could this name glob match a .env-like name?"""
    pattern = pattern.lower()
    dot_ok = _star_hits_dotfiles(pattern)
    return any(fnmatch.fnmatchcase(probe, pattern) for probe in _DOTENV_NAME_PROBES
               if dot_ok or not probe.startswith("."))


# .env 꼴 이름의 대표 — 폴더를 못 읽을 때의 판정과, settings 의 파일 도구 거부(Read)가 같은 이름을 덮는지 재는 시험
# (`tests/unit/hooks/test_file_tool_dotenv_deny.py`)이 쓴다. / Representative .env-like names, shared with that test.
_DOTENV_NAME_PROBES = (".env", ".env.local", "prod.env", "env.backup")
# 자격 파일 사본 — 이름 «전체» 가 (구분자로 끝나는 머리) + `env` + 구분자 + 백업 낱말 + (구분자로 시작하는 꼬리)인 꼴
# (`env.backup` · `prod_env.bak` · `env.backup-20261125`). 키 하나 교체 승인이 .env 전체 사본으로 넓어졌고 그 이름이 이 판정
# 밖이었다(원장 #1940 M08). 안쪽 검색이 아니라 전체 일치다 — 검색이면 커밋 메시지(`"block env.backup copies"`)와 `venv.bak`
# 까지 막았다(Grok 반례). settings 의 Read 거부가 같은 꼴을 덮는다.
# Credential-file copies, matched against the WHOLE name (a search also hit commit messages and `venv.bak`).
_DOTENV_COPY = re.compile(r"(?:\S*[._-])?env[._-](?:backup|bak|old|orig|save|copy)[a-z0-9]*(?:[._-]\S*)?")
# 파일 관리자 · 내려받기가 이름 끝에 붙이는 복제 표지(`.env - Copy` · `prod.env (1)` · `.env copy 2` · `.env - 복사본`). 표지를 떼고
# 남은 것이 낱말 여럿이면 파일 이름이 아니라 글이다(`git commit -m "fix .env (1)"`) — Grok 2차 반례. 닫는 괄호는 없어도 된다 —
# 경로 후보는 괄호 껍데기(`_TOKEN_WRAPPERS`)를 벗긴 뒤 온다(`env.backup (1)` → `env.backup (1`).
# Duplicate marks that file managers and downloads append; what remains must be a single word, else it is prose.
# The closing paren is optional: path candidates arrive with wrapper parens already peeled.
_COPY_MARK = re.compile(r"(?: - (?:copy|복사본)(?: \(\d+\)?)?| copy(?: \d+)?| \(\d+\)?)$")


def _is_dotenv_name(comp):
    """마지막 경로 이름이 .env 꼴인가(템플릿 제외 · NTFS 스트림 접미 · 편집기 백업 표지 제거 · 사본 포함) /
    Is this name .env-like (templates excluded; stream suffix and editor-backup marks stripped; copies included)?"""
    comp = re.sub(r"^[a-z]:", "", comp).split(":", 1)[0]  # 드라이브 · `.env::$DATA` 스트림 접미 제거
    comp = comp.strip("#").rstrip("~")  # 편집기 백업 · 자동 저장(`.env~` · `#.env#`)은 원본과 같은 내용이다
    unmarked = _COPY_MARK.sub("", comp)
    if unmarked != comp:
        if any(ch.isspace() for ch in unmarked):
            return False  # 표지 앞이 낱말 여럿 — 글이다 / several words before the mark: prose, not a file name
        comp = unmarked
    if not comp or comp in _DOTENV_TEMPLATES:
        return False
    return (comp == ".env" or comp.startswith((".env.", ".env-", ".env_")) or comp.endswith(".env")
            or bool(_DOTENV_COPY.fullmatch(comp)))


def _glob_matches(norm):
    """와일드카드 경로가 실제로 집는 항목(절대 경로, 작업 폴더 후보 전부) — Bash 의 `*` 는 점 파일을 집지 않고
    PowerShell 의 `*` 는 집는다. 어느 후보에도 그 폴더가 없거나 읽을 수 없으면 None(호출자가 막는 쪽으로).
    Entries a glob really matches across every cwd candidate; None when no candidate has a readable folder."""
    folder, _, pattern = norm.rpartition("/")
    if _cwd_unknown() and not os.path.isabs(_native(folder or ".") or ""):
        return None
    dot_ok = _star_hits_dotfiles(pattern)
    found, readable = [], False
    for base in _resolve_all(folder or "."):
        if not os.path.isdir(base):
            continue  # 이 후보엔 그 폴더가 없다 — 셸이 거기 있지 않았다 / not this candidate
        try:
            names = os.listdir(base)
        except OSError:
            return None  # 못 읽음 — 호출자가 막는 쪽으로 판정한다 / unreadable: callers fail closed
        readable = True
        found.extend(os.path.join(base, name) for name in names
                     if fnmatch.fnmatchcase(name.lower(), pattern.lower())
                     and (dot_ok or not name.startswith(".")))
    return found if readable else None


# 옵션이 글롭 값을 받는 명령 — 그 명령에서만 제외 글롭 값을 경로로 보지 않는다(보안 리뷰 지적).
# Commands whose options take glob values; only there are exclusion globs not treated as paths.
_GREP_FAMILY = frozenset({"grep", "egrep", "fgrep", "rgrep"})
_PS_GLOB_OPTION_HEADS = frozenset({"get-childitem", "gci", "select-string", "sls"})
# 괄호 · 치환 껍데기 — `(cat .env)` 의 `.env)` · `$(ls .env)` 의 `$(ls` 를 경로로 읽으려면 벗긴다(14차 반영 중 실측).
# Grouping and substitution wrappers around a token (`.env)`, `$(ls`) are peeled before the path check.
_TOKEN_WRAPPERS = re.compile(r"^(?:[$<>@]?[({])+|[)}]+$")


def _exclude_options_for(head):
    """그 명령에서 제외 글롭 값을 받는 옵션들 / exclusion options that take a glob for this command."""
    if head in _GREP_FAMILY:
        return _GREP_EXCLUDE_OPTIONS
    if head in _PS_GLOB_OPTION_HEADS or (head in ("ls", "dir") and _CONTEXT["shell"] == "powershell"):
        return _PS_EXCLUDE_OPTIONS
    return frozenset()


def _path_tokens(text):
    """명령의 경로 후보 토큰. 백슬래시는 / 로(Windows 경로). 옵션의 `=값` · `KEY=값` 의 값도 후보에 넣는다.
    제외 글롭 값 옵션(grep --exclude · PowerShell -Exclude · rg -g '!…')의 값은 그런 옵션이 있는 명령에서만 뺀다.
    Path-like tokens; `--opt=value` and `KEY=value` values are candidates too. Exclusion-glob option values
    are dropped only for commands that really have such options.
    따옴표 안 글롭 글자의 표지(`_mark_quoted_literals`)는 글자 그대로의 패턴(`[*]`)으로 읽는다.
    Quoted-glob sentinels are read as literal patterns (`[*]`)."""
    text = _slashed(text)
    try:
        toks = shlex.split(text, posix=True)
    except ValueError:
        toks = _PATHISH.findall(text)
    head = _command_words(text)[0]
    excludes = _exclude_options_for(head)
    rg_globs = head == "rg"
    out, skip = [], False
    for raw in toks:
        if skip:
            skip = False
            continue
        tok = _TOKEN_WRAPPERS.sub("", raw.strip("`")).translate(_SENTINEL_LITERALS)
        name, eq, value = tok.partition("=")
        low = name.lower()
        if low in excludes:
            skip = not eq  # `--exclude X` 는 다음 토큰, `--exclude=X` 는 이 토큰 / next token or this one
            continue
        if rg_globs and low in _RG_GLOB_OPTIONS and eq and value.startswith("!"):
            continue  # `--glob=!x` 는 제외 / an excluding rg glob
        if tok.startswith("!"):
            continue  # 부정 글롭(rg -g '!x' 의 값) — 제외 / a negated glob excludes
        if tok and not tok.startswith("-"):
            out.append(tok.rstrip("/"))
        if eq and value:
            out.append(value.rstrip("/"))
    return out


# ── 따옴표 안 글자는 펼치지 않는다 (회고 원장 R-5) ─────────────────────────────────────────
# Bash 는 따옴표 안의 `*` · `?` · `[` 를 펼치지 않는다. 그 글자를 경로 글롭으로 보면 검색 정규식이 .env 를 집는
# 와일드카드로 읽혀 막혔다. 다만 인자를 스스로 펼치는 명령(find · git · tar …)이나 글자를 실행하는 명령이 그 단계거나
# 뒤 단계면 따옴표가 지켜 주지 못한다 — 그래서 펼치지도 실행하지도 않는 글자 처리 명령(`_QUOTED_LITERAL_HEADS`)으로만
# 끝까지 이어진 단계에서, 명령 전체의 따옴표를 Bash 규칙으로 믿을 수 있을 때만 그 글자를 글자 그대로 본다.
# 표지(사용자 영역 문자)로 바꿔 두면 세그먼트 · 단계 분할을 지나도 자리가 유지되고, 경로 후보(`_path_tokens`)만
# 그것을 글자 그대로의 패턴으로 읽는다 — 다른 판정(재귀 검색 · 환경 나열 …)은 원문을 본다.
# PowerShell 은 cmdlet 이 따옴표 안 와일드카드도 펼치므로 적용하지 않는다.
# Quoted glob characters are literal in Bash. They are read literally only in pipeline stages that, to the
# end of the pipeline, are text tools which neither expand nor execute their arguments, and only when the
# whole command's quoting can be trusted. Sentinels keep their place through segment/stage splitting and
# only the path-candidate check reads them literally; every other check sees the original text.
# Never for PowerShell: cmdlets expand wildcards inside quotes.
_QUOTED_LITERAL_HEADS = frozenset({"grep", "egrep", "fgrep", "echo", "printf", "head", "tail", "wc", "cut",
                                   "tr", "uniq", "sort"})
# 그 명령에서 무언가를 실행하거나 변수에 넣는 옵션(앞부분) — 있으면 그 단계는 글자 그대로 보지 않는다.
# Option prefixes that run something or assign a variable; a stage with one is not read literally.
_QUOTED_LITERAL_UNSAFE_OPTIONS = {"sort": ("--co",), "printf": ("-v",)}
# 따옴표 밖에서 만나면 따옴표 판정을 믿지 않는 꼴 — 매개변수 전개 · 산술 · ANSI-C/로캘 따옴표 · 백틱 · 쓰기 치환 · `<<<`(주석 ·
# 묶음은 훑으며 본다). 큰따옴표 안에서는 앞의 셋과 백틱만 구조를 바꾼다. 홑따옴표 안은 모두 글자다.
# Constructs that make the quote reading untrustworthy outside quotes, and the subset that matters in double quotes.
_QUOTE_SCAN_UNTRUSTED = re.compile(r"\$['{\"]|\$\(\(|`|>\(|<<<")
_QUOTE_SCAN_UNTRUSTED_DOUBLE = re.compile(r"\$\{|\$\(\(|`")
_OPAQUE = "\0"  # 치환 하나가 선 자리 — 이 글자가 든 단계는 글자 그대로 보지 않는다 / stands for a whole substitution
# 뒤에 명령이 오는 셸 키워드와, 묶음을 닫는 키워드 / keywords followed by a command, and those closing a compound
_SCAN_LEADING_KEYWORDS = frozenset({"do", "then", "else", "elif", "if", "while", "until"})
_SCAN_CLOSING_KEYWORDS = frozenset({"done", "fi", "esac"})
_SCAN_OUTPUT_MOVERS = re.compile(r"exec|function|coproc")
# 글자를 지금 셸이 돌린다 / run text in this shell
_SCAN_TEXT_RUNNERS = frozenset({"eval", "source", ".", "trap", "mapfile", "readarray"})
# 이름이 그대로 읽히는 명령 — 뒤 낱말을 명령으로 돌리는 셸 안 머리(`command` · `builtin` · `time`)는 뺀다
# a command whose name reads literally; shell heads that run their next word are not
_SCAN_PLAIN_HEAD = re.compile(r"(?!(?:command|builtin|time)$)(?:[A-Za-z0-9_./+-]+|\[\[?|[{}])")
_SCAN_OPERATORS = ("&>>", "&>", "&&", "||", "|&", ">>", ">|", ">&", "<&", "<>", ";", "&", "|", "<", ">", "\n")
_SCAN_SEPARATORS = frozenset({";", "&", "&&", "||", "\n"})
_SCAN_PIPES = frozenset({"|", "|&"})
_SCAN_OUTPUTS = frozenset({">", ">>", ">|", "&>", "&>>", "<>", ">&"})
_GLOB_SENTINELS = {"*": "", "?": "", "[": ""}
_SENTINEL_LITERALS = str.maketrans({"": "[*]", "": "[?]", "": "[[]"})


def _substitution_end(command, i, depth=0):
    """`$(` · `<(` 의 몸이 `i` 에서 시작할 때 닫는 괄호 다음 자리 — 몸의 따옴표 · 겹친 치환을 Bash 규칙으로 건너뛴다. 못 믿는
    꼴(주석 · 묶음 · 히어독 · 줄바꿈 · `case` · 너무 깊음)이면 None.
    Index just past the closing paren of a substitution whose body starts at `i`; None when it cannot be trusted."""
    start, quote = i, None
    while i < len(command) and depth <= _SUBSTITUTION_MAX_DEPTH:
        ch = command[i]
        if quote == "'":
            quote = None if ch == "'" else quote
            i += 1
        elif ch == "\\":
            i += 2
        elif (_QUOTE_SCAN_UNTRUSTED_DOUBLE if quote else _QUOTE_SCAN_UNTRUSTED).match(command, i):
            return None
        elif command.startswith("$(", i) or (not quote and command.startswith("<(", i)):
            i = _substitution_end(command, i + 2, depth + 1)
            if i is None:
                return None
        elif quote:
            quote = None if ch == '"' else quote
            i += 1
        elif ch == ")":
            # `case` 갈래의 `)` 는 닫는 괄호가 아니다 / a case branch's paren does not close the body
            return None if re.search(r"\bcase\b", command[start:i]) else i + 1
        elif ch in "#({}\n" or command.startswith("<<", i):
            return None
        else:
            quote = ch if ch in "'\"" else None
            i += 1
    return None


def _scan_bash(command):
    """Bash 따옴표 규칙으로 낱말 · 연산자를 나눈다 — (낱말 · 연산자 목록, 히어독에서 멈췄는가). 낱말은 [(자리, 글자, 따옴표
    안?)], 연산자는 문자열이다. 믿을 수 없는 꼴(주석 · 괄호 · 중괄호 · 닫히지 않은 따옴표 …)이면 None. 치환 `$(…)` · `<(…)` 은 몸을
    건너뛰고 `_OPAQUE` 한 글자로 남긴다. 히어독을 만나면 그 파이프라인 앞까지만 낸다 — 앞 글자의 따옴표는 뒤 글자가 바꾸지
    못한다. 따옴표 밖 백슬래시가 이스케이프한 글자는 따옴표 안으로 치지 않는다(예전 판정 그대로 — 막는 쪽).
    (words and operators, stopped at a heredoc?), or None when the quoting cannot be trusted. A substitution body is
    skipped and left as one `_OPAQUE` character; at a heredoc only the pipelines before it are returned.
    A backslash-escaped character outside quotes is not counted as quoted (unchanged, fail closed)."""
    items, word, started, quote, i = [], [], False, None, 0
    while i < len(command):
        ch = command[i]
        if quote != "'":
            if (_QUOTE_SCAN_UNTRUSTED_DOUBLE if quote else _QUOTE_SCAN_UNTRUSTED).match(command, i):
                return None
            if command.startswith("$(", i) or (not quote and command.startswith("<(", i)):
                word.append((i, _OPAQUE, False))
                started, i = True, _substitution_end(command, i + 2)
                if i is None:
                    return None
                continue
            if not quote and command.startswith("<<", i):
                last = max((k for k, item in enumerate(items) if isinstance(item, str) and item in _SCAN_SEPARATORS),
                           default=-1)
                return items[:last + 1], True
        if quote == "'" or (quote == '"' and ch == '"'):
            if ch == quote:
                quote = None
            else:
                word.append((i, ch, True))
            i += 1
            continue
        if quote == '"':
            if ch == "\\" and command[i + 1:i + 2] in ("$", "`", '"', "\\", "\n"):
                i += 1
            word.append((i, command[i], True))
            i += 1
            continue
        if ch in "'\"":
            quote, started = ch, True
            i += 1
            continue
        if ch == "\\":
            if command[i + 1:i + 2] not in ("", "\n"):
                word.append((i + 1, command[i + 1], False))
                started = True
            i += 2
            continue
        if ch in "#(){}":
            return None
        op = next((o for o in _SCAN_OPERATORS if command.startswith(o, i)), None)
        if op or ch in " \t\r":
            # `2>` 의 2 는 리디렉션의 일부다 / the fd number of `2>` belongs to the redirection
            fd_number = op and op[0] in "<>" and word and all(c.isdigit() and not q for _, c, q in word)
            if started and not fd_number:
                items.append(word)
            word, started = [], False
            if op:
                items.append(op)
            i += len(op) if op else 1
            continue
        word.append((i, ch, False))
        started = True
        i += 1
    if quote:
        return None
    if started:
        items.append(word)
    return items, False


def _scan_pipelines(items):
    """낱말 · 연산자 → 파이프라인 목록 — 단계 = {"words": 낱말들, "outputs": [(연산자, 대상 낱말)]}.
    대상 없는 리디렉션이면 None. Pipelines of stages with their words and output redirections."""
    pipelines, stages, stage, pending = [], [], {"words": [], "outputs": []}, None
    for item in items:
        if isinstance(item, list):
            if pending in _SCAN_OUTPUTS:
                stage["outputs"].append((pending, item))
            elif pending is None:
                stage["words"].append(item)
            pending = None
            continue
        if pending is not None:
            return None
        if item in _SCAN_SEPARATORS or item in _SCAN_PIPES:
            stages.append(stage)
            stage = {"words": [], "outputs": []}
            if item in _SCAN_SEPARATORS:
                pipelines.append(stages)
                stages = []
        else:
            pending = item
    if pending is not None:
        return None
    stages.append(stage)
    pipelines.append(stages)
    return pipelines


def _word_text(word):
    return "".join(ch for _, ch, _ in word)


def _compound_output_unseen(pipelines, stopped):
    """묶음(`for … done`)의 출력이 어디로 가는지 다 보지 못하거나 다른 단계 · 파일로 가는가 — 그러면 고리 안 단계를 글자 그대로
    보지 않는다. `exec`(셸 자체의 출력을 돌린다) · `function` · `coproc`(묶음에 이름을 붙여 나중에 잇는다)가 어느 낱말에든 있으면
    못 본 것으로 친다. Does a compound's output go to another stage or a file, or can this line not tell?"""
    if stopped or any(_SCAN_OUTPUT_MOVERS.search(_word_text(word))
                      for stages in pipelines for stage in stages for word in stage["words"]):
        return True
    return any(
        stages[0]["words"] and _word_text(stages[0]["words"][0]) in _SCAN_CLOSING_KEYWORDS
        and (len(stages) > 1 or stages[0]["outputs"]) for stages in pipelines)


def _null_or_fd(op, target):
    """`/dev/null` 이나 파일 기술자 복제로만 내보내는가 / is the output only /dev/null or an fd duplication?"""
    text = _word_text(target)
    return text == "/dev/null" or (op == ">&" and bool(re.fullmatch(r"\d+|-", text)))


def _substitution_may_move_output(pipelines, stopped):
    """치환 · 히어독이 있는 줄에서 지금 셸의 출력이 옮겨 갈 수 있는가 — 글자를 돌리는 명령(`eval` · `source` · `.` · `trap` …)이나
    `exec` · `function` · `coproc` 가 있거나, 명령 이름을 못 읽는 단계가 있다(`$(echo exec) >out`). 그러면 줄 전체를
    글자 그대로 보지 않는다. 치환도 히어독도 없는 줄은 재지 않는다(판정이 예전과 같다).
    On a line with a substitution or a heredoc, could this shell's own output move? Then nothing is read literally."""
    stages = [stage for pipeline in pipelines for stage in pipeline]
    if not stopped and not any(_holds_substitution(stage) for stage in stages):
        return False
    texts = [_word_text(word) for stage in stages for word in stage["words"]]
    return (any(text in _SCAN_TEXT_RUNNERS or _SCAN_OUTPUT_MOVERS.fullmatch(text) for text in texts)
            or any(not _plain_head(stage) for stage in stages))


def _plain_head(stage):
    """단계의 명령 이름이 그대로 읽히는가 — 앞의 셸 키워드 · 대입은 건너뛴다. 대입뿐이면 명령이 없으니 참이다.
    Does the stage's command name read literally, after keywords and assignments? True when it has none."""
    for word in stage["words"]:
        text = _word_text(word)
        if text in _SCAN_LEADING_KEYWORDS or _ASSIGNMENT.fullmatch(text):
            continue
        return bool(_SCAN_PLAIN_HEAD.fullmatch(text))
    return True


def _holds_substitution(stage):
    """단계의 낱말이나 출력 대상에 치환이 있는가 / does the stage hold a substitution?"""
    return any(ch == _OPAQUE for word in [*stage["words"], *(target for _, target in stage["outputs"])]
               for _, ch, _ in word)


def _literal_stage(stage, skip_keywords=False):
    """이 단계의 따옴표 안 글자를 글자 그대로 볼 수 있는가 — 앞쪽 대입 뒤 명령이 글자 처리 명령이고, 무언가를
    실행하는 옵션이 없고, 파일로 내보내지 않는다(`/dev/null` · 파일 기술자 복제는 된다). 치환이 든 단계는 아니다.
    `skip_keywords` 면 앞의 셸 키워드(`do` · `then` …)를 건너뛰고 명령을 본다.
    Can this stage's quoted characters be read literally? A text tool after any leading assignments, no
    option that runs something, no substitution, and no output to a file (/dev/null and fd duplication are fine)."""
    words = stage["words"]
    if _holds_substitution(stage):
        return False
    k = 0
    while skip_keywords and k < len(words) and _word_text(words[k]) in _SCAN_LEADING_KEYWORDS \
            and not any(q for _, _, q in words[k]):
        k += 1
    while k < len(words) and _ASSIGNMENT.fullmatch(_word_text(words[k])) \
            and not any(q for _, _, q in words[k][:_word_text(words[k]).index("=") + 1]):
        k += 1
    if k >= len(words) or any(q or ch in "*?[" for _, ch, q in words[k]):
        return False
    head = _command_name(_word_text(words[k]))
    if head not in _QUOTED_LITERAL_HEADS:
        return False
    unsafe = _QUOTED_LITERAL_UNSAFE_OPTIONS.get(head)
    if unsafe and any(_word_text(w).startswith(unsafe) for w in words[k + 1:]):
        return False
    return all(_null_or_fd(op, target) for op, target in stage["outputs"])


def _mark_quoted_literals(command):
    """Bash 에서 글자 처리 단계의 따옴표 안 글롭 글자를 표지로 바꾼 명령 — 바꿀 곳이 없거나 믿을 수 없으면 원문.
    The command with quoted glob characters of literal-safe Bash stages replaced by sentinels; else unchanged."""
    if _CONTEXT["shell"] != "bash":
        return command
    scanned = _scan_bash(command)
    pipelines = _scan_pipelines(scanned[0]) if scanned else None
    if not pipelines or _substitution_may_move_output(pipelines, scanned[1]):
        return command
    inside = not _compound_output_unseen(pipelines, scanned[1])
    chars = list(command)
    for stages in pipelines:
        # 키워드는 파이프라인 첫 단계에서만 건너뛴다 — `… | while echo x; do sh` 의 고리는 앞 단계의 출력을 받는다
        # keywords are skipped in the first stage only: a later compound receives the earlier stages' output
        literal = [_literal_stage(stage, inside and k == 0) for k, stage in enumerate(stages)]
        for k, stage in enumerate(stages):
            if all(literal[k:]):  # 이 단계부터 파이프라인 끝까지 / this stage through the end of the pipeline
                for word in stage["words"]:
                    for index, ch, quoted in word:
                        if quoted and ch in _GLOB_SENTINELS:
                            chars[index] = _GLOB_SENTINELS[ch]
    return "".join(chars)


def _has_dotenv_path(text):
    """.env 꼴 경로가 있는가(템플릿 제외 · 와일드카드는 실제 항목) / Is there a .env-like path?"""
    for tok in _path_tokens(text):
        comp = tok.rsplit("/", 1)[-1].lower()
        if any(ch in comp for ch in "*?["):
            matches = None if _unresolvable(tok) else _glob_matches(tok)
            if matches is None:
                if _name_glob_may_hit_dotenv(comp):  # 못 읽으면 이름으로 — 막는 쪽 / unreadable: by name
                    return True
            elif any(_is_dotenv_name(os.path.basename(m).lower()) for m in matches):
                return True
        elif _is_dotenv_name(comp):
            return True
    return False


def _mentions_dotenv(stage):
    """쓰기 대상을 뺀 나머지에 .env 꼴 경로가 있는가 — 따옴표 밖 입력 리디렉션이 읽는 낱말(붙여 쓴 `cat<.env.local` 도)을
    더해 본다(낱말 나누기는 `<` 에서 끊지 않는다 · AntiGravity 2 · 3차).
    A .env-like path outside write targets, plus what unquoted input redirections read (attached ones too)."""
    return (_has_dotenv_path(_REDIRECT_TARGET.sub(" ", stage))
            or any(_has_dotenv_path(target) for target in _input_redirect_targets(stage)))


def _pattern_positions(args, valued):
    """검색 인자에서 «패턴» 자리 — 다음 낱말로 받은 -e/--regexp 의 값, 그것이 없으면 첫 위치 인자. -f(패턴 파일)의
    값은 파일이라 넣지 않는다. 짧은 옵션 묶음은 `_short_flags` 와 같은 규칙으로 읽는다(`-exclude` = `-e xclude` —
    패턴이 낱말 안에 있으니 뒤의 위치 인자는 전부 대상이다).
    Pattern slots in search args: -e/--regexp values given as the next word, else the first positional."""
    picks, positional, given, take, options_done = [], [], False, None, False
    for i, w in enumerate(args):
        if take is not None:
            if take == "e":
                picks.append(i)
            take = None
            continue
        if options_done or w == "--":
            # `--` 뒤는 전부 위치 인자다 — `grep -- -e .env` 의 `-e` 는 패턴 글자, `.env` 는 읽힐 파일이다.
            # Everything after `--` is positional (`grep -- -e .env` reads .env with the pattern "-e").
            if options_done:
                positional.append(i)
            options_done = True
            continue
        if w.startswith("--"):
            opt = w.split("=", 1)[0]
            # GNU 는 겹치지 않는 앞부분도 받는다(`--reg` = `--regexp`) — 그 꼴도 패턴을 준 것으로 본다(커밋 보안 검토 HIGH).
            # GNU accepts unambiguous prefixes (--reg = --regexp); treat them as giving the pattern.
            full = next((f for f in ("--regexp", "--file") if len(opt) >= 5 and f.startswith(opt)), None)
            if full:
                given = True
                take = ("e" if full == "--regexp" else "value") if "=" not in w else None
                continue
            if opt not in _KNOWN_SEARCH_LONGS:
                return []  # 모르는 긴 옵션 — 어느 낱말이 패턴인지 모른다: 아무것도 빼지 않는다 / unknown: drop nothing
            if "=" not in w and w in _GREP_VALUE_OPTIONS:
                take = "value"
            continue
        if w.startswith("-") and w != "-":
            for k, ch in enumerate(w[1:], 1):
                if ch in valued:
                    given = given or ch in "ef"
                    take = ch if k == len(w) - 1 else None
                    break
            continue
        positional.append(i)
    return picks if given else picks + positional[:1]


# 패턴을 뺀 뒤 다시 이어 붙여도 같은 낱말로 읽히는 인자 — 공백 · 따옴표 · 리디렉션 · 파이프 · 묶음 · 치환 · 주석 글자가 없다.
# An argument that reads back as the same word after re-joining: no whitespace, quote, redirect, pipe, grouping,
# substitution or comment character.
_REJOINABLE_ARG = re.compile(r"[^\s'\"<>|;&()$`{}#]+")


def _without_search_pattern(stage):
    """검색 명령이면 패턴 인자를 뺀 낱말로 — 패턴은 경로가 아니다(`grep "\\.env" 문서` 는 .env 를 읽지 않는다 ·
    원장 #1917 P1-5). 🔴 확신할 때만 뺀다 — 그 밖은 단계를 그대로 돌려줘 원래 판정(막는 쪽)을 받는다(AntiGravity 교차 검토):
    - 검색 명령이 명령 자리(첫 낱말 · `git grep`)에 있을 때만 — `git diff rg .env` 의 rg 는 인자다.
    - 입력 리디렉션이 없을 때만 — `grep <.env KEY` 의 `<.env` 는 패턴 자리에 선 읽기다. 출력 리디렉션은 먼저 걷는다.
    - 빈 낱말을 버리지 않는다 — `grep "" .env` 의 패턴은 빈 낱말이고, 버리면 .env 가 패턴 자리로 밀린다.
    - 남는 낱말이 다시 이어 붙여도 같은 낱말일 때만 — `--label "x >"` 를 풀어 쓰면 `> .env` 가 쓰기로 읽힌다.
    - 따옴표를 믿을 수 있을 때만(`\\"` · 백틱 · `#` 이 없다) — 따옴표 짝을 잘못 읽으면 .env 가 «패턴» 안으로 삼켜진다.
    findstr 은 제 문법이라 그대로 둔다. Drop the pattern argument of a search only when certain; otherwise return
    the stage unchanged so the original (fail-closed) verdict applies."""
    text = _OUTPUT_REDIRECT.sub(" ", stage)
    if not _quotes_trustworthy(text) or _unquoted_lt(text):
        return stage
    try:
        words = shlex.split(_slashed(text), posix=True)
    except ValueError:
        return stage
    name = _command_name(words[0]) if words else ""
    if name in _SEARCH_COMMANDS and name != "findstr":
        head, args = words[:1], words[1:]
    elif name == "git" and len(words) > 1 and words[1] == "grep":
        name, head, args = "git-grep", words[:2], words[2:]
    else:
        return stage
    drop = set(_pattern_positions(args, _RG_VALUED_SHORTS if name == "rg" else _GREP_VALUED_SHORTS))
    kept = [*head, *(w for i, w in enumerate(args) if i not in drop)]
    if not drop or not all(_REJOINABLE_ARG.fullmatch(w) for w in kept):
        return stage
    return " ".join(kept)


def _reads_dotenv(stage):
    """단계가 .env 내용을 출력할 수 있는가 — 검색 패턴은 경로로 보지 않는다 / Can this stage print .env contents?"""
    if not _mentions_dotenv(_without_search_pattern(stage)) or _count_only_grep(stage):
        return False
    head, words = _command_words(_REDIRECT_TARGET.sub(" ", stage))
    if head in _DOTENV_SAFE_HEADS:
        return False
    # 내용을 안 내는 git 하위 명령도 stdin 으로 받은 줄은 낸다 — `show-ref --exclude-existing` 은 ref 가 아닌 줄을,
    # `check-ignore --stdin -n -v` 는 모든 줄을 찍는다(Grok · AntiGravity 교차 검토). 입력 리디렉션이 있으면 면제하지 않는다.
    # Even content-free git subcommands echo lines read from stdin; no exemption with an input redirect.
    return not (head == "git" and words and words[0].lower() in _GIT_SAFE_SUBCOMMANDS and "<" not in stage)


# ── 재귀 검색 · 나열 파이프라인이 .env 를 읽는가 (회고 원장 R-4) ─────────────────────────────
# 🔴 grep -r · findstr /s · Get-ChildItem | Select-String 은 .gitignore 를 보지 않아 .env 의 일치 줄을 값째 낸다.
#    rg 는 숨김 · .gitignore 파일을 기본으로 건너뛰지만, 무시 해제(-u)는 숨김 아닌 .env 꼴(prod.env)을, 숨김까지
#    풀면(-uu) 전부를, 포함 글롭(-g X)은 그 규칙들을 넘어 맞는 파일을 읽는다. 명령 글자로는 «그 폴더에 어떤 .env 꼴
#    파일이 있는가» 를 알 수 없어 파일 시스템을 본다 — 실제로 있는 파일마다 그 검색의 포함 · 제외 규칙에 대 본다
#    (고정 표본 이름에 대 보면 prod.env 를 놓친다, 14차). 큰 폴더는 2초 · 2만 파일에서, 못 읽는 하위 폴더는 바로
#    멈추고 «있다» 로 본다(막는 쪽). 개수만 · 파일 이름만 내는 검색은 통과.
# Recursive searches ignore .gitignore; the hook enumerates the .env-like files really on disk and checks each
# against the search's own include/exclude rules (bounded, fail closed).
_GREP_VALUE_OPTIONS = frozenset({"-e", "-f", "-m", "-A", "-B", "-C", "-d", "-D", "--regexp", "--file",
                                 "--max-count", "--context", "--after-context", "--before-context",
                                 "--exclude", "--include", "--exclude-dir", "--label", "-g", "--glob",
                                 "--iglob", "-t", "-T", "--type", "--type-not", "-j", "--threads"})
# rg 만의 값 옵션(rg 도움말) — grep 의 `-E` 는 플래그지만 rg 의 `-E` 는 인코딩 값을 받는다. `-r ""`(바꿀 글자)의 빈 값이
# 검색 대상으로 읽혔다(교차 검토 4차). rg-only options that take a value; rg's -E takes an encoding, grep's -E does not.
_RG_VALUE_OPTIONS = _GREP_VALUE_OPTIONS | {"-r", "--replace", "-E", "--encoding", "-M", "--max-columns", "--max-depth",
                                           "--max-filesize", "--path-separator", "--pre", "--pre-glob", "--sort",
                                           "--sortr", "--colors", "--engine", "--type-add", "--ignore-file"}
# 패턴 자리를 셀 때 아는 긴 옵션 — 이 밖의 긴 옵션이 있으면 패턴을 빼지 않는다(값을 받는지 모른다).
# Long options known when locating the pattern; any other long option means nothing is dropped.
_KNOWN_SEARCH_LONGS = _GREP_VALUE_OPTIONS | {
    "--count", "--ignore-case", "--no-ignore-case", "--line-number", "--recursive", "--dereference-recursive",
    "--extended-regexp", "--fixed-strings", "--perl-regexp", "--basic-regexp", "--word-regexp", "--line-regexp",
    "--files-with-matches", "--files-without-match", "--only-matching", "--quiet", "--silent", "--no-messages",
    "--with-filename", "--no-filename", "--invert-match", "--color", "--colour", "--null", "--null-data", "--text",
    "--binary-files", "--hidden", "--no-ignore", "--files", "--smart-case", "--case-sensitive", "--no-heading",
    "--heading", "--column", "--count-matches", "--max-depth", "--follow", "--untracked", "--no-index", "--cached",
    "--exclude-standard", "--no-exclude-standard", "--and", "--or", "--not", "--all-match", "--name-only",
    "--full-name"}
_WALK_SKIP = frozenset({".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache",
                        ".pytest_cache", ".ruff_cache", ".tox"})
# 검색 명령 — 단계의 첫 낱말이 아니어도 찾는다(env · timeout · sudo · if · do · ! 같은 접두 뒤, 14차 반영 중 실측).
# Search commands, found anywhere in the stage (past env, timeout, sudo, if, do, ! and other prefixes).
_SEARCH_COMMANDS = frozenset({"grep", "egrep", "fgrep", "rgrep", "rg", "findstr"})


def _plain_words(text, keep_slots=False):
    """shlex 낱말 — 백슬래시는 / 로(Bash 의 따옴표 앞 이스케이프는 남긴다), 괄호 · 치환 껍데기는 벗기고 껍데기뿐이던
    낱말은 뺀다. keep_slots 면 앞뒤 끝(묶음 `( … )` · `{ …`)의 것만 빼고 가운데 것은 빈 낱말로 남긴다 — 검색 인자의
    자리를 셀 때 `""` · `"{}"` · 따옴표 없는 `{}` 도 한 자리다(`grep -rn "{}" . 문서` 의 `.` 은 대상이다 · 교차 검토
    2 · 3차). 그 밖의 호출처(cd 추적 등)는 빈 낱말을 받지 않는다 — `cd $( … )` 의 빈 낱말이 «지금 폴더» 로 풀렸다(4차).
    shlex words with wrappers peeled and wrapper-only words dropped; keep_slots keeps the middle ones as empty
    words so a search argument slot is never lost. Other callers (cd tracking) never see empty words."""
    text = _slashed(text)
    try:
        toks = shlex.split(text, posix=True)
    except ValueError:
        toks = text.split()
    words = [_TOKEN_WRAPPERS.sub("", t.strip("`")) for t in toks]
    if not keep_slots:
        return [w for w in words if w]
    start, end = 0, len(words)
    while start < end and not words[start]:
        start += 1
    while end > start and not words[end - 1]:
        end -= 1
    return words[start:end]


def _command_name(word):
    """경로 · .exe 를 걷은 소문자 이름 / lower-cased base name without path or .exe."""
    name = word.rsplit("/", 1)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def _walk_dotenv(root, recursive):
    """폴더 아래 .env 꼴 파일의 상대 경로 조각들 — 너무 크거나 오래 걸리거나 못 읽은 하위 폴더가 있으면 None.
    recursive=False 면 바로 아래만 본다. Relative path parts of .env-like files under a folder; None when
    too big, too slow or partly unreadable. Only the top level when not recursive."""
    deadline, seen, found, errors = time.monotonic() + 2.0, 0, [], []
    for dirpath, dirnames, filenames in os.walk(root, onerror=errors.append):
        rel = os.path.relpath(dirpath, root).replace("\\", "/")
        prefix = () if rel == "." else tuple(rel.split("/"))
        dirnames[:] = [d for d in dirnames if d not in _WALK_SKIP] if recursive else []
        found.extend(prefix + (name,) for name in filenames if _is_dotenv_name(name.lower()))
        seen += len(filenames)
        if seen > 20000 or time.monotonic() > deadline:
            return None
    return None if errors else found


def _dotenv_files(target, recursive=True):
    """대상(파일 · 폴더 · 와일드카드) 아래 .env 꼴 파일의 상대 경로 조각들 — 작업 폴더 후보 전부에서. 셀 수 없으면
    None(막는 쪽): 셸만 아는 경로 · 모르는 작업 폴더 · 어느 후보에도 없는 대상 · 너무 큰 폴더.
    .env-like files under the target across every cwd candidate, or None when they cannot be enumerated."""
    # 빈 대상(`grep -rn K "" 문서` 의 `""`)은 «지금 폴더» 가 아니다 — 셈하지 않고 막는 쪽 / an empty target is not the cwd
    if not target or _unresolvable(target):
        return None
    if any(ch in target for ch in "*?["):
        matches = _glob_matches(target)
        if matches is None:
            return None
        found = []
        for match in matches:
            sub = _dotenv_files(match, recursive)
            if sub is None:
                return None
            found.extend(sub)
        return found
    if _cwd_unknown() and not os.path.isabs(_native(target) or ""):
        return None
    roots = list(dict.fromkeys(os.path.normpath(r) for r in _resolve_all(target) if os.path.exists(r)))
    if not roots:
        return None  # 어느 후보에도 없는 대상 — 막는 쪽 / missing under every candidate: fail closed
    found = []
    for root in roots:
        if os.path.isdir(root):
            sub = _walk_dotenv(root, recursive)
            if sub is None:
                return None
            found.extend(sub)
        elif _is_dotenv_name(os.path.basename(root).lower()):
            found.append((os.path.basename(root),))
    return found


def _search_call(stage):
    """단계 안의 검색 명령 → (이름, 인자, 앞 낱말들). `git … grep` 은 git 의 하위 명령이라 «git-grep» 으로 낸다.
    The search command in a stage as (name, args, preceding words); `git … grep` is reported as git-grep."""
    words = _plain_words(stage, keep_slots=True)
    for k, word in enumerate(words):
        name = _command_name(word)
        if name not in _SEARCH_COMMANDS:
            continue
        before = [_command_name(w) for w in words[:k]]
        return ("git-grep" if "git" in before else name), words[k + 1:], words[:k]
    return None


def _search_targets(words, value_options=None):
    """패턴 다음의 위치 인자 = 검색 대상. -e · -f 로 패턴을 주면 첫 위치 인자부터 대상이다. value_options 는 값을
    받는 옵션(기본 grep · rg 공통 — rg 는 `_RG_VALUE_OPTIONS`).
    Positional arguments after the pattern; with -e/-f every positional argument is a target."""
    value_options = _GREP_VALUE_OPTIONS if value_options is None else value_options
    positional, skip, pattern_given = [], False, False
    for w in words:
        if skip:
            skip = False
        elif w in value_options:
            skip = True
            pattern_given = pattern_given or w in ("-e", "-f", "--regexp", "--file")
        elif w.startswith("-"):
            pattern_given = pattern_given or w.startswith(("--regexp=", "--file="))
        else:
            positional.append(w)
    return positional if pattern_given else positional[1:]


def _recurse_value(value):
    """grep 의 디렉터리 동작 값이 recurse 인가 — GNU 는 겹치지 않는 앞부분(rec)도 받는다.
    Is a grep directories action `recurse`? GNU accepts unambiguous prefixes (rec)."""
    return len(value) >= 3 and "recurse".startswith(value)


def _grep_is_recursive(name, args):
    """grep 계열이 재귀인가 — rgrep · -r/-R(붙여 쓴 꼴 포함) · --recursive · --dereference-recursive 와 그 줄임
    (GNU 는 겹치지 않는 앞부분을 받는다: --rec · --der, 13차) · -d recurse · --directories=recurse(--di 줄임).
    Is this grep recursive? Bundled short flags, GNU long-option abbreviations, -d/--directories recurse."""
    if name == "rgrep":
        return True
    for i, w in enumerate(args):
        nxt = args[i + 1] if i + 1 < len(args) else ""
        opt, eq, value = w.partition("=")
        if not w.startswith("--"):
            if re.match(r"-[A-Za-z]*[rR]", w) or (re.fullmatch(r"-[A-Za-z]*d", w) and _recurse_value(nxt)):
                return True
            continue
        if len(opt) >= 5 and ("--recursive".startswith(opt) or "--dereference-recursive".startswith(opt)):
            return True
        if len(opt) >= 4 and "--directories".startswith(opt) and _recurse_value(value if eq else nxt):
            return True
    return False


def _grep_filters(args):
    """grep 의 파일 거르개 [(종류, 글롭)] — 순서대로(마지막 일치가 이긴다) / grep file filters, in order."""
    filters, take = [], None
    for w in args:
        if take:
            filters.append((take, w))
            take = None
            continue
        opt, eq, value = w.partition("=")
        if opt in ("--include", "--exclude", "--exclude-dir"):
            if eq:
                filters.append((opt, value))
            else:
                take = opt
    return filters


def _grep_reads(parts, filters):
    """grep -r 이 그 파일을 읽는가 — --exclude-dir 는 폴더 이름, --include/--exclude 는 파일 이름에 대고 마지막 일치가
    이긴다. 아무것도 안 맞으면 첫 거르개가 --include 일 때만 건너뛴다(GNU 규칙). 포함은 대소문자 무시(넓게), 제외는
    구분(좁게) — 막는 쪽. Would grep -r read this file? GNU last-match-wins; with no match the file is skipped
    only when the first filter is --include. Includes match case-insensitively, excludes case-sensitively."""
    *dirs, name = parts
    if any(kind == "--exclude-dir" and fnmatch.fnmatchcase(d, glob) for kind, glob in filters for d in dirs):
        return False
    verdict = None
    for kind, glob in filters:
        if kind == "--include" and fnmatch.fnmatchcase(name.lower(), glob.lower()):
            verdict = True
        elif kind == "--exclude" and fnmatch.fnmatchcase(name, glob):
            verdict = False
    if verdict is not None:
        return verdict
    first = next((kind for kind, _glob in filters if kind != "--exclude-dir"), None)
    return first != "--include"


def _rg_globs(args):
    """rg 의 -g/--glob/--iglob 값들(`!` 는 제외) / rg glob values (`!` excludes)."""
    globs, take = [], False
    for w in args:
        if take:
            globs.append(w)
            take = False
            continue
        opt, eq, value = w.partition("=")
        if opt in _RG_GLOB_OPTIONS:
            if eq:
                globs.append(value)
            else:
                take = True
    return globs


def _include_glob_hits(glob, parts):
    """rg 포함 글롭이 맞는가 — 넓게: 대소문자 무시, `/` 가 있으면 상대 경로 전체(앞의 `**/` 는 없어도 맞음), 없으면
    마지막 이름. Does an rg include glob match? Broadly: case-insensitive, whole relative path when it has `/`."""
    glob = glob.lower().lstrip("/")
    rel = "/".join(parts).lower()
    if "/" not in glob:
        return fnmatch.fnmatchcase(parts[-1].lower(), glob)
    return fnmatch.fnmatchcase(rel, glob) or (glob.startswith("**/") and fnmatch.fnmatchcase(rel, glob[3:]))


def _rg_reads(parts, globs, no_ignore, hidden, ignored=frozenset()):
    """rg 가 그 파일을 읽는가 — 포함 글롭이 맞으면 무시 · 숨김 규칙을 넘어 읽고(재정의가 가장 먼저), 포함 글롭이
    있는데 안 맞으면 안 읽는다. 제외 글롭이 이름에 맞으면 안 읽는다. 그 밖은 숨김(점으로 시작)이면 숨김 포함일 때만,
    git 이 무시하는 파일(`ignored` — 호출자가 git 에 물어 넘긴다)이면 무시 해제일 때만 읽는다. 숨김 폴더는 숨김 포함이거나
    그 폴더를 집는 포함 글롭이 있을 때만 내려간다. .env 꼴이 .gitignore 에 있다고 가정하지 않는다 — 무시되지 않은
    prod.env 는 rg 기본값도 읽는다(Grok 교차 검토 반례 `rg -e .env -e KEY .`).
    Would rg read this file? Include globs override ignore and hidden rules; otherwise hidden files need --hidden
    and files git ignores (as git reports them) need --no-ignore."""
    *dirs, name = parts
    includes = [g for g in globs if not g.startswith("!")]
    excludes = [g[1:] for g in globs if g.startswith("!")]
    if not hidden and any(d.startswith(".") and not any(_include_glob_hits(g, [d]) for g in includes)
                          for d in dirs):
        return False
    if any(_include_glob_hits(g, parts) for g in includes):
        return True
    if includes:
        return False
    if any("/" not in g and fnmatch.fnmatchcase(name, g) for g in excludes):
        return False
    return (hidden or not name.startswith(".")) and (no_ignore or tuple(parts) not in ignored)


# 대상 폴더 바로 아래의 있을 리 없는 이름 — 이것까지 무시되면 폴더 자체가 무시된 것이다 / a name no folder holds
_GIT_IGNORE_SENTINEL = "scamanager-hook-ignore-probe-3f9c"


def _git_ignored_parts(target, hits):
    """대상 폴더 아래 .env 꼴 파일 가운데 git 이 무시하는 것 — `git check-ignore --no-index`(추적 여부와 상관없이 규칙만,
    rg 와 같다)로 묻는다. 그 파일이 있는 작업 폴더 후보 모두에서 무시될 때만 무시로 본다. git 이 없거나 · 저장소 밖이거나
    (rg 도 저장소 밖에서는 .gitignore 를 보지 않는다) · 2초를 넘기거나 · 파일 대상(rg 는 이름을 준 파일을 무시 규칙과
    상관없이 읽는다)이면 무시 안 됨 — 막는 쪽.
    Hits git ignores in every cwd candidate holding them; anything unknown counts as not ignored (fail closed)."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    checked, unignored = set(), set()
    for root in dict.fromkeys(os.path.normpath(r) for r in _resolve_all(target) if os.path.isdir(r)):
        present = ["/".join(parts) for parts in hits if os.path.exists(os.path.join(root, *parts))]
        if not present:
            continue
        try:
            done = subprocess.run(["git", "-C", root, "check-ignore", "--no-index", "-z", "--stdin"],
                                  input="".join(p + "\0" for p in [*present, _GIT_IGNORE_SENTINEL]).encode("utf-8"),
                                  env=env, capture_output=True, timeout=2, check=False)
            listed = set(done.stdout.decode("utf-8", "replace").split("\0")) if done.returncode in (0, 1) else set()
        except (OSError, subprocess.SubprocessError):
            listed = set()
        # 없는 이름(표지)까지 무시되면 대상 폴더 자체(또는 그 위)가 무시된 것이다 — rg 는 이름을 준 폴더 안을 그래도
        # 읽으므로 git 의 답을 믿지 않는다(AntiGravity 2차 — `rg KEY secrets` 에 `.gitignore` 의 `secrets/`).
        # If even a made-up name is ignored, the root itself is ignored; rg still searches a folder it is given.
        if _GIT_IGNORE_SENTINEL in listed:
            listed = set()
        checked.update(present)
        unignored.update(p for p in present if p not in listed)
    return frozenset(parts for parts in hits if "/".join(parts) in checked - unignored)


# 값을 받는 짧은 옵션 글자 — 묶음에서 이 글자 뒤는 그 값이다(grep 도움말 · rg 도움말).
# Short options that take a value; in a bundle, everything after such a letter is its value.
_GREP_VALUED_SHORTS = "efmABCdD"
_RG_VALUED_SHORTS = "efgtTjmABCrEMd"


def _short_flags(words, valued):
    """짧은 옵션 묶음의 플래그 글자 — 값을 받는 글자를 만나면 묶음의 나머지(없으면 다음 낱말)는 그 값이다.
    `-exclude` 는 `-e xclude` 라 c · l 이 플래그가 아니다(14차 반영 중 실측 — «개수만» 으로 오판했다).
    Flag letters of short-option bundles; after a value-taking letter the rest (or the next word) is its value."""
    flags, skip = set(), False
    for w in words:
        if skip:
            skip = False
            continue
        if w.startswith("--"):
            skip = "=" not in w and w in _GREP_VALUE_OPTIONS
            continue
        if not w.startswith("-") or w == "-":
            continue
        for i, ch in enumerate(w[1:], 1):
            flags.add(ch)
            if ch in valued:
                skip = i == len(w) - 1
                break
    return flags


def _count_only_words(head, words):
    """검색이 개수 · 존재 · 파일 이름만 내는가 — 플래그를 토큰으로 읽는다(대소문자 구분).
    문맥 · 일치 부분 출력 플래그(-A · -B · -C · -o 등)가 하나라도 있으면 아니다(보안 리뷰 지적 — 첫 판은
    대소문자를 무시해 `-C` 문맥 출력을 «개수만» 으로 읽었다). rg 의 -L 은 «링크 따라가기» 라 제외.
    Count/existence/filename-only search, flags read as tokens (case-sensitive); any context or
    match-output flag disqualifies it. rg's -L means follow links."""
    if head not in _SEARCH_COMMANDS and head != "git-grep":
        return False
    shorts = _short_flags(words, _RG_VALUED_SHORTS if head == "rg" else _GREP_VALUED_SHORTS)
    longs = {w.split("=", 1)[0] for w in words if w.startswith("--")}
    if any(ch in "ABCo" for ch in shorts) or longs & {
            "--after-context", "--before-context", "--context", "--only-matching",
            "--passthru", "--passthrough", "--json", "--replace", "--vimgrep"}:
        return False
    quiet = "cql" if head == "rg" else "cqlL"
    return any(ch in quiet for ch in shorts) or bool(longs & {
        "--count", "--count-matches", "--quiet", "--silent", "--files-with-matches", "--files-without-match",
        "--name-only", "--files"})


def _count_only_grep(stage):
    """단계의 grep 계열이 개수 · 존재 · 파일 이름만 내는가 / count/filename-only grep at the command position."""
    head, words = _command_words(stage)
    return _count_only_words(head, words)


# ── 값을 내는 검색 (원장 #1963 N04 P2-42 · 사용자 결정 #1917-7) ────────────────────────────────────────────────────────
# 패턴이 비밀값 꼴이면 일치한 글자가 곧 비밀값이다 — 개수 · 파일 · 커밋 목록만 내는 꼴만 통과시킨다. 비밀값 꼴 = 알려진 토큰
# 머리(글자 · 숫자 뒤가 아닌 자리 — `^` · `\b` · `=` 뒤 포함) 또는 16자 이상 반복(`{16,}` · BRE `\{40\}`). 16진도 면제하지 않는다
# (커밋 SHA 찾기도 막힌다 — 비밀값도 16진이 많다). `-f 파일` 의 패턴 · 변수로 넘긴 패턴은 못 본다(한계).
# A search whose pattern is shaped like a secret value prints the secret; only count/list/commit-id outputs pass.
_VALUE_PREFIXES = ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_", "sk-", "sk_live_", "sk_test_", "rk_live_",
                   "xoxa-", "xoxb-", "xoxp-", "xoxr-", "xoxs-", "xox[", "glpat-", "-----begin")
# 대소문자를 가리는 머리 — `Asia/Seoul` 같은 낱말과 가른다 / case-sensitive heads, apart from words such as Asia/Seoul
_VALUE_PREFIXES_EXACT = ("AKIA", "ASIA", "AIza")
_LONG_REPEAT = re.compile(r"\\?\{\s*(\d+)\s*(?:,\s*\d*\s*)?\\?\}")
_REGEX_ESCAPE_BOUNDARY = re.compile(r"\\[bB<>AzZ]|\(\?(?:[:=!]|<[=!])")
_VALUE_MIN_REPEAT = 16
# 문맥 창 — `.{N}낱말.{N}`: 아는 낱말의 앞뒤를 자르는 꼴이고 값의 꼴을 고르지 않는다. 글자만 6자 이상인 낱말 하나 · 양쪽 창이
# 다 있을 때만(`{0}` 은 창이 아니다)이고, 자격 · 접속 문자열 이름이나 토큰 머리가 들면 비밀값 꼴 그대로다.
# A context window around one known word (letters only, both sides non-empty); credential and connection-string names
# and token heads never qualify.
_CONTEXT_WINDOW = re.compile(r"\.\\?\{[1-9]\d*\\?\}([A-Za-z]{6,})\.\\?\{[1-9]\d*\\?\}")
_CREDENTIAL_WORD = re.compile(
    r"secret|token|key|pass|pwd|cred|auth|bearer|cookie|session|private|signature|eyj|connection|endpoint|database"
    r"|redis|url|uri|dsn|jaas|seed|mnemonic|sntry|glagent|glffct|github", re.IGNORECASE)
_GIT_LOG_FAMILY = frozenset({"log", "show", "whatchanged", "reflog"})
_GIT_DIFF_FAMILY = frozenset({"diff", "diff-tree", "diff-index", "diff-files"})
_GIT_GLOBAL_VALUED = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"})
# 패치(값 줄)를 내는 git 플래그 / git flags that print patches
# `-L` 줄 로그 · `--remerge-diff` · `--dd` 도 패치를 켠다, 짧은 플래그 묶음(`-up`)도 그 글자로 본다(Cursor #1987)
# line log, remerge-diff and --dd turn patches on too; a short-flag cluster counts by its letters
_GIT_PATCH_FLAG = re.compile(r"-p|-u|-c|-m|-W|--cc|--dd|--patch|--patch-with-stat|--patch-with-raw|--full-diff|-U\d*"
                             r"|-L.*|--remerge-diff|--function-context|--unified(?:=.*)?|--word-diff(?:=.*)?"
                             r"|--word-diff-regex(?:=.*)?|--color-words(?:=.*)?|-(?=[A-Za-z]*[puW])[A-Za-z]{2,}")
# Select-String 의 켜진 Quiet — 매개변수 앞부분(`-q` · `-Qui`)과 `:$true` · `:1` 만. `:$false` · `:0` 은 줄을 낸다(Cursor #1987)
# Quiet turned on: a prefix of -Quiet, optionally `:$true`/`:1`; `:$false`/`:0` prints the lines
_PS_QUIET_ON = re.compile(r"-q(?:u(?:i(?:e(?:t)?)?)?)?(?::(?:\$true|1))?", re.IGNORECASE)
# 파일 이름 · 통계만 내는 git 플래그 / git flags that print file names or stats only
_GIT_NAME_ONLY = frozenset({"--name-only", "--name-status", "--stat", "--numstat", "--shortstat", "--dirstat", "--raw",
                            "--quiet", "-s", "--no-patch", "--summary", "--compact-summary"})
# 해시 · 날짜 · 이름만 내는 형식 자리표 / format placeholders carrying hashes, dates and names only
_GIT_FORMAT_PIECE = re.compile(r"%(x[0-9a-fA-F]{2}|C\([^)]*\)|C(?:red|green|blue|reset)|\([^)]*\)|[ac][a-zA-Z]|.)")
_GIT_SAFE_PIECE = re.compile(r"[HhTtPpnmdD%]|[ac][nNeElLdDrtiIsh]|x[0-9a-fA-F]{2}|C\([^)]*\)|C(?:red|green|blue|reset)")


def _value_shaped(pattern):
    """패턴이 비밀값 꼴인가 — 16자 이상 반복 또는 낱말 경계의 알려진 토큰 머리.
    Is the pattern shaped like a secret value: a repeat of 16+ or a known token head at a word boundary?"""
    window = _CONTEXT_WINDOW.fullmatch(pattern)
    if not (window and not _CREDENTIAL_WORD.search(window.group(1))) \
            and any(int(m.group(1)) >= _VALUE_MIN_REPEAT for m in _LONG_REPEAT.finditer(pattern)):
        return True
    text = _REGEX_ESCAPE_BOUNDARY.sub(" ", pattern)
    lower = text.lower()
    return (any(re.search(r"(?<![a-z0-9])" + re.escape(prefix), lower) for prefix in _VALUE_PREFIXES)
            or any(re.search(r"(?<![A-Za-z0-9])" + prefix, text) for prefix in _VALUE_PREFIXES_EXACT))


def _pattern_candidates(words):
    """패턴일 수 있는 글자 — 낱말마다, 짧은 플래그 묶음은 붙여 쓴 값(`-eghp_…` · `-oe…`)까지.
    Words that may carry a pattern, including values attached to a short-flag cluster."""
    for word in words:
        yield word
        if word.startswith("-") and not word.startswith("--"):
            for k in range(2, len(word)):
                if not word[1:k].isalpha():
                    break
                yield word[k:]


def _git_subcommand(words):
    """git 의 하위 명령과 그 뒤 낱말 — 전역 옵션(`-C 폴더` · `-c 키=값`)을 건너뛴다 / the git subcommand after global options."""
    k = 0
    while k < len(words):
        word = words[k]
        if word in _GIT_GLOBAL_VALUED:
            k += 2
        elif word.startswith("-"):
            k += 1
        else:
            return word.lower(), words[k + 1:]
    return "", []


def _git_pickaxe_values(words):
    """git log · diff 의 찾는 패턴(-G · -S · --grep, 붙여 쓴 꼴 포함) / pickaxe and grep values, attached forms included."""
    for k, word in enumerate(words):
        if word in ("-G", "-S", "--grep", "--grep-reflog") and k + 1 < len(words):
            yield words[k + 1]
        elif word.startswith(("--grep=", "--grep-reflog=")):
            yield word.split("=", 1)[1]
        elif word.startswith(("-G", "-S")) and len(word) > 2:
            yield word[2:]


def _git_format_safe(words):
    """--format · --pretty 가 해시 · 날짜 · 이름만 내는가 — 이름 붙은 형식(oneline 등)은 메시지를 낸다.
    Does --format/--pretty carry hashes, dates and names only? Named formats print messages."""
    fmt = None
    for word in words:
        if word.startswith(("--format=", "--pretty=")):
            fmt = word.split("=", 1)[1]
        elif word == "--oneline":
            fmt = "oneline"
    if fmt is None:
        return False
    for prefix in ("format:", "tformat:"):
        if fmt.startswith(prefix):
            fmt = fmt[len(prefix):]
            break
    else:
        if "%" not in fmt:
            return False
    return all(_GIT_SAFE_PIECE.fullmatch(piece) for piece in _GIT_FORMAT_PIECE.findall(fmt))


def _git_lists_only(sub, words):
    """git log · diff 가 커밋 id · 파일 이름 · 통계만 내는가 / commit ids, file names or stats only?"""
    if any(_GIT_PATCH_FLAG.fullmatch(word) for word in words):
        return False
    flags = {word.split("=", 1)[0] for word in words if word.startswith("-")}
    if sub in _GIT_DIFF_FAMILY:
        return bool(flags & _GIT_NAME_ONLY)
    if not _git_format_safe(words):
        return False
    return sub != "show" or bool(flags & _GIT_NAME_ONLY)


def _raw_words(stage):
    """패턴을 볼 낱말 — 따옴표만 벗긴다. 판정용 낱말(`_command_words` · `_plain_words`)은 끝 중괄호를 떼고 백슬래시를
    `/` 로 바꿔 `{40}` · `\\bAKIA` 를 바꾼다. Words with quotes removed only; the verdict tokenizers alter braces and
    backslashes."""
    try:
        return shlex.split(stage, posix=True)
    except ValueError:
        return stage.split()


def _value_search(stage):
    """단계가 비밀값 꼴 패턴의 일치 글자를 내는 검색인가 — grep 계열 · rg · findstr · git grep · git log/diff 의 -G · -S ·
    --grep · PowerShell Select-String(sls). 개수 · 파일 · 커밋 목록만 내면 아니다.
    Does the stage print the matches of a secret-shaped pattern? Count, file-list and commit-id outputs do not."""
    head, _words = _command_words(stage)
    raw = _raw_words(stage)
    if head in ("select-string", "sls"):
        return (any(_value_shaped(w) for w in _pattern_candidates(raw))
                and not any(_PS_QUIET_ON.fullmatch(w) for w in raw))
    if head == "git":
        at = next((k for k, w in enumerate(raw) if _command_name(w.replace("\\", "/")) == "git"), None)
        sub, rest = _git_subcommand(raw[at + 1:] if at is not None else [])
        if sub in _GIT_LOG_FAMILY or sub in _GIT_DIFF_FAMILY:
            return any(_value_shaped(p) for p in _git_pickaxe_values(rest)) and not _git_lists_only(sub, rest)
    call = _search_call(stage)
    if call is None:
        return False
    name, args, _before = call
    if not any(_value_shaped(w) for w in _pattern_candidates(raw)):
        return False
    if name == "findstr":
        return not any(re.fullmatch(r"/[a-z]*m[a-z]*", w, re.IGNORECASE) for w in args)
    return not _count_only_words(name, args)


def _findstr_reads_dotenv(args):
    """findstr /s 는 «파일 패턴» 을 그 폴더 아래 전부에 적용한다 — 실제 .env 꼴 파일 이름이 패턴에 맞으면 읽기.
    Windows 의 `*` 는 점 파일도 집는다. /m(파일 이름만)은 통과. 스위치를 붙여 써도(`/si`) 재귀다.
    findstr /s applies its file patterns recursively; /m (file names only) passes."""
    switches = [w for w in args if re.fullmatch(r"/[a-z]+(?::.*)?", w, re.IGNORECASE)]
    if not any(re.fullmatch(r"/[a-z]*s[a-z]*", w, re.IGNORECASE) for w in switches):
        return False
    if any(re.fullmatch(r"/[a-z]*m[a-z]*", w, re.IGNORECASE) for w in switches):
        return False
    pattern_given = any(w.lower().startswith(("/c:", "/g:")) for w in switches)
    rest = [w for w in args if w not in switches]
    for pat in (rest if pattern_given else rest[1:]) or ["*"]:
        folder, _, glob = pat.rpartition("/")
        files = _dotenv_files(folder or ".")
        if files is None or any(fnmatch.fnmatchcase(parts[-1].lower(), glob.lower()) for parts in files):
            return True
    return False


def _reads_any(_parts):
    """거르개 없이 다 읽는다(.gitignore 를 끈 git grep) / reads everything (git grep with .gitignore off)."""
    return True


def _recursive_search_reads_dotenv(stage):
    """재귀 검색이 실제로 읽을 .env 꼴 파일이 검색 대상 아래에 있는가(작업 폴더 후보 전부에서).
    출력 리디렉션(`2>/dev/null` · `2>&1` · `> 파일`)은 검색 대상이 아니라 먼저 걷는다 — 남기면 «없는 대상» 으로
    읽혀 막는다(원장 #1917 P1-5).
    Would a recursive search read a .env-like file under its targets (across every cwd candidate)?"""
    call = _search_call(_OUTPUT_REDIRECT.sub(" ", stage))
    if call is None:
        return False
    name, args, before = call
    if name == "findstr":
        return _findstr_reads_dotenv(args)
    ask_git = False  # rg 가 git 의 무시 규칙을 따르는가 — rg 갈래가 정한다 / does rg follow git's ignore rules here?
    if name == "git-grep":
        # git grep 은 기본으로 추적 파일만 본다. --no-index(--exclude-standard 없이)와 --no-exclude-standard 는
        # .gitignore 를 무시한다(git 문서). git grep searches tracked files unless .gitignore is switched off.
        lows = [w.lower() for w in args]
        if not ("--no-exclude-standard" in lows or ("--no-index" in lows and "--exclude-standard" not in lows)):
            return False
        reads = _reads_any
    elif name == "rg":
        u_count = (sum(w.count("u") for w in args if re.match(r"-[A-Za-z.]", w))
                   + sum(w == "--unrestricted" for w in args))
        no_ignore = u_count >= 1 or any(w.startswith("--no-ignore") for w in args)
        hidden = u_count >= 2 or "--hidden" in args or any(re.match(r"-[A-Za-z]*\.", w) for w in args)
        reads = functools.partial(_rg_reads, globs=_rg_globs(args), no_ignore=no_ignore, hidden=hidden)
        ask_git = not no_ignore
    else:
        if not _grep_is_recursive(name, args):
            return False
        reads = functools.partial(_grep_reads, filters=_grep_filters(args))
    if _count_only_words(name, args):
        return False
    # 앞 낱말이 작업 폴더를 바꾸면(`env -C 폴더` · `--chdir`) 그 폴더를 모른다 — 막는 쪽.
    # A prefix that changes directory (env -C / --chdir) leaves the cwd unknown: fail closed.
    if any(w == "-C" or w.startswith("--chdir") for w in before):
        return True
    for target in _search_targets(args, _RG_VALUE_OPTIONS if name == "rg" else None) or ["."]:
        files = _dotenv_files(target)
        if files is None:
            return True
        hits = [parts for parts in files if reads(parts)]
        # rg 는 git 이 무시하는 파일을 건너뛴다 — 가정하지 않고 git 에 물어, 무시되는 것만 뺀다(무시 해제면 묻지 않는다).
        # rg skips what git ignores: ask git and drop only the ignored hits (not needed with --no-ignore).
        if hits and ask_git:
            ignored = _git_ignored_parts(target, hits)
            hits = [parts for parts in hits if reads(parts, ignored=ignored)]
        if hits:
            return True
    return False


_PS_LISTERS = frozenset({"get-childitem", "gci", "ls", "dir"})
_PS_READERS = frozenset({"select-string", "sls", "get-content", "gc", "cat", "type"})
# 나열한 파일 객체를 받아도 내용을 읽지 않는 단계 — 속성만 고르거나 세거나 줄 세운다. 읽기 cmdlet 을 열거하면
# 스크립트 블록 안의 .NET 읽기를 놓친다(14차) — 그래서 안전한 단계를 열거하고 나머지를 읽기로 본다.
# Stages that take file objects without reading content; everything else after a listing counts as a read.
_PS_PROPERTY_STAGES = frozenset({"select-object", "select", "measure-object", "measure", "sort-object", "sort",
                                 "format-table", "ft", "format-list", "fl", "format-wide", "fw", "where-object",
                                 "where", "?", "group-object", "group", "out-null", "out-host", "out-string"})
_PS_DOTNET_READ = re.compile(r"\[(?:system\.)?io\.file\]|readall|opentext|openread|streamreader", re.IGNORECASE)


def _ps_stage_reads_nothing(stage):
    """나열 뒤 단계가 파일 내용을 읽지 않는가 — 속성 단계이고 안에 읽기 명령 · .NET 읽기가 없을 때만.
    Does a stage after a listing leave file contents alone?"""
    head, _words = _command_words(stage)
    if head not in _PS_PROPERTY_STAGES or _PS_DOTNET_READ.search(stage):
        return False
    return not any(tok.strip("{}()$;") in _PS_READERS for tok in stage.lower().split())


def _ps_listing_params(words):
    """Get-ChildItem 매개변수 → (대상, 포함 글롭, 제외 글롭, 재귀인가). 매개변수 이름은 앞부분만 써도 된다(`-Rec`).
    -Depth 도 재귀로 본다(막는 쪽). Get-ChildItem parameters; unique name prefixes count, -Depth recurses."""
    targets, incl, excl, take, recurse = [], [], [], None, False
    for w in words:
        low = w.lower()
        if take == "target":
            targets.extend(p for p in w.split(",") if p)
        elif take in ("incl", "excl"):
            (incl if take == "incl" else excl).extend(g for g in low.split(",") if g)
        if take:
            take = None
        elif low in ("-path", "-literalpath"):
            take = "target"
        elif low in ("-filter", "-include"):
            take = "incl"
        elif low == "-exclude":
            take = "excl"
        elif low == "-r" or (len(low) >= 3 and "-recurse".startswith(low)):
            recurse = True
        elif len(low) >= 3 and "-depth".startswith(low):
            recurse, take = True, "skip"
        elif low == "-attributes":
            take = "skip"
        elif not w.startswith("-"):
            targets.append(w)
    return targets, incl, excl, recurse


def _listing_pipeline_reads_dotenv(stages):
    """PowerShell `Get-ChildItem [-Recurse] [경로] | …` — 나열한 파일 객체를 뒤 단계가 읽는가. 뒤 단계가 모두 속성
    단계가 아니면 읽기다(`% { [IO.File]::ReadAllText($_) }` 도). 재귀가 아니어도 나열한 폴더 바로 아래의 .env 는
    읽힌다(`Get-ChildItem | Select-String KEY`, 14차 반영 중 실측). Bash 의 ls 는 이름 글자만 내보내 대상 아님.
    In PowerShell, listed file objects count as read unless every later stage is property-only; a
    non-recursive listing still exposes the .env right under the folder. Bash ls emits names only."""
    if _CONTEXT["shell"] != "powershell":
        return False
    for i, stage in enumerate(stages[:-1]):
        head, words = _command_words(stage.replace("\\", "/"))
        if head not in _PS_LISTERS or all(_ps_stage_reads_nothing(s) for s in stages[i + 1:]):
            continue
        targets, incl, excl, recurse = _ps_listing_params(words)
        for target in targets or ["."]:
            files = _dotenv_files(target, recursive=recurse)
            if files is None:
                return True
            for parts in files:
                low = parts[-1].lower()
                if (not incl or any(fnmatch.fnmatchcase(low, g) for g in incl)) \
                        and not any(fnmatch.fnmatchcase(low, g) for g in excl):
                    return True
    return False


# ── find 가 찾은 파일을 읽게 넘기는가 (회고 원장 R-3) ──────────────────────────────────────
# 경로 판정은 낱말을 Bash 점 규칙 · 그 폴더로 대 본다. find 의 이름 패턴은 그와 달리 `*` 가 점 파일도 집고 find 는 아래
# 폴더까지 내려가므로 따로 본다 — find 가 찾은 파일을 실행 술어로 넘기거나 이름만 다루는 명령이 아닌 뒤 단계로 넘길 때,
# 시작 경로 아래의 실제 .env 꼴 파일에 find 의 패턴을 find 처럼 대 본다. 이름만 내보내는 find 는 대상이 아니다(ls 처럼
# 이름 글자뿐).
# find's `*` matches dot-files and find descends; when find hands its matches to a command (-exec …) or to a
# later stage that is not name-only, match its patterns the way find does against the real .env-like files.
_FIND_PATTERN_PRIMARIES = frozenset({"-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename"})
# 정규식 시험은 전체 경로에 대 본다(파이썬 re 로 — emacs 와 뜻이 갈리는 글자가 있으면 막는 쪽).
# 링크 대상 시험은 대 보지 않는다 — 있으면 전부 고른다고 본다(막는 쪽).
# Regex tests are matched against the whole path; link-target tests are not modelled (select everything).
_FIND_REGEX_PRIMARIES = frozenset({"-regex", "-iregex"})
_FIND_UNMODELLED_TESTS = frozenset({"-lname", "-ilname"})
_FIND_RUN_PRIMARIES = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
# 받은 이름을 글자로만 다루는 뒤 단계 — 닫힌 허용 목록이다. 목록 밖(xargs · 반복문 · 처음 보는 명령)은 읽기로 본다.
# Later stages that treat the names as text only; a closed allowlist — anything else counts as a read.
_NAME_ONLY_CONSUMERS = frozenset({"head", "tail", "wc", "sort", "uniq", "grep", "egrep", "fgrep", "cut", "tr",
                                  "cat"})
_FIND_GLOBAL_OPTIONS = frozenset({"-h", "-l", "-p"})


def _find_call(stage, peel=False):
    """명령 자리의 find → (시작 경로들, [(시험, 패턴)], 전부 고른다고 볼 것인가, 실행 술어가 있나) — find 가 아니면 None.
    peel 이면 앞의 셸 키워드 · eval · 실행 감싸개를 걷고 본다(`_listing_command` — Bash 의 더한 판정만 쓴다).
    낱말은 셸 규칙으로 나눈다 — `\\(` · `\\;` 를 경로 구분자로 바꾸면 시작 경로를 잘못 읽는다(Grok 반례 검토 중 실측).
    부정 · 링크 대상 시험이 있으면 전부 고른다고 본다(막는 쪽).
    find at the command position as (start paths, [(test, pattern)], select-all?, runs a command?); words are
    split with shell rules — turning `\\(` into a path separator misread the start paths."""
    if peel:
        found = _listing_command(stage, _FIND_HEADS)
        if found is None:
            return None
        head, words = found
    else:
        head, words = _command_words(stage)
        if head != "find":
            return None
    i = 0
    while i < len(words) and (words[i].lower() in _FIND_GLOBAL_OPTIONS or re.fullmatch(r"-O\d*", words[i])):
        i += 1
    starts = []
    while i < len(words) and not words[i].startswith(("-", "!", ",")):
        starts.append(words[i])
        i += 1
    tests, select_all, runs = [], False, False
    expression = words[i:]
    for k, word in enumerate(expression):
        if word in _FIND_PATTERN_PRIMARIES | _FIND_REGEX_PRIMARIES and k + 1 < len(expression):
            tests.append((word, expression[k + 1]))
        select_all = select_all or word in ("!", "-not") or word in _FIND_UNMODELLED_TESTS
        runs = runs or word in _FIND_RUN_PRIMARIES
    return starts or ["."], tests, select_all, runs


def _find_regex_selects(pattern, path, ignore_case):
    """find 정규식(기본 emacs 문법)이 경로를 고르는가. emacs 와 파이썬의 뜻이 갈리는 꼴이면 막는 쪽이다 — `|` · 괄호 ·
    중괄호, POSIX 클래스(`[:`), 글자 그대로를 뜻하는 이스케이프(`\\.` · `\\*` …) 밖의 백슬래시 구문(emacs `\\'` 는 끝 고정
    인데 파이썬에선 따옴표 글자다 — Grok claim-review bdd00182).
    Does a find regex select the path? Constructs whose meaning differs between emacs and Python fail closed:
    `|`, parentheses, braces, POSIX classes, and any backslash escape other than a literal-punctuation one."""
    if any(ch in pattern for ch in "|(){}") or "[:" in pattern or re.search(r"\\(?![.*+?\[\]^$\\/-])", pattern):
        return True
    # emacs 의 `^` · `$` 는 맨 앞 · 맨 끝에서만 고정이고 가운데선 글자다 — 파이썬은 늘 고정(Grok claim-review af786686).
    # In emacs `^`/`$` anchor only at the very start/end and are literal elsewhere; Python always anchors.
    if "^" in pattern[1:] or "$" in pattern[:-1]:
        return True
    try:
        return re.fullmatch(pattern, path, re.IGNORECASE if ignore_case else 0) is not None
    except re.error:
        return True


def _find_may_select(files, start, tests, select_all):
    """find 의 시험(점 파일 포함 · 경로 · 정규식은 시작 경로부터)이 .env 꼴 파일 하나라도 고르는가. 전부 고른다고 볼
    때나 시험이 없으면 고른다. Would find's tests select any of these .env-like files?"""
    if select_all or not tests:
        return bool(files)
    for parts in files:
        path = "/".join((start.rstrip("/"), *parts))
        for primary, pattern in tests:
            if primary in _FIND_REGEX_PRIMARIES:
                if _find_regex_selects(pattern, path, primary == "-iregex"):
                    return True
                continue
            target = parts[-1] if primary in ("-name", "-iname") else path
            if primary.startswith("-i"):
                target, pattern = target.lower(), pattern.lower()
            if fnmatch.fnmatchcase(target, pattern):
                return True
    return False


def _find_reads_dotenv(stages, peel=False):
    """find 가 찾은 파일을 실행 술어나 «이름만 다루지 않는» 뒤 단계로 넘기고, 그 find 가 .env 꼴 파일을 고를 수 있는가.
    peel 이면 키워드 · eval · 감싸개 뒤의 find 도 본다(`_find_call`).
    Does a find hand its matches to a command or a non-name-only later stage, and could it select a .env file?"""
    for i, stage in enumerate(stages):
        call = _find_call(stage, peel)
        if call is None:
            continue
        starts, tests, select_all, runs = call
        hands_over = runs or any(_command_words(s)[0] not in _NAME_ONLY_CONSUMERS for s in stages[i + 1:])
        if not hands_over:
            continue
        for start in starts:
            files = _dotenv_files(start)
            if files is None or _find_may_select(files, start, tests, select_all):
                return True
    return False


# ── ls 의 나열이 내용을 읽는 뒤 단계로 넘어간다 (원장 #1963 N06-b) ──────────────────────────────────────
# 받은 줄을 파일 이름 · 명령으로 여는 뒤 단계(`xargs cat` · `while read f` · 셸)가 있으면 ls 가 낸 이름을 읽는다. 글자로만 다루는
# 단계(`awk` · `sed` · `tail` …)는 ls 의 긴 목록을 다듬는 흔한 꼴이라 여는 단계로 보지 않는다(find 의 넓은 규칙은 그대로다).
# ls 는 -a · -A · -f 가 없으면 점 이름을 내지 않고(점 없는 prod.env 는 낸다), -R 이면 아래 폴더까지 낸다. 모르는 옵션은 둘 다
# 켠 것으로 본다(막는 쪽). An ls listing handed to a stage that opens its input lines as files or commands; unknown
# options count as -a and -R.
_NAME_OPENERS = frozenset({"xargs", "parallel", "while", "until", "sh", "bash", "zsh", "dash", "ksh", "source", ".",
                           "eval"})
_LS_READ = ("ls → 내용 읽기 — ls 가 낸 .env 까지 읽는다", _SAFE_SEARCH)
_FIND_READ = ("find → 내용 읽기 — find 가 고른 .env 까지 읽는다", _SAFE_SEARCH)
_FIND_HEADS = frozenset({"find"})


def _listing_command(stage, heads):
    """나열 명령(heads)의 (머리, 낱말) — 앞의 셸 키워드(`then find .` · `do find $d` · `! find .`) · 실행 감싸개는 운영 판정의
    벗기기(`_audit_stage_head`)로 걷는다(«정할 것» 21). 벗긴 낱말의 괄호는 `_command_words` 처럼 걷는다 — find 의 묶음 괄호가
    시작 경로가 되지 않게(Cursor #1996). eval 뒤의 나열은 셸 글자 재판정(`_shell_script_reads`)이 본다. 아니면 None.
    (head, words) of a listing command behind shell keywords and runners (the production peel); None otherwise."""
    head, words = _command_words(stage)
    if head not in heads:
        head, words = _audit_stage_head(stage)
        words = [w for w in (t.strip("(){}") for t in words) if w]
    return (head, words) if head in heads else None


def _bash_listing_read(segment):
    """Bash 의 더한 판정이 보는 나열 모형 — ls 나열 · 키워드 · eval · 감싸개 뒤의 find(N06-b · «정할 것» 21).
    The listing models of the Bash-only added judgement: ls listings and a peeled find."""
    stages = _split_stages(segment)
    if _ls_reads_dotenv(stages):
        return _LS_READ
    return _FIND_READ if _find_reads_dotenv(stages, peel=True) else None
_LS_HEADS = frozenset({"ls", "dir", "vdir"})
_LS_BOOLEAN_SHORTS = frozenset("1aAbBcCdfFgGhHiklLmnNopqQrRsStuUvxXZ")
_LS_VALUED_SHORTS = frozenset("ITw")
_LS_VALUED_LONGS = frozenset({"--block-size", "--format", "--hide", "--ignore", "--indicator-style",
                              "--quoting-style", "--sort", "--tabsize", "--time", "--time-style", "--width"})
_LS_FLAG_LONGS = frozenset({"--author", "--escape", "--ignore-backups", "--dired", "--classify",
                            "--file-type", "--full-time", "--group-directories-first", "--no-group",
                            "--human-readable", "--si", "--dereference-command-line",
                            "--dereference-command-line-symlink-to-dir", "--hide-control-chars", "--inode",
                            "--kibibytes", "--dereference", "--numeric-uid-gid", "--literal", "--show-control-chars",
                            "--quote-name", "--reverse", "--size", "--context", "--zero", "--help", "--version",
                            "--color", "--colour", "--hyperlink"})


def _ls_call(stage):
    """ls 의 (점 이름까지 내는가, 재귀인가, 폴더 자신만 내는가, 대상들) 또는 None — 모르는 옵션은 점 이름 · 재귀로 본다.
    (dot names, recursive, the folder itself only, targets) of an ls stage; unknown options mean dots and recursion."""
    found = _listing_command(stage, _LS_HEADS)
    if found is None:
        return None
    _head, words = found
    dots = recursive = only_self = False
    targets, take, options_done = [], False, False
    for w in words:
        if take:
            take = False
        elif options_done or w == "-" or not w.startswith("-"):
            targets.append(w)
        elif w == "--":
            options_done = True
        elif w.startswith("--"):
            # 값 · 무관한 긴 옵션 밖은 --all · --recursive 와 그 앞부분(`--alm`)까지 모두 «모름» = -a -R(막는 쪽)
            # Longs other than valued or listing-neutral ones (--all, --recursive and their prefixes too) mean -a -R.
            name = w.split("=", 1)[0]
            if name == "--directory":
                only_self = True  # `-d` 와 같다(Cursor #1995) / same as -d
            elif name in _LS_VALUED_LONGS:
                take = "=" not in w
            elif name not in _LS_FLAG_LONGS:
                dots = recursive = True
        else:
            for k, ch in enumerate(w[1:], 1):
                if ch in _LS_VALUED_SHORTS:
                    take = k == len(w) - 1
                    break
                unknown = ch not in _LS_BOOLEAN_SHORTS
                dots = dots or unknown or ch in "aAf"
                recursive = recursive or unknown or ch == "R"
                only_self = only_self or ch == "d"
    return dots, recursive, only_self, targets or ["."]


def _opens_names(stage):
    """받은 줄을 파일 이름 · 명령으로 여는 단계인가 — 명령 자리 머리와 실행 감싸개(`env` · `nice` · `timeout` …)를 벗긴 머리 중
    하나가 `_NAME_OPENERS` 다. Does the stage open its input lines, its head or a head behind a runner being an opener?"""
    if _command_words(stage)[0] in _NAME_OPENERS:
        return True
    heads = []
    _audit_peel(stage, heads)
    return any(head in _NAME_OPENERS for head in heads)


def _ls_reads_dotenv(stages):
    """ls 가 낸 이름을 이름만 다루지 않는 뒤 단계로 넘기고, 그 나열이 .env 꼴 파일을 낼 수 있는가.
    Does an ls hand its names to a non-names-only later stage, and could the listing name a .env-like file?"""
    for i, stage in enumerate(stages):
        call = _ls_call(_OUTPUT_REDIRECT.sub(" ", stage))
        if call is None or not any(_opens_names(s) for s in stages[i + 1:]):
            continue
        dots, recursive, only_self, targets = call
        if only_self:
            continue  # -d 는 대상 이름만 낸다 — .env 꼴 대상 이름은 경로 판정이 본다 / -d names the targets only
        for target in targets:
            files = _dotenv_files(target, recursive)
            if files is None or any(dots or not any(part.startswith(".") for part in f) for f in files):
                return True
    return False


# ── credential **값**을 stdout 으로 쏟는 명령: (판정 함수, 사유, 중화 수단, 안내) ──────
# Commands that dump credential values: (matcher, reason, neutralizers, hint).
# 🔴 `.env\b(?!\.)` 부정 lookahead — 커밋된 템플릿 `.env.example` 은 값이 없고
#    CLAUDE.md 핵심 명령(`cp .env.example .env`)에 등장하므로 차단 대상이 아니다.
#    Negative lookahead so the committed, value-free .env.example template stays usable.
_BLOCKED = (
    # `railway variable` 의 별칭은 variables · vars · var (`railway --help`).
    (re.compile(_RW + r"\s+(?:variables?|vars?)\b", re.IGNORECASE).search,
     "railway variable(s) — 서비스 변수 값 덤프", (_NAMES, _WRITE), _SAFE_IDIOM),
    # `environment` = `env`, `config` = `show` = `info` (CLI 도움말). 출력에 서비스·공유 변수 값이
    # 평문으로 실린다. `--json` 없는 꼴도 막는다 — 판이 바뀌면 조용히 값이 나온다.
    # Aliases from the CLI help; the plain form is blocked too so a CLI change cannot leak silently.
    (re.compile(_RW + r"\s+(?:environment|env)\b[^|&;]*?\s(?:config|show|info)\b", re.IGNORECASE).search,
     "railway environment config — 서비스 변수 값까지 평문 출력", (), _SAFE_CONFIG),
    (_runs_printenv,
     "printenv — 프로세스 env 값 덤프", (_NAMES,), _SAFE_IDIOM),
    # 운영 컨테이너(ssh)나 Railway 변수를 주입한 로컬 실행(run = local)의 **안쪽 명령**이 환경 전체를
    # 찍는 꼴 — 안쪽 명령을 토큰으로 떼어 아래 셸 나열 판정에 넘긴다(`--env production` 인자는 대상 아님).
    # The inner command of ssh/run/local, judged by the same whole-environment listing check.
    (_railway_inner_lists_environment,
     "railway ssh/run env — 운영·주입 env 값 덤프", (_NAMES,), _SAFE_IDIOM),
    # 프로세스 환경 파일(NUL 구분 KEY=VALUE) — `cut` 으로 중화되지 않는다.
    # The process environment file (NUL-separated); a cut does not neutralize it.
    (re.compile(r"/proc/[^\s/]+/environ\b").search,
     "/proc/*/environ — 프로세스 env 값 덤프", (), _SAFE_IDIOM),
    (_reads_dotenv,
     ".env 읽기 — 시크릿 파일 직접 열람", (_NAMES,), _SAFE_DOTENV),
    (_recursive_search_reads_dotenv,
     "재귀 검색 — .gitignore 를 무시해 .env 까지 읽는다", (), _SAFE_SEARCH),
    # 값을 내는 검색 — 다음 단계가 개수만 내면(wc · grep -c · Measure-Object) 값이 나오지 않는다(원장 #1963 N04 P2-42)
    # a value-producing search; a next stage printing counts only prints no value
    (_value_search,
     "값을 내는 검색 — 비밀값 꼴 패턴의 일치 글자를 낸다", (_COUNT,), _SAFE_VALUE_SEARCH),
    # PowerShell 의 printenv — env: 드라이브 경로는 **정확히 변수 이름 하나 + 구분자** 일 때만 통과한다.
    # 그 밖은 전부 덤프로 본다: 빈 경로 · 구분자 · 와일드카드 · 따옴표로 쪼갠 와일드카드(`env:A'*'`) ·
    # 변수 전개(`env:$p`). 덤프 꼴을 열거하는 판정은 세 번 뚫렸다(보안 리뷰 지적 3회).
    # `$env:NAME` · `${env:NAME}` 은 변수 문법이라 대상 아님. YAML 의 `env:` 키를 찾는 grep 도 막히는데,
    # 그때는 콜론을 빼고 찾는다(안내에 적는다).
    # PowerShell's printenv: an env: path passes only as exactly one literal variable name plus a
    # delimiter; everything else (empty, separator, wildcard, split quotes, expansion) is a dump.
    (re.compile(r"(?<![\w$])env:(?![A-Za-z_][A-Za-z0-9_]*(?:[\s;|),}]|$))", re.IGNORECASE).search,
     "env: 드라이브 나열 — 프로세스 env 값 덤프", (), _SAFE_ENV),
    # 공급자 경로(`Environment::` · `Microsoft.PowerShell.Core\Environment::`)와 .NET 전체 조회.
    # Provider-qualified paths and the .NET full read.
    (re.compile(r"\bEnvironment::", re.IGNORECASE).search,
     "Environment:: 공급자 경로 — 프로세스 env 값 덤프", (), _SAFE_ENV),
    (re.compile(r"\[(?:System\.)?Environment\]::GetEnvironmentVariables\b", re.IGNORECASE).search,
     "GetEnvironmentVariables — 프로세스 env 값 덤프", (), _SAFE_ENV),
    # Bash 의 env 전체 출력(env · set · export -p · declare -x) — 명령 자리를 토큰으로 본다
    # (`env FOO=1 cmd` · `/usr/bin/env python x.py` · `set -e` · `export X=1` 은 대상 아님). 출력이 KEY=VALUE
    # 줄이라 바로 다음 단계의 `cut -d= -f1` 이 중화한다.
    # Whole-env listings in Bash, read at the command position; a following exact cut neutralizes.
    (_lists_environment,
     "env/set/export -p — 셸 env 값 덤프", (_NAMES, _SAFE_NAMES), _SAFE_IDIOM),
    # cmd 의 `set NAME` 은 그 이름으로 **시작하는** 변수를 전부 나열한다 — 대입(`set A=1`)만 대상 아님(보안 리뷰 지적).
    # cmd's `set NAME` lists every variable starting with NAME; only an assignment is not a dump.
    (re.compile(r"\bcmd(?:\.exe)?\s+/[ck]\s+[\"']?set\b(?!\s*[\"']?\w+=)", re.IGNORECASE).search,
     "cmd /c set — 프로세스 env 값 덤프", (_NAMES,), _SAFE_IDIOM),
)


# ── 세그먼트 분해 경계 (2026-07-26 5+1 회고 P0 — 복합 명령 fail-open 봉인) ──
# 🔴 `;`·`&&`·`||`·`&`·줄바꿈으로 이어진 명령은 서로를 중화하지 못한다 — 안전한 쪽이 위험한 쪽을
# 가려주면 안 된다. 파이프라인(단일 `|`)은 하류 필터가 상류 덤프를 실제로 중화할 수 있으므로 한
# 세그먼트로 두고, 그 안에서 **단계별로** 판정한다(이름만 자르는 cut 은 덤프 바로 다음 단계여야 한다).
# 🔴 `;`/`&&`/`||`/`&` chain independent commands that cannot neutralize one another. A pipeline stays one
# segment and is judged stage by stage — the names-only cut must be the very next stage.
# 🔴 구분자는 **따옴표 밖**에서만 나눈다 — `grep -rniE "A|B" src/` 의 정규식 교대를 단계로 쪼개면, 잘린 앞 조각이
#    검색 대상을 잃고 «현재 폴더» 로 읽혀 오판한다(R-4 시험에서 실측). 따옴표가 닫히지 않으면 나누지 않는다
#    (나뉘지 않은 쪽은 중화를 받기 어려워 막는 쪽이다).
# Split only on separators outside quotes; an unclosed quote stops splitting (the fail-closed side).
_SEGMENT_SEPARATORS = ("&&", "||", ";", "\n", "&")
# 이스케이프(Bash `\` · PowerShell 백틱)나 닫히지 않은 따옴표가 있으면 따옴표 인식 분할을 믿지 않고 예전의 무조건
# 분할로 돌아간다 — `echo \"; env` 의 `\"` 를 따옴표로 읽으면 `; env` 가 앞 세그먼트에 묶인다(보안 리뷰 HIGH).
# With escapes or an unclosed quote, fall back to the unconditional split (an escaped quote must not glue segments).
# 구분자 목록에서 만든다 — 정규식 글자에 `|` 교대를 직접 쓰면 증거집합 가드가 조각(`[` 등)을 증거로 센다.
# Built from the separator list; a literal `|` alternation would feed fragments to the witness guard.
_NAIVE_SEGMENT_SPLIT = re.compile("|".join(re.escape(s) for s in _SEGMENT_SEPARATORS))


def _quotes_trustworthy(text):
    """백틱 · 주석이 없고, 백슬래시가 따옴표 글자 바로 앞에 오지 않으며, 따옴표가 모두 닫혔는가 — 주석 속
    홑따옴표(`# it's`)를 따옴표로 읽으면 뒤 명령이 묶인다(보안 리뷰 HIGH).

    백슬래시는 따옴표 글자 앞에서만 따옴표 구조를 바꾼다(`\\"` · `\\'` — 셸은 글자로 읽는데 이 분할은 따옴표로 읽어,
    `echo \\"; env` 의 `; env` 를 앞에 묶는다). `\\|` · `\\.` · `\\*` 같은 정규식 이스케이프는 구조를 바꾸지 않는다 —
    그것까지 믿지 않으면 큰따옴표 안 교대(`"a\\|b"`)를 단계로 쪼개 «대상 없는 재귀 검색» 으로 오판한다(원장 #1917 P1-5).
    PowerShell 의 백슬래시는 이스케이프가 아니라(백틱이 이스케이프다) 그 셸에서는 `\\"` 를 따지지 않는다 — `"docs\\"`
    는 거기서 닫힌 문자열이다(교차 검토 4차).
    No backtick or comment, no backslash right before a quote character (Bash only), and every quote closed?

    허락 목록이 문법을 확인하고 주석을 지운 명령을 다시 판정할 때(`certified`)만 `#` · 백틱을 따지지 않는다 — 그 문법에서는
    남은 `#` 이 낱말 중간 · 따옴표 안의 글자이고 백틱은 홑따옴표 안에만 있다(`credential_honest_shapes.py::def _lex`).
    Only when re-judging a command the allowlist checked (comment removed) are `#` and backticks ignored."""
    hash_or_backtick = not _CONTEXT["certified"] and ("`" in text or "#" in text)
    if hash_or_backtick or (_CONTEXT["shell"] != "powershell" and re.search(r"\\['\"]", text)):
        return False
    quote = None
    for ch in text:
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
    return quote is None


def _split_segments(command):
    """세그먼트 분할 — 줄바꿈은 늘 나누고, 줄 안은 따옴표를 믿을 수 있을 때만 따옴표 밖에서.
    Always split on newlines; within a line, quote-aware only when quotes can be trusted."""
    parts = []
    for line in command.split("\n"):
        parts.extend(_split_unquoted(line, _SEGMENT_SEPARATORS) if _quotes_trustworthy(line)
                     else _NAIVE_SEGMENT_SPLIT.split(line))
    return parts


def _split_stages(segment):
    """단계 분할 — 따옴표를 믿을 수 있을 때만 따옴표 밖에서 / Split pipeline stages (quote-aware only when safe)."""
    if _quotes_trustworthy(segment):
        return _split_unquoted(segment, ("|",))
    return segment.split("|")


def _split_unquoted(text, separators):
    """따옴표 밖의 구분자로만 나눈다(긴 구분자 먼저) / Split on separators outside quotes (longest first)."""
    parts, buf, quote, i = [], [], None, 0
    while i < len(text):
        ch = text[i]
        if quote or ch in "'\"":
            quote = None if ch == quote else (quote or ch)
            buf.append(ch)
            i += 1
            continue
        sep = next((s for s in separators if text.startswith(s, i)), None)
        if sep:
            parts.append("".join(buf))
            buf = []
            i += len(sep)
        else:
            buf.append(ch)
            i += 1
    parts.append("".join(buf))
    return parts


# 🔴 리디렉션(`>&2` · `> 파일` · `<`)과 괄호(명령·프로세스 치환 `$(` · `<(` · `>(` · 서브셸 · extglob `@(a|b)`)가 든
#    단계는 중화하지 않는다 — 출력이 cut 을 비켜 가거나 쓰기 명령 안에서 읽기가 돌고, extglob 안의 `|` 는 파이프가
#    아니다(보안 리뷰 · AntiGravity 교차 검토).
# A stage with redirection or any parenthesis (substitution, subshell, extglob) is never neutralized: output can
# bypass the cut, a read can run inside a write, and a `|` inside `@(a|b)` is no pipe.
_UNREADABLE_STAGE = re.compile(r"[<>()]")


def _neutralized(stages, i, neutralizers):
    """i 번째 단계의 덤프가 중화됐는가 / Is the dump at stage i neutralized?"""
    stage = stages[i]
    if _UNREADABLE_STAGE.search(stage):
        return False
    # 이 단계와 다음 단계를 가른 `|` 가 이스케이프(`\|`)였으면 파이프가 아니다 — 셸은 `printenv \| grep -c KEY` 를
    # `printenv '|' grep -c KEY` 로 돌려 KEY 의 값을 찍는다(커밋 보안 검토). 다음 단계로는 무엇도 중화하지 않는다.
    # An escaped `\|` is not a pipe: the shell runs `printenv '|' grep -c KEY` and prints KEY's value.
    if (len(stage) - len(stage.rstrip("\\"))) % 2 == 1:
        return False
    # `${X:-|}` · `$'…'` 안의 `|` 도 셸에겐 파이프가 아니다 — 확장 · ANSI 문자열이 든 덤프 단계는 중화하지 않는다(커밋 보안 검토).
    # A `|` inside `${…}` or `$'…'` is not a pipe either: never neutralize a dump stage holding one.
    if "${" in stage or "$'" in stage:
        return False
    is_variable = _WRITE in neutralizers  # railway variable 항목만 쓰기 중화를 가진다
    call = _railway_variable_call(stage) if is_variable else None
    # 한 단계에 railway variable 호출이 둘 이상이면 쓰기로 덮지 않는다 / never excuse two calls in one stage
    single = len(re.findall(_RW + r"\s+(?:variables?|vars?)\b", stage, re.IGNORECASE)) == 1
    as_main = _railway_variable_call(stage, main_reading=True) if is_variable else None
    if is_variable and single and call is not None and call[0] and as_main is not None and as_main[0]:
        # 쓰기는 운영 판정이 막는다 — main 의 읽기(Bash 이스케이프)로도 쓰기일 때만 덤프 판정을 비킨다. PowerShell 의 전체 경로
        # `railway.cmd` 는 백슬래시를 글자로 읽으면 쓰기지만 main 의 운영 판정은 railway 로 못 알아봐, 비키면 변수 쓰기가
        # 통과했다(검증 검토). 비키지 않으면 아래 개수만 · 이름만 중화로 내려간다(main 처럼 — 넷째 워크플로 패스).
        # A write is excused only when main's reading sees the same write; otherwise fall through as main did.
        return True
    if _COUNT in neutralizers:
        # 값을 내는 검색은 개수만 내는 다음 단계로만 — 이름만 자르기(cut · grep -o)는 값 조각을 남긴다
        # a value-producing search is neutralized by a count-only next stage only
        nxt = stages[i + 1] if i + 1 < len(stages) else ""
        return bool(_COUNT_ONLY_GREP_STAGE.fullmatch(nxt) or _WC_COUNT_ONLY.fullmatch(nxt)
                    or _MEASURE_COUNT.fullmatch(nxt))
    if _NAMES not in neutralizers or i + 1 >= len(stages):
        return False
    nxt = stages[i + 1]
    # 바로 다음 단계가 개수만(grep -c · -q · -l · wc) 내면 값이 나오지 않는다(원장 #1917 P1-5 — `env | grep -c X` 오탐).
    # A very next stage that prints only counts prints no value.
    if _COUNT_ONLY_GREP_STAGE.fullmatch(nxt) or _WC_COUNT_ONLY.fullmatch(nxt):
        return True
    # 무해 이름만 고르는 grep(`env | grep -i '^PYTHON'`) — 셸 env 나열만, 그 이름들의 값만 나온다(사용자 결정 11-28)
    # A grep selecting only harmless names, for the shell env listing only.
    if _SAFE_NAMES in neutralizers and _harmless_names_grep(nxt):
        return True
    # 🔴 이름만 자르는 단계(cut 관용구 · `grep -o '^[A-Z_]*='`)는 덤프 **바로 다음** 이고 덤프가 KEY=VALUE 줄을 낼 때만 —
    #    사이 단계(`tee /dev/stderr` 등)는 값을 복제하고, `printenv 이름` 은 값만 내서 «`=` 앞» 이 곧 값이다(AntiGravity
    #    교차 검토 — cut 은 main 때부터 샜다). railway variable 은 KEY=VALUE(--kv · -k, --json 없음) 출력일 때만 — 토큰으로 본다.
    # A names-only stage must be the very next one and the dump must print KEY=VALUE lines (printenv NAME prints the
    # bare value). For railway variable it needs --kv/-k without --json, read as tokens.
    if not (_CUT_IDIOM.fullmatch(nxt) or _names_only_grep(nxt)) or _prints_bare_values(stage):
        return False
    if is_variable:
        if _CONTEXT["shell"] == "powershell" and call != as_main and not _ps_plain(stage):
            # 두 읽기가 갈리는데 PowerShell 변수 · 배열 · 굽은 따옴표가 있으면 셸이 인자를 바꾼다(`$s = '--set'` · `a,--set` ·
            # ‘--json’) — main 의 읽기로 판정한다(넷째 워크플로 패스). PowerShell syntax may rewrite the arguments.
            call = as_main
        return call is not None and bool({"--kv", "-k"} & call[1]) and "--json" not in call[1]
    return True


# PowerShell 이 인자를 바꾸는 글자 — 변수 · 스플랫 · 하위 식 · 배열 · 이스케이프 · 굽은 따옴표
# characters through which PowerShell rewrites arguments
_PS_ARG_SYNTAX = frozenset("$@,`\u2018\u2019\u201c\u201d")


def _ps_plain(stage):
    """단계에 PowerShell 이 인자를 바꾸는 글자가 없는가 — 패키지 이름 `@railway/cli` 의 `@` 는 세지 않는다(스플랫 `@이름` ·
    `@(…)` 만 인자를 넣는다). Does the stage hold no argument-rewriting PowerShell syntax (the package name aside)?"""
    return not any(ch in _PS_ARG_SYNTAX for ch in stage.replace("@railway/cli", ""))


def _prints_bare_values(stage):
    """덤프 단계가 KEY=VALUE 가 아니라 값만 내는가 — `printenv 이름…` 은 그 변수들의 값만 한 줄씩 낸다.
    Does the dump print bare values (printenv with names) instead of KEY=VALUE lines?"""
    words = _plain_words(stage)
    for k, word in enumerate(words):
        if _command_name(word) == "printenv":
            return any(not w.startswith("-") for w in words[k + 1:])
    return False


def _decide_segment(segment, marked=None):
    """단일 명령(파이프라인 포함)에 대한 판정 — 차단 사유와 안내를 내거나 None. `marked` 는 따옴표 안 글롭 글자에
    표지를 단 같은 세그먼트(R-5) — .env 경로 판정만 그것을 본다.
    Verdict for one command (pipeline included): (reason, hint) or None. `marked` is the same segment with
    quoted-glob sentinels; only the .env path check reads it."""
    stages = _split_stages(segment)
    path_stages = _split_stages(marked) if marked and marked != segment else stages
    if len(path_stages) != len(stages):
        path_stages = stages  # 나뉨이 어긋나면 표지를 쓰지 않는다 / never trust a misaligned split
    # 🔴 `#` 이 있으면 그 뒤가 주석일 수 있다 — `--kv # | cut -d= -f1` 의 cut 은 실행되지 않는다(Grok G1).
    #    단계 분해는 주석을 모르므로, `#` 이 든 세그먼트에서는 어떤 중화도 인정하지 않는다. 따옴표를 믿을 수 없을
    #    때(`\"` · 백틱)도 같다 — 분할이 따옴표 안의 `|` 로 나눠, `printenv K '\"|wc -l|'` 의 wc 는 printenv 의 인자일
    #    뿐이다(AntiGravity 교차 검토).
    # A `#` may start a comment («--kv # | cut» never runs the cut), and untrusted quotes split on quoted bars:
    # no neutralizer counts in either case.
    unneutralizable = "#" in segment or not _quotes_trustworthy(segment)
    # 나열 → 내용 읽기 파이프라인(`Get-ChildItem [-Recurse] | Select-String`) — 단계 하나로는 안 보인다.
    # A listing piped into a content reader is only visible across stages.
    if len(stages) > 1 and _listing_pipeline_reads_dotenv(stages):
        return "나열 → 내용 읽기 — .env 까지 읽는다", _SAFE_SEARCH
    # find 가 찾은 파일을 읽게 넘긴다 — find 의 `*` 는 점 파일도 집고 아래 폴더까지 내려간다(R-3).
    # find hands its matches to a reader; its `*` matches dot-files and it descends.
    if _find_reads_dotenv(stages):
        return _FIND_READ
    data_stages = _data_argument_stages(stages)
    for i, stage in enumerate(stages):
        for matcher, reason, neutralizers, hint in _BLOCKED:
            if matcher is _runs_printenv and i in data_stages:
                continue  # 글자 단계의 인자 속 `printenv` 는 실행이 아니다(`grep -n printenv 시험.py`) / data, not a run
            hit = matcher(path_stages[i] if matcher is _reads_dotenv else stage)
            # 🔴 .env 를 다루는 «안전한» 명령도 출력이 다음 단계로 넘어가면 읽기다(`ls .env | xargs cat` ·
            #    `Get-Item .env | Get-Content` — 보안 리뷰 지적). 안전은 파이프라인의 마지막 단계일 때만.
            # A "safe" .env command whose output flows to a next stage is a read; safe only as the last stage.
            if (not hit and matcher is _reads_dotenv and i + 1 < len(stages)
                    and _mentions_dotenv(_without_search_pattern(path_stages[i]))):
                hit = True
            if hit and (unneutralizable or not _neutralized(stages, i, neutralizers)):
                return reason, hint
    return None


# ── 글자로만 쓰이는 heredoc 본문은 명령이 아니다 (원장 #1940 M06 P2-30) ──────────────────────────────────────────────
# 운영 판정(`_prod_without_heredoc_data`)처럼 본문을 걷되 허용 목록으로만 — 명령의 나머지(본문 밖)의 모든 단계가 글자만 다루는
# 명령이고, 쓰는 파일이 글자 파일뿐일 때다. 하나라도 모르면 원문 그대로(본문 줄까지 명령으로) 판정한다.
# Drop a heredoc body only when every stage of the rest of the command is an allowlisted text-only command.
_HEREDOC_INERT_HEADS = frozenset({"cat", "tee", "echo", "printf", "cd", "ls", "head", "tail", "wc", "grep", "mkdir",
                                  "pwd", "true", "false", "sleep"})
# 본문을 메시지로 받는 git · gh 하위 명령 — `git commit -m "$(cat <<'EOF'` 의 바깥 명령도 이것이어야 한다
# git and gh subcommands that take the body as a message
_HEREDOC_GIT_MESSAGE = frozenset({"commit", "tag", "notes"})
_HEREDOC_GH_DATA = frozenset({"pr", "issue", "api", "release"})
_HEREDOC_GIT_INERT = _HEREDOC_GIT_MESSAGE | frozenset({"add", "push", "status", "log", "diff", "show", "rev-parse"})
# 이 git 단계들에서 받는 옵션 — 프로그램 · 파일을 받는 옵션(`--receive-pack` · `--exec` · `--output` · `-e`)은 목록 밖이다
# options accepted on those git stages; program- or file-taking options stay outside
_HEREDOC_GIT_OPTIONS = frozenset({"-q", "--quiet", "-A", "-a", "--all", "-u", "--set-upstream", "-F", "--file", "-m",
                                  "--message", "-s", "--signoff", "--no-verify", "--amend", "--no-edit", "--oneline",
                                  "--short", "--stat", "--name-only", "--name-status", "--cached", "--staged",
                                  "--porcelain", "-v", "--verbose", "--tags", "--dry-run", "-n"})
_HEREDOC_GIT_VALUE_OPTIONS = frozenset({"-F", "--file", "-m", "--message", "-C"})
# commit · tag · notes 가 편집기를 띄우지 않게 하는 옵션 / options that keep commit, tag and notes off the editor
_HEREDOC_GIT_MESSAGE_FLAGS = frozenset({"-F", "--file", "-m", "--message", "--no-edit"})
# gh 가 편집기 · 브라우저를 띄우는 옵션 — 편집기는 stdin(본문)을 받는다 / gh options that launch an editor or browser
_HEREDOC_GH_LAUNCHERS = frozenset({"-e", "--editor", "-w", "--web"})
_HEREDOC_GIT_FORMAT = re.compile(r"--(?:format|pretty)=[^\s]*|-\d+")
# `git commit -m "$(cat <<'EOF'` — 치환이 이 옵션의 값일 때만 메시지다 / the substitution is a message option's value
_HEREDOC_MESSAGE_OPTIONS = frozenset({"-m", "--message", "-b", "--body", "-t", "--title", "-n", "--notes"})
_HEREDOC_REDIRECT = re.compile(r"(?:\d+|&)?(?:>>?|>\|)(&?)")
# 셸 변수로 받는 대입 이름 — 환경 설정 변수(PATH · EDITOR · GIT_* …)는 관례상 대문자 여러 글자다
# assignment names taken as shell variables; configuration variables are conventionally multi-letter upper case
_HEREDOC_SHELL_VARIABLE = re.compile(r"[A-Z]|(?=[A-Za-z0-9_]*[a-z])[A-Za-z_][A-Za-z0-9_]*")


def _heredoc_text_file(target):
    """글자 파일인가 — 이름이 .md · .txt 로 끝난다(pytest 가 doctest 로 모으는 `test*.txt` 는 아니다). 폴더 자리의 변수
    (`"$S/msg.md"`)는 이름을 바꾸지 못해 받지만, 이름 자리의 펼침 · 글롭 · 이스케이프는 모른다.
    Is the target a plain text file? A variable folder cannot change the name; any expansion in the name is unknown."""
    if target == "/dev/null":
        return True
    if not target or any(ch in target for ch in "`*?[{~'\"\\"):
        return False
    name = target.rsplit("/", 1)[-1].lower()
    return ("$" not in name and name.endswith((".md", ".txt"))
            and not (name.startswith("test") and name.endswith(".txt")))


def _heredoc_write_targets(stage):
    """단계가 쓰는 파일들 — 코드 자리의 출력 재지정(`>` · `>>` · `>|` · `&>`)마다 그 뒤 낱말. `>&2` 같은 서술자 복제는 파일이
    아니다. 낱말을 못 읽으면 None. The files a stage writes through output redirections; None when unreadable."""
    mask = _audit_mask(stage)
    code = "".join(ch if state == "c" else " " for ch, state in zip(stage, mask))
    targets = []
    for match in _HEREDOC_REDIRECT.finditer(code):
        after = stage[match.end():]
        if match.group(1):
            if not re.match(r"[ \t]*(?:\d+|-)(?:[\s;&|)]|$)", after):
                return None  # `>&파일` 은 쓰기다 / `>&file` writes a file
            continue
        try:
            word = shlex.split(after, posix=True)[:1]
        except ValueError:
            return None
        if not word:
            return None
        targets.append(word[0])
    return targets


def _git_inert(rest):
    """git 단계가 글자만 다루는가 — 하위 명령이 목록 안이고, 옵션이 모두 받는 옵션이며(값을 받는 옵션의 값은 건너뛴다), 낱말에
    전송 도우미(`ext::`)가 없다. 앞 옵션은 `-C 폴더` · `-q` 만이다(`-c` 는 외부 diff · pager 를 바꾼다).
    Is this git stage text-only: a listed subcommand, accepted options only, no transport helper?"""
    k, sub = 0, None
    while k < len(rest) and sub is None:
        if rest[k] == "-C":
            k += 2
        elif rest[k] in ("-q", "--no-pager"):
            k += 1
        elif rest[k].startswith("-"):
            return None
        else:
            sub, k = rest[k], k + 1
    if sub not in _HEREDOC_GIT_INERT:
        return None
    has_message = False
    while k < len(rest):
        word = rest[k]
        if "::" in word:
            return None
        has_message = has_message or word in _HEREDOC_GIT_MESSAGE_FLAGS
        if word in _HEREDOC_GIT_VALUE_OPTIONS:
            k += 2
            continue
        if word.startswith("-") and word not in _HEREDOC_GIT_OPTIONS and not _HEREDOC_GIT_FORMAT.fullmatch(word):
            return None
        k += 1
    if sub in _HEREDOC_GIT_MESSAGE and not has_message:
        # 메시지 옵션이 없으면 git 이 편집기를 띄우고, 편집기는 stdin(본문)을 받는다(Cursor #1951)
        # without a message option git opens the editor, which inherits stdin (the body)
        return None
    return sub


def _heredoc_inert_stage(stage):
    """명령의 나머지 한 단계가 본문 · 쓴 파일을 돌리지 못하는가 — 접두어 · 대입 없이(`GIT_EXTERNAL_DIFF=sh git diff`) 글자만
    다루는 명령이고, 쓰는 곳은 글자 파일 · /dev/null · 파일 서술자뿐이다. 대입만 있는 단계는 셸 변수 이름일 때만이다.
    Can this stage not run the body or a written file? An inert head, no prefix, text-only writes."""
    try:
        raw = [word for word in (token.strip("(){}") for token in shlex.split(stage, posix=True)) if word]
    except ValueError:
        return False
    if not raw:
        return True  # 괄호 껍데기뿐 / only wrappers
    if all(_ASSIGNMENT.fullmatch(word) for word in raw):
        # 대입만 — 환경에 없는 셸 변수 이름이면 자식 명령에 가지 않는다(`S=…; cat > "$S/msg.md"`). 값 속 치환은 따로 본다.
        # Assignments only: a shell-variable name absent from the environment never reaches a child process.
        names = [word.split("=", 1)[0] for word in raw]
        return all(_HEREDOC_SHELL_VARIABLE.fullmatch(name) and name not in os.environ for name in names)
    head, rest = _command_words(stage)
    if not head or raw[0] != head:
        # 대입 · 실행 접두어가 앞에 있거나, 경로가 붙은 이름이다(`./cat` · `tools/git` 은 작업 폴더의 다른 실행 파일일 수 있다 —
        # Cursor #1951) / a prefix or assignment comes first, or the name carries a path (maybe another program)
        return False
    mask = _audit_mask(stage)
    if re.search(r"\(\s*\)", "".join(ch if state == "c" else " " for ch, state in zip(stage, mask))):
        # 함수 정의 — `cat() { sh; }; cat <<'A'` 는 글자 명령 이름으로 본문을 sh 에 넘긴다(bash 실측)
        # a function definition can shadow an inert name (measured: `cat() { sh; }` runs the body)
        return False
    if head == "git":
        known = _git_inert(rest) is not None
    elif head == "gh":
        known = (bool(rest) and rest[0] in _HEREDOC_GH_DATA
                 and not any(w.split("=", 1)[0] in _HEREDOC_GH_LAUNCHERS for w in rest))
    else:
        # `printf -v 이름` 은 대입이다(`printf -v PATH …` 는 내보낸 변수를 바꾼다) / printf -v assigns a variable
        known = head in _HEREDOC_INERT_HEADS and not (head == "printf" and any(w.startswith("-v") for w in rest))
    if not known:
        return False
    targets = _heredoc_write_targets(stage)
    if targets is None:
        return False
    if head == "tee":
        targets += [word for word in rest if not word.startswith(("-", "<", ">"))]
    return all(_heredoc_text_file(target) for target in targets)


def _heredoc_stages(text):
    """명령의 단계들 — 코드 자리의 구분자로만 나눈다(`2>&1` · 따옴표 안은 나누지 않는다).
    Every stage, split at code-position separators only."""
    mask = _audit_mask(text)
    for at, segment in _code_split(text, 0, mask, (*_segment_separators(), "\n")):
        for _, stage in _code_split(segment, at, mask, ("|&", "|")):
            yield stage


# 남은 명령에 허용하는 치환 — 메시지 관용구의 `$(cat <<'EOF')` 뿐이다 / the only substitution left: the message idiom
_HEREDOC_LONE_CAT = re.compile(r"\s*cat\s+<<-?\s*(['\"]?)[^\s'\"<>|&;()`]+\1\s*")


def _heredoc_line_closes(line, operator=None):
    """줄 하나가 제 안에서 닫히는가 — 따옴표 · 괄호가 줄 끝에서 모두 닫히고, 연산자(있으면)가 코드 자리다. 줄을 넘는 따옴표 ·
    치환(`echo "x` · `x=$(`) 안에서는 heredoc 을 확신할 수 없다.
    Does the line close on its own (quotes and parentheses), with the operator at a code position?"""
    mask = _audit_mask(line + "\n")
    depth = 0
    for ch, state in zip(line, mask):
        if state == "c" and ch in "()":
            depth += 1 if ch == "(" else -1
            if depth < 0:
                return False
    return mask[-1] == "c" and depth == 0 and (operator is None or mask[operator] == "c")


def _heredoc_message_substitution(line, inner):
    """`git commit -m "$(cat <<'EOF'` — 치환은 큰따옴표 안의 한 낱말이고 git commit/tag/notes · gh 의 메시지 옵션 값이다. 그 밖의
    자리(맨 인자 · 다른 옵션)라면 본문이 옵션 · 경로로 읽힐 수 있다(`git diff "$(…)"` 의 `--output=…`). 치환 안의 명령은 나머지
    검사가 본다. Is the substitution one double-quoted word that is a git/gh message option's value?"""
    outer = line[:inner - 2]
    if not outer.endswith('"'):
        return False
    head, rest = _command_words((_split_segments(outer[:-1]) or [""])[-1])
    if not rest or rest[-1] not in _HEREDOC_MESSAGE_OPTIONS:
        return False
    if head == "git":
        return _git_inert(rest) in _HEREDOC_GIT_MESSAGE
    return head == "gh" and rest[0] in _HEREDOC_GH_DATA


def _without_text_heredocs(command):
    """글자로만 쓰이는 heredoc 본문을 뺀 명령 — 걷을 수 없으면 원문 그대로다(막는 쪽).
    걷는 것은 Bash 에서, 구분자를 따옴표로 쌌고(본문에서 아무것도 펼쳐지지 않는다), 구분자 낱말이 거기서 끝나고, 닫는 줄이 있고,
    치환 안이면 메시지 옵션 값이고, 남은 줄마다 제 안에서 닫히며(따옴표 · 괄호 · 줄 잇기 `\\` — 연산자가 코드 자리), 명령의
    나머지에 관용구 밖 치환이 없고 단계가 모두 글자만 다룰 때만이다. 연산자 줄에 `<<` 가 둘 이상이거나 연산자 앞에 `${` 가
    있으면 걷지 않는다.
    The command without heredoc bodies that are only kept as text; the original whenever any condition is unsure."""
    if _CONTEXT["shell"] != "bash" or "<<" not in command:
        return command
    lines = command.split("\n")
    kept, i = [], 0
    while i < len(lines):
        line = lines[i]
        i += 1
        found = _audit_find_heredoc(line)
        if not found:
            if not _heredoc_line_closes(line):
                return command
            kept.append(line)
            continue
        match, inner = found
        after = line[match.end():match.end() + 1]
        if (len(_AUDIT_HEREDOC.findall(line)) != 1 or "${" in line[:match.start()]
                or (after and not after.isspace() and after not in ";&|<>()")):
            # 둘째 연산자의 본문 속 가짜 연산자가 실제 명령 줄을 삼키고(`cat <<'A' <<'B'` 뒤 `cat <<'X'`), 찾기는 `${…}` 를
            # 몰라 펼침 속 글자를 연산자로 읽으며(`echo ${x:-<<'A'}`), 구분자 낱말이 더 이어지면 bash 의 구분자는 따옴표를 뗀
            # 낱말 전체다(`<<'EO'F` 는 EOF — 찾기는 EO 로 읽어 EOF 뒤의 명령 줄을 걷었다). 셋 다 bash 로 실측했다.
            # A second operator, one that may sit inside `${…}`, or a delimiter word that goes on: the body boundary is
            # unsure (all three measured in bash).
            return command
        if not (match.group(1) or match.group(2).startswith("\\")):
            return command  # 따옴표 없는 구분자 — 본문의 치환 · 변수가 펼쳐진다 / an unquoted delimiter expands the body
        delimiter = match.group(2).lstrip("\\")
        end, closing = _heredoc_end(lines, i, line, match, delimiter), ""
        if inner is not None:
            glued = next((j for j in range(i, len(lines)) if lines[j].lstrip("\t").startswith(delimiter + ")")), None)
            if glued is not None and (end is None or glued < end):
                end, closing = glued, lines[glued].lstrip("\t")[len(delimiter):]
        if end is None:
            return command  # 닫는 줄이 없다 / never closed
        i = end + 1
        if inner is not None:
            if not closing:
                if i >= len(lines):
                    return command
                # 닫는 줄 다음 줄이 치환을 닫는다 — 그 앞의 다른 명령(`bash x)"`)은 치환 몸에 붙어 «관용구 밖 치환» 으로 막힌다
                # the next line closes the substitution; any command before `)` lands in its body and is refused
                closing = lines[i].lstrip()
                i += 1
            if not _heredoc_message_substitution(line, inner):
                return command
        if not _heredoc_line_closes(line + closing, match.start()):
            return command
        kept.append(line + closing)
    text = "\n".join(kept)
    return text if _heredoc_rest_is_inert(text) and not (_quotes_a_substitution(text) and _REREADS_TEXT.search(text)) else command


# ── heredoc 으로 넘긴 Python 코드는 셸 명령이 아니다 (원장 #2053 P1-1 · 사용자 결정 2) ──────────────────────────────
# 본문에 이 글자가 하나라도 있으면 걷지 않는다 — 자격 파일을 가리키거나, 폴더를 훑거나, 다른 명령 · 앱 설정을 부를 수 있다.
# Any of these keeps the body: it could name a credential file, walk a folder, or run something else.
_PYTHON_BODY_SUSPECT = re.compile(
    r"(?<![a-z])env(?![a-z])|dotenv|environb?\b|(?:get|put|print)env|secret|credential|settings|\.claude|\.railway|\.ssh|\.asc|\.pem"
    r"|\.npmrc|\.netrc|keyring|glob\b|\bf?walk\b|listdir|iterdir|scandir|subprocess|\bsystem\b|popen|spawn|shutil"
    r"|\bexec(?:[lv]p?e?)?\b|\beval\b|__import__|importlib|\bpty\b", re.IGNORECASE)
# 자격 파일이 쓰지 않는 확장자를 못 박은 목록(`rglob("*.html")`)만 훑기로 치지 않는다 — `.env` · `.json` · `.yaml` 은 뺀다
# A listing by a named extension that credential files do not use.
_PYTHON_FIXED_LISTING = re.compile(r"""\b(?:glob\.)?r?i?glob\(\s*r?(["'])[\w./*-]*\*\.(?:py|md|html|css|m?js|ts)\1""")
# 글자를 셸로 읽는 명령 — 방금 쓴 `.py` 나 Python 의 출력을 셸로 읽을 수 있다 / may read the written .py as shell
_READS_SHELL = re.compile(r"(?:^|[\s;&|(/\"'])(?:(?:(?:ba|da|z|k)?sh|source|eval|exec|xargs)(?:\.exe)?(?=[\s;&|)\"']|$)|\.[ \t])", re.M)
# 앞 글자가 조건 · 반복 · 함수 안이면 그 대입이 돌았는지 모른다 / inside a branch or function an assignment may not run
_COMPOUND = re.compile(r"\b(?:if|then|else|elif|case|for|while|until|do|select|function)\b|[()]|(?:^|\s)[{}]")
# 이름이 가리키는 것을 바꾸는 정의 / definitions that change what a name runs
_REDEFINES = re.compile(r"\b(?:alias|function)\b|\(\s*\)")


def _is_python_command(head, word, before):
    """단계의 첫 낱말이 Python 인가 — 이름 그대로이거나, 앞에서 단 한 번 Python 경로로 대입한 변수다(`P=…/python.exe`).
    그 이름이 앞에 한 번만 나오고(쓰는 곳은 빼고), 따옴표 · 주석 · 조건 밖에서 문장의 첫 낱말로 대입할 때만 믿는다.
    By name, or a variable whose only earlier mention is a plain statement assigning a Python path (not quoted,
    commented or conditional)."""
    name = re.fullmatch(r"\$(?:\{(\w+)\}|(\w+))", word)
    if not name:
        return _PYTHON_HEAD.fullmatch(head) is not None
    var = name[1] or name[2]
    if len(re.findall(rf"(?<![\w$]){var}\b", before.replace("${", "$"))) != 1:
        return False
    # `&&` 로 이은 앞부분은 `cd` 와 대입뿐일 때만 — 그 밖은 뒤가 돌았는지 모른다 / only cd and assignments before `&&`
    found = re.search(rf"(?:^|[;\n])[ \t]*(?:(?:cd[ \t]+[\w:/.$-]+|\w+=[\w:/.$-]*)[ \t]*&&[ \t]*)*"
                      rf"{var}=(?:[\w:/.$-]*/)?python[\d.]*(?:\.exe)?[ \t]*(?=[;\n]|&&)", before)
    ahead = before[:found.start()] if found else "#"
    return not (ahead.count("'") % 2 or ahead.count('"') % 2 or "#" in ahead or _COMPOUND.search(ahead))


# 셸이 제 이름으로 읽지 않는 코드 파일 — 글자 파일은 `_without_text_heredocs` 가 따로 본다
# Code files a shell does not read by name; text files are judged in `_without_text_heredocs`.
_CODE_FILE = re.compile(r"[\w.-]+\.(?:py|[cm]?js|jsx|tsx?)")


def _receives_python(stage, before, written=False):
    """heredoc 을 받는 단계가 본문을 Python 으로만 쓰는가 — `python - …` 이거나 `cat > 이름.py` 다. `written` 이면 코드 파일에
    쓰는 `cat` 만이다.
    Does the stage use the body only as Python source? With `written`, only `cat` into a code file counts."""
    try:
        words = shlex.split(stage, posix=True)
    except ValueError:
        return False
    head, rest = _command_words(stage)
    targets = _heredoc_write_targets(stage)
    if targets is None or not words or _ASSIGNMENT.fullmatch(words[0]):
        return False
    if head == "cat":
        name = targets[0].rsplit("/", 1)[-1] if len(targets) == 1 else ""
        named = _CODE_FILE.fullmatch(name) if written else re.fullmatch(r"[\w.-]+\.py", name)
        return named is not None and all(w[0] in "<>" or w == targets[0] for w in rest)
    if written or targets not in ([], ["/dev/null"]) or not _is_python_command(head, words[0], before) or "-" not in rest:
        return False  # 출력을 파일에 쓰면 뒤에서 셸이 읽을 수 있다 / a later shell may read an output file
    return all(re.fullmatch(r"-3(?:\.\d+)?|-[IBEsSu]+|-X|utf8", w) for w in rest[:rest.index("-")])


def _may_run_as_shell(text, wrote):
    """본문을 걷은 명령이 방금 쓴 `.py`(이름 = wrote)를 Python 아닌 것으로 돌릴 수 있는가 — 셸로 읽는 명령이 있거나, 그 이름을
    Python · `rm` 이 아닌 단계가 부른다. Could the rest run a written .py as anything but Python source?"""
    if _READS_SHELL.search(text) or _REDEFINES.search(text):
        return True
    for stage in _heredoc_stages(text):
        head, _rest = _command_words(stage)
        if wrote and re.match(r"\s*[^\s\[]\S*[*?\[]", stage):
            return True  # 와일드카드로 부른 명령 — 무엇이 도는지 모른다 / a command named by a glob
        targets = (_heredoc_write_targets(stage) or [""]) if head == "cat" and "<<" in stage else [""]
        if targets[0].rsplit("/", 1)[-1] in wrote:
            continue  # 그 파일을 쓴 단계다 / the stage that wrote it
        if (any(re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w.-])", stage) for name in wrote)
                and head != "rm" and not _is_python_command(head, stage.split()[0], text[:text.find(stage)])):
            return True
    return False


# 파일의 글을 돌려줄 수 없는 치환 — 이 밖의 치환이 하나라도 있으면 쓴 글이 명령이나 파일 이름으로 돌아올 수 있다
# Substitutions that cannot return a file's text; with any other one, a written body may come back as commands or names.
_TEXTLESS_SUBSTITUTION = re.compile(r"\s*(?:(?:pwd|date|mktemp|git\s+rev-parse)(?:\s+[\w+%:./=-]+|\s+\"[\w+%:./= -]+\")*"
                                    r"|cygpath(?:\s+-[wmual]+)*(?:\s+[\w:/.$]+|\s+\"[\w:/.$ {}-]+\"))\s*")
# 단계 앞에서 떼고 보는 것 — 제어문 낱말 · 시간 제한 · Python 과 시험 설정의 대입 / taken off the front of a stage
_STAGE_LEAD = re.compile(r"\s*(?:(?:if|do|then|else)\s+|timeout\s+\d+[smh]?\s+|(?:PYTHON[A-Z0-9]*|SESSION_SECRET)=[\w.:/-]+\s+)*")
_CODE_PATH = r"""(?:"[^"'`\\]*\.(?:py|[cm]?js|jsx|tsx?)"|[\w./:$-]+\.(?:py|[cm]?js|jsx|tsx?))"""
_TEST_WORD = r"""(?:"[^"`]*"|(?!-)[\w./:$?{}-]+)"""
# 펼치면서 값을 다시 식 · 명령으로 읽을 수 있는 펼침 — 이름 · 기본값 · 앞뒤 자르기 · 숫자 자리만 받는다
# Expansions that may re-read a value as code: only names, defaults, trims and numeric offsets are accepted.
_PLAIN_BRACES = re.compile(r"\$\{\w+(?:(?::?[-+=?]|##?|%%?)[^{}$`]*|:\d+(?::\d+)?)?\}")
# 코드 파일로 보내는 출력 — 그 파일도 셸은 돌리지 못한다 / output into a code file, which no accepted stage runs as shell
_INTO_CODE = re.compile(rf"(?<![\d&<>])>>?\s*{_CODE_PATH}(?=\s|$)")
# 쓴 글을 돌리지 못하는 단계 — `_heredoc_inert_stage` 의 목록에 더하는 것들이다. sed 는 줄을 찍는 꼴, cp 는 코드 파일 사이, tar 는 받은
# 것을 폴더에 푸는 꼴만 받는다.
# Stages that cannot run a written body, on top of `_heredoc_inert_stage`: sed prints lines, cp stays between code files,
# and tar only unpacks its input.
_ALSO_INERT = re.compile(
    r"\s*(?:#[^\n]*|(?:done|fi)\b[^\n]*|for\s+\w+\s+in\s[^\n]*|(?:rm|cut|sha256sum|date|mktemp|cygpath)\s[^\n]*"
    rf"|(?:\[|test)\s+(?:!\s+)?(?:-[defnsz]\s+{_TEST_WORD}|{_TEST_WORD}\s+(?:==?|!=|-(?:eq|ne|gt|ge|lt|le))\s+{_TEST_WORD})(?:\s+\])?"
    r"|\w+=\"?\$\([^()`]*\)\"?"
    r"|sed\s+-n\s+(['\"]?)\d+(?:,(?:\d+|\$))?p\1(?:\s+[^\s'\"-][^\s'\"]*|\s+\"[^\s'\"-][^'\"]*\")*"
    rf"|cp\s+{_CODE_PATH}\s+{_CODE_PATH}|tar\s+-?x(?:\s+-C\s+(?:\"[^\"]*\"|[\w./:$-]+))?"
    r"|gh\s+run\s+(?:view|list)\b[^\n]*"
    r"|export(?:\s+(?:PATH|PYTHONIOENCODING|PYTHONUTF8)=(?:\"[^\"]*\"|[^\s\"']*))+)\s*")


# 저장소를 읽거나 가지를 바꾸는 git 하위 명령과 받는 옵션 — 외부 프로그램을 부르는 옵션(`-O` · `--ext-diff` · `--exec`)은 밖이다
# Reading git subcommands and their accepted options; any option that launches a program stays outside.
_GIT_READS = frozenset({"show", "grep", "archive", "ls-files", "merge-base", "switch"})
_GIT_READ_OPTIONS = frozenset({"-n", "-i", "-l", "-h", "-q", "-c", "-e", "-E", "-F", "-w", "--", "--cached", "--name-only", "--stat",
                               "--oneline", "--no-patch", "-s"})


def _git_only_reads(stage):
    """git 단계가 받는 읽기인가 — 옵션이 모두 목록 안이고, 옵션이 될 수 있는 펼침(변수 · 중괄호)으로 시작하는 낱말이 없다.
    Is this an accepted git read, with listed options only and no word that an expansion could turn into an option?"""
    try:
        words = shlex.split(stage, posix=True)
    except ValueError:
        return False
    rest = words[3:] if words[:2] == ["git", "-C"] else words[1:]
    return (words[:1] == ["git"] and rest[:1] != [] and rest[0] in _GIT_READS
            and all(word in _GIT_READ_OPTIONS or word[:1] not in ("-", "$", "{", "`") for word in rest[1:]))


# printf 의 첫 낱말이 옵션일 수 있는 꼴 — 펼침 · 빈 따옴표 · `-` · 중괄호 · 와일드카드로 시작한다. 글자 파일로 보내는 단순한 재지정만 건너뛰고,
# 다른 재지정이 앞에 있으면 첫 낱말을 모른다. 이름을 따옴표 · `\` 로 나눠 써도 같은 명령이다
# A first word of printf that may turn into an option; only plain output redirections are skipped, any other hides the word.
_PRINTF_MAY_TAKE_OPTION = (
    r"\b" + r"[\"'\\]*".join("printf") + r"[\"'\\]*\s+(?:\d*>>?\s*[\w./][\w./-]*\s+)*"
    r"(?:[{\[?*]|-(?![-\s])|\\-|'(?:['-]|\$[\w{])|\"[\"$-]|\$[\w{\"@*#?$!-]|\$'(?:['-]|\\(?![abefnrtv\\'\"?]|0?33|x1[bB]))"
    r"|(?!\d*>>?\s*[\w./][\w./-]*\s)\d*&?[<>])")
# 값을 다시 명령 · 식 · 이름으로 읽는 자리 — 펼침의 문법을 조합해 실제 Bash 로 잰 대로 적는다(글로만 적은 `${user.name}` 은 펼침이 아니다)
# Places that read a value again as code, as measured in real Bash over the whole `${…}` grammar
_REREADS_TEXT = re.compile(
    r"\$\["
    r"|\$\{[^{}]*@P\}"
    r"|\$\{!(?!\w+(?:[*@]|\[[@*]\])\})[\w@*]"  # 간접 — 이름 · 첨자의 목록만 뺀다 / indirection, except listing names or keys
    r"|\$\{[!#]?\w+\[(?!(?:-?\d+|[@*])\])"  # 첨자가 식이다 / a subscript that is an expression
    r"|\$\{[!#]?(?:\w+|[@*#?$!-])(?:\[(?:-?\d+|[@*])\])?:(?![-+=?]|[\s\d:()*/%+-]*\})"  # 자리 · 길이가 식이다 / so is an offset or length
    r"|=\(\[(?!-?\d+\])|(?<!\$)\{\w+\[(?!-?\d+\])[^\n]*?\]\}[<>]"  # 배열 대입 · 서술자 이름의 첨자 / array-literal and descriptor subscripts
    r"|" + _PRINTF_MAY_TAKE_OPTION)


def _quotes_a_substitution(text):
    """치환이 아닌 자리(작은따옴표 · 이스케이프)에 치환 글자가 있는가 / is a substitution written as literal text?"""
    return text.count("$(") + text.count("`") / 2 > len(_audit_substitutions(text))


def _evaluates_text(text):
    """남은 명령이 글자로 적은 것을 나중에 명령 · 식으로 읽을 수 있는가 — 받지 않는 `${…}` · `$[…]` 이거나, 치환이 아닌 자리(작은따옴표 ·
    이스케이프)에 치환 글자가 있다. Could literal text be evaluated later: an unlisted expansion, or a quoted substitution?"""
    if "$[" in text or any(not _PLAIN_BRACES.match(text, found.start()) for found in re.finditer(r"\$\{", text)):
        return True
    return _quotes_a_substitution(text)


def _keeps_to_text(stage):
    """목록의 단계가 쓰는 곳이 글자 파일 · /dev/null · 파일 서술자뿐인가 / does a listed stage write text files only?"""
    targets = _heredoc_write_targets(stage)
    return targets is not None and all(_heredoc_text_file(target) for target in targets)


def _written_body_may_run(text):
    """본문을 걷은 명령이 쓴 글을 셸 명령이나 파일 이름 목록으로 되돌릴 수 있는가 — 쓴 단계 · `python` · `node` · 글자만 다루는
    단계(`_heredoc_inert_stage`) 말고 모르는 단계가 하나라도 있으면 그렇다고 본다. 이름을 대조하지 않는다 — 쓴 파일을 달리 적거나
    아예 적지 않고 부르는 꼴은 끝이 없다.
    Could the rest hand a written body back as commands or names? Yes when any stage is not the writer, python, node or an
    allowlisted text-only command. Names are not compared: there are endless ways to reach a file without spelling it."""
    if _REDEFINES.search(text) or _evaluates_text(text) or any(not _TEXTLESS_SUBSTITUTION.fullmatch(body) for _, body in _audit_substitutions(text)):
        return True
    for whole in _heredoc_stages(text):
        stage = _INTO_CODE.sub("", whole[_STAGE_LEAD.match(whole).end():]) if "<<" not in whole else whole
        words = stage.split()
        if (not words or _heredoc_inert_stage(stage)
                or ((_ALSO_INERT.fullmatch(stage) or _git_only_reads(stage)) and _keeps_to_text(stage))):
            continue
        head, _rest = _command_words(stage)
        if "<<" in stage and _receives_python(stage, "", written=True):
            continue  # 쓴 단계다 / the stage that wrote it
        if words[0].startswith("./"):
            return True  # 작업 폴더의 다른 파일일 수 있다 / maybe another file in the working folder
        if not (words[0].lower().endswith((head, head + ".exe")) and re.fullmatch(r"node|python[\d.]*|py", head)
                or _is_python_command("", words[0], text[:text.find(whole)])):
            return True
    return False


def _heredoc_end(lines, start, opener, match, delimiter):
    """본문이 끝나는 줄 번호 — Bash 가 끝내는 줄이다(`<<-` 는 앞의 탭을 떼고, 여는 줄이 CRLF 면 끝 줄도 그렇다). 그런 줄이 없으면 Bash 는
    끝까지 본문으로 읽으니, 공백 · CR 만 다른 첫 줄에서 끊어 그 뒤를 명령으로 판정한다(더 엄하다). 줄 끝이 섞여 셸마다 다를 수
    있거나 끝 줄이 없으면 None.
    The line that ends the body, as Bash sees it. With no exact line Bash reads to the end, so cutting at the first near
    match judges more, not less. None when absent, or when mixed line endings make it unsure."""
    tabs = "\t" if match.group(0).startswith("<<-") else ""
    found = [j for j in range(start, len(lines)) if lines[j].strip() == delimiter]
    same = [j for j in found if lines[j].lstrip(tabs).removesuffix("\r") == delimiter]
    exact = [j for j in same if lines[j].endswith("\r") == opener.endswith("\r")]
    if exact:
        return exact[0] if exact[0] == same[0] else None
    return (same or found or [None])[0]


def _without_python_heredocs(command):
    """코드인 heredoc 본문을 뺀 명령 — Python 으로 넘긴 글을 먼저 빼고, `cat` 이 코드 파일에 쓰는 글을 뺀다(낱말은 보지 않는다).
    남은 Python 본문은 뒤의 확인이 명령으로 읽어 막으므로 이 순서다.
    The command without heredoc bodies that are code: those handed to Python first, then those `cat` writes to
    code files, whatever words they hold. A Python body still present would fail the second check, hence the order."""
    return _without_code_heredocs(_without_code_heredocs(command), written=True)


def _without_code_heredocs(command, written=False):
    """코드인 heredoc 본문을 뺀 명령 — 본문 밖은 모두 남겨 그대로 판정한다. 경계를 하나라도 모르면 원문 그대로다.
    The command without heredoc bodies that are source code; everything else stays, and any doubt keeps it whole."""
    if _CONTEXT["shell"] != "bash" or "<<" not in command:
        return command
    lines = command.split("\n")
    kept, i, dropped, wrote, ends = [], 0, False, set(), set()
    while i < len(lines):
        line = lines[i]
        i += 1
        kept.append(line)
        if not _heredoc_line_closes(line):
            return command  # 줄을 넘는 따옴표 · 치환 — 경계를 모른다 / a quote or substitution runs over the line
        found = _audit_find_heredoc(line)
        if not found:
            continue
        match, inner = found
        if inner is not None or not match.group(1) or len(_AUDIT_HEREDOC.findall(line)) != 1 or "${" in line:
            return command
        if not re.fullmatch(r"[\w.-]+", match.group(2)):
            return command  # 구분자에 이스케이프 · 공백이 있으면 bash 와 끝 줄이 다를 수 있다 / bash may end it elsewhere
        end = _heredoc_end(lines, i, line, match, match.group(2))
        after = line[match.end():]
        if end is None or (after and not after[0].isspace() and after[0] not in ";&|<>"):
            return command  # 닫히지 않거나 구분자 낱말이 더 이어진다 / never closed, or the delimiter word goes on
        # 받는 단계 = 연산자가 든 단계 전체. 파이프로 이어지면 다른 명령이 출력을 받으므로 걷지 않는다.
        # The receiving stage is the one holding the operator; a pipe hands the output to another command.
        stage = (list(_heredoc_stages(line[:match.start()])) or [""])[-1]
        tail = (_split_segments(after) or [""])[0]
        body = "\n".join(lines[i:end])
        if ("|" not in tail and _receives_python(f"{stage} {tail}", "\n".join(kept), written)
                and not (not written and _PYTHON_BODY_SUSPECT.search(_PYTHON_FIXED_LISTING.sub("", body)))):
            dropped = True
            if _command_words(stage)[0] == "cat":
                wrote.add(_heredoc_write_targets(f"{stage} {tail}")[0].rsplit("/", 1)[-1])
        elif written and end > i:
            return command  # 남는 본문의 따옴표가 단계 나누기를 속일 수 있다 / a kept body's quotes could hide a stage
        else:
            kept.extend(lines[i:end])
        kept.append(lines[end])
        ends.add(len(kept) - 1)
        i = end + 1
    text = "\n".join(kept)
    if not dropped or (_may_run_as_shell(text, wrote) if not written else _written_body_may_run(
            "\n".join(line for k, line in enumerate(kept) if k not in ends))):
        return command
    return text


def _heredoc_rest_is_inert(text):
    """본문을 걷은 명령이 본문 · 쓴 파일을 돌리지 못하는가 — 치환은 메시지 관용구의 것뿐이고(쓴 파일 내용이 인자 · 명령으로
    가지 않는다 — `cat "$(cat memo.txt)"` 는 본문에 적은 경로를 읽는다), 모든 단계가 글자만 다루는 명령이다.
    Can the rest not run the body or a written file? No substitution but the idiom's, and every stage inert."""
    if any(not _HEREDOC_LONE_CAT.fullmatch(body) for _, body in _audit_substitutions(text)):
        return False
    return all(_heredoc_inert_stage(stage) for stage in _heredoc_stages(text) if stage.strip())


def decide(command):
    """차단 사유를 반환하거나, 통과면 None.
    Return a denial reason, or None when the command may proceed.

    🔴 세그먼트 **하나라도** 차단 대상이면 명령 전체를 deny 한다(fail-closed). 예외를 명령 문자열
    **전체**에 먼저 적용하면 안전한 세그먼트 하나가 명령 전체를 화이트리스트한다 — 가장 자연스러운
    우회가 `_SAFE_IDIOM` 을 앞에 붙이는 것이라('이름 먼저 보고 값도 하나 확인' 흐름) 실사용 형태 그대로
    뚫렸다. 같은 이유로 세그먼트 안에서도 중화는 **그 덤프 단계 자신이나 뒤 단계**만 본다.
    🔴 Deny if ANY segment is blocked (fail-closed); inside a segment a neutralizer only covers its own
    stage or a later one.
    """
    found = decide_with_hint(command)
    return found[0] if found else None


def decide_with_hint(command, cwd=None, shell="bash"):
    """(사유, 안내) 또는 None / (reason, hint) or None.
    cwd · shell 은 훅 입력의 작업 폴더와 셸 — 경로 · 와일드카드 · 재귀 검색 대상을 실제 폴더에 대 볼 때 쓴다.
    원래 판정이 막은 Bash 명령은 정직한 평평한 꼴 허락 목록(`credential_honest_shapes.py::def rewrite`)이 Bash 가 실제로
    돌릴 꼴로 바꾼 뒤 같은 판정을 다시 받는다 — 다시 받은 판정이 통과일 때만 열고, 아니면 원래 사유를 낸다. 그보다 먼저
    큰따옴표 안의 `\\"` 를 같은 뜻의 홑따옴표 꼴로 바꿔(`def requote`) 본다 — 그 판정은 따옴표 신뢰를 넓히지 않는다.
    cwd and shell come from the hook input. A denied Bash command in the allowlist's grammar is rewritten as Bash
    would run it and judged again by the same rules; it passes only if that verdict passes."""
    found = _decide_as_written(command, cwd, shell)
    if not found or shell != "bash" or honest_shapes is None:
        return found
    # 허락 목록은 열기만 한다 — 그 안의 예외가 밖으로 새면 main() 의 «판정 불가» 가 표지 없는 명령을 막지 않으므로,
    # 어디서 실패하든 원래 판정을 낸다. / The allowlist only loosens: any failure in it keeps the original verdict,
    # since an escaping exception would reach main()'s unjudged path, which lets unmarked commands through.
    try:
        plain = honest_shapes.requote(command)
        if plain is not None and not _decide_as_written(plain, cwd, shell):
            return None
        flat = honest_shapes.rewrite(plain or command, os.path.normpath(cwd or os.getcwd()), _bash_native,
                                     _entry_is_safe)
        again = found if flat is None else _decide_as_written(flat, cwd, shell, certified=True)
    except Exception:  # pylint: disable=broad-exception-caught
        return found
    finally:
        _CONTEXT["certified"] = False  # 따옴표 신뢰는 이 판정 밖으로 새지 않는다 / never outlives this re-judgement
    return found if again else None


def _bash_native(path):
    """Git Bash 경로가 여는 이 OS 경로 — 모르면 None / where Git Bash opens `path`; None when unknown."""
    return git_bash_to_windows(path)


def _entry_is_safe(base, rel):
    """펼친 항목 하나를 통째로(폴더면 재귀로) 읽어도 원래 판정이 통과인가 / may the entry be read whole, recursively?"""
    return _decide_as_written(f"grep -r x '{rel}'", base, "bash") is None


def _decide_as_written(command, cwd=None, shell="bash", certified=False):
    """쓴 그대로의 판정 — 먼저 명령 안의 모든 cd 를 따라 작업 폴더 후보를 모은 뒤(줄이지 않는다), 세그먼트마다 그 후보
    전부로 판정한다. `certified` 는 허락 목록이 확인한 명령을 다시 판정할 때만 참이다(`_quotes_trustworthy`).
    The verdict on the command as written. Every cd first grows the cwd candidates (never shrinks them);
    then each segment is judged against all of them."""
    _CONTEXT.update(cwds=[os.path.normpath(cwd or os.getcwd())], shell=shell, certified=certified,
                    dotglob=bool(command and _DOTGLOB.search(command)), script_depth=0,
                    script_budget=_SHELL_SCRIPT_BUDGET)
    if not command:
        return None
    command = _without_text_heredocs(_without_python_heredocs(command))  # 글자로만 쓰이는 heredoc 본문은 명령이 아니다(P2-30) / text, not commands
    segments = _all_segments(command)
    marked = _mark_quoted_literals(command)
    marked_segments = _all_segments(marked) if marked != command else segments
    if len(marked_segments) != len(segments):
        marked_segments = segments  # 나뉨이 어긋나면 표지를 쓰지 않는다 / never trust a misaligned split
    for segment in segments:
        _follow_directory_change(segment)
    for segment, marked_segment in zip(segments, marked_segments):
        found = _decide_segment(segment, marked_segment)
        if found:
            return found
    return _decide_bash_forms(command, segments) if shell == "bash" else None


def _decide_bash_forms(command, segments):
    """원래 판정이 통과시킨 Bash 명령을 Bash 가 실제로 돌릴 꼴로 더 판정한다(N06-a · N06-b) — ls 나열 · 중괄호를 펼친 꼴 ·
    치환이 넘기는 이름. 원래 판정이 모두 끝난 뒤에만 돌아 막는 쪽만 넓힌다: 여기서 예외가 나도(훅 main() 의 «판정 불가»)
    원래 판정의 거부를 지우지 못한다.
    More judgement of what Bash really runs, only after the original verdict allowed; it can only add denials."""
    for segment in segments:
        found = _bash_listing_read(segment)
        if found:
            return found
    expanded = _brace_segments(command, segments)
    if expanded is None:
        return _BRACE_TOO_LARGE
    for segment in expanded:
        _follow_directory_change(segment)
    for segment in expanded:
        found = _decide_bash_segment(segment, _mark_quoted_literals(segment))
        if found:
            return found
    # 치환 몸 안의 `&&` · `;` 에서 자르지 않은 바깥 세그먼트도 넘긴다(`cat $(cd x && find .)` — Cursor #1995)
    # outer segments not cut at separators inside a substitution body
    whole = _brace_expanded(command) or command
    outer = [part for text in dict.fromkeys((command, whole))
             for part in _split_outside_substitutions(text, _split_segments)]
    for segment in dict.fromkeys((*segments, *expanded, *outer)):
        found = _substitution_reads(segment)
        if found:
            return found
    # 셸 글자는 명령 전체에서도 찾는다 — 세그먼트는 따옴표를 못 믿으면 글자 안에서 잘려 있다(`'\''`)
    # shell text is looked for in the whole command too; untrusted-quote segments cut through it
    for text in dict.fromkeys((command, whole, *segments, *expanded, *outer)):
        found = _shell_script_reads(text)
        if found:
            return found
    return _decoded_verdict(command)


def _decoded_verdict(command):
    """셸 글자 밖의 ANSI-C · 로캘 따옴표를 Bash 처럼 푼 명령의 판정(`cat $'\\x2eenv'`) — 푼 글자는 다시 풀어도 같다. 치환이
    너무 깊게 겹쳐 다 못 풀면 막는다. The verdict on the command with ANSI-C and locale quotes decoded; too deep is denied."""
    try:
        decoded = _ansi_c_decoded(command)
    except _ShellTextTooDeep:
        return _SHELL_SCRIPT_TOO_DEEP
    return _decide_bash_text(decoded) if decoded != command else None


def _decide_bash_segment(segment, marked=None):
    """원래 세그먼트 판정 + 나열 모형(`_bash_listing_read`) + 셸 글자(`_shell_script_reads`).
    The segment verdict plus the listing models and the shell text it runs."""
    return _decide_segment(segment, marked) or _bash_listing_read(segment) or _shell_script_reads(segment)


# ── 셸 · eval 이 다시 읽는 글자 (원장 #1963 N06-d) ───────────────────────────────────────────────────────────────────
# `bash -c '…'` · `sh <<< '…'` · `eval '…'` 의 글자는 셸이 명령으로 다시 읽어 돌린다 — 그 글자도 Bash 판정 전체(원래 판정 ·
# 더한 판정)를 받는다. 그 단계가 다른 단계와 파이프로 이어졌으면 글자의 세그먼트를 그 자리에 넣은 파이프라인도 본다. 깊이 ·
# 판정 수를 넘으면 막는다. Shell text a shell or eval runs gets the whole Bash verdict; over the limits is denied.
_SHELL_SCRIPT_MAX_DEPTH = 4
_SHELL_SCRIPT_BUDGET = 512  # 한 명령에서 셸 글자로 다시 보는 판정 수 / shell-text judgements per command
_SHELL_SCRIPT_TOO_DEEP = ("셸 글자 — 겹친 셸 · eval 이 너무 깊거나 많아 다 볼 수 없다", "겹친 bash -c · eval 을 풀어 한 겹으로 적는다")
_ANSI_C_NESTING_LIMIT = 32  # 치환 안 치환을 푸는 깊이 / substitutions nested in substitutions
_BACKTICK_ESCAPE = re.compile(r"\\([\\$`])")  # 백틱 몸에서 Bash 가 백슬래시를 떼는 글자 / escapes a backtick body drops


class _ShellTextTooDeep(Exception):
    """묶음 · 치환이 상한보다 깊어 셸 글자를 다 볼 수 없다 — 잡는 자리가 `_SHELL_SCRIPT_TOO_DEEP` 으로 막는다.
    Groups or substitutions nest past the limit; the catcher denies with `_SHELL_SCRIPT_TOO_DEEP`."""


# ANSI-C 따옴표 `$'…'` 의 이스케이프 — bash 5.2 실측: 모르는 이스케이프는 백슬래시를 남기고(`\z`), 8진은 아래 8비트이고
# (`\777`), `\0` 은 글자를 끝낸다 / ANSI-C escapes, as bash 5.2 decodes them
_ANSI_C_QUOTE = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.DOTALL)
_ANSI_C_ESCAPE = re.compile(r"\\([0-7]{1,3}|x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|c.|.)", re.DOTALL)
_ANSI_C_LETTERS = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t",
                   "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
# 따옴표 안 괄호의 자리표 — 운영 판정의 낱말은 양끝 괄호를 뗀다 / placeholders for quoted brackets
_BRACKET_MASK = str.maketrans("(){}", "")
_BRACKET_UNMASK = str.maketrans("", "(){}")


def _ansi_c_char(found):
    """ANSI-C 이스케이프 하나의 글자 / the character one ANSI-C escape stands for."""
    escape = found.group(1)
    if escape[0] in "01234567":
        return chr(int(escape, 8) & 0xFF)
    if len(escape) > 1:
        return chr(ord(escape[1]) & 0x1F) if escape[0] == "c" else chr(min(int(escape[1:], 16), 0x10FFFF))
    return _ANSI_C_LETTERS.get(escape, "\\" + escape)


def _ansi_c_decoded(text, depth=0):
    """따옴표 밖의 ANSI-C 따옴표 `$'…'` 를 Bash 처럼 푼 홑따옴표 글자로, 로캘 따옴표 `$"…"` 를 겹따옴표로 바꾼 글자 — 따옴표
    안 · 이스케이프된 `$` 는 그대로다. 운영 판정의 낱말 나누기(shlex)는 `$` 를 남겨 셸 글자를 다르게 읽는다(Cursor #1997).
    치환 `$(…)` · 백틱 · `<(…)` 의 몸은 큰따옴표 안에서도 새 따옴표 자리라 같은 규칙으로 푼다(Cursor #1998) — 너무 깊으면 막는다.
    Text with ANSI-C quotes decoded into single quotes and locale quotes made double quotes, as Bash reads them;
    substitution bodies are fresh quoting contexts, even inside double quotes."""
    if depth > _ANSI_C_NESTING_LIMIT:
        raise _ShellTextTooDeep
    bodies = {start: (end, body, 1 if text[start] == "`" else 2) for start, end, body, _kind in _substitutions(text)}
    out, i, quote = [], 0, None
    while i < len(text):
        ch = text[i]
        if quote != "'" and i in bodies:
            end, body, opener = bodies[i]
            if opener == 1:
                # 백틱 몸은 Bash 가 `\\` · `\$` · `` \` `` 의 백슬래시를 먼저 뗀다(Grok 4회차 · bash 5.2 실측) — 바뀌면 `$(…)` 로 적는다
                # Bash first drops the backslash of \\, \$ and \` in a backtick body; a changed body is written as $(…)
                inner = _BACKTICK_ESCAPE.sub(r"\1", body)
                decoded = _ansi_c_decoded(inner, depth + 1)
                out.append(text[i:end] if decoded == inner else "$(" + decoded + ")")
            else:
                out.append(text[i:i + opener] + _ansi_c_decoded(body, depth + 1) + text[i + opener + len(body):end])
            i = end
            continue
        found = None if quote else _ANSI_C_QUOTE.match(text, i)
        if found:
            body = _ANSI_C_ESCAPE.sub(_ansi_c_char, found.group(1)).split("\0", 1)[0]
            out.append("'" + body.replace("'", "'\"'\"'") + "'")
            i = found.end()
            continue
        if quote == "'":
            quote = None if ch == "'" else quote
        elif ch == "\\":
            out.append(text[i:i + 2])
            i += 2
            continue
        elif quote:
            quote = None if ch == quote else quote
        elif text.startswith('$"', i):
            i += 1
            continue
        elif ch in "'\"`":
            quote = ch
        out.append(ch)
        i += 1
    return "".join(out)


def _bash_quoting(text):
    """글자마다 Bash 따옴표 자리 — 따옴표 밖이면 빈 글자, 따옴표 안이나 이스케이프면 그 따옴표 · 백슬래시. 따옴표 밖 · 큰따옴표
    안의 백슬래시는 다음 글자를 글자로 만들고, 홑따옴표 안의 백슬래시는 글자다(`'\\''`).
    Each character's Bash quoting: empty outside quotes, else the quote or backslash that covers it."""
    marks, quote, escaped = [], None, False
    for ch in text:
        if escaped:
            escaped = False
            marks.append("\\")
        elif quote == "'":
            marks.append(quote)
            quote = None if ch == "'" else quote
        elif ch == "\\":
            escaped = True
            marks.append("\\")
        elif quote:
            marks.append(quote)
            quote = None if ch == quote else quote
        else:
            quote = ch if ch in "'\"`" else None
            marks.append(quote or "")
    return marks


def _bash_split(text, separators):
    """Bash 의 따옴표 규칙으로 따옴표 밖의 구분자에서 나눈 원문 조각 — 운영 판정의 나누기는 `'\\''` 의 백슬래시 앞에서 따옴표를
    믿지 않고 모두 잘라 셸 글자를 부순다(겹친 홑따옴표). `>&` · `&>` · `|&` 의 `&` 는 구분자가 아니다. 빈 조각은 뺀다.
    Raw pieces split on separators outside quotes, by Bash's quoting rules."""
    marks = _bash_quoting(text)
    parts, start, i = [], 0, 0
    while i < len(text):
        sep = None if marks[i] else next((s for s in separators if text.startswith(s, i)), None)
        if sep == "&" and (text[i - 1:i] in ("<", ">", "|") or text[i + 1:i + 2] == ">"):
            sep = None
        if sep:
            parts.append(text[start:i])
            start = i + len(sep)
        i += 1
    parts.append(text[start:])
    return [part for part in parts if part.strip()]


def _shell_script(stage):
    """단계가 셸 글자로 돌리는 명령 글자 — 셸의 `-c` · `<<<` 글자(운영 판정의 해석), eval 의 이은 인자. 없으면 None. 운영 판정의
    낱말은 양끝 괄호를 떼므로(`'cat .env{,.local}'` → `cat .env{,.local` — Grok 설계 검토 반례 · watch 가 이은 낱말 — Cursor
    #1997) 따옴표 안 괄호는 자리표로 지켰다가 되돌린다.
    The command text a stage runs as shell text, or None; quoted brackets are guarded from word-end stripping."""
    head, rest = _guarded_head(stage)
    if head in _PROD_SHELL_WRAPPERS:
        return _prod_shell_scan(rest)[0]
    return _audit_unwrap(head, rest) if head == "eval" else None


def _guarded_head(stage):
    """따옴표 안 괄호를 자리표로 지켜 얻은 단계의 (머리, 나머지 낱말) — 낱말의 괄호는 되돌린다.
    The stage's (head, rest) with quoted brackets guarded from word-end stripping, then restored."""
    guarded = "".join(ch.translate(_BRACKET_MASK) if mark else ch for ch, mark in zip(stage, _bash_quoting(stage)))
    head, rest = _audit_stage_head(guarded)
    return head, [word.translate(_BRACKET_UNMASK) for word in rest]


# ── 다른 명령이 만든 글자를 셸이 돌린다 (원장 #1963 N06-e) ─────────────────────────────────────────────────────────────
# echo · printf 가 낸 글자를 셸이 명령으로 읽는 세 자리 — 표준입력(`echo '…' | bash`), 셸 글자를 만드는 명령 치환
# (`bash -c "$(echo '…')"`), 셸 · source 가 스크립트로 읽는 프로세스 치환(`source <(echo …)`). 그 글자도 셸 글자다.
# Text echo/printf produce that a shell then reads as commands is shell text too.
_ECHO_OPTION = re.compile(r"-[neE]+")
_PRINTF_CONVERSION = re.compile(r"%%|%[-#0 +']*\d*(?:\.(\d*))?([diouxXeEfFgGaAcsbq])")
_PROCESS_MARK = "N06eProcessSubstitution"


def _printf_slot(found, args):
    """printf 변환 하나가 쓰는 글자 — `%c` 는 첫 글자, 글자 변환의 정밀도는 자른다, 그 밖은 인자 그대로(넓게) / one conversion."""
    if found.group(0) == "%%":
        return "%"
    arg = args.pop(0) if args else ""
    precision, conversion = found.groups()
    if conversion == "c":
        return arg[:1]
    return arg[:int(precision or 0)] if precision is not None and conversion in "sbq" else arg


def _printf_filled(fmt, args):
    """printf 가 서식을 채워 쓰는 글자 — 인자가 남으면 서식을 되풀이한다(bash 5.2 실측 `printf '%s' a b` → `ab`).
    The text printf writes: the format filled, repeated while arguments remain."""
    args, out = list(args), []
    while True:
        before = len(args)
        out.append(_PRINTF_CONVERSION.sub(lambda found: _printf_slot(found, args), fmt))
        if not args or len(args) == before:
            return "".join(out)


def _escapes_decoded(text):
    """백슬래시 이스케이프를 푼 글자(echo -e · printf) / text with backslash escapes decoded."""
    return _ANSI_C_ESCAPE.sub(_ansi_c_char, text)


def _producer_words(stage):
    """echo · printf 단계의 (머리, 글자 낱말, echo 가 줄을 바꾸는가) — 아니면 None / an echo or printf stage's words."""
    head, rest = _guarded_head(stage)
    newline = True
    if head == "echo":
        while rest and _ECHO_OPTION.fullmatch(rest[0]):
            newline = newline and "n" not in rest[0]
            rest = rest[1:]
    elif head == "printf":
        rest = rest[1:] if rest[:1] == ["--"] else rest
    else:
        return None
    return head, rest, newline


def _produced_texts(stage):
    """echo · printf 가 낼 수 있는 글자 후보 — echo 는 옵션 뒤 인자를 띄어 이은 글자, printf 는 서식 · 인자 하나하나와 서식을
    채운 글자. 백슬래시가 있으면 이스케이프를 푼 글자도 후보다(`echo -e` · printf). 생산자 여럿을 이은 글자(`printf a; echo b`
    — 치환 몸)는 이어 쓴 출력 그대로와 그것을 푼 글자다. 생산자가 아니면 빈 목록.
    What echo/printf may write: joined words, or format, arguments and filled format; a sequence writes in turn."""
    pieces = _bash_split(_ungrouped(stage), _SEGMENT_SEPARATORS)
    words = [_producer_words(piece) for piece in pieces]
    # 인자 없는 echo · printf 도 생산자다 — 줄바꿈 하나 · 빈 글자를 쓴다(Cursor #1998) / a bare echo or printf still writes
    if not pieces or not all(words) or not any(rest for _head, rest, _newline in words):
        return []
    if len(words) > 1:
        out = "".join(_written(head, rest, newline) for head, rest, newline in words)
        return list(dict.fromkeys((out, _escapes_decoded(out))))
    head, rest, _newline = words[0]
    texts = list(dict.fromkeys([" ".join(rest)] if head == "echo" else [*rest, _printf_filled(rest[0], rest[1:])]))
    return list(dict.fromkeys(texts + [_escapes_decoded(text) for text in texts if "\\" in text]))


def _written(head, rest, newline):
    """생산자 하나가 쓰는 글자 — 인자 없는 printf 는 아무것도 쓰지 않는다 / what one producer writes."""
    if head == "echo":
        return " ".join(rest) + "\n" * newline
    return _printf_filled(rest[0], rest[1:]) if rest else ""


def _reads_stdin_commands(stage):
    """단계가 표준입력 글자를 명령으로 읽는가 — 셸 · `source /dev/stdin` · `bash -c "$(cat)"` · `eval "$(cat)"`.
    Does the stage read its stdin as commands?"""
    head, rest = _audit_stage_head(stage)
    return _audit_reads_commands(head, rest) or _runs_piped_text(head, rest)


def _produced_variants(stage):
    """단계에서 몸이 echo · printf 인 치환을 그 글자로 바꾼 꼴들(프로세스 치환도 넓게 바꾼다 — 셸 · eval 의 그 자리는 이미
    막히거나 스크립트 파일 자리라 판정이 같다) — 큰따옴표 안이면 큰따옴표 글자로, 밖이면 홑따옴표
    낱말로 넣는다(`_substitutions` 는 홑따옴표 · 이스케이프 안을 건너뛴다). 바뀐 꼴이 판정 수 상한을 넘으면 상한 하나 위에서
    자른다(셸 글자 판정이 상한으로 막는다).
    The stage with each echo/printf command substitution replaced by what it writes, quoted for where it stands."""
    variants, marks = [], _bash_quoting(stage)
    for start, end, body, _kind in reversed(_substitutions(stage)):
        produced = _produced_texts(body)
        if not produced:
            continue
        if marks[start] == '"':
            words = [re.sub(r'([\\"$`])', r"\\\1", text) for text in produced]
        else:
            words = ["'" + text.replace("'", "'\"'\"'") + "'" for text in produced]
        variants = [variant[:start] + word + variant[end:] for variant in variants or [stage] for word in words]
        variants = variants[:_CONTEXT["script_budget"] + 1]
    return variants


def _process_scripts(stage):
    """셸 · source 가 스크립트로 읽는 프로세스 치환(`bash <(…)` · `source <(…)` · `. <(…)`)의 몸이 echo · printf 면 그 글자.
    The text an echo/printf process substitution hands a shell or source as its script."""
    scripts = []
    for start, end, body, kind in _substitutions(stage):
        produced = _produced_texts(body) if kind == "file" else []
        head, rest = _audit_stage_head(stage[:start] + _PROCESS_MARK + stage[end:]) if produced else ("", [])
        at = rest.index(_PROCESS_MARK) if _PROCESS_MARK in rest else -1
        if at < 0:
            continue
        if head in ("source", ".") and at == (1 if rest[:1] == ["--"] else 0):
            scripts += produced
        # 그 자리가 첫 위치 인자이고 `-s` · `-` 로 표준입력을 읽지 않을 때만 스크립트다(Cursor #1998)
        # the script only when it is the first positional and the shell does not read stdin (-s, -)
        elif head in _PROD_SHELL_WRAPPERS and _prod_shell_scan(rest[:at]) == (None, True) \
                and _prod_shell_scan(rest[:at + 1]) == (None, False):
            scripts += produced
    return scripts


def _stage_scripts(stages):
    """파이프라인 단계마다 (원문, 그 자리에서 셸이 돌리는 글자 목록) — 셸 글자(`_shell_script`)와 치환을 바꾼 꼴의 셸 글자 ·
    프로세스 치환의 글자. 표준입력을 명령으로 읽는 단계는 앞 단계들의 echo · printf 가 낸 글자도 돌린다 — 사이 단계(`| cat |`)는
    글자를 그대로 넘긴다고 넓게 본다(Cursor #1998).
    Per stage: the raw stage and the texts a shell runs there; a stdin reader also runs upstream produced text."""
    items, upstream = [], []
    for stage in stages:
        scripts = [_shell_script(variant) for variant in (stage, *_produced_variants(stage))] + _process_scripts(stage)
        if upstream and _reads_stdin_commands(stage):
            scripts += upstream
        items.append((stage, list(dict.fromkeys(filter(None, scripts)))))
        upstream += _produced_texts(stage)
    return items


_GROUP_OPENERS = frozenset(" \t\n;&|(")


def _group_spans(text):
    """따옴표 밖 맨 바깥 묶음 `{ …; }` · 부셸 `( … )` 의 (시작, 끝) — 치환 `$(` · `<(` · `>(` 의 괄호는 짝만 맞춘다.
    Outermost unquoted `{ …; }` groups and `( … )` subshells; substitution parentheses are only paired."""
    marks, spans, stack = _bash_quoting(text), [], []
    for i, ch in enumerate(text):
        if marks[i]:
            continue
        before = text[i - 1:i] or " "
        if ch == "{" and before in _GROUP_OPENERS and text[i + 1:i + 2].isspace():
            stack.append(("}", i, True))
        elif ch == "(":
            stack.append((")", i, before in _GROUP_OPENERS))
        elif stack and ch == stack[-1][0] and (ch == ")" or before.isspace() or before == ";"):
            _close, start, group = stack.pop()
            if group and not stack:
                spans.append((start, i + 1))
    return spans


def _ungrouped(text):
    """글자 전체가 묶음 하나면 그 안 — 겹친 묶음도 깊이 상한까지 벗기고, 그보다 깊으면 막는다(Cursor #1998).
    The inside of a text that is one whole group, peeled up to the depth limit; deeper is denied."""
    for _ in range(_SHELL_SCRIPT_MAX_DEPTH):
        stripped = text.strip().rstrip(";").rstrip()  # 안쪽 묶음 뒤의 `;` 는 구분자다 / a `;` after an inner group
        if (0, len(stripped)) not in _group_spans(stripped):
            return text
        text = stripped[1:-1]
    stripped = text.strip().rstrip(";").rstrip()
    if (0, len(stripped)) in _group_spans(stripped):
        raise _ShellTextTooDeep
    return text


def _grouped_variants(text):
    """echo · printf 뿐인 묶음(`{ echo …; echo …; } | bash`)을 그 묶음이 쓰는 글자의 `printf %s` 로 바꾼 꼴들 — 세그먼트 나누기는
    묶음 안의 `;` 에서 자르므로 묶음이 낸 글자가 파이프 뒤 셸에 닿지 않는다. 판정 수 상한 하나 위에서 자른다(치환과 같다).
    The text with each producer-only group rewritten as one printf of what it writes; cut one past the budget."""
    variants = []
    for start, end in reversed(_group_spans(text)):
        group = text[start:end]
        words = ["printf %s '" + item.replace("'", "'\"'\"'") + "'" for item in _produced_texts(group)]
        words = words or _group_readers(group)
        if words:
            variants = [variant[:start] + word + variant[end:] for variant in variants or [text] for word in words]
            variants = variants[:_CONTEXT["script_budget"] + 1]
    return variants


def _group_readers(group):
    """묶음 안에서 표준입력을 명령으로 읽는 명령들 — 묶음 자리에 그 명령을 둔 꼴로 본다(`… | { cd src; bash; }` → `… | bash`).
    세그먼트 나누기는 묶음 안의 `;` 에서 자르므로 앞 단계의 글자가 그 셸에 닿지 않았다(Grok 4회차).
    The commands inside a group that read stdin as commands; each stands in for the group."""
    parts = (part.strip() for part in _bash_split(_ungrouped(group), _SEGMENT_SEPARATORS))
    return [part for part in parts if part and _reads_stdin_commands(part)]


def _shell_script_reads(text):
    """글자의 파이프라인마다 단계가 돌리는 셸 글자의 Bash 판정 — 글자 하나하나와, 파이프로 이어졌으면 셸 단계들을 한꺼번에 글자의
    세그먼트로 바꿔 끼운 파이프라인(`bash -c 'find .' | xargs cat` → `find . | xargs cat`)을 본다. 한꺼번에 바꾸므로 형제 셸
    단계가 깊이를 먹지 않는다. echo · printf 뿐인 묶음은 먼저 한 단계로 바꿔 본다. 깊이 · 판정 수 상한을 넘으면 막는다. ANSI-C ·
    로캘 따옴표는 `_decide_bash_forms` 가 명령마다(셸 글자 포함) 푼 꼴을 다시 판정한다.
    The Bash verdict on the shell text each stage runs, alone and spliced into its pipeline; over limits, denied."""
    try:
        return _shell_script_reads_within(text)
    except _ShellTextTooDeep:  # 상한보다 깊은 묶음 — 예외로 새면 «판정 불가» 라 통과한다 / an escaped exception would allow
        return _SHELL_SCRIPT_TOO_DEEP


def _shell_script_reads_within(text):
    """`_shell_script_reads` 의 본체 — 너무 깊은 묶음은 예외로 올린다 / the body; groups past the limit raise."""
    variants = _grouped_variants(text)
    if variants and len(variants) > _CONTEXT["script_budget"]:
        return _SHELL_SCRIPT_TOO_DEEP
    found = next(filter(None, map(_shell_script_reads, variants)), None)
    if found:
        return found
    # 치환 몸 안의 구분자에서는 자르지 않는다(`source <(echo a; echo b)`) / never cut at a separator inside a substitution
    for segment in _split_outside_substitutions(text, lambda part: _bash_split(part, _SEGMENT_SEPARATORS)):
        items = _stage_scripts(_bash_split(segment, ("|&", "|")))
        if not any(scripts for _stage, scripts in items):
            continue
        texts = [script for _stage, scripts in items for script in scripts]
        choices = [list(dict.fromkeys(part for script in scripts for part in _bash_split(script, _SEGMENT_SEPARATORS)))
                   if scripts else [stage] for stage, scripts in items] if len(items) > 1 else []
        count = len(texts) + (math.prod(map(len, choices)) if choices else 0)
        if _CONTEXT["script_depth"] >= _SHELL_SCRIPT_MAX_DEPTH or count > _CONTEXT["script_budget"]:
            return _SHELL_SCRIPT_TOO_DEEP
        _CONTEXT["script_budget"] -= count
        texts += [" | ".join(combo) for combo in itertools.product(*choices)] if choices else []
        certified = _CONTEXT["certified"]
        _CONTEXT.update(script_depth=_CONTEXT["script_depth"] + 1, certified=False)
        try:
            found = next(filter(None, map(_decide_bash_text, texts)), None)
        finally:
            _CONTEXT.update(script_depth=_CONTEXT["script_depth"] - 1, certified=certified)
        if found:
            return found
    return None


def _decide_bash_text(text):
    """명령 글자의 Bash 판정 — 원래 판정 다음 더한 판정. 작업 폴더 후보는 늘기만 한다(글자 안의 cd 도 더한다).
    The Bash verdict on command text: the original one, then the added one; cwd candidates only grow."""
    text = _without_text_heredocs(_without_python_heredocs(text))
    segments = _all_segments(text)
    for segment in segments:
        _follow_directory_change(segment)
    for segment in segments:
        found = _decide_segment(segment, _mark_quoted_literals(segment))
        if found:
            return found
    return _decide_bash_forms(text, segments)


# ── Bash 가 실제로 돌릴 꼴 — 중괄호 확장 · 치환이 넘기는 이름 (원장 #1963 N06-a · N06-b) ─────────────────────────
# 중괄호 식(`.env{,.local}`)은 Bash 가 낱말을 여럿으로 펼친 뒤 돈다 — 펼친 명령도 같은 판정을 받는다. 치환(`cat $(find .)` ·
# `xargs cat < <(find .)`)은 몸이 낸 이름을 명령에 넘긴다 — `find . | xargs cat` 과 같은 파이프로 다시 써서 판정받는다.
# 둘 다 원래 판정에 «더하는» 판정이다: 어느 쪽이든 막으면 막는다(막는 쪽만 넓힌다). Bash 만 — PowerShell 의 중괄호는 블록이다.
# Judge what Bash really runs: brace-expanded words and the names a substitution hands over; both only add denials.
_BRACE_MAX_WORDS = 4096
_BRACE_MAX_CHARS = 262144
_BRACE_BREAKS = frozenset(" \t\r\n;&|<>()`")
_BRACE_SEQUENCE = re.compile(r"(-?\d+)\.\.(-?\d+)(?:\.\.(-?\d+))?|([A-Za-z])\.\.([A-Za-z])(?:\.\.(-?\d+))?")
_BRACE_TOO_LARGE = ("중괄호 확장 — 펼친 낱말이 너무 많아 다 볼 수 없다", "중괄호 대신 이름을 하나씩 적는다")


class _BraceTooLarge(Exception):
    """펼친 낱말이 상한을 넘었다 / the expansion went over the cap."""


def _param_end(text, i):
    """`${` 뒤 i 에서 짝 `}` 다음 자리 — 닫히지 않으면 끝 / the index after the matching `}` of a `${`."""
    depth = 1
    while i < len(text) and depth:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 2 if text[i] == "\\" else 1
    return min(i, len(text))


def _mark_live(text, i, live, close=None):
    """따옴표 밖 글자에 «중괄호 확장에 쓰인다» 를 표시한다 — 홑따옴표 · 이스케이프 · `${…}` · 낱말 첫 `#` 의 주석은 빼고,
    큰따옴표 안 `$(…)` · 백틱 몸은 따옴표 밖처럼 본다(그 몸은 제 셸에서 펼쳐진다). close(`)` · 백틱)를 만나면 그 자리를 낸다.
    Mark characters live for brace expansion; substitution bodies inside double quotes are unquoted context."""
    n, depth, word_start = len(text), 0, True
    # 여는 괄호마다 «낱말 안의 치환인가»(`$(` · `<(` · `>(`) — 그 닫는 괄호 · 닫는 백틱 뒤는 아직 같은 낱말이다(`#` 은 글자)
    # per open paren: is it a substitution inside a word? After its close, or a closing backtick, the word goes on
    substitutions, in_backticks = [], False
    while i < n:
        ch = text[i]
        if (close == ")" and ch == ")" and depth == 0) or (close == "`" and ch == "`"):
            return i
        if ch == "\\":
            i, word_start = i + 2, False
        elif ch == "'" and i and text[i - 1] == "$" and live[i - 1]:
            # ANSI-C 따옴표 `$'…'` — 안의 `\'` · `\\` 는 끝이 아니다 / inside $'…' a backslash escapes the quote
            end = i + 1
            while end < n and text[end] != "'":
                end += 2 if text[end] == "\\" else 1
            i, word_start = end + 1, False
        elif ch == "'":
            end = text.find("'", i + 1)
            i, word_start = (n if end < 0 else end + 1), False
        elif ch == '"':
            i, word_start = _mark_live_double(text, i + 1, live), False
        elif ch == "$" and text.startswith("{", i + 1):
            i, word_start = _param_end(text, i + 2), False
        elif ch == "#" and word_start:
            end = text.find("\n", i)
            i = n if end < 0 else end
        else:
            live[i], word_start = True, ch in _BRACE_BREAKS
            if ch == "(":
                depth += 1
                substitutions.append(i > 0 and text[i - 1] in "$<>" and live[i - 1])
            elif ch == ")":
                depth -= 1
                word_start = not (substitutions.pop() if substitutions else False)
            elif ch == "`":
                in_backticks = not in_backticks
                word_start = in_backticks
            i += 1
    return n


def _mark_live_double(text, i, live):
    """큰따옴표 안 — `$(…)` · 백틱 몸만 따옴표 밖처럼 표시하고 닫는 따옴표 다음 자리를 낸다.
    Inside double quotes only substitution bodies are live; returns the index after the closing quote."""
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
        elif ch == '"':
            return i + 1
        elif ch == "$" and text.startswith("{", i + 1):
            i = _param_end(text, i + 2)
        elif (ch == "$" and text.startswith("(", i + 1)) or ch == "`":
            opener = i + 1 if ch == "$" else i
            live[opener] = True
            end = _mark_live(text, opener + 1, live, ")" if ch == "$" else "`")
            if end < n:
                live[end] = True
            i = end + 1
        else:
            i += 1
    return n


def _brace_sequence(inner):
    """`{x..y[..n]}` 의 낱말들 또는 None — 0 으로 시작하는 쪽이 있으면 자릿수를 맞춘다.
    The words of a sequence expression, or None; zero-padded when either end starts with 0."""
    m = _BRACE_SEQUENCE.fullmatch(inner)
    if not m:
        return None
    if m.group(1) is not None:
        a, b, step = int(m.group(1)), int(m.group(2)), abs(int(m.group(3) or 1)) or 1
        padded = any(re.match(r"-?0\d", g) for g in (m.group(1), m.group(2)))
        width = max(len(m.group(1)), len(m.group(2))) if padded else 0

        def render(value):
            return str(value).zfill(width)
    else:
        a, b, step = ord(m.group(4)), ord(m.group(5)), abs(int(m.group(6) or 1)) or 1
        render = chr
    count = abs(b - a) // step + 1
    if count > _BRACE_MAX_WORDS:
        raise _BraceTooLarge
    sign = 1 if b >= a else -1
    return [render(a + sign * step * t) for t in range(count)]


def _brace_alternatives(chars, k):
    """chars[k] 의 `{` 가 여는 중괄호 식의 (갈래 글자 목록들, 닫는 자리) — 식이 아니면 (None, None).
    The alternatives of the brace expression opened at k, or (None, None) when it is not one."""
    depth, commas = 0, []
    for p in range(k, len(chars)):
        ch, alive = chars[p]
        if not alive:
            continue
        if ch == "{":
            depth += 1
        elif ch == "," and depth == 1:
            commas.append(p)
        elif ch == "}":
            depth -= 1
            if depth:
                continue
            if commas:
                bounds = [k, *commas, p]
                return [chars[a + 1:b] for a, b in zip(bounds, bounds[1:])], p
            inner = chars[k + 1:p]
            words = _brace_sequence("".join(c for c, _ in inner)) if all(a for _, a in inner) else None
            return ([[(c, False) for c in w] for w in words], p) if words else (None, None)
    return None, None


def _expand_brace_word(chars, budget):
    """한 낱말의 확장 — 첫 중괄호 식부터 왼쪽에서 오른쪽으로 곱한다(Bash 와 같다). 빈 결과는 버린다.
    One word's expansions, left to right like Bash; empty results are dropped."""
    start = 0
    while True:
        k = next((p for p in range(start, len(chars)) if chars[p] == ("{", True)), None)
        if k is None:
            return [chars]
        alts, end = _brace_alternatives(chars, k)
        if alts is not None:
            break
        start = k + 1
    budget[0] -= len(alts) - 1
    if budget[0] < 0:
        raise _BraceTooLarge
    out = []
    for alt in alts:
        out.extend(_expand_brace_word(chars[:k] + alt + chars[end + 1:], budget))
    return [w for w in out if w]


def _brace_expanded(text, depth=0):
    """Bash 의 중괄호 확장을 명령 글자에 한 결과 — 따옴표는 조각에 그대로 남는다. 상한 · 깊이를 넘으면 None(막는 쪽).
    치환 몸은 먼저 따로 펼치고(제 셸에서 펼쳐진다), 바깥 낱말에서는 끊는 글자도 중괄호도 아닌 불투명한 글자로 둔다 — Bash 가
    치환을 건너뛰고 바깥 중괄호를 펼치듯 `a$(b){c,d}` 는 `a$(b)c a$(b)d` 다(Cursor #1995).
    The command text after Bash brace expansion; substitution bodies first, then opaque in the outer word."""
    if "{" not in text:
        return text
    if depth > _SUBSTITUTION_MAX_DEPTH:
        return None
    spans = _substitutions(text)
    if spans:
        pieces, pos = [], 0
        for start, _end, body, _kind in spans:
            inner = _brace_expanded(body, depth + 1)
            if inner is None:
                return None
            opened = start + (1 if text[start] == "`" else 2)
            pieces += [text[pos:opened], inner]
            pos = opened + len(body)
        pieces.append(text[pos:])
        text = "".join(pieces)
        spans = _substitutions(text)
    live = [False] * len(text)
    _mark_live(text, 0, live)
    for start, end, _body, _kind in spans:
        live[start:end] = [False] * (end - start)
    out, i, n, budget = [], 0, len(text), [_BRACE_MAX_WORDS - 1]  # 펼쳐 늘어난 낱말 수 / words added
    try:
        while i < n:
            if live[i] and text[i] in _BRACE_BREAKS:
                out.append(text[i])
                i += 1
                continue
            j = i
            while j < n and not (live[j] and text[j] in _BRACE_BREAKS):
                j += 1
            words = _expand_brace_word(list(zip(text[i:j], live[i:j])), budget)
            out.append(" ".join("".join(c for c, _ in w) for w in words))
            i = j
    except _BraceTooLarge:
        return None
    expanded = "".join(out)
    return expanded if len(expanded) <= _BRACE_MAX_CHARS else None


def _brace_segments(command, segments):
    """중괄호를 펼친 명령의 세그먼트와 세그먼트마다 펼친 꼴 — 원래 세그먼트에 없는 것만. 상한을 넘으면 None.
    명령 전체로도 펼친다 — 따옴표를 못 믿어 무조건 나눈 세그먼트는 따옴표 짝이 깨져 있을 수 있다.
    Segments of the brace-expanded command plus each segment expanded alone; None over the cap."""
    whole = _brace_expanded(command)
    if whole is None:
        return None
    extra = _all_segments(whole) if whole != command else []
    for segment in segments:
        flat = _brace_expanded(segment)
        if flat is None:
            return None
        extra.append(flat)
    known = set(segments)
    return [s for s in dict.fromkeys(extra) if s not in known]


# 인자를 이름으로만 쓰는 명령 — 치환이 낸 이름을 받아도 내용을 내지 않는다(그 이름은 출력으로 흘러갈 수 있다).
# Commands that use their arguments as names only; the names may still flow on through their output.
_NAME_ARGUMENT_HEADS = frozenset({"echo", "printf", "ls", "wc", "du", "stat", "test", "[", "basename", "dirname",
                                  "realpath", "readlink", "chmod", "chown", "chgrp", "touch", "rm", "rmdir", "mkdir",
                                  "export", "local", "declare", "readonly", "typeset"})
# 대입값 자리(`X=$(find .)` · `A=1 X="$(…)"`) — 치환이 낸 이름은 변수에 담길 뿐 명령의 인자가 아니다.
# The value slot of an assignment: the names land in a variable, not in any argument.
_ASSIGNMENT_VALUE_SLOT = re.compile(r"\s*(?:[A-Za-z_][A-Za-z0-9_]*\+?=\S*\s+)*[A-Za-z_][A-Za-z0-9_]*\+?=\"?")
_SUBSTITUTION_READ = ("치환 → 내용 읽기 — 치환이 낸 이름의 .env 까지 읽는다", _SAFE_SEARCH)
_SUBSTITUTION_MAX_DEPTH = 4  # 겹친 치환을 따라가는 깊이 — 넘으면 막는다 / nesting depth followed; deeper is denied


# 뒤에 오는 낱말이 명령인 셸 키워드 — `do echo "$(…)"` 의 명령은 echo 다. `for` 는 넣지 않는다(`for f in $(ls -A)` 의 이름은
# 고리 몸이 읽는다 — 읽는 명령으로 본다). Shell keywords followed by the real command; `for` stays a reader.
_SHELL_KEYWORDS = frozenset({"do", "then", "else", "elif", "if", "while", "until", "!"})


def _stage_head(stage):
    """단계의 명령 — 앞의 셸 키워드를 건너뛴다 / the command of a stage past leading shell keywords."""
    head, words = _command_words(stage)
    while head in _SHELL_KEYWORDS and words:
        head, words = words[0].replace("\\", "/").rsplit("/", 1)[-1].lower(), words[1:]
    return head


def _counts_only(body):
    """치환 몸의 마지막 단계가 표준입력의 개수만 내는가(`find … | wc -l`) — 이름이 아니라 숫자가 넘어간다.
    Does the body end in a stdin count-only stage? A number, not names, is handed over."""
    last = _split_stages(body)[-1]
    return bool(_WC_COUNT_ONLY.fullmatch(last) or _COUNT_ONLY_GREP_STAGE.fullmatch(last))


def _substitutions(stage):
    """단계 안 치환의 (시작, 끝, 몸, 갈래) — 홑따옴표 밖의 `$(…)` · 백틱(갈래 "args")과 `<(…)`(갈래 "file").
    Substitutions in a stage outside single quotes: `$(…)` and backticks ("args"), `<(…)` ("file")."""
    found, i, n, double = [], 0, len(stage), False
    while i < n:
        ch = stage[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "'" and not double:
            end = stage.find("'", i + 1)
            i = n if end < 0 else end + 1
            continue
        if ch == '"':
            double = not double
        elif ch == "`":
            end = i + 1
            while end < n and stage[end] != "`":
                end += 2 if stage[end] == "\\" else 1
            end = min(end, n)
            found.append((i, min(end + 1, n), stage[i + 1:end], "args"))
            i = end + 1
            continue
        elif ch in "$<" and stage.startswith("(", i + 1) and not (ch == "<" and double):
            # 몸의 끝은 운영 감사의 끝 찾기로 — 몸 속 따옴표 · 이스케이프 · 주석 · case 갈래의 괄호는 세지 않는다(Cursor #1995)
            # the body ends where the audit's quote-aware end finder says
            j, closed = _audit_paren_end(stage, i + 2, "\\")
            found.append((i, j, stage[i + 2:j - 1 if closed else j], "args" if ch == "$" else "file"))
            i = j
            continue
        i += 1
    return found


def _split_outside_substitutions(text, split):
    """split 으로 나누되 치환 몸 안의 구분자에서는 나누지 않는다 — 치환 자리를 같은 길이로 가려 나눈 뒤 원래 글자로 되돌린다.
    Split with substitution bodies masked, so a separator inside `$(…)` does not cut the outer command."""
    spans = _substitutions(text)
    if not spans:
        return split(text)
    masked = list(text)
    for start, end, _body, _kind in spans:
        masked[start:end] = "_" * (end - start)
    masked = "".join(masked)
    pieces, pos = [], 0
    for piece in split(masked):
        at = masked.find(piece, pos)
        if at < 0:
            return split(text)
        pieces.append(text[at:at + len(piece)])
        pos = at + len(piece)
    return pieces


def _substitution_reads(segment, depth=0, scan=None):
    """치환이 넘기는 이름을 다른 명령이 읽는가 — 파이프로 다시 써서 같은 판정을 받는다(N06-b).
    - 인자 자리 `$(B)` · 백틱: `B | xargs <단계>` · 이름만 쓰는 명령이면 이름이 출력으로 흐르니 `B | <뒤 단계들>`.
    - 입력 리디렉션 `< <(B)` · xargs 의 `<(B)`: `B | <단계>`. 그 밖의 `<(B)` 는 나열 글자를 읽을 뿐이다.
    대입값 자리의 치환(`X=$(find .)`)은 이름을 변수에 담을 뿐 읽지 않는다. 몸의 세그먼트(`cd x && find .` · `a; find .`)는 모두
    출력을 낼 수 있어 하나씩 머리로 본다. 몸 속에 겹친 치환(`cat $(echo $(find .))`)은 다시 쓴 파이프라인의 몸 단계(scan — 앞
    단계 수)에서만 다시 찾는다 — 형제 치환은 이 층에서 이미 판정했다. 깊이가 한도를 넘으면 막는다(못 재면 막는 쪽).
    Rewrite what a substitution hands over as a pipeline and judge it; nested ones only in the body's own stages."""
    stages = _split_outside_substitutions(segment, _split_stages)
    scanned = stages[:scan] if scan else stages
    if depth > _SUBSTITUTION_MAX_DEPTH:
        return _SUBSTITUTION_READ if any(_substitutions(stage) for stage in scanned) else None
    for i, stage in enumerate(scanned):
        head = _stage_head(stage)
        rest = stages[i + 1:]
        for start, end, body, kind in _substitutions(stage):
            before, after = stage[:start], stage[end:]
            if not body.strip() or _ASSIGNMENT_VALUE_SLOT.fullmatch(before):
                continue
            for part in _split_outside_substitutions(body, _split_segments):
                if not part.strip() or _counts_only(part):
                    continue
                if kind == "file":
                    redirect = before.rstrip().endswith("<")
                    if not redirect and head != "xargs":
                        continue
                    piped = [part, (before.rstrip()[:-1] if redirect else before) + after, *rest]
                elif head in _NAME_ARGUMENT_HEADS:
                    if not rest:
                        continue
                    piped = [part, *rest]
                else:
                    piped = [part, f"xargs {before}{after}", *rest]
                joined = " | ".join(piped)
                own = len(_split_outside_substitutions(part, _split_stages))
                if _decide_bash_segment(joined) or _substitution_reads(joined, depth + 1, own):
                    return _SUBSTITUTION_READ
    return None


def _all_segments(command):
    """세그먼트 + 명령 · 프로세스 치환 안의 세그먼트. 따옴표 안의 치환(`"$(cat .env)"`)을 한 토큰으로 묶으면 안의
    읽기를 놓친다(13차 HIGH) — 그래서 치환 안 글자를 따로 떼어 같은 판정을 거친다. 괄호 짝을 세고(닫히지 않으면
    끝까지), Bash 는 백틱 치환 · `<(…)` · `>(…)` 도, PowerShell 은 `$(…)` · `@(…)` 를 본다.
    Segments plus those inside command/process substitutions, so a substitution inside quotes is judged
    as a command of its own."""
    segments = _split_segments(command)
    powershell = _CONTEXT["shell"] == "powershell"
    opener = re.compile(r"[$@]\(" if powershell else r"[$<>]\(")
    for match in opener.finditer(command):
        depth, j = 1, match.end()
        while j < len(command) and depth:
            depth += {"(": 1, ")": -1}.get(command[j], 0)
            j += 1
        segments.extend(_split_segments(command[match.end(): j - 1 if depth == 0 else j]))
    if not powershell:
        for body in re.findall(r"`([^`]*)`", command):
            segments.extend(_split_segments(body))
    return segments


_CD_HEADS = frozenset({"cd", "pushd", "set-location", "sl", "chdir"})
_UNKNOWN_CWD = "$UNKNOWN-CWD"  # `_unresolvable` 이 잡는 표지 — 뒤 판정이 막는 쪽으로 간다 / fail-closed marker


def _add_cwd(path):
    """작업 폴더 후보를 더한다 — 너무 많으면 «모름» 으로(막는 쪽) / add a cwd candidate; too many → unknown."""
    cwds = _CONTEXT["cwds"]
    if path not in cwds:
        cwds.append(path if len(cwds) < _MAX_CWDS else _UNKNOWN_CWD)


def _follow_directory_change(segment):
    """cd 를 따라 작업 폴더 후보를 늘린다 — 줄이지 않는다. 서브셸 · 조건부 · 루프 안의 cd(`(cd x; …)` · `if cd x` ·
    `do cd $d`)도 후보에 넣어, 셸이 실제로 어디서 돌든 그 폴더가 후보에 있게 한다(13차 HIGH — 서브셸 cd 를 건너뛰면
    판정이 느슨해졌다). 셸만 아는 대상(`cd $X`) · 되돌아가기(`cd -` · popd) · 어느 후보에서도 없는 폴더는 «모름» 을
    더해 뒤의 파일 시스템 판정이 막는 쪽으로 가게 한다.
    Grow (never shrink) the cwd candidates with every cd, including those in subshells, conditionals and
    loops; unknown targets add an unknown marker so later checks fail closed.

    인자를 글자로만 받는 단계(`grep -rn popd e2e` · `echo cd`)의 낱말은 디렉터리 이동이 아니다 — 건너뛴다(원장 #1940 M06
    P1-25). 그 밖의 단계는 지금처럼 어느 자리의 cd 계열이든 따른다(못 알아본 꼴은 늘리는 쪽 — 막는 쪽).
    Plain-data stages hold no directory change; every other stage keeps the conservative any-position reading."""
    stages = _split_stages(segment)
    data_stages = _data_argument_stages(stages)
    words = [w for i, stage in enumerate(stages) if i not in data_stages for w in _plain_words(stage)]
    for k, word in enumerate(words):
        name = _command_name(word)
        if name == "popd":
            _add_cwd(_UNKNOWN_CWD)
            return
        if name not in _CD_HEADS:
            continue
        rest = words[k + 1:]
        if rest and rest[0] == "-":
            _add_cwd(_UNKNOWN_CWD)
            return
        target = next((w for w in rest if not w.startswith("-")), "~")
        if _unresolvable(target):
            _add_cwd(_UNKNOWN_CWD)
            return
        found = [os.path.normpath(p) for p in _resolve_all(target) if not _unresolvable(p) and os.path.isdir(p)]
        for path in found or [_UNKNOWN_CWD]:
            _add_cwd(path)
        return


# ── 운영 접근 — 행위로 가른다 (회고 2026-11-06 원장 L02, P0) ─────────────────────────────
# 🔴 10-25 사고: 에이전트 측정 코드가 운영 컨테이너에서(`railway ssh`) 앱 워커 자격으로 돌며 세션 설정을 풀러
#    연결에 남겨 25시간 워커 쓰기를 막았다. 위임 규칙은 «SELECT 자율» 이었다 — 위험은 SQL 동사가 아니라 운영
#    런타임의 코드 실행 · 운영 변수를 쓴 실행 · 운영 상태 변경이다. 그래서 railway 는 **허용 목록**으로 본다:
#    배포 목록 · 로그 · 상태 · 지표 · 도움말만 자율, 그 밖(새 하위 명령 · 별칭 포함)은 사용자가 `!` 로 실행한다.
#    bypass 권한 모드에서는 훅의 «ask» 와 settings 의 ask 규칙이 창 없이 통과했다(11-10 실측) — 그래서 deny 만 낸다.
# Production access is judged by action. railway is an allowlist: reads only; everything else (new
# subcommands too) is run by the user with `!`. In bypass mode "ask" was auto-allowed, so only deny.
_PROD_READ_SUBCOMMANDS = frozenset({"status", "whoami", "list", "ls", "logs", "metrics", "docs", "help",
                                    "completion", "check_updates", "check-updates"})
# 두 번째 낱말까지 봐야 읽기인 명령 — 그 밖의 짝은 운영 변경이다(`railway domain` 홀로는 도메인을 새로 만든다).
# Reads only with these second words; a bare `railway domain` generates a new domain.
_PROD_READ_PAIRS = {
    "deployment": frozenset({"list", "ls"}), "deployments": frozenset({"list", "ls"}),
    "service": frozenset({"list", "ls", "status", "logs"}),
    "domain": frozenset({"list", "ls", "status"}),
    "environment": frozenset({"list", "ls"}), "env": frozenset({"list", "ls"}),
}
# 도움말 · 판 출력 — `--` 뒤는 안쪽 명령의 인자라 보지 않는다 / help and version flags (before any `--`)
_PROD_HELP_FLAGS = frozenset({"--help", "-h", "--version", "-V"})
_PROD_REASONS = {
    "ssh": "운영 컨테이너에서 코드 실행", "run": "운영 변수를 넣은 로컬 실행", "local": "운영 변수를 넣은 로컬 실행",
    "shell": "운영 변수를 넣은 셸", "dev": "운영 변수를 넣은 로컬 실행", "connect": "운영 DB 셸",
    "up": "배포", "deploy": "템플릿 배포", "redeploy": "재배포", "restart": "재시작", "down": "배포 제거",
    "agent": "Railway Agent(운영 조작 가능)",
}
# 안쪽 명령을 받는 하위 명령 — 이것들만 `--` 와 첫 위치 낱말 뒤가 안쪽 명령의 인자다
# Verbs that take an inner command; only for them do `--` and the first positional start its arguments.
_PROD_INNER_COMMAND = frozenset({"ssh", "run", "local"})
_PROD_SHELL_WRAPPERS = frozenset({"bash", "sh", "zsh", "dash", "ksh"})
_PROD_PS_WRAPPERS = frozenset({"powershell", "pwsh"})
_PROD_PKG_RUNNERS = frozenset({"npx", "bunx", "pnpx"})
# 셸 키워드 · 실행기 · PowerShell 블록 머리 — 이 뒤에서는 첫 railway 낱말부터를 호출로 본다. 재시도 루프
# (`for …; do railway redeploy; done`) · 시간 제한(`timeout 300 railway up`) · Git Bash 의 `winpty` 가 자연스러운 꼴이다.
# Shell keywords, runners and PowerShell block heads: the first railway word after them starts the call.
_PROD_SCAN_HEADS = frozenset({
    "if", "then", "else", "elif", "do", "while", "until", "!",
    "timeout", "gtimeout", "nice", "ionice", "stdbuf", "winpty", "unbuffer", "xargs", "watch", "setsid", "flock",
    "elseif", "foreach", "for", "switch", "try", "finally", "start-process", "saps", "start",
})
_PROD_MAX_DEPTH = 4
# 읽기 MCP 도구 — Railway 는 이것만 통과(허용 목록). Supabase 는 SQL · 마이그레이션 · 배포 · 브랜치 조작을 막는다
# (어느 프로젝트를 가리키는지 훅은 모른다 — DB 를 바꾸거나 SQL 을 도는 도구는 운영 DB 접근으로 본다).
# Read-only MCP tools (allowlists); the hook cannot tell which project a server points at.
# 🔴 설정 · 변수가 섞일 수 있는 읽기는 값이 없음을 사용자 `!` 로 잰 뒤에만 넣는다(원장 #1940 이관 #1917-6 · 사용자 결정
#    11-28). 로컬 서버를 CLI 내장 서버로 바꾼 뒤 다시 재지 않은 `get_service_config`(시작 명령 · 빌드 설정), staged patch
#    (`pendingWork`)를 내는 커넥터 `get-status` · `environment-status` 는 그래서 뺐다(원장 #1963 N04 P2-40 · P2-43).
# Reads that may carry settings or variables enter only after a user `!` measurement shows no values.
_PROD_RAILWAY_MCP_READS = frozenset({
    "list_deployments", "get_logs", "environment_status", "list_services", "list_projects", "list_workspaces",
    "whoami", "docs_search", "docs_fetch", "http_error_rate", "http_requests", "http_response_time",
    "service_metrics", "domain_status", "list_domains", "list_tcp_proxies",
    "get_tcp_proxy", "private_network_status", "search_templates", "authenticate", "complete_authentication",
})
# claude.ai Railway 커넥터의 하이픈 이름 읽기 — CLI 의 자율 읽기(whoami · list · logs · metrics · docs · deployment/domain
# list)와 같은 것만이다. 설정 · 변수가 섞일 수 있는 도구(`describe-service` · `get-service-config` 등)는 위와 같다.
# The claude.ai Railway connector's hyphenated reads, limited to those matching the autonomous CLI reads.
_PROD_RAILWAY_CONNECTOR_READS = frozenset({
    "list-deployments", "get-logs", "list-projects", "list-workspaces",
    "list-services", "get-service-metrics", "http-error-rate", "http-requests", "http-response-time", "search-docs",
    "fetch-docs", "list-domains", "domain-status",
})
_PROD_RAILWAY_READS = _PROD_RAILWAY_MCP_READS | _PROD_RAILWAY_CONNECTOR_READS
_PROD_SUPABASE_MCP_READS = frozenset({
    "search_docs", "list_tables", "list_extensions", "list_migrations", "get_advisors", "get_project_url",
    "get_publishable_keys", "query_logs", "list_branches", "list_edge_functions", "get_edge_function",
    "generate_typescript_types", "list_notebooks", "get_notebook", "authenticate", "complete_authentication",
})
# 감사 기록에 그대로 적어도 되는 railway 낱말 — 이 밖의 하위 명령 자리 낱말은 «?» 로 적는다(명령에서 온 글자다).
# railway words safe to write into the audit record; any other word in the subcommand slot is written as "?".
_PROD_KNOWN_WORDS = _PROD_READ_SUBCOMMANDS | frozenset(_PROD_READ_PAIRS) | frozenset(_PROD_REASONS) | _VARIABLE_ALIASES
# python 으로 돌리면 운영에 닿는 리포 스크립트 → 감사 기록의 채널 이름. 정책이 에이전트에게 허용한 것(관측 역할 DB 읽기 ·
# 조건부 재배포 · 배포 설정 읽기)과, 사용자 몫인 것(관측 역할 설정 · 백필 — 막는 판정은 `_user_only_script`) · 운영 측정을
# 함께 둔다. 인자(SQL · 호스트 · 서비스 이름)는 채널에 넣지 않고 아래 고정 플래그만 붙인다.
# Repo scripts that reach production when run by python; only the fixed flags below are appended, never arguments.
_PROD_CHANNEL_SCRIPTS = {"observe_db.py": "observe_db", "railway_redeploy.py": "railway_redeploy",
                         "railway_config.py": "railway_config", "observer_setup.py": "observer_setup",
                         "backfill_repository_user_id.py": "backfill_repository_user_id",
                         "perf_measure.py": "perf_measure", "verify_deploy.py": "verify_deploy"}
_PROD_SCRIPT_FLAGS = ("--check", "--restart", "--log-errors", "--apply", "--audit", "--prod-only")
# 값을 받는 python 인터프리터 옵션 — 그 값(`-X utf8` 의 utf8)은 스크립트 이름이 아니다 / interpreter options taking a value
_PYTHON_VALUE_OPTIONS = ("-X", "-W")
_PYTHON_HEAD = re.compile(r"py|python(?:3(?:\.\d+)?)?")
_PROD_SAFE_READS = "railway deployment list --json · railway logs <id> · railway status · railway metrics"
_PROD_SAFE_REDEPLOY = "py -3 scripts/railway_redeploy.py [--restart]"
_PROD_SAFE_DB_READ = 'py -3 scripts/observe_db.py "SELECT ..."'


def _prod_variable_writes(args):
    """`railway variable …` 인자가 쓰기(설정 · 삭제)인가 — 값을 받는 옵션의 값은 하위 명령이 아니다.
    Do these `railway variable` arguments write? Values of value-taking options are not subcommands."""
    k, sub = 1, None
    while k < len(args):
        tok = args[k]
        name = tok.split("=", 1)[0] if tok.startswith("--") else tok
        if name in _VARIABLE_SET_OPTIONS:
            return True
        if name in _VARIABLE_VALUE_OPTIONS:
            k += 1 if "=" in tok else 2
            continue
        if tok == "--":
            break
        if sub is None and not tok.startswith("-"):
            sub = tok.lower()
        k += 1
    return sub in _VARIABLE_WRITE_SUBCOMMANDS


# 값을 받는 옵션 — 그 값은 위치 낱말이 아니다(Grok 3차 반례: `railway domain --port 3000 list` 는 읽기).
# 모르는 값 옵션은 막는 쪽으로 틀린다(읽기가 막혀 사용자가 돌린다).
# Value-taking options; an unknown one errs toward denying a read, never toward allowing a change.
_PROD_VALUE_OPTIONS = _VARIABLE_VALUE_OPTIONS | {"--port"}


def _prod_head(head):
    """Windows 실행 파일 이름(.cmd · .ps1 · .bat)을 뗀다 — `npm.cmd exec …` 도 npm 이다(Grok 3차 반례).
    Strip Windows shim extensions so npm.cmd is npm."""
    for ext in (".cmd", ".ps1", ".bat"):
        if head.endswith(ext):
            return head[: -len(ext)]
    return head


def _prod_positionals(tokens):
    """위치 낱말의 자리 — 옵션과, 값을 받는 옵션(`-s api`)의 값은 뺀다 / positions of positional words."""
    out, k = [], 0
    while k < len(tokens):
        tok = tokens[k]
        if tok.split("=", 1)[0] in _PROD_VALUE_OPTIONS:
            k += 1 if "=" in tok else 2
            continue
        if not tok.startswith("-"):
            out.append(k)
        k += 1
    return out


def _prod_classify(args, channels=None):
    """railway 인자 → None(읽기 · 도움말) 또는 운영 접근 사유 / None for reads and help, else the reason.
    🔴 Grok 반례(11-11) 세 가지를 막는다: 하위 명령 앞 `--` 는 옵션 끝일 뿐이다(`railway -- redeploy` 도 재배포),
    안쪽 명령의 `--version` 은 railway 의 도움말이 아니다(`railway ssh node --version` 은 운영에서 node 를 돈다),
    `-s api` 같은 옵션 값은 둘째 낱말이 아니다(`railway domain -s api list` 는 읽기).
    channels 를 주면 허용한 호출의 채널(`railway logs` 처럼 고정 어휘만 — 인자는 넣지 않는다)을 거기 더한다(감사 기록).
    Grok counterexamples: a leading `--` only ends options; the inner command's --version is not railway's;
    option values are not the second word. With channels, the allowed call's static channel is appended."""

    def allow(*words):
        # 도움말은 운영에 닿지 않는다 — 감사 기록에 올리지 않는다(교차 검토: 다른 명령의 인자인 `railway` 가 «도움말» 로 남았다)
        # help never reaches production, so it is not audited
        if channels is not None and "help" not in words:
            channels.append(" ".join(("railway", *words)))
        return None

    k, lead = 0, []
    while k < len(args) and args[k].startswith("-"):
        lead.append(args[k])
        k += 2 if args[k] in _PROD_VALUE_OPTIONS else 1
    if any(word in _PROD_HELP_FLAGS for word in lead):
        return allow("help")
    if k >= len(args):
        return allow("help")  # `railway` 홀로 · 옵션만 = 도움말 / bare railway prints help
    sub = args[k].lower()
    rest = args[k + 1:]
    if sub in _PROD_INNER_COMMAND:
        # 안쪽 명령을 받는 하위 명령 — `--` 다음과 첫 위치 낱말부터는 안쪽 명령의 인자다(그 `--version` 은 node 것)
        # verbs that take an inner command: after `--` or the first positional word, arguments belong to it
        rest = rest[:rest.index("--")] if "--" in rest else rest
        positions = _prod_positionals(rest)
        help_zone = rest[:positions[0]] if positions else rest
    else:
        # 그 밖의 `--` 는 옵션 끝일 뿐이고 `--help` 는 어디 있든 도움말이다(Grok 재판정 반례 — `railway service -- status`
        # 는 읽기, `railway variable set --help` 는 도움말) / elsewhere `--` only ends options and --help anywhere is help
        rest = [word for word in rest if word != "--"]
        positions = _prod_positionals(rest)
        help_zone = rest
    if any(word in _PROD_HELP_FLAGS for word in help_zone):
        return allow(sub if sub in _PROD_KNOWN_WORDS else "?", "help")
    if sub in _PROD_READ_SUBCOMMANDS:
        return allow(sub)
    if sub in _VARIABLE_ALIASES:
        return f"railway {sub} — 서비스 변수 변경" if _prod_variable_writes(args[k:]) else allow("variables")
    pair = _PROD_READ_PAIRS.get(sub)
    if pair is not None:
        second = rest[positions[0]].lower() if positions else ""
        return allow(sub, second) if second in pair else f"railway {sub} {second}".rstrip() + " — 운영 상태 변경"
    return f"railway {sub} — {_PROD_REASONS.get(sub, '운영 접근(허용 목록 밖)')}"


def _prod_script_channel(head, rest):
    """python 으로 돌린 운영 채널 스크립트의 감사 채널(`observe_db` · `railway_redeploy --check` …) — 아니면 None.
    스크립트 파일을 읽기만 하는 명령(`cat scripts/observe_db.py`)은 python 이 아니라 해당하지 않는다. 인자(SQL)는 넣지 않는다.
    The audit channel of a production-channel script run by python, or None; arguments are never included."""
    if not _PYTHON_HEAD.fullmatch(head):
        return None
    k = 0
    while k < len(rest) and rest[k].startswith("-") and not _PYTHON_RUN_FLAG.fullmatch(rest[k]):
        # `py -3` · `python -u` 의 인터프리터 옵션 — `-X utf8` · `-W ignore` 는 값까지(교차 검토: utf8 을 스크립트로 읽었다)
        # interpreter options; -X / -W take a value
        k += 2 if rest[k] in _PYTHON_VALUE_OPTIONS else 1
    run = _PYTHON_RUN_FLAG.fullmatch(rest[k]) if k < len(rest) else None
    if run and run.group(1) == "m" and (run.group(2) or k + 1 < len(rest)):
        # `python -m scripts.observe_db` · `-um` · 붙여 쓴 `-mscripts.observe_db` / attached module name
        module, args = (run.group(2), rest[k + 1:]) if run.group(2) else (rest[k + 1], rest[k + 2:])
        name = module.rsplit(".", 1)[-1] + ".py"
    elif k < len(rest) and not run:
        name, args = rest[k].replace("\\", "/").rsplit("/", 1)[-1].lower(), rest[k + 1:]
    else:
        return None  # 인터프리터만 · `-c` 의 글자 코드는 스크립트가 아니다 / no script (bare interpreter or -c code)
    channel = _PROD_CHANNEL_SCRIPTS.get(name)
    if channel is None:
        return None
    flags = _prod_script_flags(args, channel)
    if "--help" in flags:
        return None  # 도움말(`-h` 포함)은 운영에 닿지 않는다 — 감사 기록에 올리지 않는다 / help never reaches production
    if channel == "perf_measure" and "--local-only" in flags:
        return None  # 로컬만 잰다 — 운영에 닿지 않는다 / local only
    return " ".join([channel, *(flag for flag in _PROD_SCRIPT_FLAGS if flag in flags)])


def _prod_script_flags(args, channel):
    """인자 가운데 그 스크립트의 긴 옵션 — argparse 는 줄인 긴 옵션(`--rest` = `--restart` · `--he` = `--help`)을 그 스크립트의
    옵션으로 푼다(`--a` 는 backfill 에서 `--apply` 다 — 여섯 스크립트를 한 어휘로 풀면 `--audit` 와 겹쳐 빠졌다 · 워크플로 패스
    wf_f44bc84a-458). 한 옵션으로만 풀리는 앞부분은 그 옵션으로 센다. `-h` 는 `--help` 다.
    The script's long options present, resolving argparse abbreviations against that script's own options."""
    vocabulary = (*_PROD_SCRIPT_OPTIONS[channel], "--help")
    found = set()
    for arg in args:
        name = arg.split("=", 1)[0]
        if name == "-h":
            found.add("--help")
        elif name in vocabulary:
            found.add(name)
        elif name.startswith("--") and len(name) > 2:
            matches = [flag for flag in vocabulary if flag.startswith(name)]
            if len(matches) == 1:
                found.add(matches[0])
    return found


# 값 없는 짧은 옵션 묶음의 끝이 `-m`(모듈) · `-c`(글자 코드)인 인터프리터 옵션(`-um` · `-Bc` · 붙여 쓴 `-mscripts.x`) —
# 값을 받는 `-X` · `-W` 는 묶음에 들지 않는다 / clustered no-value flags ending in -m / -c, a value may be attached
_PYTHON_RUN_FLAG = re.compile(r"-[bBdEhiIOPqRsSuvVx]*([mc])(.*)")
# 스크립트마다의 긴 옵션 — argparse 는 그 스크립트의 옵션으로 줄임을 푼다. 시험이 각 스크립트의 argparse 와 대조한다.
# Each script's argparse long options; a test checks this table against the scripts.
_PROD_SCRIPT_OPTIONS = {
    "observe_db": ("--audit", "--max-rows"), "railway_redeploy": ("--restart", "--check", "--log-errors"),
    "railway_config": ("--environment",), "observer_setup": ("--host", "--ref"),
    "backfill_repository_user_id": ("--apply",), "perf_measure": ("--local-only", "--prod-only"),
    "verify_deploy": ("--wait-minutes", "--watch"),
}


def _prod_railway_args(head, rest):
    """railway 호출이면 그 인자(npx @railway/cli 포함), 아니면 None.
    The railway arguments when this stage invokes railway (npx @railway/cli included), else None."""
    if _is_railway(head):
        return rest
    # `pnpm dlx` · `yarn dlx` · `npm exec` · `npm x` 도 패키지 실행기다(Grok 재판정 반례 — `npm exec @railway/cli up`)
    # package runner subcommands too (Grok re-judgment counterexample: npm exec @railway/cli up)
    runner_sub = bool(head in ("pnpm", "yarn", "npm") and rest and rest[0] in ("dlx", "exec", "x"))
    words = rest[1:] if runner_sub else rest
    if head in _PROD_PKG_RUNNERS or runner_sub:
        k = 0
        while k < len(words) and words[k].startswith("-"):
            # `-p/--package <pkg>` 의 값은 실행할 명령이 아니다 — `npx -p @railway/cli railway up` 은 railway 를 돈다
            # the value of -p/--package is not the command (Grok counterexample: npx --package=@railway/cli railway up)
            k += 2 if words[k] in ("-p", "--package") else 1
        if k < len(words) and (words[k] == "@railway/cli" or words[k].startswith("@railway/cli@")):
            return words[k + 1:]
        if k < len(words) and _is_railway(words[k]):
            return words[k + 1:]
    return None


def _prod_shell_scan(rest):
    """셸 래퍼 인자 → (안쪽 `-c` 명령 또는 None, stdin 을 명령으로 읽는가). unwrap 과 stdin 판정이 같은 해석을 쓴다.
    - 값을 받는 옵션(`-o pipefail` · 묶음 `-eo pipefail` · `-O extglob` · `+o posix` · `--rcfile x`)의 값은 스크립트가 아니다.
    - `-s` 는 위치 인자가 있어도 stdin 을 읽고, 스크립트 자리의 `-` · `/dev/stdin` 도 stdin 이다.
    - `<<<` 는 글자를 명령으로 먹인다(자동 보안 리뷰 11-11 두 차례).
    Shell wrapper arguments → (inline -c command or None, reads stdin?), shared by unwrap and the stdin check."""
    k, from_stdin = 0, False
    while k < len(rest):
        word = rest[k]
        if word.startswith("<<<"):
            return (word[3:] or (rest[k + 1] if k + 1 < len(rest) else None)), False
        if word in ("--rcfile", "--init-file"):
            k += 2
            continue
        if word.startswith("--"):
            k += 1
            continue
        if word[:1] in ("-", "+") and len(word) > 1:
            flags = word[1:]
            if word[0] == "-" and "c" in flags:
                return (rest[k + 1] if k + 1 < len(rest) else None), False
            from_stdin = from_stdin or (word[0] == "-" and "s" in flags)
            k += 2 if ("o" in flags or "O" in flags) else 1
            continue
        # 첫 위치 인자 — 스크립트 파일(글자 훅 밖)이거나 `-s` 뒤의 위치 매개변수
        # the first positional: a script file (beyond a text hook) or positional parameters after -s
        return None, from_stdin or word in ("-", "/dev/stdin")
    return None, True


def _prod_unwrap(head, rest):
    """알려진 래퍼 안쪽의 명령 글자 — 셸 `-c` · `cmd /c` · PowerShell `-Command` · `env`. 없으면 None.
    The command text inside a known wrapper (shell -c, cmd /c, PowerShell -Command, env), or None."""
    if head in _PROD_SHELL_WRAPPERS:
        return _prod_shell_scan(rest)[0]
    if head == "cmd":
        for k, word in enumerate(rest):
            if word.lower() in ("/c", "/k", "/r"):
                return " ".join(rest[k + 1:])
        return None
    if head in _PROD_PS_WRAPPERS:
        for k, word in enumerate(rest):
            if word.lower() in ("-command", "-c", "-commandwithargs", "-cwa"):
                return " ".join(rest[k + 1:])
        return None
    if head == "env":
        k = 0
        while k < len(rest) and (rest[k].startswith("-") or _ASSIGNMENT.fullmatch(rest[k])):
            word = rest[k]
            # `-S` · `--split-string` 의 값은 실행할 명령 한 줄이다 / the value of -S is the command line itself
            if word in ("-S", "--split-string"):
                return rest[k + 1] if k + 1 < len(rest) else None
            if word.startswith("--split-string="):
                return word.split("=", 1)[1]
            if word.startswith("-S") and len(word) > 2:
                return word[2:]
            k += 2 if word in ("-u", "--unset", "-C", "--chdir") else 1
        return " ".join(shlex.quote(word) for word in rest[k:]) if k < len(rest) else None
    if head in ("invoke-expression", "iex"):
        return " ".join(rest) or None
    return None


# heredoc 연산자 — 구분자가 따옴표로 싸였는지(본문이 글자인지)를 1번 묶음이 담는다
# A heredoc operator; group 1 holds the quote that makes the body literal.
_PROD_HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
_PROD_PS_HERESTRING = re.compile(r"@(['\"])[ \t]*$")


def _prod_receiver(prefix):
    """heredoc 을 받는 명령의 첫 낱말 / the head of the command that receives a heredoc."""
    segments = _split_segments(prefix) or [""]
    stages = _split_stages(segments[-1]) or [""]
    return _prod_head(_command_words(stages[-1])[0])


def _prod_runs_text(head):
    """그 명령이 받은 글자를 명령으로 실행하는가(셸 · PowerShell · cmd · iex · railway) / does it execute its text?"""
    return (head in _PROD_SHELL_WRAPPERS or head in _PROD_PS_WRAPPERS or head == "cmd"
            or head in ("invoke-expression", "iex") or _is_railway(head))


def _prod_pipes_into_runner(text):
    """뒤 파이프 단계가 글자를 실행하는 명령인가 — `cat <<'EOF' | bash` · `'@ | iex` 는 글자 heredoc 이라도 돈다
    (Grok 3차 반례 · Claude 확인). Does a later pipeline stage execute the text?"""
    return any(_prod_runs_text(_prod_head(_command_words(stage)[0])) for stage in _split_stages(text)[1:])


def _prod_reads_stdin(head, rest):
    """파이프 뒤에서 stdin 을 명령으로 읽는가 — `bash` · `sh -s` · `powershell -` · 인자 없는 `iex` · `cmd`.
    스크립트 파일을 받거나 `-c` · `-Command` 로 명령을 받으면 stdin 이 아니다(그쪽은 unwrap 이 본다).
    Does this stage read its commands from stdin? A script file or an inline -c/-Command is not stdin."""
    if head in _PROD_SHELL_WRAPPERS:
        inner, from_stdin = _prod_shell_scan(rest)
        return inner is None and from_stdin
    if head in _PROD_PS_WRAPPERS:
        lowered = [word.lower() for word in rest]
        for k, word in enumerate(lowered):
            if word in ("-file", "-f"):
                return k + 1 < len(lowered) and lowered[k + 1] == "-"  # `-File -` 는 stdin / -File - reads stdin
        for k, word in enumerate(lowered):
            if word in ("-command", "-c"):
                return k + 1 < len(lowered) and lowered[k + 1] == "-"
        return True
    if head in ("invoke-expression", "iex"):
        return not rest
    if head == "cmd":
        return not any(word.lower() in ("/c", "/k", "/r") for word in rest)
    return False


def _prod_find_heredoc(line):
    """따옴표 밖의 heredoc 연산자 — 따옴표 안의 `<<'EOF'` 는 글자다(자동 보안 리뷰 11-11: 그것을 heredoc 으로 읽으면
    다음 줄의 실제 명령이 «본문» 으로 빠진다). `<<<` 는 heredoc 이 아니다.
    The heredoc operator outside quotes (a quoted one would swallow the real commands that follow)."""
    quote, i = None, 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == quote:
                quote = None
            elif ch == "\\" and quote == '"':
                i += 1
        elif ch in "'\"":
            quote = ch
        elif ch == "\\":
            i += 1
        elif line.startswith("<<<", i):
            i += 3
            continue
        elif line.startswith("<<", i):
            match = _PROD_HEREDOC.match(line, i)
            if match:
                return match
        i += 1
    return None


def _prod_substitutions(text):
    """실제로 도는 명령 · 프로세스 치환의 몸 — Bash 는 홑따옴표 안이 글자라 빼고 백슬래시 뒤 글자를 건너뛴다.
    PowerShell 은 `$(…)` · `@(…)` 만(백틱은 이스케이프).
    Bodies of substitutions that actually run: Bash single quotes are literal and a backslash escapes the
    next character; PowerShell only has $() and @() (its backtick is an escape)."""
    powershell = _CONTEXT["shell"] == "powershell"
    openers = ("$(", "@(") if powershell else ("$(", "<(", ">(")
    bodies, i, quote = [], 0, None
    while i < len(text):
        ch = text[i]
        if quote == "'":
            quote = None if ch == "'" else quote
            i += 1
        elif ch == "'" and quote is None:
            quote = "'"
            i += 1
        elif ch == '"':
            quote = None if quote == '"' else '"'
            i += 1
        elif ch == "\\" and not powershell:
            i += 2
        elif text.startswith(openers, i):
            depth, j = 1, i + 2
            while j < len(text) and depth:
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                j += 1
            bodies.append(text[i + 2: j - 1 if depth == 0 else j])
            i = j
        elif ch == "`" and not powershell:
            end = text.find("`", i + 1)
            end = len(text) if end < 0 else end
            bodies.append(text[i + 1:end])
            i = end + 1
        else:
            i += 1
    return bodies


def _prod_without_heredoc_data(text):
    """heredoc 본문 중 «데이터» 를 뺀다 — 따옴표 구분자(`<<'EOF'`)면 본문 전체가 글자, 따옴표 없는 구분자면 치환만
    돈다(그 몸만 남긴다). 셸 · PowerShell · cmd · railway 에 먹이는 heredoc 은 본문이 실행되므로 그대로 둔다.
    Drop heredoc data: a quoted delimiter makes the body literal; an unquoted one still runs substitutions
    (only those stay). A heredoc fed to a shell, PowerShell, cmd or railway runs, so it stays whole."""
    powershell = _CONTEXT["shell"] == "powershell"
    lines = text.split("\n")
    kept, i = [], 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        i += 1
        # PowerShell here-string(`@'…'@` 글자 · `@"…"@` 는 `$(…)` 가 돈다) — 닫는 줄은 `'@` · `"@` 로 시작한다
        # PowerShell here-strings: @'…'@ is literal, @"…"@ still runs $(…); the closing line starts with '@ or "@
        here = _PROD_PS_HERESTRING.search(line) if powershell else None
        match = None if here else _prod_find_heredoc(line)
        if not here and not match:
            continue
        runs = (_prod_runs_text(_prod_receiver(line[:(here or match).start()]))
                or (match is not None and _prod_pipes_into_runner(line[match.end():])))
        body = []
        while i < len(lines) and not (lines[i].startswith(here.group(1) + "@") if here
                                      else lines[i].strip() == match.group(2)):
            body.append(lines[i])
            i += 1
        if here and i < len(lines):
            closing_rest = lines[i][2:]
            kept.append(closing_rest)  # 닫는 `'@` 뒤(파이프 등)는 명령이다 / what follows the closing '@ is a command
            runs = runs or _prod_pipes_into_runner(closing_rest)
        i += 1  # 구분자 줄 / the delimiter line
        literal = here.group(1) == "'" if here else bool(match.group(1))
        if runs:
            kept.extend(body)
        elif not literal:
            kept.extend(_prod_substitutions("\n".join(body)))
    return "\n".join(kept)


def _prod_decide_text(text, depth):
    """세그먼트 · 실제로 도는 치환 · 래퍼 안까지 railway 호출을 찾아 판정한다. heredoc 데이터와 홑따옴표 글자는
    실행이 아니라서 보지 않는다 — 처음 판은 `<<'EOF'` 본문의 백틱을 치환으로 읽어 PR 본문을 막았다(원장 R-5 부류).
    Judge every railway call in segments, substitutions that run and known wrappers; heredoc data and
    single-quoted text are not invocations (the first version blocked a PR-body heredoc)."""
    if depth > _PROD_MAX_DEPTH or not text.strip():
        return None
    text = _prod_without_heredoc_data(text)
    for body in _prod_substitutions(text):
        reason = _prod_decide_text(body, depth + 1)
        if reason:
            return reason
    for segment in _split_segments(text):
        stages = _split_stages(segment)
        for index, stage in enumerate(stages):
            head, rest = _command_words(stage)
            head = _prod_head(head)
            if not head:
                continue
            if index and _prod_reads_stdin(head, rest):
                # 앞 단계가 내보내는 글자가 이 명령의 입력이라 실행된다 — 앞 단계의 낱말을 명령으로 본다(자동 보안 리뷰
                # 11-11: `echo "railway up" | bash`). 파일을 내보내는 앞 단계(`cat x.sh | bash`)는 스크립트 파일 부류다.
                # Text from earlier stages is executed here, so judge their words as commands.
                # 낱말 하나씩과 이어 붙인 인자 전체 — `echo railway up | bash` 는 따옴표 없이 두 낱말로 넘긴다
                # each word and the joined arguments (`echo railway up | bash` passes two unquoted words)
                for earlier in stages[:index]:
                    first, more = _command_words(earlier)
                    for piece in [first, *more, " ".join(more)]:
                        reason = _prod_decide_text(piece, depth + 1)
                        if reason:
                            return reason
            args = _prod_railway_args(head, rest)
            if args is None and head in _PROD_SCAN_HEADS:
                first = next((k for k, word in enumerate(rest) if _is_railway(word)), None)
                args = rest[first + 1:] if first is not None else None
            if args is not None:
                reason = _prod_classify(args)
                if reason:
                    return reason
                continue
            inner = _prod_unwrap(head, rest)
            reason = _prod_decide_text(inner, depth + 1) if inner else None
            if reason:
                return reason
    return None


def decide_production_access(command, shell=None, channels=None):
    """명령이 운영에 닿는가 — 사유 또는 None. 세그먼트 · 명령 치환 · 알려진 래퍼 안까지 본다.
    railway 를 «언급» 만 하는 명령(`grep "railway ssh"`)은 명령 자리가 아니라 통과한다. 판정은 main 그대로의 순회
    (`_prod_decide_text`)와 명령 자리 순회(`_command_walk`) 둘 중 하나라도 막으면 막는다 — 뒤의 것이 main 순회가 놓치던
    PowerShell 대입 · 블록 · 하위 식 · 전체 경로, 시간 제한 뒤 래퍼, `cmd //c`, heredoc 받는 명령 등을 본다(원장 #1917 P1-19).
    channels(목록)를 주면 허용한 명령 안의 운영 채널 호출을 거기 더한다(감사 기록 · P2-3 ②).
    🔴 위협 모형은 credential 판정과 같다 — 정직한 세션이 칠 만한 꼴을 막는다. 스크립트 파일 안의 호출 ·
    인코딩된 명령 같은 의도적 우회는 글자 훅 밖이다(원장 R-3 부류).
    Does the command touch production? Mentions are not invocations. Same threat model as the credential
    verdict: honest shapes are covered; calls inside script files or encoded commands are out of reach."""
    if shell is not None:
        _CONTEXT["shell"] = shell
    reason = _raw_config_access(command or "") or _prod_decide_text(command or "", 0)
    if reason is None:
        # 명령 자리 순회는 판정이다 — 죽으면 main 순회처럼 main() 의 «판정 불가»(표지 있는 호출만 막음)로 간다.
        # The command-position walk is part of the verdict; a crash is unjudged, like one in main's walk.
        reason = _command_walk(command or "", 0, [] if channels is None else channels)
    if reason is None and _CONTEXT["shell"] == "bash":
        reason = _bash_reading_verdict(command or "")
    return reason


# ── 명령 자리 순회 — 위 순회(main 그대로)가 허용한 명령을 명령 자리에서 다시 본다 ──────────────────────────────
# 운영 변경 · 사용자 몫 스크립트면 사유를 돌려주고(판정 — 원장 #1917 P1-19), 허용이면 운영 채널 호출의 채널을 모은다(감사
# 기록 — P2-3 ②). main 순회는 바꾸지 않고 이것을 더하기만 한다 — main 순회를 고쳐 구멍을 막았을 때는 고칠 때마다 main 이 막던
# 꼴을 풀거나 언급을 새로 막았다(P2-3 ② 의 워크플로 적대 패스 세 번). 아래 `_audit_*` 도우미는 이 순회의 것이다.
# The command-position walk re-reads what main's walk allowed: it returns a reason for production changes and
# user-only scripts (verdict) and collects channels otherwise (audit). Main's walk is unchanged; this only adds.


def _bash_reading_verdict(command):
    """위의 두 순회가 통과시킨 명령을 heredoc 을 Bash 문법대로 읽어 다시 쓴 글로 한 번 더 본다(원장 #2119 P2-107). 더하기만 하므로
    막던 것은 그대로 막는다. CR 은 어디 있든 버리고 읽는다 — Git Bash 가 그렇게 읽는다(5.2 실측).
    Judge the command once more with its heredocs read as Bash reads them; this can only add a block."""
    if "<<" not in command and "\r" not in command:
        return None
    whole, rest, loose = _heredocs_as_bash_reads(command.replace("\r", ""))
    reason = _command_walk(whole, 0, [])
    for text in () if reason else (rest, *loose):
        reason = reason or _prod_decide_text(text, 0) or _command_walk(text, 0, [])
    return reason


_DELIMITER_PIECE = re.compile(r"""'([^'\n]*)'|"([^"\\$`\n]*)"|\\([^\n])|([^ \t\n;&|<>()'"\\$`]+)""")
# 셸이 명령을 읽는 문맥 — 나머지는 따옴표 · `${…}` · 산술 안이라 글자다 / contexts in which the shell reads commands
_CODE_CONTEXTS = ("", "(", "$(", "`", "case", "case?")
_WORD_BREAKS = " \t\n;|&()<>`"
_KEYWORDS = frozenset({"do", "then", "else", "elif", "if", "while", "until", "time", "-p", "coproc", "!"})
_EXPANSION_OPERATOR = re.compile(r"\$\{[#!]?(?:\w+|[@*?$!-])?(?:\[[^\]\n]{0,200}\])?([%#/^,]?)")
_SUBSCRIPT_ASSIGNED = re.compile(r"\[[^\n]{0,200}?\]\+?=")
_QUOTED_RUN = re.compile("[^'\"\\\\$`]+")  # 따옴표 안에서 뜻이 없는 글자들 — 한 번에 넘긴다 / plain text inside quotes
_PAREN_OR_QUOTED = re.compile(r"""\\.|'[^']*'|"(?:[^"\\]|\\.)*"|[()]""", re.S)
_PLAIN_WORD = re.compile(r"[^\s;&|()<>\"'`$\\\[]+")


class _ShellReader:
    """글자를 셸처럼 읽으며 열린 문맥(`stack`)을 따라간다. 문맥 = `'` · `$'` · `"` · 백틱 · `$(` · `(` · `{`(`${`, 작은따옴표가 글자) ·
    `{'`(`${`, 작은따옴표가 따옴표) · `A`(산술 괄호) · `S`(`$[` · 첨자) · `case?`(`case` 와 `in` 사이) · `case`.
    Follows the open shell contexts token by token."""

    def __init__(self, text: str, i: int = 0, stack: tuple[str, ...] = ()) -> None:
        self.text, self.i, self.stack = text, i, list(stack)
        self._glued = -1  # 앞 글자가 낱말의 일부면 그 다음 자리 / where a word goes on
        self._head = True  # 다음 낱말이 명령 자리인가 / is the next word at a command position?
        self._pairs: dict[int, int] | None = None

    @property
    def top(self) -> str:
        """가장 안쪽 문맥 / the innermost context."""
        return self.stack[-1] if self.stack else ""

    def starts_word(self) -> bool:
        """이 자리에서 새 낱말이 시작하는가 / does a new word start here?"""
        return self.i != self._glued and (self.i == 0 or self.text[self.i - 1] in _WORD_BREAKS)

    def in_comment(self) -> bool:
        """이 자리가 주석의 머리인가 — 따옴표 · 펼침 안의 글자는 모두 앞 글자에 붙으므로 낱말 머리가 아니다.
        Does a comment start here? Text inside quotes and expansions always continues a word."""
        return self.text[self.i] == "#" and self.starts_word()

    def step(self) -> int:
        """글자 하나(또는 여는 표시 · 주석 · 낱말)를 읽고 그 길이를 돌려준다 / read one token; return its length."""
        size, joined, self._head = self._read()
        self.i += size
        self._glued = self.i if joined else self._glued
        return size

    def _arithmetic(self, i: int) -> bool:
        """`((` 의 둘째 괄호 `i` 와 짝인 자리가 `))` 인가 — 아니면 겹친 괄호다 / else it is a nested subshell."""
        if self._pairs is None:
            self._pairs, opened = {}, []
            for found in re.finditer(r"[()]", self.text):
                if found.group() == "(":
                    opened.append(found.start())
                elif opened:
                    self._pairs[opened.pop()] = found.start()
        if i in self._pairs and self.text.startswith("))", self._pairs[i]):
            return True
        depth = 0
        for found in _PAREN_OR_QUOTED.finditer(self.text, i, i + 2000):  # 따옴표 안의 괄호를 빼고 다시 / ignoring quoted ones
            depth += {"(": 1, ")": -1}.get(found.group(), 0)
            if not depth:
                return self.text.startswith("))", found.start())
        return False

    def _read(self) -> tuple[int, bool, bool]:
        text, i, stack, top = self.text, self.i, self.stack, self.top
        ch = text[i]
        if ch == "`" and "`" in stack:  # 백틱은 안의 따옴표와 상관없이 다음 백틱에서 끝난다 / quotes inside do not hide the end
            del stack[stack.index("`"):]
            return 1, True, False
        if ch == "\\" and top != "'":
            if text[i + 1:i + 2] == "\n":  # 줄 잇기는 없는 것과 같다 / a continued line reads as if joined
                return 2, not self.starts_word(), self._head
            return 2, True, False
        if top in ("'", "$'", '"') and (run := _QUOTED_RUN.match(text, i)):
            return run.end() - i, True, False
        if top in ("'", "$'"):
            if ch == "'":
                stack.pop()
            return 1, True, False
        if ch in "$`" and (opened := self._open_expansion()):
            return opened
        if ch == '"':
            if top == '"':
                stack.pop()
            else:
                stack.append(ch)
            return 1, True, False
        if top == '"':
            return 1, True, False
        if ch == "'" and top != "{":
            stack.append(ch)
            return 1, True, False
        if top in ("{", "{'", "S", "A"):
            if ch == {"S": "]", "A": ")"}.get(top, "}"):
                stack.pop()
            elif ch == {"S": "[", "A": "("}.get(top):
                stack.append(top)
            return 1, True, False
        return self._read_code()

    def _open_expansion(self) -> tuple[int, bool, bool] | None:
        text, i, stack, top = self.text, self.i, self.stack, self.top
        if text.startswith("${", i):
            quoted = next((mark == '"' for mark in reversed(stack) if mark in ('"', "(", "$(", "`")), False)
            stack.append("{" if quoted and not _EXPANSION_OPERATOR.match(text, i).group(1) else "{'")
            return 2, True, False
        if text.startswith("$((", i) and self._arithmetic(i + 2):
            stack.extend("AA")
            return 3, True, False
        if text.startswith("$[", i):
            stack.append("S")
            return 2, True, False
        if text.startswith("$(", i) or text[i] == "`":
            stack.append("$(" if text[i] == "$" else "`")
            return 2 if text[i] == "$" else 1, False, True
        if text.startswith("$'", i) and top not in ("{", '"'):
            stack.append("$'")
            return 2, True, False
        return None

    def _read_code(self) -> tuple[int, bool, bool]:
        text, i, stack, top = self.text, self.i, self.stack, self.top
        ch, starts = text[i], self.starts_word()
        if self.in_comment():
            ends = [at for at in (text.find("\n", i), text.find("`", i) if "`" in stack else -1) if at >= 0]
            return min(ends, default=len(text)) - i, False, self._head
        if text.startswith(("<(", ">("), i):
            stack.append("$(")  # 프로세스 치환도 명령 치환처럼 닫힌다 / a process substitution closes like one
            return 2, False, True
        if text.startswith("((", i) and self._arithmetic(i + 1):
            stack.extend("AA")
            return 2, True, False
        if ch == "[" and i == self._glued and _SUBSCRIPT_ASSIGNED.match(text, i):
            stack.append("S")
            return 1, True, False
        if ch == "(":
            stack.append(ch)
        elif ch == ")" and top in ("(", "$("):
            closed = stack.pop()
            return 1, closed == "$(", closed == "("
        if ch in ";&|()\n":
            return 1, False, True
        word = _PLAIN_WORD.match(text, i) if starts else None
        if not word:
            return 1, ch not in _WORD_BREAKS, self._head and ch in " \t<>"
        return word.end() - i, True, self._after_word(word.group())

    def _after_word(self, word: str) -> bool:
        """낱말 하나를 읽은 뒤 — `case` · `in` · `esac` 로 문맥을 고치고, 다음 낱말이 명령 자리인지 돌려준다.
        Update the case context for this word; is the next word at a command position?"""
        if word == "in" and self.top == "case?":
            self.stack[-1] = "case"
            return True
        if word == "case" and self._head:
            self.stack.append("case?")
        elif word == "esac" and self._head and self.top == "case":
            self.stack.pop()
        return word == "{" or (self._head and word in _KEYWORDS)


def _heredoc_delimiter(text, i):
    """`<<` 바로 뒤 `i` 에서 (낱말 다음 자리, 구분자, 탭을 떼는가, 따옴표로 쌌는가) — 펼침이 섞이거나 낱말이 없으면 None.
    The delimiter word after `<<`, unquoted as Bash does; None when it holds an expansion or is missing."""
    dash = text.startswith("-", i)
    begin = i = re.compile(r"[ \t]*").match(text, i + dash).end()
    word, quoted = "", False
    while piece := _DELIMITER_PIECE.match(text, i):
        word += next(part for part in piece.groups() if part is not None)
        quoted = quoted or piece.group(4) is None
        i = piece.end()
    unknown = i == begin or text[i:i + 1] in ("'", '"', "\\", "$")
    return None if unknown else (i, word, dash, quoted)


def _heredoc_body(text, i, delimiter, dash, quoted, inside):
    """`i` 부터의 본문 — (본문, 다음 자리) 또는 끝을 확신할 수 없으면 None. 펼치는 본문은 줄 잇기를 먼저 푼다. inside(치환 안)면
    `EOF)` 로 붙여 쓴 줄에서도 끝난다(Bash 5.2 실측). The body and where the text resumes, or None when it never ends."""
    begin = i
    while i < len(text):
        line_at, parts, joined = i, [], True
        while joined and i <= len(text):
            stop = text.find("\n", i)
            stop = len(text) if stop < 0 else stop
            part, i = text[i:stop], stop + 1
            joined = not quoted and (len(part) - len(part.rstrip("\\"))) % 2 == 1
            parts.append(part[:-1] if joined else part)
        line = "".join(parts)
        line = line.lstrip("\t") if dash else line
        if line == delimiter:
            return text[begin:line_at], i
        if inside and line.startswith(delimiter + ")"):
            left, at = len("".join(parts)) - len(line) + len(delimiter), line_at
            for part in parts:  # 줄 잇기로 나뉜 줄에서 `)` 의 원문 자리를 찾는다 / where the `)` sits in the raw text
                if left <= len(part):
                    return text[begin:line_at], at + left
                left, at = left - len(part), at + len(part) + 2
    return None


_JOINED_LINE = re.compile(r"(?<!\\)((?:\\\\)*)\\\n")  # 펼치는 본문의 줄 잇기 / a line continuation in an expanding body


def _heredocs_as_bash_reads(command, depth=0, body=False):
    """heredoc 을 Bash 문법대로 읽어, 줄 단위로 읽는 두 순회가 헷갈리지 않게 다시 쓴다 — (본문까지 둔 글, 본문을 뺀 글, 따로 볼 글들).
    heredoc 이 아닌 `<<`(따옴표 · 주석 · 산술 · `${…}` 안)는 `__` 로, 따옴표 안의 줄바꿈과 `#` 은 `; ` 와 `_` 로, 백틱은 `$( )` 로
    바꾸고, 줄 잇기는 푼다. 한 줄의 연산자가 여럿이면 하나씩 나눠 적고, 구분자는 본문에 없는 이름으로 바꾼다. 펼치는 본문의 치환은
    따로 볼 글에 넣는다. 본문의 끝을 확신할 수 없으면 그 뒤를 모두 명령으로 두고, 본문의 따옴표가 뒤 줄을 가리지 않게 줄마다 따로도 본다.
    body 면 command 는 펼치는 본문이다 — 실제로 도는 치환만 `:` 의 인자로 남긴다(본문의 따옴표는 글자라 `don't` 가 치환을 가리지 않는다).
    Rewrite the command so the two line-based walks cannot misread its heredocs: with bodies, without them, and texts to
    judge on their own (what an expanding body runs; every later line, once a body's end is unsure).
    With `body`, the text is an expanding heredoc body: only the substitutions it runs are kept."""
    name = "HD" + "N" * depth
    while name in command:
        name += "X"
    whole, rest, loose, line, pending = [], [], [], [": "] if body else [], []
    reader = _ShellReader(command, 0, ('"',) if body else ())
    stack = reader.stack

    def written(keep=None):
        return "".join(part if isinstance(part, str) else part[0] if part is keep else " " for part in line)

    def unsure(at):
        tail = command[at:].replace("<<", "__")
        whole.append(written() + tail)
        rest.append(written() + tail)
        return "\n".join(whole), "\n".join(rest), loose + _audit_joined_lines(tail).split("\n")

    while reader.i < len(command):
        i, top, opened = reader.i, reader.top, list(stack)
        if body and len(opened) == 1 and command[i] == '"':
            reader.i += 1
            continue
        if command.startswith("<<", i) and command[i + 2:i + 3] != "<" and top in _CODE_CONTEXTS:
            found = _heredoc_delimiter(command, i + 2)
            if not found:
                return unsure(i)
            reader.i, delimiter, dash, quoted = found
            pending.append((f"<<'{name}'" if quoted else f"<<{name}", delimiter, dash, quoted, opened))
            line.append(pending[-1])
            continue
        if command.startswith("<<", i) and top in ("{", "{'", "A", "S"):
            reader.step()
            reader.step()
            line.append("__")
            continue
        size = 3 if command.startswith("<<<", i) and top in _CODE_CONTEXTS else 0
        reader.i += size
        token = command[i:i + (size or reader.step())]
        if token == "\\\n":
            continue
        if body and len(opened) == len(stack) == 1:
            line.append(" ")
            continue
        if token != "\n" or top not in _CODE_CONTEXTS:
            if token == "`":
                token = "$(" if len(stack) > len(opened) else ")"
            elif top in ("'", "$'", '"'):
                token = token.replace("\n", "; ").replace("#", "_")
            line.append(token if size else token.replace("\n", " ").replace("<<", "__"))
            continue
        rest.append(written())
        whole.extend([] if pending else [rest[-1]])
        for operator in pending:
            _mark, delimiter, dash, quoted, opened = operator
            shared = min(len(opened), len(stack))
            found = None
            if opened[:shared] == stack[:shared] and set(stack[shared:]) <= {"(", "case"} and "`" not in opened[shared:]:
                found = _heredoc_body(command, reader.i, delimiter, dash, quoted, "$(" in stack)
            if not found or ("`" in stack and "`" in found[0]):
                rest.pop()
                return unsure(reader.i - 1)
            data, reader.i = found
            runs = data if quoted else _JOINED_LINE.sub(r"\1", data)
            if depth < _PROD_MAX_DEPTH and not quoted and ("$(" in runs or "`" in runs):
                text, bare, others = _heredocs_as_bash_reads(runs, depth + 1, body=True)
                loose.extend((text, bare, *others))
            elif depth < _PROD_MAX_DEPTH and quoted and "<<" in data:
                data = _heredocs_as_bash_reads(data, depth + 1)[0] + "\n"
            whole.append(f"{written(operator)}\n{data}{name}")
        line, pending = [], []
    whole.append(written())
    rest.append(written())
    return "\n".join(whole), "\n".join(rest), loose


def _command_walk(text, depth, channels):
    """명령 자리에 선 운영 호출을 본다 — 운영 변경 · 사용자 몫 스크립트면 그 사유, 아니면 None 이고 railway 읽기 · 운영
    채널 스크립트의 채널을 channels 에 더한다. 따옴표 · 주석 · heredoc 데이터 · 정의만 한 PowerShell 블록 안에서 시작하는
    단계는 명령이 아니다. The reason for a production change at a command position, else None (channels collected)."""
    if depth > _PROD_MAX_DEPTH or not text.strip():
        return None
    foreign = []  # 다른 셸이 받는 heredoc · here-string 본문 / bodies another shell receives
    text = _audit_joined_lines(_audit_without_heredoc_data(text, foreign))
    for shell, body in foreign:
        reason = _walk_as(shell, body, depth, channels)  # 펼쳐 넣던 본문과 같은 깊이(아홉째 워크플로 패스) / same depth
        if reason:
            return reason
    mask = _audit_mask(text)
    substitutions = _audit_substitutions(text)
    for start, body in substitutions:
        if _substitution_runs(text, mask, start):
            reason = _command_walk(body, depth + 1, channels)
            if reason:
                return reason
    # 치환 · 블록 몸은 위에서 따로 걸었다 — 줄 순회에서는 같은 길이의 빈 낱말로 덮는다(`x="$(echo "a; railway status")"` 는
    # 몸 속 따옴표가 낱말 나누기(shlex)에서 바깥 따옴표를 닫아 `railway` 를 명령으로 읽었다). Blank the walked spans.
    text = _blank_arrays(_blank_tests(_blank_spans(text, substitutions, mask), mask), mask)
    offset, case_depth = 0, 0
    for line in text.split("\n"):
        line_start, offset = offset, offset + len(line) + 1
        # 구분자는 코드 자리(mask 'c')에서만 나눈다 — 줄의 `#` · 백틱이 따옴표 분할을 끄면 `bash -c "railway up; …" # 메모` 를
        # 따옴표 안에서 잘랐다(워크플로 패스 wf_f44bc84a-458). Split only at separators standing in code positions.
        for seg_at, segment in _code_split(line, line_start, mask, _segment_separators()):
            cut = _case_prefix(segment, case_depth > 0, _arm_start(line[:seg_at]))  # 패턴의 `|` 는 파이프가 아니다
            case_depth = _case_depth(segment, case_depth, mask[line_start + seg_at:line_start + seg_at + len(segment)])
            seg_at, segment = seg_at + cut, segment[cut:]
            stages = _code_split(segment, line_start + seg_at, mask, ("|&", "|"))
            for index, (stage_at, stage) in enumerate(stages):
                begin = line_start + seg_at + stage_at
                at = begin + len(stage) - len(stage.lstrip())
                if mask[at:at + 1] != "c":
                    continue
                # 단계의 주석 글자는 낱말이 아니다 — `--check  # 다음엔 --restart` 의 `--restart` 를 플래그로 세었다(넷째 패스)
                # comment characters are not words of the stage
                code = "".join(ch for ch, state in zip(stage, mask[begin:begin + len(stage)]) if state != "m")
                reason = _command_stage(code, [prior for _, prior in stages[:index]], depth, channels)
                if reason:
                    return reason
    return None


def _audit_joined_lines(text):
    """줄 잇기(Bash `\\` · PowerShell 백틱 + 줄바꿈)를 이어 한 줄로 — 다음 줄의 플래그가 그 명령의 것이다(넷째 워크플로 패스:
    `--apply` 를 다음 줄에 쓰면 채널에서 빠졌다). 이스케이프 글자가 짝수 개면 잇지 않는다.
    Join line continuations so a flag on the next line belongs to its command."""
    escape = "`" if _CONTEXT["shell"] == "powershell" else "\\"
    pattern = re.escape(escape)
    return re.sub(f"(?<!{pattern})((?:{pattern}{pattern})*){pattern}\n", lambda m: m.group(1) + " ", text)


def _blank_spans(text, substitutions, mask):
    """치환 · 블록의 몸을 같은 길이의 공백으로 덮는다 — 여는 · 닫는 글자(`$(` · `{` · `)` · `}`)와 줄바꿈은 남겨 자리와 꼴을
    맞춘다(`railway { … }` 의 `{` 가 남아야 switch 라벨로 본다). Blank each body with spaces of the same length, keeping
    the opening and closing characters and newlines so offsets and shapes stay aligned."""
    chars = list(text)
    for start, body in substitutions:
        if _STDIN_TEXT_BODY.fullmatch(body):
            continue  # `$(cat)` 은 남긴다 — 파이프 뒤 eval · bash -c 가 그 낱말로 stdin 을 돈다 / kept for the stdin check
        width = 2 if text.startswith(("$(", "<(", ">(", "@("), start) else 1
        if _argument_list_value(text, start):
            # Start-Process 인자 배열은 원소를 남긴다 — 원소가 넘길 인자다. 그 안 치환 몸만 덮고(`"$(a; railway status)"` 의 `;` 가
            # 줄을 나눴다), 여러 줄 배열은 한 줄로 잇는다(넷째 워크플로 패스) / keep the elements, blank nested bodies, join lines
            for nested, nested_body in _audit_substitutions(body):
                inner = start + width + nested + (2 if body.startswith(("$(", "<(", ">(", "@("), nested) else 1)
                chars[inner:inner + len(nested_body)] = " " * len(nested_body)
            for k in range(start + width, min(len(text), start + width + len(body))):
                if chars[k] == "\n":
                    # 따옴표 밖 줄바꿈은 원소 구분, 따옴표 안은 -Command 글자의 문장 구분이다(여섯째 워크플로 패스)
                    # outside quotes a newline separates elements; inside, it separates -Command statements
                    chars[k] = "," if mask[k:k + 1] == "c" else ";"
            continue
        for k in range(start + width, min(len(text), start + width + len(body))):
            if chars[k] != "\n":
                chars[k] = " "
    return "".join(chars)


def _substitution_runs(text, mask, start):
    """그 치환이 도는 자리인가 — 코드 자리, 또는 큰따옴표 안의 `$(` · Bash 백틱. 큰따옴표 안 `@(` · `<(` 는 글자다(워크플로
    패스 wf_150f221f-097: 커밋 메시지 속 `<(py -3 scripts/observer_setup.py)` 를 실행으로 읽었다). 정의만 한 블록 안은 b 다.
    Does the substitution at start run? In double quotes only `$(` and Bash backticks do."""
    state = mask[start:start + 1]
    if state == "c":
        return True
    backtick = text[start:start + 1] == "`" and _CONTEXT["shell"] != "powershell"
    return state == "d" and (text.startswith("$(", start) or backtick)


def _argument_list_value(text, start):
    """그 `@(` · `(` 가 PowerShell `-ArgumentList`(별칭 · 줄임 · 붙여 쓴 `:` 포함)의 값인가 — 그 배열 원소는 Start-Process 가
    넘길 인자라 읽어야 한다(셋째 워크플로 패스 wf_b8f2f206-703: `-ArgumentList @('-Command', 'railway up')` 을 놓쳤다).
    Is the array at start the value of a PowerShell -ArgumentList parameter?"""
    if _CONTEXT["shell"] != "powershell" or not text.startswith(("@(", "("), start):
        return False
    found = _PS_PARAMETER_BEFORE.search(text, max(0, start - 64), start)
    param = _ps_parameter(found.group(1) + found.group(2), _PS_START_PARAMS, _PS_START_ALIASES) if found else None
    return bool(param) and param[0] == "argumentlist"


# 바로 앞의 PowerShell 매개변수 낱말(`-ArgumentList ` · `-Args:`) / the PowerShell parameter word right before
_PS_PARAMETER_BEFORE = re.compile(r"(?<![\w-])(-[A-Za-z]+)(:?)\s*$")


def _blank_tests(text, mask):
    """Bash `[[ … ]]` 의 몸을 공백으로 덮는다 — 시험식 안의 `&&` · `||` 는 구분자가 아니고 낱말은 명령이 아니다(몸의 치환은
    위에서 따로 걸었다 · 워크플로 패스 wf_150f221f-097). 같은 줄에서 닫히지 않으면 덮지 않는다.
    Blank the bodies of Bash `[[ … ]]` tests closed on the same line."""
    if _CONTEXT["shell"] == "powershell":
        return text
    chars, i = list(text), 0
    while (start := text.find("[[", i)) >= 0:
        i = start + 2
        if mask[start:start + 1] != "c" or (start and text[start - 1] not in " \t\n;&|(!{"):
            continue
        line_end = text.find("\n", start)
        line_end = len(text) if line_end < 0 else line_end
        end = start + 2
        while (end := text.find("]]", end, line_end)) >= 0 and mask[end:end + 1] != "c":
            end += 2
        if end < 0:
            continue
        chars[start + 2:end] = " " * (end - start - 2)
        i = end + 2
    return "".join(chars)


def _blank_arrays(text, mask):
    """Bash 배열 대입의 원소를 공백으로 덮는다 — 원소는 명령이 아니다(여러 줄이어도 · 셋째 워크플로 패스 wf_b8f2f206-703:
    줄마다 놓인 원소의 스크립트 경로를 실행으로 읽었다). 여는 `(` 가 코드 자리일 때만 덮고(`NOTE="(hotfix)"` 는 글자),
    닫는 `)` 가 없으면 덮지 않는다. Blank Bash array elements, across lines, when the array opens in code."""
    if _CONTEXT["shell"] == "powershell":
        return text
    chars = list(text)
    for found in _ARRAY_OPEN.finditer(text):
        start = found.end() - 1  # 여는 `(` / the opening parenthesis
        if mask[start:start + 1] != "c":
            continue
        depth, j = 1, start + 1
        while j < len(text) and depth:
            if mask[j:j + 1] == "c":
                depth += {"(": 1, ")": -1}.get(text[j], 0)
            j += 1
        if depth:
            continue
        for k in range(start + 1, j - 1):
            if chars[k] != "\n":
                chars[k] = " "
    return "".join(chars)


def _case_prefix(segment, case_seen=False, arm_start=True):
    """Bash case 머리 · 갈래 패턴의 길이 — `case "$f" in a|b) …` 의 `|` 는 파이프가 아니라 패턴의 «또는» 이다(워크플로 패스
    wf_150f221f-097: 패턴 속 스크립트 이름을 단계 머리로 읽어 막았다). 머리 없이 패턴만 있는 세그먼트(`prod)` · `a|b)`)는 앞에서
    `case` 를 보았을 때만 갈래다 — 아니면 묶음을 닫는 `bash)` 를 패턴으로 지웠다(넷째 워크플로 패스 wf_509d2619-75b:
    `(cd x && bash) <<'EOF'` 의 받는 명령이 사라졌다). PowerShell 은 0.
    머리 없는 패턴은 갈래가 시작하는 자리(줄 처음 · `;;` · `;&` 뒤)에서만이다 — 갈래 안 `&&` 뒤의 `./x.py)` 는 묶음 끝이다.
    걷은 뒤 중첩 case 머리가 오면 이어서 걷는다(일곱째 워크플로 패스 wf_b29f7d89-996).
    The length of a Bash case head and arm pattern at the start of a segment; a bare pattern counts only after a case."""
    if _CONTEXT["shell"] == "powershell":
        return 0
    head = _AUDIT_CASE_HEAD.match(segment)
    if head is None and not (case_seen and arm_start):
        return 0
    cut = head.end() if head else 0
    pattern = _AUDIT_CASE_PATTERN.match(segment[cut:])
    cut += pattern.end() if pattern else 0
    if cut and _AUDIT_CASE_HEAD.match(segment[cut:]):
        cut += _case_prefix(segment[cut:], True)  # `db) case "$2" in prod) …` / a nested case
    return cut


def _arm_start(before):
    """그 세그먼트가 case 갈래가 시작하는 자리인가 — 앞 글자가 비었거나 `;;` · `;&` 로 끝난다(`&&` · `||` 뒤는 갈래 안이다).
    Does a segment preceded by before start a case arm?"""
    stripped = before.rstrip()
    return not stripped.strip() or stripped.endswith((";;", ";&"))


def _segment_separators():
    """명령 구분자 — PowerShell 의 `&` 는 명령 자리에서는 호출 연산자이고 그 밖에서는 배경 실행 · 문장 끝이다(PowerShell 7 —
    여덟째 워크플로 패스: `Set-Location x & py -3 scripts/…` 의 뒤 문장을 놓쳤다). 가르는 일은 `_code_split` 이 한다.
    Command separators; in PowerShell `&` is the call operator at a command position, else a statement end."""
    return ("&&", "||", ";", "&")


def _code_split(text, base, mask, separators):
    """text(전체 글의 base 자리부터)를 코드 자리(mask 'c')의 구분자에서만 나눈 (text 안 자리, 조각) 목록 — 따옴표 · 주석 ·
    이스케이프된 글자(`\\;`) 안의 구분자는 나누지 않고, 재지정의 `&`(`2>&1` · `&>`)도 구분자가 아니다.
    Split text only at separators standing in code positions (not in quotes, comments, escapes or redirections)."""
    parts, begin, i = [], 0, 0
    while i < len(text):
        sep = None
        if mask[base + i:base + i + 1] == "c":
            sep = next((each for each in separators if text.startswith(each, i)), None)
            if sep == "&" and ((i and text[i - 1] in "<>|") or text.startswith("&>", i)):
                sep = None  # 재지정 · 표준 출력과 오류를 함께 넘기는 파이프 `|&` / a redirection or the `|&` pipe
            if sep == "&" and _CONTEXT["shell"] == "powershell":
                before = text[begin:i].rstrip()
                # `( … )` · `{ … }` 몸은 따로 걷고 덮는다 — 그 안의 `&` 는 몸의 처음이다 / bodies are walked on their own
                if not before or before[-1] in "=|":
                    sep = None  # 명령 자리의 호출 연산자 / the call operator at a command position
            if sep in ("|", "|&") and (text.startswith("||", i) or (i and text[i - 1] == "|")):
                sep = None  # `||` 는 세그먼트 구분자다 / `||` separates segments
        if sep:
            parts.append((begin, text[begin:i]))
            i += len(sep)
            begin = i
        else:
            i += 1
    parts.append((begin, text[begin:]))
    return parts


def _command_stage(stage, earlier, depth, channels):
    """단계 하나 — 대입 · 호출 연산자 · case 패턴 · 훑는 머리를 벗긴 명령 자리에서 railway 호출 · 운영 채널 스크립트 · 래퍼
    안을 본다. 운영 변경 · 사용자 몫 스크립트면 사유를 돌려준다.
    One stage at its command position: the reason for a production change or a user-only script, else None."""
    raw, stage = stage, _audit_without_prefix(stage)
    if stage is None:
        # 명령이 아닌 단계(PowerShell `'x' > 파일` 같은 값 식)도 리디렉션은 쓴다 / a value expression still redirects
        return _redirect_only_change(raw)
    head, rest = _audit_peel(stage)
    if not head:
        # 블록 키워드(`foreach { … }`)는 머리가 비어도 파이프 읽기 · 리디렉션은 본다(Cursor #1988)
        # a block keyword has no head, yet its pipeline read and redirects still count
        return _pipe_reads_user_config(head, stage, earlier) or _redirect_only_change(raw)
    # xargs 를 거친 셸도 같이 본다 — 앞 단계 글자가 인자로 가도 bash 는 그 이름을 PATH 에서 찾아 돌린다(`echo railway up |
    # xargs bash` = `bash railway up` = npm 심 실행). 문법만 보는 `xargs -n1 bash -n` 은 `_audit_reads_commands` 가 뺀다.
    # a shell behind xargs counts too: bash looks its script name up on PATH
    piped = _piped_text_mode(head, rest)
    if earlier and (_audit_reads_commands(head, rest) or piped):
        # 앞 단계가 내보내는 글자를 이 명령이 돌린다 — `echo railway status | bash` · `printf '%s\\n' 'railway status' | bash` ·
        # `"railway status" | iex`. 낱말 하나씩과 이어 붙인 인자 전체를 본다. Earlier stages' text is executed here.
        for prior in earlier:
            first, more = _command_words(prior, ps_literal=True)
            joined = " ".join(more)
            # printf · `echo -e` 의 `\\n` 과 PowerShell 의 `` `n `` 은 줄바꿈이다 — 그 뒤 줄도 명령이다(셋째 워크플로 패스)
            # an escaped newline separates commands too
            for piece in dict.fromkeys([first, *more, joined, _escaped_lines(first), _escaped_lines(joined)]):
                if piped == "after-first":
                    piece = piece.split("\n", 1)[1] if "\n" in piece else ""  # 첫 줄은 eval 의 인자 / the first line is data
                if head == "cmd":
                    piece = _cmd_calls(piece)  # cmd 가 stdin 으로 받는 글자도 cmd 규칙으로(여덟째 워크플로 패스)
                reason = _walk_as(_inner_shell(head), piece, depth + 1, channels)
                if reason:
                    return reason
    reason = _pipe_reads_user_config(head, stage, earlier)  # 블록 인자(`ForEach-Object { … }`) 앞에서 / before the block return
    if reason:
        return reason
    if _CONTEXT["shell"] == "powershell" and rest[:1] and (rest[0] == "{" or rest[0].startswith("=")):
        # `이름 = 1` · `이름 =1` 해시 테이블 키, `이름 { … }` switch 라벨 — 머리가 railway 든 스크립트 이름이든 호출이 아니다
        # (워크플로 패스 wf_f44bc84a-458 · wf_b8f2f206-703) / a hashtable key or a switch label is never a call
        return None
    reason = _user_config_change(head, rest, stage) or _exec_config_change(head, rest, stage)
    if reason:
        return reason
    args = _prod_railway_args(head, rest)
    if args is not None:
        return _prod_classify(args, channels)
    if head in _PROD_CHANNEL_SCRIPTS:
        script = _prod_script_channel("python", [head, *rest])  # `./scripts/x.py` — 머리가 곧 스크립트다 / run directly
    else:
        script = _prod_script_channel(head, rest)
    if script:
        reason = _user_only_script(script)
        if reason:
            return reason
        channels.append(script)
        return None
    inner = _audit_unwrap(head, rest)
    return _walk_as(_inner_shell(head), inner, depth + 1, channels) if inner else None


# ── MCP 서버 등록 · 사용자 범위 Claude 설정 변경 · 내용 읽기 (원장 #1963 N04 P2-41 · N06 P2-85 · 12-04 사용자 결정) ────────
# `claude mcp add|remove …` 와 `~/.claude.json` 쓰기는 이 PC 의 모든 프로젝트가 쓰는 운영 접속 채널을 바꾼다 — 사용자가 `!` 로
# 한다. 서버 이름은 자유 글자라 운영 서버인지 가를 수 없어 모든 서버의 등록 변경을 막는다. 그 파일에는 MCP 서버의 env · 헤더
# 값이 실릴 수 있어 내용을 내는 읽기(cat · jq · `claude mcp get`)도 막는다 — 있는지 · 크기 같은 메타데이터와 `claude mcp list`
# 는 통과한다. 파일 도구의 쓰기는 편집 훅(`check_edit_allowed.py`)이, 읽기는 settings.json 의 Read 거부가 막는다.
# MCP registration changes, ~/.claude.json writes and content reads are the user's to run with `!`; metadata passes.
_MCP_REGISTRATION_VERBS = frozenset({"add", "add-json", "add-from-claude-desktop", "remove", "reset-project-choices"})
_CLAUDE_CONFIG_WRITE_VERBS = frozenset({"set", "add", "remove", "rm"})
# Claude Code 가 남기는 백업(`.claude.json.backup…`)도 같은 내용이다 / its backups hold the same content
_USER_CONFIG_PATH = re.compile(r"(?:^|[/\\~}:]|\$home|\$env:userprofile)\.claude\.json(?:\.backup[\w.-]*)?$", re.IGNORECASE)
# 내용을 내지 않는 머리 — 있는지 · 크기 · 해시 · 이름만 / heads that never print the file's content
_USER_CONFIG_METADATA = frozenset({
    "ls", "dir", "get-item", "gi", "get-childitem", "gci", "test-path", "test", "[", "stat", "wc", "file", "du",
    "sha256sum", "md5sum", "get-filehash",
})
_INLINE_INTERPRETERS = frozenset({"python", "python3", "py", "node", "ruby", "perl", "php", "deno", "bun"})
_REDIRECT_TOKEN = re.compile(r"[0-9&]?>{1,2}[|&]?")
_HOME_FOLDER = re.compile(r"^(?:~|\$home|\$\{home\}|\$env:(?:userprofile|home)|\$\{env:(?:userprofile|home)\}|%userprofile%"
                          r"|[a-z]:/users/[^/]+|/c/users/[^/]+|/home/[^/]+|/users/[^/]+|/root)$", re.IGNORECASE)
# 앞 단계가 고른 경로를 받아 읽는 머리 — bash 는 xargs, PowerShell 은 PSPath 를 받는 cmdlet · 항목마다 블록을 도는 cmdlet
# (Grok a6ca80da) / heads that read the path an earlier pipeline stage picked
_PIPE_PATH_READERS = frozenset({"get-content", "gc", "cat", "type", "format-hex", "fhx", "select-string", "sls",
                                "copy-item", "cpi", "copy", "cp", "move-item", "mi", "move", "mv"})
# ForEach-Object · foreach · % 블록은 `_pipe_reads_user_config` 가 단계 글자로 본다 / block forms are judged on the stage text
# 와일드카드를 대 볼 이름 — 백업은 `.claude.json.backup.<시각>` 으로도 남는다 / names a glob is matched against
_USER_CONFIG_NAME_SAMPLES = (".claude.json", ".claude.json.backup", ".claude.json.backup.0")
# 변수에 사용자 설정 경로를 담는 대입 — 뒤의 읽기는 변수만 보인다(Grok a6ca80da) / assigning the path to a variable
_USER_CONFIG_ASSIGN = re.compile(r"(?:^|[;&|(\n])\s*(?:export\s+|set\s+)?\$?[\w:]+\s*=\s*['\"]?[^\s;'\"]*\.claude\.json",
                                 re.IGNORECASE)


def _pipe_reads_user_config(head, stage, earlier):
    """파이프 앞 단계가 고른 ~/.claude.json 을 이 단계가 읽는가 — xargs 는 훑는 머리로 벗겨지므로 단계 글자로 본다.
    Does this stage read the ~/.claude.json an earlier pipeline stage picked?"""
    via_xargs = bool(re.match(r"\s*xargs\b", stage, re.IGNORECASE))
    powershell = _CONTEXT["shell"] == "powershell"
    # `foreach` · `%` 블록은 머리가 비어 나온다 — 단계 글자로 본다(Cursor #1988) / block keywords peel to no head
    via_block = powershell and bool(re.match(r"\s*(?:foreach(?:-object)?|%)(?=[\s{(]|$)", stage, re.IGNORECASE))
    if not earlier or not (via_xargs or via_block or (powershell and head in _PIPE_PATH_READERS)):
        return None
    if any(_names_user_config(w.strip("'\"")) for prior in earlier for w in prior.split()):
        return f"`{head}` 가 앞 단계가 고른 ~/.claude.json 을 읽는다 — 사용자 범위 Claude 설정 읽기(MCP 서버 env 값이 실릴 수 있다)"
    return None


def _names_user_config(word):
    """이 낱말이 ~/.claude.json(백업 포함)을 가리키는가 — 끝 와일드카드도(bash 의 `*` 는 점 파일을 고르지 않는다).
    Does this word name ~/.claude.json or its backups, globs included?"""
    if _USER_CONFIG_PATH.search(word):
        return True
    if not re.search(r"[*?\[]", word):
        return False
    folder, _, name = word.replace("\\", "/").rpartition("/")
    # 지금 폴더(`` · `.`)는 홈일 수 있다(`cd ~ && …`) — 점으로 시작하는 꼴만 / the current folder may be home
    if not (_HOME_FOLDER.match(folder) or (folder in ("", ".") and name.startswith("."))):
        return False
    if not name.startswith(".") and _CONTEXT["shell"] != "powershell":
        return False
    return any(fnmatch.fnmatchcase(n, name.lower()) for n in _USER_CONFIG_NAME_SAMPLES)


def _redirect_targets(stage):
    """단계의 (출력 대상, 입력 대상) — 따옴표 안의 `>` · `<` 는 글자다. 따옴표가 깨졌으면 기호 뒤 낱말을 대상으로 본다.
    `2>&1` 같은 fd 복제는 대상이 아니다. (output targets, input targets); a quoted `>` is text, broken quoting fails closed."""
    if _CONTEXT["shell"] == "powershell":
        stage = stage.replace("\\", "/")  # PowerShell 의 `\` 는 경로 구분자다 — 셸 이스케이프로 풀지 않는다 / a path separator
    try:
        lexer = shlex.shlex(stage, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return re.findall(r">+\|?\s*([^\s>]+)", stage), re.findall(r"(?<!<)<(?![<(])\s*([^\s<]+)", stage)
    outputs, inputs = [], []
    for k, tok in enumerate(tokens[:-1]):
        target = tokens[k + 1]
        if _REDIRECT_TOKEN.fullmatch(tok) and not (tok.endswith("&") and target.isdigit()):
            outputs.append(target)
        elif tok == "<":
            inputs.append(target)
    return outputs, inputs


def _user_config_change(head, rest, stage):
    """MCP 서버 등록 변경 · ~/.claude.json 쓰기 · 내용 읽기의 사유 — 아니면 None. 글 속 언급(커밋 메시지)은 낱말 통째가 경로일
    때만 본다. The reason for an MCP registration change, a ~/.claude.json write or content read, else None."""
    if head == "claude":
        # 전역 옵션 값(`--model haiku`)이 앞에 와도 — `mcp` · `config` 낱말을 찾아 그 뒤 첫 비옵션 낱말을 동사로 본다(Cursor #1987)
        # find the subcommand word itself; a global option value may stand before it
        words = [w.lower() for w in rest]
        for k, word in enumerate(words):
            verb = next((w for w in words[k + 1:] if not w.startswith("-")), "") if word in ("mcp", "config") else ""
            if word == "mcp" and verb in _MCP_REGISTRATION_VERBS:
                return f"claude mcp {verb} — MCP 서버 등록 변경(사용자 범위 설정)"
            if word == "mcp" and verb == "get":
                return "claude mcp get — 사용자 범위 Claude 설정 읽기(MCP 서버 env 값이 실릴 수 있다)"
            if word == "config" and verb in _CLAUDE_CONFIG_WRITE_VERBS:
                return f"claude config {verb} — 사용자 범위 Claude 설정 변경"
    outputs, inputs = _redirect_targets(stage)
    if any(".claude.json" in target.lower() for target in outputs):
        return "~/.claude.json 으로 출력 — 사용자 범위 Claude 설정 변경"
    if any(_names_user_config(target) for target in inputs):
        return f"`{head}` 가 ~/.claude.json 을 입력으로 읽는다 — 사용자 범위 Claude 설정 읽기(MCP 서버 env 값이 실릴 수 있다)"
    if head in _USER_CONFIG_METADATA:
        return None
    if any(_names_user_config(w) for w in rest):
        return f"`{head}` 가 ~/.claude.json 을 다룬다 — 사용자 범위 Claude 설정 읽기 · 변경"
    # 판 붙은 python(`python3.12`)도 — 같은 파일의 python 머리 판정을 쓴다(Cursor #1987) / versioned python heads too
    interpreter = head in _INLINE_INTERPRETERS or _PYTHON_HEAD.fullmatch(head)
    if interpreter and any(".claude.json" in w.lower() for w in rest):
        return f"`{head}` 인라인 코드가 ~/.claude.json 을 다룬다 — 사용자 범위 Claude 설정 읽기 · 변경"
    return None


# ── 실행을 정의하는 설정 쓰기 (원장 #1963 N06 P2-84 · 12-04 사용자 결정 «셸 쓰기 + 실행 값 둘 다») ────────────────────────
# git 설정 · git 훅 · pre-commit 설정 · Claude 설정은 뒤에 오는 평범한 명령(`git x` · 커밋 · 세션)이 무엇을 돌릴지 정한다 —
# 거기에 셸로 쓰면 이 훅이 못 보는 곳에서 명령이 돈다. 셸 쓰기는 목적지만 본다(읽기 · 밖으로 복사는 통과). git config ·
# `git -c` 는 실행하는 값(`!` alias · 명령을 받는 키)만 막는다. 상세는 작성자 메모.
# Shell writes into files that define what later runs, and git settings whose values execute, are the user's.
_EXEC_CONFIG_FILE = re.compile(
    r"(?:^|[/\\~}:])(?:\.git[/\\](?:worktrees[/\\][^/\\]+[/\\])?config(?:\.worktree)?|\.git[/\\]hooks(?:[/\\][^/\\]*)?"
    r"|\.gitconfig|\.config[/\\]git[/\\]config|\.pre-commit-config\.ya?ml|\.claude[/\\]settings(?:\.local)?\.json)$",
    re.IGNORECASE)
# 목적지가 폴더면 그 안에 원본 이름으로 쓴다 — `cp config .git` / a directory destination keeps the source's name
_EXEC_CONFIG_DIR = re.compile(
    r"(?:(?:^|[/\\~}:])(?:\.git|\.git[/\\]hooks|\.claude|\.config[/\\]git)|^(?:~|\$home|\$\{home\}|\$env:userprofile))"
    r"[/\\]?$", re.IGNORECASE)
# 인라인 코드 · .NET 호출 인자 안의 언급(따옴표 · 이스케이프가 붙는다) / a mention inside code text
_EXEC_CONFIG_MENTION = re.compile(
    r"\.git[/\\]+(?:worktrees[/\\]+[^/\\'\"]+[/\\]+)?config|\.git[/\\]+hooks|\.gitconfig|\.config[/\\]+git[/\\]+config"
    r"|\.pre-commit-config\.ya?ml|\.claude[/\\]+settings(?:\.local)?\.json", re.IGNORECASE)
# 셸이 펼칠 git 폴더 — 워크트리에서는 `.git` 이 파일이라 이 꼴이 정석 경로다(Grok 8387e349)
# the git dir the shell will expand to; in a linked worktree this is the canonical spelling
_REV_PARSE = r"\$\(\s*git\s+(?:-C\s+\S+\s+)?rev-parse\s+(?:--[\w-]+=\S+\s+)*"  # `--path-format=absolute` 같은 옵션
_GIT_DIR_EXPANSION = re.compile(
    _REV_PARSE + r"(?:--git-(?:common-)?dir|--absolute-git-dir)\s*\)|\$(?:env:|\{(?:env:)?)?GIT_(?:COMMON_)?DIR\}?",
    re.IGNORECASE)
_GIT_PATH_EXPANSION = re.compile(_REV_PARSE + r"--git-path\s+['\"]?([\w./-]+)['\"]?\s*\)", re.IGNORECASE)
# 명령 치환 안 글자는 단계에서 가려진다 — 쓰는 연산 뒤의 git 폴더 펼침 + config · hooks 를 원래 글자에서 본다
# substitution text is masked in stages; judge «write operator … git-dir expansion /config|/hooks» on the raw text
_WRITE_OPS = (r"(?:>{1,2}|\b(?:tee|cp|mv|install|ln|rsync|dd|truncate|set-content|add-content|out-file|copy-item"
              r"|move-item|new-item|curl|wget|invoke-webrequest|iwr)\b|\b(?:sed|perl)\b[^;&|\n]*?\s-[a-zA-Z]*i)")
# git 폴더 뒤 — config · hooks, 또는 폴더 자체가 목적지(`cp config "$(…)/"`) / config, hooks, or the folder itself
_GIT_DIR_TAIL = r"[\"']?(?:[/\\]+(?:config|hooks)\b|[/\\]*[\"']?(?=\s|$))"
_GIT_DIR_WRITE = re.compile(
    _WRITE_OPS + r"[^;&|\n]*?(?:(?:" + _GIT_DIR_EXPANSION.pattern + r")" + _GIT_DIR_TAIL
    + r"|" + _REV_PARSE + r"--git-path\s+['\"]?(?:hooks|config)\b)", re.IGNORECASE)
_PATH_ASSIGN = re.compile(r"(?:^|[;&|(\n])\s*(?:export\s+|local\s+)?\$?(\w+)\s*=\s*[\"']?([^\s;&|\"']+)", re.IGNORECASE)
_GIT_FOLDER = re.compile(r"(?:^|/)\.git(?:/hooks)?/?$", re.IGNORECASE)
_CD_INTO = re.compile(r"(?:^|[;&|(\n])\s*(?:cd|pushd|set-location|sl|chdir)\s+[\"']?([^\s;&|\"']+)", re.IGNORECASE)
_XARGS_FILE = re.compile(r"\bxargs\b[^;&|\n]*?\s(?:-a\s*|--arg-file[=\s]\s*)['\"]?([^\s;&|'\"]+)", re.IGNORECASE)
# git 폴더를 변수에 담는 대입 — 뒤의 쓰기는 그 변수만 보인다(Grok 8387e349) / assigning the git dir to a variable
_GIT_DIR_ASSIGN = re.compile(
    r"(?:^|[;&|(\n])\s*(?:export\s+|local\s+)?\$?(\w+)\s*=\s*[\"']?(?:" + _GIT_DIR_EXPANSION.pattern
    + r"|git\s+(?:-C\s+\S+\s+)?rev-parse\s+(?:--[\w-]+=\S+\s+)*--git-(?:common-)?dir)", re.IGNORECASE)
_COPY_HEADS = frozenset({"cp", "mv", "install", "ln", "rsync", "copy-item", "cpi", "copy", "move-item", "mi", "move"})
_RENAME_HEADS = frozenset({"rename-item", "rni", "ren"})
_TEE_HEADS = frozenset({"tee", "tee-object"})
_INPLACE_HEADS = frozenset({"sed", "perl"})
_DOWNLOAD_HEADS = frozenset({"curl", "wget", "invoke-webrequest", "iwr"})
_EXTRACT_HEADS = frozenset({"tar", "unzip", "expand-archive"})
_GLUED_OUTPUT = re.compile(r"-outfile[:=](.+)|--output(?:-document)?=(.+)|-[a-zA-Z]*?[oO](\S+)$", re.IGNORECASE)
_PS_WRITE_HEADS = frozenset({"set-content", "sc", "add-content", "ac", "out-file", "new-item", "ni"})
_PS_PATH_OPTIONS = frozenset({"-path", "-filepath", "-literalpath", "-pspath", "-lp", "-outfile"})
_PS_SWITCHES = frozenset({"-force", "-append", "-nonewline", "-noclobber", "-passthru", "-whatif", "-confirm",
                          "-asbytestream", "-verbose", "-debug"})
_COPY_VALUE_OPTIONS = frozenset({"-m", "-o", "-g", "-e", "--mode", "--owner", "--group"})
_INLINE_CODE_FLAGS = frozenset({"-c", "-e", "-E", "--eval", "-p", "--print", "-r"})
# 인라인 코드가 쓰는가 — 읽기만 하는 코드는 연다(Grok 8387e349 오탐) / does the inline code write? reads stay open
# `str.replace('a','b')` 는 읽기다 — 인자 하나의 `Path.replace(대상)` · `os.replace` 만 쓰기로 / only a one-argument replace moves
_INLINE_WRITE_HINT = re.compile(
    r"write|append|copy|move|rename|os\.replace|\.replace\(\s*[^,()]*\)|link|truncate|['\"][wax][bt+]*['\"]", re.IGNORECASE)
_DOTNET_FILE_CALL = re.compile(r"\[(?:system\.)?io\.file\]::(\w+)", re.IGNORECASE)
# `git -c` 의 환경 변수 꼴과 다른 설정 파일을 가리키는 변수 — 대입 접두어는 단계에서 벗겨지므로 원래 글자에서 본다
# git's environment form of `-c` and the variables that point it at another config file, judged on the raw text
_GIT_CONFIG_ENV = re.compile(
    r"(?:^|[\s;&|(`])(?:export\s+|set\s+|\$env:)?GIT_CONFIG(_PARAMETERS|_COUNT|_KEY_\d+|_VALUE_\d+|_GLOBAL|_SYSTEM)?\s*=\s*"
    r"('[^']*'|\"[^\"]*\"|[^\s;&|]*)", re.IGNORECASE)
_DOTNET_WRITE_METHODS = ("write", "append", "create", "copy", "move", "replace", "openwrite")


def _norm_target(path):
    """판정 전 경로 꼴을 맞춘다 — git 폴더 펼침은 `.git` 으로, `\\` 는 `/` 로, `//` · `/./` 는 하나로.
    Normalise a path before judging: git-dir expansions become `.git`, separators and `.` segments collapse."""
    path = _GIT_PATH_EXPANSION.sub(lambda m: ".git/" + m.group(1), path)
    path = _GIT_DIR_EXPANSION.sub(".git", path).replace("\\", "/")
    if "/../" in path or path.endswith("/.."):  # `.git/hooks/../config` 는 `.git/config` 다(Cursor #1988)
        trailing = "/" if path.endswith("/") else ""
        path = posixpath.normpath(path) + trailing
    path = re.sub(r"/{2,}", "/", path)
    return re.sub(r"(?:^|(?<=/))\./", "", path)


def _exec_config_target(path):
    """이 목적지가 실행을 정의하는 파일인가 / is this destination an execution-defining file?"""
    return bool(path) and bool(_EXEC_CONFIG_FILE.search(_norm_target(path)))


def _is_folder_destination(target):
    """폴더로 읽는 목적지 — 실행 설정 폴더 · 홈 · 지금 폴더 · `/` 로 끝남 / a destination read as a folder."""
    norm = _norm_target(target)
    return bool(_EXEC_CONFIG_DIR.search(norm)) or not norm.strip(".") or norm.endswith("/")  # ``·`.`·`..`


def _join_source_names(target, sources):
    """폴더 목적지 안에 원본 이름으로 / the paths a folder destination receives under the sources' names."""
    base = _norm_target(target).rstrip("/")
    names = [re.split(r"[/\\]", src.rstrip("/\\"))[-1] for src in sources]
    if not names:
        return [target]
    return names if not base.strip(".") else [base + "/" + name for name in names]


def _copy_destinations(rest, head=""):
    """복사 · 이동 · 링크의 실제 목적지들 — `-t`/`-Destination` 값이나 마지막 위치 인자, 폴더면 그 안의 원본 이름.
    The effective destinations of a copy/move/link: the target option or the last positional, joined if a folder."""
    positional, target, k = [], None, 0
    # `-t <폴더>` 는 coreutils 의 것 — rsync 의 `-t` 는 시각 보존이다(Cursor #1988) / rsync's -t preserves times
    target_short = head != "rsync"
    while k < len(rest):
        word, low = rest[k], rest[k].lower()
        # 묶은 짧은 플래그 끝의 `t` 도(`cp -rt <폴더> …`) / a clustered short flag ending in t takes the folder too
        clustered_t = target_short and re.fullmatch(r"-[a-zA-Z]*t", word)
        if (low in ("--target-directory", "-destination") or clustered_t) and k + 1 < len(rest):
            target = rest[k + 1]
            k += 2
            continue
        if low in ("-path", "-literalpath") and k + 1 < len(rest):
            positional.insert(0, rest[k + 1])  # PowerShell 원본 — 이름을 잃지 않는다(Grok 8387e349) / the source
            k += 2
            continue
        if low.startswith("--target-directory="):
            target = word.split("=", 1)[1]
        elif low in _COPY_VALUE_OPTIONS:
            k += 2
            continue
        elif not word.startswith("-"):
            positional.append(word)
        k += 1
    if target is None:
        if len(positional) < 2:
            return positional  # 인자 하나면 그 이름으로 지금 폴더에 — 목적지 자체로 본다 / one argument: judge it as is
        target, positional = positional[-1], positional[:-1]
    if _is_folder_destination(target):
        return _join_source_names(target, positional)
    return [target]


def _rename_destinations(rest):
    """이름 바꾸기의 결과 경로 — 새 이름이 경로가 아니면 원본 폴더 안 / where a rename lands: the source's folder."""
    source, new, positional, k = None, None, [], 0
    while k < len(rest):
        low = rest[k].lower()
        if low in ("-path", "-literalpath") and k + 1 < len(rest):
            source, k = rest[k + 1], k + 2
            continue
        if low == "-newname" and k + 1 < len(rest):
            new, k = rest[k + 1], k + 2
            continue
        if not low.startswith("-"):
            positional.append(rest[k])
        k += 1
    source = source or (positional.pop(0) if positional else "")
    new = new or (positional[0] if positional else "")
    if not new or re.search(r"[/\\]", new):
        return [new]
    folder = re.split(r"[/\\]", source)[:-1]
    return ["/".join([*folder, new])]


def _extract_folders(head, rest):
    """압축 풀기의 대상 폴더 — tar `-C`/`--directory`(풀 때) · unzip `-d` · Expand-Archive `-DestinationPath`.
    The folder an archive is extracted into."""
    # 풀기 표지는 `-` 묶음이나 첫 낱말(옛 꼴 `tar xf`)에만 — 파일 이름의 x 가 아니다 · `-c` 는 묶기, `-C` 가 폴더(Cursor #1988)
    # the extract flag lives in a dash cluster or the old-style first word; -c creates, -C is the folder
    extracting = any(re.fullmatch(r"-[a-zA-Z]*x[a-zA-Z]*", w) or w in ("--extract", "--get") for w in rest) or bool(
        rest and re.fullmatch(r"[a-zA-Z]*x[a-zA-Z]*", rest[0]))
    if head == "tar" and not extracting:
        return []
    option = {"tar": ("-C", "--directory"), "unzip": ("-d",), "expand-archive": ("-destinationpath",)}[head]
    folders = [rest[k + 1] for k, w in enumerate(rest[:-1]) if w in option or w.lower() in option[1:]]
    folders += [w.split("=", 1)[1] for w in rest if w.lower().startswith("--directory=")]
    return [f.rstrip("/\\") + "/" for f in folders]


def _ps_write_paths(rest):
    """PowerShell 쓰기 명령의 경로 — 경로 옵션 값, 없으면 첫 위치 인자 / the path option values, else the first positional."""
    paths, positional, k = [], [], 0
    while k < len(rest):
        low = rest[k].lower()
        if low in _PS_PATH_OPTIONS and k + 1 < len(rest):
            paths.append(rest[k + 1])
            k += 2
            continue
        if low.split(":", 1)[0] in _PS_PATH_OPTIONS and ":" in low:
            paths.append(rest[k].split(":", 1)[1])  # `-Path:값` / the colon form
            k += 1
            continue
        if low in _PS_SWITCHES or ":" in low:
            k += 1  # 값을 받지 않는 스위치(-Force · -Append …) — 뒤 낱말은 경로일 수 있다(Cursor #1988) / a switch
            continue
        if low.startswith("-") and k + 1 < len(rest) and not rest[k + 1].startswith("-"):
            k += 2  # 다른 옵션의 값(-Value · -Encoding …)은 경로가 아니다 / other options' values are not paths
            continue
        if not low.startswith("-"):
            positional.append(rest[k])
        k += 1
    return paths or positional[:1]


def _exec_config_write(head, rest, stage):
    """실행을 정의하는 파일로의 셸 쓰기 사유 — 아니면 None / the reason for a shell write into an execution-defining file."""
    outputs, _ = _redirect_targets(stage)
    targets = list(outputs)
    if head in _TEE_HEADS:
        targets += [w for w in rest if not w.startswith("-")]
    elif head in _COPY_HEADS:
        targets += _copy_destinations(rest, head)
    elif head in _RENAME_HEADS:
        targets += _rename_destinations(rest)
    elif head in _INPLACE_HEADS and any(re.fullmatch(r"-[a-z]*i\S*|--in-place\S*", w) for w in rest):
        targets += [w for w in rest if not w.startswith("-")]
    elif head == "dd":
        targets += [w[3:] for w in rest if w.lower().startswith("of=")]
    elif head == "truncate":
        targets += [w for k, w in enumerate(rest) if not w.startswith("-") and (k == 0 or rest[k - 1] not in ("-s", "-r"))]
    elif head in _DOWNLOAD_HEADS:
        for word in rest:
            if re.match(r"[a-z][\w+.-]*://", word, re.IGNORECASE):
                continue
            # 붙여 쓴 출력 플래그(`--output=` · `-o경로` · `-OutFile:`)의 값 / glued output flag values (Cursor #1988)
            glued = _GLUED_OUTPUT.match(word)
            targets.append(next(g for g in glued.groups() if g) if glued else word)
    elif head in _PS_WRITE_HEADS:
        targets += _ps_write_paths(rest)
    elif head in _EXTRACT_HEADS:
        folder = next((f for f in _extract_folders(head, rest) if _is_folder_destination(f) and
                       _EXEC_CONFIG_DIR.search(_norm_target(f).rstrip("/") or ".")), None)
        if folder:
            return f"`{head}` 가 {folder} 에 푼다 — 실행을 정의하는 설정 쓰기"
    hit = next((t for t in targets if _exec_config_target(t)), None)
    if hit:
        return f"`{head}` 가 {hit} 에 쓴다 — 실행을 정의하는 설정 쓰기"
    interpreter = head in _INLINE_INTERPRETERS or _PYTHON_HEAD.fullmatch(head)
    if interpreter:
        code = [rest[k + 1] for k, w in enumerate(rest[:-1]) if w in _INLINE_CODE_FLAGS]
        if any(_EXEC_CONFIG_MENTION.search(c) and _INLINE_WRITE_HINT.search(c) for c in code):
            return f"`{head}` 인라인 코드가 실행을 정의하는 설정 파일에 쓴다 — 실행을 정의하는 설정 쓰기"
    return None


# git 설정 중 값이 명령으로 도는 키 — 마지막 마디 / keys whose value runs as a command (last segment)
_GIT_EXEC_LAST = frozenset({
    "hookspath", "sshcommand", "editor", "pager", "fsmonitor", "askpass", "gitproxy", "external", "textconv", "driver",
    "command", "cmd", "program", "alternaterefscommand", "difffilter", "packobjectshook", "uploadpack", "receivepack",
    "defaultkeycommand", "templatedir", "tunnel", "httpd",
})
_GIT_FILTER_LAST = frozenset({"clean", "smudge", "process"})
_GIT_BOOL_VALUES = frozenset({"true", "false", "yes", "no", "on", "off", "1", "0"})  # 빈 값은 판정에서 따로 / empty apart
# 별칭이 다른 설정을 거쳐 도는 꼴 — `-c 키=값` · `--config-env`(`log -c` 의 `-c` 는 diff 옵션이다). `config` 하위 명령은
# `_git_alias_config` 가 따로 본다. An alias detouring through settings; the `config` subcommand is judged separately.
_GIT_ALIAS_REDIRECT = re.compile(r"(?:^|\s)(?:-c\s+\S+=|--config-env\S*)", re.IGNORECASE)
_GIT_GLOBAL_VALUE_OPTIONS = frozenset({"-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix",
                                       "--list-cmds", "--attr-source"})
_GIT_CONFIG_VALUE_OPTIONS = frozenset({"-f", "--file", "--blob", "--type", "--default", "--comment", "--value"})
_GIT_CONFIG_READ_FLAGS = frozenset({"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color",
                                    "--get-colorbool", "-l", "--list", "--unset", "--unset-all", "--remove-section"})
_GIT_CONFIG_READ_VERBS = frozenset({"get", "list", "unset", "remove-section"})
_GIT_CONFIG_EDIT = frozenset({"-e", "--edit", "edit", "--rename-section", "rename-section"})


def _executing_git_setting(key, value):
    """이 git 설정 값이 명령으로 도는가 / does this git setting's value run as a command?"""
    parts = key.lower().split(".")
    if len(parts) < 2:
        return False
    first, last, text = parts[0], parts[-1], value.strip()
    if first == "alias":
        # 맨 앞 `!` 는 셸 실행, `-c` · `config` 를 품은 별칭은 다른 실행 설정을 거쳐 돈다(Grok 0d49ad8b — 가운데 `!` 는 글자)
        # a leading `!` runs a shell; -c/config detour through settings; a `!` elsewhere is text
        return text.startswith("!") or bool(_GIT_ALIAS_REDIRECT.search(text)) or _git_alias_config(text)
    if text.startswith("!"):
        return True  # `submodule.*.update` 같은 다른 키의 `!` 값도 셸로 돈다 / `!` values of other keys run a shell too
    if first in ("include", "includeif") and last == "path":
        return True  # 다른 파일의 설정을 끌어온다 — 그 파일은 이 판정 밖 / pulls in settings this hook never sees
    if first in ("mergetool", "difftool", "browser") and last == "path":
        return True  # 도구 실행 파일 경로 / the tool's executable
    if first == "sendemail" and last == "smtpserver":
        return bool(re.search(r"[/\\]", text))  # 경로면 sendmail 처럼 실행한다 / a path is run like sendmail
    if not text or text.lower() in _GIT_BOOL_VALUES:
        return False
    if first == "pager" or (first == "filter" and last in _GIT_FILTER_LAST):
        return True
    if last == "helper":
        # 맨 이름(`cache --timeout=300` · `manager`)은 PATH 의 git-credential-<이름> — 경로로 부르는 프로그램만 막는다
        # a bare helper name runs git-credential-<name>; only a program named by path is denied
        return bool(re.search(r"[/\\]", text.split()[0])) if text.split() else False
    return last in _GIT_EXEC_LAST


def _git_alias_config(text):
    """`config …` 별칭이 실행하는 설정을 넣는가 — 열린 래퍼(키 없음)이거나, 키가 실행 키면 호출 때 값이 붙는다.
    Does a `config …` alias set an executing value? An open wrapper or an executing key takes its value at call time."""
    head = text.split(maxsplit=1)
    if not head or head[0].lower() != "config":
        return False  # 따옴표를 풀기 전에 — `commit -m it's …` 같은 별칭은 config 가 아니다(Grok 0d49ad8b 확인 판)
    try:
        words = shlex.split(text)
    except ValueError:
        return True  # 따옴표가 깨진 config 별칭은 읽을 수 없다 — 막는 쪽 / an unreadable config alias fails closed
    args = words[1:]
    if _git_config_args(args):
        return True
    keys = [w for w in args if not w.startswith("-") and w.lower() != "set"]
    return not keys or _executing_git_setting(keys[0], "/값은 호출 때")


def _git_config_args(args):
    """`git config …` 인자의 실행 설정 사유 — 아니면 None / the reason when `git config` sets an executing value."""
    positional, flags, k = [], set(), 0
    while k < len(args):
        low = args[k].lower()
        if len(positional) > (1 if positional and positional[0].lower() == "set" else 0):
            positional.append(args[k])  # 키 뒤는 값 — `-` 로 시작해도 / after the key comes the value, even `-c …`
            k += 1
            continue
        if low in _GIT_CONFIG_VALUE_OPTIONS:
            k += 2
            continue
        if low.startswith("-"):
            if not (low.startswith("--") and "=" in low):
                flags.add(low)
        else:
            positional.append(args[k])
        k += 1
    verb = positional[0].lower() if positional else ""
    if flags & _GIT_CONFIG_EDIT or verb in _GIT_CONFIG_EDIT:
        return "git config 편집 — 실행하는 git 설정 변경"
    if flags & _GIT_CONFIG_READ_FLAGS or verb in _GIT_CONFIG_READ_VERBS:
        return None
    if verb == "set":
        positional = positional[1:]
    if len(positional) >= 2 and _executing_git_setting(positional[0], positional[1]):
        return f"git config {positional[0]} — 실행하는 git 설정 변경"
    return None


def _git_exec_config(rest):
    """git 의 전역 `-c` · `--config-env` 와 `git config` 가 실행하는 값을 넣는가 — 사유 또는 None.
    The reason when git's `-c` / `--config-env` or `git config` sets a value that executes."""
    k = 0
    while k < len(rest):
        word, low = rest[k], rest[k].lower()
        if low.startswith("--config-env"):
            spec = word.split("=", 1)[1] if "=" in word else (rest[k + 1] if k + 1 < len(rest) else "")
            key = spec.split("=", 1)[0]
            # 값을 모른다 — 실행할 수 있는 키면 막는다(별칭은 늘) / value unknown: deny keys that can execute (aliases always)
            if key.lower().startswith("alias.") or _executing_git_setting(key, "/값은 환경 변수"):
                return f"git --config-env {key} — 실행하는 git 설정 변경"
        elif word == "-c" and k + 1 < len(rest):  # `-C <폴더>` 는 작업 폴더다 — 대소문자를 가른다 / -C is a directory
            key, _, value = rest[k + 1].partition("=")
            if _executing_git_setting(key, value):
                return f"git -c {key} — 실행하는 git 설정 변경"
        if low in _GIT_GLOBAL_VALUE_OPTIONS or word == "-C":
            k += 1 if "=" in word else 2
            continue
        if word.startswith("-"):
            k += 1
            continue
        return _git_config_args(rest[k + 1:]) if low == "config" else None
    return None


def _exec_config_change(head, rest, stage):
    """실행을 정의하는 설정 변경의 사유 — 셸 쓰기 또는 git 의 실행 값 / shell write or executing git setting, else None."""
    if head == "git":
        reason = _git_exec_config(rest)
        if reason:
            return reason
    return _exec_config_write(head, rest, stage)


def _dotnet_file_access(command):
    """`[IO.File]::…` 호출 — 단계의 인자 글자가 가려져 원래 명령 글자에서 본다(~/.claude.json 은 읽기 · 쓰기, 실행 설정 파일은
    쓰기). The .NET file calls are judged on the raw text, since the stage masks their arguments."""
    # 인자는 앞서 변수에 담겼을 수 있다 — 명령 글자 전체의 언급을 본다(Grok a6ca80da) / the path may sit in an earlier variable
    for match in _DOTNET_FILE_CALL.finditer(command):
        method = match.group(1)
        if ".claude.json" in command.lower():
            return f"[IO.File]::{method} — 사용자 범위 Claude 설정 읽기 · 변경"
        low = method.lower()
        if (low == "open" or low.startswith(_DOTNET_WRITE_METHODS)) and _EXEC_CONFIG_MENTION.search(command):
            return f"[IO.File]::{method} — 실행을 정의하는 설정 쓰기"
    return None


def _redirect_only_change(stage):
    """명령 자리가 없는 단계의 리디렉션 — 실행 설정 · ~/.claude.json 으로의 출력, ~/.claude.json 입력 / redirects of a
    stage with no command position."""
    outputs, inputs = _redirect_targets(stage)
    hit = next((t for t in outputs if _exec_config_target(t)), None)
    if hit:
        return f"{hit} 으로 출력 — 실행을 정의하는 설정 쓰기"
    if any(".claude.json" in t.lower() for t in outputs):
        return "~/.claude.json 으로 출력 — 사용자 범위 Claude 설정 변경"
    if any(_names_user_config(t) for t in inputs):
        return "~/.claude.json 을 입력으로 읽는다 — 사용자 범위 Claude 설정 읽기(MCP 서버 env 값이 실릴 수 있다)"
    return None


def _git_config_env_change(command):
    """GIT_CONFIG_* 대입이 실행하는 값을 넣는가 — 설정 파일을 바꾸는 GLOBAL · SYSTEM · 맨 GIT_CONFIG 는 늘, PARAMETERS ·
    KEY_n/VALUE_n 은 실행하는 값일 때만(Grok 0d49ad8b 오탐). Does a GIT_CONFIG_* assignment set an executing value?"""
    reason = "GIT_CONFIG_* 대입 — 실행하는 git 설정 변경"
    keys, values = {}, {}
    for match in _GIT_CONFIG_ENV.finditer(command):
        name, value = (match.group(1) or "").upper(), match.group(2)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if not name or name in ("_GLOBAL", "_SYSTEM"):
            return reason  # 다른 설정 파일을 읽힌다 — 그 파일은 이 판정 밖 / points git at a file this hook never sees
        if name == "_PARAMETERS":
            try:
                pairs = shlex.split(value)
            except ValueError:
                return reason
            if any(_executing_git_setting(*pair.partition("=")[::2]) for pair in pairs):
                return reason
        slot = re.fullmatch(r"_(KEY|VALUE)_(\d+)", name)
        if slot:
            (keys if slot.group(1) == "KEY" else values)[slot.group(2)] = value
    if any(_executing_git_setting(key, values.get(n, "")) for n, key in keys.items()):
        return reason
    return None


def _raw_config_access(command):
    """단계로 나누면 사라지는 꼴을 원래 명령 글자에서 본다 — GIT_CONFIG_* 대입 · `[IO.File]::…` 호출.
    Shapes that stage splitting drops (GIT_CONFIG_* assignments, .NET file calls), judged on the raw text."""
    reason = _git_config_env_change(command)
    if reason:
        return reason
    if _USER_CONFIG_ASSIGN.search(command):
        return "변수에 ~/.claude.json 을 담는다 — 사용자 범위 Claude 설정 읽기 · 변경(뒤의 읽기는 변수만 보인다)"
    if _GIT_DIR_WRITE.search(command):
        return "git 폴더 펼침의 config · hooks 에 쓴다 — 실행을 정의하는 설정 쓰기"
    for match in _GIT_DIR_ASSIGN.finditer(command):
        variable = re.compile(_WRITE_OPS + r"[^;&|\n]*?\$\{?" + re.escape(match.group(1)) + r"\}?" + _GIT_DIR_TAIL,
                              re.IGNORECASE)
        if variable.search(command, match.end()):
            return "git 폴더를 담은 변수의 config · hooks 에 쓴다 — 실행을 정의하는 설정 쓰기"
    # 실행 설정 경로 · git 폴더를 글자 그대로 담은 변수, 그 폴더로 옮겨 간 뒤의 쓰기(Cursor #1988)
    # a variable holding an execution-defining path literally, and writes after moving into the git folder
    for match in _PATH_ASSIGN.finditer(command):
        value = match.group(2)
        if _exec_config_target(value) or _GIT_FOLDER.search(_norm_target(value)):
            variable = re.compile(_WRITE_OPS + r"[^;&|\n]*?\$\{?" + re.escape(match.group(1)) + r"\}?(?!\w)", re.IGNORECASE)
            if variable.search(command, match.end()):
                return "실행 설정 경로를 담은 변수에 쓴다 — 실행을 정의하는 설정 쓰기"
    for match in _CD_INTO.finditer(command):
        if _GIT_FOLDER.search(_norm_target(match.group(1))) and re.compile(_WRITE_OPS, re.IGNORECASE).search(
                command, match.end()):
            return "git 폴더로 옮겨 간 뒤 쓴다 — 실행을 정의하는 설정 쓰기"
    xargs_file = _XARGS_FILE.search(command)
    if xargs_file and _names_user_config(xargs_file.group(1)):
        return "xargs 가 ~/.claude.json 을 인자 파일로 읽는다 — 사용자 범위 Claude 설정 읽기(MCP 서버 env 값이 실릴 수 있다)"
    return _dotnet_file_access(command)


def _inner_shell(head):
    """래퍼가 돌리는 글자의 셸 — bash · sh · eval 은 Bash, pwsh · powershell · iex · cmd 는 PowerShell 규칙(cmd 글자의 백슬래시는
    글자다), 그 밖은 지금 셸(일곱째 워크플로 패스: `Start-Process bash` 의 -c 글자를 PowerShell 규칙으로 읽었다).
    The shell whose rules the wrapped text follows."""
    if head in _PROD_SHELL_WRAPPERS or head == "eval":
        return "bash"
    if head in _PROD_PS_WRAPPERS or head in ("invoke-expression", "iex", "cmd"):
        return "powershell"
    return _CONTEXT["shell"]


def _walk_as(shell, text, depth, channels):
    """text 를 그 셸의 규칙으로 걷는다 — 걷는 동안만 셸 문맥을 바꾼다 / walk text under that shell's rules."""
    saved = _CONTEXT["shell"]
    _CONTEXT["shell"] = shell
    try:
        return _command_walk(text, depth, channels)
    finally:
        _CONTEXT["shell"] = saved


def _escaped_lines(text):
    """printf · `echo -e` 의 `\\n` 과 PowerShell 의 `` `n `` 을 줄바꿈으로 — 그 뒤 줄도 셸이 돌리는 명령이다(셋째 · 넷째 워크플로
    패스: `"git status`nrailway up" | iex`). Escaped newlines as real ones."""
    return text.replace("\\n", "\n").replace("`n", "\n")


def _user_only_script(channel):
    """사용자가 `!` 로 돌리는 운영 스크립트인가 — 관측 역할 비밀번호 설정(`observer_setup`, 도움말 말고 모두) · backfill
    적용(`--apply`). 건식 실행은 막지 않는다(11-26 사용자 결정 · 원장 #1917 P1-19). 채널 낱말로 가른다.
    The reason when the channel is a user-only production script run (observer_setup; backfill with --apply)."""
    words = channel.split()
    if words[0] == "observer_setup":
        return "observer_setup — 관측 역할 비밀번호 설정(사용자 몫)"
    if words[0] == "backfill_repository_user_id" and "--apply" in words[1:]:
        return "backfill_repository_user_id --apply — 운영 DB 쓰기(사용자 몫)"
    return None


# PowerShell 대입 — `$x = 명령` · 형 제약 `[string]$x = 명령` 의 오른쪽 명령은 돈다 / an assignment still runs its command
# 형 제약은 `[string]` · `[int[]]` · `[System.String]` 꼴만 — 괄호가 든 글자 무리를 겹쳐 세면 무리마다 되짚기가 두 배가 돼
# 괄호 31 무리 명령이 훅 시간 제한을 넘겼다(넷째 워크플로 패스). Type constraints only as `[name]` / `[name[]]` (no backtracking).
# 왼쪽은 `$x` · `$x.y` · `$x['k']` · `${x}` · `$a, $b` — 셋째 워크플로 패스(wf_b8f2f206-703)가 속성 · 여러 변수 대입을 짚었다
_PS_ASSIGNMENT = re.compile(r"^\s*(?:\[[\w.]+(?:\[\])?\]\s*)*(?:\$\{[^}]+\}|\$[\w:]+(?:\.\w+|\[[^\]]*\])*)"
                            r"(?:\s*,\s*\$[\w:]+)*\s*(?:[-+*/%]|\?\?)?=(?!=)\s*")
# PowerShell 괄호 식 · 형 변환의 여는 글자 — `(iex @'` · `[void](iex @'` 의 받는 명령은 그 안 첫 명령이다
# the opening of a PowerShell parenthesised expression or cast
_PS_EXPRESSION_OPEN = re.compile(r"^\s*(?:\[[\w.]+(?:\[\])?\]\s*)*[@$]?\(\s*")
# Bash case 갈래 — `case x in` 머리(묶음 `(` · `{` 와 then · do · else 뒤도)와 `prod)` · `a|b)` 패턴
# a Bash case head (also after a group opener or then/do/else) and arm pattern
# 주제는 따옴표 · 치환(덮여 공백만 남은 몸도) · `${…}` 가 든 한 셸 낱말이다(`case "$(git branch --show-current)" in` —
# 셋째 워크플로 패스) / the subject is one shell word that may hold quotes and substitutions
_CASE_WORD = r"""(?:"[^"]*"|'[^']*'|`[^`]*`|\$\(\([^)]*\)\)|\$\([^)]*\)|\$\{[^}]*\}|[^\s"'`;|&()<>{}])+"""
_CASE_PATTERN_WORD = r"""(?:"[^"]*"|'[^']*'|[^\s"'()|;])+"""
_AUDIT_CASE_HEAD = re.compile(r"^\s*(?:(?:[({]|then|do|else)\s+|\(\s*)*case\s+" + _CASE_WORD + r"\s+in\s+")
# case · esac 낱말 — 여러 줄 case 의 갈래 줄은 머리 없이 패턴만 있다. 깊이는 case 에서 늘고 esac 에서 준다
# case / esac words; the depth rises at case and falls at esac
# 명령 자리(글 처음 · `;` `&` `|` `(` `{` 뒤, then · do · else 뒤)의 낱말만 — `grep -w esac` 의 인자는 키워드가 아니다
# only at a command position; an argument such as `grep -w esac` is not the keyword
_CASE_WORDS = re.compile(r"(?:^|[;&|({)])\s*(?:(?:then|do|else)\s+)*(?:(case)\s+" + _CASE_WORD + r"\s+in(?=\s|$)"
                         r"|(esac)(?=[\s;&|)}]|$))")


def _case_depth(text, depth, mask=None):
    """text 를 지난 뒤의 case 깊이 — 명령 자리의 `case 낱말 in` 에서 늘고 `esac` 에서 준다(다섯째 워크플로 패스: 앞 case 뒤의
    묶음 끝 `bash)` 를 갈래로 지웠다). 명령 자리가 아닌 낱말(`# just in case` · `grep -w esac`)은 세지 않는다(여섯째 워크플로 패스).
    따옴표 · 주석 속 낱말(`echo "(x) esac"` · `# (old) esac`)도 세지 않는다(여덟째 워크플로 패스 — `)` 뒤를 세면서 드러났다).
    mask 없이 줄 하나만 받으면(heredoc 순회) 앞 줄에서 이어지는 따옴표를 모른다 — case 를 여는 낱말은 날 글자에서도 센다
    (아홉째 워크플로 패스: 여러 줄 `git commit -m "…` 이 닫히는 줄의 `; case "$1" in` 을 따옴표 안으로 읽었다). 닫는 esac 는
    코드 자리에서만 센다. The case depth after text: a command-position `case WORD in` opens one, `esac` closes one."""
    local = mask is None
    mask = _audit_mask(text) if local else mask
    # 따옴표 문자는 남긴다 — 여는 따옴표는 'c', 닫는 따옴표는 따옴표 안 상태라 둘 다 남겨야 `"xx"` 가 한 낱말이다
    # keep the quote characters: the closing one carries the quoted state
    code = "".join(ch if state == "c" or ch in "\"'" else "x" for ch, state in zip(text, mask))
    events = {found.start(found.lastindex): bool(found.group(1)) for found in _CASE_WORDS.finditer(code)}
    if local:
        events.update({found.start(1): True for found in _CASE_WORDS.finditer(text) if found.group(1)})
    for _, opens in sorted(events.items()):
        depth = depth + 1 if opens else max(0, depth - 1)
    return depth
_AUDIT_CASE_PATTERN = re.compile(r"^\s*\(?\s*" + _CASE_PATTERN_WORD + r"(?:\s*\|\s*" + _CASE_PATTERN_WORD
                                 + r")*\s*\)\s*")


def _strip_ps_assignments(stage):
    """PowerShell 대입의 왼쪽을 모두 걷는다 — `$x = $y = 명령` 처럼 이어 쓴 대입도(넷째 워크플로 패스).
    Strip every PowerShell assignment target in front of the command, chained ones included."""
    while True:
        stripped = _PS_ASSIGNMENT.sub("", stage, count=1)
        if stripped == stage:
            return stage
        stage = stripped


def _audit_without_prefix(stage):
    """명령 자리 앞의 것을 걷는다 — PowerShell 대입의 왼쪽과 호출 연산자 `&`(그 뒤의 따옴표 경로도 명령이다 — `& 'C:\\…\\
    railway.cmd' up`). PowerShell 에서 블록 · 괄호 식으로 시작하는 단계는 None(그 몸은 블록 순회가 본다), `&` 없이 따옴표
    글자로 시작하는 단계도 None 이다 — 글자 식이다(`$s = 'scripts\\railway_redeploy.py'` — 넷째 패스). Bash case 머리 · 갈래
    패턴은 세그먼트를 단계로 나누기 전에 걷었다(`_case_prefix`).
    Strip what precedes the command position; None for a PowerShell block, parenthesised expression or string."""
    if _CONTEXT["shell"] == "powershell":
        stage = _strip_ps_assignments(stage)
        head = stage.lstrip()
        if head.startswith("&") and not head.startswith("&&"):
            return head[1:]  # 호출 연산자 / the call operator
        if head.startswith(("{", "(", "@(", "$(", "@{")) or head[:1] in ("'", '"'):
            return None
    return stage


# PowerShell 의 블록 낱말 — 뒤는 조건 · 블록이라 명령 자리가 아니다(블록 몸은 블록 순회가 본다) / PowerShell block keywords
_PS_BLOCK_KEYWORDS = frozenset({"if", "elseif", "else", "foreach", "for", "switch", "while", "until", "do", "try",
                                "catch", "finally"})
# 훑는 머리가 명령 앞에 받는 위치 인자 수 · 값을 받는 옵션 / positionals before the command and value-taking options
_AUDIT_SCAN_POSITIONALS = {"timeout": 1, "gtimeout": 1, "flock": 1}
_AUDIT_SCAN_VALUE_OPTIONS = {
    "timeout": ("-s", "-k", "--signal", "--kill-after"), "gtimeout": ("-s", "-k", "--signal", "--kill-after"),
    "nice": ("-n", "--adjustment"), "ionice": ("-c", "-n", "-p", "--class", "--classdata", "--pid"),
    "xargs": ("-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a", "--max-args", "--max-procs", "--max-lines",
              "--delimiter", "--eof", "--max-chars", "--arg-file"),
    "watch": ("-n", "--interval"), "flock": ("-w", "-E", "--timeout", "--wait", "--conflict-exit-code"),
    "stdbuf": ("-i", "-o", "-e", "--input", "--output", "--error"),
}
# 재지정 낱말 — `2>&1` · `>&2`(자리 복사), `>` · `2>` · `>>` · `&>` · `<`(다음 낱말이 대상), `>log` · `2>/dev/null`(붙은 대상)
# redirection words: fd duplication, an operator whose target is the next word, an operator with its target attached
_REDIRECT_DUP = re.compile(r"(?:\d|\*)?[<>]&(?:\d|-)")
_REDIRECT_ALONE = re.compile(r"(?:\d|\*|&)?(?:>>?|<)")
_REDIRECT_ATTACHED = re.compile(r"(?:\d|\*|&)?(?:>>?|<)[^&<>].*")
# 낱말 나누기 동안 PowerShell 백슬래시를 감추는 자리표 / a placeholder hiding PowerShell backslashes from shlex
_BACKSLASH_MARK = "\x1f"
# 명령 앞 대입 — main 의 꼴에 색인(`s[setup]=x`) · 덧붙이기(`x+=y`)를 더한다(넷째 워크플로 패스: 색인 대입의 값을 스크립트
# 실행으로 읽었다) / a prefix assignment, indexed and appending forms included
_AUDIT_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]*\])?\+?=.*", re.DOTALL)
# Bash 배열 대입의 여는 꼴 — `files=(` · `arr[2]=(` · `arr+=(` / a Bash array assignment opener
_ARRAY_OPEN = re.compile(r"(?<![\w$])[A-Za-z_][A-Za-z0-9_]*(?:\[[^\]\n]*\])?\+?=\(")
# stdin 글자 전체로 펼쳐지는 낱말 — `$(cat)` · `$(< /dev/stdin)` · 백틱 cat(낱말 끝 `)` 는 떼였을 수 있다)
# a word that expands to the whole of stdin
_STDIN_TEXT_WORD = re.compile(r"\$\(\s*(?:cat|<\s*/dev/stdin)\s*\)?|`\s*cat\s*`")
_STDIN_TEXT_BODY = re.compile(r"\s*(?:cat|<\s*/dev/stdin)\s*")  # 그 치환의 몸 / the body of such a substitution
# 명령 값을 받는 옵션 — 받는 명령의 마지막 낱말이면 heredoc · here-string 본문이 그 명령이다(`pwsh -Command @'…'@`)
# an option whose value is the command; as the receiver's last word, the body is that command
_COMMAND_VALUE_OPTIONS = frozenset({"-c", "-command", "-commandwithargs", "-cwa", "/c", "//c", "/k", "//k"})
# 문법만 보는 셸 옵션(`bash -n` · 묶음 `-xn`) — stdin 의 글자를 실행하지 않는다 / a syntax-only shell option
_SHELL_NOEXEC = re.compile(r"-[A-Za-z]*n[A-Za-z]*")
# 실행 접두어의 값 옵션 — 짧은 꼴과 긴 꼴(`sudo --user x` · `time --output f`) / value-taking options of exec prefixes
_PREFIX_VALUE_OPTIONS = {"sudo": ("-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U", "-T", "--user", "--group",
                                  "--close-from", "--chdir", "--host", "--prompt", "--role", "--type", "--other-user",
                                  "--command-timeout"),
                         "time": ("-f", "-o", "--format", "--output"), "exec": ("-a",)}
# PowerShell Start-Process 머리 / Start-Process heads
_PS_START_HEADS = frozenset({"start-process", "saps", "start"})
# PowerShell 매개변수 표 — 이름 → 값을 받는가, 별칭 → 이름(cmdlet 문서 · about_CommonParameters 그대로). 바인더처럼
# 이름 · 별칭 그대로, 아니면 유일한 앞부분으로 푼다(`_ps_parameter`). Parameter tables as the cmdlet docs list them.
_PS_COMMON_PARAMS = {"verbose": False, "debug": False, "erroraction": True, "warningaction": True,
                     "informationaction": True, "progressaction": True, "errorvariable": True, "warningvariable": True,
                     "informationvariable": True, "outvariable": True, "outbuffer": True, "pipelinevariable": True}
_PS_COMMON_ALIASES = {"vb": "verbose", "db": "debug", "ea": "erroraction", "wa": "warningaction",
                      "infa": "informationaction", "proga": "progressaction", "ev": "errorvariable",
                      "wv": "warningvariable", "iv": "informationvariable", "ov": "outvariable", "ob": "outbuffer",
                      "pv": "pipelinevariable"}
_PS_START_PARAMS = {"filepath": True, "argumentlist": True, "credential": True, "workingdirectory": True,
                    "redirectstandarderror": True, "redirectstandardinput": True, "redirectstandardoutput": True,
                    "windowstyle": True, "verb": True, "environment": True, "loaduserprofile": False,
                    "nonewwindow": False, "passthru": False, "wait": False, "usenewenvironment": False,
                    "whatif": False, "confirm": False}
_PS_START_ALIASES = {"pspath": "filepath", "path": "filepath", "args": "argumentlist", "runas": "credential",
                     "rse": "redirectstandarderror", "rsi": "redirectstandardinput", "rso": "redirectstandardoutput",
                     "lup": "loaduserprofile", "nnw": "nonewwindow", "wi": "whatif", "cf": "confirm"}
_PS_IEX_PARAMS = {"command": True}


def _audit_words(stage):
    """감사용 낱말 — PowerShell 백슬래시는 글자로 읽고, 재지정 낱말(`2>&1` · `> log`)을 빼고, 앞 대입 · 무리 여는 글자(`{` ·
    `(` · `!`) · 실행 접두어와 그 옵션(`time -p` · `sudo -u x`)을 건너뛴다. `command -v` · `-V` 는 이름 찾기라 실행이 아니다.
    낱말 양끝 괄호는 떼지만 괄호만인 낱말(`{}`)과 옵션 낱말(`-I{}`)은 그대로 둔다(워크플로 패스 wf_f44bc84a-458: `-I{}` 가
    `-I` 가 되어 다음 명령을 값으로 삼켰고, `| bash 2>&1` 의 재지정을 스크립트 파일로 읽었다).
    PowerShell 따옴표 속 겹친 따옴표 · 백틱으로 이스케이프한 따옴표도 그 셸처럼 읽는다(워크플로 패스 wf_150f221f-097 ·
    wf_b8f2f206-703). Bash 배열 원소는 순회가 이미 덮었다(`_blank_arrays`).
    Words for the command-position walk: redirections dropped, prefixes and their options skipped."""
    powershell = _CONTEXT["shell"] == "powershell"
    # PowerShell 의 백슬래시는 글자다 — 낱말 나누기(shlex) 동안만 자리표로 감추고 되돌린다(`/` 로 바꾸면 인자 배열의 `\\"` 와
    # 진짜 `/"` 를 가를 수 없었다 — 여섯째 워크플로 패스) / hide backslashes from shlex, then restore them
    text = _ps_doubled_quotes(stage.replace("\\", _BACKSLASH_MARK)) if powershell else stage
    if powershell:
        # 띄어 쓴 배열 `@( 'a', 'b' )` 의 괄호를 원소에 붙인다 — 여는 `@(` 가 홀로 값이 되지 않게(넷째 워크플로 패스)
        # glue a spaced array's brackets to its elements
        text = re.sub(r"\s+\)", ")", re.sub(r"([@$]?\()\s+", r"\1", text))
    try:
        toks = shlex.split(text, posix=True)
    except ValueError:
        # str.split() 은 `\x1f` 를 공백으로 읽어 경로를 백슬래시마다 잘랐다(일곱째 워크플로 패스) / real whitespace only
        toks = [tok for tok in re.split(r"[ \t\r\n]+", text) if tok]
    if powershell:
        toks = [tok.replace(_BACKSLASH_MARK, "\\") for tok in toks]
    words, skip = [], False
    for tok in toks:
        if skip:
            skip = False
        elif _REDIRECT_DUP.fullmatch(tok) or _REDIRECT_ATTACHED.fullmatch(tok) or tok in (")", "}", "))"):
            continue  # 재지정 · 홀로 선 닫는 괄호(`( cd x; sh )` 의 `)`) / redirections and lone closing brackets
        elif _REDIRECT_ALONE.fullmatch(tok):
            skip = True
        else:
            words.append(tok if tok.startswith("-") else (tok.strip("(){}") or tok))
    return _skip_prefixes(words)


def _skip_prefixes(words):
    """명령 자리 앞의 것을 건너뛴 낱말 — 대입(`X=1` · 색인 `a[k]=v` · 덧붙이기 `x+=y`) · 무리 여는 글자 · 실행 접두어와 그
    옵션(`time -p` · `sudo -u x`). 훑는 머리 뒤에도 쓴다(`timeout 600 sudo -u x bash` — 넷째 워크플로 패스). `command -v` ·
    `-V` 는 이름 찾기라 빈 목록이다. Words after what precedes a command position (assignments, group openers, prefixes)."""
    i = 0
    while i < len(words):
        word = words[i].lower()
        if word in ("{", "(", "!") or _AUDIT_ASSIGNMENT.fullmatch(words[i]):
            i += 1
        elif word in _LISTING_PREFIXES:
            if word == "command" and any(flag in ("-v", "-V") for flag in words[i + 1:i + 3]):
                return []  # `command -v x` 는 이름을 찾기만 한다 / only looks the name up
            values = _PREFIX_VALUE_OPTIONS.get(word, ())
            i += 1
            while i < len(words) and words[i].startswith("-") and len(words[i]) > 1:
                i += 2 if words[i] in values else 1
        else:
            break
    return words[i:]


def _ps_doubled_quotes(text):
    """PowerShell 따옴표 글자 속 겹친 따옴표(`'it''s'` · `"a ""b"" c"`)와 백틱 이스케이프를 셸 낱말 나누기(shlex)가 같은 글자로
    읽는 꼴로 —
    그대로 넘기면 따옴표가 닫혔다 다시 열려 속 글자의 `;` 가 명령 구분자로 드러났다(워크플로 패스 wf_150f221f-097).
    Rewrite PowerShell doubled quotes inside quoted text so shlex reads the same literal."""
    out, quote, i = [], None, 0
    while i < len(text):
        ch = text[i]
        if ch == "`" and quote != "'" and i + 1 < len(text):
            # 백틱은 다음 글자를 글자로 만든다 — 이스케이프한 따옴표는 따옴표를 열거나 닫지 않는다(셋째 워크플로 패스:
            # `-ArgumentList "-Command `"railway up`""` 를 놓쳤다) / a backtick-escaped quote neither opens nor closes
            escaped = text[i + 1]
            if escaped in ("'", '"'):
                out.append("\\" + escaped if quote is None or escaped == '"' else escaped)
            else:
                out.append(ch + escaped)
            i += 2
            continue
        if quote and text.startswith(quote * 2, i):
            out.append("'\"'\"'" if quote == "'" else '\\"')
            i += 2
            continue
        if quote:
            quote = None if ch == quote else quote
        elif ch in ("'", '"'):
            quote = ch
        out.append(ch)
        i += 1
    return "".join(out)


def _audit_command_index(head, rest):
    """훑는 머리(`timeout 60` · `if` · `xargs -I {}`)가 돌리는 명령 낱말의 자리 — 옵션 · 그 값 · 앞 위치 인자 · `!` · 대입을
    건너뛴다. 실행 접두어 · `env` 는 그 자리에서 멈춰 낱말 벗기기가 그 옵션과 함께 걷는다(넷째 워크플로 패스: `timeout 600
    env -u X bash` 의 `X` 를 명령으로 읽었다). 없으면 None. Where the command a scan head runs starts in rest, or None."""
    values = _AUDIT_SCAN_VALUE_OPTIONS.get(head, ())
    positionals = _AUDIT_SCAN_POSITIONALS.get(head, 0)
    k = 0
    while k < len(rest):
        word = rest[k]
        if word == "!" or _ASSIGNMENT.fullmatch(word) or (word.startswith("-") and len(word) > 1):
            k += 2 if word in values else 1
        elif positionals:
            positionals, k = positionals - 1, k + 1
        else:
            return k
    return None


def _audit_peel(stage, heads=None):
    """단계의 명령 자리 (머리, 나머지) — 훑는 머리를 겹쳐도 벗긴다(`if timeout 60 railway status` —
    셋째 패스). watch 와 `flock … -c` 는 셸 글자를 돌리므로 (`sh`, [`-c`, 글자]) 로 낸다 — `-c` 없는 flock 은 낱말을 바로
    실행한다(그것을 셸 글자로 이어 커밋 메시지 속 `;` 뒤를 명령으로 읽었다). PowerShell Start-Process 는 실행 파일과
    `-ArgumentList` 를 펼친다. PowerShell 의 블록 낱말 뒤는 명령 자리가 아니다. `heads` 목록을 주면 벗긴 머리를 차례로
    담는다(ls 나열 모형이 감싸개 뒤의 xargs 를 본다) — 판정은 그대로다.
    The (head, rest) at a stage's command position, nested scan heads and Start-Process peeled; heads collects them."""
    words = _audit_words(stage)
    while words:
        # 따옴표 친 Windows 경로(`"C:\\…\\python.exe"`)의 백슬래시도 구분자다(넷째 워크플로 패스) / backslashes separate too
        head, rest = _prod_head(_command_name(words[0].replace("\\", "/"))), words[1:]
        if heads is not None:
            heads.append(head)
        if head in _PS_START_HEADS:
            command, args = _audit_start_process(rest)
            if command is None:
                return "", []
            words = [command, *args]
            continue
        if head == "env":
            # `env X=1 bash <<'EOF'` · `| env -i bash` — 옵션 · 대입 · `-S` 를 main 의 해석으로 걷는다(셋째 워크플로 패스)
            # env options, assignments and -S, parsed as main parses them
            inner = _prod_unwrap(head, rest)
            words = _skip_prefixes(_shell_words(inner)) if inner else []  # `env X=1 nohup bash` (다섯째 패스)
            continue
        if head not in _PROD_SCAN_HEADS:
            return head, rest
        if _CONTEXT["shell"] == "powershell" and head in _PS_BLOCK_KEYWORDS:
            return "", []
        if head == "flock":
            shell_text = _flock_shell_text(rest)
            if shell_text is not None:
                if heads is not None:
                    heads.append("sh")  # 셸 글자를 돈다 — 그 셸도 머리다(Cursor #1995) / the shell it runs is a head too
                return "sh", ["-c", shell_text]
        k = _audit_command_index(head, rest)
        if k is None:
            return "", []
        if head == "watch":
            if heads is not None:
                heads.append("sh")
            return "sh", ["-c", " ".join(rest[k:])]
        words = _skip_prefixes(rest[k:])
    return "", []


def _shell_words(text):
    """셸 낱말 나누기 — 따옴표가 깨졌으면 공백으로 / shell words, whitespace when the quoting is broken."""
    try:
        return shlex.split(text, posix=True)
    except ValueError:
        return text.split()


def _flock_shell_text(rest):
    """`flock … -c 글자` · `--command 글자` 의 셸 글자 — 없으면 None / the shell text of flock -c, or None."""
    for k, word in enumerate(rest):
        if word in ("-c", "--command") and k + 1 < len(rest):
            return rest[k + 1]
        if word.startswith("--command="):
            return word.split("=", 1)[1]
    return None


# PowerShell 매개변수 낱말의 꼴 — `-` 뒤 글자로 시작하는 이름(붙여 쓴 `:값` 허용). `'-3 scripts/x.py'` 같은 따옴표 글자는
# 위치 값이다(넷째 워크플로 패스: 그것을 못 푼 매개변수로 건너뛰었다) / the shape of a parameter word
_PS_PARAMETER_WORD = re.compile(r"-[A-Za-z][\w-]*(?::.*)?", re.DOTALL)


def _ps_parameter(word, params, aliases):
    """PowerShell 매개변수 낱말(`-Name` · `-Name:값`)을 (이름, 값을 받는가, 붙은 값 또는 None) 으로 — 바인더처럼 이름 · 별칭
    그대로, 아니면 이름 · 별칭의 유일한 앞부분(`-Work` = `-WorkingDirectory`). 공통 매개변수는 늘 함께 본다. 매개변수 꼴이
    아니거나 못 풀면(모르는 이름 · 겹치는 앞부분 — PowerShell 도 그 호출을 거부한다) None.
    Resolve a PowerShell parameter word like the binder: exact name or alias, else a unique prefix; None otherwise."""
    if not word.startswith("-") or len(word) < 2:
        return None
    name, colon, attached = word[1:].partition(":")
    table, names = {**params, **_PS_COMMON_PARAMS}, {**aliases, **_PS_COMMON_ALIASES}
    low = name.lower()
    canonical = low if low in table else names.get(low)
    if canonical is None and low:
        found = {names.get(each, each) for each in (*table, *names) if each.startswith(low)}
        canonical = found.pop() if len(found) == 1 else None
    if canonical is None:
        return None
    return canonical, table[canonical], (attached if colon else None)


def _audit_start_process(rest):
    """PowerShell Start-Process 의 (실행 파일, 인자) — `-FilePath` 또는 첫 위치 낱말이 실행 파일이고, `-ArgumentList`(쉼표
    목록 · 한 글자열) 또는 둘째 위치 낱말이 인자다. 매개변수는 바인더처럼 풀어(`_ps_parameter` — 별칭 `-RSO` · 줄임 `-Work`
    · 붙여 쓴 값 `-FilePath:x`) 값 매개변수의 값을 건너뛰고, 못 푼 매개변수 낱말은 그 낱말만 건너뛴다(워크플로 패스
    wf_f44bc84a-458: 인자 목록 `logs,--json` 을 하위 명령으로 읽어 읽기를 막았고, 인자 목록 속 사용자 몫 스크립트를 놓쳤다).
    The (executable, arguments) of a PowerShell Start-Process call, its parameters resolved like the binder."""
    command, values, positionals, k = None, [], [], 0
    while k < len(rest):
        word = rest[k]
        if word == "--":
            k += 1  # 매개변수 끝 표지 / the end-of-parameters marker
            continue
        param = _ps_parameter(word, _PS_START_PARAMS, _PS_START_ALIASES)
        if param is None:
            if _PS_PARAMETER_WORD.fullmatch(word):
                k += 1  # 못 푼 매개변수 낱말 / an unresolved parameter word
            else:
                value, k = _ps_array_tail(word, rest, k + 1)
                positionals.append(value)
            continue
        name, takes_value, value = param
        k += 1
        if value is not None:
            value, k = _ps_array_tail(value, rest, k)
        elif takes_value and k < len(rest):
            value, k = _ps_array_tail(rest[k], rest, k + 1)
        if name == "filepath" and value is not None:
            command = value
        elif name == "argumentlist" and value is not None:
            values.append(value)
    if command is None and positionals:
        command, positionals = positionals[0], positionals[1:]
    values.extend(positionals[:1])  # 둘째 위치 낱말은 -ArgumentList 다 / the second positional
    program = _prod_head(_command_name(command.replace("\\", "/"))) if command else ""
    return command, [word for value in values for word in _audit_argument_list(value, program)]


def _ps_array_tail(value, rest, k):
    """PowerShell 배열 값의 뒤 원소를 잇는다 — `'a', 'b'` 처럼 쉼표 뒤에 띄어 쓰면 낱말 나누기가 원소마다 쪼갠다(워크플로 패스
    wf_150f221f-097: 첫 원소만 남아 `'--help'` 가 빠졌다). (이은 값, 다음 자리) / join the rest of a spaced array value."""
    while k < len(rest) and (value.endswith(",") or rest[k].startswith(",")):
        value, k = value + rest[k], k + 1
    return value, k


def _audit_argument_list(value, program):
    """`-ArgumentList` 값이 받는 프로그램에 닿는 낱말 — 배열 글자(`@( … )` · `( … )`)를 벗기고, Start-Process 처럼 원소를 공백
    하나로 이어 한 명령줄로 만든 뒤(문서 그대로 · 넷째 워크플로 패스) 받는 프로그램의 규칙으로 나눈다 — Git Bash(MSYS2)는
    홑 · 겹따옴표로 묶고, cmd 는 겹따옴표 글자를 남기며, 그 밖(pwsh · py · node)은 C 런타임 규칙이다(여섯째 워크플로 패스
    wf_5fb5a833-51c: 한 규칙으로 나눠 `bash -c 'railway up'` 을 놓쳤다).
    The words a -ArgumentList value reaches its program with: elements joined by spaces, split by that program's rules."""
    value = re.sub(r"^@?\(", "", value)
    value = value[:-1] if value.endswith(")") else value
    line = " ".join(value.split(","))
    if program in _PROD_SHELL_WRAPPERS:
        return _shell_words(_msys_doubled_quotes(line))
    return _windows_argv(line, keep_quotes=program == "cmd")


def _msys_doubled_quotes(text):
    """MSYS2(Git Bash)가 겹따옴표 안 `""` 를 글자 따옴표로 읽는 것을 셸 낱말 나누기(shlex)가 읽는 꼴(`\\"`)로 — 일곱째 워크플로
    패스. Rewrite MSYS2's `""` inside double quotes as an escaped quote for shlex."""
    out, quote, i = [], None, 0
    while i < len(text):
        ch = text[i]
        if quote == '"' and text.startswith('""', i):
            out.append('\\"')
            i += 2
            continue
        if quote:
            quote = None if ch == quote else quote
        elif ch in ("'", '"'):
            quote = ch
        out.append(ch)
        i += 1
    return "".join(out)


def _windows_argv(text, keep_quotes=False):
    """Windows 명령줄을 C 런타임처럼 낱말로 — 겹따옴표만 묶고 홑따옴표는 글자다. 겹따옴표 앞 백슬래시 2n 개는 n 개와 따옴표
    여닫기, 2n+1 개는 n 개와 글자 따옴표다(그 밖의 백슬래시는 글자). keep_quotes 면 cmd 처럼 따옴표 글자를 낱말에 남긴다
    (cmd 는 `\\"` 를 이스케이프로 읽지 않는다). Split a command line like the C runtime (or cmd, keeping the quotes)."""
    words, word, quoted, started, i = [], [], False, False, 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and not keep_quotes:
            run = len(text[i:]) - len(text[i:].lstrip("\\"))
            if text.startswith('"', i + run):
                word.append("\\" * (run // 2))
                if run % 2:
                    word.append('"')  # 글자 따옴표 / a literal quote
                    i += 1
                i, started = i + run, True
                continue
            word.append("\\" * run)
            i, started = i + run, True
            continue
        if ch == '"' and quoted and not keep_quotes and text.startswith('""', i):
            word.append('"')  # 따옴표 안 `""` 는 글자 따옴표다 / a doubled quote inside quotes is a literal
            i, started = i + 2, True
            continue
        if ch == '"':
            quoted, started = not quoted, True
            if keep_quotes:
                word.append(ch)
        elif ch.isspace() and not quoted:
            if started:
                words.append("".join(word))
            word, started = [], False
        else:
            word.append(ch)
            started = True
        i += 1
    if started:
        words.append("".join(word))
    return words


def _cmd_calls(text):
    """cmd 글자를 PowerShell 규칙으로 걸을 꼴로 — 문장(줄바꿈 · `&&` · `||` · `&` · `|` 로 나뉜, 겹따옴표 밖 — 따옴표는 줄마다
    새로 센다)마다 `_cmd_call` 로 바꾼다(아홉째 워크플로 패스: cmd 는 stdin 을 줄마다 읽는데 첫 줄만 바꿨다). cmd 의 `&` 는 그대로
    둔다 — PowerShell 규칙에서도 명령 자리 밖의 `&` 는 문장 끝이다. cmd 의 `;` 도 그대로다 — 자식(`bash -c '…; …'`)이 받는다.
    cmd text rewritten statement by statement for a PowerShell-rules walk."""
    out, piece, quoted, depth, i = [], [], False, 0, 0  # depth — 열린 블록 수, 문장 · 줄을 넘는다(열두째 워크플로 패스)
    while i < len(text):
        ch = text[i]
        if ch == "\n":
            line, depth = _cmd_call("".join(piece), depth)
            out.append(line + "\n")
            piece, quoted, i = [], False, i + 1
            continue
        if ch == '"':
            quoted = not quoted
        if not quoted and ch in "&|":
            sep = text[i:i + 2] if text[i:i + 2] in ("&&", "||") else ch
            # cmd 의 `&` 는 `;` 로 — PowerShell 규칙은 `=` 뒤의 `&` 를 호출 연산자로 읽는다(`set X= & railway up` — 열째 워크플로
            # 패스) / cmd's `&` as `;`: after `=` PowerShell rules read `&` as the call operator
            line, depth = _cmd_call("".join(piece), depth)
            out.append(line + (";" if sep == "&" else sep))
            piece, i = [], i + len(sep)
            continue
        piece.append(ch)
        i += 1
    out.append(_cmd_call("".join(piece), depth)[0])
    return "".join(out)


# cmd 의 주석 줄 · 인자가 글자인 명령(cmd 은 대소문자를 가리지 않는다) / cmd comments and builtins whose arguments are text
_CMD_COMMENT = re.compile(r"(?i)(?:rem|::|#)")  # `#` 로 시작하는 문장은 cmd 가 돌릴 프로그램이 없다 / nothing to run
_CMD_TEXT_STATEMENT = re.compile(r"(?i)(?:echo|set|title)")


def _cmd_call(statement, depth=0):
    """cmd 문장 하나를 PowerShell 규칙으로 걸을 꼴로 — 앞 `@`(되풀이 끄기)는 떼고, 주석(`rem` · `::`)은 빼고, 인자가 글자인 명령
    (echo · set · title)의 인자는 홑따옴표 글자로, 따옴표로 시작하는 머리는 호출 연산자 꼴(`& "C:\\…\\railway.cmd" up`)로 둔다
    (여덟째 · 아홉째 워크플로 패스: echo 의 괄호 · `;` · 중괄호와 `::` · `@echo` · `set X=(…)` · `title` 을 PowerShell 식으로 읽었다).
    블록 안(depth)의 문장이면 글자는 블록을 닫는 `)` 까지다. (바꾼 글자, 문장 뒤의 블록 깊이)를 돌려준다.
    One cmd statement rewritten for a PowerShell-rules walk, and the block depth after it."""
    stripped = statement.strip()
    if stripped.startswith("@"):
        stripped = stripped[1:].lstrip()
    if _CMD_COMMENT.match(stripped):
        return "", depth
    stripped = _CMD_INNER_AT.sub(r"\1", stripped)
    stripped = _cmd_data_parens(_CMD_INNER_QUOTED.sub(
        lambda found: found.group(1) + "& '" + found.group(2).replace("'", "''") + "'", stripped))
    text = _CMD_TEXT_STATEMENT.match(stripped)
    if text:
        end = _cmd_text_end(stripped, text.end(), depth)
        head = stripped[:text.end()] + _cmd_literal(stripped[text.end():end])
        if end < len(stripped) and not _CMD_BLOCK_CONTINUES.match(stripped, end + 1):
            return _cmd_closed_quotes(head + ")" + _cmd_literal(stripped[end + 1:])), max(0, depth - 1)
        rest, depth = _cmd_block_text(stripped[end:], depth)
        return _cmd_closed_quotes(head + rest), depth
    stripped, depth = _cmd_block_text(stripped, depth)
    close = stripped.find('"', 1) if stripped.startswith('"') else -1
    if close > 0:
        # 따옴표 친 머리는 호출 — cmd 에서 그 글자는 펼치지 않으므로 PowerShell 홑따옴표로(`"…$(…)…"` 를 하위 식으로 읽었다)
        # a quoted head is a call; cmd does not expand it, so it becomes a single-quoted PowerShell string
        stripped = " & '" + stripped[1:close].replace("'", "''") + "'" + stripped[close + 1:]
    return _cmd_closed_quotes(stripped), depth


def _cmd_closed_quotes(statement):
    """cmd 문장을 PowerShell 규칙에서도 cmd 처럼 읽히게 — 문장 끝에서 짝 없는 따옴표를 닫는다(cmd 에서 `'` 는 글자이고 `"` 는 줄
    끝에서 풀리는데, PowerShell 규칙에서는 뒤 문장 · 뒤 줄까지 문자열로 덮는다 — `cd it's here & railway up`). 열린 따옴표는
    PowerShell 규칙으로 잰다 — 홑따옴표 안 `"` 는 글자다(열셋째 워크플로 패스: `sed 's/"//g'`). cmd 의 백틱과 낱말 처음 `#` 도
    글자라 이스케이프한다(열넷째 워크플로 패스: `` ` `` 이 뒤 따옴표를, `gh issue view #12 & railway up` 의 `#` 이 뒤 문장을 덮었다).
    Make a rewritten cmd statement read like cmd under PowerShell rules."""
    out, quote, i = [], None, 0
    while i < len(statement):
        ch = statement[i]
        if ch == "`" and quote != "'":
            # `` `' `` 는 PowerShell 에서도 글자 아포스트로피라 한 덩어리로 둔다(열다섯째 워크플로 패스) / a literal apostrophe
            step = 2 if statement[i + 1:i + 2] == "'" else 1
            out.append(statement[i:i + 2] if step == 2 else "``")
            i += step
            continue
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (i == 0 or statement[i - 1] in " \t;,(){}|&"):
            out.append("`#")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out) + (quote or "")


# 블록 · do · else 안 명령 앞 `@`(되풀이 끄기) / an echo-off `@` before a command inside a block or after do / else
_CMD_INNER_AT = re.compile(r"(?i)((?:\(|\bdo\b|\belse\b)\s*)@")
# FOR 집합 · if 의 괄호 조건 — cmd 에서는 데이터다 / a FOR set and parenthesized if operands are data in cmd
_CMD_FOR_SET = re.compile(r"(?i)(\bfor\b([^(]*?)\bin\s*)\(([^)]*)\)")
_CMD_IF_PARENS = re.compile(r"(?i)(\bif\s+(?:/i\s+)?(?:not\s+)?)\(([^)]*)\)(\s*==\s*|\s+(?:equ|neq|lss|leq|gtr|geq)\s+)"
                            r"\(([^)]*)\)")
# 블록 · do · else 안의 따옴표 친 머리는 호출 / a quoted head inside a block or after do / else is a call
_CMD_INNER_QUOTED = re.compile(r'(?i)((?:\(|\bdo\b|\belse\b)\s*)"([^"]*)"')


def _cmd_data_parens(statement):
    """cmd 의 괄호 데이터를 글자로 — FOR 집합(`for %f in (a b) do …`)과 if 괄호 조건(`if (a)==(b)`)은 PowerShell 하위 식이 아니다
    (Grok claim-review 1b291152: `for %f in (observer_setup.py observe_db.py) do echo %f` 를 막았다). `for /f … in ('명령')` 의 홑따옴표
    집합은 cmd 가 돌리는 명령이라 그 글자를 걷는다. Parenthesized cmd data stays text; a `for /f` command set is walked."""
    def for_set(found):
        inner = found.group(3).strip()
        # usebackq 면 명령은 백틱 · 홑따옴표는 글자(Grok 재확인) / with usebackq the command is in backticks
        quote = "`" if re.search(r"(?i)usebackq", found.group(2)) else "'"
        if re.search(r"(?i)/f\b", found.group(2)) and len(inner) > 1 and inner[0] == inner[-1] == quote:
            return found.group(1) + "(" + _cmd_calls(inner[1:-1]) + ")"
        return found.group(1) + _cmd_literal("(" + found.group(3) + ")").strip()

    statement = _CMD_FOR_SET.sub(for_set, statement)
    return _CMD_IF_PARENS.sub(lambda found: found.group(1) + _cmd_literal("(" + found.group(2) + ")").strip() + found.group(3)
                              + _cmd_literal("(" + found.group(4) + ")").strip(), statement)


def _cmd_literal(text):
    """cmd 글자를 PowerShell 홑따옴표 글자로 / cmd text as one PowerShell single-quoted string."""
    return " '" + text.replace("'", "''") + "'"


# 블록 안 · do · else · if 조건 뒤의 인자가 글자인 명령(앞 `@` 허용) — 조건 뒤는 공백이다(`if exist scripts\observer_setup.py (…)`
# 의 `set` 을 명령으로 읽고 뒤 블록을 덮었다 — 열째 패스 고침의 회귀). 조건 값은 공백 든 겹따옴표 글자일 수 있다. 명령 낱말
# 뒤에는 공백이 온다(`for %s in (settings worker) do (…)` 의 집합을 set 블록으로 읽었다 — 열넷째 워크플로 패스).
# a text-argument builtin opening a block or after do / else / an if test (whitespace after the test)
_CMD_OPERAND = r'(?:"[^"]*"|\S+)'
_CMD_BLOCK_TEXT = re.compile(
    r"(?i)(?:\(\s*|\b(?:do|else)\s+|\bif\s+(?:/i\s+)?(?:not\s+)?(?:(?:exist|defined|errorlevel)\s+" + _CMD_OPERAND
    + r"|" + _CMD_OPERAND + r"\s*==\s*" + _CMD_OPERAND + r"|" + _CMD_OPERAND + r"\s+(?:equ|neq|lss|leq|gtr|geq)\s+"
    + _CMD_OPERAND + r")\s+)@?(?:echo|set|title)(?=[\s.(:/\\\[\]+,;=]|$)")  # cmd 의 echo 구분자(`echo.` · `echo(`)


# 블록을 닫는 `)` 뒤에 cmd 가 이어 읽는 꼴 — 끝 · else · do · 다른 `)` · 재지정(cmd 는 `,` `;` `=` 도 공백처럼 건너뛴다). 그 밖은
# 구문 오류다(열셋째 워크플로 패스: `(echo built (ok); railway up later)` 의 `;` 뒤를 명령으로 읽었는데 cmd 는 그 줄을 «예기치
# 않은» 으로 버린다. 열넷째 패스: `(…); else (…)` · `0<nul else` 는 cmd 가 돌린다)
# what cmd can read after a block-closing parenthesis; anything else is a syntax error
_CMD_BLOCK_CONTINUES = re.compile(r"(?i)[\s,;=]*(?:$|else\b|do\b|[)<>]|\d[<>])")


def _cmd_text_end(statement, start, depth):
    """글자 인자의 끝 — 블록 안이면 따옴표 밖 `)` 앞, 아니면 문장 끝 / where a text argument ends."""
    end, quote = start, None
    while end < len(statement) and (quote or not (depth and statement[end] == ")")):
        quote = (None if statement[end] == quote else quote) if quote else ('"' if statement[end] == '"' else None)
        end += 1
    return end


def _cmd_block_text(statement, depth=0):
    """블록 문장 안 echo · set · title 의 인자를 글자로 — 블록 안이면(`if … (echo …)` · `(… & echo …)`) 블록을 닫는 따옴표 밖
    `)` 까지, 블록 밖의 `do echo` · `else echo` · `if … echo` 는 문장 끝까지(열째 · 열한째 워크플로 패스: `(echo built; railway up
    is next)` 의 `;` 를 PowerShell 문장 구분으로 읽었고, 블록 밖 echo 를 첫 `)` 에서 끊었다). 따옴표(겹 · 홑 — 홑따옴표 글자는
    자식 셸 몫이다) 속은 건너뛴다. (바꾼 글자, 블록 깊이)를 돌려준다. Text of echo/set/title in a cmd statement."""
    out, i, quote = [], 0, None
    while i < len(statement):
        ch = statement[i]
        found = None if quote else _CMD_BLOCK_TEXT.match(statement, i)
        if found:
            depth += ch == "("
            end = _cmd_text_end(statement, found.end(), depth)
            out.append(statement[i:found.end()] + _cmd_literal(statement[found.end():end]))
            if end < len(statement) and not _CMD_BLOCK_CONTINUES.match(statement, end + 1):
                # 블록을 닫은 `)` 뒤를 cmd 는 이어 읽지 못한다 — 구문 오류라 돌지 않는다 / a syntax error never runs
                out.append(")" + _cmd_literal(statement[end + 1:]))
                return "".join(out), max(0, depth - 1)
            i = end
            continue
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch in "()":
            depth = depth + 1 if ch == "(" else max(0, depth - 1)
        out.append(ch)
        i += 1
    return "".join(out), depth


def _audit_unwrap(head, rest):
    """래퍼 안쪽 명령 글자 — `_prod_unwrap` 에 Git Bash 의 `cmd //c`, Bash `eval`, `Invoke-Expression` 의 매개변수(`-Command`
    값 · 공통 매개변수 — 바인더처럼 푼다)를 더한다(워크플로 패스 wf_f44bc84a-458: `eval "railway up"` ·
    `iex -Command "railway up"` 을 놓쳤다). The wrapped command text."""
    if head == "cmd":
        for k, word in enumerate(rest):
            if word.lower() in ("/c", "/k", "/r", "//c", "//k", "//r"):
                # 공백 든 인자는 겹따옴표로 싸서 넘어간다(MSYS2 · PowerShell — 열한째 워크플로 패스: `bash -c '… && ( … )'` 의
                # `&&` · 괄호를 cmd 문장 · 블록으로 읽었다). 따옴표를 이미 지닌 낱말(Start-Process 인자 목록)은 그대로다.
                # arguments with whitespace reach cmd double-quoted; words that still carry quotes stay as they are
                inner = " ".join(f'"{arg}"' if any(ch in arg for ch in " \t") and '"' not in arg else arg
                                 for arg in rest[k + 1:])
                last = inner.rfind('"')
                if inner.startswith('"') and last > 0:
                    # cmd /c 는 명령줄이 따옴표로 시작하면 첫 · 마지막 따옴표를 떼고 돈다 — 따옴표 둘이 있는 실행 파일 이름을
                    # 감싸면 그대로 둔다(cmd /?). 파일이 있는지는 글자로 알 수 없으니 두 읽기를 다 걷는다(`/c "railway up"` ·
                    # 여섯째 패스 고침의 회귀, `/c "railway run deploy.bat"` · 열두째 워크플로 패스)
                    # cmd /c strips the outer quotes unless they name an existing executable — walk both readings
                    return _cmd_calls(inner[1:last] + inner[last + 1:]) + "\n" + _cmd_calls(inner)
                return _cmd_calls(inner)
        return None
    if head == "eval":
        return " ".join(rest[1:] if rest[:1] == ["--"] else rest) or None
    if head in ("invoke-expression", "iex"):
        k = 0
        while k < len(rest):
            param = _ps_parameter(rest[k], _PS_IEX_PARAMS, {})
            if param is None:
                if rest[k].startswith("-") and len(rest[k]) > 1:
                    k += 1  # 못 푼 매개변수 낱말 / an unresolved parameter word
                    continue
                return " ".join(rest[k:])
            name, takes_value, value = param
            if takes_value and value is None:
                value = rest[k + 1] if k + 1 < len(rest) else None
                k += 1
            k += 1
            if name == "command":
                return value
        return None
    return _prod_unwrap(head, rest)


# 감사의 heredoc 구분자 — 셸은 하이픈 · 점이 든 낱말도 받는다(`<<END-NOTES`), 앞 백슬래시는 따옴표와 같다(`<<\EOF`)
# heredoc delimiters for the audit: any word, a leading backslash quotes it
_AUDIT_HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\\?[^\s'\"<>|&;()`]+)\1")
_ARITH = "arith"  # `_audit_find_heredoc` 의 산술 괄호 표지 / the arithmetic marker


def _audit_find_heredoc(line):
    """따옴표 밖이거나 명령 치환 안인 heredoc 연산자와, 치환 안이면 그 몸이 시작하는 자리 — (match, 자리 또는 None) 또는
    None. 큰따옴표 속 `$(` 안도 명령이라 센다(커밋 메시지 `"$(cat <<'EOF'` 의 본문은 데이터다). 산술 `$((` · `((` 안의
    `<<` 는 자리 옮김이다. 판정 쪽(`_prod_find_heredoc`, main 그대로)은 따옴표 안을 보지 않는다.
    The heredoc operator outside quotes or inside a command substitution, with that substitution's body start."""
    contexts, i = [], 0  # "'" · '"' · "(" · _ARITH · ("$(", 몸 시작)
    while i < len(line):
        ch = line[i]
        top = contexts[-1] if contexts else None
        if top == "'":
            if ch == "'":
                contexts.pop()
        elif top == '"':
            if ch == '"':
                contexts.pop()
            elif ch == "\\":
                i += 1
            elif line.startswith("$((", i):
                contexts.extend((_ARITH, _ARITH))
                i += 3
                continue
            elif line.startswith("$(", i):
                contexts.append(("$(", i + 2))
                i += 2
                continue
        elif ch in ("'", '"'):
            contexts.append(ch)
        elif ch == "#" and not contexts and (i == 0 or line[i - 1] in _BASH_COMMENT_AFTER):
            return None  # 주석 속 `<<'EOF'` 는 heredoc 이 아니다(워크플로 패스 wf_f44bc84a-458) / a comment
        elif ch == "\\":
            i += 1
        elif line.startswith(("$((", "(("), i):
            contexts.extend((_ARITH, _ARITH))
            i += 3 if ch == "$" else 2
            continue
        elif line.startswith("$(", i):
            contexts.append(("$(", i + 2))
            i += 2
            continue
        elif ch == "(":
            contexts.append("(")
        elif ch == ")" and top is not None:
            contexts.pop()
        elif line.startswith("<<<", i):
            i += 3
            continue
        elif line.startswith("<<", i) and _ARITH not in contexts:
            match = _AUDIT_HEREDOC.match(line, i)
            if match:
                starts = [context[1] for context in contexts if isinstance(context, tuple)]
                return match, (starts[-1] if starts else None)
        i += 1
    return None


def _audit_receiver(prefix, case_seen=False):
    """heredoc 을 받는 명령 (머리, 나머지) — 앞부분을 코드 자리의 구분자로만 나눠(`_code_split`) 마지막 단계의 명령 자리를
    본다(재지정 · 훑는 머리를 벗긴다 — `bash 2>&1 <<'EOF'` · `timeout 600 bash <<'EOF'`). 따옴표 속 `| bash` 는 받는 명령이
    아니다(워크플로 패스 wf_150f221f-097: 제목의 `#` · 백틱이 main 의 분할기를 따옴표 안에서 자르게 해 PR 본문을 명령으로
    걸었다). The (head, rest) of the command that receives a heredoc, split at code positions only."""
    mask = _audit_mask(prefix)
    segments = [part for part in _code_split(prefix, 0, mask, _segment_separators()) if part[1].strip()]
    seg_at, segment = segments[-1] if segments else (0, "")
    cut = _case_prefix(segment, case_seen, _arm_start(prefix[:seg_at]))  # case 갈래 안의 받는 명령 / in a case arm
    return _audit_stage_head(_code_split(segment[cut:], seg_at + cut, mask, ("|&", "|"))[-1][1])


def _audit_stage_head(stage):
    """단계의 (머리, 나머지) — PowerShell 대입 · 호출 연산자를 걷고(`$r = Invoke-Expression @'` · `| & pwsh -Command -`) 훑는
    머리를 벗긴다. PowerShell 괄호 식 · 형 변환(`(iex @'` · `$r = (iex @'` · `[void](iex @'`)은 그 안 첫 명령이 받는다(넷째
    워크플로 패스). 블록 · 글자 식이면 ("", []). The (head, rest) of a stage after its prefix is stripped."""
    if _CONTEXT["shell"] == "powershell":
        stage = _strip_ps_assignments(stage)
        if stage.count("(") > stage.count(")"):
            # 열린 괄호 식 안의 명령이 받는다 — 닫힌 식(`(pwsh -v) + @'`)의 here-string 은 이어 붙일 글자다(다섯째 패스)
            # the command inside a still-open parenthesis receives it; a closed expression only concatenates
            stage = _PS_EXPRESSION_OPEN.sub("", stage, count=1)
    stage = _audit_without_prefix(stage)
    return ("", []) if stage is None else _audit_peel(stage)


def _runs_piped_text(head, rest):
    """`_piped_text_mode` 가 무엇이든 돌리는가 / does it run any of its piped stdin?"""
    return _piped_text_mode(head, rest) is not None


def _piped_text_mode(head, rest):
    """파이프 뒤에서 stdin 글자 전체를 명령으로 돌리는가 — `| eval "$(cat)"` · `| bash -c "$(cat)"`(파이프는 낱말 펼치기 전에
    이어져 치환이 앞 단계 글자를 읽는다 — 다섯째 워크플로 패스). 치환이 명령 글자 전체일 때만이다(`--body "$(cat)"` 는 데이터).
    같은 명령의 heredoc 재지정은 펼치기 뒤라 해당하지 않는다. eval 은 인자를 이어 다시 읽으므로 `"$(cat)"` 이 첫 인자면 글자
    전체("all"), 뒤 인자 속이면 둘째 줄부터("after-first")가 돈다(`eval echo "$(cat)"` — 여섯째 · 일곱째 워크플로 패스).
    "all", "after-first" or None: how much of its piped stdin it runs as commands."""
    if head == "eval":
        args = rest[1:] if rest[:1] == ["--"] else rest
        if args and _STDIN_TEXT_WORD.fullmatch(args[0]):
            return "all"
        return "after-first" if any(_STDIN_TEXT_WORD.search(word) for word in args) else None
    if head in _PROD_SHELL_WRAPPERS:
        inner = _prod_shell_scan(rest)[0]
        return "all" if inner is not None and _STDIN_TEXT_WORD.fullmatch(inner.strip()) else None
    return None


def _audit_reads_commands(head, rest):
    """stdin 의 글자를 명령으로 읽는가 — `_prod_reads_stdin`(main 그대로)에서 문법만 보는 셸(`bash -n`)을 뺀다.
    Does the command read its stdin as commands? A syntax-only shell run does not."""
    if head in ("source", "."):
        return rest[:1] == ["/dev/stdin"]  # `source /dev/stdin` 은 stdin 을 스크립트로 읽는다 / reads stdin as a script
    if head in ("invoke-expression", "iex"):
        # 매개변수(`-ErrorAction Stop` · `-Verbose`)만 있고 명령 글자가 없으면 stdin 을 돌린다(셋째 워크플로 패스)
        # with parameters but no command text, iex runs its pipeline input
        return _audit_unwrap(head, rest) is None
    noexec = head in _PROD_SHELL_WRAPPERS and any(_SHELL_NOEXEC.fullmatch(word) for word in rest)
    return _prod_reads_stdin(head, rest) and not noexec


def _audit_reads_body(head, rest):
    """받는 명령이 heredoc 본문을 명령으로 읽는가 — stdin 을 읽는 셸 · PowerShell · iex · cmd 와 railway. 스크립트 파일 ·
    `-c` 를 받은 셸에게 본문은 그 스크립트의 데이터다(`timeout 60 bash ./render.sh <<'EOF'`).
    받는 명령의 마지막 낱말이 명령 값을 받는 옵션이면(`pwsh -Command @'…'@`) 본문이 그 명령이다(넷째 워크플로 패스).
    `bash -c "$(cat)" <<'EOF'` 의 치환은 재지정보다 먼저 펼쳐져 본문을 읽지 않는다 — 본문은 돌지 않는다(넷째 패스가 셋째 패스의
    반례를 반증했다). Does the receiver run the body as commands?"""
    runner = head in _PROD_SHELL_WRAPPERS or head in _PROD_PS_WRAPPERS or head == "cmd"
    if runner and rest and rest[-1].lower() in _COMMAND_VALUE_OPTIONS:
        return True
    return _audit_reads_commands(head, rest) or _is_railway(head)


def _audit_pipes_into_runner(text):
    """heredoc · here-string 뒤의 같은 파이프라인 단계가 글자를 명령으로 읽는가(`cat <<'EOF' | bash` · `|& bash` ·
    `'@ | iex`) — 코드 자리의 구분자로만 나눈다. 그 단계의 머리, 아니면 None.
    The head of a later stage of the same pipeline that reads the text as commands, or None."""
    mask = _audit_mask(text)
    seg_at, segment = _code_split(text, 0, mask, _segment_separators())[0]
    later = [_audit_stage_head(stage) for _, stage in _code_split(segment, seg_at, mask, ("|&", "|"))[1:]]
    return next((head for head, rest in later if _audit_reads_body(head, rest) or _runs_piped_text(head, rest)), None)


def _audit_without_heredoc_data(text, foreign=None):
    """감사용 heredoc · here-string 데이터 빼기 — 판정 쪽(`_prod_without_heredoc_data`, main 그대로)보다 정밀하다. 큰따옴표 속
    명령 치환 안의 heredoc 도 heredoc 이고, 치환 안이면 `EOF)` 로 붙여 쓴 줄에서 닫히며(bash 5.3), 닫는 줄이 없으면 끝까지
    데이터다. 본문을 돌리는 받는 명령(앞부분 전체의 마지막 명령 · 치환 몸의 첫 명령 · 뒤 파이프)이면 본문을 남긴다.
    here-string 을 여는 `@'` · `@"` 는 걷는다 — 남기면 닫히지 않은 따옴표로 보여 뒤가 모두 따옴표 안이 된다(워크플로 셋째 패스).
    본문을 받는 셸이 지금 셸과 다르면(`bash -c @'…'@` · `pwsh -Command - <<'EOF'` · cmd) 그 본문은 foreign 에 (셸, 글자)로 넘겨
    받는 셸의 규칙으로 따로 걷게 한다(여덟째 워크플로 패스: 바깥 셸 규칙으로 걸어 Bash 배열 · case 패턴을 머리로 읽었다).
    Drop heredoc and here-string data for the audit, more precisely than the verdict side."""
    powershell = _CONTEXT["shell"] == "powershell"
    lines = text.split("\n")
    kept, i, case_depth = [], 0, 0
    while i < len(lines):
        line = lines[i]
        i += 1
        here = _PROD_PS_HERESTRING.search(line) if powershell else None
        if here and _audit_quoted_at(line, here.start()):
            here = None  # `Select-String -Pattern '@'` 의 `@'` 는 글자다(넷째 워크플로 패스) / quoted text, not an opener
        found = None if here else _audit_find_heredoc(line)
        match, inner = found if found else (None, None)
        if not here and not match:
            kept.append(line)
            case_depth = _case_depth(line, case_depth)
            continue
        start = (here or match).start()
        kept.append(line[:start] if here else line)
        # 묶음(`( … )` · `{ …; }`)이 받으면 heredoc 은 묶음의 stdin 이라 안쪽 마지막 명령이 받고, 그 `$(cat)` 도 그것을 읽는다
        # (다섯째 · 여섯째 워크플로 패스)
        # a group passes the heredoc to its last command (and to a `$(cat)` inside)
        prefix = line[:start].rstrip()
        grouped = prefix.endswith((")", "}"))
        receiver = _audit_receiver(prefix[:-1] if grouped else line[:start], case_depth > 0)
        runner = receiver[0] if _audit_reads_body(*receiver) or (grouped and _runs_piped_text(*receiver)) else None
        if runner is None and inner is not None:
            inner_receiver = _audit_receiver(line[inner:start])
            runner = inner_receiver[0] if _audit_reads_body(*inner_receiver) else None
        if runner is None and match is not None:
            runner = _audit_pipes_into_runner(line[match.end():])
        case_depth = _case_depth(line[:start], case_depth)  # heredoc 줄의 case 머리도 센다(다섯째 워크플로 패스)
        body, closing = [], None
        delimiter = match.group(2).lstrip("\\") if match else None
        while i < len(lines):
            candidate = lines[i]
            if here and candidate.startswith(here.group(1) + "@"):
                closing = candidate[2:]
                break
            if match and candidate.strip() == delimiter:
                closing = ""
                break
            if match and inner is not None and candidate.lstrip("\t").startswith(delimiter + ")"):
                closing = candidate.lstrip("\t")[len(delimiter):]
                break
            body.append(candidate)
            i += 1
        i += 1  # 닫는 줄 / the closing line
        if closing:
            kept.append(closing)  # 닫는 글자 뒤(`)"` · `| iex`)는 명령이다 / what follows the closing mark is a command
            runner = runner or _audit_pipes_into_runner(closing)
        literal = here.group(1) == "'" if here else bool(match.group(1)) or match.group(2).startswith("\\")
        if runner:
            shell = _inner_shell(runner)
            if foreign is not None and (shell != _CONTEXT["shell"] or runner == "cmd"):
                joined = "\n".join(body)
                foreign.append((shell, _cmd_calls(joined) if runner == "cmd" else joined))
                if not literal:
                    # 바깥 셸이 먼저 펼친다 — 그 치환은 바깥 규칙으로(아홉째 워크플로 패스) / the outer shell expands first
                    kept.extend(_live_bodies(joined, powershell))
            else:
                kept.extend(body)
        elif not literal:
            kept.extend(_live_bodies("\n".join(body), powershell))
    return "\n".join(kept)


def _live_bodies(text, powershell, depth=0):
    """heredoc · 펼치는 here-string 본문에서 펼쳐지는 치환 몸 — `$( )` · Bash 백틱(셋째 워크플로 패스). `<( )` · PowerShell
    `@( )` 는 글자지만 그 안의 `$( )` 는 펼쳐진다(넷째 워크플로 패스). Bodies that expand inside a heredoc body."""
    for at, body in _audit_substitutions(text, string_body=True):
        if text.startswith("$(", at) or (not powershell and text[at] == "`"):
            yield body
        elif depth < _PROD_MAX_DEPTH:
            yield from _live_bodies(body, powershell, depth + 1)


def _audit_quoted_at(line, position):
    """그 자리가 PowerShell 따옴표 안인가 — 홑따옴표 밖의 백틱은 다음 글자를 글자로 만든다(`"4`" wide"` — 워크플로 패스
    wf_150f221f-097). Is the position inside a PowerShell quote? A backtick escapes outside single quotes."""
    quote, escaped = None, False
    for ch in line[:position]:
        if escaped:
            escaped = False
        elif ch == "`" and quote != "'":
            escaped = True
        elif quote:
            quote = None if ch == quote else quote
        elif ch in ("'", '"'):
            quote = ch
    return quote is not None


# PowerShell 주석이 시작될 수 있는 앞 글자(낱말 시작) / characters after which `#` begins a PowerShell comment
_PS_COMMENT_AFTER = " \t\n;|&(){}"
# Bash 주석이 시작될 수 있는 앞 글자 / characters after which `#` begins a Bash comment
_BASH_COMMENT_AFTER = " \t\n;|&()<>"


def _audit_substitutions(text, string_body=False):
    """감사용 치환 몸 (자리, 몸) — 판정 쪽(main 그대로)과 달리 주석을 안다: 주석 속 따옴표는 따옴표를 열지 않고 주석 속
    치환은 돌지 않는다(주석의 아포스트로피가 뒤 `$(railway status)` 를 가렸다 — 워크플로 셋째 패스). string_body 면 heredoc ·
    here-string 본문이라 따옴표 · `#` 가 글자다. PowerShell 은 따옴표 · 주석 밖 맨 괄호 · 블록도 낸다(`_ps_code_blocks`).
    Substitution bodies for the audit, comment-aware; in string bodies quotes and `#` are text."""
    powershell = _CONTEXT["shell"] == "powershell"
    openers = ("$(", "@(") if powershell else ("$(", "<(", ">(")
    escape = "`" if powershell else "\\"
    comment_after = _PS_COMMENT_AFTER if powershell else _BASH_COMMENT_AFTER
    bodies, i, quote = [], 0, None
    while i < len(text):
        ch = text[i]
        if quote == "'":
            quote = None if ch == "'" else quote
            i += 1
        elif ch == escape and i + 1 < len(text):
            i += 2
        elif not string_body and quote is None and ch == "'":
            quote = "'"
            i += 1
        elif not string_body and ch == '"':
            quote = None if quote == '"' else '"'
            i += 1
        elif not string_body and quote is None and ch == "#" and (i == 0 or text[i - 1] in comment_after):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        elif text.startswith(openers, i):
            j, closed = _audit_paren_end(text, i + 2, escape)
            bodies.append((i, text[i + 2: j - 1 if closed else j]))
            i = j
        elif ch == "`" and not powershell:
            end = text.find("`", i + 1)
            end = len(text) if end < 0 else end
            bodies.append((i, text[i + 1:end]))
            i = end + 1
        else:
            i += 1
    if powershell and not string_body:
        bodies.extend(_ps_code_blocks(text))
    return bodies


# 치환 몸 속 명령 자리의 case · esac — 줄 처음 · `;` `&` `|` `(` `)` `{` · then · do · else 뒤(열째 워크플로 패스: 여러 줄 몸의
# 둘째 줄 case 와 `;;` 없는 마지막 갈래 뒤 esac 를 놓쳤다). case 는 같은 줄의 `… in` 까지가 머리다(주제에 겹친 치환이 올 수
# 있다 — 열한째 워크플로 패스: `echo what to do case by case` 의 `do case` 가 없는 case 를 열었다). 주석은 몸 끝 찾기가 건너뛴다.
# a case head or esac at a command position inside a substitution body
_BODY_CASE_WORD = re.compile(r"(?:(?<=[\n;&|(){])|(?<=\bthen)|(?<=\bdo)|(?<=\belse))[ \t]*(case)(?=[ \t]+[^\n]*?[ \t]in(?:\s|$))"
                             r"|(?<=[\n;&])[ \t]*(esac)(?=[\s;&|)]|$)")  # esac 는 `;;` · `;&` · 줄바꿈 뒤, 온 낱말(`esacfoo)` 는 패턴)


@functools.lru_cache(maxsize=8)
def _body_case_words(text):
    """text 속 명령 자리 case · esac 의 {자리: 낱말} — 치환마다 남은 글자를 다시 훑지 않게 글자마다 한 번(열째 워크플로 패스의
    시간 측정: 치환 2000개에서 제곱으로 늘었다). Command-position case/esac positions, computed once per text."""
    return {found.start(found.lastindex): found.group(found.lastindex) for found in _BODY_CASE_WORD.finditer(text)}


def _audit_paren_end(text, start, escape):
    """치환 몸이 끝난 다음 자리와 닫혔는가 — 몸 속 따옴표 · 이스케이프 안의 괄호는 세지 않는다(`sed 's/\\([^)]*\\)/'` 의 `)`
    가 몸을 일찍 닫아 남은 `railway whoami)` 를 알 수 없는 하위 명령으로 막았다 — 워크플로 패스 wf_150f221f-097). 따옴표가
    닫히지 않으면 괄호만 센다. The end of a substitution body, quote-aware; parentheses only when a quote stays open."""
    for aware in (True, False):
        # 몸 속 명령 자리의 case · esac(`_body_case_words`) — 갈래 패턴의 `)` 가 몸을 닫지 않게(여덟째 워크플로 패스), 인자 속
        # 낱말(`grep -c case`)은 세지 않는다(아홉째 워크플로 패스)
        # command-position case/esac inside the body, so an arm pattern's `)` does not close it
        words = _body_case_words(text) if aware else {}
        depth, j, quote, cases = 1, start, None, []  # cases — 열린 case 마다 그 안의 짝 괄호 수 / per open case
        while j < len(text) and depth:
            ch = text[j]
            if aware and quote:
                quote = None if ch == quote else quote
                j += 2 if ch == escape and quote == '"' else 1
                continue
            if aware and ch == escape:
                j += 2
                continue
            if aware and ch == "#" and text[j - 1] in " \t\n;&|()":
                # 몸 속 주석은 줄 끝까지 — 그 안의 괄호 · case 낱말은 세지 않는다(열한째 워크플로 패스: `# handle the else case`
                # 가 case 를 열었다) / a comment runs to the end of the line
                newline = text.find("\n", j)
                j = len(text) if newline < 0 else newline
                continue
            word = words.get(j)
            if word == "case":
                cases.append(0)
            elif word and cases:
                cases.pop()
            if aware and ch in ("'", '"'):
                quote = ch
            elif ch == "(":
                depth += 1
                if aware and cases:
                    cases[-1] += 1
            elif ch == ")":
                if aware and cases and cases[-1] == 0:
                    pass  # 갈래 패턴을 닫는 괄호 / closes an arm pattern
                else:
                    depth -= 1
                    if aware and cases:
                        cases[-1] -= 1
            j += 1
        if depth == 0 or not aware:
            return j, depth == 0
    return len(text), False


def _ps_code_blocks(text):
    """PowerShell 의 따옴표 · 주석 밖 맨 바깥 `(…)` · `{…}` 가운데 쓰인 자리에서 도는 것의 (자리, 몸) — 하위 식 · 스크립트
    블록(`Write-Output (railway status)` · `% { railway status }` · if/else 의 블록). 정의만 하는 블록(`$sb = { … }` ·
    `function f { … }`)은 내지 않는다. `$(…)` · `@(…)` 는 위 순회가 내므로 건너뛰고, `${이름}` 은 변수다. 안쪽 블록은 그 몸을
    볼 때 다시 찾는다. Top-level PowerShell (…) and {…} outside quotes and comments that run where written."""
    found, stack, start, i = [], [], 0, 0  # stack — "'" · '"' · "${" · "$(" · "(" · "{"
    closes = {")": ("(", "$("), "}": ("{",)}
    while i < len(text):
        ch = text[i]
        top = stack[-1] if stack else None
        if top == "'":
            if ch == "'":
                stack.pop()
        elif top == "${":
            if ch == "}":
                stack.pop()
        elif ch == "`":
            i += 1  # 이스케이프 — 다음 글자는 글자다 / an escape
        elif top == '"':
            if ch == '"':
                stack.pop()
            elif text.startswith("$(", i):
                stack.append("$(")
                i += 1
        elif ch in ("'", '"'):
            stack.append(ch)
        elif text.startswith("<#", i):
            end = text.find("#>", i + 2)
            i = len(text) if end < 0 else end + 2
            continue
        elif ch == "#" and (i == 0 or text[i - 1] in _PS_COMMENT_AFTER):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
            continue
        elif text.startswith("${", i):
            stack.append("${")
            i += 1
        elif text.startswith(("$(", "@("), i):
            stack.append("$(")
            i += 1
        elif ch in ("(", "{"):
            if not stack:
                start = i
            stack.append(ch)
        elif top is not None and top in closes.get(ch, ()):
            stack.pop()
            if not stack and top in ("(", "{") and _ps_block_runs(text, start):
                found.append((start, text[start + 1:i]))
        i += 1
    if stack and stack[0] in ("(", "{") and _ps_block_runs(text, start):
        found.append((start, text[start + 1:]))  # 닫히지 않은 블록 / an unclosed block runs to the end
    return found


# 블록을 정의만 하는 앞부분 — 대입(`$sb = {`) · 정의(`function f {` · `function f($x) {` · `class C {`)
# what precedes a block that is only defined: an assignment or a definition
_PS_DEFINES_BLOCK = re.compile(
    r"(?i)(?:(?<![=!<>])[-+*/]?=|\b(?:function|filter|workflow|class|enum)\s+[\w:.-]+\s*"
    r"(?::\s*[\w.]+(?:\s*,\s*[\w.]+)*\s*)?(?:\([^()]*\))?"
    r"|(?<![\w-])-value|\[scriptblock\])\s*$")


def _ps_block_runs(text, start):
    """그 블록이 쓰인 자리에서 도는가 — 정의만 하는 스크립트 블록(`$sb = { … }` · `function f { … }`)이면 False. 해시
    테이블 `@{ … }` 과 괄호 `( … )` 는 만들 때 돈다. Does the block at start run where it is written?"""
    before = text[max(0, start - 300):start].rstrip(" \t\n")
    return not (text[start] == "{" and not before.endswith("@") and _PS_DEFINES_BLOCK.search(before))


def _audit_mask(text):
    """글자마다의 자리 — c(코드) · s(홑따옴표 · `$'…'`) · d(겹따옴표) · e(겹따옴표 안의 이스케이프된 글자) · m(주석 ·
    PowerShell `<# … #>`) · b(정의만 한 PowerShell 블록 안의 코드). 감사가 단계 · 치환이 코드 자리에서 시작하는지 본다.
    여는 따옴표 글자는 코드 자리다(따옴표로 감싼 실행 파일 경로의 낱말 시작).
    Per-character position for the audit: code, quotes, escaped, comment, code inside a block that is only defined."""
    powershell = _CONTEXT["shell"] == "powershell"
    escape = "`" if powershell else "\\"
    comment_after = _PS_COMMENT_AFTER if powershell else _BASH_COMMENT_AFTER
    # defined — PowerShell 코드의 `{` 마다 정의만 하는 블록인가 · nest — 큰따옴표 속 `$( … )` 마다 그 안 괄호 깊이
    # defined: per PowerShell code brace, is the block only defined; nest: paren depth inside each "$( … )"
    states, state, defined, nest, i = [], "c", [], [], 0
    while i < len(text):
        ch = text[i]
        code = "b" if any(defined) else "c"
        # 정의만 한 블록 안의 큰따옴표 글자도 b — 그 속 `"$(…)"` 는 정의될 뿐 돌지 않는다(워크플로 패스 wf_150f221f-097)
        # double-quoted text inside a block that is only defined is b too
        quoted = "b" if any(defined) else "d"
        if state == "m":
            state = "c" if ch == "\n" else "m"
            states.append(code if state == "c" else "m")
        elif state == "k":
            if text.startswith("#>", i):
                states.extend("mm")
                state, i = "c", i + 2
                continue
            states.append("m")
        elif state in ("s", "a"):
            if state == "a" and ch == "\\" and i + 1 < len(text):
                states.extend("ss")
                i += 2
                continue
            states.append("s")
            state = "c" if ch == "'" else state
        elif ch == escape and i + 1 < len(text):
            # 이스케이프된 글자는 코드에서도 e — `\\;` 은 구분자가 아니다 / an escaped character is never a separator
            states.extend((quoted, "e") if state == "d" else (code, "e"))
            i += 2
            continue
        elif state == "d" and text.startswith("$(", i):
            # 큰따옴표 속 명령 치환은 다시 코드다(그 안의 따옴표 · 구분자) / a substitution inside double quotes is code
            states.extend((quoted, quoted))
            nest.append(0)
            state, i = "c", i + 2
            continue
        elif state == "d":
            states.append(quoted)
            state = "c" if ch == '"' else "d"
        elif nest and ch == "(":
            nest[-1] += 1
            states.append(code)
        elif nest and ch == ")":
            if nest[-1]:
                nest[-1] -= 1
                states.append(code)
            else:
                nest.pop()
                states.append(quoted)
                state = "d"
        elif powershell and text.startswith("<#", i):
            states.extend("mm")
            state, i = "k", i + 2
            continue
        elif not powershell and text.startswith("$'", i):
            states.extend((code, code))
            state, i = "a", i + 2
            continue
        elif ch in ("'", '"'):
            states.append(code)
            state = "s" if ch == "'" else "d"
        elif ch == "#" and (i == 0 or text[i - 1] in comment_after):
            states.append("m")
            state = "m"
        elif powershell and ch == "{":
            states.append(code)
            defined.append(not _ps_block_runs(text, i))
        elif powershell and ch == "}" and defined:
            defined.pop()
            states.append("b" if any(defined) else "c")
        else:
            states.append(code)
        i += 1
    return "".join(states)


def decide_mcp_production_access(tool_name):
    """운영 MCP 도구의 운영 접근 사유 — 읽기 도구 · 무관한 서버면 None.
    Production-access reason for a Railway/Supabase MCP tool; None for reads and unrelated servers."""
    if not tool_name.startswith("mcp__") or "__" not in tool_name[5:]:
        return None
    server, tool = tool_name[5:].rsplit("__", 1)
    server = server.lower()
    if "railway" in server:
        return None if tool in _PROD_RAILWAY_READS else f"Railway MCP `{tool}` — 운영 실행 · 변경"
    if "supabase" in server:
        return None if tool in _PROD_SUPABASE_MCP_READS else f"Supabase MCP `{tool}` — DB SQL · 변경"
    return None


# AntiGravity 위임 — agy 셸이 이 훅 밖에서 돈다. 실행 도구는 계획 모드(`agyMode: "plan"`)이고 권한 건너뛰기가 아닐 때만,
# 관리 도구는 읽기 동작만 통과한다. 셸을 돌리지 않는 도구(결과 · 상태 · 취소 · 되돌리기 · 로그인)는 둔다 — 그 밖의 모르는
# 도구는 막는 쪽이다(원장 #1940 «정할 것» 7 · 11-28 사용자 «둘 다 막기»). 시험 = test_monitor_and_delegation_gate.py.
# AntiGravity runs the agy shell outside this hook: runners pass only in plan mode, admin only for reads, unknown tools deny.
_AG_PREFIX = "mcp__plugin_antigravity-delegate_antigravity-delegate__"
_AG_RUNNERS = frozenset({"delegate_to_antigravity", "start_ag_task"})
_AG_SESSION_QUIET = frozenset({"list", "close"})
# 실행 도구에서 아는 인자 — 나머지는 도는 폴더를 바꾸거나 가릴 수 있어 막는다(모르는 이름 포함).
# Runner arguments we know; anything else may change or hide the folder a run works in, so it denies.
_AG_KNOWN_ARGS = frozenset({
    "title", "instructions", "prompt", "action", "lockedPaths", "verifyUrl", "acceptanceCriteria", "timeoutSec",
    "model", "effort", "agent", "agyMode", "sandbox", "dangerouslySkipPermissions", "jsonSchema",
    "disableSlashCommands", "rawPrompt", "workspaceRoot", "addDirs"})
_AG_ADMIN_READS = frozenset({"mcp_list", "remote_status", "changelog"})
_AG_QUIET = frozenset({"get_ag_job", "cancel_ag_job", "list_ag_artifacts", "list_ag_capabilities",
                       "check_ag_environment", "get_ag_usage", "ag_auth", "rollback_ag_task"})


# Grok 의 계획 모드 — 셸 · 편집은 Grok 이 거부하지만 파일은 읽는다. 나머지 Grok 실행 도구는 permissions.deny 가 막는다.
# Grok's plan mode declines the shell and edits but still reads files; its other runners are in permissions.deny.
_GROK_PLAN = "mcp__plugin_grok_grok-build__grok_build_plan"
# 아는 인자 — 나머지는 준 폴더가 아닌 곳에서 돌게 할 수 있어 막는다(모르는 이름 포함).
# Arguments we know; anything else may make the run work outside the given folder, so it denies.
_GROK_KNOWN_ARGS = frozenset({"prompt", "cwd", "effort", "model", "max_turns", "timeout_ms", "sandbox", "resume", "continue",
                              "fork_session"})


_UNMEASURED = 0  # 어느 폴더에서 도는지 모르는 위임 — 잴 수 없는 값 / a delegation whose folder is unknown


def _repo_root(path):
    """그 폴더가 든 리포의 뿌리(.git 이 있는 가장 가까운 위쪽) — 리포가 아니면 그 폴더 / nearest folder with .git."""
    here = path
    while not os.path.exists(os.path.join(here, ".git")):
        parent = os.path.dirname(here)
        if parent == here:
            return path
        here = parent
    return here


def _grok_session_folders(session):
    """이어갈 Grok 세션이 돈 폴더들 — 이어가기는 이번 cwd 가 아니라 거기서 돈다. 실행 기록에 없으면 잴 수 없는 값.
    Folders a resumed Grok session ran in (a resume ignores the given cwd), or the unmeasured mark when unrecorded."""
    folders = []
    try:
        with open(os.path.expanduser("~/.grok-build/history.jsonl"), encoding="utf-8", errors="replace") as rows:
            for line in rows:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("sessionId") == session:
                    folders.append(row.get("resumedCwd") or row.get("worktreePath") or row.get("cwd") or _UNMEASURED)
    except OSError:
        pass  # 기록을 못 읽으면 모르는 세션이다 — 아래에서 잴 수 없는 값이 된다 / unreadable history: unmeasured below
    return folders or [_UNMEASURED]


def _delegated_folder_reason(tool, folders):
    """맡긴 모델이 읽을 폴더에 .env 꼴 파일이 있거나 잴 수 없으면 사유, 아니면 None — 읽은 파일은 다른 회사 모델로 간다.
    빠뜨린 폴더 · 상대 경로는 도구 서버의 폴더에서 풀려 훅이 알 수 없다 — 절대 경로만 잰다.
    Why a delegation may not work in these folders: a .env-like file inside, or a folder that cannot be measured
    (a missing or relative one resolves against the tool server's own folder)."""
    for path in folders:
        found = None
        if isinstance(path, str) and os.path.isabs(path) and os.path.isdir(path):
            # 준 폴더와 리포 뿌리를 둘 다 잰다 — 뿌리의 순회는 건너뛰는 폴더 안을 보지 않는다. 링크는 실제 자리로 푼다.
            # Both the given folder and its repo root: the root walk skips some folders. Links resolve first.
            path = os.path.realpath(path)
            walks = [_walk_dotenv(place, True) for place in dict.fromkeys((path, _repo_root(path)))]
            found = None if None in walks else sum(walks, [])
        if found is None:
            return f"{tool} — 위임의 작업 폴더를 잴 수 없다"
        if found:
            return f"{tool} — 위임의 작업 폴더에 .env 꼴 파일이 있다"
    return None


def decide_delegation(tool_name, tool_input):
    """위임 도구(AntiGravity · Grok 계획)의 차단 사유 — .env 가 없는 폴더의 계획 모드 실행 · 읽기 · 셸 없는 도구 · 다른
    서버면 None. / Why a delegation is denied; None for plan-mode runs in a folder without a .env, reads, shell-free
    tools and other servers."""
    args = tool_input if isinstance(tool_input, dict) else {}
    if tool_name == _GROK_PLAN:
        folders = [args.get("cwd")]
        if args.get("resume"):
            folders += _grok_session_folders(args["resume"])
        if args.get("continue") or any(value for key, value in args.items() if key not in _GROK_KNOWN_ARGS):
            folders.append(_UNMEASURED)
        return _delegated_folder_reason("Grok `grok_build_plan`", folders)
    if not tool_name.startswith(_AG_PREFIX):
        return None
    tool = tool_name[len(_AG_PREFIX):]
    plan = args.get("agyMode") == "plan" and not args.get("dangerouslySkipPermissions")
    if tool in _AG_RUNNERS or (tool == "ag_session" and args.get("action") not in _AG_SESSION_QUIET):
        if not plan:
            return f"AntiGravity `{tool}` — 계획 모드가 아닌 위임 실행"
        extra = args.get("addDirs") or []
        folders = [args.get("workspaceRoot"), *(extra if isinstance(extra, list) else [extra])]
        if any(value for key, value in args.items() if key not in _AG_KNOWN_ARGS):
            folders.append(_UNMEASURED)
        return _delegated_folder_reason(f"AntiGravity `{tool}`", folders)
    if tool == "ag_session":
        return None
    if tool == "ag_cli_admin":
        return None if args.get("action") in _AG_ADMIN_READS else "AntiGravity `ag_cli_admin` — agy 설정 · 데몬 · 바이너리 변경"
    return None if tool in _AG_QUIET else f"AntiGravity `{tool}` — 셸을 도는지 모르는 도구(막는 쪽)"


def _emit_delegation_deny(tool, reason):
    """위임 실행 차단 출력 — 다시 부르는 길(계획 모드 · 폴더)을 늘 함께 알린다 / always with the way to call it again."""
    _record_denial("delegation", reason.rpartition(" — ")[2], tool)
    output = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                f"[위임 실행] {tool} 차단 — 위임한 셸 · 파일 읽기는 이 리포의 훅을 거치지 않는다 (원장 #1940 «정할 것» 7)\n\n"
                f"사유: {reason}\n\n"
                "→ 작업 폴더(`cwd` · `workspaceRoot`)는 .env 가 없는 워크트리의 절대 경로로 꼭 준다. AntiGravity 검토는 계획 모드"
                "(`agyMode: \"plan\"`)로 부른다. 도는 폴더를 알 수 없는 이어가기는 새 호출로 바꾸고, 훅이 모르는 인자는 뺀다. "
                "탐침은 결과로 받아 Claude 가 셸에서 돌린다(docs/workflow/verify.md 6). "
                "agy 설정 · 데몬 · 갱신은 사용자가 직접 한다."
            ),
        }
    }
    print(json.dumps(output, ensure_ascii=True))
    return 0


def _mcp_production_channel(tool_name):
    """허용된 운영 MCP 읽기 도구의 감사 채널(`Railway MCP get_logs`) — 운영 MCP 가 아니면 None. 도구 이름은 하네스가
    정한 고정 이름이라 그대로 적고, 도구 입력(배포 ID 등)은 적지 않는다.
    The audit channel of an allowed production MCP read; tool names are fixed identifiers, inputs are never written."""
    if not tool_name.startswith("mcp__") or "__" not in tool_name[5:]:
        return None
    server, tool = tool_name[5:].rsplit("__", 1)
    server = server.lower()
    if "railway" in server and tool in _PROD_RAILWAY_READS:
        return f"Railway MCP {tool}"
    if "supabase" in server and tool in _PROD_SUPABASE_MCP_READS:
        return f"Supabase MCP {tool}"
    return None


# 거부 기록 — 회고가 정밀도(오탐)를 센다(원장 #1917 M02 P1-5). 값 · 명령 글자는 남기지 않는다: 시각 · 종류 · 사유 ·
# 하네스 표지 · 명령 sha256 · 길이만. 기본 자리는 리포 밖 `~/.scamanager/hook-denials.jsonl`, SCAMANAGER_HOOK_LOG 로 바꾼다.
# Denial records for the retro's precision count: time, kind, reason, harness origin, command sha256 and length only.
_DENIAL_LOG_ENV = "SCAMANAGER_HOOK_LOG"

# 하네스 표지 — 하네스가 넣는 session_id · tool_use_id 를 기록에 남긴다. 둘 다 없으면 «synthetic»: 훅을 직접 부른 탐침 ·
# 시험이다 — 시각 경계로는 그 줄을 못 가른다(원장 #1963 N03 P2-17 · P2-11). 식별자 꼴이 아닌 값은 적지 않는다.
# 호출마다 main() 이 새로 정한다(한 호출의 표지가 다음 호출에 남지 않게).
# Harness ids on each record; neither present means a synthetic call (a probe or a test). Reset on every main().
_HARNESS_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_ORIGIN = {"synthetic": True}


def _set_origin(payload):
    """이 호출의 하네스 표지를 정한다 — 어떤 입력에도 예외를 내지 않는다 / never raises."""
    ids = {}
    if isinstance(payload, dict):
        for key, field in (("session_id", "session"), ("tool_use_id", "tool_use")):
            value = payload.get(key)
            if isinstance(value, str) and _HARNESS_ID.fullmatch(value):
                ids[field] = value
    _ORIGIN.clear()
    _ORIGIN.update(ids or {"synthetic": True})


def _append_record(env_name, file_name, fields, subject):
    """값 없는 기록 한 줄 — 시각 · fields · 하네스 표지 · 명령 sha256 · 길이. 못 써도 판정은 그대로다(기록은 계기이지
    관문이 아니다).
    Append one value-free record (time, fields, harness origin, command sha256 and length); a write failure never
    changes the verdict."""
    path = os.environ.get(env_name) or os.path.join(os.path.expanduser("~"), ".scamanager", file_name)
    subject = subject or ""
    line = json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **fields, **_ORIGIN,
                       "sha256": hashlib.sha256(subject.encode("utf-8", "replace")).hexdigest(), "len": len(subject)},
                      ensure_ascii=True)
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        return  # 기록을 못 써도 판정은 막지도 풀지도 않는다 / logging never decides


def _record_denial(kind, reason, subject):
    """거부 한 줄 / one denial record."""
    _append_record(_DENIAL_LOG_ENV, "hook-denials.jsonl", {"kind": kind, "reason": reason}, subject)


# 감사 기록 — 허용된 운영 채널 호출(railway 읽기 · 운영 MCP 읽기 도구 · 운영 채널 스크립트). 회고가 «읽기 전용 확인» 같은
# 서술을 이 기계 기록과 대 본다(원장 #1917 M02 P2-3 ②). 거부 기록과 같은 값 없는 꼴이고 채널은 고정 어휘뿐이다. 기본 자리는
# 리포 밖 `~/.scamanager/hook-production-allows.jsonl`, SCAMANAGER_HOOK_AUDIT_LOG 로 바꾼다. 막힌 호출은 거부 기록에만 간다.
# Audit records of allowed production-channel calls, so a retro can check narratives against them; value-free.
_AUDIT_LOG_ENV = "SCAMANAGER_HOOK_AUDIT_LOG"


def _record_allowed(channels, subject):
    """허용된 운영 채널 호출 한 줄(채널은 겹치지 않게) / one audit record of an allowed production-channel call."""
    _append_record(_AUDIT_LOG_ENV, "hook-production-allows.jsonl",
                   {"kind": "production-allowed", "channels": list(dict.fromkeys(channels))}, subject)


def _emit_production_deny(tool, reason, subject=""):
    """운영 접근 차단 출력 — 대안(사용자의 `!` 실행 · 자율 읽기)을 늘 함께 알린다.
    Emit the production-access denial, always with the alternative."""
    # 기록에는 « — » 뒤의 정적 범주만 — 앞쪽은 명령 낱말(하위 명령 자리에 온 값 · 둘째 낱말)을 품는다(AntiGravity 교차
    # 검토: `railway --token 값 status` 의 값이 사유째 남았다). 에이전트에게 보이는 사유는 그대로 둔다.
    # The record keeps only the static category after « — »; the part before it embeds command words.
    _record_denial("production", reason.rpartition(" — ")[2], subject or tool)
    output = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                f"[운영 접근] {tool} 실행 차단 — 운영은 행위로 가른다 (CLAUDE.md · 회고 원장 L02)\n\n"
                f"사유: {reason}\n\n"
                "운영 컨테이너 코드 실행 · 운영 변수를 넣은 실행 · 배포 · 변수 · 환경 변경 · 운영 DB 쓰기 SQL 은\n"
                "사용자가 직접 실행한다. 2026-10-25 에 에이전트 측정 코드가 운영 워커 쓰기를 25시간 막았다.\n\n"
                "→ 사용자에게 이 명령과 목적을 보여 주고 `! <명령>` 으로 실행해 달라고 요청하세요.\n"
                f"자율로 되는 읽기: {_PROD_SAFE_READS}\n"
                f"운영 DB 읽기는 관측 역할(허용 컬럼 · 읽기 전용)로 `{_PROD_SAFE_DB_READ}` — 자율.\n"
                "실패한 배포 재시도 · 크래시 재시작은 조건(main 최신 커밋 · CI 초록 · 교체 중 아님)을 확인하는\n"
                f"`{_PROD_SAFE_REDEPLOY}` 로 자율 — `--check` 로 조건부터 본다."
            ),
        }
    }
    print(json.dumps(output, ensure_ascii=True))
    return 0


def _make_stdout_safe():
    """Windows cp949 stdout 에서 이모지/한글 출력 크래시 방지 — UTF-8 재구성(errors=replace).
    Guard against the cp949 emoji/Korean print crash on Windows (UTF-8, replace on miss).

    현재 출력은 `ensure_ascii=True` JSON 뿐이라 크래시 경로가 없지만, 차단 사유 문구를
    한 줄 추가하는 순간 훅이 죽는다 — 그 형태가 실제로 doc_review_gate.py 를 죽였다.
    No crash path today (ASCII-only JSON), but one Korean reason string would introduce one —
    which is exactly what killed doc_review_gate.py.
    """
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass  # 캡처된 stream 등 reconfigure 미지원 — 무시 / captured streams: ignore


# 판정 불가일 때 막는 표지 — 운영 · 자격에 닿을 수 있는 글자다. 판정이 예외로 끝났거나 입력이 JSON 객체가 아닐 때만 쓴다.
# 부분문자열로 넓게 잡는다 — 틀리면 막는 쪽이고, 막힌 호출은 사유를 보고 사용자 `!` 로 돌린다.
# Markers that deny a call the verdict could not judge (it raised, or the payload was not a JSON object).
# Matched as substrings on purpose: a false hit denies, and the denied call goes to the user's `!`.
#   운영 = railway · supabase · psql · pg_dump · postgres · observe_db · database_url,
#   자격 = env(`.env` · printenv · `Env:` · environ 을 함께 덮는다) · secret · token · password · credential.
_UNJUDGED_MARKERS = ("railway", "supabase", "psql", "pg_dump", "postgres", "observe_db", "database_url",
                     "env", "secret", "token", "password", "credential")


def _emit_unjudged(text, why):
    """판정 불가 — 운영 · 자격 표지가 있으면 deny, 없으면 막지 않고 에이전트(additionalContext) · 사람(systemMessage)에게 알린다.

    훅 고장 하나로 모든 셸이 막히지 않게 표지로 가른다. 훅 프로세스 자체가 죽거나 시간을 넘기면 settings 의
    `onFailure: "block"` 이 그 호출을 막는다. `why` 에는 예외의 이름만 싣는다 — 예외 메시지는 명령 글자를 담을 수 있다.
    The verdict could not be reached: deny when the text carries a production/credential marker, else only say so.
    """
    lowered = (text or "").lower()
    marker = next((m for m in _UNJUDGED_MARKERS if m in lowered), None)
    if marker:
        _record_denial("unjudged", f"판정 불가({why}) · 표지 «{marker}»", text)
        output = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": (
                    f"[판정 불가] credential · 운영 접근 훅이 이 호출을 판정하지 못했다({why}) — "
                    f"운영 · 자격 표지 «{marker}» 가 있어 막는다.\n\n"
                    "→ 사용자에게 이 명령과 목적을 보여 주고 `! <명령>` 으로 실행해 달라고 요청하거나, "
                    "훅(.claude/hooks/block_credential_dump.py)을 워크트리에서 고친 뒤 다시 시도하세요."
                ),
            }
        }
    else:
        note = (f"⚠️ credential · 운영 접근 훅이 이 호출을 판정하지 못했다({why}) — 운영 · 자격 표지가 없어 막지 않았다. "
                "훅(.claude/hooks/block_credential_dump.py)을 고쳐야 한다.")
        output = {"systemMessage": note,
                  "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": note}}
    print(json.dumps(output, ensure_ascii=True))
    return 0


def main():
    _make_stdout_safe()
    # 하네스는 UTF-8 로 보낸다 — 로캘(cp949) 문자열로 읽으면 한글이 바뀌어 기록 sha256 · 길이가 어긋난다(원장 #1940 M06 P2-31)
    # The harness sends UTF-8; reading the locale-decoded text stream changed Hangul and skewed the record.
    raw = getattr(sys.stdin, "buffer", sys.stdin).read()
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):  # JSONDecodeError 포함 · 아주 깊은 중첩은 RecursionError / deep nesting
        payload = None
    _set_origin(payload)
    if not isinstance(payload, dict):
        return _emit_unjudged(raw, "입력이 JSON 객체가 아니다")
    try:
        return _judge(payload)
    except Exception as exc:  # pylint: disable=broad-exception-caught  # 판정 불가는 표지로 가른다 / unjudged → markers
        # 표지는 받은 글자 그대로에서 찾는다 — 여기서 다시 직렬화하면 그 자체가 또 죽을 수 있다(깊은 중첩).
        # Scan the text as received; re-serializing here could fail again (deep nesting).
        return _emit_unjudged(raw, type(exc).__name__)


def _judge(payload):
    """판정 본체 — 출력(deny JSON)을 내고 0 을 돌려준다. 예외는 main() 이 «판정 불가» 로 받는다.
    The verdict proper; main() turns any exception into an unjudged outcome."""
    tool = payload.get("tool_name") or ""
    if _MCP_DUMP_TOOLS.fullmatch(tool):
        found = ("Railway MCP list_variables — 서비스 변수 값(KEY=VALUE) 덤프", _SAFE_IDIOM)
    elif tool in _SHELL_TOOLS:
        command = (payload.get("tool_input") or {}).get("command") or ""
        found = decide_with_hint(command, payload.get("cwd"),
                                 "powershell" if tool == "PowerShell" else "bash")
        # credential 판정이 먼저(값 노출엔 더 구체적인 안내가 있다) — 통과한 명령만 운영 접근을 본다. 같은 순회에서
        # 허용한 운영 채널 호출을 모아 감사 기록으로 남긴다(원장 #1917 M02 P2-3 ②).
        # The credential verdict first (more specific guidance for value leaks); then production access, whose
        # walk also collects the allowed production-channel calls for the audit record.
        channels = []
        production = None if found else decide_production_access(command, channels=channels)
        if production:
            return _emit_production_deny(tool, production, command)
        if found is None and channels:
            _record_allowed(channels, command)
    else:
        delegation = decide_delegation(tool, payload.get("tool_input"))
        if delegation:
            return _emit_delegation_deny(tool, delegation)
        production = decide_mcp_production_access(tool)
        if production:
            return _emit_production_deny(tool, production)
        channel = _mcp_production_channel(tool)
        if channel:
            _record_allowed([channel], tool)
        return 0
    if found is None:
        return 0
    reason, hint = found
    _record_denial("credential", reason, (payload.get("tool_input") or {}).get("command") or tool)
    if hint == _SAFE_CONFIG:
        safe = f"배포 설정은 변수 값을 뺀 읽기로 보세요:\n  {_SAFE_CONFIG}\n\n"
    elif hint == _SAFE_ENV:
        safe = f"변수 하나만 필요하면 그 이름으로 읽으세요:\n  {_SAFE_ENV}\n\n"
    elif hint == _SAFE_DOTENV:
        safe = f".env 는 값 없이 확인하세요:\n  {_SAFE_DOTENV}\n\n"
    elif hint == _SAFE_SEARCH:
        safe = f"재귀 검색은 .env 를 건너뛰고 개수 · 파일 목록만:\n  {_SAFE_SEARCH}\n\n"
    elif hint == _SAFE_VALUE_SEARCH:
        safe = f"비밀값 꼴 검색은 개수 · 파일 · 커밋 목록만 내는 꼴로:\n  {_SAFE_VALUE_SEARCH}\n\n"
    else:
        safe = f"이름만 필요하면 값을 먼저 잘라내세요:\n  {hint}\n\n"

    output = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                f"[credential 보호] {tool} 실행 차단 (정책 12)\n\n"
                f"사유: {reason}\n\n"
                "이 명령은 credential **값**을 대화 기록에 평문으로 남깁니다.\n"
                "2026-07-19 에 실제로 발생한 사고입니다 — grep 패턴이 변수 이름뿐 아니라\n"
                "값까지 매칭해 API 키가 그대로 출력됐습니다.\n\n"
                f"{safe}"
                "값이 정말 필요하면 사용자에게 요청하세요 (정책 12: 사전 승인 의무)."
            ),
        }
    }
    # ensure_ascii=True — Windows cp949 콘솔에서 무음 실패하지 않도록.
    # ensure_ascii keeps the payload decodable on Windows cp949 consoles.
    print(json.dumps(output, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
