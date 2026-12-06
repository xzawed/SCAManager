#!/usr/bin/env python3
"""
메모리 슬러그 교차 점검 스크립트.
Memory slug cross-checker script.

처방적 문서(`CLAUDE.md` · `_DOC_GLOBS` 가 고르는 영역 문서)에서 참조된 메모리 슬러그와
실제 메모리 디렉토리 파일 목록을 비교해 누락·스테일 어노테이션·미참조 파일을 보고한다.

Compares memory slugs referenced in project docs against actual files in the memory
directory, reporting: missing files, stale "(현재 미생성)" annotations, unreferenced files.
"""
import io
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

# Windows cp949 환경에서 한글/이모지 출력 오류 방지
# Prevent encoding errors on Windows cp949 for Korean/emoji output.
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

PROJECTS_ROOT = Path.home() / ".claude" / "projects"
# 🔴 스캔 범위 = **처방적(prescriptive) 표면** — 미래 세션의 *행동을 지시*하는 문서.
# 2026-08-05 문서 감사 이전에는 아래 3개 리터럴뿐이었다(전체 188 md 중 **1.6%**). 범위가
# 좁으면 `.claude/rules/*.md` 나 runbook 이 죽은 슬러그를 가리켜도 가드가 **"✅ 전부 존재"**
# 를 인쇄한다 — 빈/좁은 범위 위의 초록은 fail-open 이다(이 리포가 반복해 고쳐 온 클래스).
#
# 스캔 = 처방 표면만. 2026-08-16 이력 퇴역 후 `docs/_archive/**` · `docs/cycle-history.md`
# 는 디스크에 없다 — 제외 목록이 아니라 **글롭에 처음부터 안 넣는다**.
# 캠페인 런북 6건도 같은 날 삭제됐다. `docs/runbooks/*.md` 분모가 그만큼 줄었다
# (글롭은 존재하는 파일만 돌려준다 — 아래 리터럴과 달리 부재를 못 본다).
# Scope = prescriptive docs only. Retired history trees are gone, so they are not
# in the globs. The runbooks glob shrank when six campaign records were deleted.
#
# 🔴 2026-08-26 (감사 B7, #1519): 범위가 **13파일**뿐이라 그 안에서 인용이 0건이었고,
# 가드는 「아무것도 검증하지 않았다」를 인쇄하며 통과했다. 그런데 **범위 밖에 진짜
# 인용이 4건, 그중 1건이 dangling** 이었다(`.github/dependabot.yml` 의
# feedback-log-first-debugging.md — 파일 없음). 위 주석이 예고한 fail-open 이
# 그대로 일어난 것이다.
#
# 그래서 «슬러그를 인용할 수 있는 곳» 전부로 넓힌다 — 테스트·워크플로 설정도
# 메모리를 근거로 인용한다. 좁히면 `test_scan_scope_covers_where_slugs_actually_appear`
# 가 red 다.
# Widened after an out-of-scope dangling reference slipped through.
_DOC_GLOBS = (
    "docs/**/*.md",
    ".github/**/*.yml",
    ".github/**/*.yaml",
    ".claude/**/*.md",
    "tests/**/*.py",
    "scripts/**/*.py",
)
# 🔴 리터럴은 `.is_file()` 로 걸러내지 않는다. 걸러내면 파일이 사라진 순간 스코프가
#    조용히 줄어들고, `main()` 의 부재 검사가 그 이름을 보지 못해 초록이 된다.
#    글롭은 존재하는 파일만 돌려주는 것이 글롭의 정의라 그대로 둔다.
# Literals stay in the list even when missing so main() can fail loudly; globs only
# match existing files (that is what a glob is).
_DOC_LITERALS = ("CLAUDE.md",)


def _doc_files(project_root: Path) -> list[str]:
    """스캔 대상 문서 목록 — 리터럴은 부재여도 남긴다. / Literals stay even if missing."""
    files = list(_DOC_LITERALS)
    for pattern in _DOC_GLOBS:
        files += sorted(p.relative_to(project_root).as_posix()
                        for p in project_root.glob(pattern))
    return files


# 하위 호환 — 모듈 로드 시점의 리포 기준 목록(테스트·기존 호출부가 참조).
# Kept for compatibility; computed against the repo root at import time.
DOC_FILES = _doc_files(Path(__file__).resolve().parents[1])
# 백틱으로 감싼 파일명 표기 — 하이픈·언더스코어 구분자 양쪽을 받는다.
# 🔴 이 주석에 예시 슬러그를 백틱으로 적으면 이 파일 자신이 dangling 참조로 잡힌다(실측).
# Backtick-quoted filename, hyphen or underscore separated. Deliberately no inline example:
# a backticked sample slug here would make this very file a dangling reference.
SLUG_PATTERN = re.compile(r"`((?:feedback|project|user)[-_][\w-]+\.md)`")
# 🔴 wiki-link 표기(이중 대괄호) — 현행 메모리 규약의 링크 형식인데 이전 판은 보지 않았다.
# Wiki-link form, the current memory convention; the previous version ignored it entirely.
WIKI_PATTERN = re.compile(r"\[\[((?:feedback|project|user)[-_][\w-]+)\]\]")
STALE_PATTERN = re.compile(
    r"`((?:feedback|project|user)[-_][\w-]+\.md)`\s*\(현재 미생성[^)]*\)"
)


