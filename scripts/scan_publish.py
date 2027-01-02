#!/usr/bin/env python3
"""공개 쓰기 전에 비밀값 · 개인정보 꼴을 센다 — 값은 찍지 않는다 (회고 원장 #1917 M02 P2-6).

리포는 공개다. Issue · PR 본문 · 댓글은 올리는 순간 공개되고 편집 이력에 남는다. 그래서 올리기 **전에** 잰다.

- 파일 검사: `py -3 scripts/scan_publish.py <파일>...` — 파일마다 꼴별 개수를 찍고, 하나라도 있으면 exit 1.
- 훅: `.claude/settings.json` PreToolUse(Bash · PowerShell · Monitor 의 모든 호출에 거름 없이 뜬다 — gh 낱말이 없으면 판정 첫
  줄이 바로 통과시킨다 · `onFailure: "block"`). gh 로 시작하는 명령에만 띄우면 쪼갠 이름 같은 꼴이 훅에 닿지 않는다.
  명령 글자 전체와 그 명령이 가리키는 본문 파일(`--body-file` · `-F` · `--notes-file` · api 의 `key=@파일` · `--input`)을 재고,
  꼴이 있으면 deny 한다(종류 · 개수만 알린다). 경로를 못 풀거나 파일을 못 읽으면 막는다(못 재면 red). 게시될 인라인 글
  (`--body` · `--title` · api 필드 · gist 설명 · 머지 제목)의 변수도 같은 명령 안의 글자 대입으로 못 풀면 막는다.
  PowerShell 도구는 재지 않는다 — gh 낱말이 든 PowerShell 명령은 모두 막고 Bash 도구로 부르라고 알린다(원장 #1963 결정 5).

꼴(`_KINDS`)은 이름 · 개수로만 쓰인다 — 맞은 글자는 어디에도 찍지 않는다. 시험 = `tests/unit/scripts/test_scan_publish.py`.
Count secret / personal-data shapes before a public write; values are never printed.
"""
from __future__ import annotations

import functools
import hashlib
import itertools
import json
import os
import re
import shlex
import sys
import time
from collections.abc import Callable
from pathlib import Path

# Git Bash 경로 — credential 훅과 함께 쓰는 도우미(원장 #1940 M06 P1-24). 못 불러오면 Windows 의 `/…` 경로는 어디를 여는지
# 모르는 것으로 본다(못 잰 것 — 막는 쪽). / Shared Git Bash path helper; without it Windows `/…` paths are unmeasured.
sys.path.append(str(Path(__file__).resolve().parents[1] / ".claude" / "hooks"))
try:
    from git_bash_paths import git_bash_to_windows  # noqa: E402
except ImportError:  # pragma: no cover — 리포 안의 파일이다 / it ships in the repo
    def git_bash_to_windows(path: str) -> str | None:
        return path if os.name != "nt" or not path.startswith("/") or path.startswith("//") else None

# 사람 것이 아닌 홈 — CI 러너(`runner` · `runneradmin`), Windows 공용 프로필(`Public` · `Default` · `All Users`), macOS 공용
# 폴더(`Shared`), 이 리포 컨테이너의 앱 계정(Dockerfile `ENV HOME` — 시험이 Dockerfile 에서 읽어 대조한다). 이름 뒤는 경로
# 끝이어야 한다 — 이름을 잇는 글자(영숫자 · `_ + @ $ % = ~ -` · 영숫자 앞의 `.`)가 뒤에 오면 다른 이름이다(`app2` ·
# `Publicity` · `app+kim` · `app.bak`). 그 밖의 글자(공백 · 문장부호 · 괄호 · 셸 기호 · 한글 조사)는 끝이다. 공용 홈 뒤의
# `/../` 는 남의 홈을 가리킨다(말줄임 `/...` 은 아니다 · 원장 #1963 N01 P2-4 · 축소 패스 wf_9048dd9c-2b8 · 재확인).
# Homes of no person: CI runners, Windows shared profiles, the macOS shared folder, this repo's container app account. A
# name-continuing character after it makes another name; anything else ends it. A `/../` hop points into another home.
_NAME_ENDS = r"(?![\\/]+\.\.[\\/])(?![A-Za-z0-9_+@$%=~-])(?!\.[A-Za-z0-9])"
_WINDOWS_SHARED = "public|default|all users"
_NOT_PERSONAL_HOME = {
    "windows": rf"(?i:runneradmin|{_WINDOWS_SHARED}){_NAME_ENDS}",
    # 드라이브 문자가 낱말에 붙은 Windows 경로(`x\nC:/Users/Public`)는 이 갈래로 온다 — 공용 프로필도 뺀다
    # a drive path glued to a word lands here, so the Windows shared profiles are left out too
    "mac": rf"(?:runner|runneradmin|Shared|(?i:{_WINDOWS_SHARED})){_NAME_ENDS}",
    "linux": rf"(?:runner|app){_NAME_ENDS}",
}

# 꼴 — 종류 이름 → 정규식. DB 주소 꼴은 `.pre-commit-config.yaml` 의 `check-db-url-in-diff` 와 같은 식이다(시험이 대조한다).
# Shapes: kind → regex. The DB URL shape is the same expression as the pre-commit `check-db-url-in-diff` hook.
_KINDS = {
    "anthropic-key": r"sk-ant-[A-Za-z0-9_-]{20,}",
    "openai-key": r"\bsk-(?!ant-)(?:proj-)?[A-Za-z0-9_-]{32,}",
    "github-token": r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{30,}",
    "db-url-with-password": (
        r"postgres(?:ql)?(?:\+\w+)?://[^:/\s\"'@]+:"
        r"(?!(?:\$?\{[^}]*\}|<[^>]*>|\*+|x+|\.\.\.)@)[^@\s\"'/]+@"
        r"(?!(?:localhost|127\.0\.0\.1|host|db|postgres|<[^>]*>|\$?\{[^}]*\}"
        r"|[^/:?#\s\"',;)>\]]*\.example\.(?:com|org|net))(?::[0-9]*)?"
        r"(?:,(?:localhost|127\.0\.0\.1|host|db|postgres|<[^>]*>|\$?\{[^}]*\}"
        r"|[^/:?#\s\"',;)>\]]*\.example\.(?:com|org|net))(?::[0-9]*)?)*"
        r"(?:[/?#\"'\s;)>\]]|,(?=[\s\"')]|$)|$))"
        r"(?:[^/?#\s\"']+|(?=[/?]))"
    ),
    "jwt": r"\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}",
    "telegram-bot-token": r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}\b",
    "slack-token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "aws-key": r"\bAKIA[0-9A-Z]{16}\b",
    "private-key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    # Claude 대화 주소 — 공개 글에 싣지 않는다(사용자 지시 12-25 · 원장 #2053 결정 8)
    # A link to a Claude conversation; never placed in public text.
    "session-url": r"\b(?i:claude\.ai)/code/session_[A-Za-z0-9]{8,}",
    # 이름 «안에» 비밀 낱말이 든 대입(`SESSION_SECRET=…` · `"SMTP_PASS": "…"`) — 접두 이름을 놓쳤다(원장 #1940 M03 P1-14).
    # 값은 숫자가 든 16자 이상이거나, 한 가지 대소문자 글자만 16자 이상이다(Gmail 앱 비밀번호 · 패스프레이즈) — 템플릿
    # 자리표시자(`your_webhook_secret_here`) · 코드 이름(`settings.x` · camelCase 호출 `getApiToken()`)은 값이 아니다.
    # 굽은 따옴표도 따옴표다(Grok M03 1 · 2차 반례).
    # A value holds a digit, or is 16+ single-case letters; placeholders and code names (dotted, camelCase calls) are not.
    "assigned-secret": (r"(?i)(?<![A-Za-z0-9])[A-Z0-9_]*(?:SECRET|TOKEN|PASS|API_KEY|ENCRYPTION_KEY)[A-Z0-9_]*[\"'“”‘’]?"
                        r"\s*[=:]\s*[\"'“”‘’]?(?:(?=[A-Za-z0-9+/_-]*\d)[A-Za-z0-9+/_-]{16,}"
                        r"|(?-i:[a-z]{16,}|[A-Z]{16,})(?![A-Za-z0-9+/_(-]|\.[A-Za-z0-9_]))"),
    # 사람 주소 — 공개용 주소(noreply · 예시 · git SSH)는 아래 `_PUBLIC_EMAIL` 이 뺀다.
    "email": r"(?<![\w.+%-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b",
    # 개인 홈 경로(사용자 이름이 든다) — 사람 것이 아닌 홈(`_NOT_PERSONAL_HOME`)은 뺀다. 대소문자를 가리지 않는 것은
    # Windows 쪽뿐이다 — 통째로 가리지 않으면 API 경로 `/api/users/me` 가 macOS 홈으로 읽혔다. macOS 갈래가 비키는 것은
    # 드라이브 문자 하나(`C:/Users/…` 는 Windows 갈래 몫)뿐이다 — scp 호스트(`mac:/Users/…`)는 잰다. 겹친 구분자도 잰다.
    # Homes of no person are left out; case-insensitive on the Windows side only. The macOS branch yields only to a single
    # drive letter (an scp host `mac:/Users/…` is measured); doubled separators are measured too.
    "local-home-path": (rf"\b[A-Za-z]:[\\/]+(?i:users)[\\/]+(?!{_NOT_PERSONAL_HOME['windows']})[^\\/\s\"'`]+"
                        rf"|(?<!\b[A-Za-z]:)/Users/+(?!{_NOT_PERSONAL_HOME['mac']})[^/\s\"'`]+"
                        rf"|/home/+(?!{_NOT_PERSONAL_HOME['linux']})[^/\s\"'`]+"),
}
# 경계(`\b` · `\w`)는 ASCII 로 본다 — 유니코드로 보면 값 앞뒤에 붙은 한글(조사 · 낱말)이 낱말 글자라 경계가 사라져 놓쳤다
# (원장 #1940 M03 P1-16). / Boundaries are ASCII: Hangul glued to a value erased a Unicode `\b`.
_COMPILED = {kind: re.compile(rx, re.ASCII) for kind, rx in _KINDS.items()}
# 공개해도 되는 주소 — 커밋 서명용 noreply · 예시 도메인 · git SSH 원격.
# Public addresses: noreply signatures, example domains, the git SSH remote.
_PUBLIC_EMAIL = re.compile(r"(?i)^(?:noreply@anthropic\.com|[^@]+@users\.noreply\.github\.com|[^@]+@example\.(?:com|org|net)"
                           r"|git@github\.com)$")

_MAX_BYTES = 2_000_000


# URL 의 사용자 자리(`scheme://user:pass@` · `scheme://user@`) 바로 뒤의 `…@호스트` 는 사람 주소가 아니다.
# The `…@host` right after a URL user-info is not a personal address.
_URL_USERINFO_BEFORE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s/@]*$")


def count_kinds(text: str, only: tuple[str, ...] | None = None, skip: tuple[str, ...] = ()) -> dict[str, int]:
    """꼴별 개수(0 은 뺀다) — 맞은 글자는 돌려주지 않는다. / Per-kind counts, zeros omitted; never the matches."""
    text = text or ""
    counts = {}
    for kind, rx in _COMPILED.items():
        if kind in skip or (only is not None and kind not in only):
            continue
        if kind == "email":
            hits = [m for m in rx.finditer(text) if not _PUBLIC_EMAIL.match(m.group(0))
                    and not _URL_USERINFO_BEFORE.search(text[max(0, m.start() - 300):m.start()])]
        else:
            hits = rx.findall(text)
        if hits:
            counts[kind] = len(hits)
    return counts


def _add(total: dict[str, int], more: dict[str, int]) -> None:
    for kind, n in more.items():
        total[kind] = total.get(kind, 0) + n


def _summary(counts: dict[str, int]) -> str:
    return " · ".join(f"{kind} {n}" for kind, n in sorted(counts.items()))


# --- 훅: gh 명령이 가리키는 본문 ------------------------------------------------------------------------------
# --- hook: the bodies a gh command points at ---

# heredoc 본문은 게시될 글이다 — 따로 꺼내 재고, 낱말로 나눌 때는 본문 · 끝 표시만 표지로 바꾼다(그 안의 따옴표가 나누기를
# 깨뜨린다). 여는 줄의 나머지(`<<'EOF' --title …` · `| gh …`)는 그 명령의 인자 · 다음 단계라 남긴다. 끝 표시는 bash 처럼
# 낱말 전체(`END-MARK` 는 `END` 가 아니다)가 그 줄에 정확히 있어야 끝난다(`<<-` 만 앞 탭을 허용). fd 접두(`3<<`)가 0 이
# 아니면 stdin 이 아니다. 끝 표시에 따옴표가 없으면 bash 가 본문을 펼친다 — 인라인 글과 같은 규칙으로 판정한다.
# Heredoc bodies are published text: replace only body + terminator with a marker (the rest of the operator line is still
# arguments / the next stage). The terminator is the whole word alone on its line (only `<<-` strips leading tabs);
# a non-zero fd prefix is not stdin; an unquoted delimiter means bash expands the body.
_HEREDOC = re.compile(
    r"(?:(?:(?<=[\s;&|(])|^)(?P<fd>\d+|\{[A-Za-z_]\w*\}))?(?<!<)<<(?!<)(?P<dash>-)?[ \t]*(?P<quote>['\"]?)"
    r"(?P<delim>[A-Za-z_]\w*)(?P=quote)(?=[\s;&|<>()]|$)(?P<tail>[^\n]*)\n(?:(?P<body>.*?)\n)??(?(dash)\t*)(?P=delim)"
    r"(?=\n|$)", re.S | re.M)
_HEREDOC_MARK = "<<\0heredoc\0"            # fd 0 의 heredoc / a heredoc on stdin
_OTHER_FD_HEREDOC_MARK = "\0fd-heredoc\0"  # 다른 fd 의 heredoc — stdin 이 아니다 / a heredoc on another fd
# 이 검사가 끝 표시를 못 읽어 남은 heredoc 연산자 — here-string(`<<<`) · 표지는 아니다.
# A heredoc operator left unparsed — neither a here-string (`<<<`) nor the marker.
_UNPARSED_HEREDOC = re.compile(r"(?<!<)<<(?![<\0])")
# stdin 연산자 — 따옴표를 가린 글자에서 찾는다. 숫자 · `{이름}` 접두는 낱말 머리일 때만 fd 다(`x3<f` 의 3 은 낱말 글자).
# `{이름}<…` 은 새 fd 를 열어 이름에 담는다 — stdin 이 아니다.
# stdin operators, searched in quote-masked text; a digit or `{name}` prefix is an fd only at the start of a word.
_FD_PREFIX = r"(?:(?:(?<=[\s;&|(])|^)(?P<fd>\d+|\{[A-Za-z_]\w*\})|(?<![<>&}]))"
_HERE_STRING_OP = re.compile(_FD_PREFIX + r"<<<[ \t]*", re.M)
_STDIN_REDIRECT_OP = re.compile(_FD_PREFIX + r"(?<!<)<(?P<op>[&>]?)(?![<(])[ \t]*", re.M)
# 셸 낱말 하나(붙어 있는 따옴표 조각을 이은 것)와 그 조각들. / One shell word (adjacent quoted pieces joined) and its pieces.
_SHELL_WORD = re.compile(r"(?:'[^']*'|\$'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|\\.|[^\s;&|<>()'\"\\])+", re.S)
_WORD_PIECE = re.compile(r"'(?P<single>[^']*)'|\$'(?P<ansi>(?:[^'\\]|\\.)*)'|\"(?P<double>(?:[^\"\\]|\\.)*)\""
                         r"|\\(?P<escaped>.)|(?P<bare>[^\s;&|<>()'\"\\]+)", re.S)
_SIMPLE_WORD = re.compile(r"\"[^\"\\]*\"|'[^']*'|[^\s;&|<>()'\"\\]+")
# `cat <<EOF | gh … -` — 파이프 앞 단계가 heredoc 하나만 받는 cat 이면 stdin 은 그 heredoc 본문이다(따로 잰다).
# A previous pipeline stage that is a bare `cat <<EOF` feeds that heredoc body (measured separately).
_CAT_HEREDOC_STAGE = re.compile(r"(?:^|[;&|(\n])[ \t]*cat[ \t]+" + re.escape(_HEREDOC_MARK) + r"[ \t]*\|[ \t]*$")
# gh 호출의 시작 — 명령 낱말이 맨 `gh` · 경로(`/usr/bin/gh` · `$HOME/bin/gh` · `C:/…/gh.exe`) · `\gh` · 따옴표로 감싼 것
# (`"C:/Program Files/GitHub CLI/gh.exe"`)인 자리. 끝은 그 자리부터 따옴표를 가린 글자에서 첫 구분자(`\n` · `;` · `&` · `|`)
# 까지다 — 따옴표 안의 `|`(jq 필터 · 검색어)는 구분자가 아니다. 앞쪽 글자의 따옴표 상태에 휘둘리지 않게 gh 자리부터 새로 가린다.
# Where a gh call starts (bare, path-qualified, backslashed or quoted); it ends at the first unquoted separator.
_GH_WORD = (r"(?:\\?(?:[^\s;&|()<>'\"`]*[/\\])?gh(?:\.exe)?"
            r"|\"(?:[^\"`]*[/\\])?gh(?:\.exe)?\""
            r"|'(?:[^']*[/\\])?gh(?:\.exe)?')")
_GH_START = re.compile(r"(?:^|(?<=[\s;&|(]))" + _GH_WORD + r"\s+")
# 명령 어디든 gh 낱말이 있는가 — 없을 때만 «gh 없음» 이다(경로 · 따옴표 · `$(which gh)` · 인자 안의 gh 모두 «있음»).
# 대소문자를 가리지 않는다 — Windows 는 `GH` 도 gh.exe 로 돌린다(Grok 42e755c9). 호출 판정(`_GH_START`)은 가린다: 제목 속
# «GH Actions» 같은 글자를 호출로 읽지 않게.
# Any gh word anywhere, case-insensitive (Windows runs `GH`); only its absence means no gh call.
_ANY_GH_WORD = re.compile(r"(?<![\w-])gh(?![\w-])", re.I)
# 따옴표 · 이스케이프 — 셸은 이것을 걷어 낸 뒤 이름을 읽는다(`g""h` · `g''h` · `g\h` · `g$''h` · `$'g'h` 는 gh 다). 스마트
# 따옴표는 PowerShell 의 따옴표다. / quoting a shell removes before it reads a command name (smart quotes for PowerShell)
_QUOTING = re.compile(r"\$?[\"']|[\\`‘’‚‛“”„]")


# bash 의 ANSI-C 따옴표 `$'…'` 와 그 이스케이프 · PowerShell 7 의 코드 포인트 `` `u{…} `` — 셸은 풀어서 이름을 읽는다
# `$'…'` escapes and PowerShell 7 code points, which a shell decodes before reading a name
_ANSI_C_QUOTE = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.S)
_ANSI_C_ESCAPE = re.compile(r"\\(x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|[0-7]{1,3}|c.|.)", re.S)
_ANSI_C_LETTERS = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
_POWERSHELL_CODE_POINT = re.compile(r"`u\{([0-9A-Fa-f]{1,6})\}")


def _code_point(value: int) -> str:
    return chr(min(value, 0x10FFFF))


def _ansi_c_value(body: str) -> str:
    """`$'…'` 안의 글자를 bash 처럼 푼다(`\\x67` · `\\147` · `\\u0067` · `\\cX` · `\\n` …). / Decode a `$'…'` body.

    16진 숫자 없는 `\\x` · `\\u` · `\\U`, 끝의 `\\c`, 8진 숫자가 아닌 `\\8` · `\\9` 는 bash 처럼 글자 그대로 둔다(bash 5.3 실측). 이 함수는 모든 명령에
    도는 훅 안에 있으니 어떤 입력에도 죽지 않아야 한다 — 정규식의 닫는 `$'` 를 여는 따옴표로 읽어도 그렇다(적대 패스
    wf_9c34dba1-90b). / Bare `\\x` `\\u` `\\U` and a trailing `\\c` stay literal, as in bash; this never raises."""
    def one(match: re.Match[str]) -> str:
        escape = match.group(1)
        if escape in ("x", "u", "U", "c", "8", "9"):
            return "\\" + escape
        if escape[0] in "xuU":
            return _code_point(int(escape[1:], 16))
        if escape[0] in "01234567":
            return chr(int(escape, 8) & 0xFF)
        if escape[0] == "c":
            return chr(ord(escape[1]) & 0x1F)
        return _ANSI_C_LETTERS.get(escape, escape)
    return _ANSI_C_ESCAPE.sub(one, body)


def _spelled(text: str) -> str:
    """셸이 읽는 글자 — `$'…'` 와 `` `u{…} `` 를 풀고 따옴표 · 이스케이프를 걷는다(이름 판정만 쓴다 · 원장 #1963 «정할 것» 6).
    The text a shell reads, escapes decoded and quoting removed (for name detection only)."""
    text = _ANSI_C_QUOTE.sub(lambda m: _ansi_c_value(m.group(1)), text)
    text = _POWERSHELL_CODE_POINT.sub(lambda m: _code_point(int(m.group(1), 16)), text)
    return _QUOTING.sub("", text)


# bash 가 낱말을 끊는 자리 — 빈칸 · 탭 · 줄바꿈과 메타문자(`;` · `&` · `|` · `<` · `>` · `(` · `)`). NBSP 는 빈칸이 아니다
# where bash breaks words: blanks and metacharacters (a no-break space is not a blank)
_SHELL_WORD_BREAK = re.compile(r"[ \t\n;&|<>()]+")
# bash 의 빈칸 — 낱말 나누기는 이것만 쓴다(NBSP 같은 유니코드 공백은 글자다) / bash blanks only
_BLANKS = re.compile(r"[ \t\n]+")


def _mentions_gh(command: str) -> bool:
    """명령에 gh 낱말이 있는가 — 줄 이음을 잇고, 이스케이프를 풀고 따옴표를 걷은 글자도 본다(셸이 읽는 이름이다 · 원장 #1963 N01).
    변수 · 치환 · 문자열 연산 · 글로브로 이름을 만드는 꼴은 낱말 검사로 보지 못한다(알려진 한계).
    Is there a gh word, line continuations joined, escapes decoded and quoting removed too?"""
    text = _join_continuations(command)
    return bool(_ANY_GH_WORD.search(text) or _ANY_GH_WORD.search(_spelled(text)))


def _split_gh_name(command: str) -> bool:
    """이스케이프를 풀고 따옴표를 걷어야만 gh 가 되는 낱말이 있는가 — 낱말마다 본다(명령 다른 곳의 gh 낱말이 가리지 못한다).
    Is there a word that becomes gh only once its escapes are decoded and quoting removed?"""
    return any(not _ANY_GH_WORD.search(word) and _ANY_GH_WORD.search(_spelled(word))
               for word in _SHELL_WORD_BREAK.split(_join_continuations(command)))
# 본문 파일 플래그 — 알아본 gh 호출 밖에 있으면 누가 그 파일을 게시하는지 모른다(`GH … --body-file f` · `bash -c "gh … --body-file f"`
# · `… | xargs gh` · PowerShell 줄 이음 뒤). `--body-file` · `--notes-file` · api 의 `--input` · `-F/--field 키=@파일`(원장 #1940 M03).
# A body-file flag outside every recognised gh call: whoever reads that file is unknown.
_BODY_FILE_FLAG = re.compile(r"(?<![\w-])(?:--body-file|--notes-file|--input|--template|--recover)(?![\w-])"
                             r"|(?<![\w-])(?:-F|--field)(?:\s+|=)?[\"']?[^\s\"'=]*=@")
# gh 를 변수 · 명령 치환으로 부르는 꼴 — 경로를 찾아 쓰거나(`$(which gh)` · `$(command -v gh)` · `(Get-Command gh)`) 변수에
# 담는다(`G=gh` · `G=/usr/bin/gh`). 그 호출의 인자는 낱말로 못 가린다.
# gh reached through a lookup substitution or a variable; its arguments cannot be told apart.
_GH_INDIRECT = re.compile(
    r"(?:\$\(|`|\()\s*(?:which|command\s+-v|type\s+-[pP]|where(?:\.exe)?|Get-Command)\s+[\"']?gh(?:\.exe)?[\"']?\s*[)`]"
    r"|(?<![\w-])[A-Za-z_]\w*=[\"']?(?:[^\s;&|()<>'\"`]*[/\\])?gh(?:\.exe)?[\"']?(?=[\s;&|)]|$)")
