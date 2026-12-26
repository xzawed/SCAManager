"""머지 커밋의 운영 배포를 상태와 로그까지 확인한다 — 읽기만 한다(원장 #1963 N05 P1-17 · P2-48).
Verify a merge commit's production deploy by its status and its logs; read-only (ledger #1963 N05 P1-17 · P2-48).

    py -3 scripts/verify_deploy.py <머지 커밋 40자리> [--watch]     # railway 가 링크된 폴더(주 체크아웃)에서

`--watch` 는 «아직»(5)인 동안 1분마다 다시 잰다 — 기다리는 고리를 따로 만들지 않는다.

위임 머지 뒤 상태(SUCCESS)만 보고 «배포까지 확인» 이라 보고한 일이 되풀이됐다 — 그래서 로그 읽기를 한 명령으로 묶는다.
  1. `railway deployment list` 에서 그 커밋(`meta.commitHash`)의 가장 새 배포를 찾는다. 진행 중이거나 아직 없으면 «아직»(5)
     — 다만 머지 뒤 `--wait-minutes`(기본 60분)가 지났으면 문제(1)다. 꽉 찬 목록에 없으면 밀려난 것이라 판정 불가(2).
     SKIPPED 는 사유와 함께(문서만 바뀐 머지는 배포하지 않으니 0), FAILED · CRASHED 는 문제(1). SUCCESS · REMOVED(뒤 배포로 바뀜)는 로그로 간다.
  2. 그 배포의 로그를 전체 id 로 `--lines 4000 --json` 받아 **모든 줄을 꼴로 나눈다** — 앱 줄(수준 · 로거) · uvicorn 접근 줄
     (상태 코드) · uvicorn INFO · alembic INFO · starlette 설정 경고 · Railway 컨테이너 줄. 2026-12-03 운영 배포 12개는 이 꼴만
     냈다. 분류 못 한 줄 · 앱 ERROR · CRITICAL · 5xx 접근 줄은 문제(1)다 — 처음 보는 꼴은 문제 쪽으로 센다(fail-closed).
  3. 기동 완료 줄(`Application startup complete`)을 봐야만 0 이다. 받은 줄이 요청한 수를 다 채웠는데 없으면 기동 구간이
     밀려난 것이라 판정 불가(2), 덜 채웠는데 없으면 문제(1).
  4. 무엇을 잰 값인지 함께 찍는다 — 잰 구간 · 요청 수 · 새로 저장한 분석 수. 분석이 0건이면 0 이어도 «기동만 확인» 이다.
줄 본문은 출력하지 않는다 — 개수 · 로거 이름 · 상태 코드만. 비밀값 · 개인정보 꼴은 게시 전 검사와 같은 꼴로 개수만 센다.
종료: 0 확인됨 · 1 문제 · 2 판정 불가(못 읽음 · 밀려남) · 5 아직(몇 분 뒤 다시).
"""
import argparse
import collections
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from railway_redeploy import CommandFailed, _railway_exe, _run  # noqa: E402  # pylint: disable=wrong-import-position
from scan_publish import count_kinds  # noqa: E402  # pylint: disable=wrong-import-position

__all__ = ["ANALYSIS_STAGE", "CommandFailed", "LIST_LIMIT", "LOG_LINES", "REPLACED_LINE", "WATCH_SECONDS", "classify", "main"]

# 목록 · 로그를 읽는 폭 — 로그 4000 줄은 하루 넘게 돈 배포의 2175 줄 전부를 받았다(12-03). 10000 은 오류 없이 0 줄이다
# How wide to read: 4000 log lines returned every row of a day-old deploy; 10000 silently returns none.
LIST_LIMIT = 100
LOG_LINES = 4000
WATCH_SECONDS = 60
_UNFINISHED = frozenset({"WAITING", "QUEUED", "INITIALIZING", "BUILDING", "DEPLOYING"})
_JUDGED_BY_LOGS = frozenset({"SUCCESS", "REMOVED"})
_FAILED = frozenset({"FAILED", "CRASHED"})
_SHA = re.compile(r"[0-9a-f]{40}")
_STARTUP = "Application startup complete"