def normalize(slug: str) -> str:
    """슬러그 비교 정규화 — 하이픈/언더스코어 표기 차이를 흡수한다.

    🔴 실측(2026-07-31): 문서는 하이픈(feedback-stale-blocker-policy.md), 실제 파일은
    언더스코어(feedback_test_patterns.md)를 쓴다. 정규화 없이는 **표기 불일치만으로**
    (백틱을 뺀 이유: 이 파일이 스캔 범위에 들어와 예시가 **자기참조**로 잡힌다 —
     Grok 지적 session 01a03dac. 헤더가 경고하는 그 함정이다.)
    전건 오탐(모든 참조가 '누락')·전건 미탐(모든 파일이 '미참조')이 갈린다.
    Docs use hyphens while files use underscores; without normalisation every reference
    reads as missing and every file as unreferenced.
    """
    return slug.lower().replace("-", "_")


# ── 역방향(메모리 → 리포) 축 ────────────────────────────────────────────────
#
# 🔴 지금까지 이 스크립트는 **리포 → 메모리 슬러그** 한 방향만 봤다. 그 반대 —
#    메모리가 가리키는 리포 문서가 사라졌는가 — 는 아무도 안 봤고, 실제로
#    `MEMORY.md` 의 「다음 세션 시작점 = docs/backlog.md」가 #1397 로 퇴역한 파일을
#    가리킨 채 남아 있었다. 다음 세션이 그 좌표로 출발하면 턴을 통째로 버린다.
#
# 🔴 «처방적 표면» 만 판정한다. 옛 `project-*.md` 의 산문은 append-only 역사이고,
#    「#1397 이 docs/backlog.md 를 퇴역시켰다」 같은 문장은 그 파일이 없어야 **참**이다.
#    그것까지 red 로 만들면 역사를 고쳐 쓰라는 요구가 되고, 매 세션 60건이 울린다.
#    실측: 백틱 구체 경로 130건 중 60건이 부재인데, 그 대다수가 이 부류다.
#
# 🔴 위키링크는 «파일명» 이 아니라 frontmatter `name:` 으로도 해석된다(실측: 3건이
#    그렇게 살아 있다). 파일명만 보면 그 3건을 매 세션 거짓 red 로 만들고, 「고치려고」
#    파일명을 바꾸면 오히려 링크가 깨진다.
#
#
# 🔴 처방 표면 = 인덱스(`MEMORY.md`) 전체 · 「시작점」·「진입점」 이 든 줄 · 그 낱말이 든 제목 아래 절 전체
#    (같은 수준 이상의 다음 제목까지, 코드 펜스 안의 `#` 줄은 제목이 아니다). 진입점 절은 번호 목록으로
#    할 일 · 좌표를 적고 줄마다 그 낱말을 쓰지 않는다 — 줄 단위로만 보면 그 절이 통째로 판정 밖이었다.
# 🔴 처방 줄 위에서 보는 값은 넷뿐이다(그 밖의 값은 판정하지 않는다 — 시험이 그 부류를 고정한다):
#    · 백틱 좌표 — 접두사 경로와 맨 파일 이름(리포 루트 · 메모리 디렉토리에 있어야 한다). 앵커
#      (`path::글자`)는 그 글자가 파일에 **정확히 한 번** 있어야 한다(문서 앵커 가드와 같은 술어 — 두 곳에
#      있으면 어디인지 모른다). `path:줄` 은 red 다 — 좌표는 줄번호가 아니라 앵커다(CLAUDE.md). `path#조각` ·
#      끝 `/` 는 경로만 본다. 백틱 = 살아 있는 좌표다 — 죽은 파일을 역사로 말할 때는 백틱을 뺀다.
#    · 테스트 수의 흔한 꼴(E2E N · 단위 N · N 수집 · N passed) — 원천(실행 결과 ·
#      `e2e/EXPECTED_COUNT`)이 말한다. 처방 줄에 복사한 수치가 main 보다 6 PR 뒤처졌고, 그 수치를 무효로
#      만든 커밋들에서 이 훅은 돌고도 초록이었다.
#    · 진입점 줄 · 절의 SHA(백틱 안이 통째로 소문자 hex 7~40자) — red. 진입점은 Issue 를 가리키고 SHA 를
#      적지 않는다(CLAUDE.md «진행 중인 일»). 그 규칙을 적은 다음 날 진입점 줄에 SHA 10개가 쌓였는데, 이 가드는
#      «리포에 있는가» 만 봐서 초록이었다(원장 L10).
#    · 진입점 밖 머지 기록(«#번호 (머지) `sha`») 의 커밋 — 리포에 있어야 한다. 다른 꼴의 hex 는 배포 · 세션
#      ID 와 글자로 못 가르므로 보지 않는다. git 으로 확인하지 못하면(실패 · 실행 불가) 못 쟀다고 red 다.
#
# Reverse axis: only prescriptive surfaces are judged; old narrative is append-only history.
# Wiki links resolve by frontmatter `name:` as well as by filename. Prescriptive lines are judged for
# four kinds of value: backticked coordinates (anchors must be unique, line numbers are refused), copied
# test counts, SHAs on entry-point lines (refused) and, elsewhere, merge-record commits (must exist).

