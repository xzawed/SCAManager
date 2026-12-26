"""세션 시작 — 지금 도는 훅 · 설정이 main 의 것인가 (원장 #1917 M01 P1-1 ~ P1-3).

리포 훅은 `${CLAUDE_PROJECT_DIR}`(주 체크아웃)의 파일로 돈다. 주 체크아웃이 기능 브랜치에 머물거나 origin/main 보다
뒤처지면 머지된 훅 · 설정 변경이 이 세션에 적용되지 않는다 — 11-15 ~ 11-21 실제로 10 PR 이 4~6일 꺼져 있었고 아무도
몰랐다. 이 스크립트는 그 상태를 한 줄씩 알린다.

- 네트워크를 쓰지 않는다 — 마지막 fetch 의 `origin/main` 과 비교한다(세션 시작을 늦추지 않는다).
- 늘 exit 0 이다 — 세션 시작 훅이 막히면 세션 자체가 막힌다. 저장소가 아니거나 origin/main 이 없으면 조용하고,
  git 을 못 부르거나 실패하면 «못 쟀다» 한 줄을 찍는다.
- 비교 범위는 훅 표면(`.claude/` · `scripts/` · `CLAUDE.md`)뿐이다 — 앱 코드 차이는 훅과 무관하다.

Session start: say so when the hooks running from the main checkout are not main's (branch or stale surface).
Offline, always exit 0, silent outside a git repository.
"""
from __future__ import annotations

import os
import subprocess  # nosec B404 — 고정 인자의 git 만 부른다 / fixed-argument git only
import sys
from pathlib import Path

# 훅 표면 — 주 체크아웃에서 읽혀 세션 동작을 정하는 것: 훅 · 설정 · 스킬 · 워크플로(.claude) · 훅이 부르는 스크립트(scripts) ·
# 세션 시작 때 읽히는 CLAUDE.md. 앱 코드(src)는 훅이 import 하지 않는다(11-24 실측 — 등록된 훅 스크립트 11개).
# The hook surface: what the main checkout feeds into a session — .claude, the scripts hooks call, and CLAUDE.md.
SURFACE = (".claude", "scripts", "CLAUDE.md")
_BASE_REF = "origin/main"
_HOOK_SURFACE = (".claude/", "scripts/")
# 세션에 먹히는 파일 — 파일마다 잰 것만 말한다(아래 _SESSION_NOTES)
# Files a session consumes; per file, say only what was measured.
_SESSION_LOADED = (".claude/settings.json", "CLAUDE.md")
_PULL = "`git switch main && git pull --ff-only`"
# settings.json 의 훅 · permissions 는 당기면 다음 호출부터 돌았다(관측 3회).
# 그 밖의 키와 CLAUDE.md 가 지금 세션을 이끄는지는 재지 않았다(원장 #1963 N05 P2-53 · N06 P2-59 · P2-60 · Grok e0459854 WEAKENED).
# Hooks and permissions applied on the next call after the pull; the rest is unmeasured.
_SESSION_NOTES = {
    ".claude/settings.json": (
        f"설정(.claude/settings.json)이 바뀌었다 — 주 체크아웃을 {_PULL} 로 당긴다. 훅 matcher · permissions.deny 는 당긴 뒤 "
        "다음 호출부터 돌았다(관측 3회 — 실행되지 않는 미끼 한 번으로 확인한다). 그 밖의 키(permissions.allow · model · env · "
        "plugins 등)는 재지 않았다 — 그 키가 바뀌었으면 세션을 다시 시작한다"
    ),
    "CLAUDE.md": (
        f"CLAUDE.md 가 바뀌었다 — 주 체크아웃을 {_PULL} 로 당긴다. 하네스가 디스크 변경을 알린 관측은 있지만 새 규칙이 "
        "지금 세션을 이끄는지는 재지 않았다 — 확실히 하려면 세션을 다시 시작한다"
    ),
}


def after_merge_notes(files: list[str], pull: str = _PULL) -> list[str]:
    """당길 때 할 일 — 머지 관문(`merge_approved.py`)과 세션 시작 점검이 같이 쓰는 한 판정.

    훅 표면을 바꾼 변경은 주 체크아웃을 당겨야 적용된다. 세션에 먹히는 파일은 파일마다 잰 것만 말한다.
    11-15 ~ 11-21 주 체크아웃이 기능 브랜치에 있어 머지된 훅 · 설정 10 PR 이 4~6일 꺼져 있었다(원장 #1917 P1-2 · P1-3).
    What to do on pull, shared by the merge gate and the session-start check; per session file, only what was measured.

    `pull` 은 당기는 명령 — 주 체크아웃 경로를 아는 쪽이 넣는다 / the pull command, from a caller that knows the path.
    """
    notes = [_SESSION_NOTES[f].replace(_PULL, pull) for f in _SESSION_LOADED if f in files]
    if notes:
        return notes
    if any(f.startswith(_HOOK_SURFACE) for f in files):
        # 관측된 것은 «당기기 전엔 옛 판이 돈다»(11-15~21) 쪽이다 — «다음 호출부터 적용» 은 재지 않았다(Grok e0459854 2차).
        # 그때 주 체크아웃은 기능 브랜치에 있었다 — pull 만으로는 main 이 안 온다, switch 부터(3차).
        # Observed: the old version runs until the pull. The checkout sat on a feature branch then, so switch first.
        return [f"훅 · 스크립트(.claude · scripts)가 바뀌었다 — 리포 훅은 주 체크아웃의 파일로 돈다. 주 체크아웃을 "
                f"{pull} 로 당긴다(당기기 전엔 옛 판이 돈다)"]
    return []