# 앱 줄 — src/logging_config.py 의 `%(asctime)s %(levelname)-7s [%(name)s]`(수준 뒤 공백 채움). 소수 초(. · ,)와 T 구분도 받는다
# The app line; padding after the level, optional fractional seconds and a T separator are accepted.
_APP = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)? +(DEBUG|INFO|WARNING|ERROR|CRITICAL) +\[([\w.]+)\] ")
_ACCESS = re.compile(r'INFO: +\S+ - "[A-Z]+ \S+ HTTP/[\d.]+" (\d{3})\b')
# HTTP 상태 코드는 줄의 꼴과 따로 찾는다 — 접근 줄이 앱 포매터를 타면 앱 INFO 로 읽혀 5xx 가 빠졌다(Grok ffef91f2 2차)
# The HTTP status is searched apart from the row's shape; an access row through the app formatter hid a 5xx.
_HTTP_STATUS = re.compile(r'"[A-Z]+ \S+ HTTP/[\d.]+" (\d{3})\b')
_STARLETTE = re.compile(r"\S*starlette/config\.py:\d+: UserWarning: Config file '' not found\.")
_STARLETTE_SOURCE = "warnings.warn(f\"Config file '{env_file}' not found.\")"
_PLATFORM = frozenset({"Starting Container", "Stopping Container", "sending signal SIGTERM to container"})
# 새로 저장한 분석 한 건이 남기는 줄 — 알림 단계는 저장된 뒤에만 돈다. 저장 단계는 저장할 것이 없어도 성공으로 끝난다
# The row one newly saved analysis leaves: notify runs only after a save, while the save stage succeeds without one.
ANALYSIS_STAGE = "notify"
# 줄 첫머리(시각 · 수준 · 로거)부터 맞춘다 — 다른 줄이 옮겨 적은 같은 글자는 세지 않는다 / anchored to the row's own head
_ANALYSIS_DONE = re.compile(_APP.pattern + rf"(?<=\[src\.shared\.stage_metrics\] )pipeline_stage stage={ANALYSIS_STAGE} ")
# 저장된 결과를 교체한 분석 — 이미 알린 push 를 교체한 PR 분석은 알림 단계를 건너뛰어 위 줄을 남기지 않는다(원장 #2053 P2-13)
# An analysis that replaced a stored one; replacing an already announced push skips notify, so the row above is absent.
REPLACED_LINE = "Superseded a stored analysis "
_ANALYSIS_REPLACED = re.compile(_APP.pattern + rf"(?<=\[src\.worker\.pipeline\] ){re.escape(REPLACED_LINE)}")


def classify(message: str) -> tuple[str, object]:
    """한 줄의 꼴 — (종류, 세부). 앱 줄은 (수준, 로거), 접근 줄은 상태 코드. 모르는 꼴은 ("unclassified", None).
    The shape of one row: app (level, logger), access (status), or unclassified.
    """
    app = _APP.match(message)
    if app:
        return "app", (app.group(1), app.group(2))
    access = _ACCESS.match(message)
    if access:
        return "access", int(access.group(1))
    if message.startswith("INFO:"):
        return "uvicorn", None
    if message.startswith("INFO  [alembic."):
        return "alembic", None
    stripped = message.strip()
    if _STARLETTE.fullmatch(stripped) or stripped == _STARLETTE_SOURCE:
        return "starlette", None
    if stripped in _PLATFORM:
        return "platform", None
    return "unclassified", None


def _parse_rows(text: str) -> list[dict] | None:
    """JSON 줄 목록 — 한 줄이라도 객체 · 글자 message 가 아니면 None(못 읽음) / None when any row is unreadable."""
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            return None
        if not isinstance(row, dict) or not isinstance(row.get("message"), str):
            return None
        rows.append(row)
    return rows