_PRESCRIPTIVE_FILE = "MEMORY.md"
_PRESCRIPTIVE_LINE = re.compile(r"시작점|진입점")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)")
_FENCE = re.compile(r"^\s*(?:```|~~~)")
_MD_LINK = re.compile(r"\[[^\]]*\]\((?!https?://|mailto:)([^)#]+)\)")
# 앵커(`::` 뒤)는 공백을 품는다 — `path::def foo(` 를 못 읽으면 문서 앵커 가드가 다루는 앵커가 판정 밖이다(P2-94).
# The anchor part may hold spaces; without that, `path::def foo(` escaped the check entirely.
_REPO_PATH = re.compile(
    r"`((?:docs|src|tests|scripts|e2e|alembic|\.claude|\.github)/[^`\s]*?(?:::[^`]+)?)`")
# `:줄` 꼬리를 함께 받는다 — 빼면 `name.py:12` 가 맨 이름으로도 줄번호로도 안 잡혀 판정 밖이었다(원장 L10 P2-92).
# Accept a `:line` tail too: without it `name.py:12` escaped both the bare-name and line-number checks.
_BARE_FILE = re.compile(
    r"`(\.?[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(?:md|py|ya?ml|toml|json|ini|cfg|txt|html|js|mjs|css|sh|lock)"
    r"(?::\d+(?:[-,]\d+)*)?|Makefile|Dockerfile)`")
# 줄번호 꼬리 — 좌표의 경로 부분 끝 `:줄`(범위 · 목록 포함).
# The line-number tail at the end of a coordinate's path part.
_LINE_TAIL = re.compile(r":\d+(?:[-,]\d+)*$")
# 진입점의 SHA — 백틱 안이 통째로 소문자 hex 7~40자.
# A SHA on an entry-point line: a backtick span that is entirely lowercase hex, 7-40 long.
_ENTRY_SHA = re.compile(r"`([0-9a-f]{7,40})`")
# 진입점을 «말하는» 줄 — 낱말 뒤에 = · : · — 가 오거나 줄이 끝난다. 처방 분류(`_PRESCRIPTIVE_LINE`)는 낱말만
# 보므로 «Tab 시작점 ·» 같은 다른 뜻도 처방이 된다 — 좌표에는 해가 없지만 SHA 금지에 쓰면 거짓 red 였다(실측).
# An entry-point label: the word followed by = : — or the line end; the bare word also matches other senses.
_ENTRY_LABEL = re.compile(r"(?:진입점|시작점)\s*(?:[=:—]|$)")
_BACKTICK_SPAN = re.compile(r"`[^`\n]*`")
# 테스트 수의 흔한 꼴 — E2E/e2e N · 단위(테스트)(는) N · N(개) 수집 · N passed. 날짜(2026-11-05) · 시간(3000ms) ·
# 「단위 500건씩」 같은 다른 뜻은 뒤따르는 글자로 거른다. 그 밖의 꼴은 판정하지 않는다(시험이 고정).
_TEST_COUNT = re.compile(
    r"(?i:e2e)\s*[:(]?\s*\**\s*\d{3,}(?![\d.,:/-]|\s*ms)"
    r"|단위(?:\s*테스트)?\s*[:는은]?\s*\**\s*\d{3,}(?![\d.,:/-]|\s*건)"
    r"|\d{3,}\**\s*(?:개\s*)?수집"
    r"|\d{3,}\s+passed")
# 머지 기록 — «#번호 `sha`» · «(#번호) `sha`» · «#번호 머지 `sha`» · «#번호·`sha`».
_MERGE_SHA = re.compile(r"#\d+\)?(?:\s*(?:머지|squash|merge))?\s*·?\s*`([0-9a-f]{7,40})`")
_ANY_WIKI = re.compile(r"\[\[([a-z0-9][a-z0-9_-]{6,})\]\]")
_FRONTMATTER_NAME = re.compile(r"^name:\s*(\S+)\s*$", re.M)