# 호출 구간 — 따옴표 밖 첫 구분자까지. 재지정 속 `&` · `|`(`2>&1` · `&>` · `>|`)는 구분자가 아니다(원장 #1963 «정할 것» 6)
# a call runs to the first unquoted separator; `&` and `|` inside a redirection do not end it
_UNQUOTED_SEGMENT = re.compile(r"(?:[^\n;&|]|(?<=[<>])&|&(?=>)|(?<=>)\|)*")
# 셸 변수를 바꾸는 대입 — 대입 낱말뿐인 단순 명령(`B=x;` · `A=1 B=2 &&`)에서만 값을 얻는다. 따옴표 안 글자 · 다른 명령의
# 인자는 대입이 아니고, 앞붙임(`B=x cmd` · `B=x gh …` — 그 명령의 환경에만 든다) · `+=` · 배열 · 첨자는 값을 모른다. 대입과
# gh 사이에 그 밖의 명령이 하나라도 돌면 — 선언 내장(`declare -n/-i/-u` · 따옴표로 감싼 옵션 · 첨자 대입 · 함수 밖 `local`)
# 과 `read B` · `printf -v B` · `source` · 함수 모두 — 이 검사는 값이 바뀌었는지 모른다: 그때까지의 값을 모두 모르는 것으로 본다.
# Values come only from assignment-only simple commands; any other command in between (declarations included) makes
# every value so far unknown.
_ASSIGNMENT_WORD = re.compile(r"(?P<name>[A-Za-z_]\w*)(?P<append>\+?)=(?P<value>.*)", re.S)
# 단순 명령의 경계 — `( ) { }` 는 넣지 않는다: `$(…)` · `${…}` 안을 자르면 값의 조각을 값으로 읽는다. 서브셸 · 묶음 안의
# 대입(`(B=x; …)`)은 명령 낱말 뒤가 되어 값을 모르는 쪽으로 간다(막는다).
# Simple-command breaks; `( ) { }` are left out so `$(…)` / `${…}` are never cut (subshell assignments become unknown).
_COMMAND_BREAK = re.compile(r"&&|\|\||[;&|\n]")
# 단순 명령 머리의 예약어 · 복합 명령을 여는 · 닫는 낱말 — 대입 추적이 복합 명령 안인지 센다(원장 #1963 «정할 것» 17)
# Reserved words that may lead a simple command, and the words that open and close compound commands.
_RESERVED_LEADS = frozenset({"if", "then", "else", "elif", "do", "while", "until", "!", "{", "(", "time", "for",
                             "case", "select"})
_CLOSER_OF = {"if": "fi", "while": "done", "until": "done", "for": "done", "select": "done", "case": "esac",
              "{": "}", "(": ")"}
_COMPOUND_OPENERS = frozenset(_CLOSER_OF)
# gh 앞(같은 단순 명령 안)에 와도 인자를 그대로 넘기는 낱말 — 대입과 이 앞붙임 · 키워드뿐이면 gh 가 명령 자리에 있다. 그 밖
# (`xargs` · `find -exec` · 목록 밖 감싸기)이면 다른 명령이 gh 를 돌리며 인자를 바꿀 수 있다.
# Words that pass arguments through unchanged before gh; anything else means another command runs gh.
_TRANSPARENT_PREFIXES = frozenset({"env", "time", "nohup", "command", "exec", "if", "then", "else", "elif", "do",
                                   "while", "until", "!", "{", "("})
_CD = re.compile(r"(?:^|(?<=[\s;&|]))cd\s+(\"[^\"]*\"|'[^']*'|[^\s;&|()]+)")
# 디렉터리를 바꾸지만 이 검사가 따라가지 못하는 꼴 — 그 뒤의 상대 경로 본문은 못 잰다(절대 경로를 요구한다).
# Directory changes this scanner does not model; a relative body path after one is unmeasurable.
_UNMODELLED_DIR_CHANGE = re.compile(
    r"(?i)(?:^|(?<=[\s;&|(]))(?:pushd|popd|set-location|push-location|pop-location|sl|chdir)(?=\s|$)"
    r"|(?:^|(?<=[\s;&|]))cd\s+-(?=\s|$)|\(\s*cd\s")
_VAR = re.compile(r"\$(?:\{(\w+)\}|(\w+))")
# 게시될 인라인 글 안의 셸 변수 참조 — 이름 꼴(`$NAME`)과 `${…}` 전부. `$5` · 홀로 선 `$` 는 변수 이름이 아니다.
# Shell variable references in published inline text: `$NAME` and any `${…}`; `$5` or a lone `$` is not a name.
_TEXT_VAR = re.compile(r"\$(?:\{(?P<braced>[^}]*)\}|(?P<bare>[A-Za-z_]\w*))")
_NAME = re.compile(r"[A-Za-z_]\w*")
# 본문 파일을 받는 플래그(api 밖) · 게시될 글을 받는 플래그(`--subject` 는 `gh pr merge` 의 squash 제목) · api 필드 플래그 ·
# gist 에서 게시될 글을 받는 플래그 · gist 에서 값을 받는(파일이 아닌) 플래그.
# Body-file flags (outside api), published-text flags, api field flags, gist text flags, gist flags whose value is not a file.
_BODY_FILE_FLAGS = ("--body-file", "-F", "--notes-file")
_TEXT_FLAGS = ("--body", "-b", "--title", "-t", "--notes", "-n", "--subject")
# 하위 명령마다 게시될 글을 받는 그 밖의 플래그 — 닫는 댓글 · 설명 · 이름(gh 도움말). `pr review --comment` · `pr create -d` 는
# 값이 없는 플래그라 하위 명령까지 맞춘다(P2-109). / Other published-text flags, keyed by the whole subcommand.
_SIDE_TEXT_FLAGS = {
    **dict.fromkeys([("issue", "close"), ("issue", "reopen"), ("pr", "close"), ("pr", "reopen")], ("-c", "--comment")),
    **dict.fromkeys([("repo", "create"), ("repo", "new"), ("repo", "edit")], ("-d", "--description", "-h", "--homepage")),
    ("label", "create"): ("-d", "--description"),
    ("label", "edit"): ("-d", "--description", "--name"),
    ("project", "edit"): ("-d", "--description", "--readme"),
    ("project", "item-edit"): ("--text",),
    ("project", "field-create"): ("--name", "--single-select-options"),
}
# 위 하위 명령에서 값이 없는 짧은 플래그 — 글 플래그 앞에 묶인다(`pr close -dc 글`) / valueless shorthands that cluster before them
_SIDE_TEXT_BOOLEANS = {("pr", "close"): "d", ("repo", "create"): "c", ("repo", "new"): "c", ("label", "create"): "f"}
_API_FIELD_FLAGS = ("-F", "--field", "-f", "--raw-field")
_GIST_TEXT_FLAGS = ("-d", "--desc")
_GIST_VALUE_FLAGS = _GIST_TEXT_FLAGS + ("-f", "--filename")
_GIST_EDIT_VALUE_FLAGS = _GIST_VALUE_FLAGS + ("-a", "--add", "-r", "--remove")
# stdin 을 가리키는 경로 — 파일로 열면 검사기 자신의 stdin(빈 글)을 읽어 통과시킨다(리눅스 CI 실측 · Grok 395c0b1a).
# stdin 으로 보고 알려진 출처(`< f` · heredoc · here-string)에서 잰다. / Paths naming stdin are measured as stdin.
_STDIN_PATHS = frozenset({"/dev/stdin", "/dev/fd/0", "/proc/self/fd/0"})
# release upload · create 에서 값을 다음 낱말로 받는 플래그 — 그 값은 첨부 파일이 아니다(원장 #1940 M03).
# Release flags whose value is the next word; that value is not an asset.
_RELEASE_VALUE_FLAGS = ("-n", "--notes", "-F", "--notes-file", "-t", "--title", "--target", "--discussion-category",
                        "--notes-start-tag", "-R", "--repo")
# pr · issue create 가 로컬 파일을 읽어 게시할 글로 쓰는 플래그 — 본문의 시작 글(`-T/--template`) · 실패한 실행의 입력
# (`--recover`). 저장소 템플릿 이름만 주면 못 읽는 경로라 못 잰 것이다(보수적).
# pr/issue create flags that read a local file into the published text; a bare template name is unread (conservative).
_CREATE_FILE_FLAGS = ("-T", "--template", "--recover")
# 재지정 낱말 — 위치 인자(gist · release 파일)가 아니다: fd 번호 · `{변수}` 뒤 `<` · `>` · `&` 로 시작하는 연산자. 대상이
# 붙어 있지 않으면 다음 낱말이 대상이다. / A redirection word (optional fd or `{var}`, then an operator) is not a positional file.
_REDIRECT_WORD = re.compile(r"(?:\{\w+\})?\d*[<>&][<>&|]*(?P<target>.*)", re.S)
# 파일을 받는 짧은 플래그(F — 본문 파일 · T — 템플릿)를 품은 묶음(`-dF 파일` · `-dT파일`) — pflag 는 그 앞 글자를 불
# 플래그로, F · T 를 값 플래그로 읽는다(Cursor #1957). / A clustered shorthand holding a file-taking F or T.
_SHORT_CLUSTER_WITH_FILE_FLAG = re.compile(r"-(?P<booleans>[A-Za-z]+?)(?P<flag>[FT])(?P<rest>.*)", re.S)
# 넘겨받은 인자 — bash 의 위치 매개변수(`$1` · `$@` · `$*` · `${…}` 의 모든 연산자 꼴 · `${!…}` 간접)와 앞 명령의 마지막
# 인자(`$_`). 함수 · 스크립트 · `set --` · 파이프라인이 넘긴 값이라 무엇이 게시되는지 못 잰다(Cursor #1957). 인자 수 · 길이
# (`$#` · `${#}` · `${#1}`) · 프로세스 번호(`$$`)는 값을 넘기지 않는다.
# Forwarded arguments: bash positional parameters in every spelling plus `$_`.
_BASH_FORWARDED = re.compile(r"\$(?:[0-9@*]|_(?!\w)|\{(?:!|[0-9@*]|_(?!\w)))")


def _forwards_parameters(text: str, shell: str) -> bool:
    """`text` 가 넘겨받은 인자를 펼치는가 — 작은따옴표 · 이스케이프 안은 글자다. `shell` 이 "heredoc" 이면 따옴표 없는
    heredoc 본문이다(따옴표도 글자 · 백슬래시만 이스케이프). bash 의 `$'…'` 는 작은따옴표로 읽는다 — 그 안의 `\\'` 처럼 둘이
    갈리는 꼴은 낱말 나누기(shlex)가 먼저 실패해 못 잰 것이 된다.
    Does `text` expand forwarded arguments outside single quotes and escapes? "heredoc" means an unquoted heredoc body."""
    quote, i = None, 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            quote = None if ch == "'" else quote
        elif ch == "\\":
            i += 2  # 다음 글자는 글자 그대로 / the next character is literal
            continue
        elif text.startswith("$$", i):
            i += 2  # 프로세스 번호 — 뒤 글자(`$$1`)는 글자다 / the PID; what follows is literal
            continue
        elif _BASH_FORWARDED.match(text, i):
            return True
        elif shell == "heredoc":
            pass  # 따옴표도 글자다 / quotes are literal
        elif ch == '"':
            quote = None if quote == '"' else '"'
        elif ch == "'" and quote is None:
            quote = "'"
        i += 1
    return False


# 게시하는 동작의 내장 별칭 — 본디 동작으로 읽는다(`gh help pr create` 의 ALIASES 실측 · Cursor Bugbot #1957). 읽기 동작의
# 별칭(`release ls`)은 읽기 지름길만 놓친다(안전한 쪽).
# Built-in aliases of publishing actions, read as the action they stand for.
_ACTION_ALIASES = {("pr", "new"): "create", ("issue", "new"): "create", ("gist", "new"): "create",
                   ("release", "new"): "create"}


def _canonical_call(words: list[str] | None) -> list[str] | None:
    """gh 호출의 낱말을 gh 가 읽는 꼴로 — 무리 낱말과 동작 사이의 저장소 플래그(`-R o/r` · `-Ro/r` · `--repo o/r` ·
    `--repo=o/r`)를 동작 뒤로 옮기고, 동작의 내장 별칭(`new`)을 본디 동작(`create`)으로 바꾼다. 저장소 플래그는 무리 명령의
    상속 플래그라 gh 가 그 자리에서도 받는다(`gh release -R o/r upload …` 실측) — 옮기지 않으면 플래그를 동작으로 읽는다.
    Put the call's words in the form gh reads: repo flags before the action move after it, and action aliases are resolved."""
    if not words or len(words) < 2:
        return words
    moved: list[str] = []
    i = 1
    while i < len(words):
        word = words[i]
        if word in ("-R", "--repo"):
            moved += words[i:i + 2]
            i += 2
        elif word.startswith(("-R", "--repo=")):
            moved.append(word)
            i += 1
        else:
            break
    out = [words[0], *words[i:i + 1], *moved, *words[i + 1:]]
    if len(out) > 1:
        out[1] = _ACTION_ALIASES.get((out[0], out[1]), out[1])
    return out


def _unclustered(words: list[str]) -> list[str]:
    """파일을 받는 F · T 를 품은 묶은 짧은 플래그를 pflag 처럼 나눈다 — `-dF x` → `-d` `-F` `x`, `-dTx` → `-d` `-Tx`. 앞 글자가
    실은 값 플래그였다면(`-tFoo`) 본문 파일을 하나 더 재는 쪽으로 틀린다(못 읽으면 못 잰 것). `--` 뒤는 나누지 않는다.
    Split clustered shorthands holding a file-taking F or T the way pflag does; erring toward measuring one more file."""
    out: list[str] = []
    for index, word in enumerate(words):
        if word == "--":
            return out + words[index:]
        cluster = _SHORT_CLUSTER_WITH_FILE_FLAG.fullmatch(word)
        out += ([f"-{letter}" for letter in cluster.group("booleans")] + [f"-{cluster.group('flag')}{cluster.group('rest')}"]
                if cluster else [word])
    return out


def _unquote(word: str) -> str:
    return word[1:-1] if len(word) >= 2 and word[0] == word[-1] and word[0] in "\"'" else word


def _split(rest: str) -> list[str] | None:
    try:
        return shlex.split(rest)
    except ValueError:
        return None


def _flag_value(words: list[str], i: int) -> tuple[str | None, str | None]:
    """`--flag=값` · `--flag 값` · `-F값` · `-F 값` 을 (플래그, 값) 으로 맞춘다. 값을 다음 낱말로 받는데 다음 낱말이 없으면
    값은 None — 그 값은 다른 명령(`xargs`)이 덧붙일 수 있다. / Normalize the four flag spellings; a missing value is None."""
    word, nxt = words[i], (words[i + 1] if i + 1 < len(words) else None)
    if word.startswith("--"):
        flag, eq, value = word.partition("=")
        return flag, (value if eq else nxt)
    if len(word) >= 2 and word[0] == "-" and word[1].isalpha():
        return word[:2], (word[2:].removeprefix("=") if len(word) > 2 else nxt)
    return None, ""


def _takes_separate_value(word: str, flag: str | None, value_flags: tuple[str, ...]) -> bool:
    """이 낱말이 값을 다음 낱말로 받는 플래그인가(`-d 설명` · `--desc 설명`). / Does the value follow as the next word?"""
    return flag in value_flags and "=" not in word and (word.startswith("--") or len(word) == 2)


def _targets(words: list[str]) -> tuple[list[str | None], list[str | None]]:
    """한 gh 호출 → (본문 파일 경로들 — `-` 는 stdin, 게시될 인라인 글들). 값이 빠진 플래그는 None 이다(못 잰 것).
    (body paths, '-' = stdin; inline texts); None marks a flag whose value is missing."""
    group, action = (words + ["", ""])[:2]
    words = _unclustered(words)
    side_texts = _SIDE_TEXT_FLAGS.get((group, action), ())
    booleans = _SIDE_TEXT_BOOLEANS.get((group, action), "")
    paths: list[str | None] = []
    texts: list[str | None] = []
    skip_next = False
    end_of_options = False  # `--` 뒤는 `-` 로 시작해도 위치 인자다 / after `--` every word is positional
    positional = 0  # release 의 위치 인자 수 — 첫째는 태그 / release positionals; the first is the tag
    for i, word in enumerate(words):
        if skip_next:
            skip_next = False
            continue
        redirect = _REDIRECT_WORD.fullmatch(word)
        if redirect:
            skip_next = not redirect.group("target")  # `< f` — 대상은 다음 낱말 / the target is the next word
            continue
        if word == "--" and not end_of_options:
            end_of_options = True
            continue
        if booleans and word.startswith("-") and (rest := word[1:].lstrip(booleans)):
            words[i] = f"-{rest}"
        flag, value = (None, "") if end_of_options else _flag_value(words, i)
        if group == "release" and action in ("upload", "create"):
            # 태그 뒤 위치 인자는 첨부 파일이다 — `파일#표시 이름` 꼴은 `#` 앞이 파일이다(원장 #1940 M03)
            # positionals after the tag are assets; `file#label` names the file before `#`
            if flag in _BODY_FILE_FLAGS:
                paths.append(value)
            elif flag in _TEXT_FLAGS:
                texts.append(value)
            elif flag is None and i >= 2:
                positional += 1
                if positional > 1:
                    paths.append(word.split("#", 1)[0])
            skip_next = _takes_separate_value(word, flag, _RELEASE_VALUE_FLAGS)
        elif group == "api":
            if flag in _API_FIELD_FLAGS and value is None:
                texts.append(None)
            elif flag in _API_FIELD_FLAGS and "=" in value:
                field_value = value.split("=", 1)[1]
                (paths if field_value.startswith("@") else texts).append(field_value.removeprefix("@"))
            elif flag == "--input":
                paths.append(value)
        elif group == "gist" and action == "create":
            if i >= 2 and flag is None:
                paths.append(word)
            elif flag in _GIST_TEXT_FLAGS:
                texts.append(value)
            skip_next = _takes_separate_value(word, flag, _GIST_VALUE_FLAGS)
        elif group == "gist" and action == "edit":
            # `gh gist edit <id> [<파일>]` — id 뒤 위치 인자는 그 gist 파일을 바꿀 로컬 파일이다(원장 #1963 «정할 것» 6)
            # a positional after the id is the local file that replaces the gist file
            if flag in ("--add", "-a"):
                paths.append(value)
            elif flag in _GIST_TEXT_FLAGS:
                texts.append(value)
            elif flag is None and i >= 2:
                positional += 1
                if positional > 1:
                    paths.append(word)
            skip_next = _takes_separate_value(word, flag, _GIST_EDIT_VALUE_FLAGS)
        elif flag in _BODY_FILE_FLAGS or (group in ("pr", "issue") and action == "create" and flag in _CREATE_FILE_FLAGS):
            paths.append(value)
        elif flag in _TEXT_FLAGS or flag in side_texts:
            texts.append(value)
    if group == "gist" and action == "create" and not paths:
        paths.append("-")  # 파일 인자 없는 gist 는 stdin 을 게시한다 / a file-less gist publishes stdin
    return ["-" if p in _STDIN_PATHS else p for p in paths if p != ""], texts