def _span(rows: list[dict]) -> str:
    """받은 줄의 첫 시각 ~ 끝 시각(UTC) — 못 읽는 시각이 하나라도 있으면 «구간 모름».
    First and last timestamp of the rows (UTC); unknown when any timestamp is unreadable."""
    try:
        stamps = [datetime.fromisoformat(row["timestamp"]).astimezone(timezone.utc) for row in rows]
    except (KeyError, TypeError, ValueError):
        return "구간 모름"
    return f"{min(stamps):%m-%d %H:%MZ} ~ {max(stamps):%m-%d %H:%MZ}"


def judge_logs(rows: list[dict]) -> dict:
    """줄마다 꼴을 나눠 센다 / count every row by its shape."""
    result = {"started": False, "errors": collections.Counter(), "warnings": collections.Counter(),
              "server_errors": 0, "unclassified": 0, "shapes": collections.Counter(),
              "requests": 0, "analyses": 0, "replaced": 0, "span": _span(rows)}
    for row in rows:
        message = row["message"]
        if _STARTUP in message:
            result["started"] = True
        result["shapes"].update(count_kinds(message))
        # 한 줄에 요청 줄이 여럿이어도 모두 본다(Grok ffef91f2 3차) / every request line in the row
        if any(int(code) >= 500 for code in _HTTP_STATUS.findall(message)):
            result["server_errors"] += 1
        kind, detail = classify(message)
        result["requests"] += kind == "access"
        result["analyses"] += bool(_ANALYSIS_DONE.match(message))
        result["replaced"] += bool(_ANALYSIS_REPLACED.match(message))
        if kind == "app" and detail[0] in ("ERROR", "CRITICAL"):
            result["errors"][detail] += 1
        elif kind == "app" and detail[0] == "WARNING":
            result["warnings"][detail[1]] += 1
        elif kind == "unclassified":
            result["unclassified"] += 1
    return result