def memory_identities(memory_dir: Path) -> set[str]:
    """메모리가 «자기를 부르는 이름» 전부 — 파일 stem 과 frontmatter `name:` 의 합집합."""
    ids = set()
    for path in sorted(memory_dir.glob("*.md")):
        ids.add(normalize(path.stem))
        text = path.read_text(encoding="utf-8", errors="replace")
        m = _FRONTMATTER_NAME.search(text)
        if m:
            ids.add(normalize(m.group(1)))
    return ids


def _coordinate(ref: str) -> tuple[str, str | None] | None:
    """백틱 좌표 → (경로, 앵커). glob · 플레이스홀더는 좌표가 아니다(None).

    `path::앵커` 는 경로가 있고 그 글자가 파일에 있어야 산 좌표다(CLAUDE.md 의 앵커 규약). `path:줄` ·
    `path#조각` 은 경로만 본다(줄 번호 · 조각은 재지 않는다). 끝의 `/` 는 디렉토리다. 예전에는 앵커 · 줄 ·
    디렉토리 좌표를 통째로 건너뛰어, 파일이 사라져도 조용했다.
    """
    if any(ch in ref for ch in "*?{<"):
        return None
    path, sep, anchor = ref.partition("::")
    path = re.sub(r":\d+(?:[-,]\d+)*$", "", path).split("#", 1)[0]
    if not path:
        return None
    return path, (anchor if sep and anchor else None)


def _lines_with_surface(path: Path):
    """(줄 번호, 줄, 처방인가, 진입점인가) — 처방 = 인덱스 전체 · 처방 낱말이 든 줄 · 그 낱말이 든 제목 아래 절.

    진입점 = 그 제목 아래 절 · 낱말을 표지 꼴(`_ENTRY_LABEL`)로 쓴 줄 — 인덱스의 다른 줄과 낱말을 다른 뜻으로 쓴
    줄은 아니다. (lineno, line, prescriptive, entry_point).
    """
    entry_level, fenced = None, False
    for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if _FENCE.match(line):
            fenced = not fenced
        elif not fenced and (m := _HEADING.match(line)):
            level = len(m.group(1))
            if entry_level is not None and level <= entry_level:
                entry_level = None
            # 이미 진입점 절 안이면 하위 제목이 그 낱말을 또 써도 바깥 절의 수준을 덮지 않는다 — 덮으면
            # 다음 형제 하위 제목에서 바깥 절이 일찍 끝난다.
            if entry_level is None and _PRESCRIPTIVE_LINE.search(m.group(2)):
                entry_level = level
        prescriptive = (path.name == _PRESCRIPTIVE_FILE or entry_level is not None
                        or bool(_PRESCRIPTIVE_LINE.search(line)))
        yield lineno, line, prescriptive, entry_level is not None or bool(_ENTRY_LABEL.search(line))


