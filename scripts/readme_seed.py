#!/usr/bin/env python3
"""README 스크린샷의 시드 — 7일치 분석 이력과 로케일마다 «대표 분석» 하나.

Seed for the README screenshots: seven days of analyses and one featured analysis per locale.

화면이 비어 보이지 않을 만큼만 넣고, 지어내지 않는다:
- 비용 · 사용량 기록은 만들지 않는다 — 비용 카드는 `$0.0000` 으로 남는다(README 캡션이 그 사실을 적는다).
- 데모 저장소 셋(`DEMO_REPOS`) · GitHub 보안 경보 6건 · 인사이트 서술 캐시를 넣는다 — 캐시가 있으면 캡처 서버는
  Claude 를 부르지 않는다. 서술 글은 시드 데이터에서 참인 것만 말하고, 수치 카드는 시드 행에서 잰다.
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


# 저장소 목록 · 포트폴리오가 하나짜리로 찍히지 않게 데모 저장소 셋 — 첫째가 대표 분석의 저장소다.
# Three demo repositories so the repository list and portfolio are not single-row; the first holds the featured analyses.
DEMO_REPOS = (REPO, "owner/demo-api", "owner/demo-web")
# 둘째 · 셋째 저장소의 이력 — (점수, 커밋 메시지). 주간 최저점은 demo-web 이다(인사이트 서술이 그렇게 말한다).
# History of the other two repositories; the week's lowest score is in demo-web, as the insight narrative says.
EXTRA_HISTORY = {
    "owner/demo-api": [(84, "fix: validate the webhook payload size"), (78, "feat: add a /status endpoint"),
                       (91, "refactor: split the token client"), (73, "feat: retry rate-limited calls"),
                       (88, "test: cover the signature check"), (80, "chore: pin the HTTP client")],
    "owner/demo-web": [(64, "feat: add a settings page draft"), (82, "fix: keep the theme on reload"),
                       (76, "feat: show the score trend"), (90, "test: cover the empty dashboard"),
                       (85, "refactor: share the card component")],
}
# 보안 화면의 GitHub 경보 — (저장소, 종류, 번호, 심각도, 규칙, GitHub 상태). 열림 4 · 닫힘 2.
# GitHub alerts for the security view: four open, two closed.
ALERT_ROWS = (
    (REPO, "code_scanning", 12, "high", "py/sql-injection", "open"),
    (REPO, "code_scanning", 15, "medium", "py/clear-text-logging-sensitive-data", "open"),
    ("owner/demo-api", "code_scanning", 4, "medium", "py/incomplete-url-substring-sanitization", "open"),
    ("owner/demo-web", "code_scanning", 7, "low", "js/unused-local-variable", "open"),
    (REPO, "secret_scanning", 2, "high", "generic_api_key", "closed"),
    ("owner/demo-api", "code_scanning", 3, "low", "py/unused-import", "closed"),
)
# 인사이트 캐시 창 — 대시보드 기본 7일 · 저장소 인사이트 기본 30일(라우트의 `Query(default=…)`).
# Insight cache windows: the dashboard and repository-insights defaults.
INSIGHT_DAYS_DASHBOARD_DEFAULT = 7
INSIGHT_DAYS_REPO_DEFAULT = 30
# 캐시가 캡처 도중 만료되지 않게 하루 / a day, so the cache cannot expire mid-capture
_INSIGHT_TTL_SECONDS = 86_400
# 대시보드 인사이트 카드의 데모 글(로케일별). 수치 카드(`key_metrics`)는 지어내지 않고 시드 행에서 잰다(`_insight_metrics`).
# Demo text for the dashboard insight cards; the metric cards are measured from the seeded rows, not written.
INSIGHT_NARRATIVES = {
    "en": {
        "positive_highlights": [
            "Every push in the last 7 days was analyzed and scored — no run was left incomplete.",
            "owner/demo kept most of its scores in the A and B range.",
            "Commit messages follow one convention across all three repositories.",
        ],
        "focus_areas": [
            "owner/demo-web had the lowest score of the week — its trend is worth watching.",
            "Four security alerts from GitHub code scanning are still open, one of them HIGH.",
            "The latest review asks for a test of the empty-history state.",
        ],
        "next_actions": [
            "Triage the open HIGH alert first on the Security tab.",
            "Add the empty-state test the latest review suggests.",
        ],
        "metric_labels": ["Analyses", "Average score", "Grade A share", "Open security alerts"],
        "repo_text": ("owner/demo averaged {avg} over {count} analyses in the last 30 days, mostly A and B. "
                      "The two C runs were the low points, and the latest review asks for an empty-history test."),
    },
    "ko": {
        "positive_highlights": [
            "최근 7일의 모든 push 가 분석 · 채점됐고, 불완전하게 끝난 실행이 없습니다.",
            "owner/demo 는 점수 대부분을 A · B 구간에 두었습니다.",
            "세 저장소 모두 커밋 메시지가 한 가지 규칙을 따릅니다.",
        ],
        "focus_areas": [
            "이번 주 최저점은 owner/demo-web 입니다 — 추세를 지켜볼 만합니다.",
            "GitHub 코드 스캐닝 경보 4건이 아직 열려 있고, 그중 하나가 HIGH 입니다.",
            "최근 리뷰가 이력이 없는 경우의 테스트를 요청합니다.",
        ],
        "next_actions": [
            "보안 탭에서 열린 HIGH 경보부터 확인하세요.",
            "최근 리뷰가 제안한 빈 상태 테스트를 더하세요.",
        ],
        "metric_labels": ["분석 수", "평균 점수", "A 등급 비율", "열린 보안 경보"],
        "repo_text": ("owner/demo 는 최근 30일 동안 분석 {count}건의 평균이 {avg}점이고 대부분 A · B 입니다. "
                      "C 등급 실행 두 번이 바닥이었고, 최근 리뷰는 이력이 없는 경우의 테스트를 요청합니다."),
    },
    "ja": {
        "positive_highlights": [
            "直近 7 日間のすべての push が分析・採点され、不完全に終わった実行はありません。",
            "owner/demo はスコアの大半を A・B の範囲に保ちました。",
            "3 つのリポジトリすべてでコミットメッセージが同じ規約に従っています。",
        ],
        "focus_areas": [
            "今週の最低スコアは owner/demo-web です — 推移を見守る価値があります。",
            "GitHub コードスキャンのアラート 4 件が未解決で、そのうち 1 件が HIGH です。",
            "最新のレビューは履歴が空の場合のテストを求めています。",
        ],
        "next_actions": [
            "セキュリティタブで未解決の HIGH アラートから確認してください。",
            "最新のレビューが提案する空状態のテストを追加してください。",
        ],
        "metric_labels": ["分析数", "平均スコア", "A 評価の割合", "未解決のセキュリティアラート"],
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
        repo_ids = {}
        for name in DEMO_REPOS:
            conn.execute(text("INSERT OR IGNORE INTO repositories (user_id, full_name, created_at)"
                              " VALUES (1, :repo, datetime('now'))"), {"repo": name})
            conn.execute(text("UPDATE repositories SET user_id=1 WHERE full_name=:repo"), {"repo": name})
            repo_ids[name] = conn.execute(text("SELECT id FROM repositories WHERE full_name=:repo"),
                                          {"repo": name}).scalar()
        for repo_id, sha, message, score, result, pr_number, offset in _analysis_rows(repo_ids):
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
                                         {"rid": repo_ids[REPO], "sha": _sha(f"featured-{locale}")}).scalar()
                    for locale in FEATURED}
        conn.commit()
    engine.dispose()
    _seed_alerts_and_insights(db_path, repo_ids)
    return featured


def _analysis_rows(repo_ids: dict[str, int]) -> list[tuple]:
    """(repo_id, sha, 메시지, 점수, result, PR 번호, 시각 오프셋) — 모두 최근 7일 안이다 / all within the last 7 days.

    대표 저장소의 SHA 키(`history-N` · `featured-<로케일>`)는 그대로 둔다 — 이미 시드된 파일에 다시 돌려도 두 배가 되지 않게.
    The featured repository keeps its SHA keys so re-seeding an existing file does not double it."""
    rows = [(repo_ids[REPO], _sha(f"history-{i}"), HISTORY_MESSAGES[i % len(HISTORY_MESSAGES)], score,
             _result("Static analysis and AI review completed.", score), 100 + i,
             f"-{(len(HISTORY_SCORES) - i) * 11} hours")
            for i, score in enumerate(HISTORY_SCORES)]
    featured_score = sum(FEATURED_BREAKDOWN.values())
    for locale, item in FEATURED.items():
        result = {**item["result"], "breakdown": dict(FEATURED_BREAKDOWN), "ai_review_status": "success"}
        rows.append((repo_ids[REPO], _sha(f"featured-{locale}"), item["message"], featured_score, result, 128,
                     "-1 hours"))
    for base, (name, history) in enumerate(EXTRA_HISTORY.items(), start=1):
        for i, (score, message) in enumerate(history):
            rows.append((repo_ids[name], _sha(f"{name}-{i}"), message, score,
                         _result("Static analysis and AI review completed.", score), base * 40 + i,
                         f"-{(len(history) - i) * 23 + 5} hours"))
    return rows


def _load_models() -> None:
    """모델 모듈을 모두 import 한다 — ORM 관계가 풀려야 세션으로 행을 넣을 수 있다(`src/models/__init__.py` 는 비어 있다).
    Import every model module so ORM relationships resolve (the package __init__ is empty)."""
    import importlib  # noqa: PLC0415

    for module in sorted((ROOT / "src" / "models").glob("[!_]*.py")):
        importlib.import_module(f"src.models.{module.stem}")


def _insight_metrics(db, locale: str) -> list[dict]:
    """인사이트 수치 카드 넷 — 지어내지 않고 시드 행에서 잰다. 이전 창이 없으니 증감(`delta`)은 비운다.
    The four metric cards, measured from the seeded rows; no previous window exists, so no delta."""
    from sqlalchemy import text  # noqa: PLC0415

    count, avg, grade_a = db.execute(text(
        "SELECT COUNT(*), AVG(score), SUM(CASE WHEN grade = 'A' THEN 1 ELSE 0 END) FROM analyses")).one()
    open_alerts = sum(1 for row in ALERT_ROWS if row[5] == "open")
    values = [str(count), f"{avg:.1f}", f"{round(100 * grade_a / count)}%", str(open_alerts)]
    return [{"label": label, "value": value, "delta": ""}
            for label, value in zip(INSIGHT_NARRATIVES[locale]["metric_labels"], values)]


def _seed_alerts_and_insights(db_path: str, repo_ids: dict[str, int]) -> None:  # pylint: disable=too-many-locals
    """보안 경보 행 · 인사이트 캐시를 ORM 으로 넣는다(기본값을 거치게). 캐시가 있으면 캡처 서버는 Claude 를 부르지 않는다.
    Alerts and the insight cache via the ORM so column defaults apply; with the cache present the capture never calls Claude."""
    from datetime import datetime, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from sqlalchemy.orm import sessionmaker  # noqa: PLC0415

    _load_models()
    from src.models.security_alert_log import SecurityAlertProcessLog  # noqa: PLC0415
    from src.repositories import insight_narrative_cache_repo as cache  # noqa: PLC0415

    engine = create_engine(f"sqlite:///{db_path}")
    db = sessionmaker(bind=engine)()
    try:
        for repo, kind, number, severity, rule, state in ALERT_ROWS:
            found = db.query(SecurityAlertProcessLog).filter_by(
                repo_id=repo_ids[repo], alert_type=kind, alert_number=number).first()
            if found is None:
                db.add(SecurityAlertProcessLog(repo_id=repo_ids[repo], alert_type=kind, alert_number=number,
                                               severity=severity, rule_id=rule, github_state=state, user_id=1))
        db.commit()
        now = datetime.now(timezone.utc)
        stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        for locale, narrative in INSIGHT_NARRATIVES.items():
            cards = {key: list(narrative[key]) for key in ("positive_highlights", "focus_areas", "next_actions")}
            response = {**cards, "key_metrics": _insight_metrics(db, locale), "status": "success",
                        "generated_at": stamp, "days": INSIGHT_DAYS_DASHBOARD_DEFAULT}
            cache.upsert(db, user_id=1, days=INSIGHT_DAYS_DASHBOARD_DEFAULT, language=locale, response=response,
                         ttl_seconds=_INSIGHT_TTL_SECONDS, now=now)
            if "repo_text" in narrative:
                count, avg = db.execute(text("SELECT COUNT(*), AVG(score) FROM analyses WHERE repo_id = :rid"),
                                        {"rid": repo_ids[REPO]}).one()
                repo_text = narrative["repo_text"].format(avg=f"{avg:.1f}", count=count)
                cache.upsert_repo(db, user_id=1, repo_id=repo_ids[REPO], days=INSIGHT_DAYS_REPO_DEFAULT,
                                  language=locale, response={"text": repo_text, "status": "success"},
                                  ttl_seconds=_INSIGHT_TTL_SECONDS, now=now)
    finally:
        db.close()
        engine.dispose()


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