def _resolve(path: str, assigned: dict[str, str | None], base: Path | None, shell: str = "bash") -> Path | None:
    """대입 · 환경 변수로 경로를 푼다 — 명령 치환 · 못 푼 변수(값을 모르는 대입 포함) · 기준을 모르는 상대 경로는 None. Bash 이면
    Git Bash 경로(`/c/…` · `/tmp/…`)를 Bash 가 여는 Windows 경로로 바꾸고, 어디를 여는지 모르면 None(원장 #1940 M06 P1-24).
    Resolve a path from assignments and the environment; unresolvable → None. Bash paths are opened where Git Bash opens them."""
    if "$(" in path or "`" in path:
        return None

    def _lookup(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        if name in assigned:
            return assigned[name] if assigned[name] is not None else "\0"
        return os.environ.get(name, "\0")

    expanded = _VAR.sub(_lookup, path)
    if "\0" in expanded or "$" in expanded:
        return None
    expanded = os.path.expanduser(expanded)
    if shell == "bash":
        expanded = git_bash_to_windows(expanded)
        if expanded is None:
            return None
    p = Path(expanded)
    if p.is_absolute():
        return p
    return base / p if base is not None else None


def _expand_text(text: str, assigned: dict[str, str | None]) -> str | None:
    """게시될 인라인 글의 변수를 셸 변수를 바꾼 글자 대입으로만 푼다 — 그 밖의 변수 · 값을 모르는 대입 · 매개변수 확장 ·
    치환(`$(…)` · 백틱 · 산술 `$[…]`)이 남으면 None.

    훅의 환경은 명령이 도는 셸의 환경이 아니다(셸 프로필이 덮을 수 있다) — 그래서 게시될 글은 환경에서 풀지 않는다.
    Resolve variables in published inline text from literal assignments only; otherwise None.
    """
    unresolved = False

    def _sub(match: re.Match[str]) -> str:
        nonlocal unresolved
        name = match.group("braced") if match.group("braced") is not None else match.group("bare")
        value = assigned.get(name) if _NAME.fullmatch(name) else None
        if value is None:
            unresolved = True
            return ""
        return value

    expanded = _TEXT_VAR.sub(_sub, text)
    if unresolved or _TEXT_VAR.search(expanded) or any(s in expanded for s in ("$(", "$[", "`")):
        return None
    return expanded


def _without_trailing_redirections(words: list[str]) -> list[str]:
    """끝에 붙은 재지정 낱말(`>f` · `2>&1` · `> f`)을 뗀다 / Drop trailing redirection words (and a spaced target)."""
    while words:
        spaced = len(words) > 1 and _REDIRECT_WORD.fullmatch(words[-2])
        if spaced and not spaced.group("target"):
            words = words[:-2]
            continue
        glued = _REDIRECT_WORD.fullmatch(words[-1])
        if glued and glued.group("target"):
            words = words[:-1]
            continue
        break
    return words


def _assignments(text: str, *, forget: bool = True) -> dict[str, str | None]:
    """`text`(gh 호출 앞 글자)에서 셸 변수를 바꾼 글자 대입 — 이름 → 값, 값을 모르면 None. 구분자로 끝나지 않은 마지막
    단순 명령은 뒤따르는 명령의 앞붙임이다. 값은 그때까지의 대입으로 푼다(`A=x; B="$A y"`).

    `forget=False` 는 본문 파일 **경로**용이다 — 사이에 다른 명령이 돌아도 · 앞붙임이 있어도 이름마다 마지막 글자 대입을
    쓴다. 게시되는 것은 그 경로에서 읽은 파일이라 그 파일을 잰다. 게시될 글 자체(기본값)는 사이 명령에서 모두 잊는다.
    Literal assignments that change shell variables; `forget=False` (paths) keeps the last literal value per name.
    """
    masked = _mask_quoted(text)
    assigned: dict[str, str | None] = {}
    start = 0
    opened: list[str] = []  # 열린 복합 명령의 여는 낱말 / openers of the compound commands still open
    # 경계는 다른 판정과 같다 — 재지정 속 `&`(`2>&1`)는 경계가 아니다 / the same breaks as the rest: `2>&1` does not split
    for brk in [*_SIMPLE_COMMAND_BREAK.finditer(masked), None]:
        end = brk.start() if brk else len(text)
        words = [text[start + m.start():start + m.end()] for m in re.finditer(r"\S+", masked[start:end])]
        start = brk.end() if brk else len(text)
        # `#` 로 시작하는 낱말부터 줄 끝까지는 주석이다 / from a word starting with `#` to the line end is a comment
        words = list(itertools.takewhile(lambda w: not w.startswith("#"), words))
        if not words:
            continue
        # 복합 명령(`if … fi` · `{ … }` · `while … done` · `( … )`) 안의 대입은 돌았는지(갈래 · 반복) · 남는지(서브셸)
        # 모른다 — 그 이름은 값을 모르는 것으로 둔다. 같은 줄(`then F=x`)이든 제 줄이든 같다(원장 #1963 «정할 것» 17).
        # Inside a compound command an assignment may not run or may not survive: its name becomes unknown.
        # 여는 낱말을 쌓고 짝이 맞는 닫는 낱말에서 꺼낸다 — case 갈래의 `패턴 )` 는 서브셸을 닫지 않는다(Grok aac95f30)
        # Openers are stacked and popped by their own closer; a case pattern's `)` closes nothing.
        while words and words[0] in _RESERVED_LEADS:
            if words[0] in _COMPOUND_OPENERS:
                opened.append(words[0])
            words = words[1:]
        if words and opened and words[0] == _CLOSER_OF[opened[-1]]:
            opened.pop()
            words = words[1:]
        if opened:
            for word in words:
                match = _ASSIGNMENT_WORD.fullmatch(word)
                if not match:
                    break
                assigned[match.group("name")] = None
            if forget and brk is not None and any(not _ASSIGNMENT_WORD.fullmatch(word) for word in words):
                assigned = dict.fromkeys(assigned)
            # 한 줄에서 닫히는 묶음 · 서브셸(`( F=x )` · `( ( true ) )`) — 닫는 괄호 뒤의 재지정(`) >/dev/null`)은 그 묶음에
            # 붙으니 건너뛴다 / groups and subshells closing on the same line; trailing redirections belong to them
            words = _without_trailing_redirections(words)
            while words and opened and opened[-1] in ("(", "{") and words[-1] == _CLOSER_OF[opened[-1]]:
                opened.pop()
                words = _without_trailing_redirections(words[:-1])
            continue
        if not words:
            continue
        leading = list(itertools.takewhile(bool, (_ASSIGNMENT_WORD.fullmatch(w) for w in words)))
        command = words[len(leading):]
        if not command:
            # 대입뿐인 단순 명령 — 구분자로 끝나야 셸 변수다(끝나지 않았으면 뒤따르는 gh 의 앞붙임)
            # An assignment-only command; without a closing break it prefixes the gh call that follows.
            for match in leading:
                _record(assigned, match, keeps=brk is not None)
            continue
        if not forget:
            continue  # 경로용 — 앞붙임 · 사이 명령은 마지막 글자 대입을 지우지 않는다 / paths keep the last literal value
        for match in leading:
            assigned[match.group("name")] = None  # 앞붙임 — 그 명령의 환경에만 든다 / a prefix: that command's env only
        if brk is None:
            continue  # 구분자로 닫히지 않은 머리 — 뒤따르는 명령(gh · heredoc 을 받는 명령) 자신이다 / the following command
        # 그 밖의 명령 — 선언 내장 · 내장 · 함수가 값을 바꿨는지 모른다: 그때까지의 값을 모두 모르는 것으로 본다
        # Any other command may have changed any value (declarations, builtins, functions): forget them all.
        assigned = dict.fromkeys(assigned)
    return assigned


def _runs_gh_directly(before: str) -> bool:
    """gh 가 단순 명령의 명령 자리에 있는가 — 같은 단순 명령 안의 앞 낱말이 대입 · 투명한 앞붙임뿐이면 참.
    Is gh in command position, preceded only by assignments and pass-through prefixes in its simple command?"""
    masked = _mask_quoted(before)
    # gh 를 감싼 치환(`echo "$(gh …)"` · `URL=$(gh …)`) 안이면 gh 의 단순 명령은 그 치환 안에서 시작한다(Cursor Bugbot #1946)
    # Inside a substitution wrapping gh, gh's simple command starts within it.
    events = list(_substitution_events(before))
    floor = events[-1][2] if events and events[-1][0] == "unclosed" else 0
    breaks = [brk for brk in _COMMAND_BREAK.finditer(masked) if brk.start() >= floor]
    start = breaks[-1].end() if breaks else floor
    words = [before[start + m.start():start + m.end()] for m in re.finditer(r"\S+", masked[start:])]
    return all(w in _TRANSPARENT_PREFIXES or _ASSIGNMENT_WORD.fullmatch(w) for w in words)


# stdin 을 스크립트로 실행하는 셸 · 그 경로를 읽어 실행하는 내장(`source /dev/stdin`) — 그 heredoc 본문은 글이 아니라
# 명령이다(원장 #1963 «정할 것» 17). 다른 언어(python · node)의 heredoc 은 이 검사가 읽지 못한다(알려진 한계).
# Shells that run stdin as a script, and the builtins that run a stdin path; other languages stay a known limit.
_SHELLS = frozenset({"bash", "sh", "zsh", "dash", "ksh", "mksh", "ash"})
_SOURCE_BUILTINS = frozenset({"source", "."})
_MAX_SCRIPT_DEPTH = 3  # 셸 heredoc 을 다시 판정하는 깊이 / how deep executed heredocs are re-judged
_SCRIPT_TOO_DEEP = "(셸이 실행하는 heredoc 이 너무 깊이 겹쳤다 — 안쪽 명령을 못 잰다 · 스크립트를 파일로 만들어 따로 부른다)"
_UNKNOWN_CWD = "\0unknown-cwd"  # 안쪽 판정에 «기준 폴더를 모른다» 를 넘긴다 / tells a nested judge the base is unknown


def _command_name(word: str) -> str:
    """명령 낱말의 이름 — 따옴표 · 경로 · 대소문자 · `.exe` 를 걷는다 / A command word's bare name."""
    return _unquote(word).replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe")


# 뒤 명령을 그대로 실행하는 앞붙임과 그 옵션 가운데 값을 받는 것 — 그 값도 명령 이름이 아니다(Cursor #1984 · Grok aac95f30).
# 셸 heredoc 판별에만 쓴다 — gh 를 바로 부르는지(`_runs_gh_directly`)는 `_TRANSPARENT_PREFIXES` 그대로다.
# Prefixes that run the following command, with their value-taking options; used only to spot a heredoc-running shell.
_PASS_THROUGH_OPTIONS = {
    "env": frozenset({"-u", "--unset", "-C", "--chdir"}),
    "exec": frozenset({"-a"}),
    "command": frozenset(),
    "nohup": frozenset(),
    "time": frozenset({"-o", "--output", "-f", "--format"}),
    "sudo": frozenset({"-u", "--user", "-g", "--group", "-C", "--close-from", "-D", "--chdir", "-h", "--host", "-p",
                       "--prompt", "-r", "--role", "-t", "--type", "-T", "--command-timeout", "-U", "--other-user"}),
    "doas": frozenset({"-u", "-C"}),
}


def _command_words(text: str) -> list[str]:
    """`text` 의 단순 명령 하나의 낱말 — 예약어 · 대입 · 앞붙임과 그 옵션(`command -p` · `env -i` · `exec -a 이름` ·
    `sudo -u 이름`)을 뺀다. / A simple command's words: reserved words, assignments and prefixes with options dropped."""
    masked = _mask_quoted(text)
    words = [text[m.start():m.end()] for m in re.finditer(r"\S+", masked)]
    i = 0
    while i < len(words):
        word = words[i]
        values = _PASS_THROUGH_OPTIONS.get(_command_name(word))
        if values is not None:
            i += 1
            while i < len(words) and words[i].startswith("-"):
                flag = words[i]
                i += 1
                if flag == "--":
                    break  # 옵션 끝 — 다음 낱말은 `-` 로 시작해도 프로그램이다 / options end; the next word is the program
                if flag in values:
                    i += 1  # 그 옵션의 값 / that option's value
            continue
        if word in _RESERVED_LEADS or word in _TRANSPARENT_PREFIXES or _ASSIGNMENT_WORD.fullmatch(word):
            i += 1
            continue
        redirect = _REDIRECT_WORD.fullmatch(word)
        if redirect:  # 명령 앞의 재지정(`2> f bash`) — 띄운 대상은 다음 낱말이다 / a leading redirection, its spaced target next
            i += 1 if redirect.group("target") else 2
            continue
        return words[i:]
    return []


def _runs_stdin(words: list[str]) -> bool:
    """이 단순 명령이 stdin 을 스크립트로 실행하는가 — 셸은 `-c` 도 스크립트 파일 인자도 없을 때(`-s` 면 인자가 있어도,
    스크립트 파일이 stdin 경로여도), `source` · `.` 는 stdin 경로를 받을 때. 재지정 낱말은 인자가 아니다.
    Does this simple command run stdin as a script?"""
    if not words:
        return False
    name = _command_name(words[0])
    if name in _SOURCE_BUILTINS:
        operands = words[2:] if len(words) > 1 and _unquote(words[1]) == "--" else words[1:]
        return bool(operands) and _unquote(operands[0]) in _STDIN_PATHS
    if name not in _SHELLS:
        return False
    reads_stdin, skip, options_done = False, False, False
    for raw in words[1:]:
        if skip:
            skip = False
            continue
        redirect = _REDIRECT_WORD.fullmatch(raw)
        if redirect:
            skip = not redirect.group("target")  # `2> f` — 대상은 다음 낱말 / the target is the next word
            continue
        word = _unquote(raw)
        if not options_done:
            if word in ("--", "-"):
                options_done = True  # bash 는 `-` 도 `--` 처럼 옵션 끝으로 읽는다 / bash reads `-` like `--`
                continue
            if word.startswith("--"):
                skip = word in ("--rcfile", "--init-file")
                continue
            if word[:1] in "-+" and len(word) > 1:
                if "c" in word[1:]:
                    return False  # `-c 글` 이 스크립트다 — stdin 은 데이터 / the -c string is the script; stdin is data
                reads_stdin = reads_stdin or "s" in word[1:]
                skip = word[-1] in "oO"  # `-o 이름` · `+O 이름` 은 값을 받는다 / takes a value
                continue
        # 첫 인자는 스크립트 파일이다 — `-s` 이거나 그 파일이 stdin 경로(`bash /dev/stdin`)면 stdin 을 실행한다(Cursor #1984)
        # the first operand is a script file; stdin still runs with -s or when that file is a stdin path
        return reads_stdin or word in _STDIN_PATHS
    return True


_GROUP_LEAD = re.compile(
    r"\s*(?P<mark>\(|(?:[{!]|case(?:\s+\S+\s+in)?|if|while|until|for|select|do|then|else|elif|time(?:\s+-p)?)(?=\s|$))")
# 낱말이 거기서 끝나야 닫는 낱말이다 — `done.sh` · `}x` 는 명령 이름이다. 빈칸은 bash 의 것만 센다(`_BLANKS`)
# the word must end there: `done.sh` is a command. Only what bash treats as a blank counts
_GROUP_END = re.compile(r"[ \t\n]*(?:\}|done|fi|esac)(?=[ \t\n<>()`&]|$)")


@functools.lru_cache(maxsize=1024)
def _group_marks(text: str) -> tuple[tuple[str, ...], bool, tuple[str, ...], int]:
    """단순 명령 글자의 묶음 부호 — 앞머리에서 연 것들, 닫는 낱말(`}` · `done` …)로 시작하는가, 나머지를 짝 없는 `)` 로 나눈 글, 중간에
    열고 안 닫은 `(` 수(`[[ a =~ (a|b) ]]` · `$(a | b)` 는 `|` 에서 나뉜다).
    A simple command's group marks: those it opens, whether it starts with a closing word, the rest cut at each
    unmatched `)`, and how many `(` are left open in the middle."""
    masked = _mask_quoted(text)
    opened, at = [], 0
    while lead := _GROUP_LEAD.match(masked, at):
        opened.append(lead.group("mark").split()[0])
        at = lead.end()
    closes = bool(_GROUP_END.match(masked, at))
    parts, depth = [], 0
    for place in range(at, len(text)):
        if masked[place] == ")" and not depth:
            parts.append(text[at:place])
            at = place + 1
        else:
            depth += {"(": 1, ")": -1}.get(masked[place], 0)
    return tuple(m for m in opened if m in _COMPOUND_OPENERS), closes, (*parts, text[at:]), depth


_MAX_CASE_PATTERNS = 50  # 한 단순 명령의 `꼴)` 은 겹친 case 수만큼이다 — 잘못 쓴 글을 끝없이 읽지 않는다 / one per nested case; bounds junk


def _enter_command(groups: list[tuple[str, int]], text: str, index: int) -> tuple[str, int]:
    """열린 묶음 `groups` 를 이 단순 명령만큼 나아가게 하고, 명령 글자와 «여기서 닫힌 가장 바깥 묶음이 시작한 명령» 을 돌려준다.
    열린 것이 `case` 면 `)` 는 묶음을 닫지 않는 `꼴)` 이고 그 뒤가 명령이다.
    Step the open groups over one simple command; return its text and where the outermost group it closes began."""
    first = index
    for _pattern in range(_MAX_CASE_PATTERNS):
        opened, closes, parts, left_open = _group_marks(text)
        groups.extend((mark, index) for mark in opened)
        if closes and groups:
            first = min(first, groups.pop()[1])
        for at in range(1, len(parts)):
            began = groups.pop()[1] if groups and groups[-1][0] == "(" else None
            in_a_case = bool(groups) and groups[-1][0] == "case"
            if in_a_case and (began is None or _command_words(parts[at]) or _GROUP_LEAD.match(parts[at])):
                text = ")".join(parts[at:])  # `꼴) 명령` · `(꼴) 명령` — 그 뒤를 새 명령으로 읽는다 / a pattern; read on after it
                break
            first = first if began is None else min(first, began)
        else:
            groups.extend([("(", index)] * left_open)
            break
    return parts[0], first


def _open_backtick(text: str) -> int:
    """끝까지 안 닫힌 역따옴표 치환의 본문이 시작하는 자리 — 없으면 -1 / Where a still open backtick body starts, or -1."""
    start, quoted, dollar, at = -1, False, False, 0  # dollar: 바로 앞이 글자가 아닌 `$` / an unescaped `$` right before
    while at < len(text):
        ch = text[at]
        if ch == "`":  # 치환은 따옴표와 상관없이 다음 역따옴표에서 닫힌다 / it closes at the next one, whatever the quotes inside
            start = at + 1 if start < 0 else -1
        elif ch == '"' and start < 0:
            quoted = not quoted
        elif ch == "'" and start < 0 and not quoted:
            ansi = _ANSI_C_QUOTE.match(text, at - 1) if dollar else None
            at = ansi.end() - 1 if ansi else text.find("'", at + 1)
            if at < 0:
                break
        dollar = ch == "$"
        at += 2 if ch == "\\" else 1
    return start


def _pipes_into(tail: str, runs: Callable[[list[str]], bool]) -> bool:
    """heredoc 연산자 줄의 나머지에서, 파이프로 이어진 뒤 단계 가운데 stdin 을 실행하는 것(`runs`)이 있는가(`cat <<EOF | bash` ·
    `|& bash`). 경계 정규식은 `|&` 를 `|` 와 `&` 둘로 내므로 붙어 있으면 하나로 읽는다(Cursor #1984).
    Does a later stage of this pipeline run stdin, as `runs` tells? An adjacent `|` and `&` is one `|&`."""
    masked = _mask_quoted(tail)
    breaks: list[tuple[int, int, str]] = []
    for brk in _SIMPLE_COMMAND_BREAK.finditer(masked):
        if brk.group() == "&" and breaks and breaks[-1][2] == "|" and breaks[-1][1] == brk.start():
            breaks[-1] = (breaks[-1][0], brk.end(), "|&")
        else:
            breaks.append((brk.start(), brk.end(), brk.group()))
    groups: list[tuple[str, int]] = []  # `| { …; bash; }` — 묶음 안의 뒤 명령도 읽을 수 있다 / one in the group may read it too
    for (_start, end, kind), nxt in zip(breaks, [*breaks[1:], None]):
        if kind not in ("|", "|&") and not groups:
            return False
        stage, _first = _enter_command(groups, tail[end:nxt[0] if nxt else len(tail)], 0)
        if runs(_command_words(stage)):
            return True
    return False


def _heredoc_runs_as_script(prefix: str, tail: str) -> bool:
    """이 stdin heredoc 을 셸이 실행하는가 — `prefix` 는 연산자 앞 글자(앞선 heredoc 본문은 표지), `tail` 은 그 줄의 나머지.
    heredoc 을 받는 명령이 stdin 을 실행하거나(`bash <<EOF`), 파이프 뒤 단계가 실행하거나(`cat <<EOF | bash`), 그 heredoc 이 든
    치환의 결과를 셸 · eval 이 받는다(`bash -c "$(cat <<EOF`). / Does a shell execute this stdin heredoc?"""
    events = list(_substitution_events(prefix))
    if events and events[-1][0] == "unclosed":
        _kind, open_at, inner_at, _arithmetic = events[-1]
        if _command_name((_command_words(_last_simple_command(prefix[:open_at])) or [""])[0]) in _SHELLS | {"eval"}:
            return True
        prefix = prefix[inner_at:]
    return _heredoc_goes_to(prefix, tail, _runs_stdin)


def _heredoc_goes_to(prefix: str, tail: str, runs: Callable[[list[str]], bool]) -> bool:
    """heredoc 을 받는 명령이나 파이프 뒤 단계가 stdin 을 실행하는가(`runs`) / Does its receiver or a later stage run stdin?"""
    head = _UNQUOTED_SEGMENT.match(_mask_quoted(tail)).end()
    opened = _open_backtick(prefix)
    if opened >= 0:  # v=`sed e <<X` — 열린 치환 안이 받는다 / the open substitution receives it
        prefix = prefix[opened:]
    groups: list[tuple[str, int]] = []
    commands, first, at = [], 0, 0
    for stop in [brk.span() for brk in _SIMPLE_COMMAND_BREAK.finditer(_mask_quoted(prefix))] + [(len(prefix), len(prefix))]:
        command, first = _enter_command(groups, prefix[at:stop[0]], len(commands))
        commands.append(command)
        at = stop[1]
    receiver = commands.pop() + " " + tail[:head]
    # `{ …; } <<X` — 그 묶음 안의 어느 명령이든 읽을 수 있다 / any command in the group it is given to may read it
    return any(runs(_command_words(text)) for text in (receiver, *commands[first:])) or _pipes_into(tail[head:], runs)


def _heredoc_runs_in_sed(prefix: str, tail: str) -> bool:
    """이 stdin heredoc 을 `sed` 가 명령으로 돌릴 수 있는가 — 식에 `e` 가 있거나 식을 다 읽지 못했다. `sed` 가 글을 바꾼 뒤
    돌리므로 무엇이 게시되는지는 재지 못한다. / May `sed` run this stdin heredoc as commands, edited first and so unmeasurable?"""
    events = list(_substitution_events(prefix))
    if events and events[-1][0] == "unclosed":
        prefix = prefix[events[-1][2]:]
    return _heredoc_goes_to(prefix, tail, _sed_runs_its_input)


_MAX_SED_CALLS = 8  # 더 많으면 다 읽지 않고 못 읽은 것으로 본다 / past this, the command counts as unread


def _sed_runs_its_input(words: list[str]) -> bool:
    """이 단순 명령의 `sed` 가 입력을 명령으로 돌릴 수 있는가 — 앞에 재지정 · `timeout 5` · `case … in a)` 가 올 수 있어 자리를 가리지
    않는다. / May a `sed` in this simple command run its input? Anything may stand before it, so its position does not matter."""
    names = ((i, _PROGRAM_BASE.fullmatch(_unquote(word))) for i, word in enumerate(words))
    for count, at in enumerate(i for i, name in names if name and name.group("sed")):
        plain = _split(" ".join(words[at + 1:]))
        if plain is None or count >= _MAX_SED_CALLS:
            return True
        script, from_file = _sed_parts(plain)
        if from_file or _sed_reads_as(script) is not False:
            return True
    return False


# 로컬 파일로 가는 재지정의 대상 — 글자 경로만이다. `/dev` · `/proc` 은 화면 · 다른 명령으로 갈 수 있고, 변수 · 치환은 모른다.
# A redirection to a local file by a literal path; /dev and /proc may lead elsewhere, and expansions are unknown.
_TO_LOCAL_FILE = r"[ \t]*>{1,2}[ \t]*(?![\"']?/+(?:dev|proc)/)(?:\"[^\"$`\\\n]+\"|'[^'\n]+'|[\w./:~+-]+)"
_CAT_TO_FILE_BEFORE = re.compile(rf"\s*cat(?P<to>{_TO_LOCAL_FILE})?[ \t]*")
# 여는 줄의 나머지는 그 줄에서 끝나는 글자만이다 — 줄 이음 · 열린 따옴표 · 치환이면 다음 줄이 본문이 아니라 명령이다.
# The rest of the operator line may hold only characters that end with it; otherwise the next line is a command, not text.
_CAT_TO_FILE_AFTER = re.compile(rf"(?P<to>{_TO_LOCAL_FILE})?[ \t]*(?:(?:;|&&)[^\\\"'`$()<]*)?")


# 앞부분을 다르게 읽히게 할 수 있는 것 — 따옴표의 경계를 옮기는 특수 인용과, `cat` 의 뜻을 바꾸는 함수 · 별칭 · 읽어 들인 글.
# What may change how the text before the operator reads: special quoting, or anything that can redefine `cat`.
_MAY_READ_DIFFERENTLY = re.compile(r"\$['\"]|\([ \t]*\)|\b(?:function|alias|eval|source)\b"
                                   r"|(?:^|[\s;&|({])\.[ \t]+(?![ \t\n;&|]|-[^\Wp]|\Z)")  # 뒤에 파일도 `-p` 도 없으면 폴더다 / a folder


def _only_writes_a_file(prefix: str, tail: str) -> bool:
    """이 stdin heredoc 이 `cat` 을 거쳐 로컬 파일 하나로만 가는가 — 앞뒤를 통틀어 재지정이 하나뿐일 때만이다. 앞부분에 주석(그 안의
    따옴표가 경계를 옮긴다)이나 `_MAY_READ_DIFFERENTLY` 가 있으면 아니다. / Does this stdin heredoc go through `cat` into
    exactly one local file? Not when a comment or special quoting before it may move the quotes, or `cat` may be redefined."""
    if _COMMENT.search(prefix) or _MAY_READ_DIFFERENTLY.search(prefix):
        return False
    before = _CAT_TO_FILE_BEFORE.fullmatch(_last_simple_command(prefix))
    after = _CAT_TO_FILE_AFTER.fullmatch(tail)
    return bool(before and after) and bool(before.group("to")) != bool(after.group("to"))


def _local_texts(command: str, heredocs: list) -> set[int]:
    """게시되지 않고 로컬 파일에 쓰이기만 하는 heredoc 들(시작 자리) — 그 본문들을 뺀 나머지에 gh 낱말이 하나라도 있으면 없다.
    쓴 파일을 같은 명령에서 돌려도 같다: 그 안의 gh 는 보지 못한다(쓰기와 실행을 나눠도 같은 한계 — 원장 #2119 «정할 것» 31).
    Heredocs only written to a local file; none when any gh word stands outside them. A gh inside a file that then runs is
    not seen, as when writing and running are two calls."""
    local = [heredoc for heredoc, _body, prefix, _script in heredocs
             if heredoc.group("quote") and _is_stdin_fd(heredoc.group("fd"))
             and _only_writes_a_file(prefix, heredoc.group("tail"))]
    rest, at = [], 0
    for heredoc in local:
        rest.append(command[at:heredoc.end("tail")])
        at = heredoc.end()
    return set() if _mentions_gh("".join([*rest, command[at:]])) else {heredoc.start() for heredoc in local}


def _last_simple_command(text: str) -> str:
    """`text` 의 마지막 단순 명령 글자 / The last simple command of `text`."""
    breaks = list(_SIMPLE_COMMAND_BREAK.finditer(_mask_quoted(text)))
    return text[breaks[-1].end():] if breaks else text


def _base_after(before: str, cwd: str | None, path_assigned: dict[str, str | None], shell: str) -> Path | None:
    """`before` 뒤의 기준 폴더 — cd 를 따라가고, 따라가지 못하는 디렉터리 바꾸기 · 모르는 기준이면 None.
    The base directory after `before`: follows cd; None when unknown."""
    if cwd == _UNKNOWN_CWD or _UNMODELLED_DIR_CHANGE.search(before):
        return None
    base: Path | None = Path(cwd or os.getcwd())
    cds = [_unquote(m.group(1)) for m in _CD.finditer(before)]
    if cds:
        base = _resolve(cds[-1], path_assigned, base, shell)
    return base


# 같은 명령 안에서 게시하는 gh 앞에 와도 파일을 쓰지도 변수를 다시 묶지도 않는 명령 — 이 밖의 명령(대입을 바꾸는 내장 · 스크립트 ·
# 복사 · 편집기 · 목록 밖 모두)이 돌면 검사가 읽은 본문 파일은 옛 내용일 수 있다(원장 #1940 M03 P1-12 · P1-13).
# Commands that write no file and rebind no variable before a publishing gh; anything else may have rewritten the body.
_NON_WRITING_HEADS = frozenset({"cd", "echo", "test", "[", "[[", "true", "false", ":", "pwd", "ls", "cat", "head", "tail",
                                "wc", "grep", "sleep", "date", "which", "type", "mkdir", "fi", "done", "esac", "}", ")"})
_GIT_NON_WRITING = frozenset({"status", "log", "diff", "show", "rev-parse", "push", "fetch", "ls-remote", "ls-files",
                              "remote", "branch", "describe"})
_LEADING_KEYWORDS = frozenset({"if", "then", "else", "elif", "do", "while", "until", "!", "{", "(", "time", "nohup"})
# 단순 명령의 경계 — 리디렉션 안의 `&`(`2>&1` · `>&f` · `&>f`) · `>|` 의 `|` 는 경계가 아니다(Cursor Bugbot #1945).
# Simple-command breaks; the `&` of a redirection and the `|` of `>|` are not breaks.
_SIMPLE_COMMAND_BREAK = re.compile(r"&&|\|\||(?<![<>])&(?!>)|(?<!>)\||[;\n]")
# 출력 리디렉션과 그 대상 — `>f` · `>>f` · `2>f` · `&>f` · `>&f` · `>|f` · `n<>f`(읽기-쓰기로 연다). 쓰기가 아닌 것은
# `/dev/null` 과 `&` 가 붙은 연산자의 fd 복제(`2>&1` · `>&2` · `>&-`)뿐이다 — `> 1` 은 파일 `1` 에 쓰고, `NUL` · `$null` 은 bash
# (리눅스 · Codespaces)에서 파일 이름이 될 수 있다(Cursor #1946). 대상이 비면(`> >(…)`) 쓰기로 본다.
# Output redirections; only /dev/null and fd duplication after an `&` operator are not writes.
_OUTPUT_REDIRECT_TARGET = re.compile(r"(?<![<>\\])(?:\d+|&)?(?P<op>>{1,2}&?|<>)\|?[ \t]*(?P<target>[^\s;&|()<>]*)")
_FD_TARGET = re.compile(r"\d+-?|-")


def _harmless_redirect(op: str, target: str) -> bool:
    """버리는 곳(`/dev/null`)이거나 fd 복제인가 / Is this redirection a discard or an fd duplication?"""
    return target == "/dev/null" or (op.endswith("&") and bool(_FD_TARGET.fullmatch(target)))


def _substitution_opener(text: str, i: int, quoted: bool) -> int:
    """`text[i]` 에서 여는 치환 표시의 길이(없으면 0) — `$(` · 따옴표 밖 `<(` · `>(`.
    Length of a substitution opener at `text[i]`, or 0."""
    if text.startswith("$(", i):
        return 2
    if quoted:
        return 0
    return 2 if text.startswith(("<(", ">("), i) else 0


def _substitution_events(text: str):
    """치환을 따라 읽으며 (종류, 여는 자리, 끝, 산술인가) 를 낸다 — "span"(끝 = 닫는 괄호 다음) · "unclosed"(끝 = 안쪽이 시작하는
    자리, 거기서 멈춘다) · "backtick"(백틱 치환, 거기서 멈춘다). 작은따옴표 안은 글자 그대로라 뺀다.
    Walk the substitutions of `text`, yielding spans, then an unclosed opener or a backtick if any."""
    quote: str | None = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            quote = None if ch == "'" else quote
        elif ch == "\\":
            i += 2
            continue
        elif ch == "`":
            yield "backtick", i, i, False
            return
        elif ch == '"':
            quote = None if quote == '"' else '"'
        elif ch == "'" and quote is None:
            quote = "'"
        elif opener := _substitution_opener(text, i, quote is not None):
            end = _substitution_end(text[i + opener:])
            if end is None:
                yield "unclosed", i, i + opener, False
                return
            yield "span", i, i + opener + end + 1, text.startswith("$((", i)
            i += opener + end + 1
            continue
        i += 1


def _substitution_spans(text: str) -> list[tuple[int, int, bool]] | None:
    """명령 치환 · 프로세스 치환 · 산술 펼침(`$((…))`, bash 만)의 자리 — (여는 표시, 닫는 괄호 다음, 산술인가). bash 의 백틱
    치환 · 닫히지 않은 치환이 있으면 None(안을 모른다).
    Substitution spans; None for a bash backtick or an unclosed one."""
    spans: list[tuple[int, int, bool]] = []
    for kind, start, end, arithmetic in _substitution_events(text):
        if kind != "span":
            return None
        spans.append((start, end, arithmetic))
    return spans


def _substitution_rewriter(text: str, spans: list[tuple[int, int, bool]] | None = None) -> str | None:
    """`text` 의 치환 안에서 파일을 쓰거나 변수를 다시 묶을 수 있는 명령 — 치환은 gh 보다 먼저 돈다(그 자리가 gh 의 인자여도).
    백틱 · 닫히지 않은 치환은 안을 모르니 그 자체로 돌려준다.
    A rewriting command inside a substitution of `text`; substitutions run before gh, even inside its own arguments."""
    spans = _substitution_spans(text) if spans is None else spans
    if spans is None:
        return "`…`"
    for start, end, arithmetic in spans:
        inner = f"(( {text[start + 3:end - 2]} ))" if arithmetic else text[start + 2:end - 1]
        found = _rewriting_command(inner + "\n")
        if found:
            return f"$({found})"
    return None
# 산술 명령 안의 대입(`=` · `+=` · `++` · `--`) — 비교(`==` · `!=` · `<=` · `>=`)는 대입이 아니다.
# An assignment inside an arithmetic command; comparisons are not assignments.
_ARITHMETIC_ASSIGNMENT = re.compile(r"(?<![=!<>])=(?!=)|\+\+|--")


def _rewriting_command(before: str) -> str | None:
    """`before`(게시하는 gh 앞 글자)에서 본문 파일을 쓰거나 변수를 다시 묶을 수 있는 첫 단순 명령 — 없으면 None. 출력 리디렉션
    (버리는 곳 · fd 복제 밖)과 치환 안의 명령도 본다. gh 자신의 단순 명령(마지막 구분자 뒤)은 치환만 본다.
    The first command before gh that may rewrite a file or rebind a variable (redirections and substitutions count)."""
    events = list(_substitution_events(before))
    if events and events[-1][0] == "unclosed":
        # gh 를 감싼 치환(`URL=$(… gh …)`) — 닫는 괄호는 gh 뒤에 있다. 그 바깥과, 그 안에서 gh 앞에 도는 명령을 따로 잰다
        # (Cursor Bugbot #1946 — «닫히지 않은 치환» 으로 막던 오탐). / gh sits inside this substitution: judge outside and inside.
        _kind, open_at, inner_at, _arithmetic = events[-1]
        return _rewriting_command(before[:open_at]) or _rewriting_command(before[inner_at:])
    spans = _substitution_spans(before)
    found = _substitution_rewriter(before, spans)
    if found:
        return found
    # 치환 안은 따로 쟀다 — 바깥 경계 · 낱말 · 리디렉션 판정에서 가린다(`N=$(gh pr view …; true)` 가 한 낱말)
    # Substitutions were judged on their own; mask them so they stay one word outside.
    masked_chars = list(_mask_quoted(before))
    for open_at, end, _arithmetic in spans or ():
        masked_chars[open_at:end] = "_" * (end - open_at)
    masked = "".join(masked_chars)
    start = 0
    for brk in _SIMPLE_COMMAND_BREAK.finditer(masked):
        seg, seg_masked = before[start:brk.start()], masked[start:brk.start()]
        start = brk.end()
        words = [seg[m.start():m.end()] for m in re.finditer(r"\S+", seg_masked)]
        words = list(itertools.takewhile(lambda w: not w.startswith("#"), words))
        words = list(itertools.dropwhile(lambda w: w in _LEADING_KEYWORDS or _ASSIGNMENT_WORD.fullmatch(w), words))
        if not words:
            continue
        # `(( a > b ))` 의 `>` 는 비교다(Cursor Bugbot #1945) — 산술 안의 대입은 변수를 다시 묶는다
        # In `(( … ))` a `>` compares; an assignment there rebinds a variable.
        if words[0].startswith("(("):
            if _ARITHMETIC_ASSIGNMENT.search(seg_masked):
                return "(( … = … ))"
            continue
        # `[[ a > b ]]` 의 `>` 도 비교다 — 리디렉션이 아니다(Grok M03-b 반례) / inside `[[ … ]]` a `>` compares
        for redirect in () if words[0] == "[[" else _OUTPUT_REDIRECT_TARGET.finditer(seg_masked):
            target = seg[redirect.start("target"):redirect.end("target")]
            if not _harmless_redirect(redirect.group("op"), target):
                return f"{words[0]} > …"
        head = _unquote(words[0]).replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe")
        if head == "git":
            rest = iter(words[1:])
            sub = ""
            for word in rest:
                if word == "-c" or word.startswith("--config-env"):
                    # 설정이 명령을 돌릴 수 있다(`core.fsmonitor` · `core.pager` · 별칭 — Cursor Bugbot #1945)
                    # A config override can run a command.
                    return "git -c"
                if word == "-C":
                    next(rest, None)
                elif not word.startswith("-"):
                    sub = word
                    break
            if sub not in _GIT_NON_WRITING:
                return f"git {sub}".strip()
            # diff · log · show 의 `--output` 은 파일을 쓴다(Cursor Bugbot #1945) / `--output` writes a file
            if any(word == "--output" or word.startswith("--output=") for word in words):
                return f"git {sub} --output"
        elif head == "gh":
            # 받기 · 복제 · 체크아웃 · 동기화는 작업 트리 파일을 바꾼다(`gh pr checkout` — Grok M03-b 반례)
            if any(word in ("download", "clone", "checkout", "sync") for word in words[1:]):
                return "gh"
        elif head == "printf":
            if "-v" in words[1:]:
                return "printf -v"
        elif head not in _NON_WRITING_HEADS and not _is_plain_filter([_unquote(word) for word in words]):
            return head
    return None


# 아무것도 게시하지 않는 gh — 무리 · 동작이 이 목록이거나 쓰기 필드 · 메서드가 없는 `gh api`. 명령이 이런 gh 만 부르면 그 글자는
# 공개 글이 되지 않는다(원장 #1940 M03 P2-12). 목록 밖(쓰기인지 모르는 하위 명령 포함)은 지금처럼 명령 글자 전체를 잰다.
# gh calls that publish nothing; a command made only of these is not a public write. Unknown subcommands keep the text scan.
_READ_ONLY_GH = {
    "pr": {"view", "list", "checks", "diff", "status"}, "issue": {"view", "list", "status"},
    "run": {"view", "list", "watch"}, "repo": {"view"}, "release": {"view", "list"}, "workflow": {"view", "list"},
    "label": {"list"}, "gist": {"view", "list"}, "auth": {"status"}, "search": None, "status": None,
}
_API_WRITE_FLAGS = frozenset({"-f", "-F", "--field", "--raw-field", "--input"})


# api 의 쓰기 · 메서드 짧은 플래그를 품은 묶음 — pflag 는 앞 글자(불 플래그 `-i`)를 지나 그 플래그를 읽는다(`-iF 값` ·
# `-ifk=v` · `-iXPOST`). 앞 글자가 실은 값 플래그였다면 쓰기 쪽으로 틀린다(읽기 지름길을 잃을 뿐).
# a cluster holding an api write or method shorthand; erring toward a write only loses the read-only shortcut
_API_WRITE_CLUSTER = re.compile(r"-[A-Za-z]+?(?P<flag>[fFX].*)", re.S)


def _unsplittable(rest: str) -> bool:
    """gh 호출 글자에 이 검사의 낱말 나누기(shlex)가 모르는 꼴이 있는가 — 따옴표 밖 `$'…'` · `$"…"`(bash 가 풀거나 옮긴
    글자가 `-F` 같은 플래그가 된다) · 중괄호 확장(낱말이 여럿으로 갈린다). 원장 #1963 «정할 것» 6.
    Does the call use `$'…'`, `$"…"` or a brace expansion, which shlex does not split the way bash does?"""
    masked = _mask_quoted(rest)
    return (any(ch == "$" and rest[i + 1:i + 2] in ("'", '"') for i, ch in enumerate(masked))
            or any("{" in token and "}" in token and ("," in token or ".." in token) for token in _BLANKS.split(masked)))


# 낱말에 붙은 재지정 — bash 는 따옴표 밖 `<` · `>` 에서 낱말을 끊는다(`-F>/dev/null` 은 `-F` 와 재지정). 앞이 fd 번호 ·
# `{이름}` · `&` 뿐이면 재지정 낱말 하나다. / bash splits a word at an unquoted `<` or `>` unless only an fd spec precedes it
_GLUED_REDIRECTION = re.compile(r"[<>]")
_FD_SPEC = re.compile(r"\d+|\{[A-Za-z_]\w*\}|&")


def _redirection_in_a_value_slot(rest: str) -> bool:
    """재지정이 gh 인자의 짝을 바꾸는가 — 플래그처럼 생긴 낱말 바로 뒤의 재지정(argv 에서 빠져 `-F >/dev/null x` 의 `-F` 값은
    `x`), 그리고 낱말에 붙은 재지정(`-F>/dev/null x` 도 같다). 따옴표 안의 `<` · `>` 는 글자다. 원장 #1963 «정할 것» 6.
    Does a redirection re-pair gh arguments: right after a flag-like word, or glued to a word?"""
    masked = _mask_quoted(rest)
    for token in _BLANKS.split(masked):
        glued = _GLUED_REDIRECTION.search(token)
        if glued and glued.start() and not _FD_SPEC.fullmatch(token[:glued.start()]):
            return True
    spans = [match.span() for match in re.finditer(r"[^ \t\n]+", masked)]
    for (prev_start, prev_end), (start, end) in zip(spans, spans[1:]):
        prev = _QUOTING.sub("", rest[prev_start:prev_end])
        if (_REDIRECT_WORD.fullmatch(masked[start:end]) and prev.startswith("-") and prev not in ("-", "--")
                and "=" not in prev):
            return True
    return False


def _quoted_redirection_lookalike(rest: str, words: list[str]) -> bool:
    """재지정처럼 보이는 낱말이 따옴표 · 이스케이프 안의 글자인가 — 낱말(따옴표가 걷힌 것)에서 센 재지정 꼴이 가린 글자의
    재지정보다 많다. 그 낱말을 재지정으로 건너뛰면 뒤의 본문 파일 플래그를 놓친다(`--title '>' --body-file f`). 원장 #1963 «정할 것» 6.
    Is a redirection-looking word really quoted text, which `_targets` would skip as a redirection?"""
    looks = sum(bool(_REDIRECT_WORD.fullmatch(word)) for word in words)
    real = sum(bool(_REDIRECT_WORD.fullmatch(token)) for token in _BLANKS.split(_mask_quoted(rest)) if token)
    return looks > real


def _ambiguous_end_of_options(words: list[str]) -> bool:
    """플래그처럼 생긴 낱말(`=` 없는 `-x` · `--x` · 묶음) 바로 뒤에 `--` 가 있는가 — pflag 는 값을 받는 플래그 뒤의 `--` 를 그
    값으로 먹어(옵션 끝이 아니다) 뒤의 `-F 파일` 이 플래그로 산다. 불 플래그인지 값 플래그인지 몰라 못 잰 것이다(원장 #1963 N01).
    재지정 낱말과 그 대상은 argv 에서 빠지니 건너뛰고 본다(`-t >/dev/null --` 도 gh 에게는 `-t --`).
    Is a `--` right after a flag-like word, where pflag may take it as that flag's value? Redirections are skipped."""
    argv: list[str] = []
    target_next = False
    for word in words:
        if target_next:
            target_next = False  # 재지정 대상은 한 낱말이다 — 연산자 꼴(`'>'`)이어도 / a target is one word, whatever it looks like
            continue
        redirect = _REDIRECT_WORD.fullmatch(word)
        if redirect:
            target_next = not redirect.group("target")
            continue
        argv.append(word)
    return any(word == "--" and prev.startswith("-") and prev != "--" and "=" not in prev
               for prev, word in zip(argv, argv[1:]))


# `gh api` 의 플래그 — 값을 받는 것과 아닌 것(gh 2.88 의 `gh help api` 실측). 여기 없는 플래그가 있으면 메서드를 모르는 것이다.
# Flags of `gh api`; an unlisted one means the method is unknown.
_API_VALUE_FLAGS = frozenset({"-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "-q", "--jq",
                              "-t", "--template", "-p", "--preview", "--cache", "--hostname"})
_API_BOOLEAN_FLAGS = frozenset({"-i", "--include", "--paginate", "--slurp", "--silent", "--verbose"})


# 따옴표 밖의 주석 — 그 뒤는 셸이 버리는데 낱말 나누기(shlex)는 낱말로 남긴다 / a comment the shell drops but shlex keeps
_COMMENT = re.compile(r"(?<![^\s;&|()])#")


# 주소의 끝 토막이 graphql 인가 — 전체 주소 · 물음표 뒤 글자가 붙어도 / does the address end in graphql, query aside?
_GRAPHQL_PATH = re.compile(r"(?:^|/)graphql/*(?:[?#]|$)", re.I)


def _is_explicit_get(words: list[str], rest: str | None) -> bool:
    """`gh api` 인자가 모두 아는 꼴이고 메서드를 GET 으로만 밝혔는가 — 그러면 필드는 조회 문자열이 되어 글로 남지 않는다.
    파일을 읽는 필드(`키=@파일`) · `--input` · GraphQL(메서드와 상관없이 고칠 수 있다)은 아니다. 원문 글자(`rest`)에 따옴표 밖
    주석이나 괄호가 있으면 그 뒤의 낱말은 gh 의 인자가 아니고, 치환이 있으면 그 안의 글을 gh 의 인자로 잘못
    읽을 수 있다 — 둘 다 GET 으로 보지 않는다.
    Are all `gh api` arguments understood and is GET the only method named? Then fields only form a query string. After an
    unquoted comment or parenthesis words never reach gh, and text inside a substitution may be misread as one."""
    if rest is None or any(mark in rest for mark in ("$(", "`", "${")):
        return False
    masked = _mask_quoted(rest)
    if _COMMENT.search(masked) or "(" in masked or ")" in masked:
        return False
    methods, skip_next = [], False
    argv = _without_trailing_redirections(words[1:])
    for i, word in enumerate(argv):
        if skip_next:
            skip_next = False
            continue
        if not word.startswith("-"):
            if _REDIRECT_WORD.fullmatch(word) or _GRAPHQL_PATH.search(word):
                return False
            continue
        flag, value = _flag_value(argv, i)
        if word in _API_BOOLEAN_FLAGS:
            continue
        if flag not in _API_VALUE_FLAGS or value is None:
            return False
        skip_next = word == flag
        # 재지정은 argv 에서 빠진다 — 플래그 뒤에 끼거나 붙어 있으면(`-q>f`) 값은 그 뒤의 낱말이다. 따옴표는 이미 걷혀 붙은 값의
        # `<` · `>` 는 모두 재지정으로 본다 / a redirection after or glued to a flag makes the next word its value
        if _REDIRECT_WORD.fullmatch(value) if skip_next else _GLUED_REDIRECTION.search(word):
            return False
        if flag in ("-X", "--method"):
            methods.append(value.upper())
        elif flag in ("-F", "--field") and value.partition("=")[2].startswith("@"):
            return False
    return bool(methods) and set(methods) == {"GET"}


def _is_read_only_gh(words: list[str], rest: str | None = None) -> bool:
    """이 gh 호출이 아무것도 게시하지 않는가 — 원문 글자(`rest`)를 주지 않으면 필드가 있는 GET 은 읽기로 보지 않는다.
    Does this gh call publish nothing? Without the raw text a GET with fields is not trusted."""
    group = words[0] if words else ""
    if group == "api":
        if _is_explicit_get(words, rest):
            return True
        words = [f"-{cluster.group('flag')}" if (cluster := _API_WRITE_CLUSTER.fullmatch(word)) else word
                 for word in words]
        for i, word in enumerate(words):
            flag, value = _flag_value(words, i)
            if flag in _API_WRITE_FLAGS:
                return False
            if flag in ("-X", "--method") and (value or "").upper() != "GET":
                return False
        return True
    if group not in _READ_ONLY_GH:
        return False
    allowed = _READ_ONLY_GH[group]
    return allowed is None or (len(words) > 1 and words[1] in allowed)


# 하위 명령 낱말의 글자 목록을 도는 반복문 머리 — 그 몸통의 첫 명령이 gh 이거나 글자를 찍는 echo 하나 다음이 gh 일 때만 맞는다.
# 반복 변수는 소문자로 시작한다 — 셸이 뜻을 정한 변수(`IFS` · `RANDOM` · `_`)는 글자 그대로 펼쳐지지 않는다.
# The head of a loop over literal subcommand words (a lowercase name, never a shell variable), right before the gh call (one literal echo may come first).
_HELP_WORD = re.compile(r"[a-z][a-z0-9-]*")
_HELP_ITEM = r"(?:\"[a-z0-9 -]+\"|'[a-z0-9 -]+'|[a-z0-9-]+)"
_HELP_LOOP = re.compile(
    r"(?:^|[;\n])[ \t]*for[ \t]+(?P<name>[a-z]\w*)[ \t]+in[ \t]+(?P<items>" + _HELP_ITEM + r"(?:[ \t]+" + _HELP_ITEM
    + r")*)[ \t]*[;\n]\s*do\s+(?:echo[ \t]+(?:\"(?:[^\"`$\\]|\$[A-Za-z_])*\"|[\w=.-]+)[ \t]*[;\n]\s*)?$")


# 반복문 앞에 와도 되는 것 — `cd` 뿐이다. 다른 명령은 함수 · 별칭 · 낱말 나누기를 바꿔 반복 변수의 값을 모르게 할 수 있다.
# Only `cd` may come before the loop: anything else could redefine a command or word splitting.
_ONLY_CD = re.compile(r"\s*(?:cd[ \t]+(?:\"[^\"`$\\\n]+\"|[\w./:~-]+)[ \t]*(?:(?:&&|;|\n)\s*|\Z))*")
# gh 호출부터 `done` 까지 와도 되는 것 — 버리는 재지정과 글을 거르는 파이프뿐이다. 그 밖의 명령은 다음 바퀴의 값을 바꿀 수 있다.
# From the call to `done`: only discarding redirections and text filters, since anything else runs before the next round.
_HELP_LOOP_END = re.compile(
    r"gh[ \t]+\$\{?\w+\}?[ \t]+--help(?:[ \t]*2>(?:/dev/null|&1))?"
    r"(?:[ \t]*\|[ \t]*(?:grep|head|tail|cut|sed|sort|uniq|wc)"
    r"(?:[ \t]+(?:'[^'\n]*'|\"(?:[^\"`$\\\n]|\$[A-Za-z_])*\"|[\w./,=:-]+))*)*[ \t]*[;\n]\s*done(?![\w-])")


def _prints_help(words: list[str], text: str, start: int) -> bool:
    """이 gh 호출이 도움말만 찍는가 — `--help` 가 마지막이고 앞이 내장 하위 명령의 낱말뿐이다(플래그가 앞에 있으면 `--help` 가 그
    값일 수 있다). 하위 명령이 반복 변수면 바로 앞 반복문의 글자 목록이 모두 그래야 하고, 그 앞과 몸통의 나머지도 허락 목록뿐이다.
    Does this gh call only print help? `--help` is last after plain built-in subcommand words, or after a loop variable whose
    literal items are all such words."""
    words = _without_trailing_redirections(list(words))
    if len(words) < 2 or words[-1] != "--help":
        return False
    calls = [words[:-1]]
    if words[0].startswith("$"):
        loop = _HELP_LOOP.search(text[:start])
        if (not loop or words[0] not in (f"${loop['name']}", f"${{{loop['name']}}}")
                or not _ONLY_CD.fullmatch(text[:loop.start()])
                or not (end := _HELP_LOOP_END.match(text, start)) or _mentions_gh(end.group()[len("gh"):])):
            return False
        calls = [item.strip("\"'").split() for item in re.findall(_HELP_ITEM, loop["items"])]
    return all(call and all(_HELP_WORD.fullmatch(word) for word in call) and call[0] in _GH_BUILT_IN_COMMANDS
               and call[0] not in _RUNS_ANOTHER_PROGRAM and _RUNS_ANOTHER_COMMAND.get(call[0]) not in call[1:]
               for call in calls)


def _substitution_end(text: str) -> int | None:
    """`$(` 바로 뒤 글자에서 그 치환을 닫는 `)` 의 자리 — 따옴표 · 안쪽 괄호를 따라 센다. 못 찾으면 None(원장 #1940 M03 P2-15).
    Where the `)` closing a `$(` substitution sits, following quotes and nested parens; None when it never closes."""
    depth, quote, i = 0, None, 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            quote = None if ch == "'" else quote
        elif ch == "\\":
            i += 2
            continue
        elif quote == '"':
            quote = None if ch == '"' else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                return i
            depth -= 1
        i += 1
    return None


# gh 호출을 끝내는 글자 — 재지정의 `>&` · `&>` · `>|` 는 아니다 / what ends a call, redirections aside
_CALL_END = re.compile(r"[\n;)]|(?<![<>])&(?!>)|(?<!>)\|")
# 셸이 명령을 읽는 문맥 — 나머지는 따옴표 · `${…}` · 산술 안이라 글자다 / contexts in which the shell reads commands
_CODE_CONTEXTS = ("", "(", "$(", "`", "case", "case?")
_WORD_BREAKS = " \t\n;|&()<>`"
_KEYWORDS = frozenset({"do", "then", "else", "elif", "if", "while", "until", "time", "-p", "coproc", "!"})
_EXPANSION_OPERATOR = re.compile(r"\$\{[#!]?(?:\w+|[@*?$!-])?(?:\[[^\]\n]{0,200}\])?([%#/^,]?)")
_SUBSCRIPT_ASSIGNED = re.compile(r"\[[^\n]{0,200}?\]\+?=")
_PLAIN_WORD = re.compile(r"[^\s;&|()<>\"'`$\\\[]+")


class _ShellReader:  # pylint: disable=too-few-public-methods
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
        return i in self._pairs and self.text.startswith("))", self._pairs[i])

    def _read(self) -> tuple[int, bool, bool]:  # pylint: disable=too-many-return-statements
        text, i, stack, top = self.text, self.i, self.stack, self.top
        ch = text[i]
        if ch == "`" and "`" in stack:  # 백틱은 안의 따옴표와 상관없이 다음 백틱에서 끝난다 / quotes inside do not hide the end
            del stack[stack.index("`"):]
            return 1, True, False
        if ch == "\\" and top != "'":
            if text[i + 1:i + 2] == "\n":  # 줄 잇기는 없는 것과 같다 / a continued line reads as if joined
                return 2, not self.starts_word(), self._head
            return 2, True, False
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

    def _read_code(self) -> tuple[int, bool, bool]:  # pylint: disable=too-many-return-statements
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


def _places_of_calls(text: str, starts: list[int]) -> dict[int, str]:
    """`starts` 의 명령마다 — 주석 안이면 `#`, 아직 열린 백틱이 바로 감싸면 백틱, 아니면 빈 글.
    For each command: `#` inside a comment, a backtick when one directly encloses it, else empty."""
    reader, found, note = _ShellReader(text), {}, False
    for start in starts:
        while reader.i < start:
            note = reader.in_comment()
            reader.step()
        inner = next((mark for mark in reversed(reader.stack) if mark not in ("(", "case")), "")
        found[start] = "#" if note else "`" if inner == "`" else ""
    return found


def _as_one_word(text: str, ticked: bool) -> str | None:
    """gh 뒤의 글자를 큰따옴표 안 치환 · 펼침마다 그 속의 따옴표 · 주석과 따옴표 안의 연산자를 `+` 로 가려 돌려준다 — 셸은 그것을
    낱말의 한 조각으로 읽는데, 낱말 나누기(shlex)는 안쪽 따옴표에서 바깥이 닫혔다고 읽는다. 겹친 치환은 도는 명령이라 연산자를 남긴다.
    그 호출의 끝(구분자 · 주석 · gh 를 감싼 `)`, `ticked` 면 백틱)에서 멈춘다. 끝을 모르면(닫히지 않음 · 못 읽는 heredoc) None.
    The arguments of this gh call with every double-quoted substitution masked; None when its end is unknown."""
    reader, out = _ShellReader(text, 0, ("`",) if ticked else ()), list(text)
    floor = len(reader.stack)
    while reader.i < len(text):
        i, top, depth = reader.i, reader.top, len(reader.stack) - floor
        if depth < 0:  # 바깥 백틱이 따옴표 안에서 닫혔다 / the outer backtick closed inside a quote
            return None
        note = reader.in_comment()
        if depth == 0 and ((ticked and text[i] == "`") or note or _CALL_END.match(text, i)):
            return "".join(out[:i])
        if depth and top in _CODE_CONTEXTS and _UNPARSED_HEREDOC.match(text, i):
            return None
        nested = depth > 1 and reader.stack[floor] == '"'
        size = reader.step()
        token = text[i:i + size]
        if not nested or (len(reader.stack) - floor > depth and token not in ("'", '"', "$'", "(", "((")) or token[0] == "\\":
            continue
        if top in ("'", "$'"):
            hidden = "'\"\\|&;<>()#$`"
        elif top in _CODE_CONTEXTS:
            hidden = token if note or token == "$'" else "'\""
        else:
            hidden = "'\"|&;<>()"
        # `+` 는 `$` 뒤에 와도 펼침이 되지 않는다(`_` 면 `$_`) / unlike `_`, it forms no expansion after `$`
        out[i:i + size] = ["+" if ch in hidden else ch for ch in token]
    return "".join(out) if len(reader.stack) == floor else None


def _gh_segments(stripped: str,
                 text_spans: list[tuple[int, int]] = ()) -> list[tuple[int, int, str, list[str] | None]]:
    """명령 글자 속 gh 호출마다 (시작 자리, 끝 자리, 그 호출의 인자 글자, 낱말 또는 None). 끝은 따옴표 밖 첫 구분자 — `$(gh …)`
    안이면 그 치환을 닫는 괄호에서 먼저 자른다. 따옴표 «글자» 자리(`_quoted_text_spans`) 안의 gh 낱말은 호출이 아니다.
    큰따옴표 안의 치환이 따옴표를 또 열어 셸이 다르게 읽으면, 셸처럼 읽은 같은 호출을 하나 더 낸다(끝을 모르면 낱말 없이) — 둘 중
    하나라도 막으면 막는다. 자리는 원래 것을 그대로 써서, 더 읽은 만큼이 «알아본 호출» 로 넓어지지 않게 한다.
    Each gh call: (start, end, its argument text, words or None); none starts inside a quoted text span. A call the
    shell reads differently is listed again as the shell reads it; its span stays the original one."""
    segments = []
    calls = [seg for seg in _GH_START.finditer(stripped) if not _in_spans(seg.start(), text_spans)]
    places = _places_of_calls(stripped, [seg.start() for seg in calls])
    for seg in calls:
        tail = stripped[seg.end():]
        place = places[seg.start()]
        # 주석 안의 gh 는 돌지 않는다 — 처음 읽기만 둔다 / a gh in a comment never runs; the first reading is enough
        whole = _as_one_word(tail, place == "`") if place != "#" else ""
        if stripped[:seg.start()].rstrip().endswith("$("):
            end = _substitution_end(tail)
            tail = tail if end is None else tail[:end]
        rest = tail[:_UNQUOTED_SEGMENT.match(_mask_quoted(tail)).end()]
        segments.append((seg.start(), seg.end() + len(rest), rest, _canonical_call(_split(rest))))
        if place != "#" and whole != rest:
            segments.append((seg.start(), seg.end() + len(rest), rest if whole is None else whole,
                             None if whole is None else _canonical_call(_split(whole))))
    return segments


# 따옴표 «글자» 자리를 쓰는 명령 — 허락 목록이다(원장 #1940 M03 «따옴표 안 gh 낱말»). 명령 전체가 이것뿐일 때만 따옴표
# 인자를 글자로 본다. 머리는 낱말 그대로 맞춘다 — 경로 · 대소문자가 다르거나 대입이 앞붙으면 다른 프로그램 · 환경일 수 있다.
# test · [ 는 배열 첨자를 산술로 평가해 그 안의 치환을 돌리고, printf 는 옵션(-v)으로 변수 · 배열 첨자에 쓰고(그 첨자도 산술로
# 평가된다), gh 는 표준 입력 · 별칭으로 글자를 실행할 수 있어 넣지 않는다.
# Commands whose quoted arguments may be text (an allowlist); heads match verbatim.
_QUOTED_TEXT_HEADS = frozenset({"echo", "printf", "grep", "egrep", "fgrep"})
_TEXT_ONLY_HEADS = _QUOTED_TEXT_HEADS | frozenset({"cd", "ls", "cat", "head", "tail", "wc", "mkdir", "pwd", "true",
                                                  "false", "sleep"})
# git 하위 명령마다 허락하는 옵션 — (긴 옵션 · 단독 짧은 옵션, 묶어 쓸 수 있는 짧은 글자). commit · tag 는 `-m` ·
# `--message` 의 값(메시지)을 받는다. 이 밖의 옵션(-e 편집기 · -c 재편집 · -S 서명 · -F 파일 · --output 쓰기 등) · 하위 명령
# (push 의 --receive-pack · show 의 --ext-diff 등) · 앞 옵션(`-C 폴더` · `--no-pager` 밖 — `-c` 는 편집기 · fsmonitor · 훅
# 경로를 바꿔 쓴 메시지를 돌린다)이 있으면 면제하지 않는다.
# Allowed options per git subcommand; any other option, subcommand or leading option disables the exemption.
_GIT_TEXT_OPTIONS: dict[str, tuple[frozenset[str], str]] = {
    "commit": (frozenset({"--quiet", "--all", "--allow-empty", "--amend", "--no-edit", "--signoff", "--no-verify"}),
               "qasn"),
    "tag": (frozenset({"--annotate", "--force"}), "af"),
    "add": (frozenset({"--all", "--update"}), "Au"),
    "log": (frozenset({"--oneline", "--stat"}), ""),
    "status": (frozenset({"--short", "--branch", "--porcelain"}), "sb"),
    "rev-parse": (frozenset({"--short", "--abbrev-ref", "--verify", "--show-toplevel"}), "q"),
}
_GIT_MESSAGE_COMMANDS = frozenset({"commit", "tag"})
_LOG_COUNT = re.compile(r"-\d+")


def _quote_spans(text: str) -> list[tuple[int, int]]:
    """따옴표로 싼 자리마다 (여는 따옴표, 닫는 따옴표 뒤) — 작은따옴표 안은 글자, 큰따옴표 안의 역빗금은 다음 글자를 넘긴다.
    닫히지 않은 따옴표는 끝까지. / (start, end) of every quoted region."""
    spans, quote, start, i = [], None, 0, 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                spans.append((start, i + 1))
                quote = None
        elif ch == "\\":
            i += 2
            continue
        elif ch in "'\"":
            quote, start = ch, i
        i += 1
    if quote:
        spans.append((start, len(text)))
    return spans


def _git_text_subcommand(words: list[str]) -> str | None:
    """git 이 글자를 실행하거나 파일로 남길 길 없이 쓰였으면 그 하위 명령, 아니면 None — 앞 옵션은 `-C 폴더` · `--no-pager`
    뿐, 하위 명령 옵션은 `_GIT_TEXT_OPTIONS` 의 것뿐이다. 옵션이 아닌 낱말(경로 · 태그 이름 · 리비전)은 실행되지 않는다.
    The subcommand when git runs with allowlisted options only, else None."""
    k = 1
    while k < len(words) and words[k].startswith("-"):
        if words[k] == "--no-pager":
            k += 1
        elif words[k] == "-C" and k + 1 < len(words):
            k += 2
        else:
            return None
    if k >= len(words) or words[k] not in _GIT_TEXT_OPTIONS:
        return None
    sub, args, i = words[k], words[k + 1:], 0
    flags, letters = _GIT_TEXT_OPTIONS[sub]
    message = sub in _GIT_MESSAGE_COMMANDS
    while i < len(args):
        word = args[i]
        i += 1
        if word == "--":
            break  # 뒤는 모두 경로 / pathspecs follow
        if not word.startswith("-") or word in flags or (sub == "log" and _LOG_COUNT.fullmatch(word)):
            continue
        if message and word in ("-m", "--message"):
            i += 1  # 값은 다음 낱말 / the value is the next word
            continue
        if message and word.startswith("--message="):
            continue
        if word.startswith("--") or word == "-":
            return None
        for at, letter in enumerate(word[1:], start=1):
            if message and letter == "m":
                if at == len(word) - 1:
                    i += 1  # `-qm 값` — 값은 다음 낱말 / the value is the next word
                break  # `-mfoo` — 붙은 값 / a stuck value
            if letter not in letters:
                return None
    return sub


def _after_message_flag(before: str, letters: str) -> bool:
    """`before` 가 메시지 플래그(`-m` · `-qam` 같은 묶음 · `--message` · `--message=`)로 끝나는가 — 그 뒤 따옴표가 메시지다.
    Does `before` end with a message flag, so that the next quoted region is the message?"""
    return re.search(rf"(?:^|\s)(?:-[{letters}]*m|--message)(?:\s+|=)?$", before) is not None


def _expands(text: str) -> bool:
    """작은따옴표 밖에 `$`(`$?` 밖) · 백틱이 있는가 — 큰따옴표 안에서도 치환 · 매개변수가 펼쳐지고, 배열 첨자는 산술로 평가돼
    값 속 `$(…)` 까지 돌린다(`"${a[$_]}"`). 작은따옴표 안은 글자다.
    Is there a `$` (other than `$?`) or a backtick outside single quotes?"""
    quote, i = None, 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            quote = None if ch == "'" else quote
        elif ch == "\\":
            i += 1  # 다음 글자는 글자 그대로 / the next character is literal
        elif ch == "`" or (ch == "$" and not text.startswith("$?", i)):
            return True
        elif ch == '"':
            quote = None if quote == '"' else '"'
        elif ch == "'" and quote is None:
            quote = "'"
        i += 1
    return False


# 입력을 거르기만 하는 명령과 허락하는 낱말 — 파일에 쓰거나(`sort -o` · `uniq 입력 출력` · `sed w`) 글자를 돌리는(`sed e` ·
# `sort --compress-program`) 길이 없는 꼴만이다(원장 #2053 P1-2).
# Filters that can neither write a file nor run their input, with the argument shapes allowed for each.
_FILTER_WORDS = {
    "cut": re.compile(r"-[cdf].*|[\d,-]+|\S"), "tr": re.compile(r"-[cds]+|[^-].*", re.S), "uniq": re.compile(r"-[cdiu]+"),
    "sort": re.compile(r"-[bdfghinruV]+|-k[\d.,bdfginrV]+"),
}
_SED_LINES = re.compile(r"\d+(?:,(?:\d+|\$))?p")
# 셸이 펼치지 않는 파일 이름만 — 중괄호 · 와일드카드는 펼친 뒤 옵션이 될 수 있다 / only names the shell leaves alone
_PLAIN_FILE = re.compile(r"[\w./:][\w./:+-]*")


def _is_plain_filter(words: list[str]) -> bool:
    """입력을 거르기만 하는 호출인가 — `sed` 는 `-n 줄번호p 파일…` 만이다 / Does this call only filter its input?"""
    argv = [word for word in words[1:] if not _REDIRECT_WORD.fullmatch(word)]
    if words[0] == "sed":
        return (len(argv) >= 2 and argv[0] == "-n" and _SED_LINES.fullmatch(argv[1]) is not None
                and all(_PLAIN_FILE.fullmatch(word) for word in argv[2:]))
    allowed = _FILTER_WORDS.get(words[0])
    return allowed is not None and all(allowed.fullmatch(word) for word in argv)


def _quoted_text_spans(stripped: str) -> list[tuple[int, int]]:
    """따옴표 «글자» 자리 — 그 안의 gh 낱말 · 본문 파일 플래그는 호출이 아니다. 명령 전체가 허락 목록의 명령뿐이고, 작은따옴표
    밖의 `$`(`$?` 밖) · 백틱 · 따옴표 밖 괄호(서브셸 · 함수 정의 · 프로세스 치환) · 파일에 쓰는 재지정이 없을 때만이다 — 같은
    명령 안에서 따옴표 글자가 실행되거나 실행하는 명령으로 넘어갈 길이 없다. 자리는 echo · printf · grep 의 따옴표 인자와
    git commit · tag 의 메시지 값이다. 이미 있는 git 훅 · 설정이나 뒤 명령이
    파일을 실행하는 길은 이 검사가 원래 보지 않는다(명령 글자만 잰다).
    Quoted text spans whose gh words and body-file flags are not calls; empty unless the whole command is allowlisted."""
    if _expands(stripped):
        return []
    masked = _mask_quoted(stripped)
    if "(" in masked or ")" in masked:
        return []
    for redirect in _OUTPUT_REDIRECT_TARGET.finditer(masked):
        if not _harmless_redirect(redirect.group("op"), stripped[redirect.start("target"):redirect.end("target")]):
            return []
    # 커밋 · 태그가 없는 명령에서만 읽기만 하는 gh 를 곁에 둔다 / a read-only gh is accepted only without a commit or tag
    reads_only = re.search(r"\b(?:commit|tag)\b", masked) is None
    spans, start = [], 0
    for brk in [*_SIMPLE_COMMAND_BREAK.finditer(masked), None]:
        end = brk.start() if brk else len(stripped)
        command = stripped[start:end]
        words = _split(command) if command.strip() else []
        if words is None:
            return []
        if words:
            head = words[0]
            sub = _git_text_subcommand(words) if head == "git" else None
            # printf 의 옵션(-v)은 재지정 뒤에도 산다 — bash 는 재지정을 인자로 세지 않는다(Cursor #1955 · 실측). 그래서 머리 뒤
            # 어느 낱말이든 `-` 로 시작하면 면제하지 않는다. / printf options survive after a redirection: check every word
            known = (head in _TEXT_ONLY_HEADS or sub or _is_plain_filter(words)
                     or (reads_only and head == "gh" and _is_read_only_gh(words[1:])))
            if not known or (head == "printf" and any(w.startswith("-") for w in words[1:])):
                return []
            letters = _GIT_TEXT_OPTIONS[sub][1] if sub in _GIT_MESSAGE_COMMANDS else None
            for at, to in _quote_spans(command):
                if head in _QUOTED_TEXT_HEADS or (letters is not None and _after_message_flag(command[:at], letters)):
                    spans.append((start + at, start + to))
        start = brk.end() if brk else end
    return spans


def _in_spans(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= pos < end for start, end in spans)


# 호출처럼 보이는 gh — 대소문자를 가리지 않는 호출 시작(맨이름 · 경로 · 따옴표로 감싼 이름 · 역빗금)과, 따옴표를 열자마자
# 오는 gh(`bash -c "gh …"` · `cmd /c "gh …"` · `Invoke-Expression "gh …"` · `$'gh' …`). 호출 판정(`_GH_START`)은 대소문자를
# 가리고 따옴표 바로 뒤를 호출 자리로 보지 않아(제목 속 «GH Actions» 를 호출로 읽지 않으려고), 이런 gh 의 본문 파일
# (`-F k=@f` · `--input f`)은 명령 글자만 쟀다(원장 #1940 M03).
# Call-like gh words the case-sensitive call start does not recognise: other letter cases, and gh right after a quote.
_GH_START_ANY_CASE = re.compile(r"(?:^|(?<=[\s;&|(]))" + _GH_WORD + r"\s+", re.I)
# 낱말로 선 gh — 대소문자 · 앞의 따옴표 · 뒤 글자를 가리지 않는다(`"gh …` · `$'gh'` · `&("gh")` · `xargs gh` · `-FilePath gh` ·
# `gh^`). 경로의 한 마디(`~/.config/gh` — 경로로 부른 gh 는 위 꼴이 잡는다) · 대입 · 플래그 값(`=gh` — 대입은
# `_GH_INDIRECT` 가 맡는다) · 파일 이름(`gh.md`)은 뺀다. / A standalone gh word, excluding path parts, `=gh` and file names.
# 뒤 글자로 예외를 두지 않는다 — 따옴표 글자(정규식) 속 «gh\|» 같은 오탐은 받아들인다(명령을 나누거나 Grep 도구를 쓴다).
# 뒤 글자로 좁힐 때마다 gh 를 인자와 함께 실행하는 꼴이 열렸다 — 재지정 · 빈 따옴표 잇기 · 중괄호 확장 · 펼침, 풀리면
# `gh.exe` · `gh pr` 가 되는 이스케이프, ANSI-C 등에서 공백으로 풀리는 이스케이프, 글자를 잘라 붙여 실행하는 꼴(#1958 실측).
# No follower-based exception: every narrowing opened a way to run gh with arguments, so the rare false positive stays.
_GH_BARE_WORD = re.compile(r"(?<![\w.=/\\-])gh(?:\.exe)?(?![\w.-])", re.I)
# 하위 명령 자리의 평범한 낱말 · 하위 명령 없이 쓰는 최상위 플래그 — 그 밖(따옴표 글 하나 · 다른 플래그 · 백틱 · 변수)이면
# 실제 인자가 다른 꼴로 넘어간다(`Start-Process gh '…'` · `-ArgumentList` · PowerShell 줄 이음).
# A plain subcommand word (or a top-level flag); anything else means the real arguments travel another way.
_PLAIN_SUBCOMMAND = re.compile(r"[a-z][a-z0-9-]*|--version|--help|-h")
# gh 의 내장 최상위 명령 · 그 별칭 · 도움말 주제(gh 2.89 의 `gh help` · `gh help <명령>` ALIASES 실측). 그 밖의 첫 낱말은
# 사용자 별칭 · 확장이라 무엇을 실행하는지 못 잰다(원장 #1940 M03) — gh 는 별칭이 내장 명령을 가리지 못하게 한다. 새 gh 의
# 새 명령은 여기 더할 때까지 막힌다(안전한 쪽).
# gh's built-in top-level commands, their aliases and help topics; any other first word is a user alias or an extension.
_GH_BUILT_IN_COMMANDS = frozenset({
    "auth", "browse", "codespace", "cs", "gist", "issue", "org", "pr", "project", "release", "repo", "cache", "run",
    "workflow", "co", "agent-task", "agent-tasks", "agent", "agents", "alias", "api", "attestation", "at", "completion",
    "config", "copilot", "extension", "extensions", "ext", "gpg-key", "label", "licenses", "preview", "ruleset", "rs",
    "search", "secret", "ssh-key", "status", "variable", "help", "version",
    "accessibility", "actions", "environment", "exit-codes", "formatting", "mintty", "reference",
    "--version", "--help", "-h",
})
_EXTENSION_COMMANDS = frozenset({"extension", "extensions", "ext"})
# 이름 붙은 변수 · 명령 치환의 펼침 — `$X` · `${…}` · `$(…)` · 백틱
# Named-variable and command-substitution expansions.
_BASH_EXPANSION = re.compile(r"\$(?:[A-Za-z_]|\{|\()|`")
# bash 배열의 `[@]` 펼침 — 큰따옴표 안에서도 원소마다 낱말이 된다(`"${a[@]}"` · 조각 `"${a[@]:1}"`) — Grok e3eb5260 · 실측
# A bash `[@]` array expansion yields one word per element even inside double quotes.
_BASH_ARRAY_AT = re.compile(r"\$\{!?[A-Za-z_]\w*\[@\]")
# 낱말 머리의 펼침 / an expansion at the start of a word
_EXPANSION_HEAD = re.compile(r"\$(?:[A-Za-z_]|\{|\()|`")


def _braces_reopen_quotes(text: str, start: int) -> bool:
    """`${` 에서 짝이 되는 `}` 까지에 큰따옴표가 또 있는가 — 있으면 낱말 나누기(shlex)가 셸과 어긋난다. 닫히지 않거나, 명령
    치환이 들었거나, 작은따옴표가 짝이 안 맞아 그 `}` 가 짝인지 모르면 참이다.
    Is there another double quote between this `${` and its `}`? Then shlex and the shell disagree; an unclosed one, a
    command substitution inside, or a closing brace after an odd single quote counts."""
    depth, i = 0, start
    while i < len(text):
        if text[i] == "\\":
            i += 1
        elif text.startswith("${", i):
            depth += 1
            i += 1
        elif text[i] == "}":
            depth -= 1
            if not depth:
                return text.count("'", start, i) % 2 == 1
        elif text[i] in '"`' or text.startswith("$(", i):
            return True
        i += 1
    return True


def _unquoted_expansion(text: str) -> bool:
    """따옴표 밖에서 이름 붙은 변수 · 명령 치환이 펼쳐지는가 — 그 값은 낱말 여럿으로 나뉜다(`-F 파일` 이 끼어든다). 작은따옴표 ·
    큰따옴표 · 이스케이프 안은 아니다(큰따옴표 안은 낱말 하나다 — 펼침이 따옴표를 또 열면 알 수 없어 참으로 본다).
    Does a named expansion happen outside quotes, where it can split into several arguments? One that reopens quotes counts."""
    quote, i = None, 0
    while i < len(text):
        ch = text[i]
        if quote == "'":
            quote = None if ch == "'" else quote
        elif ch == "\\":
            i += 2  # 다음 글자는 글자 그대로 / the next character is literal
            continue
        elif quote is None and _BASH_EXPANSION.match(text, i):
            return True
        elif quote == '"' and text.startswith("${", i) and _braces_reopen_quotes(text, i):
            return True
        elif quote == '"' and _BASH_ARRAY_AT.match(text, i):
            return True  # 큰따옴표 안이어도 원소마다 낱말 / one word per element even when quoted
        elif ch == '"':
            quote = None if quote == '"' else '"'
        elif ch == "'" and quote is None:
            quote = "'"
        i += 1
    return False


# 값을 다음 낱말로 받는 gh 플래그 — 그 자리의 따옴표 친 `"$X"` 는 값으로 먹혀(pflag) 플래그가 되지 못한다. 글 · 본문 파일 자리는
# 이미 대입으로 풀어 재고 못 풀면 막는다. 무리마다 뜻이 갈리는 짧은 플래그(`-p` · `-m` · `-s` · `-d` · `-e` · `-w` · `-f`)는 넣지
# 않는다 — 모르는 플래그는 불 플래그로 보고 막는다. api 의 `-F` · `-f` 는 `키=@파일` 로 파일을 읽으니 넣지 않는다.
# Flags whose next word is their value; a quoted expansion there cannot turn into a flag.
_VALUE_FLAGS = frozenset({
    "--base", "-B", "--head", "-H", "--repo", "-R", "--label", "-l", "--search", "-S", "--jq", "-q", "--json",
    "--assignee", "-a", "--reviewer", "-r", "--milestone", "--project", "--limit", "-L", "--state", "--author", "-A",
    "--tag", "--target", "--discussion-category", "--notes-start-tag", "--hostname", "--method", "-X", "--header",
    "--title", "-t", "--body", "-b", "--notes", "-n", "--subject", "--body-file", "--notes-file", "--template", "-T",
    "--recover", "--input", "--desc", "--filename",
})
# 위 목록의 플래그가 값을 받지 않는 하위 명령 — `gh help reference`(2.88.1)와 대었다 / booleans in these subcommands
_BOOLEAN_HERE = {
    ("pr", "review"): {"-a", "-r"}, ("pr", "merge"): {"-r"}, ("issue", "develop"): {"-l"}, ("gist", "view"): {"-r"},
    ("cache", "delete"): {"-a"}, ("run", "list"): {"-a"}, ("workflow", "list"): {"-a"}, ("workflow", "run"): {"--json"},
    ("auth", "status"): {"-a", "-t"}, ("repo", "edit"): {"--template"}, ("repo", "autolink"): {"-n"}, ("codespace", "cp"): {"-r"},
}
# 그 하위 명령에서 다음 낱말을 값으로 먹는 나머지 플래그 — 펼침을 그 값으로 받아 주지는 않는다(전처럼 막는다)
# Other flags that consume the next word there; an expansion as their value stays refused, as before.
_MORE_VALUES = {
    ("pr", "create"): {"-m", "-p"}, ("issue", "create"): {"-m", "-p"}, ("gist", "edit"): {"--add", "--remove"},
    ("pr", "merge"): {"--author-email", "--match-head-commit"}, ("pr", "close"): {"-c", "--comment"},
    ("issue", "close"): {"-c", "--comment", "--reason", "--duplicate-of"},
    ("pr", "reopen"): {"-c", "--comment"}, ("issue", "reopen"): {"-c", "--comment"},
    ("release", "download"): {"-D", "-O", "-p"}, ("run", "download"): {"-D", "-p"}, ("repo", "create"): {"-d", "-g", "-p", "-s"},
    ("label", "create"): {"-c", "-d"}, ("label", "edit"): {"-c", "-d"},
    **{key: {"-m"} | {f"--{act}-{what}" for act in ("add", "remove") for what in ("assignee", "label", "project", "reviewer")}
       for key in (("pr", "edit"), ("issue", "edit"))},
}


def _starts_with_expansion(word: str) -> bool:
    """낱말 머리를 펼침이 정하는가 — 그러면 펼친 값이 `-F파일` 같은 플래그가 될 수 있다(`"$X"` · `"$X$Y"` · `"${X}.md"`).
    머리가 글자면(`"x$Y"`) 플래그가 되지 못한다(Cursor #1962).
    Does an expansion decide the start of the word, so the value may turn it into a flag?"""
    return bool(_EXPANSION_HEAD.match(word))


def _taken_as_values(words: list[str], flags: frozenset[str]) -> dict[int, str]:
    """앞에서부터 짝지어 읽어, 플래그의 값으로 먹힌 낱말 자리 → 그 플래그. 먹힌 낱말은 플래그 꼴이어도 값이고, `--` 뒤에는
    플래그가 없다. 묶은 짧은 플래그(`-iq`)는 값을 받는 첫 글자가 끝일 때 다음 낱말을 먹는다.
    Pair flags with their values from the left; a consumed word is a value even when it looks like a flag. A cluster takes
    the next word when its first value flag comes last."""
    taken: dict[int, str] = {}
    i = 1
    while i < len(words) and words[i] != "--":
        letters = words[i][1:] if re.fullmatch(r"-[A-Za-z]{2,}", words[i]) else ""
        takes = next((k for k, letter in enumerate(letters) if f"-{letter}" in flags), None)
        if words[i] in flags or (takes is not None and takes == len(letters) - 1):
            taken[i + 1] = words[i]
            i += 1
        i += 1
    return taken


def _expands_into_arguments(rest: str, words: list[str]) -> bool:
    """gh 호출에서 펼침이 재지 않는 인자가 되는가 — 따옴표 밖의 펼침은 어디서든, 펼침으로 시작하는 따옴표 친 낱말은 값을
    받는 플래그 뒤가 아닐 때(위치 인자 · 불 플래그 뒤), api 의 `-F` · `--field` 는 값에 펼침이 있으면(`키=@파일` 로 파일을
    읽는다 — 붙은 꼴 `-F"$X"` · `--field="$X"` 도).
    Does an expansion become unmeasured arguments: unquoted anywhere, a word starting with one outside a value flag, an api
    typed field holding one?"""
    if _unquoted_expansion(rest):
        return True
    group = words[0] if words else ""
    value_flags = set(_VALUE_FLAGS)
    if group != "api":
        value_flags.add("-F")  # 본문 파일(pr · issue · release) / a body file outside api
    if group == "gist":
        value_flags.update(("-d", "-f"))  # 설명 · 파일 이름 / description, file name
    here = tuple(words[:2])
    value_flags -= _BOOLEAN_HERE.get(here, {"-a", "-n", "-r"} if group == "browse" else set())
    taken = _taken_as_values(words, frozenset(value_flags) | _MORE_VALUES.get(here, frozenset())
                             | (_API_VALUE_FLAGS if group == "api" else frozenset()))
    for i, word in enumerate(words):
        if _starts_with_expansion(word) and taken.get(i) not in value_flags:
            return True
        if group == "api":
            flag, value = _flag_value(words, i)
            if flag in ("-F", "--field") and value and _EXPANSION_HEAD.search(value):
                return True
    return False


# 항목이 숫자나 숫자 두 개의 seq 뿐인 반복문 머리(명령 자리). 이름은 소문자로 시작한다 — `$_` · `$PWD` 는 셸이 바꾼다
# A loop head whose items are only numbers; the name starts in lower case, as the shell itself sets `$_` and `$PWD`.
_NUMERIC_LOOP = re.compile(
    r"(?:^|[;&|\n({]|(?<!\S)(?:do|then|else)(?=[ \t\n]))[ \t\n]*for[ \t]+(?P<name>[a-z]\w*)[ \t]+in"
    r"(?P<items>(?:[ \t]+(?:[0-9]+|\$\(seq [0-9]+ [0-9]+\)))+)[ \t]*[;\n]")
_SEQ = re.compile(r"\$\(seq ([0-9]+) ([0-9]+)\)")
# 이름을 적지 않고도 변수를 다시 묶을 수 있는 명령 / commands that may rebind a variable without naming it visibly
_MAY_REBIND = re.compile(r"(?<![\w.-])(?:eval|source|read|readarray|mapfile|getopts|wait|trap)(?![\w.-])|(?<![\w.-])printf[ \t]+-"
                         r"|(?<![\w.-])(?:export|declare|typeset|local|readonly|let)[ \t](?:[^;&|\n]*[ \t])?[^\s=;&|]*[\"'$`\\]"
                         r"|(?<![^\s;&|({])\.[ \t]")


_LOOP_WORD = re.compile(r"(?:^|(?<=[;\n]))[ \t\n]*(?P<do>do)(?!\w)|(?<![\w.-])done(?![\w.-])")


def _loop_body(masked: str, head_end: int) -> tuple[int, int]:
    """반복문 머리 뒤의 몸 — 짝이 되는 `done` 까지다. `do` 가 바로 오지 않으면 빈 구간(반복문이 아니다).
    The loop body after its head, up to the matching `done`; empty when `do` does not follow at once."""
    depth = 0
    for word in _LOOP_WORD.finditer(masked, head_end - 1):  # 머리 끝의 구분자부터 본다 / from the head's separator
        if depth == 0 and (word.group("do") is None or masked[head_end:word.start("do")].strip()):
            break
        depth += 1 if word.group("do") else -1
        if depth == 0:
            return head_end, word.start()
    return head_end, head_end


def _numeric_names(stripped: str) -> dict[str, list[tuple[int, int]]]:
    """값이 늘 숫자인 반복 변수 → 그 값이 묶여 있는 자리(반복문 몸)들. 몸 밖은 세지 않는다 — 서브셸 · 파이프에서 돈 반복문의
    변수는 밖에 남지 않는다. 그 이름이 숫자 반복문의 머리와 `$이름` · `${이름}` 밖에 한 번이라도 나오거나, 이름 없이 다시 묶을 수
    있는 명령이나 따옴표 밖 주석이 있으면 뺀다 — 글자로만 보니 드문 정직한 꼴은 계속 막힌다.
    Loop variables that are always numbers, with the loop bodies where they are bound; any other mention of the name, a
    command that may rebind it, or a comment drops it."""
    masked = _mask_quoted(stripped)
    if _MAY_REBIND.search(stripped) or _COMMENT.search(masked):
        return {}
    heads: dict[str, list[re.Match[str]]] = {}
    for head in _NUMERIC_LOOP.finditer(masked):
        if all(int(low) <= int(high) for low, high in _SEQ.findall(head.group("items"))):
            heads.setdefault(head.group("name"), []).append(head)
    names = {}
    for name, found in heads.items():
        bound = {head.start("name") for head in found}
        uses = re.finditer(rf"(?<![\w\\-]){name}(?!\w)", stripped)
        if all(use.start() in bound or stripped[use.start() - 1:use.start()] == "$"
               or stripped[max(use.start() - 2, 0):use.end() + 1] == f"${{{name}}}" for use in uses):
            names[name] = [_loop_body(masked, head.end()) for head in found]
    return names


def _without_output_files(rest: str) -> str:
    """출력 재지정과 그 대상을 뺀 인자 글자 — 대상은 gh 의 인자가 되지 않는다(값이 여러 낱말이면 bash 가 오류로 멈춘다). 치환이
    든 대상은 한 낱말로 읽지 못하니 남긴다.
    The argument text without output redirections; a target never becomes an argument."""
    masked = _mask_quoted(rest)
    kept, at = [], 0
    for op in _OUTPUT_REDIRECT_TARGET.finditer(masked):
        target = op.start("target")
        word = _word_at(rest, target)
        # 낱말에 붙은 숫자는 fd 가 아니다(`$n2>f` 의 2 는 변수 이름) / digits glued to a word are not a descriptor
        glued = masked[op.start()].isdigit() and not masked[max(op.start() - 1, 0):op.start()].isspace()
        if op.start() >= at and not glued and word is not None and "$(" not in word and "`" not in word:
            kept.append(rest[at:op.start()])
            at = target + len(word)
    return "".join(kept) + rest[at:]


def _api_call_takes_expansions(rest: str, start: int, numbers: dict[str, list[tuple[int, int]]]) -> bool:
    """`gh api` 호출에서 펼친 값이 인자가 될 수 있는가 — 출력 파일 이름은 빼고, 숫자뿐인 반복 변수는 읽기 호출에서만 뺀다
    (반복해서 지우고 고치는 호출은 전처럼 막는다).
    May an expansion become an argument of this `gh api` call? Output files never do; numeric loop variables are let
    through only for a read."""
    rest = _without_output_files(rest)
    fixed = rest
    for name, bodies in numbers.items():
        if _in_spans(start, bodies):
            fixed = re.sub(rf"\$(?:{name}(?!\w)|\{{{name}\}})", "0", fixed)
    words = _split(fixed)
    if words is not None and _is_read_only_gh(words, fixed):
        rest = fixed
    words = _split(rest)
    return words is None or _expands_into_arguments(rest, words)


# 남의 명령을 실행하는 내장 하위 명령 — 확장 실행 · codespace 에서 원격 명령(그 안의 gh 는 바깥 호출의 인자로 읽혀 재지 못한다)
# 무리 → 그 하위 명령. 하위 명령 앞에 선택자 플래그가 와도 gh 는 받으므로(`gh cs -c N ssh` 실측 · Cursor #1959) 호출 안
# 어디에 있든 본다. / Group → subcommand; looked up anywhere in the call, since a selector flag may come first.
# Built-in subcommands that run something else: an extension, or a remote command inside a codespace.
_RUNS_ANOTHER_COMMAND = {**{group: "exec" for group in _EXTENSION_COMMANDS}, "codespace": "ssh", "cs": "ssh"}
# 무리 자체가 다른 프로그램을 실행한다 — `gh copilot` 은 Copilot CLI(도구를 쓰는 에이전트)를 돌린다(`gh help copilot` 실측)
# Groups that run another program outright: `gh copilot` runs the Copilot CLI agent.
_RUNS_ANOTHER_PROGRAM = frozenset({"copilot"})
# gh 뒤에 인자를 덧붙이는 실행기 — 같은 단순 명령에서 gh 앞에 있으면 보이는 인자가 전부가 아니다(`xargs -a 파일 gh …`).
# `find -exec … {}` 는 덧붙일 자리 `{}` 가 보이는 인자라 «못 읽는 본문 파일» 로 이미 막힌다.
# Runners that append arguments after gh; `find -exec … {}` is already unread through its `{}` placeholder.
_ARGUMENT_APPENDER = re.compile(  # 경로 · 따옴표 · `.exe` · 대소문자 변형도(Cursor #1956) / path, quotes, .exe, any case
    r"(?:^|(?<=[\s;&|(]))[\"']?(?:[^\s;&|()<>'\"`]*[/\\])?(?:xargs|parallel)(?:\.exe)?[\"']?(?=\s)", re.I)


def _appended_gh_call(stripped: str, segments: list[tuple[int, int, str, list[str] | None]]) -> bool:
    """알아본 gh 호출 앞(같은 단순 명령)에 인자를 덧붙이는 실행기가 있는가 / Does a runner append arguments to a gh call?"""
    masked = _mask_quoted(stripped)
    for start, _end, _rest, _words in segments:
        breaks = list(_SIMPLE_COMMAND_BREAK.finditer(masked, 0, start))
        command_start = breaks[-1].end() if breaks else 0
        # 이름은 원문에서 찾는다 — 따옴표로 감싼 이름(`"xargs"`)은 가린 글자에서 보이지 않는다(경계는 가린 글자로 찾았다)
        # look for the name in the raw text: a quoted name is invisible in the masked text
        if _ARGUMENT_APPENDER.search(stripped, command_start, start):
            return True
    return False


def _unrecognised_gh_call(stripped: str, segments: list[tuple[int, int, str, list[str] | None]],
                          text_spans: list[tuple[int, int]]) -> bool:
    """알아본 gh 호출 밖이고 따옴표 «글자» 자리 밖에 호출처럼 보이는 gh 가 있는가 — 있으면 그 호출이 무엇을 게시하는지
    못 잰다. gh 호출 안의 제목 · 본문(`--title "GH"`)과 글자 명령의 따옴표 인자는 호출 자리가 아니다.
    Is there a call-like gh outside every recognised call and every quoted text span?"""
    starts = [m.start() for m in _GH_START_ANY_CASE.finditer(stripped)]
    starts += [m.start() for m in _GH_BARE_WORD.finditer(stripped)]
    return any(not _inside_a_call(at, segments) and not _in_spans(at, text_spans) for at in starts)


# 프로그램 글을 받아 돌리는 명령 — 이름은 셸이 읽는 낱말(따옴표 · 경로를 걷은 것)로 가린다 / commands that take program text
_PROGRAM_NAME = r"(?:(?P<sed>g?sed)|(?P<perl>perl[\d.]*)|(?P<awk>[gmn]?awk)|ruby[\d.]*)(?:\.exe)?"
_PROGRAM_LETTERS = re.compile(r"sed|perl|ruby|awk", re.I)  # 싼 사전 거르기 / a cheap first filter
_PROGRAM_WORD = re.compile(rf"(?<![\w.-]){_PROGRAM_NAME}(?![\w-])", re.I)
_PROGRAM_BASE = re.compile(rf"(?:.*[/\\])?{_PROGRAM_NAME}", re.I | re.S)
# 표시 글자에 붙은 gh 호출 — `_GH_BARE_WORD` 는 경로나 낱말의 한 마디로 보고 뺀다 / a gh call glued to a mark, skipped as a path part there
_GH_GLUED_TO_A_MARK = re.compile(r"(?<=[_.=/\\-])gh(?:\.exe)?[\"']?[\s\\]", re.I)
_GH_LETTERS = re.compile(r"gh", re.I)
_ENCODED_LETTER = re.compile(r"\\(?:[xu][0-9a-f]|[0-7]{2})", re.I)  # `$'…'` 안의 부호 글자 — 풀어야 이름이 보인다 / hides a name
# 이름 바로 뒤가 구분자인 꼴 — 인자는 입력이 준다. 경로 낱말은 아니다 / a name ended by a delimiter, its arguments coming from the input
_GH_ENDED_BY_A_MARK = re.compile(r"(?<=[_.=/\\-])gh(?:\.exe)?(?![\w.-])", re.I)
_PROGRAM_PUNCTUATION = re.compile(r"[\s;{}()|`]")
# 주석 — 낱말 머리의 `#` 부터 줄 끝(역따옴표 안이면 그 끝)까지 / a comment, from a word-initial `#`
_COMMENT = re.compile(r"(?:\A|(?<=[\s;&|()<>`]))#[^\n]*")
_COMMENT_IN_BACKTICKS = re.compile(r"(?<=[\s;&|()<>`])#[^\n`]*")
# 글을 찾고 바꾸기만 하는 것이 분명한 식 — 허락 목록이다(부르는 낱말을 세면 빠뜨린다) / allowlists of programs that only match or edit
_AWK_ONLY_PRINTS = re.compile(r"\s*(?:!?/(?:\\.|[^/\\])*/\s*(?:(?:&&|\|\|)\s*)?)*(?:\{[\w\s$,;]*\}\s*)?", re.S)
_PERL_PATTERN = r"/(?:\\.|\$(?=[/)|])|[^/\\@`$])*/"
_PERL_ONLY_EDITS = re.compile(
    rf"(?:\s*(?:(?:s{_PERL_PATTERN}(?:\\.|\$[\d&]|[^/\\@`$])*/[msixpodualngcr]*|print|next|last)\s*)?"
    rf"(?:(?:if|unless)\s+!?m?{_PERL_PATTERN}[msixpodualngc]*\s*)?(?:;|\Z))+", re.S)
_MAX_PROGRAM_DEPTH = 6
# 경로로 부른 gh — 따옴표로 묶어 다른 명령에 넘기면 `_GH_BARE_WORD` 도 `_GH_START_ANY_CASE` 도 호출로 보지 않는다
# a path-qualified gh: handed over in quotes, neither pattern above takes it for a call
_GH_BY_PATH = re.compile(r"[/\\]gh(?:\.exe)?(?:[\\\"']*\s|\\[tn])", re.I)  # `$'…'` 의 탭 · 줄바꿈도 / or an escaped tab
_GH_BY_PATH_AFTER_A_QUOTE = re.compile(r"[\"'`]\s*" + _GH_WORD + r"\s", re.I)
_GH_BASE = re.compile(r"(?:.*[/\\])?gh(?:\.exe)?", re.I | re.S)
_MATCHING_HEADS = frozenset({"grep", "egrep", "fgrep", "rg"})  # 찾을 글을 받는다 — 돌리지 않는다 / take a pattern, never run it
_GLUED_OPTION = re.compile(r"-\w(?=[^=\s])|-{0,2}[A-Za-z_][\w-]*=")  # 글에 바로 붙은 옵션 · 대입(`-O"sed …"` · `PAGER="sed …"`)
_CASE_EDGE = re.compile(r"(?P<open>\bcase\s[^;\n]{1,200}?\sin)(?=\s)|\besac(?=[\s;)&|]|$)")
_SINGLE_QUOTED = re.compile(r"'[^']*'")
_SED_VALUE = "\0"  # 식에 든 셸 변수 — 줄 번호 자리에서만 읽는다 / a shell value, readable only as a line number
_SED_ANY_VALUE = re.compile(rf"[$`{_SED_VALUE}]")  # 글 자리에서는 무엇으로 펼쳐지든 못 읽는다 / unreadable in text, whatever it is
_SED_LINE_ADDRESS = re.compile(r"\d+(?:~\d+)?|\$|[+~]?\0|[+~]\d+")
_SED_IGNORE_CASE = re.compile(r"[IM]*")
_SED_BRACKET = re.compile(r"\[\^?\]?(?:\[[:.=][^\]]*\]|[^\]\n])*\]")
_SED_TEXT = re.compile(r"(?:\\.|[^\\\n])*", re.S)
_SED_ONE_WORD = re.compile(r"[ \t]*[^ \t;}\n#]*")
_SED_SHELL_VALUE = re.compile(r"\$(?:[A-Za-z_]\w*|\{[^{}]*\}|\((?:[^()]|\([^()]*\))*\))")


def _line_end(text: str, at: int) -> int:
    end = text.find("\n", at)
    return len(text) if end < 0 else end


def _sed_part_end(script: str, at: int, mark: str, *, pattern: bool) -> int | None:
    """`mark` 로 끝나는 부분의 다음 자리 — 찾는 식(pattern)의 대괄호 안 구분자는 글자다(GNU sed 실측). 안 끝나면 None.
    The place after the part ending in `mark`; inside a pattern's brackets the delimiter is plain text."""
    last_bracket = script.rfind("]") if pattern else -1
    while at < len(script):
        if script[at] == "\\":
            at += 2
        elif script[at] == mark:
            return at + 1
        else:
            bracket = _SED_BRACKET.match(script, at) if script[at] == "[" and at < last_bracket else None
            at = bracket.end() if bracket else at + 1
    return None


def _sed_after_address(script: str, at: int) -> int | None:
    """주소(줄 번호 · `$` · `/식/` · 둘의 범위 · `!`)를 지난 자리 — 못 읽으면 None / the place after the address, or None."""
    for turn in range(2):
        line = _SED_LINE_ADDRESS.match(script, at)
        if line:
            at = line.end()
        elif script[at:at + 1] in ("/", "\\"):
            mark_at = at + (script[at] == "\\")
            end = _sed_part_end(script, mark_at + 1, script[mark_at:mark_at + 1], pattern=True)
            if end is None:
                return None
            at = _SED_IGNORE_CASE.match(script, end).end()
        else:
            break
        while script[at:at + 1] in (" ", "\t"):
            at += 1
        if turn or script[at:at + 1] != ",":
            break
        at += 1
        while script[at:at + 1] in (" ", "\t"):
            at += 1
    while script[at:at + 1] in (" ", "\t", "!"):
        at += 1
    return at


def _sed_runs_a_command(script: str) -> bool | None:
    """`sed` 식이 셸 명령을 돌리는가(`e` 명령 · `s` 의 `e` 플래그) — 명령을 차례로 읽고, 못 읽는 글이 나오면 None.
    Does a `sed` script run a shell command? Reads the commands one by one; None when something cannot be read."""
    at: int | None = 0
    unread = False
    while at is not None:
        while script[at:at + 1] in (" ", "\t", "\n", ";"):
            at += 1
        if at >= len(script):
            return None if unread else False
        at = _sed_after_address(script, at)
        if at is None or at >= len(script):
            return None
        name, at = script[at], at + 1
        if name == "e":
            return True
        if name in "sy":
            mark = script[at:at + 1]
            if mark in ("", "\n", "\\"):
                return None
            at = _sed_part_end(script, at + 1, mark, pattern=name == "s")
            at = None if at is None else _sed_part_end(script, at, mark, pattern=False)
            while name == "s" and at is not None and script[at:at + 1] and script[at] in "gpimIMew0123456789 \t":
                if script[at] == "e":
                    return True
                at = _line_end(script, at) if script[at] == "w" else at + 1
            if at is not None and script[at:at + 1] not in ("", ";", "}", "\n", "#"):
                return None  # 플래그 자리의 셸 변수 · 없는 플래그 / a shell value or an unknown flag
        elif name in "aicrRwW#:btTqQlLv":
            start = at
            if name in "aic":  # 넣을 글 — 역슬래시로 다음 줄까지 이어진다 / inserted text continues after a backslash
                at = _SED_TEXT.match(script, at).end()
            elif name in "rRwW#":  # 파일 이름 · 주석은 그 줄에서 끝난다 / a file name or a comment ends with its line
                at = _line_end(script, at)
            else:  # 이름표 · 수 하나 — 공백에서도 끝나고 다음 명령이 이어진다 / one word; a blank ends it too
                at = _SED_ONE_WORD.match(script, at).end()
            # 값이 줄바꿈이면 그 뒤가 명령이다. 글자 그대로여도 다음 명령은 도니 끝까지 읽는다
            # a newline in it turns the rest into commands, and those that follow run either way: read on
            unread = unread or bool(_SED_ANY_VALUE.search(script, start, at))
        elif name not in "{}=dDgGhHnNpPxzF":
            return None
    return None


def _without_redirections(words: list[str]) -> list[str]:
    """재지정과 그 대상을 뺀 낱말 — 띄워 쓴 대상은 다음 낱말이다 / the words without redirections; a spaced target is the next word."""
    kept = []
    rest = iter(words)
    for word in rest:
        redirect = _REDIRECT_WORD.fullmatch(word)
        if redirect is None:
            kept.append(word)
        elif not redirect.group("target"):
            next(rest, "")
    return kept


def _sed_parts(words: list[str]) -> tuple[str, bool]:
    """`sed` 인자에서 식만 이은 글과 식을 파일에서도 읽는가 — `-e` 가 있으면 그 값들, 없으면 첫 낱말(나머지는 파일 이름이다).
    The script among sed's arguments — every `-e` value, or else the first plain word — and whether a file holds more of it."""
    scripts, plain, from_file = [], [], False
    rest = iter(_without_redirections(words))
    for word in rest:
        name, has_value, value = word.partition("=")
        if word == "--":
            plain.extend(rest)
        elif word.startswith("--"):  # 긴 옵션은 줄여 쓸 수 있다 / long options may be abbreviated
            option = next((o for o in ("--expression", "--file", "--line-length") if o.startswith(name)), "")
            value = value if has_value or not option else next(rest, "")
            from_file = from_file or option == "--file"
            scripts.extend([value] if option == "--expression" else [])
        elif word.startswith("-") and len(word) > 1:
            cluster = re.match(r"-[^efil]*(?P<option>[efil]?)(?P<value>.*)", word, re.S)
            option, value = cluster.group("option"), cluster.group("value")
            value = value if value or option in ("", "i") else next(rest, "")
            from_file = from_file or option == "f"
            scripts.extend([value] if option == "e" else [])
        else:
            plain.append(word)
    script = "\n".join(scripts) if scripts or from_file else "".join(plain[:1])
    return script, from_file


def _sed_reads_as(script: str) -> bool | None:
    """`_sed_runs_a_command` 의 답 — 못 읽으면 셸 변수를 줄 번호로 보고 한 번 더 읽는다 / shell values read once more as line numbers."""
    runs = _sed_runs_a_command(script)
    return _sed_runs_a_command(_SED_SHELL_VALUE.sub(_SED_VALUE, script)) if runs is None else runs


def _sed_may_run_gh(words: list[str]) -> bool:
    """이 `sed` 가 셸을 부르는가 — 못 읽은 식은 gh 글자가 있을 때만 그렇다고 본다.
    Does this `sed` run a shell? A script that cannot be read counts only when gh letters are in it."""
    script, _from_file = _sed_parts(words)
    runs = _sed_reads_as(script)
    if runs is None:
        in_a_program_word = any(_GH_LETTERS.search(word) and _PROGRAM_PUNCTUATION.search(word) for word in words)
        return in_a_program_word or bool(_GH_LETTERS.search(script))
    return runs


def _perl_only_edits(words: list[str]) -> bool:
    programs = [words[i + 1] if i + 1 < len(words) else "" for i, word in enumerate(words) if re.fullmatch(r"-[pnialws]*e", word)]
    options = [word for word in words if word.startswith("-")]
    return (bool(programs) and all(re.fullmatch(r"-[pnialws]*e?|-i\.\w+", word) for word in options)
            and all("(?{" not in text and "(??{" not in text and _PERL_ONLY_EDITS.fullmatch(text) for text in programs))


def _awk_only_prints(words: list[str]) -> bool:
    while words and words[0][:2] in ("-F", "-v"):
        words = words[1 if words[0][2:] else 2:]
    return bool(words) and bool(_AWK_ONLY_PRINTS.fullmatch(words[0]))


def _program_may_run_gh(name: re.Match[str], words: list[str]) -> bool:
    """이 프로그램이 gh 를 돌릴 수 있는가 — 글을 찾고 바꾸기만 하는 것이 분명하면 아니다.
    May this program run gh? Not when it certainly only matches or edits text."""
    if name.group("sed"):
        return _sed_may_run_gh(words)
    if not _GH_GLUED_TO_A_MARK.search(" ".join(words)) and not any(
            _GH_ENDED_BY_A_MARK.search(word) and _PROGRAM_PUNCTUATION.search(word) for word in words):
        return False
    if name.group("perl"):
        return not _perl_only_edits(words)
    return not (name.group("awk") and _awk_only_prints(words))


def _pad_parentheses(text: str) -> str:
    """따옴표 밖의 괄호 · 역따옴표를 낱말로 떼어 낸다(`$(sed … )`) / Make unquoted parentheses and backticks words of their own."""
    return "".join(f" {ch} " if shown in "()`" else ch for ch, shown in zip(text, _mask_quoted(text)))


def _lift_substitutions(text: str, plain_hash: bool) -> tuple[str, list[tuple[str, str]]]:
    """가장 바깥 치환(`$( … )` · `<( … )` · 역따옴표)의 본문을 떼어 내고 `_` 를 남긴다 — 치환 안의 따옴표는 바깥 따옴표와 따로
    짝을 이뤄서, 통째로 낱말로 나누면 어긋난다. 안 닫히면 끝까지가 본문이다. 주석은 빼고 `$'…'` 는 풀어 보통 따옴표로 적는다.
    Lift the outermost substitution bodies out: quotes inside one pair up on their own, so splitting the whole text misreads them.
    Comments are dropped and `$'…'` is decoded into ordinary quotes. `plain_hash` 면 앞에 `${` 가 있는 줄의 `#` 을 글자로 읽는다
    / reads a `#` after `${` on its line as plain text."""
    kept: list[str] = []
    bodies: list[list[str]] = []  # 첫 글은 여는 표시, 큰따옴표 안의 역따옴표면 `"` 도 / the opening mark first
    open_marks: list[str] = []  # 열린 `"` · `(` · 역따옴표 / the quotes and parentheses still open
    nested = at = 0  # 열린 괄호 · 역따옴표 수 / how many substitutions are open
    cases = {m.end(): 1 if m.group("open") else -1 for m in _CASE_EDGE.finditer(text)}
    open_cases = 0  # 열린 case 의 `꼴)` 은 치환을 닫지 않는다 / a pattern's `)` in an open case closes nothing
    while at < len(text):
        open_cases = max(0, open_cases + cases.get(at, 0))
        ch, top, size = text[at], open_marks[-1] if open_marks else "", 1
        target = bodies[-1] if nested else kept
        if ch == "\\":
            if top == '"' and not nested and text[at + 1:at + 2] in ("$", "`"):
                at += 1  # 큰따옴표가 푸는 이스케이프 — shlex 는 풀지 않는다 / an escape the double quotes undo but shlex keeps
            size = 2 if text[at] == "\\" else 1
        elif text.startswith("$'", at) and top != '"' and (ansi := _ANSI_C_QUOTE.match(text, at)):
            target.append(shlex.quote(_ansi_c_value(ansi.group(1))))
            at = ansi.end()
            continue
        elif text.startswith('$"', at) and top != '"':
            at += 1  # 번역할 글 — 따옴표는 그대로 읽는다 / a translated string; its quotes read as usual
            continue
        elif ch == "#" and top != '"' and (note := (_COMMENT_IN_BACKTICKS if "`" in open_marks else _COMMENT).match(text, at)) and not (
                plain_hash and text.rfind("${", 0, at) > text.rfind("\n", 0, at)):  # `${x:- #}` 의 `#` 는 글자다 / plain text there
            at = note.end()
            continue
        elif ch == "'" and top != '"':
            quoted = _SINGLE_QUOTED.match(text, at)
            size = len(quoted.group()) if quoted else 1
        elif ch == '"' and top == '"':
            open_marks.pop()
        elif ch == '"':
            open_marks.append('"')
        elif (ch == "`" and "`" in open_marks) or (ch == ")" and top == "(" and not open_cases):
            closed = ""
            while closed != ("`" if ch == "`" else "("):
                closed = open_marks.pop()
                nested -= closed != '"'
            target = bodies[-1] if nested else kept
        elif ch == "`" or text.startswith("$(", at) or (top != '"' and text.startswith(("<(", ">("), at)) or (ch == "(" and nested and top != '"'):
            size = 2 if ch in "$<>" else 1
            open_marks.append("`" if ch == "`" else "(")
            nested += 1
            if nested == 1:
                kept.append(text[at:at + size] + "_")
                bodies.append([text[at:at + size] + (top if ch == "`" else "")])
                at += size
                continue
        target.append(text[at:at + size])
        at += size
    # 역따옴표는 안에서 이스케이프한 역따옴표 · `$` · 역빗금(큰따옴표 안이면 `"` 도)을 푼 뒤 돌린다
    # backticks undo these escapes before running the body, and `\"` too when inside double quotes
    undone = {"`": r"\\([`$\\])", '`"': r"\\([`$\\\"])"}
    lifted = [(mark, "".join(body)) for mark, *body in bodies]
    return "".join(kept), [(mark[0], re.sub(undone[mark], r"\1", body) if mark in undone else body) for mark, body in lifted]


def _gh_in_program_text(text: str) -> bool:
    """셸을 부를 수 있는 프로그램 글이 gh 를 돌릴 수 있는가 — 글을 찾고 바꾸기만 하는 것이 분명한 식은 아니다.
    May program text that can run a shell run gh? Programs that clearly only match or edit are not counted."""
    if not _GH_LETTERS.search(_spelled(text)) and not _ENCODED_LETTER.search(text):
        return False
    # `${…}` 뒤의 `#` 이 주석인지 글자인지는 가리지 않고 두 읽기를 다 본다 / both readings of a `#` after `${` are tried
    return any(_program_text_runs_gh(text, 0, plain_hash) for plain_hash in ((True, False) if "${" in text and "#" in text else (False,)))


def _may_hold_a_program(text: str) -> bool:
    """자세히 읽을 것이 있는가 — 프로그램 이름 · 부호로 적은 글자 · 경로로 부른 gh / Is there anything worth a closer read?"""
    return bool(_PROGRAM_LETTERS.search(_spelled(text)) or _ENCODED_LETTER.search(text) or _GH_BY_PATH.search(text))


def _program_text_runs_gh(text: str, depth: int, plain_hash: bool) -> bool:
    """`_gh_in_program_text` 의 본체 — 치환 · 다른 셸에 넘긴 글은 안쪽을 다시 읽는다 / the body; nested text is read again."""
    if not _may_hold_a_program(text):
        return False
    for at, to in _quoted_text_spans(text):  # 글자만 다루는 명령의 따옴표 인자는 프로그램이 아니다 / quoted text is not a program
        text = text[:at] + "_" * (to - at) + text[to:]
    text, bodies = _lift_substitutions(text, plain_hash) if depth <= _MAX_PROGRAM_DEPTH else (text, [])
    # 역따옴표 안의 gh 는 호출 구간으로 떼지 못한다(`$(…)` 안의 것은 뗀다) / a call in backticks is not measured as one; `$(…)` is
    if any((mark == "`" and _GH_START_ANY_CASE.match(body.lstrip())) or _program_text_runs_gh(body, depth + 1, plain_hash)
           for mark, body in bodies):
        return True
    masked, start = _mask_quoted(text), 0
    for stop in [m.span() for m in _SIMPLE_COMMAND_BREAK.finditer(masked)] + [(len(text), len(text))]:
        part, start = text[start:stop[0]], stop[1]
        if not _may_hold_a_program(part):
            continue
        words = _split(_pad_parentheses(part))
        if words is None or depth > _MAX_PROGRAM_DEPTH:  # 낱말로 못 나눈다 — 못 잰 것이다 / cannot be split, so not measured
            if (_GH_LETTERS.search(part) and _PROGRAM_WORD.search(_spelled(part))) or _GH_BY_PATH_AFTER_A_QUOTE.search(part):
                return True
            continue
        in_a_shell = read_elsewhere = False  # 프로그램 · gh · 찾는 명령의 인자 — 글이 호출인지는 그쪽이 안다 / arguments their own rule judges
        for i, word in enumerate(words):
            name = _PROGRAM_BASE.fullmatch(word)
            if name and _program_may_run_gh(name, words[i + 1:]):
                return True
            before = _REDIRECT_WORD.fullmatch(words[i - 1]) if i else None
            if _command_name(word) in _SHELLS:
                in_a_shell, read_elsewhere = True, False  # 그 뒤의 글은 이 셸이 돌린다 / this shell runs the text that follows
            elif in_a_shell:
                pass
            elif before is None or before.group("target"):  # 재지정의 대상은 명령이 아니다 / a redirection target is no command
                read_elsewhere = read_elsewhere or bool(name or _GH_BASE.fullmatch(word) or word in _MATCHING_HEADS)
            # 다른 셸에 넘기는 글 · 큰따옴표 안의 명령 치환 / text for another shell, or a substitution inside double quotes
            glued = _GLUED_OPTION.match(word)
            if re.search(r"\s", word) and any(
                    (not read_elsewhere and _GH_START_ANY_CASE.match(inner.lstrip())) or _program_text_runs_gh(inner, depth + 1, plain_hash)
                    for inner in (word, word[glued.end():] if glued else "")):
                return True
    return False


def _may_call_gh(command: str) -> bool:
    """gh 를 부를 수 있는 명령인가 — 낱말로 선 gh 나, gh 를 돌릴 수 있는 프로그램 글이 있다. 따옴표로 닫은 heredoc 본문은 셸이
    실행할 때만 본다(파일에 쓰는 글은 프로그램이 아니다).
    May this command call gh: a gh word of its own, or program text that may run it? A quoted heredoc body counts only when a
    shell executes it."""
    if _mentions_gh(command):
        return True
    if _gh_in_program_text(_join_continuations(_HEREDOC.sub(lambda m: _HEREDOC_MARK + m.group("tail"), command))):
        return True
    return any(_gh_in_program_text(heredoc.group("body") or "")
               and (not heredoc.group("quote") or _heredoc_runs_as_script(_before_heredoc(command, heredoc), heredoc.group("tail")))
               for heredoc in _HEREDOC.finditer(command))


def _before_heredoc(command: str, heredoc: re.Match[str]) -> str:
    """이 heredoc 앞의 명령 글자 — 앞선 heredoc 본문은 표지로 바꾼다 / the command text before it, earlier bodies marked."""
    return _join_continuations(_HEREDOC.sub(lambda m: _HEREDOC_MARK + m.group("tail"), command[:heredoc.start()]))


def _inside_a_call(pos: int, segments: list[tuple[int, int, str, list[str] | None]]) -> bool:
    """`pos` 가 알아본 gh 호출(호출 낱말 · 그 인자) 안인가 / Is `pos` inside a recognised gh call?"""
    return any(start <= pos < end for start, end, _rest, _words in segments)


def _every_gh_word_is_a_call(stripped: str, segments: list[tuple[int, int, str, list[str] | None]]) -> bool:
    """명령 글자의 gh 낱말이 모두 알아본 gh 호출 안에 있는가 — 밖에 있으면 알아보지 못한 꼴로 gh 를 부를 수 있다.
    Is every gh word inside a recognised gh call? One outside may be a gh call in an unrecognised form."""
    return all(_inside_a_call(word.start(), segments) for word in _ANY_GH_WORD.finditer(stripped))


def _record(assigned: dict[str, str | None], match: re.Match[str], *, keeps: bool) -> None:
    """대입 낱말 하나를 기록한다 — 셸 변수에 글자 그대로 남는 대입만 값을 쓰고(그때까지의 대입으로 푼다), 나머지는 None.
    Record one assignment word: a value only when it stays literal in the shell variable, else None."""
    value = _word_value(match.group("value"), assigned) if keeps and not match.group("append") else None
    assigned[match.group("name")] = value[0] if value else None


def _count_value(value: str, measured: str) -> dict[str, int]:
    """게시될 값의 꼴 — 값이 이미 잰 명령 글자(`measured`)에 **한 낱말로** 그대로 있으면(앞이 공백 · 따옴표 · `=`, 뒤가
    공백 · 따옴표) 홈 경로만 더 센다 — 나머지 꼴은 거기서 쟀다. 아니면 모든 꼴로 다시 잰다: 따옴표 · 이스케이프를 벗기거나
    변수를 풀면 조각이 이어져 명령 글자에는 없던 꼴이 생기고(`ghp_AB\\CD…` · `ghp_AB'CD'…` · `"ghp_AB""CD…"`), 붙여 쓴
    짧은 플래그(`-b<값>`)는 앞 글자 때문에 꼴의 경계가 사라진다 — bash 는 이은 값을 게시한다(원장 #1940 M03 P1-15 실측).
    예전에는 «변수를 풀었는가» 만 보아 이런 값을 글자 그대로로 여겨 홈 경로만 셌다.
    A value standing verbatim as one word in the measured command text adds home paths only; any other value is
    re-counted for every kind (joined pieces, or a short flag glued to it, hide the shape from the command text)."""
    seen = not value or re.search(r"(?<![^\s\"'=])" + re.escape(value) + r"(?![^\s\"'])", measured)
    return count_kinds(value, only=("local-home-path",)) if seen else count_kinds(value)


def _join_continuations(text: str) -> str:
    """bash 처럼 작은따옴표 밖의 `\\`+줄바꿈(줄 이음)을 지운다 — 쪼갠 대입 값 · 경로 · 키는 이어진 값으로 쓰인다.
    이스케이프한 백슬래시(`\\\\`) 뒤의 줄바꿈은 진짜 줄바꿈이다. heredoc 본문은 이 함수에 오기 전에 걷는다.
    Remove backslash-newline outside single quotes, as bash does; heredoc bodies are stripped before this.

    큰따옴표 안인지는 쓴 글자를 한 번씩만 따라 센다 — 작은따옴표마다 앞글자를 다시 훑던 셈은 따옴표가 빽빽한 긴 명령에서
    제곱 시간이라 30초 훅 제한을 넘겼다(적대 패스 wf_9c34dba1-90b). / Quote state is tracked incrementally (was quadratic)."""
    out: list[str] = []
    state = _QuoteState()
    i, single = 0, False
    while i < len(text):
        ch = text[i]
        if single:
            single = ch != "'"
        elif ch == "\\" and i + 1 < len(text):
            if text[i + 1] != "\n":
                # 이스케이프 두 글자 그대로 — 상태는 안 바뀐다(백슬래시가 다음 글자를 먹는다) / an escape pair; state unchanged
                out.append(text[i:i + 2])
            i += 2
            continue
        elif ch == "'" and state.quote != '"':
            single = True
        out.append(ch)
        state.feed(ch)
        i += 1
    return "".join(out)


class _QuoteState:
    """쓴 글자를 따라 따옴표 상태를 센다 — 작은따옴표 · 이스케이프를 따른다. / Quote state over the text written so far."""

    __slots__ = ("quote", "escaped")

    def __init__(self) -> None:
        self.quote: str | None = None
        self.escaped = False

    def feed(self, chars: str) -> None:
        for ch in chars:
            if self.escaped:
                self.escaped = False
            elif ch == "\\" and self.quote != "'":
                self.escaped = True
            elif self.quote:
                self.quote = None if ch == self.quote else self.quote
            elif ch in "'\"":
                self.quote = ch


@functools.lru_cache(maxsize=1024)  # 앞 글자를 heredoc 마다 다시 훑는다 / every heredoc rescans what precedes it
def _mask_quoted(text: str) -> str:
    """따옴표 안 글자(따옴표 · 이스케이프 포함)를 같은 길이의 `_` 로 가린다 — 연산자는 따옴표 밖에서만 찾는다(위치는 원문과 같다).
    Mask quoted and escaped characters with `_`, keeping positions, so operators are found outside quotes only.
    """
    out: list[str] = []
    quote: str | None = None
    escaped = ansi = False  # ansi: `$'…'` 안 — `\\'` 는 닫지 않는다 / inside `$'…'`, where an escaped quote does not close it
    for ch in text:
        if escaped:
            escaped = False
        elif ch == "\\" and (quote != "'" or ansi):
            escaped = True
        elif quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote, ansi = ch, ch == "'" and out[-1:] == ["$"]
        else:
            out.append(ch)
            continue
        out.append("_")
    return "".join(out)


def _word_value(word: str, assigned: dict[str, str | None]) -> tuple[str, bool] | None:
    """셸 낱말 하나의 값과 «변수를 풀었는가» — 작은따옴표 조각은 글자 그대로, 나머지는 셸 변수를 바꾼 글자 대입으로만 푼다.
    `$'…'`(펼쳐 봐야 안다) · 머리의 `~`(홈 경로로 펼쳐진다) · 치환 · 못 푼 변수 · 조각으로 다 덮이지 않는 낱말은 None.
    The value of one shell word and whether it was expanded; single-quoted pieces are literal.
    """
    if word.startswith("~"):
        return None
    out, pos, expanded = [], 0, False
    for piece in _WORD_PIECE.finditer(word):
        if piece.start() != pos or piece.group("ansi") is not None:
            return None
        pos = piece.end()
        if piece.group("single") is not None:
            out.append(piece.group("single"))
        elif piece.group("escaped") is not None:
            out.append(piece.group("escaped"))
        else:
            text = piece.group("double") if piece.group("double") is not None else piece.group("bare")
            value = None if ("$(" in text or "`" in text) else _expand_text(text, assigned)
            if value is None:
                return None
            expanded = expanded or value != text
            out.append(value)
    return ("".join(out), expanded) if pos == len(word) else None


def _read(path: Path | None) -> str | None:
    try:
        if path is None or path.stat().st_size > _MAX_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _word_at(text: str, pos: int) -> str | None:
    """`pos` 에서 시작하는 셸 낱말 — 낱말 뒤가 공백 · 연산자 · 끝이 아니면(`$(…)` · `$((…))` 로 이어지면) 그 조각은 낱말이
    아니라 None. / The shell word at `pos`; None when it runs on into something this scanner does not read."""
    match = _SHELL_WORD.match(text, pos)
    if match is None:
        return None
    end = match.end()
    return match.group(0) if end == len(text) or text[end] in " \t\n;&|<>" else None


def _is_stdin_fd(fd: str | None) -> bool:
    """재지정의 fd 가 stdin(0)인가 — 숫자로 본다(`00<` · `000<` 도 stdin 이다 · 원장 #1963 «정할 것» 6).
    `{이름}` 은 새 fd 를 여는 변수라 stdin 이 아니다. / Is the redirection's fd stdin? `00` counts as 0."""
    return fd is None or (fd.isdigit() and int(fd) == 0)


def _measure_stdin(rest: str, before: str, assigned: dict[str, str | None], path_assigned: dict[str, str | None],
                   base: Path | None,
                   counts: dict[str, int], unread: list[str], rewritten_note: str | None = None,
                   shell: str = "bash") -> None:
    """stdin 본문(`-`)을 잰다 — 출처가 정확히 하나일 때만: fd 0 의 heredoc(본문은 따로 잰다) · here-string 낱말 · `<` 파일,
    또는 출처가 없고 파이프 앞 단계가 `cat <<EOF |` 일 때. 출처가 여럿(덮어쓰기) · `<&` 복제 · 못 읽은 heredoc · 모르는 출처는
    못 잰 것이다. 연산자는 따옴표를 가린 글자에서 찾는다(`--title '<<<x'` 는 연산자가 아니다).
    Measure a stdin body only from exactly one known source; several, `<&`, unparsed heredocs or unknown sources are unread.
    """
    masked = _mask_quoted(rest)
    if _UNPARSED_HEREDOC.search(masked):
        unread.append("(heredoc 끝 표시를 읽지 못했다)")
        return
    sources: list[tuple[str, str | None]] = [("heredoc", None)] * masked.count(_HEREDOC_MARK)
    for op in _HERE_STRING_OP.finditer(masked):
        if _is_stdin_fd(op.group("fd")):
            sources.append(("here-string", _word_at(rest, op.end())))
    for op in _STDIN_REDIRECT_OP.finditer(masked):
        if _is_stdin_fd(op.group("fd")):
            sources.append(("dup" if op.group("op") == "&" else "file", _word_at(rest, op.end())))
    if not sources:
        if _CAT_HEREDOC_STAGE.search(before) is None:
            unread.append("(stdin 본문 — 어디서 오는지 모른다)")
        return
    if len(sources) > 1:
        unread.append("(stdin 출처가 여럿이다 — 어느 것이 본문인지 모른다)")
        return
    kind, word = sources[0]
    if kind == "heredoc":
        return  # 본문은 judge_command 머리에서 잰다 / measured at the top of judge_command
    if kind == "here-string":
        value = _word_value(word, assigned) if word else None
        if value is None:
            unread.append("(here-string 본문을 못 잰다)")
        else:
            _add(counts, _count_value(value[0], rest))
        return
    if kind == "dup" or not word or not _SIMPLE_WORD.fullmatch(word):
        unread.append("(stdin 이 다른 fd 에서 오거나 파일 이름을 못 풀었다)")
        return
    if rewritten_note:
        unread.append(rewritten_note)  # `<` 파일도 같은 명령이 다시 썼을 수 있다 / the `<` file may have been rewritten too
        return
    raw = _unquote(word)
    text = _read(_resolve(raw, path_assigned, base, shell))
    if text is None:
        unread.append(raw)
        return
    _add(counts, count_kinds(text))


# PowerShell 도구의 gh — 이 검사는 PowerShell 을 재지 않는다(원장 #1963 결정 5) / gh from the PowerShell tool is refused
_POWERSHELL_GH = "(PowerShell 도구의 gh — 이 검사는 PowerShell 을 재지 않는다 · gh 는 Bash 도구로 부른다)"
# gh 에 그대로 넘어가는 변수 — 받아 주는 플래그의 정본을 사유에 싣는다 / names the list of flags that may take one
_ARGUMENT_EXPANSION = (
    "(gh 호출 안에서 변수 · 명령 치환이 인자로 펼쳐진다 — 무엇이 게시되는지 못 잰다 · 큰따옴표로 감싼 변수는 `scripts/scan_publish.py` 의 "
    "`_VALUE_FLAGS` 에 있는 플래그(`--body-file` · `--label` 등)의 값으로만 쓴다. `--add-label` 처럼 목록 밖이면 값을 글자로 적는다)")
# 읽기로 보이는 api 의 펼침 — 정직한 읽기(반복문 경로 변수)가 가장 자주 걸리는 꼴이라 통과하는 꼴을 사유에 싣는다(원장 #1963
# N01 P2-1). / The most common honest read that is blocked; the reason carries the form that passes.
_API_EXPANSION = ("(gh api 호출 안에서 변수 · 명령 치환이 인자로 펼쳐진다 — 쓰기로 바뀔 수 있어 못 잰다 · 값을 글자로 적거나, "
                  "경로 안의 변수는 글자로 시작하는 경로 낱말을 큰따옴표로 감싼다: \"repos/o/r/issues/$N\" — 변수로 시작하는 "
                  "낱말은 감싸도 막힌다)")


def _judge_script(text: str, prefix: str, cwd: str | None, counts: dict[str, int], unread: list[str],
                  depth: int) -> None:
    """셸이 실행하는 heredoc 본문을 명령으로 다시 판정해 더한다 — 기준 폴더는 heredoc 앞의 cd 를 따른다(모르면 상대 경로를
    못 잰다). 다시 판정하는 깊이가 상한에 닿으면 못 잰 것이다.
    Judge an executed heredoc body as a command (base follows the outer cd); too deep → unread."""
    if depth + 1 >= _MAX_SCRIPT_DEPTH:
        unread.append(_SCRIPT_TOO_DEEP)
        return
    base = _base_after(prefix, cwd, _assignments(prefix, forget=False), "bash")
    inner_counts, inner_unread = judge_command(text, _UNKNOWN_CWD if base is None else str(base), "bash",
                                               _depth=depth + 1)
    _add(counts, inner_counts)
    unread.extend(inner_unread)


def judge_command(command: str, cwd: str | None, shell: str, *, _depth: int = 0) -> tuple[dict[str, int], list[str]]:
    """gh 명령 → (꼴별 개수, 못 잰 것들). 명령 글자 · heredoc · 인라인 본문 · 본문 파일을 잰다.

    heredoc 본문은 걷어 따로 모든 꼴로 재고, 남은 명령 글자는 bash 처럼 줄 이음(`\\`+줄바꿈)을 이은 뒤 잰다 — 명령 글자에서는
    홈 경로 꼴만 빼고 잰다(거기 든 경로는 본문 파일 · cd 같은 로컬 인자다). 홈 경로는 게시될 글(heredoc 본문 · 인라인 본문 ·
    본문 파일)에서만 센다. 인라인 본문의 변수는 대입뿐인 단순 명령의 글자 값으로 풀어 잰다 — 그 값은 명령 글자에 있으니
    홈 경로만 더 센다. 못 풀면 못 잰 것이다.
    A gh command → (per-kind counts, what could not be measured).
    """
    unread: list[str] = []
    counts: dict[str, int] = {}
    if not _may_call_gh(command):
        return counts, unread  # gh 낱말이 없으면 gh 로 게시되는 글도 없다(원장 #1940 M03 P2-13) / no gh word, no gh publish
    if shell == "powershell":
        # PowerShell 은 재지 않는다 — 문법을 흉내 낼 때마다 적대 패스가 새 꼴을 찾았다(원장 #1963 결정 5). gh 는 Bash 로 부른다.
        # PowerShell is not modelled: any gh word there is refused outright.
        unread.append(_POWERSHELL_GH)
        return counts, unread
    if _split_gh_name(command):
        # 따옴표 · 이스케이프로 쪼갠 이름(`g""h`) — 셸은 gh 를 돌리는데 호출로 알아보지 못한다(원장 #1963 N01)
        # a name split by quoting runs gh but is not recognised as a call
        unread.append("(따옴표 · 이스케이프로 쪼갠 gh 이름 — 알아보지 못한 꼴로 부른 gh · gh 를 바로 부른다)")
        return counts, unread
    stripped = _join_continuations(_HEREDOC.sub(
        lambda m: (_HEREDOC_MARK if _is_stdin_fd(m.group("fd")) else _OTHER_FD_HEREDOC_MARK) + m.group("tail"), command))
    # 따옴표 «글자» 자리 — 글자만 다루는 명령의 따옴표 인자 속 gh 낱말 · 본문 파일 플래그는 호출이 아니다(원장 #1940 M03)
    # quoted text spans: gh words and body-file flags inside them are not calls
    text_spans = _quoted_text_spans(stripped)
    segments = _gh_segments(stripped, text_spans)
    if _unrecognised_gh_call(stripped, segments, text_spans) or _gh_in_program_text(stripped):
        unread.append("(알아보지 못한 꼴로 부른 gh — 대소문자를 바꾸거나 따옴표 안 글로 넘겨 본문을 못 잰다 · gh 를 바로 부른다)")
    # 읽기 전용 지름길보다 먼저 — 보이는 인자로는 읽기여도 다른 길(`… | xargs gh api …`)로 온 본문 파일 플래그가 게시로 바꾼다
    # before the read-only shortcut: a file flag arriving another way turns a visible read into a publish
    if any(not _inside_a_call(flag.start(), segments) and not _in_spans(flag.start(), text_spans)
           for flag in _BODY_FILE_FLAG.finditer(stripped)):
        unread.append("(알아보지 못한 자리의 본문 파일 플래그 — 그 파일이 게시될 수 있다 · gh 를 바로 부른다)")
    numbers = _numeric_names(stripped)
    if any(words and words[0] == "api" and _api_call_takes_expansions(rest, start, numbers)
           for start, _end, rest, words in segments):
        # 보이는 인자로는 읽기여도 펼친 값이 `-X POST -F body=@파일` 이 될 수 있다 — 읽기 지름길보다 먼저(Cursor #1962)
        # a read-looking api call whose expansion may turn it into a publishing one
        unread.append(_API_EXPANSION)
    if any(_forwards_parameters(rest, shell) for _start, _end, rest, _words in segments):
        # 함수 · 스크립트 · `set --` · 파이프라인이 넘긴 인자를 gh 호출 안에서 펼친다 — 보이지 않는 인자 · 글이다(읽기 지름길보다
        # 먼저 · Cursor #1957). 큰따옴표 안 `$5` 도 bash 가 펼친다 — 작은따옴표 · 이스케이프 안만 글자다.
        # forwarded arguments expanded inside the call are not visible; only single quotes and escapes keep them literal
        unread.append("(gh 호출 안에서 넘겨받은 인자(위치 매개변수 · `$_`)를 펼친다 — 무엇이 게시되는지 못 잰다 · "
                      "글자로 쓰려면 작은따옴표로 감싼다)")
    if _appended_gh_call(stripped, segments):
        unread.append("(gh 앞의 xargs · parallel · -exec 가 인자를 덧붙인다 — 무엇이 게시되는지 못 잰다 · gh 를 바로 부른다)")
    if any(_unsplittable(rest) for _start, _end, rest, _words in segments):
        # 읽기 지름길보다 먼저 — 숨은 `-F` 가 읽기로 보이는 api 를 쓰기로 바꾼다(원장 #1963 «정할 것» 6)
        # before the read-only shortcut: a hidden `-F` turns a read-looking api call into a write
        unread.append("(gh 인자에 낱말 나누기가 모르는 꼴 — `$'…'` · `$\"…\"` · 중괄호 확장이 숨은 플래그 · 파일이 될 수 있다 · "
                      "글자로 적는다)")
    # 셸이 실행하는 heredoc 의 본문은 명령이다 — 그 안의 gh 가 읽는 본문 파일 · 치환까지 다시 판정한다(원장 #1963 «정할 것» 17).
    # 읽기 지름길보다 먼저 가른다 — 바깥의 읽기만 하는 gh 가 안쪽 게시를 덮지 않게(Cursor #1984)
    # A heredoc a shell executes is a script; decided before the read-only shortcut so an outer read cannot hide it.
    heredocs = []
    for heredoc in _HEREDOC.finditer(command):
        body = heredoc.group("body") or ""
        prefix = _before_heredoc(command, heredoc)
        script = (_is_stdin_fd(heredoc.group("fd")) and _may_call_gh(body)
                  and _heredoc_runs_as_script(prefix, heredoc.group("tail")))
        heredocs.append((heredoc, body, prefix, script))
        if _is_stdin_fd(heredoc.group("fd")) and _mentions_gh(body) and _heredoc_runs_in_sed(prefix, heredoc.group("tail")):
            unread.append("(알아보지 못한 꼴로 부른 gh — `sed` 가 heredoc 본문을 명령으로 돌릴 수 있다 · gh 를 바로 부른다)")
    if _GH_INDIRECT.search(stripped):
        unread.append("(gh 를 변수 · 명령 치환으로 부른다 — 어떤 인자가 게시되는지 못 잰다 · gh 를 바로 부른다)")
    elif (segments and all(words is not None and (_is_read_only_gh(words, rest) or _prints_help(words, stripped, start))
                           for start, _end, rest, words in segments)
          and _every_gh_word_is_a_call(stripped, segments) and not any(script for *_rest, script in heredocs)):
        # 읽기만 하는 gh 뿐이고 다른 꼴로 부른 gh · 셸이 실행하는 gh 가 없다 — 게시가 아니다(P2-12)
        # Only read-only gh calls, no gh word outside them and no executed script: nothing is published.
        return counts, unread
    local_texts = _local_texts(command, heredocs)
    for heredoc, body, prefix, script in heredocs:
        if heredoc.group("quote"):
            # 글자 그대로 게시된다 — 로컬 파일에만 쓰는 글이면 홈 경로는 세지 않는다 / published verbatim, unless only saved
            _add(counts, count_kinds(body, skip=("local-home-path",) if heredoc.start() in local_texts else ()))
            if script:
                _judge_script(body, prefix, cwd, counts, unread, _depth)
            continue
        # 따옴표 없는 끝 표시 — bash 가 `\`+줄바꿈을 지운 뒤 펼친다. 그 앞의 글자 대입으로만 풀고, 못 풀면 못 잰 것이다.
        # Unquoted delimiter: bash joins line continuations, then expands; resolve only from earlier literal assignments.
        body = re.sub(r"\\([\\\n])", lambda m: "" if m.group(1) == "\n" else "\\\\", body)
        earlier = _assignments(prefix)
        # 넘겨받은 인자(`$1` · `$@` · `$_`)는 대입으로 풀 수 없다 — 글자로 두면 펼친 값을 놓친다(Cursor #1957)
        # forwarded arguments cannot be resolved from assignments
        value = (None if ("$(" in body or "`" in body or _forwards_parameters(body, "heredoc"))
                 else _expand_text(body, earlier))
        if value is None:
            unread.append("(따옴표 없는 heredoc 본문이 펼쳐진다 — 펼친 값을 못 잰다)")
            continue
        _add(counts, count_kinds(value))
        if script:
            _judge_script(value, prefix, cwd, counts, unread, _depth)
    _add(counts, count_kinds(stripped, skip=("local-home-path",)))
    for seg_start, _seg_end, rest, words in segments:
        if words is None:
            unread.append("(gh 명령을 낱말로 나누지 못했다)")
            continue
        if _prints_help(words, stripped, seg_start):
            continue  # 도움말만 찍는다 — 게시되는 글이 없다 / only prints help
        if words and not _PLAIN_SUBCOMMAND.fullmatch(words[0]):
            # 하위 명령 자리가 평범한 낱말이 아니다 — 실제 인자는 다른 꼴로 넘어간다 / the subcommand slot is not a plain word
            unread.append("(gh 의 하위 명령 자리가 평범한 낱말이 아니다 — 인자를 못 잰다 · gh 를 바로 부른다)")
            continue
        if words and words[0] not in _GH_BUILT_IN_COMMANDS:
            # 사용자 별칭 · 확장 — 저장된 글이 무엇을 게시하는지 이 명령에 보이지 않는다
            # a user alias or an extension: what it publishes is not in this command
            unread.append("(gh 의 첫 낱말이 내장 명령이 아니다 — 별칭 · 확장은 무엇을 게시하는지 못 잰다 · 내장 명령으로 부른다)")
            continue
        if words and (words[0] in _RUNS_ANOTHER_PROGRAM or _RUNS_ANOTHER_COMMAND.get(words[0]) in words[1:]):
            unread.append("(gh 가 확장 · 원격 명령을 실행한다 — 무엇을 게시하는지 못 잰다)")
            continue
        if words and not _is_read_only_gh(words) and _quoted_redirection_lookalike(rest, words):
            # 따옴표 안 `>` 를 재지정으로 건너뛰면 뒤 인자를 놓친다 — 뒤의 측정은 그대로 돌린다(원장 #1963 «정할 것» 6)
            # a quoted `>` skipped as a redirection hides the next argument; later measurement still runs
            unread.append("(따옴표 · 이스케이프 안의 재지정 꼴 글자 — 이 검사가 재지정으로 읽어 뒤 인자를 놓칠 수 있다 · 그 글자를 "
                          "빼거나 본문 파일에 적는다)")
        if words and not _is_read_only_gh(words) and _redirection_in_a_value_slot(rest):
            # 재지정이 빠진 argv 는 플래그와 값의 짝이 다르다 — 뒤의 측정은 그대로 돌린다(원장 #1963 «정할 것» 6)
            # the argv without the redirection pairs flags differently; later measurement still runs
            unread.append("(값 자리에 끼거나 낱말에 붙은 재지정 — 재지정이 빠진 argv 는 플래그와 값의 짝이 달라 못 잰다 · "
                          "재지정은 명령 끝에 띄어 둔다)")
        if words and not _is_read_only_gh(words) and _ambiguous_end_of_options(words):
            # 값으로 먹힌 `--` 뒤의 플래그를 위치 인자로 버리지 않는다 — 뒤의 측정은 그대로 돌린다(원장 #1963 N01)
            # a `--` that may be a value does not end the options; later measurement still runs
            unread.append("(플래그 바로 뒤의 `--` — 그 플래그의 값인지 옵션 끝인지 몰라 뒤 인자를 못 잰다 · `--` 를 빼거나 "
                          "값을 `=` 로 붙인다)")
        if words and words[0] != "api" and not _is_read_only_gh(words) and _expands_into_arguments(rest, words):
            # 이름 붙은 변수 · 명령 치환이 인자로 펼쳐진다 — 펼친 값이 플래그 · 파일이 될 수 있다(원장 #1940 M03). 뒤의 측정은
            # 그대로 돌린다(다른 사유도 함께 알린다). / expansions become arguments; later measurement still runs
            unread.append(_ARGUMENT_EXPANSION)
        before = stripped[:seg_start]
        assigned = _assignments(before)  # 게시될 글 — 사이 명령에서 잊는다 / published text: forgets on commands
        path_assigned = _assignments(before, forget=False)  # 경로 — 마지막 글자 대입 / paths: last literal value
        base = _base_after(before, cwd, path_assigned, shell)
        paths, texts = _targets(words)
        if (paths or texts) and not _runs_gh_directly(before):
            # 게시하는 gh 를 다른 명령(`xargs` · `find -exec` · 목록 밖 감싸기)이 돌린다 — 인자가 바뀌어 실행될 수 있다
            # Another command runs a publishing gh call; its arguments may be rewritten.
            unread.append("(gh 를 다른 명령이 인자로 받아 돌린다 — 인자가 바뀌어 실행될 수 있다)")
            continue
        # 같은 명령에서 gh 앞의 명령이 본문 파일을 다시 쓰거나 경로 변수를 다시 묶을 수 있다 — 검사가 읽은 것은 옛 내용이다(P1-12 · 13)
        # A command before gh may have rewritten the body file or rebound its path variable.
        # 가린 글자가 아니라 원문으로 본다 — `cut -d ','` 의 허락 꼴은 따옴표까지 본다 / judged on the unmasked text
        argued = _GH_START.match(stripped, seg_start).end()
        rewriter = _rewriting_command(before) or _substitution_rewriter(stripped[argued:argued + len(rest)])
        rewritten_note = (f"(같은 명령에서 gh 앞의 `{rewriter}` 가 본문 파일을 바꿀 수 있다 — 본문 파일을 만드는 명령과 게시를 "
                          "나눠 부른다)") if rewriter else None
        for text in texts:
            if text is None:
                unread.append("(값이 빠진 플래그 — 다른 명령이 덧붙인 값이 게시될 수 있다)")
                continue
            if "$(" in text or "`" in text:
                unread.append("(인라인 본문이 명령 치환이다)")
                continue
            if text.startswith("~"):
                # 낱말 머리의 `~` 는 홈 경로로 펼쳐진다 — 따옴표가 걷힌 뒤라 `"~/x"` 도 같이 막는다(드문 오탐).
                # A leading `~` expands to the home path; quotes are already gone, so `"~/x"` is denied too.
                unread.append("(인라인 본문이 ~ 로 시작한다 — 홈 경로로 펼쳐질 수 있다)")
                continue
            expanded = _expand_text(text, assigned)
            if expanded is None:
                unread.append("(인라인 본문의 변수를 같은 명령 안의 대입으로 풀지 못했다)")
                continue
            _add(counts, _count_value(expanded, rest))
        if "-" in paths:
            _measure_stdin(rest, before, assigned, path_assigned, base, counts, unread, rewritten_note, shell)
        for raw in paths:
            if raw is None:
                unread.append("(값이 빠진 본문 파일 플래그 — 다른 명령이 덧붙인 파일이 게시될 수 있다)")
                continue
            if raw == "-":
                continue  # stdin — 위에서 한 번 잰다 / measured once above
            if rewritten_note:
                unread.append(rewritten_note)
                continue
            text = _read(_resolve(raw, path_assigned, base, shell))
            if text is None:
                unread.append(raw)
                continue
            _add(counts, count_kinds(text))
    return counts, unread


def _deny(reason: str) -> int:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}, ensure_ascii=True))
    return 0