def _merged_minutes(run, sha: str, now: datetime) -> int | None:
    """머지 커밋이 생긴 뒤 몇 분 — 못 읽으면 None / minutes since the merge commit, None when unreadable."""
    try:
        text = run(["gh", "api", f"repos/{{owner}}/{{repo}}/commits/{sha}", "--jq", ".commit.committer.date"]).strip()
        merged = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (CommandFailed, ValueError, OSError):
        return None
    return int((now - merged).total_seconds() // 60)


def _is_docs_only(run, sha: str) -> bool:
    """머지가 문서만 바꿨는가 — `docs/` 아래와 맨 위 `.md`(Railway Watch Paths 가 빼는 것과 같다). 못 읽거나 목록이 꽉 찼으면 아니다.
    Did the merge change documents only, the same paths Watch Paths excludes? Unreadable or full lists count as no."""
    try:
        text = run(["gh", "api", f"repos/{{owner}}/{{repo}}/commits/{sha}?per_page=100", "--jq",
                    ".files[] | .filename, (.previous_filename // empty)"])  # 옮긴 파일은 옛 이름도 / old names too
    except (CommandFailed, OSError):
        return False
    files = text.split("\n")[:-1]
    return text.endswith("\n") and 0 < len(files) < 100 and all(re.fullmatch(r"docs/.+|[^/]+\.md", name) for name in files)


def _not_yet_or_late(run, sha, now, wait, out, what: str) -> int:
    """«아직» 이 영원히 머물지 않게 — 머지 뒤 wait 분이 지났으면 문제다 / not-yet expires after the wait."""
    minutes = _merged_minutes(run, sha, now)
    if minutes is None:
        out(f"⛔ {what} — 머지 시각을 못 읽어 기다릴 만큼 지났는지 못 잰다(판정 불가)")
        return 2
    if minutes >= wait:
        out(f"🔴 머지 {minutes}분 뒤에도 {what} — Railway «CI 기다림» · CI 결과를 본다")
        return 1
    out(f"⏳ 머지 {minutes}분 · {what} — 몇 분 뒤 다시 돌린다(CI 대기 ≈20분)")
    return 5


def _find(items: list, sha: str) -> dict | None:
    """그 커밋의 가장 새 배포 / the newest deployment of the commit."""
    mine = [item for item in items if isinstance(item, dict) and (item.get("meta") or {}).get("commitHash") == sha]
    return max(mine, key=lambda item: str(item.get("createdAt") or "")) if mine else None


def _report(result: dict, dep_id: str, rows: int, out) -> int:
    """로그 판정 출력 — 개수 · 로거 · 코드만 / print the verdict with counts only."""
    warnings = " · ".join(f"{logger} {n}" for logger, n in sorted(result["warnings"].items()))
    total_warnings = sum(result["warnings"].values())
    out(f"로그 {rows}줄(배포 {dep_id[:8]}) · WARNING {total_warnings}" + (f"({warnings})" if warnings else ""))
    out(f"잰 것: {result['span']} · 요청 {result['requests']}건 · 새로 저장한 분석 {result['analyses']}건"
        + (f" · 저장된 결과를 교체한 분석 {result['replaced']}건" if result["replaced"] else ""))
    if result["shapes"]:
        shapes = " · ".join(f"{kind} {n}" for kind, n in sorted(result["shapes"].items()))
        out(f"⚠️ 비밀값 · 개인정보 꼴 {shapes}(줄은 열지 않는다)")
    problems = []
    if result["errors"]:
        problems.append("앱 " + " · ".join(f"{level} {logger} {n}" for (level, logger), n in sorted(result["errors"].items())))
    if result["server_errors"]:
        problems.append(f"5xx 응답 {result['server_errors']}")
    if result["unclassified"]:
        problems.append(f"분류 못 한 줄 {result['unclassified']}(처음 보는 꼴 — 직접 본다: "
                        f"`railway logs {dep_id} --deployment --lines {LOG_LINES} --json`)")
    if not result["started"]:
        if rows >= LOG_LINES:
            out(f"⛔ 기동 완료 줄이 없다 — {LOG_LINES}줄을 다 채워 기동 구간이 밀려났다(판정 불가)")
            return 2
        problems.append("기동 완료 줄(Application startup complete)이 없다")
    if problems:
        out("🔴 배포 로그에 문제: " + " / ".join(problems))
        return 1
    clean = f"기동 완료 · 앱 ERROR 0 · 5xx 0 · 분류 못 한 줄 0 — 배포 {dep_id[:8]}"
    if result["analyses"] or result["replaced"]:
        out(f"✅ {clean} 확인({result['span']} · 분석 {result['analyses']}건 · 교체 {result['replaced']}건)")
    else:
        out(f"✅ {clean} 기동만 확인({result['span']}) — 새로 저장한 분석이 없다. 분석이 돈 뒤 다시 잰다")
    return 0


def main(argv=None, *, run=_run, out=print, now: datetime | None = None, railway_exe=None, sleep=time.sleep) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sha", help="머지 커밋 40자리")
    parser.add_argument("--wait-minutes", type=int, default=60, help="머지 뒤 이만큼 지나도 배포가 안 끝나면 문제다")
    parser.add_argument("--watch", action="store_true", help="«아직» 인 동안 1분마다 다시 잰다(--wait-minutes 가 끝낸다)")
    args = parser.parse_args(argv)
    sha = args.sha.strip().lower()
    if not _SHA.fullmatch(sha):
        out("⛔ 머지 커밋은 40자리 16진수다(짧은 SHA 는 다른 배포와 헷갈린다)")
        return 2
    while True:
        code = _check(sha, args.wait_minutes, run, out, now or datetime.now(timezone.utc), railway_exe)
        if code != 5 or not args.watch:
            return code
        sleep(WATCH_SECONDS)


def _check(sha: str, wait: int, run, out, now: datetime, railway_exe) -> int:
    """한 번 잰 판정 — 종료 코드를 돌려준다 / one measurement, returned as the exit code."""
    try:
        railway = railway_exe or _railway_exe()
        items = json.loads(run([railway, "deployment", "list", "--limit", str(LIST_LIMIT), "--json"]))
    except (CommandFailed, ValueError, OSError) as exc:
        # railway 링크는 폴더마다다 — 워크트리 · 스크래치패드는 링크돼 있지 않다(12-03 실측)
        # The railway link is per folder; worktrees and scratch folders are not linked.
        out(f"⛔ 배포 목록을 못 읽었다(판정 불가) — railway 가 링크된 폴더(주 체크아웃)에서 돌렸는지 본다: {exc}")
        return 2
    if not isinstance(items, list):
        out("⛔ 배포 목록의 꼴을 못 읽었다(판정 불가)")
        return 2
    found = _find(items, sha)
    if found is None:
        if len(items) >= LIST_LIMIT:
            out(f"⛔ 최근 배포 {LIST_LIMIT}개에 이 커밋이 없다 — 목록 밖으로 밀려났다(판정 불가)")
            return 2
        return _not_yet_or_late(run, sha, now, wait, out, "이 커밋의 배포가 아직 없다")
    dep_id, status = str(found.get("id") or ""), found.get("status")
    if status in _UNFINISHED:
        return _not_yet_or_late(run, sha, now, wait, out, f"배포 {dep_id[:8]} 가 {status}")
    if status == "SKIPPED":
        reason = (found.get("meta") or {}).get("skippedReason") or "사유 없음"
        # 감시 경로 때문이라고 적힌 것만 정상이다 — CI 실패나 모르는 까닭은 문서만 바뀌었어도 문제다
        # Only a reason naming the watch paths is fine; a CI failure or an unknown reason stays a problem.
        named = re.search(r"\bwatch(?:ed)?\b", str(reason), re.I) and not re.search(r"\bci\b|fail", str(reason), re.I)
        if named and _is_docs_only(run, sha):
            out(f"✅ 배포 {dep_id[:8]} SKIPPED — {reason} · 문서만 바뀐 머지라 배포할 것이 없다")
            return 0
        out(f"🔴 배포 {dep_id[:8]} SKIPPED — {reason}")
        return 1
    if status in _FAILED:
        # 크래시는 실행 중 — 스택은 배포 로그에 있다. FAILED 는 빌드 실패일 수도, 헬스체크 실패일 수도 있다(Cursor #1982)
        # A crash happens at runtime (deployment logs); FAILED may be the build or the health check.
        deployment_logs = f"`railway logs {dep_id} --deployment --lines {LOG_LINES} --json`"
        if status == "CRASHED":
            out(f"🔴 배포 {dep_id[:8]} CRASHED — 원인은 배포 로그 {deployment_logs}")
        else:
            out(f"🔴 배포 {dep_id[:8]} FAILED — 빌드 실패면 `railway logs {dep_id} --build --lines 3000` 끝 줄, "
                f"빌드가 됐는데 헬스체크에서 졌으면 배포 로그 {deployment_logs}")
        return 1
    if status not in _JUDGED_BY_LOGS:
        out(f"⛔ 배포 {dep_id[:8]} 상태 «{status}» 를 모른다(판정 불가)")
        return 2
    try:
        text = run([railway, "logs", dep_id, "--deployment", "--lines", str(LOG_LINES), "--json"])
    except (CommandFailed, OSError) as exc:
        out(f"⛔ 배포 로그를 못 읽었다(판정 불가): {exc}")
        return 2
    rows = _parse_rows(text)
    if not rows:
        out("⛔ 배포 로그를 못 읽었다 — 빈 출력이거나 JSON 이 아닌 줄(«Deployment not found» 등)이 있다(판정 불가)")
        return 2
    out(f"배포 {dep_id[:8]} {status} · 커밋 {sha[:8]}")
    return _report(judge_logs(rows), dep_id, len(rows), out)


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            continue
    sys.exit(main())