def _missing_commits(project_root: Path, shas: list[str]) -> set[str] | None:
    """리포에 커밋으로 없는 SHA — git 으로 확인하지 못하면 None(못 쟀다).

    `git cat-file --batch-check` 는 있으면 «<oid> commit <크기>», 없거나 모호하면 «<이름> missing|ambiguous».
    """
    if not shas:
        return set()
    try:
        res = subprocess.run(["git", "-C", str(project_root), "cat-file", "--batch-check"],
                             input="".join(f"{sha}^{{commit}}\n" for sha in shas),
                             capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    rows = res.stdout.splitlines()
    if res.returncode != 0 or len(rows) != len(shas):
        return None
    return {sha for sha, row in zip(shas, rows) if row.split()[1:2] != ["commit"]}


def reverse_dangling(memory_dir: Path, project_root: Path) -> list[str]:
    """처방적 표면이 가리키는 «없는 것» · 처방 줄에 복사된 테스트 수 — 사람이 읽는 문자열로."""
    ids = memory_identities(memory_dir)
    out: list[str] = []
    merges: list[tuple[str, int, str]] = []
    for path in sorted(memory_dir.glob("*.md")):
        for lineno, line, prescriptive, entry_point in _lines_with_surface(path):
            for m in _ANY_WIKI.finditer(line):
                if normalize(m.group(1)) not in ids:
                    out.append(f"{path.name}:{lineno}  [[{m.group(1)}]] — 그 이름의 메모리가 없다")
            if not prescriptive:
                continue
            for rx in (_MD_LINK, _REPO_PATH, _BARE_FILE):
                # 마크다운 링크는 백틱 코드 밖에서만 찾는다 — `handlers[i](event)` 는 링크가 아니다.
                text = _BACKTICK_SPAN.sub(" ", line) if rx is _MD_LINK else line
                for m in rx.finditer(text):
                    ref = m.group(1).strip().rstrip(".,")
                    coord = _coordinate(ref)
                    if coord is None:
                        continue
                    if _LINE_TAIL.search(ref.partition("::")[0].split("#", 1)[0]):
                        out.append(f"{path.name}:{lineno}  {ref} — 줄번호 좌표는 썩는다 — 앵커(`경로::글자`)로 적는다")
                        continue
                    rel, anchor = coord
                    found = next((b / rel for b in (memory_dir, project_root) if (b / rel).exists()), None)
                    if found is None:
                        out.append(f"{path.name}:{lineno}  {ref} — 처방인데 그 자리가 없다")
                    elif anchor:
                        hits = (found.read_text(encoding="utf-8", errors="replace").count(anchor)
                                if found.is_file() else 0)
                        if hits == 0:
                            out.append(f"{path.name}:{lineno}  {ref} — 그 파일에 앵커 «{anchor}» 가 없다")
                        elif hits > 1:
                            out.append(f"{path.name}:{lineno}  {ref} — 앵커 «{anchor}» 가 {hits}곳이라 어디인지 모른다")
            for m in _TEST_COUNT.finditer(line):
                out.append(f"{path.name}:{lineno}  «{m.group(0).replace('*', '')}» — 처방 줄의 테스트 수는 썩는다"
                           "(원천 = 실행 결과 · `e2e/EXPECTED_COUNT` — 수치 대신 그쪽을 가리킨다)")
            if entry_point:
                out += [f"{path.name}:{lineno}  `{m.group(1)}` — 진입점에 SHA 를 적지 않는다(이력은 git 이 갖는다 — "
                        "진입점은 Issue 를 가리킨다)" for m in _ENTRY_SHA.finditer(line)]
            else:
                merges += [(path.name, lineno, m.group(1)) for m in _MERGE_SHA.finditer(line)]
    missing = _missing_commits(project_root, [sha for *_, sha in merges])
    if missing is None:
        out.append(f"머지 기록 커밋 {len(merges)}건을 git 으로 확인하지 못했다 — {project_root} (못 쟀다)")
    else:
        out += [f"{name}:{lineno}  `{sha}` — 머지 기록인데 리포에 그 커밋이 없다"
                for name, lineno, sha in merges if sha in missing]
    return out


def repo_slug(project_root: Path) -> str:
    """리포 절대경로 → Claude Code 프로젝트 디렉토리 슬러그.

    `f:\\DEVELOPMENT\\SOURCE\\CLAUDE\\SCAManager` → `f--DEVELOPMENT-SOURCE-CLAUDE-SCAManager`
    (드라이브 콜론과 경로 구분자를 각각 `-` 로 치환하므로 `f:` + `\\` 가 `--` 가 된다).
    Maps the absolute repo path to the slug Claude Code uses for its project directory.
    """
    return re.sub(r"[\\/:]", "-", str(project_root))


def main_checkout(project_root: Path) -> Path:
    """워크트리면 주 체크아웃 경로 — 메모리 디렉토리 슬러그는 주 체크아웃 경로에서 나온다.

    🔴 워크트리 경로(`…-wt-x`)로 슬러그를 만들면 메모리가 없다고 «경로 drift» 로 막는다 — 워크트리 커밋마다
       거짓 red 였다(원장 L10 P2-76). git 공통 디렉토리(`--git-common-dir`)의 부모가 주 체크아웃이다.
       git 이 답하지 않으면 받은 경로를 그대로 쓴다(지금까지의 동작).
    A worktree's memory lives under its main checkout's slug: the parent of the git common dir.
    """
    try:
        res = subprocess.run(["git", "-C", str(project_root), "rev-parse", "--path-format=absolute",
                              "--git-common-dir"], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return project_root
    common = res.stdout.strip()
    if res.returncode != 0 or not common:
        return project_root
    common_dir = Path(common)
    return common_dir.parent if common_dir.name == ".git" else project_root


def resolve_memory_dir(project_root: Path) -> Path | None:
    """이 머신의 메모리 디렉토리 — env 우선, 없으면 리포 경로에서 유도.

    🔴 이전 판은 `~/.claude/projects/d--Source-SCAManager/memory` 를 **하드코딩**했다(구 PC
    `D:\\Source\\SCAManager` 슬러그). PC 를 옮긴 뒤 그 경로는 존재하지 않으므로 부재-skip 분기가
    **항상** 타서 이 가드는 이 머신에서 한 번도 검사한 적이 없다(회고 2026-07-31 P0-6).
    Was hardcoded to the previous machine's slug, so the absent-dir skip always fired.
    """
    env = os.environ.get("CLAUDE_PROJECT_MEMORY_DIR")
    if env:
        return Path(env)
    if not PROJECTS_ROOT.is_dir():
        return None
    want = repo_slug(project_root).lower()
    dirs = [d for d in PROJECTS_ROOT.iterdir() if (d / "memory").is_dir()]
    exact = [d for d in dirs if d.name.lower() == want]
    return exact[0] / "memory" if exact else None


def near_miss_slugs(project_root: Path) -> list[str]:
    """리포 이름으로 끝나지만 **정확히 일치하지 않는** 후보 — 오류 메시지 힌트용.

    🔴 초판은 이걸 fallback 으로 **자동 해결**했다. Grok claim-review(2026-07-31, F2)가 반증:
    드라이브 문자나 상위 경로가 바뀐 경우는 **정확히 우리가 loud 로 잡아야 할 drift** 인데,
    fallback 이 그것을 조용히 봉합해 무관한 프로젝트의 메모리를 검사할 수 있었다(실측 재현).
    이제 해결하지 않고 **힌트로만** 보여준다 — 자동 추측보다 사람이 한 번 보는 편이 안전하다.
    Grok refuted the auto-fallback: a changed drive letter is precisely the drift we must shout
    about, and the fallback could silently bind an unrelated project's memory.
    """
    if not PROJECTS_ROOT.is_dir():
        return []
    suffix = f"-{project_root.name}".lower()
    want = repo_slug(project_root).lower()
    return sorted(
        d.name for d in PROJECTS_ROOT.iterdir()
        if (d / "memory").is_dir() and d.name.lower().endswith(suffix) and d.name.lower() != want
    )


def collect_referenced(project_root: Path) -> dict[str, list[str]]:
    """각 문서에서 메모리 슬러그 참조를 수집한다. / Collect memory slug references from each doc."""
    referenced: dict[str, list[str]] = {}
    for rel_path in DOC_FILES:
        full_path = project_root / rel_path
        if not full_path.exists():
            continue
        content = full_path.read_text(encoding="utf-8")
        for match in SLUG_PATTERN.finditer(content):
            referenced.setdefault(match.group(1), []).append(rel_path)
        # wiki-link 는 확장자가 없으므로 붙여서 동일 키 공간에 넣는다.
        # Wiki-links carry no extension; append one so both forms share a key space.
        for match in WIKI_PATTERN.finditer(content):
            referenced.setdefault(f"{match.group(1)}.md", []).append(rel_path)
    return referenced


def collect_stale(project_root: Path, actual: set[str]) -> list[tuple[str, str]]:
    """파일은 생성됐으나 '(현재 미생성)' 어노테이션이 잔존하는 항목 탐지.
    Detect slugs where the file exists but a '(현재 미생성)' annotation still remains."""
    stale: list[tuple[str, str]] = []
    for rel_path in DOC_FILES:
        full_path = project_root / rel_path
        if not full_path.exists():
            continue
        content = full_path.read_text(encoding="utf-8")
        # 🔴 정규화 후 대조 — 초판은 여기만 exact `slug in actual` 이라 표기가 엇갈리면
        #   stale 어노테이션을 놓쳤다(Grok claim-review F5, 실측 재현).
        # Normalised comparison: the first version used exact membership here only, so a
        # hyphen/underscore mismatch silently hid stale annotations.
        actual_norm = {normalize(a) for a in actual}
        for match in STALE_PATTERN.finditer(content):
            slug = match.group(1)
            if normalize(slug) in actual_norm:
                stale.append((rel_path, slug))
    return stale


def print_report(
    referenced: dict[str, list[str]],
    actual: set[str],
    stale: list[tuple[str, str]],
) -> bool:
    """결과를 출력하고 문제가 없으면 True를 반환한다. / Print report; return True when clean."""
    # 🔴 표기 정규화 후 대조 — 하이픈/언더스코어 차이가 전건 오탐/미탐을 만들던 것을 흡수.
    # Compare on normalised slugs so the hyphen/underscore split doesn't flip every verdict.
    actual_norm = {normalize(a) for a in actual}
    referenced_norm = {normalize(s) for s in referenced}
    missing = {slug for slug in referenced if normalize(slug) not in actual_norm}
    extra = {a for a in actual if normalize(a) not in referenced_norm}

    print("=== SCAManager 메모리 슬러그 점검 / Memory Slug Check ===\n")
    print(f"참조된 슬러그: {len(referenced)}개")
    print(f"실제 파일:     {len(actual)}개")

    ok = True

    if missing:
        ok = False
        print(f"\n❌ 누락 파일 ({len(missing)}개 — 문서 참조 O, 파일 X):")
        for slug in sorted(missing):
            refs = ", ".join(referenced[slug])
            print(f"  {slug}  ← {refs}")
    elif not referenced:
        # 🔴 분자가 0 이면 `missing` 은 필연적으로 공집합이다 — 그 위의 ✅ 는 «통과» 가 아니라
        #    «안 쟀음» 이다. 2026-08-17 문서 개편이 슬러그를 인용하던 문서를 전부 지워
        #    실제로 이 상태가 됐고, 그 EXIT 0 이 「기능 손실 0」의 근거로 인용됐다.
        #    advisory 스크립트라 exit 는 0 으로 두되 **판정을 인쇄에서 분리**한다.
        # A zero numerator makes `missing` empty by construction: that is "not measured", not "pass".
        print("\n⚠️  이 축은 **아무것도 검증하지 않았다** — 스캔 범위에서 슬러그 인용 0건.")
        print("    초록이 아니라 '안 쟀음' 이다. 참조를 되살리거나 이 축을 폐기할 것.")
    else:
        print(f"\n✅ 참조 슬러그 {len(referenced)}개 전건에 실제 파일 존재")

    if stale:
        ok = False
        print(f"\n⚠️  스테일 어노테이션 ({len(stale)}건 — 파일 생성 후 '(현재 미생성)' 잔존):")
        for doc, slug in stale:
            print(f"  {doc}: `{slug}` (현재 미생성) → 어노테이션 제거 필요")
    else:
        print("✅ 스테일 '(현재 미생성)' 어노테이션 없음")

    # 개수만 — 메모리 파일은 리포 문서가 아니라 인덱스(`MEMORY.md`)가 부르므로 «미참조» 는 정상이다. 이름을
    # 다 찍으면 세션 시작 주입의 대부분(115줄 중 102줄)이 할 일 없는 재고였다(원장 L10 P2-27).
    # Count only: memory files are referenced by the index, not by repo docs, so listing them was noise.
    if extra:
        print(f"\nℹ️  리포 문서가 부르지 않는 메모리 {len(extra)}개(인덱스가 부른다 — 목록은 생략)")

    return ok


def memory_hook_warning(memory_dir: Path) -> str | None:
    """메모리 리포의 색인 상한 훅이 이 PC 에 설치되지 않았으면 설치 명령 한 줄 — 아니면 None.

    훅(`tools/hooks/pre-commit`)은 리포에 실리지만 `core.hooksPath` 는 clone 마다 따로라, 설치 안 된 PC 는
    색인 상한이 조용히 꺼진다. 실행을 정의하는 git 설정이라 사용자가 `!` 로 친다 — 실제 경로를 넣어 찍는다.
    The memory repo ships its hook, but core.hooksPath is per clone; print the exact command the user runs.
    """
    if not (memory_dir / "tools" / "hooks" / "pre-commit").is_file():
        return None
    try:
        # 값이 비ASCII 일 수 있다 — 로케일(cp949)로 읽다 넘어지면 경고가 판정을 바꾼다
        # The value may be non-ASCII; decoding with the locale codec must not crash the check
        res = subprocess.run(["git", "-C", str(memory_dir), "config", "--get", "core.hooksPath"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    except (OSError, subprocess.SubprocessError):
        res = None
    if res is not None and (res.stdout or "").strip() == "tools/hooks":
        return None
    return ("⚠️ 메모리 리포 색인 상한 훅이 이 PC 에 설치되지 않았다 — 사용자에게 `!` 로 부탁한다:\n"
            f'   git -C "{memory_dir.as_posix()}" config core.hooksPath tools/hooks')


def main(project_root: Path | None = None, advisory: bool = False) -> int:
    # 리포 루트는 주입 가능 — 테스트가 전역 `Path.resolve` 를 패치하지 않아도 되게 한다.
    # Injectable so tests need not monkeypatch Path.resolve globally.
    project_root = project_root or Path(__file__).resolve().parents[1]

    # 🔴 '부재' 와 '경로 drift' 를 구별한다 (회고 2026-07-31 P0-6 처방).
    #  - projects 루트 자체가 없다 = Claude Code 머신이 아니다(CI·타 개발자) → skip(0).
    #  - 루트는 있는데 이 리포에 대응하는 후보가 없다 = **경로 drift** → loud + exit 1.
    # 이전 판은 둘을 합쳐 '부재=정상' 으로 처리했고, 그래서 PC 이전 후 영구 무동작이 됐다.
    # Distinguish "not a Claude Code machine" (skip) from "slug drift" (loud failure); the old
    # version collapsed both into a silent pass, which is how it went dead after the PC move.
    # 🔴 env 는 프로젝트 루트 유무보다 **먼저** 본다 (Grok claim-review F1, 실측 재현).
    #   초판은 루트 부재 skip 이 먼저라, env 를 지정해도 exit 0 으로 빠졌다 — 즉 문서가 광고한
    #   "env 가 최우선" 이 진입점에서 거짓이었다. 탈출구가 진입점에서 막혀 있으면 탈출구가 아니다.
    # Env must win before the root check; otherwise the advertised escape hatch is unreachable.
    if not os.environ.get("CLAUDE_PROJECT_MEMORY_DIR") and not PROJECTS_ROOT.is_dir():
        print(f"⏭️  Claude 프로젝트 루트 없음 — 점검 skip (CI/타 환경 정상): {PROJECTS_ROOT}")
        return 0

    # 슬러그는 주 체크아웃에서 — 워크트리 경로로 만들면 거짓 drift 다. 좌표는 이 체크아웃(project_root)에서 잰다.
    # The slug comes from the main checkout; coordinates are still judged against this checkout.
    checkout = main_checkout(project_root)
    memory_dir = resolve_memory_dir(checkout)
    if memory_dir is None or not memory_dir.is_dir():
        hints = near_miss_slugs(checkout)
        print(
            "🔴 메모리 디렉토리를 찾지 못했습니다 — 이 머신에 프로젝트 루트는 있는데 대응 후보가 없습니다.\n"
            "   Memory dir unresolved though the Claude projects root exists (slug drift).\n"
            f"   기대 슬러그 / expected slug : {repo_slug(checkout)}\n"
            f"   탐색 위치 / searched        : {PROJECTS_ROOT}\n"
            + (f"   🔎 이름은 비슷한 후보 / near-miss: {', '.join(hints)}\n"
               "      (자동 채택하지 않습니다 — 드라이브·상위 경로가 바뀐 drift 일 수 있어 사람이 확인해야 합니다)\n"
               if hints else "")
            + "   해결 / Fix: `CLAUDE_PROJECT_MEMORY_DIR` 로 실경로를 지정하거나 디렉토리명을 맞추세요.\n"
            "   🔴 여기서 조용히 통과시키면 이 가드는 '초록인데 아무것도 검사하지 않는' 상태가 됩니다.",
            file=sys.stderr,
        )
        return 1

    # 🔴 검사 대상 문서가 실재하는지 먼저 확인 (Grok claim-review F3, 실측 재현).
    #   초판은 부재 문서를 조용히 건너뛰어, 전부 없으면 "참조 0건 → 모든 참조 존재" 로 exit 0 이었다.
    #   입력이 비었는데 성공을 보고하는 것이 이 회고가 명명한 "관측자가 자기 범위를 관측하지 않는다".
    # Verify the scanned docs exist: skipping them silently made an empty input report success.
    # 🔴 빈 목록도 실패다 — `DOC_FILES = []` 는 "부재 0건" 이라 부재 검사를 **통과**한다.
    #   스코프를 비우면 통과하는 검사는 그 자체로 fail-open 이다(실측: 이 테스트를 쓰다 발견).
    # An empty list also fails: it trivially satisfies an "any missing?" check.
    absent = [d for d in DOC_FILES if not (project_root / d).is_file()]
    if not DOC_FILES or absent:
        print(
            "🔴 점검 대상 문서가 없습니다 — 스코프가 비면 이 검사는 공허합니다.\n"
            "   Scanned documents are missing; an empty scope makes this check vacuous.\n"
            f"   부재 / missing: {', '.join(absent) or '(DOC_FILES 자체가 비어 있음)'}\n"
            "   해결 / Fix: 문서를 복구하거나 `DOC_FILES` 를 실제 경로로 갱신하세요.",
            file=sys.stderr,
        )
        return 1

    referenced = collect_referenced(project_root)
    actual = {f.name for f in memory_dir.glob("*.md") if f.name != "MEMORY.md"}
    stale = collect_stale(project_root, actual)

    print(f"메모리 디렉토리 / memory dir: {memory_dir}\n")
    # 판정은 바꾸지 않는다 — 메모리 리포 설정이 이 리포의 커밋을 막지 않게 / warn only, never fail
    hook_warning = memory_hook_warning(memory_dir)
    if hook_warning:
        print(hook_warning + "\n")
    forward_ok = print_report(referenced, actual, stale)

    reverse = reverse_dangling(memory_dir, project_root)
    if reverse:
        print(f"\n🔴 메모리의 «처방» 이 없는 자리를 가리킵니다 ({len(reverse)}건):")
        for line in reverse:
            print(f"   {line}")
        print("   해결 / Fix: 살아 있는 좌표로 고치거나, 역사 서술이면 처방 문장에서 빼세요.")
    else:
        print("\n✅ 처방적 좌표 전건 유효 (역방향)")

    ok = forward_ok and not reverse
    if advisory:
        # 🔴 SessionStart 는 조언이다(정책 17). 이 자리에서 exit 1 을 내면 세션 자체가
        #    시끄러워지고, 「배너만 요란한 무치 가드」가 19 PR 동안 아무것도 못 바꾼 전례가
        #    있다. 집행은 pre-commit 쪽이 맡고 여기서는 «보이게» 만 한다.
        if not ok:
            print("\n(SessionStart 조언 모드 — 여기서는 막지 않습니다)")
        return 0
    return 0 if ok else 1


if __name__ == "__main__":
    _parser = argparse.ArgumentParser(description="메모리 ↔ 리포 참조 정합")
    _parser.add_argument(
        "--advisory", action="store_true",
        help="보고만 하고 항상 0 으로 끝낸다(SessionStart 용).",
    )
    sys.exit(main(advisory=_parser.parse_args().advisory))