# 거부 기록 — credential 훅과 같은 파일 · 같은 꼴(시각 · 종류 · 사유 범주 · 하네스 표지 · 명령 sha256 · 길이, 값 없음). 회고의 훅 정밀도 계기가
# 막는 훅 둘을 다 보게 한다(원장 #1940 M03 P2-14). 못 써도 판정은 그대로다 — 기록은 계기이지 관문이 아니다.
# Value-free denial record shared with the credential hook; a write failure never changes the verdict.
_DENIAL_LOG_ENV = "SCAMANAGER_HOOK_LOG"
# 하네스 표지 — credential 훅과 같은 규칙: 하네스의 session_id · tool_use_id 가 식별자 꼴이면 `session` · `tool_use`, 둘 다
# 없으면 `synthetic`(훅을 직접 부른 탐침 · 시험). 식별자 꼴이 아닌 값은 적지 않는다(원장 #1963 «정할 것» 16). 두 구현이 같은
# 결과를 내는지는 시험이 같은 말뭉치로 대조한다.
# Harness origin, same rule as the credential hook; a test checks both against one corpus.
_HARNESS_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _harness_origin(payload: object) -> dict:
    ids = {}
    if isinstance(payload, dict):
        for key, field in (("session_id", "session"), ("tool_use_id", "tool_use")):
            value = payload.get(key)
            if isinstance(value, str) and _HARNESS_ID.fullmatch(value):
                ids[field] = value
    return ids or {"synthetic": True}


