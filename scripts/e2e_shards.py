"""E2E 샤드 모으기 — 모은 시험이 모두 정확히 한 번씩 돌았는지 잰다 (`ci.yml` 의 `e2e` 잡).
Collects the E2E shard reports and checks that every collected test ran exactly once.

    python3 scripts/e2e_shards.py <보고 폴더>

보고 = 샤드마다 `e2e/conftest.py` 의 `--e2e-shard-report` 가 쓴 JSON 하나. 샤드가 저마다 초록이어도 하나가 비었거나
서로 다른 시험을 모았으면 빠진 시험이 있다 — 합쳐서 재야 보인다. 못 재면 red 다. 표준 라이브러리만 쓴다.
Each shard can be green on its own while tests are missing from the whole; unmeasurable is red. Stdlib only.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

_BASELINE = Path(__file__).resolve().parents[1] / "e2e" / "EXPECTED_COUNT"


def _names(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _well_formed(report) -> bool:
    return (isinstance(report, dict) and type(report.get("shard")) is int and type(report.get("of")) is int
            and _names(report.get("collected")) and _names(report.get("ran")))


def _shard_problem(reports: list) -> str | None:
    """샤드 구성의 문제 하나 — 없으면 None / the first problem with the set of shards, or None."""
    if not reports:
        return "샤드 보고가 없다"
    if not all(_well_formed(report) for report in reports):
        return "샤드 보고의 꼴을 못 읽었다"
    totals = {report["of"] for report in reports}
    if len(totals) != 1:
        return f"샤드마다 전체 수가 다르다: {sorted(totals)}"
    numbers, total = sorted(report["shard"] for report in reports), totals.pop()
    if len(set(numbers)) != len(numbers) or not all(1 <= number <= total for number in numbers):
        return f"샤드 번호가 겹치거나 범위 밖이다: {numbers} / {total}"
    if len(numbers) != total:
        return f"빠진 샤드가 있다: {numbers} / {total}"
    if any(report["collected"] != reports[0]["collected"] for report in reports):
        return "샤드마다 모은 시험이 서로 다르다"
    return None


def judge(reports: list, baseline: int | None) -> tuple[int, str]:
    """(종료 코드, 한 줄) / (exit code, one line)."""
    problem = _shard_problem(reports)
    if problem:
        return 1, f"🔴 {problem}"
    collected = reports[0]["collected"]
    if not collected:
        return 1, "🔴 모은 시험이 0건이다"
    ran = Counter(name for report in reports for name in report["ran"])
    for label, names in (("돌지 않은", set(collected) - set(ran)), ("모으지 않은", set(ran) - set(collected)),
                         ("두 번 이상 돈", {name for name, count in ran.items() if count > 1})):
        if names:
            return 1, f"🔴 {label} 시험 {len(names)}건: {', '.join(sorted(names)[:5])}"
    if baseline is None:
        return 1, "🔴 e2e/EXPECTED_COUNT 를 못 읽었다"
    if len(collected) < baseline:
        return 1, f"🔴 {len(collected)}건 < 기준 {baseline}건 — 검사 범위가 줄었다"
    parts = " · ".join(str(len(report["ran"])) for report in sorted(reports, key=lambda r: r["shard"]))
    return 0, f"✅ E2E {len(collected)}건이 모두 한 번씩 돌았다(샤드 {len(reports)}개: {parts})"


def _read_baseline(path: Path = _BASELINE) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def main(argv=None, *, baseline: int | None = None, out=print) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="샤드 보고 JSON 이 모인 폴더")
    folder = parser.parse_args(argv).folder
    try:
        reports = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*.json"))]
    except (OSError, ValueError) as exc:  # ValueError ⊃ JSONDecodeError · UnicodeDecodeError
        out(f"🔴 샤드 보고를 못 읽었다: {type(exc).__name__}")
        return 1
    code, line = judge(reports, _read_baseline() if baseline is None else baseline)
    out(line)
    return code


def _make_stdout_safe() -> None:
    """한글 · 기호를 찍으므로 두 출력을 UTF-8 로 / print both streams as UTF-8 (cp949 consoles)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            # 캡처 · 대체된 스트림에는 reconfigure 가 없다 / captured or replaced streams lack it
            continue


if __name__ == "__main__":
    _make_stdout_safe()
    sys.exit(main())