def advice(branch: str, differing: list[str], worktree: bool = False) -> list[str]:
    """알릴 줄 목록 — 비면 조용하다. branch 는 `git rev-parse --abbrev-ref HEAD` 값(분리되면 «HEAD»).

    다른 파일이 있으면 상태 한 줄 + 머지 관문과 같은 파일별 안내다 — 일괄 «재시작» 은 잰 적 없는 모형이었다(P2-60).
    State lines, then the same per-file notes the merge gate prints; no blanket restart.
    """
    if worktree:
        # 세션의 훅은 연 폴더의 파일로 돈다 — 워크트리는 main 으로 바꿀 수 없으니(주 체크아웃이 잡고 있다) 합치거나 옮긴다
        # Hooks run from the folder the session opened; a worktree cannot switch to main, so merge or reopen.
        lines = ["세션을 워크트리에서 열었다 — 리포 훅 · 설정은 이 워크트리의 파일로 돈다(주 체크아웃에서 열면 main 의 것으로 돈다)"]
        if differing:
            lines.append(f"🔴 이 워크트리의 훅 ≠ {_BASE_REF} 의 훅 — {len(differing)} 파일이 다르다(예: {', '.join(differing[:3])}). "
                         f"이 브랜치가 고친 것이 아니면 `git merge {_BASE_REF}` 로 맞춘다")
        return lines
    lines = []
    if branch != "main":
        where = "분리된 HEAD" if branch == "HEAD" else branch
        lines.append(f"🔴 주 체크아웃이 main 이 아니다({where}) — 리포 훅 · 설정은 이 작업 트리의 파일로 돈다. "
                     f"작업은 워크트리에서 하고 주 체크아웃은 {_PULL}")
    if differing:
        lines.append(f"🔴 지금 도는 훅 ≠ {_BASE_REF} 의 훅 — {' · '.join(SURFACE)} 에서 {len(differing)} 파일이 다르다"
                     f"(예: {', '.join(differing[:3])})")
        lines.extend(after_merge_notes(differing))
    return lines


def _git(root: str, *args: str) -> str:
    """git 을 돌려 stdout — 실패하면 exit 2(리포 가드 관용구 · `test_guard_git_failclosed`). 빈 결과로 숨기지 않는다.
    Run git and return stdout; exit 2 on failure (the repo's guard idiom) — never hide a failure as an empty result.
    """
    proc = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, encoding="utf-8",  # nosec B603 B607
                          errors="replace", check=False, timeout=10)
    if proc.returncode != 0:
        sys.exit(2)
    return proc.stdout


def _inside_repo(root: str) -> bool:
    """저장소 안인가 — git 에게 묻지 않고 `.git`(폴더 · 워크트리의 파일)을 찾는다.

    git 에게 물으면 «저장소 아님» 과 «git 이 저장소를 거부함»(safe.directory 소유권 · 손상)이 같은 종료 코드 128 이다 —
    거부를 «저장소 아님» 으로 삼켜 조용히 넘어가지 않게 파일 시스템으로 가른다(Grok `2c797603` 반례 · 로캘 문구 해석 없음).
    """
    here = Path(root).resolve()
    return any((d / ".git").exists() for d in (here, *here.parents))


def _in_linked_worktree(root: str) -> bool:
    """연결된 워크트리 안인가 — 거기서는 가장 가까운 `.git` 이 폴더가 아니라 파일이다. / Its nearest .git is a file."""
    here = Path(root).resolve()
    return next(((d / ".git").is_file() for d in (here, *here.parents) if (d / ".git").exists()), False)


def _has_base(root: str) -> bool:
    """비교 기준 origin/main 이 있는가 — 0 = 있다 · 1 = 없다(원격 없음 · fetch 전, 정상) · 그 밖 = git 의 거부(못 쟀다 → exit 2)."""
    probe = subprocess.run(["git", "-C", root, "rev-parse", "--verify", "--quiet", _BASE_REF],  # nosec B603 B607
                           capture_output=True, check=False, timeout=10)
    if probe.returncode not in (0, 1):
        sys.exit(2)
    return probe.returncode == 0


def main() -> int:
    try:
        # 🔴 try 안이다 — 지워진 작업 디렉터리에서 os.getcwd() 가 FileNotFoundError 를 낸다(Grok `2c797603` 반례)
        # Inside the try: os.getcwd() raises FileNotFoundError in a deleted working directory.
        root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        if not _inside_repo(root) or not _has_base(root):
            return 0  # 저장소가 아니거나 비교 기준이 없다(원격 없음 · fetch 전) / nothing to compare against
        branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
        differing = [p for p in _git(root, "diff", "--name-only", _BASE_REF, "--", *SURFACE).splitlines() if p.strip()]
        for line in advice(branch, differing, worktree=_in_linked_worktree(root)):
            print(line)
    except (SystemExit, subprocess.SubprocessError, OSError):
        # 🔴 못 재면 조용히 넘기지 않고 알린다 — git 실패 · 시간 초과 · git 을 못 부름 · 작업 디렉터리가 사라짐
        #    (Grok `2c797603` 반례 둘). 세션 시작 훅이라 막지는 않는다(늘 exit 0).
        # Say that it could not be measured (git failed, hung, missing, or the cwd vanished); never block the session.
        print("⚠️ 훅 최신성을 못 쟀다 — git 이 실패했거나 멈췄거나 없다(세션은 그대로 시작한다)")
        return 0
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            continue
    sys.exit(main())