# «못 읽은 본문» 의 갈래 — 사유 글자의 머리 → 고정 어휘(원장 #1963 N06 P1-18 · 사용자 결정 12-04: 판정은 그대로, 기록에만).
# 회고가 «못 재면 막는다» 의 오탐을 갈래마다 센다. 어휘만 적고 명령 글자 · 경로는 싣지 않는다. 괄호로 시작하지 않는 항목은
# 못 읽은 본문 파일의 경로다(`path`). 새 사유를 더하면 여기에도 한 줄 — 시험이 모든 사유 글자를 대 본다.
# Branch of an unread reason: a fixed vocabulary keyed by the reason's head, never the command text.
_UNREAD_BRANCHES = (
    ("(인라인 본문의 변수를", "inline-variable"),
    ("(인라인 본문이 명령 치환", "inline-substitution"),
    ("(인라인 본문이 ~", "inline-tilde"),
    ("(같은 명령에서 gh 앞의", "rewritten-file"),
    ("(gh api 호출 안에서", "api-expansion"),
    ("(gh 호출 안에서 변수", "argument-expansion"),
    ("(gh 호출 안에서 넘겨받은 인자", "forwarded-arguments"),
    ("(값 자리에 끼거나", "redirection-in-a-value"),
    ("(따옴표 · 이스케이프 안의 재지정", "quoted-redirection-lookalike"),
    ("(플래그 바로 뒤의 `--`", "ambiguous-double-dash"),
    ("(gh 명령을 낱말로", "unsplittable"),
    ("(gh 의 하위 명령 자리", "unplain-subcommand"),
    ("(gh 의 첫 낱말이 내장", "alias-or-extension"),
    ("(gh 가 확장 · 원격", "extension-runs"),
    ("(gh 를 다른 명령이", "gh-as-an-argument"),
    ("(gh 를 변수 · 명령 치환으로", "gh-by-expansion"),
    ("(gh 앞의 xargs", "appended-arguments"),
    ("(gh 인자에 낱말 나누기가", "unknown-word-splitting"),
    ("(알아보지 못한 꼴로 부른 gh", "unrecognised-gh"),
    ("(알아보지 못한 자리의 본문 파일", "unplaced-body-file"),
    ("(따옴표 · 이스케이프로 쪼갠 gh", "split-gh-name"),
    ("(PowerShell 도구의 gh", "powershell"),
    ("(값이 빠진 플래그", "missing-value"),
    ("(값이 빠진 본문 파일 플래그", "missing-body-file-value"),
    ("(따옴표 없는 heredoc", "unquoted-heredoc"),
    ("(셸이 실행하는 heredoc", "script-too-deep"),
    ("(heredoc 끝 표시", "heredoc-end"),
    ("(stdin 본문", "stdin-unknown"),
    ("(stdin 출처가 여럿", "stdin-several"),
    ("(stdin 이 다른 fd", "stdin-fd"),
    ("(here-string", "here-string"),
)


