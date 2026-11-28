#!/usr/bin/env python3
"""README 스크린샷의 시드 — 7일치 분석 이력과 로케일마다 «대표 분석» 하나.

Seed for the README screenshots: seven days of analyses and one featured analysis per locale.

화면이 비어 보이지 않을 만큼만 넣고, 지어내지 않는다:
- 비용 · 사용량 기록은 만들지 않는다 — 비용 카드는 `$0.0000` 으로 남는다(README 캡션이 그 사실을 적는다).
- `score_unreliable` 은 판정 함수(`src/scorer/reliability.py::def score_is_unreliable`)로 낸다 — 원시 SQL 은 ORM 기본값을
  거치지 않아, 빠뜨리면 열 기본값(참 · 신뢰 불가)이 들어가 대시보드 집계에서 빠진다(빈 화면이 찍힌다).
- 점수는 다섯 항목의 합이고 등급은 `src/constants.py::GRADE_THRESHOLDS` 로 낸다.
- 대표 분석은 상세 화면이 그리는 키(AI 요약 · 제안 · 항목 피드백 · 파일 피드백 · 정적 이슈)를 채운 데모 글이다 — 캡션이
  «시드한 데모» 라고 적는다.

사용 / Usage: `scripts/capture_readme_hero.py` 가 부른다. 스키마가 선 SQLite 파일에 손으로 다시 넣어 볼 때는
`py -3 scripts/readme_seed.py <sqlite 파일>` — 대표 분석 id 를 찍는다.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REPO = "owner/demo"
# 대시보드가 비어 보이지 않을 만큼의 7일치 이력 — 점수는 A~C 에 걸친다 / a week of history across grades A to C
HISTORY_SCORES = [92, 88, 74, 81, 95, 68, 86, 90, 79, 84, 91, 77, 89, 83, 93]
HISTORY_MESSAGES = [
    "feat: add score trend card",
    "fix: webhook retry backoff",
    "refactor: extract gate engine",
    "test: cover merge queue",
    "docs: update runbook",
]
PARTS = {"code_quality": 25, "security": 20, "commit_message": 15, "ai_review": 25, "test_coverage": 15}
# 대표 분석의 항목 점수 — 합 86(B) / the featured breakdown, 86 in total
FEATURED_BREAKDOWN = {"code_quality": 23, "security": 20, "commit_message": 14, "ai_review": 19, "test_coverage": 10}
FEATURED = {
    "en": {
        "message": "feat: add a score trend card to the dashboard",
        "result": {
            "summary": "Static analysis and AI review completed.",
            "ai_summary": ("Adds a 30-day score trend card to the dashboard and reuses the existing analyses query. "
                           "The approach is sound; an unused import and an untested empty-history state remain."),
            "ai_suggestions": [
                "Cache the trend query for a minute — it runs on every dashboard load.",
                "Add a test for a repository with no history so the card never renders an empty chart.",
            ],
            "commit_message_feedback": "Clear and conventional; the scope says exactly what changed.",
            "code_quality_feedback": "One unused import is left in the template helper.",
            "security_feedback": "No new input reaches SQL, the shell or a template unescaped.",
            "direction_feedback": "Reuses the existing query path instead of adding a second one.",
            "test_feedback": "Covers the happy path; the empty-history case is untested.",
            "file_feedbacks": [{"file": "src/ui/routes/dashboard.py",
                                "issues": ["The trend window is hard-coded to 30 days — read it from the same "
                                           "setting the insights page uses."]}],
            "issues": [
                {"tool": "ruff", "category": "code_quality", "message": "`os` imported but unused",
                 "file": "src/ui/helpers.py", "severity": "warning", "line": 3},
                {"tool": "eslint", "category": "code_quality", "message": "'chart' is assigned a value but never used",
                 "file": "src/static/js/trend.js", "severity": "warning", "line": 41},
            ],
        },
    },
    "ko": {
        "message": "feat: 대시보드에 점수 추세 카드를 더한다",
        "result": {
            "summary": "정적 분석과 AI 리뷰를 마쳤습니다.",
            "ai_summary": ("대시보드에 30일 점수 추세 카드를 더하고 기존 분석 조회를 그대로 씁니다. 방향은 타당하고, "
                           "쓰지 않는 import 하나와 이력이 없는 경우의 테스트가 남았습니다."),
            "ai_suggestions": [
                "추세 조회를 1분 동안 캐시하세요 — 대시보드를 열 때마다 실행됩니다.",
                "이력이 없는 저장소의 테스트를 더해, 카드가 빈 차트를 그리지 않게 하세요.",
            ],
            "commit_message_feedback": "규칙을 따르고 무엇이 바뀌었는지 범위가 정확히 말합니다.",
            "code_quality_feedback": "템플릿 도우미에 쓰지 않는 import 가 하나 남았습니다.",
            "security_feedback": "새 입력이 SQL · 셸 · 템플릿에 이스케이프 없이 닿지 않습니다.",
            "direction_feedback": "조회 경로를 하나 더 만들지 않고 기존 경로를 씁니다.",
            "test_feedback": "정상 경로는 다뤘고, 이력이 없는 경우의 테스트는 없습니다.",
            "file_feedbacks": [{"file": "src/ui/routes/dashboard.py",
                                "issues": ["추세 기간이 30일로 박혀 있습니다 — 인사이트 화면과 같은 설정에서 읽으세요."]}],
            "issues": [
                {"tool": "ruff", "category": "code_quality", "message": "`os` imported but unused",
                 "file": "src/ui/helpers.py", "severity": "warning", "line": 3},
                {"tool": "eslint", "category": "code_quality", "message": "'chart' is assigned a value but never used",
                 "file": "src/static/js/trend.js", "severity": "warning", "line": 41},
            ],
        },
    },
}


def grade_for(score: int) -> str:
    """정본 임계값으로 등급을 낸다 / the grade from the canonical thresholds."""
    from src.constants import GRADE_THRESHOLDS  # noqa: PLC0415 — 리포 경로를 세운 뒤에만 / only after the path is set

    for grade, floor in sorted(GRADE_THRESHOLDS.items(), key=lambda item: -item[1]):
        if score >= floor:
            return grade
    return "F"


def breakdown_for(score: int) -> dict[str, int]:
    """다섯 항목의 합이 score 가 되도록 만점에서 한 점씩 돌아가며 뺀다(결정적) / a deterministic breakdown summing to score."""
    parts = dict(PARTS)
    deficit, order = 100 - score, ["ai_review", "test_coverage", "code_quality", "commit_message", "security"]
    while deficit > 0:
        for name in order:
            if deficit and parts[name] > 0:
                parts[name] -= 1
                deficit -= 1
    return parts


def _sha(key: str) -> str:
    """결정적인 40자리 16진 SHA — 화면의 짧은 SHA 가 진짜 커밋처럼 보이고, 다시 돌려도 같다.
    A deterministic 40-hex SHA: looks like a real commit on screen and is stable across runs."""
    return hashlib.sha256(f"scamanager-readme-{key}".encode()).hexdigest()[:40]


def _result(summary: str, score: int) -> dict:
    return {"summary": summary, "breakdown": breakdown_for(score), "ai_review_status": "success"}


def seed(db_path: str) -> dict[str, int]:
    """이력 · 대표 분석을 넣고 {로케일: 대표 분석 id} 를 돌려준다 — 이미 있으면 넣지 않는다(다시 돌려도 같다).
    Insert the history and featured analyses (idempotent); return {locale: featured analysis id}."""
    from sqlalchemy import create_engine, text  # noqa: PLC0415

    from src.scorer.reliability import score_is_unreliable  # noqa: PLC0415

    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        conn.execute(text(
            "INSERT OR IGNORE INTO users (id, github_id, github_login, github_access_token, email, display_name,"
            " created_at) VALUES (1,'hero','demo','tok','demo@example.com','demo',datetime('now'))"))
        conn.execute(text("INSERT OR IGNORE INTO repositories (user_id, full_name, created_at)"
                          " VALUES (1, :repo, datetime('now'))"), {"repo": REPO})
        conn.execute(text("UPDATE repositories SET user_id=1 WHERE full_name=:repo"), {"repo": REPO})
        repo_id = conn.execute(text("SELECT id FROM repositories WHERE full_name=:repo"), {"repo": REPO}).scalar()
        rows = [(_sha(f"history-{i}"), HISTORY_MESSAGES[i % len(HISTORY_MESSAGES)], score,
                 _result("Static analysis and AI review completed.", score), 100 + i,
                 f"-{(len(HISTORY_SCORES) - i) * 11} hours")
                for i, score in enumerate(HISTORY_SCORES)]
        featured_score = sum(FEATURED_BREAKDOWN.values())
        for locale, item in FEATURED.items():
            result = {**item["result"], "breakdown": dict(FEATURED_BREAKDOWN), "ai_review_status": "success"}
            rows.append((_sha(f"featured-{locale}"), item["message"], featured_score, result, 128, "-1 hours"))
        for sha, message, score, result, pr_number, offset in rows:
            if conn.execute(text("SELECT 1 FROM analyses WHERE repo_id=:rid AND commit_sha=:sha"),
                            {"rid": repo_id, "sha": sha}).first():
                continue
            conn.execute(text(
                "INSERT INTO analyses (repo_id, commit_sha, commit_message, score, grade, result, author_login,"
                " pr_number, score_unreliable, created_at)"
                " VALUES (:rid, :sha, :msg, :score, :grade, :res, 'demo', :pr, :unreliable, datetime('now', :off))"
            ), {"rid": repo_id, "sha": sha, "msg": message, "score": score, "grade": grade_for(score),
                "res": json.dumps(result, ensure_ascii=False), "pr": pr_number,
                "unreliable": score_is_unreliable(result), "off": offset})
        featured = {locale: conn.execute(text("SELECT id FROM analyses WHERE repo_id=:rid AND commit_sha=:sha"),
                                         {"rid": repo_id, "sha": _sha(f"featured-{locale}")}).scalar()
                    for locale in FEATURED}
        conn.commit()
    engine.dispose()
    return featured


def _make_stdout_safe() -> None:
    """Windows cp949 stdout 에서 한글 출력이 죽지 않게 UTF-8 로 다시 연다(관용구 — `scripts/check_dual_import.py`).
    Reopen stdout as UTF-8 so Korean output does not crash a cp949 console."""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass  # 캡처된 stream 등 reconfigure 미지원 — 무시 / stream without reconfigure


def main(argv: list[str] | None = None) -> int:
    """스키마가 선 SQLite 파일에 시드를 넣고 {로케일: 대표 분석 id} 를 찍는다 / seed a schema-ready SQLite file."""
    _make_stdout_safe()
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("사용 / usage: py -3 scripts/readme_seed.py <sqlite 파일>")
        return 2
    print(seed(args[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
