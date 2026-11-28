#!/usr/bin/env python3
"""커밋에 내 홈 경로(계정 이름)가 들어가는지 — staged 추가 줄만 본다 (원장 #1940 M03 P2-17).

Block a commit whose added lines carry the committer's own home path (and so the account name).

공개 리포에 커밋된 회고 보고서가 사용자 계정 이름이 든 Windows 홈 경로를 실었다. 게시 전 검사(`scripts/scan_publish.py`
의 local-home-path)는 공개 쓰기에서 홈 경로를 막는데 커밋 쪽에는 재는 곳이 없었다. 이름을 리포에 적지 않으려고 «지금
커밋하는 사람의» 홈 이름을 실행할 때 읽는다(홈 폴더 이름 · USERNAME · USER) — 시험의 자리 이름(`C:\\Users\\me`)은
걸리지 않는다. 막을 때 이름은 다시 찍지 않는다.

사용법 / Usage (pre-commit `check-home-path-name`):
    python scripts/check_home_path_name.py
"""
from __future__ import annotations

import io
import os
import re
import subprocess
import sys
from pathlib import Path

# 공용 CI 러너의 홈은 개인 정보가 아니다 / shared CI runner homes are not personal
_CI_NAMES = frozenset({"runner", "runneradmin"})
_HUNK = re.compile(r"@@ -\d+(?:,\d+)? \+(\d+)")


def own_names(environ=None, home: Path | None = None) -> list[str]:
    """지금 커밋하는 사람의 이름들 — 홈 폴더 이름 · USERNAME · USER(두 글자 이상 · CI 러너 제외).
    The committer's names: home folder name, USERNAME and USER (two characters or more, CI runners excluded)."""
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else home
    names = set()
    for candidate in (home.name, environ.get("USERNAME", ""), environ.get("USER", "")):
        candidate = candidate.strip()
        if len(candidate) >= 2 and candidate.lower() not in _CI_NAMES:
            names.add(candidate)
    return sorted(names)


def home_path_pattern(names: list[str]) -> re.Pattern:
    """`C:\\Users\\이름` · `C:/Users/이름` · `/c/Users/이름` · `/home/이름` · URL 인코딩(`%5C` · `%2F`) — 대소문자 무시 ·
    이스케이프된 역빗금 포함. 이름 뒤는 경로 끝이어야 한다(`이름2` 는 다른 사람).
    Home paths of these names, URL-encoded too; the name must end the path segment."""
    names_re = "|".join(re.escape(name) for name in names)
    name = rf"(?i:{names_re})(?![A-Za-z0-9_.-])"
    # 드라이브 문자 뒤의 `Users` 만 대소문자를 무시한다 — 드라이브 없는 `/users/` 는 웹 경로다(`/api/users/me` · GitHub 의
    # `/users/<계정>` — Cursor #1952). Git Bash · WSL · macOS 의 홈은 대문자 `Users`, Linux 는 `home`.
    # Case-insensitive `Users` only after a drive letter; without one, `/users/` is a web route (Cursor #1952).
    drive = rf"\b[A-Za-z]:(?:[\\/]|%5[cC]|%2[fF])+(?i:users)(?:[\\/]|%5[cC]|%2[fF])+{name}"
    posix = rf"(?:/|%2[fF])+(?:Users|home)(?:/|%2[fF])+{name}"
    return re.compile(rf"{drive}|{posix}")


def _header_path(text: str) -> str | None:
    """`+++ ` 뒤의 경로 — 지운 파일(/dev/null)은 None, 따옴표 · `b/` 접두사는 벗긴다(표시용).
    The path after `+++ `: None for /dev/null; quotes and the b/ prefix are stripped for display."""
    if text == "/dev/null":
        return None
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = text[1:-1]
    return text[2:] if text.startswith("b/") else text


def offending_lines(diff_text: str, pattern: re.Pattern) -> list[tuple[str, int]]:
    """`git diff --cached -U0` 의 추가 줄 중 꼴이 든 것의 (파일, 새 줄 번호) — 지우는 줄은 보지 않는다. `+++ ` 는 파일 머리
    구간(`diff --git` 뒤 첫 `@@` 전)에서만 머리로 읽는다 — 내용 줄 `++ …` 이 `+++ …` 로 보여도 머리가 아니다.
    (file, new line number) of every added line that carries the pattern; `+++ ` is a header only inside the header."""
    hits, path, line_no, in_header = [], None, 0, False
    for raw in diff_text.splitlines():
        if raw.startswith("diff --git "):
            in_header, path = True, None
        elif in_header and raw.startswith("+++ "):
            path = _header_path(raw[4:])
        elif raw.startswith("@@"):
            in_header = False
            match = _HUNK.match(raw)
            line_no = int(match.group(1)) if match else 0
        elif not in_header and raw.startswith("+") and path is not None:
            if pattern.search(raw[1:]):
                hits.append((path, line_no))
            line_no += 1
    return hits


def _make_stdout_safe() -> None:
    """Windows(cp949) 콘솔에서 한국어 출력이 죽지 않게 — 이미 UTF-8 이면 두다 / keep Korean output alive on cp949."""
    encoding = str(getattr(sys.stdout, "encoding", "") or "")
    if encoding.lower() not in ("utf-8", "utf8"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")


def main() -> int:
    """staged 추가 줄에 내 홈 경로가 있으면 1 / 1 when an added line carries the committer's home path."""
    _make_stdout_safe()
    names = own_names()
    if not names:
        print("ℹ️ 홈 이름을 읽지 못했다(CI 러너 · 빈 값) — 잴 이름이 없어 재지 않았다")
        return 0
    # 접두사 · 경로 인용을 고정한다 — diff.noprefix · diff.mnemonicPrefix · core.quotePath 설정이 머리 꼴을 바꾼다(Grok 2ef1a41e)
    # pin prefixes and path quoting: user config would change the header shape
    diff = subprocess.run(["git", "-c", "core.quotePath=false", "diff", "--cached", "-U0", "--no-color",
                           "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/"], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", check=False)
    if diff.returncode != 0:
        print(f"🔴 staged diff 를 읽지 못했다(exit {diff.returncode}) — 재지 못해 막는다")
        return 1
    hits = offending_lines(diff.stdout, home_path_pattern(names))
    if not hits:
        print("✅ staged 추가 줄에 내 홈 경로 없음")
        return 0
    print("🔴 커밋에 내 홈 경로(계정 이름)가 들어간다 — 공개 리포다. `~` · `<홈>` · `%USERPROFILE%` 로 바꾼다:")
    for path, line in hits:
        print(f"   {path}:{line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