def _unread_branch(note: str) -> str:
    """못 읽은 사유 하나의 갈래 / the branch of one unread reason."""
    if not note.startswith("("):
        return "path"
    return next((branch for head, branch in _UNREAD_BRANCHES if note.startswith(head)), "other")


def _record_denial(subject: str, category: str, payload: object = None, unread: list[str] | None = None) -> None:
    path = os.environ.get(_DENIAL_LOG_ENV) or os.path.join(os.path.expanduser("~"), ".scamanager", "hook-denials.jsonl")
    branches = {"branches": sorted({_unread_branch(note) for note in unread})} if unread else {}
    line = json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kind": "publish", "reason": category,
                       **_harness_origin(payload),
                       "sha256": hashlib.sha256(subject.encode("utf-8", "replace")).hexdigest(), "len": len(subject),
                       **branches},
                      ensure_ascii=True)
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        return


def _hook() -> int:
    # 하네스는 UTF-8 로 보낸다 — 로캘(cp949)로 읽으면 한글 바로 뒤의 ASCII 한 글자가 두 바이트 글자에 먹혀 한글에 붙은 토큰 ·
    # DB 주소를 놓친다(원장 #1940 M06 P2-31 · 실측). / The harness sends UTF-8; a locale read swallowed the char after Hangul.
    raw = getattr(sys.stdin, "buffer", sys.stdin).read()
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    payload = None
    try:
        payload = json.loads(raw)
        tool = payload.get("tool_name") or ""
        command = (payload.get("tool_input") or {}).get("command") or ""
        cwd = payload.get("cwd")
        if not isinstance(command, str):
            raise TypeError("command")
    except (ValueError, TypeError, AttributeError, RecursionError):
        _record_denial(raw, "판정 불가", payload)
        return _deny("[게시 전 검사] 판정 불가 — 훅 입력을 읽지 못했다. 명령을 다시 시도하세요(scripts/scan_publish.py).")
    if tool == "Monitor" and not _may_call_gh(command):
        # 이 훅은 거름(`if`) 없이 모든 명령에 뜬다 — gh 낱말이 없으면 게시가 아니다(원장 #1940 «정할 것» 7 · 경로 · 치환으로
        # 부른 gh 도 낱말은 있다 — Cursor 보안 검토 #1945). / With no gh word anywhere nothing is published.
        return 0
    counts, unread = judge_command(command, cwd, "powershell" if tool == "PowerShell" else "bash")
    if not counts and not unread:
        return 0
    lines = ["[게시 전 검사] 공개 쓰기를 막았다 — 리포는 공개이고 올린 글은 편집 이력에 남는다."]
    if counts:
        lines.append(f"비밀값 · 개인정보 꼴: {_summary(counts)} (값은 열지 않는다)")
        lines.append("→ 본문에서 그 부분을 지우거나 가린 뒤 다시 올린다. 확인: py -3 scripts/scan_publish.py <본문 파일>")
    if unread:
        lines.append(f"못 읽은 본문 {len(unread)}개 — 경로 · 인라인 글의 변수를 못 풀었거나(명령 치환 · 같은 명령 안에서 대입하지 "
                     "않은 변수) 파일을 못 읽었다. 경로 · 글을 그대로 적거나 본문 파일로 다시 시도한다(못 재면 막는다).")
        lines.extend(note for note in dict.fromkeys(unread) if "나눠 부른다" in note)
        lines.extend(note for note in (_POWERSHELL_GH, _API_EXPANSION, _ARGUMENT_EXPANSION, _SCRIPT_TOO_DEEP)
                     if note in unread)  # 무엇을 하면 풀리는지 / how through
    _record_denial(command, "비밀값 · 개인정보 꼴" if counts else "못 읽은 본문", payload, None if counts else unread)
    return _deny("\n".join(lines))


def _make_stdout_safe() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        return  # 캡처된 stream — reconfigure 미지원 / captured stream


def main(argv: list[str] | None = None) -> int:
    _make_stdout_safe()
    args = sys.argv[1:] if argv is None else argv
    if args == ["--hook"]:
        return _hook()
    if not args:
        print("사용법: py -3 scripts/scan_publish.py <파일>...  (훅: --hook)")
        return 2
    found = False
    for name in args:
        try:
            counts = count_kinds(Path(name).read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            print(f"{name}: 못 읽었다 ({type(exc).__name__}) — 못 재면 실패로 본다")
            found = True
            continue
        print(f"{name}: {_summary(counts) or '꼴 0'}")
        found = found or bool(counts)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
