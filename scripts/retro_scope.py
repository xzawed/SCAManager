#!/usr/bin/env python3
"""회고 범위를 **기계 산출**한다 — 손으로 적지 않는다.

## 왜 필요한가 (2026-07-19 회고 P0)

정책 8 진화 (5)는 회고 범위를 *"직전 정식 회고 이후 머지 PR **+ 본 세션 산출물 전체**"* 로
규정한다(`CLAUDE.md`). 그런데 그 정책을 신설한 세션이 **첫 적용에서 자기 산출물 2건을
누락**했다 — 범위를 손으로 `#1108~#1129` 라 적었고, 회고 착수 직전에 머지된 `#1130`·`#1131`
이 빠졌다. 정책이 명명한 시나리오("가장 검증이 덜 된 코드가 회고를 피해간다")가 정책 신설
당일 그대로 발생했다.

🔴 **손으로 적는 한 항상 '진입 직전 머지분'이 빠진다.** 사람이 범위를 적는 시점과 회고가
시작되는 시점 사이에 머지가 일어나기 때문이고, 이건 주의력으로 못 막는다.

The retro scope must be computed, not typed: whatever is merged between writing the scope and
starting the run is silently excluded — exactly the case the policy exists to prevent.

## 사용법 / Usage

    python scripts/retro_scope.py            # 사람이 읽는 요약
    python scripts/retro_scope.py --json     # 워크플로 args 에 넣을 JSON
    python scripts/retro_scope.py --no-fetch # origin/main 을 받지 않는다 — unmeasured 에 남는다

최신 회고 판정(`newest_retro`)은 이 파일이 단일 출처다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

# 정식 회고 파일명 = YYYY-MM-DD-...retrospective....md
# Formal-retro filename must contain 'retrospective'; audits/reviews/plans are excluded.
_RETRO_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})-.*retrospective.*\.md$")


def retro_date(filename: str) -> str | None:
    """정식 회고 파일명에서 날짜(YYYY-MM-DD) 추출 — 회고 아니면 None.
    Extract the date from a formal-retro filename; None if not a retrospective."""
    m = _RETRO_NAME.match(filename)
    return m.group(1) if m else None


def _retro_seq(filename: str) -> int:
    """같은 날 회고의 순번 — `-N.md` 접미사가 있으면 N, 없으면 1.
    Sequence within a same-day set: `-N.md` suffix → N, otherwise 1."""
    m = re.search(r"-(\d+)\.md$", filename)
    return int(m.group(1)) if m else 1


def newest_retro(filenames):
    """정식 회고 파일명 목록에서 가장 최신 반환 — 없으면 None.
    Return the newest formal-retro filename, or None.

    정렬 키 = (날짜, 같은 날 순번). 파일명 문자열은 tie-break 에 쓰지 않는다 —
    사전순은 최신성과 무관하다 (`-`(0x2D) < `.`(0x2E) 이라 1차가 2차를 이긴다).
    Sorted by (date, same-day sequence); the filename string is never a tiebreaker.
    """
    dated = [(d, _retro_seq(f), f) for f in filenames if (d := retro_date(f))]
    return max(dated)[2] if dated else None


_ROOT = Path(__file__).resolve().parents[1]
_REPORTS = _ROOT / "docs" / "reports"

# 범위 상한 — main 의 원격 추적 ref. 리터럴 `HEAD` 를 쓰지 않는다(회고 2026-09-16 P0).
# Upper bound of the range: the remote-tracking main, never the literal HEAD.
_MAIN_REF = "origin/main"
# GitHub 대조가 한 번에 받는 머지 PR 상한 — 여기에 닿으면 목록이 잘렸다고 본다.
# Cap on merged PRs fetched for the cross-check; reaching it means the list may be truncated.
_GH_LIMIT = 500
# 원격 브랜치 조회 상한(API 한 쪽의 최대) — 닿으면 잘렸을 수 있어 «안 쟀다» 로 본다.
# Cap on the remote-branch lookup (one API page); reaching it reads as unmeasured.
_BRANCH_LIMIT = 100
# 열린 원장 조회 상한 — 닿으면 잘렸을 수 있어 «안 쟀다» 로 본다.
# Cap on the open-ledger lookup; reaching it reads as unmeasured.
_LEDGER_LIMIT = 100
# 대화 기록 보존 기본값(Claude Code `cleanupPeriodDays`) — 설정 파일에 값이 없을 때.
# Default transcript retention (Claude Code `cleanupPeriodDays`) when the settings file has none.
_DEFAULT_RETENTION_DAYS = 30
# 세션 기록 파일의 양 끝에서 읽는 크기 — 시각이 든 줄 하나면 된다 / bytes read from each end of a record file
_RECORD_EDGE_BYTES = 262_144
# 회고 착수 임계 — 직전 정식 회고 뒤 머지가 이 수 이상이면 회고를 시작할 때다(09-07 회고 리포트의 «임계 15»).
# 이 값의 정본은 여기 한 곳이다 — 세션 시작 훅(`--signal`)이 이것으로 알린다(회고 원장 L15 · 사용자 11-15 결정).
# Retro-start threshold: start a retro once this many PRs merged since the last formal one (single source).
RETRO_THRESHOLD = 15

# claim-review 판정 어휘는 가드 한 곳이 갖는다 — 여기서 다시 적지 않는다(회고 원장 이관 K07 P2-25).
# The verdict vocabulary is owned by the claim-review guard; it is imported, never restated here.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_claim_review_trace import (  # noqa: E402  # pylint: disable=wrong-import-position
    VERDICT_LINE,
    strip_html_comments,
)

# 줄마다 맞춘다 — 패턴의 `\s` 가 줄바꿈을 건너 다음 줄의 판정까지 집지 않게(Grok 반례 `verdict\n: BROKEN`).
# Matched per line so the pattern's `\s` never reaches across a newline into the next line.
_VERDICT = re.compile(VERDICT_LINE, re.IGNORECASE)
# 누가 판정했는가 — 외부 검토(Grok sessionId)와 내부 워크플로(run id)는 다른 축이다(원장 #1999 M09)
# Who judged: an external review (Grok session id) and an in-house workflow run are different axes.
_SESSION_KINDS = (
    ("grok", re.compile(r"^[-*|\s]*session\s*[:|]\s*[`'\"]?[0-9a-f]{8}-[0-9a-f]{4}", re.IGNORECASE)),
    ("workflow", re.compile(r"^[-*|\s]*session\s*[:|]\s*[`'\"]?wf_[a-z0-9-]{6,}", re.IGNORECASE)),
)
_SESSION = re.compile(r"^[-*|\s]*session\s*[:|]", re.IGNORECASE)
# 반박 쪽 판정 — 반증률의 분자 / the refuting verdicts, numerator of the refutation share
_REFUTING = ("BROKEN", "WEAKENED", "REFUTED")


def _make_stdout_safe():
    """Windows cp949 stdout 에서 이모지/한글 출력 크래시 방지 — UTF-8 재구성(errors=replace).
    Guard against the cp949 emoji/Korean print crash on Windows (UTF-8, replace on miss).

    🔴 standalone 실행이라 공유 헬퍼를 import 하지 않고 관용구를 복제한다(정책 16 최소 추상화).
    누락 방지는 `tests/unit/scripts/test_stdout_encoding_guard.py` 가 담당.
    """
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass  # 캡처된 stream 등 reconfigure 미지원 — 무시 / stream without reconfigure


def _git(args: list[str]) -> str:
    """git 호출 — 실패 시 빈 문자열(호출자가 판단). encoding 명시 의무(cp949 오디코딩 방지)."""
    try:
        r = subprocess.run(
            ["git", *args], cwd=_ROOT, capture_output=True, text=True,
            encoding="utf-8", errors="replace", check=False,
        )
        return r.stdout if r.returncode == 0 else ""
    except OSError:
        return ""


def boundary_commit(retro_filename: str) -> str | None:
    """회고 리포트가 **추가된** 커밋 = 범위 경계. 없으면 None.
    The commit that ADDED the retro report is the range boundary."""
    path = f"docs/reports/{retro_filename}"
    sha = _git(["log", "--diff-filter=A", "--format=%H", "-1", "--", path]).strip()
    return sha or None


def merged_prs(boundary: str, upper: str = _MAIN_REF) -> list[int]:
    """경계 이후 `upper`(기본 `origin/main`)까지의 squash-merge PR 번호 — **오름차순**.

    🔴 **호출 시점**에 센다. 사람이 적은 목록은 작성 시점에 고정된다.
    🔴 상한은 리터럴 `HEAD` 가 아니다(회고 2026-09-16 P0). 피처 브랜치에서 돌리면 HEAD 는 그
    브랜치 끝이라, 막 main 에 머지된 PR(#1684)이 빠지고 브랜치 커밋 제목의 Issue 번호
    `(#N)` 가 PR 로 세어진다. main 의 squash 제목 끝 `(#N)` 만 PR 번호다.
    Counted at call time. The upper bound is origin/main: a feature-branch HEAD drops PRs just
    merged to main and counts Issue numbers in branch commit subjects as PRs.
    """
    out = _git(["log", "--format=%s", f"{boundary}..{upper}"])
    return sorted({n for line in out.splitlines() if (n := pr_of_subject(line)) is not None})


# squash 머지 제목 끝의 `(#N)` — 정확히 그 꼴만. 종전 판정은 `(#4))` · `(# 4)` 도 4 로 읽었다(Grok 반증).
# `\d` 는 유니코드 숫자(`٤`)도 받고 `int()` 가 그것을 4 로 읽는다 — ASCII 숫자만 쓴다.
# The exact trailing `(#N)` of a squash subject, ASCII digits only (`\d` also takes `٤`, which int() reads as 4).
_PR_SUFFIX = re.compile(r"\(#([0-9]+)\)$")


def pr_of_subject(subject: str) -> int | None:
    """커밋 제목 끝의 `(#N)` → N, 그 꼴이 아니면 None (끝 공백은 무시)."""
    m = _PR_SUFFIX.search(subject.rstrip())
    return int(m.group(1)) if m else None


# 원장 인용 — squash 제목의 «원장 #N»(끝의 `(#N)` 은 PR 번호라 다르다). 원장 수정 PR 이 제목에 그 원장을 적는 것은
# 이 리포의 관행이지 가드가 아니다 — 적지 않은 수정 PR 은 새 일로 세어진다.
# A ledger citation in a squash subject (a repo convention, not enforced); the trailing `(#N)` is the PR number.
_LEDGER_CITE = re.compile(r"원장 #([0-9]+)")


def ledger_of_subject(subject: str) -> int | None:
    """제목이 인용한 원장 번호 — 없으면 None."""
    m = _LEDGER_CITE.search(subject)
    return int(m.group(1)) if m else None


def ledger_fix_prs(scan_from: str, upper: str) -> dict[int, int]:
    """창 안 squash 머지 중 제목이 원장을 인용한 PR → 그 원장 번호.

    결정 #1917-4: 착수 신호는 열린 원장이 인용하는 수정 PR 을 빼고 센다 — 원장 작업 중에는 새 일만 센다.
    신호는 네트워크를 쓰지 않아 제목만 본다. 인용한 원장이 정말 열려 있는지는 온라인 실행(`ledger_not_open`)이 잰다.
    PRs in the window whose subject cites a ledger, mapped to that ledger.
    """
    out = _git(["log", "--format=%s", f"{scan_from}..{upper}"])
    cited = {}
    for line in out.splitlines():
        pr, ledger = pr_of_subject(line), ledger_of_subject(line)
        if pr is not None and ledger is not None:
            cited[pr] = ledger
    return cited


def open_ledgers() -> set[int] | None:
    """열린 `[WBS]` 원장 번호 — gh 를 못 쓰거나 목록이 상한에 닿으면(잘렸을 수 있다) None."""
    rows = _gh_json(["issue", "list", "--state", "open", "--search", "WBS in:title",
                     "--json", "number", "--limit", str(_LEDGER_LIMIT)])
    if not isinstance(rows, list) or len(rows) >= _LEDGER_LIMIT:
        return None
    numbers = {row.get("number") for row in rows if isinstance(row, dict)}
    return {n for n in numbers if isinstance(n, int)}


def unowned_branches() -> list[str] | None:
    """열린 PR 이 없는 원격 브랜치 이름(main 제외) — 한쪽이라도 못 읽으면 None(«안 쟀다»).

    봇이나 세션이 PR 없이 남긴 일은 PR 목록에도 원장에도 없다. fork PR 의 브랜치 이름은 이 저장소의 것이 아니라 뺀다.
    Remote branches without an open PR; None when either side is unreadable. Fork PR heads are not our branches.
    """
    heads = _gh_json(["api", f"repos/{{owner}}/{{repo}}/branches?per_page={_BRANCH_LIMIT}"])
    rows = _gh_json(["pr", "list", "--state", "open", "--limit", str(_GH_LIMIT),
                     "--json", "headRefName,isCrossRepository"])
    if not isinstance(heads, list) or len(heads) >= _BRANCH_LIMIT:
        return None
    if not isinstance(rows, list) or len(rows) >= _GH_LIMIT:
        return None
    # 🔴 꼴이 깨진 행이 하나라도 있으면 그 행만 버리지 않는다 / one malformed row voids the whole reading
    if not all(isinstance(head, dict) and isinstance(head.get("name"), str) for head in heads):
        return None
    if not all(isinstance(row, dict) and isinstance(row.get("headRefName"), str)
               and isinstance(row.get("isCrossRepository"), bool) for row in rows):
        return None
    names = {head["name"] for head in heads}
    owned = {row["headRefName"] for row in rows if not row["isCrossRepository"]}
    # 원격에는 늘 main 이 있다 — 없으면 목록을 못 읽은 것이다 / the remote always has main; without it the list is unreadable
    return sorted(names - owned - {"main"}) if "main" in names else None


def _gh_json(args: list[str]) -> object | None:
    """gh 호출 — 부재·실패·비JSON 이면 None. 호출자는 그것을 «안 쟀음» 으로 다룬다."""
    try:
        r = subprocess.run(
            ["gh", *args], cwd=_ROOT, capture_output=True, text=True,
            encoding="utf-8", errors="replace", check=False, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return None


def commit_time(ref: str) -> str | None:
    """커밋 시각(ISO 8601, 오프셋 포함) — 해석 실패면 None."""
    t = _git(["log", "-1", "--format=%cI", ref]).strip()
    return t or None


def _parse_iso(text: str) -> dt.datetime | None:
    """ISO 8601 시각을 UTC 기준 aware datetime 으로 — 해석 실패면 None.

    git 의 `%cI` 는 `+09:00` 같은 오프셋을, GitHub 의 `mergedAt` 은 `Z` 를 쓴다.
    오프셋이 없으면 UTC 로 본다.
    """
    try:
        t = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def fetch_main() -> bool:
    """`git fetch origin main` — 성공했는지만 돌려준다. 네트워크·원격이 없으면 False."""
    try:
        r = subprocess.run(
            ["git", "fetch", "--quiet", "origin", "main"], cwd=_ROOT, capture_output=True,
            text=True, encoding="utf-8", errors="replace", check=False, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


_HEAD_SHA = re.compile(r"\bhead\b[^0-9a-f]{0,12}([0-9a-f]{7,40})\b", re.I)


def report_head(retro_filename: str) -> str | None:
    """리포트가 기록한 «분석 종료 시점 HEAD» SHA — 해석되는 것만 돌려준다.

    🔴 경계 갭(#1564·#1567 이 어느 창에도 없던 사건)은 이것 없이는 **원리적으로** 못 닫는다.
    경계 커밋은 리포트가 «머지된» 시점이고, 회고의 분석은 그보다 앞에서 끝난다. 그 사이
    머지분을 가리려면 회고가 본 HEAD 를 리포트가 스스로 적어 두는 수밖에 없다.

    옛 리포트는 이 값이 없거나(미기재) squash 로 SHA 가 소멸해 해석되지 않는다 —
    그때는 None 을 돌려 호출자가 「이 축은 안 쟀다」로 다루게 한다. 날짜로 근사하지 않는다:
    실측상 리포트 날짜로 자르면 직전 창 말미가 3~7건 겹쳐 들어와 «정밀한 척» 이 된다.

    The boundary commit is when the report MERGED; the analysis ended earlier. Only a
    head SHA recorded by the report itself can close that gap — otherwise report it unmeasured.
    """
    path = _REPORTS / retro_filename
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines()[:40]:
        m = _HEAD_SHA.search(line)
        if m and resolve_ref(m.group(1)):
            return m.group(1)
    return None


def github_merged_prs(since_iso: str, seen_upto: str | None = None) -> list[int] | None:
    """창 시작 시각(`since_iso`) **뒤에** 머지된 모든 PR 번호 — gh 를 못 쓰면 None.

    🔴 `seen_upto`(스캔 기점)를 주면 머지 커밋이 그 커밋이거나 그 조상인 PR 은 뺀다 — 직전 창이 봤다.
    GitHub 의 `mergedAt` 은 머지 커밋의 커밋 시각보다 늦을 수 있어, 시각만으로는 직전 분석 head 를 만든
    PR(#1938)이 다음 창에 다시 들어왔다(원장 #1963 P1-10 · P2-8). 머지 커밋을 모르면(stacked · 여기 없는
    커밋) 그대로 센다.

    🔴 base 로 거르지 않는다(회고 2026-09-16 P0). 예전 판정식 `baseRefName != "main"` 은
    base=main 인 PR 이 git log 에서 빠지는 경우(상한이 main 이 아니었다 · 원격 ref 가 낡았다)를
    원리적으로 못 봤다. git log 산출과의 **차집합**이 곧 «git log 가 못 본 것» 이다 —
    stacked PR(부모의 squash 하나로 접혀 main 제목에 `(#N)` 을 남기지 않는다)도, base=main
    탈출도 같은 식에 걸린다.

    🔴 창은 날짜가 아니라 **시각**으로 자른다. 날짜로 자르면 직전 창 말미가 겹쳐 들어오고
    (실측 3~7건), 그 과포함을 PR 번호 하한으로 막던 우회는 Grok 이 반증한 설계였다
    (회고 2026-09-16 P2-15). 검색어의 날짜는 후보를 줄이는 값싼 필터일 뿐 판정식이 아니다.

    🔴 커밋 **본문** 파싱은 처방이 아니다 — 본문의 `(#N)` 대다수가 Issue 번호라 정밀도가
    3/10 이었다(GitHub 은 Issue 와 PR 이 번호 공간을 공유한다).

    Every PR merged after the window start, regardless of base; the window is a timestamp,
    and the search date only narrows the query.
    """
    start = _parse_iso(since_iso)
    if start is None:
        return None
    # 검색 날짜는 UTC 기준 하루 앞 — 오프셋 차이로 창 앞쪽을 잘라 먹지 않게 한다.
    # Search one UTC day earlier so a timezone offset never trims the window's start.
    day = (start.astimezone(dt.timezone.utc).date() - dt.timedelta(days=1)).isoformat()
    rows = _gh_json([
        "pr", "list", "--state", "merged", "--limit", str(_GH_LIMIT),
        "--search", f"merged:>={day}", "--json", "number,mergedAt,mergeCommit",
    ])
    # 🔴 상한에 닿은 목록은 잘렸을 수 있다 — 일부만 보고 「차집합 0」을 말하지 않는다(Grok 반증).
    # A list that reached the limit may be truncated — report the axis unmeasured instead.
    if not isinstance(rows, list) or len(rows) >= _GH_LIMIT:
        return None
    out = []
    for row in rows:
        merged_at = row.get("mergedAt") if isinstance(row, dict) else None
        number = row.get("number") if isinstance(row, dict) else None
        t = _parse_iso(merged_at) if isinstance(merged_at, str) else None
        if not isinstance(number, int) or t is None:
            # 🔴 형식이 깨진 행을 조용히 버리면 이 축이 일부만 본다 — 축 전체를 «안 쟀다» 로.
            # A malformed row means the gh contract broke — do not silently narrow the axis.
            return None
        merge = row.get("mergeCommit")
        oid = merge.get("oid") if isinstance(merge, dict) else None
        if seen_upto and isinstance(oid, str) and on_main(oid, seen_upto):
            continue  # 직전 창이 본 머지 / already inside the previous window
        if t > start:
            out.append(number)
    return sorted(set(out))


def _refuted_share(counts: dict[str, int]) -> float | None:
    total = sum(counts.values())
    return round(sum(counts.get(v, 0) for v in _REFUTING) / total, 3) if total else None


def _verdicts_by_source(body: str) -> list[tuple[str, str]]:
    """(출처, 판정) 줄 — 판정은 바로 앞 `session` 줄의 출처를 한 번만 물려받는다 / each verdict takes the session above it once."""
    out, source = [], "other"
    for line in strip_html_comments(body or "").splitlines():
        if _SESSION.match(line):
            source = next((name for name, shape in _SESSION_KINDS if shape.match(line)), "other")
        elif m := _VERDICT.match(line):
            out.append((source, m.group(1).upper()))
            source = "other"
    return out


def tally_verdicts(bodies: list[str]) -> dict:
    """PR 본문들의 claim-review 판정 줄을 센다 — 반증률 = 반박 쪽 / 전체 판정(판정 줄이 없으면 None).

    가드와 같은 하드닝: HTML 주석 안의 줄은 렌더에서 안 보이므로 세지 않는다.
    Count claim-review verdict lines; comment-hidden lines are skipped like the guard does.
    """
    counts: dict[str, int] = {}
    sources: dict[str, dict[str, int]] = {"grok": {}, "workflow": {}, "other": {}}
    with_verdict = 0
    for body in bodies:
        found = _verdicts_by_source(body)
        with_verdict += bool(found)
        for source, verdict in found:
            counts[verdict] = counts.get(verdict, 0) + 1
            sources[source][verdict] = sources[source].get(verdict, 0) + 1
    return {
        "prs": len(bodies),
        "prs_with_verdict": with_verdict,
        "verdicts": dict(sorted(counts.items())),
        "refuted_share": _refuted_share(counts),
        "by_source": {name: {"verdicts": sum(own.values()), "refuted_share": _refuted_share(own)}
                      for name, own in sources.items()},
    }


def claim_review_tally(since_iso: str, prs: list[int]) -> dict | None:
    """창 안 PR 본문의 claim-review 판정 집계 — gh 를 못 쓰거나 목록이 상한에 닿으면 None(«안 쟀다»).

    🔴 범위 축이 아니다 — None 이어도 PR 목록을 가리지 않으므로 `unmeasured` 에 싣지 않는다.
    Verdict tally for the window's PR bodies; None when GitHub is unreadable or the list may be truncated.
    """
    start = _parse_iso(since_iso)
    if start is None:
        return None
    day = (start.astimezone(dt.timezone.utc).date() - dt.timedelta(days=1)).isoformat()
    rows = _gh_json([
        "pr", "list", "--state", "merged", "--limit", str(_GH_LIMIT),
        "--search", f"merged:>={day}", "--json", "number,body",
    ])
    if not isinstance(rows, list) or len(rows) >= _GH_LIMIT:
        return None
    window = set(prs)
    return tally_verdicts([str(row.get("body") or "") for row in rows
                           if isinstance(row, dict) and row.get("number") in window])


def resolve_ref(ref: str) -> str | None:
    """ref 를 커밋 SHA 로 해석 — 존재하지 않으면 None (조용히 넘기지 않는다)."""
    sha = _git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"]).strip()
    return sha or None


def transcript_retention_days() -> int:
    """대화 기록 보존 일수 — `~/.claude/settings.json` 의 `cleanupPeriodDays`, 없거나 이상하면 기본 30.

    Transcript retention in days: `cleanupPeriodDays` from the Claude settings file, else 30.
    """
    try:
        data = json.loads((Path.home() / ".claude" / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _DEFAULT_RETENTION_DAYS
    days = data.get("cleanupPeriodDays") if isinstance(data, dict) else None
    # bool 은 int 의 하위형이라 따로 막는다 / bool is an int subtype — reject it explicitly.
    if isinstance(days, int) and not isinstance(days, bool) and days > 0:
        return days
    return _DEFAULT_RETENTION_DAYS


def _stamps(lines: list[bytes]) -> list[dt.datetime]:
    """기록 줄들의 `timestamp` — 못 읽는 줄은 건너뛴다 / timestamps of the record lines; unreadable ones are skipped."""
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        stamp = row.get("timestamp") if isinstance(row, dict) else None
        when = _parse_iso(stamp) if isinstance(stamp, str) else None
        if when is not None:
            out.append(when)
    return out


def _record_span(path: Path) -> tuple[dt.datetime, dt.datetime] | None:
    """세션 기록 파일 하나의 첫 · 마지막 시각 — 양 끝 조각만 읽는다(파일이 수백 MB 다). 마지막은 파일 시각으로 재지 않는다
    (옮기면 바뀐다). 시각을 못 읽으면 None.
    First and last timestamps, reading only both ends of the file; None when neither end has one."""
    try:
        with path.open("rb") as handle:
            head = handle.read(_RECORD_EDGE_BYTES)
            size = handle.seek(0, 2)
            handle.seek(max(0, size - _RECORD_EDGE_BYTES))
            tail = handle.read()
    except OSError:
        return None
    first, last = _stamps(head.split(b"\n")), _stamps(tail.split(b"\n"))
    known = first + last
    return (min(known), max(known)) if known else None


def session_spans() -> list[tuple[dt.datetime, dt.datetime]]:
    """이 PC 에 남은 이 저장소 세션 기록의 구간 — 주 체크아웃, 등록된 워크트리, 지워진 워크트리(`<주 체크아웃>-wt…` ·
    `.claude/worktrees/…`). 그 밖에 이름만 이어지는 폴더는 다른 저장소일 수 있어 세지 않는다.
    Spans of this repository's session records on this PC: the main checkout, registered worktrees, and removed
    ones under the two known places. A folder that merely continues the name may be another project."""
    listed = [line.removeprefix("worktree ").strip() for line in _git(["worktree", "list", "--porcelain"]).splitlines()
              if line.startswith("worktree ")]
    # Claude Code 는 작업 경로의 글자 · 숫자가 아닌 것을 `-` 로 바꿔 폴더 이름으로 쓴다
    # Claude Code names the folder after the working path, with every non-alphanumeric turned into `-`.
    known = [re.sub(r"[^A-Za-z0-9]", "-", str(Path(path).resolve())).lower() for path in listed or [str(_ROOT)]]
    removed = (f"{known[0]}-wt-", f"{known[0]}--claude-worktrees-")
    try:
        folders = [p for p in (Path.home() / ".claude" / "projects").iterdir()
                   if p.name.lower() in known or p.name.lower().startswith(removed)]
        files = [f for folder in folders for f in folder.glob("*.jsonl")]
    except OSError:
        return []
    return [span for f in files if (span := _record_span(f)) is not None]


def _covered(when: dt.datetime | None, spans: list[tuple[dt.datetime, dt.datetime]]) -> bool:
    return when is not None and any(start <= when <= end for start, end in spans)


def _merged_at(number: int) -> dt.datetime | None:
    """GitHub 이 아는 그 PR 의 머지 시각 — 못 읽으면 None. / Merge time as GitHub knows it, or None."""
    row = _gh_json(["pr", "view", str(number), "--json", "mergedAt"])
    stamp = row.get("mergedAt") if isinstance(row, dict) else None
    return _parse_iso(stamp) if isinstance(stamp, str) else None


def prs_without_records(scan_from: str, upper: str, spans: list[tuple[dt.datetime, dt.datetime]]) -> list[int]:
    """창 안 squash 머지 중 그 시각을 덮는 세션 기록이 이 PC 에 없는 PR — 다른 PC 에서 한 일이면 여기 든다.
    PRs whose merge time no local session record spans, e.g. work done on another machine."""
    nums = set()
    for row in _git(["log", "--format=%cI%x09%s", f"{scan_from}..{upper}"]).splitlines():
        stamp, _, subject = row.partition("\t")
        when, number = _parse_iso(stamp), pr_of_subject(subject)
        if when is not None and number is not None and not _covered(when, spans):
            nums.add(number)
    return sorted(nums)


def prs_merged_before(scan_from: str, upper: str, cutoff: dt.datetime) -> list[int]:
    """창 안 squash 머지 중 커밋 시각이 `cutoff` 보다 앞선 PR 번호 — 오름차순.

    그 세션 기록은 보존 기간 밖이라 지워졌을 수 있다(긴 세션이 뒤에도 이어졌으면 남는다 — 그래서
    «지워졌다» 가 아니라 «안 쟀다» 로 넘긴다). 제목 끝 `(#N)` 만 PR 번호다(`merged_prs` 와 같다).
    PRs in the window merged before the cutoff — their session records may be gone.
    """
    out = _git(["log", "--format=%cI%x09%s", f"{scan_from}..{upper}"])
    nums = set()
    for row in out.splitlines():
        stamp, _, subject = row.partition("\t")
        when = _parse_iso(stamp)
        if when is not None and when < cutoff and (n := pr_of_subject(subject)) is not None:
            nums.add(n)
    return sorted(nums)


def on_main(sha: str, upper: str) -> bool:
    """`sha` 가 `upper`(main) 의 조상인가.

    🔴 «해석된다» 는 «main 위에 있다» 가 아니다. squash 로 접힌 PR 브랜치 끝은 그 브랜치를 받았던
    클론에서는 해석되지만 main 의 조상이 아니다 — 거기서 세면 `git log sha..main` 이 갈라진 지점부터
    main 을 다시 세어 그 PR 을 두 회고에 넣는다(11-06 회고가 #1684 를 그렇게 겹쳤다).
    A resolvable SHA is not necessarily on main: a squashed branch tip resolves in the clone that
    fetched it, yet counting from it re-counts main from the fork point.
    """
    try:
        r = subprocess.run(
            ["git", "merge-base", "--is-ancestor", sha, upper], cwd=_ROOT, capture_output=True,
            text=True, encoding="utf-8", errors="replace", check=False,
        )
    except OSError:
        return False
    return r.returncode == 0


def merge_commit_of_branch_tip(sha: str) -> tuple[str, int | None] | None:
    """main 밖 SHA 가 어느 PR 의 «마지막» head 였으면 그 PR 의 `(머지 커밋, 번호)` — 못 찾으면 None.

    직전 회고는 그 PR 의 브랜치 끝까지 읽었으므로 그 PR 은 이미 봤다. main 에서는 그 PR 의 squash
    커밋이 같은 자리다 — 거기서부터 세면 그 PR 은 빠지고 그 뒤 머지분은 들어온다. PR 의 마지막 head 가
    그 SHA 가 아니면(회고 뒤에 커밋이 더 붙었다) 옮기지 않는다 — 그 뒤 커밋을 «봤다» 로 셀 수는 없다.
    Map a squashed branch tip to its PR's merge commit and number, only when it was the PR's final head.
    """
    full = resolve_ref(sha)
    rows = _gh_json(["api", f"repos/{{owner}}/{{repo}}/commits/{full or sha}/pulls"])
    if not isinstance(rows, list):
        return None
    for row in rows:
        if not isinstance(row, dict):
            continue
        head = (row.get("head") or {}).get("sha") if isinstance(row.get("head"), dict) else None
        merged = row.get("merge_commit_sha")
        if row.get("merged_at") and isinstance(merged, str) and head and full and head == full:
            return merged, row.get("number")
    return None


def compute(since: str | None = None, fetched: bool = False, offline: bool = False) -> dict:
    """범위 산출 결과 dict — 실패도 사유와 함께 담는다.

    `fetched` 는 호출자가 직전에 `origin/main` 을 받았는지다. 받지 않았으면 원격 ref 가
    낡았을 수 있어 `unmeasured` 에 `origin-main-not-fetched` 를 싣는다.

    앵커는 두 가지이고 **리포트가 정본**이다:

    - `anchor="report"` : `docs/reports/` 의 최신 정식 회고 → 그 파일을 **추가한** 커밋이 경계.
    - `anchor="explicit"`: 리포트가 없을 때 호출자가 준 `since` 가 경계.

    🔴 **경계를 지어내지 않는다.** 리포트도 `since` 도 없으면 `ok:false` 다 —
    다만 사유에 다음 행동(`--since`)을 담는다. 종전 사유는 「정식 회고 리포트 없음」 한 줄이라
    거기서 할 수 있는 것이 없었고, 그 상태로 **3개월**이 지났다(리포트는 2026-05-25 `#643`
    에서 아카이브됐다). 그 사이 회고는 계속 돌았으므로 스킬 1단계 「범위는 기계에서 얻는다 ·
    손 조립 금지」가 원리적으로 불가능했다 — 이 함수가 그 구멍이었다.

    🔴 `since` 는 **우회가 아니다**. 경계 하나만 사람이 주고 PR 목록은 여전히 기계가 센다.
    Two anchors; the report wins. Never invents a boundary — an absent one stays ok:false,
    but the reason now carries the next action.
    """
    newest = None
    if _REPORTS.is_dir():
        newest = newest_retro(
            [p.name for p in _REPORTS.glob("*.md") if _RETRO_NAME.match(p.name)]
        )

    if newest:
        boundary = boundary_commit(newest)
        if not boundary:
            return {"ok": False, "reason": f"경계 커밋 판정 실패 / no add-commit for {newest}"}
        anchor = "report"
    elif since:
        boundary = resolve_ref(since)
        if not boundary:
            return {
                "ok": False,
                "reason": f"--since 해석 실패: {since!r} 는 이 저장소의 커밋이 아니다",
            }
        anchor = "explicit"
    else:
        return {
            "ok": False,
            "reason": (
                "정식 회고 리포트 없음 — `docs/reports/*-retrospective.md` 가 0건이다. "
                "직전 회고 경계를 알면 `--since <sha|tag>` 로 주면 그 뒤는 기계가 센다. "
                "새 회고를 마쳤다면 스킬 3단계대로 리포트를 써서 다음부터 자동 앵커가 되게 할 것."
            ),
        }

    unmeasured: list[str] = []

    # 🔴 상한 축 — 범위는 `origin/main` 까지 센다(회고 2026-09-16 P0). 원격 ref 가 없으면 HEAD 로
    #    세되 그 사실을 넘기고, 받지 않은 ref 는 낡았을 수 있다고 넘긴다.
    main_sha = resolve_ref(_MAIN_REF)
    upper = _MAIN_REF if main_sha else "HEAD"
    if not main_sha:
        unmeasured.append("origin-main-absent")
    elif not fetched:
        unmeasured.append("origin-main-not-fetched")
    # 🔴 HEAD 축 — 회고가 읽는 작업 트리가 main 끝과 다르면 미머지 커밋이나 아직 안 받은 머지가
    #    PR 목록 밖에 있다. 이것을 「일치한다」로 인쇄한 것이 P0 의 두 번째 기전이었다.
    if main_sha and resolve_ref("HEAD") != main_sha:
        unmeasured.append("head-not-main")

    # 🔴 경계 갭 축 — 리포트가 «분석 종료 HEAD» 를 적어 뒀으면 거기서부터 센다.
    #    경계 커밋은 리포트가 머지된 시점이라 그 사이 머지분이 어느 창에도 없었다(P1).
    #    적혀 있지 않으면 근사하지 않고 「안 쟀다」로 넘긴다.
    # 🔴 그 HEAD 가 main 위가 아니면(squash 된 브랜치 끝) 그대로 쓰지 않는다 — 그 PR 의 머지 커밋으로
    #    옮기거나, 못 옮기면 경계에서 세고 두 축을 «안 쟀다» 로 넘긴다.
    scan_from, scan_from_kind = boundary, "boundary"
    # 기점 뒤에 있지만 직전 회고가 본 것 — 그 회고의 PR 과, 회고 브랜치에만 머지된 PR(머지 커밋이 `seen_upto` 의 조상).
    # After the start, yet read by the previous retro: its own PR, and PRs merged only into its branch.
    seen: set[int | None] = set()
    seen_upto: str | None = None
    if newest and (rh := report_head(newest)):
        if on_main(rh, upper):
            scan_from, scan_from_kind = rh, "report-head"
        elif not offline and (own := merge_commit_of_branch_tip(rh)) and on_main(own[0], upper):
            merged, number = own
            scan_from, scan_from_kind = merged, "report-head-pr-merge"
            # 🔴 브랜치가 갈라진 뒤 그 squash 전에 main 에 들어온 PR 은 회고가 본 트리에 없다. 있으면 갈라진 지점부터
            #    세고 그 PR 만 뺀다 — 직전 회고가 main 에서 이미 센 것과 겹칠 수는 있어도 조용히 빠지지 않는다.
            # PRs merged between the fork and the squash were not in the tree the retro read: count from the fork
            # point and leave out only the retro's own PR. An overlap is possible; a silent gap is not.
            fork = _git(["merge-base", rh, upper]).strip()
            if fork and fork != resolve_ref(f"{merged}^"):
                scan_from, scan_from_kind = fork, "report-head-fork-point"
                seen, seen_upto = {number}, rh
        else:
            unmeasured += ["report-head-not-on-main", "report-merge-gap"]
    elif anchor == "report":
        unmeasured.append("report-merge-gap")

    prs_git = [n for n in merged_prs(scan_from, upper) if n not in seen]

    # 🔴 기록 보존 축 — 창 안에서 대화 기록 보존 기간보다 먼저 머지된 PR 은 그 세션의 사용자 발화 · 승인 ·
    #    운영 행위를 원본으로 대조할 수 없다. 11-06 회고는 109 PR 중 34건이 그랬는데 `unmeasured: []` 였다.
    #    Records axis: PRs merged before the retention cutoff can't be checked against their transcripts.
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=transcript_retention_days())
    expired = set(prs_merged_before(scan_from, upper, cutoff)) - seen
    # 보존 기간 안이어도 다른 PC 에서 한 일은 여기 기록이 없다 / within retention, yet recorded on another machine
    spans = session_spans()
    missing = set(prs_without_records(scan_from, upper, spans)) - seen

    # 🔴 GitHub 대조 축 — 스캔 기점 커밋 시각 뒤에 머지된 PR 전체와 git log 산출의 차집합.
    #    stacked PR 도 base=main 탈출도 이 식 하나에 걸린다.
    since_iso = commit_time(scan_from)
    # `offline` 이면 GitHub 을 부르지 않는다 — 세션 시작 신호가 네트워크로 세션을 막지 않게.
    # Offline skips GitHub so the session-start signal never waits on the network.
    gh_nums = github_merged_prs(since_iso, seen_upto=seen_upto or scan_from) if since_iso and not offline else None

    if gh_nums is None:
        prs, gh_only = prs_git, []
        gh_checked = False
        # 🔴 「안 쟀음」은 「통과」가 아니다 — 이 축이 비었다는 사실을 소비자에게 넘긴다.
        unmeasured.append("github-cross-check")
    else:
        gh_only = sorted(set(gh_nums) - set(prs_git) - seen)
        prs = sorted(set(prs_git) | set(gh_only))
        gh_checked = True
    # main 제목에 없는 PR 은 GitHub 의 머지 시각으로 잰다 / PRs absent from main's subjects are timed by GitHub
    for number in gh_only:
        merged_at = _merged_at(number)
        if merged_at is not None and merged_at < cutoff:
            expired.add(number)
        elif not _covered(merged_at, spans):
            missing.add(number)
    records_expired, records_missing = sorted(expired), sorted(missing - expired)
    if records_expired:
        unmeasured.append("records-older-than-retention")
    if records_missing:
        unmeasured.append("records-not-on-this-pc")

    # 착수 신호의 셈 — 원장 수정 PR 을 뺀다(결정 #1917-4). 회고 범위(`prs`)에서는 빼지 않는다.
    # The start signal's count leaves out ledger-fix PRs; the retro scope keeps them.
    cited = ledger_fix_prs(scan_from, upper)
    ledger_fixes = sorted(n for n in prs if n in cited)
    # 신호가 뺀 원장이 정말 열린 `[WBS]` 인지 — 신호는 제목만 보므로 여기서 잰다. None = 안 쟀다.
    # 🔴 범위 축이 아니다 — None 이어도 PR 목록을 가리지 않으므로 `unmeasured` 에 싣지 않는다(claim_review 와 같다).
    # Whether each ledger the signal left out is an open [WBS] issue; None = unmeasured (not a scope axis).
    if not ledger_fixes:
        ledger_not_open: list[int] | None = []
    elif offline or (opened := open_ledgers()) is None:
        ledger_not_open = None
    else:
        ledger_not_open = sorted({cited[n] for n in ledger_fixes} - opened)

    head = _git(["rev-parse", "--short", "HEAD"]).strip()
    return {
        "ok": True,
        "anchor": anchor,
        "prev_retro": newest,
        "boundary": boundary[:7],
        # 🔴 PR 목록을 센 실제 기점 — `boundary..head` 로 diff 를 재면 기점과 경계 사이 머지분이 빠진다.
        # The commit the PR list was counted from; diffing from `boundary` drops what lies between.
        "scan_from": scan_from[:8],
        "scan_from_kind": scan_from_kind,
        "head": head,
        "main_head": main_sha[:8] if main_sha else None,
        "pr_count": len(prs),
        "prs": prs,
        "range": f"#{prs[0]}~#{prs[-1]}" if prs else "(없음)",
        # 🔴 아래 셋은 소비자가 «읽어야» 의미가 있다. 워크플로 SCOPE_SCHEMA 가 이 이름을
        #    요구하도록 배선돼 있고, 그 배선을 지우면 누락이 다시 조용해진다.
        "gh_checked": gh_checked,
        "gh_only": gh_only,
        "unmeasured": unmeasured,
        # 세션 기록 보존 기간보다 먼저 머지된 창 안 PR — 원본 대조를 «안 쟀다».
        # PRs in the window merged before the transcript-retention cutoff.
        "records_expired_prs": records_expired,
        # 그 머지 시각을 덮는 세션 기록이 이 PC 에 없는 PR / PRs no local session record spans
        "records_missing_prs": records_missing,
        # 착수 신호가 센 수와 뺀 원장 수정 PR · 그중 열린 원장이 아닌 인용(None = 안 쟀다).
        # The start signal's count, the ledger-fix PRs it left out, and cited ledgers that are not open.
        "signal_count": len(prs) - len(ledger_fixes),
        "ledger_fix_prs": ledger_fixes,
        "ledger_not_open": ledger_not_open,
        # 창의 claim-review 반증률 — 리포트 ROI 표가 옮긴다. None = 안 쟀다(범위 축 아님).
        # The window's claim-review refutation share for the report's ROI table; None = not measured.
        "claim_review": claim_review_tally(since_iso, prs) if since_iso and not offline else None,
        # 열린 PR 이 없는 원격 브랜치 — 회고가 원장과 대조한다. None = 안 쟀다(범위 축 아님).
        # Remote branches no open PR owns, to be checked against the ledgers; None = not measured.
        "unowned_branches": None if offline else unowned_branches(),
    }


def _signal() -> int:
    """회고 착수 신호 — 창이 `RETRO_THRESHOLD` 이상이면 한 줄, 미만이면 아무것도 내지 않는다.

    세션 시작 훅이라 늘 0 으로 끝난다(막으면 세션 자체가 막힌다). 네트워크(fetch · gh)는 쓰지 않는다 —
    마지막으로 받은 `origin/main` 기준이다. 못 재면 조용히 넘기지 않고 «못 쟀다» 한 줄 — 0줄은 «창이
    작다» 와 구별되지 않는다.
    Session-start signal: one line at or above the threshold, nothing below; always exit 0, no network.
    """
    try:
        r = compute(fetched=False, offline=True)
    except Exception as exc:  # pylint: disable=broad-exception-caught  # 훅은 세션을 막지 않는다
        print(f"⚠️ 회고 착수 신호를 못 쟀다 — {type(exc).__name__}: {exc}")
        return 0
    if not r.get("ok"):
        print(f"⚠️ 회고 착수 신호를 못 쟀다 — {r.get('reason')}")
        return 0
    if r["signal_count"] >= RETRO_THRESHOLD:
        print(f"🔔 회고 착수 신호: 직전 정식 회고({r['prev_retro'] or '명시 경계'}) 뒤 새 일 머지 {r['signal_count']} PR"
              f" ≥ 임계 {RETRO_THRESHOLD} PR(원장 수정 {len(r['ledger_fix_prs'])} PR 은 뺐다)"
              " — `py -3 scripts/retro_scope.py` 로 범위를 다시 잰 뒤 회고 스킬을 띄울 때다 (사용자에게 알린다)")
    return 0


def main() -> int:
    """CLI 진입점 — 사람이 읽는 요약 또는 `--json` 출력."""
    _make_stdout_safe()
    ap = argparse.ArgumentParser(description="회고 범위 기계 산출 / compute retro scope")
    ap.add_argument("--json", action="store_true", help="JSON 출력 (워크플로 args 용)")
    ap.add_argument(
        "--since", metavar="REF",
        help="리포트가 없을 때의 경계 커밋/태그. 리포트가 있으면 그쪽이 정본이다.",
    )
    ap.add_argument(
        "--no-fetch", action="store_true",
        help="`git fetch origin main` 을 건너뛴다(오프라인·테스트). 결과에 그 사실이 남는다.",
    )
    ap.add_argument(
        "--signal", action="store_true",
        help="세션 시작 훅용 — 네트워크 없이 재고, 창이 임계 이상일 때만 한 줄. 늘 종료 0.",
    )
    args = ap.parse_args()

    if args.signal:
        return _signal()

    # 🔴 범위 상한이 origin/main 이므로 먼저 받는다 — 낡은 ref 는 막 머지된 PR 을 놓친다.
    r = compute(since=args.since, fetched=False if args.no_fetch else fetch_main())
    if args.json:
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1

    if not r["ok"]:
        print(f"❌ 범위 산출 실패: {r['reason']}")
        return 1
    print("회고 범위 (기계 산출 — 손으로 적지 말 것)")
    if r["anchor"] == "report":
        print(f"  직전 정식 회고 : {r['prev_retro']}")
    else:
        # 🔴 어떤 앵커였는지 숨기지 않는다 — 명시 경계는 사람이 준 값이라 신뢰 등급이 다르다.
        print("  직전 정식 회고 : (없음) — `--since` 로 준 명시 경계를 썼다")
    print(f"  경계 커밋      : {r['boundary']}  → origin/main {r['main_head'] or '(없음)'}")
    print(f"  스캔 기점      : {r['scan_from']} ({r['scan_from_kind']}) — diff 는 여기서부터 잰다")
    print(f"  작업 트리 HEAD : {r['head']}")
    print(f"  머지 PR        : {r['pr_count']}건  {r['range']}")
    print(f"  전체           : {', '.join('#' + str(n) for n in r['prs'])}")
    print(f"  착수 신호 셈   : 새 일 {r['signal_count']}건 / 임계 {RETRO_THRESHOLD} — 원장 수정 "
          f"{len(r['ledger_fix_prs'])}건은 뺐다(결정 #1917-4 · 범위에서는 빼지 않는다 · GitHub 대조분은 신호가 못 본다)")
    if r["ledger_not_open"] is None:
        print("  열린 원장 대조 : 안 쟀다 — `gh` 를 쓸 수 없거나 목록이 상한에 닿았다")
    elif r["ledger_not_open"]:
        print(f"  🔴 열린 원장이 아닌 인용: {', '.join('#' + str(n) for n in r['ledger_not_open'])}"
              " — 신호가 그 수정 PR 까지 뺐다(결정은 «열린» 원장)")
    if r["gh_checked"]:
        if r["gh_only"]:
            print(f"  🔴 git log 가 못 본 것: {', '.join('#' + str(n) for n in r['gh_only'])}")
            print("     (stacked PR · base=main 탈출 · 리포트 머지 전 갭 — GitHub 대조로만 보인다)")
        else:
            print("  GitHub 대조    : 차집합 0 — git log 산출과 일치")
    else:
        print("  🔴 GitHub 대조 **미실행** — `gh` 를 쓸 수 없다. 이 축은 아무것도 검증하지 않았다")
        print("     (stacked PR 과 리포트 머지 전 갭은 git log 로 원리적으로 안 보인다)")
    if r["unmeasured"]:
        print(f"  🔴 안 잰 축     : {', '.join(r['unmeasured'])} — 「없다」가 아니라 「안 쟀다」")
    if r["records_expired_prs"]:
        print(f"  🔴 기록 보존 밖  : {', '.join('#' + str(n) for n in r['records_expired_prs'])}"
              " — 그 세션의 발화 · 승인을 원본으로 대조할 수 없다")
    if r["records_missing_prs"]:
        print(f"  🔴 이 PC 에 기록 없음: {', '.join('#' + str(n) for n in r['records_missing_prs'])}"
              " — 다른 PC 의 세션일 수 있다 · 본문과 커밋으로만 대조한다")
    tally = r["claim_review"]
    if tally is None:
        print("  claim-review   : 안 쟀다 — `gh` 를 쓸 수 없거나 목록이 상한에 닿았다")
    else:
        share = "판정 줄 없음" if tally["refuted_share"] is None else f"반증률 {tally['refuted_share']:.0%}"
        print(f"  claim-review   : {share} — {tally['verdicts']} (판정이 있는 PR {tally['prs_with_verdict']}"
              f" / {tally['prs']})")
        for name, own in tally["by_source"].items():
            if own["verdicts"]:
                print(f"    · {name:<8} : 판정 {own['verdicts']} · 반증률 {own['refuted_share']:.0%}")
    unowned = r["unowned_branches"]
    print("  PR 없는 브랜치 : " + ("안 쟀다 — 원격이나 `gh` 를 읽지 못했다" if unowned is None else
                              f"{len(unowned)}개 {', '.join(unowned)} — 원장에 있는지 대조한다" if unowned else "0개"))
    print()
    print("🔴 회고 착수 **직전에** 다시 실행할 것 — 그 사이 머지분이 빠지는 것이 P0 의 기전이었다.")
    if r["anchor"] == "explicit":
        print("🔴 이번 범위의 경계는 **사람이 준 값**이다. 회고를 마치면 스킬 3단계대로")
        print("   `docs/reports/YYYY-MM-DD-retrospective.md` 를 써서 다음부터 자동 앵커가 되게 할 것.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
