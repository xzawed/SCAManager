"""README 스크린샷 시드 — 화면이 비지 않고, 시드가 지어낸 값 없이 정본 규칙을 따른다.
README screenshot seed: the screens are not empty, and the seed follows the canonical rules without invented values.

README 이미지는 git 에 들어가 렌더링된다 — 시드가 낡으면 문서가 거짓을 그린다. 원시 SQL 로 넣은 분석은 `score_unreliable`
기본값(참 · 신뢰 불가)이라 대시보드 집계에서 빠진다(E2E 하네스가 같은 함정을 적어 두었다). 그래서 시드는 판정 함수로 그
값을 내고, 상세 화면이 그리는 키를 모두 채운 «대표 분석» 을 로케일마다 하나 둔다.
"""
import importlib
import json
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_ROOT / "scripts"))
import readme_seed  # noqa: E402

_DETAIL_KEYS = ("summary", "ai_summary", "ai_suggestions", "breakdown", "commit_message_feedback",
                "code_quality_feedback", "security_feedback", "direction_feedback", "test_feedback",
                "file_feedbacks", "issues")
_BREAKDOWN_MAX = {"code_quality": 25, "security": 20, "commit_message": 15, "ai_review": 25, "test_coverage": 15}


@pytest.fixture
def db_path(tmp_path):
    from src.database import Base

    # 모델 모듈을 하나씩 import 해야 표가 등록된다(`src/models/__init__.py` 는 비어 있다)
    # each model module must be imported for its table to register (the package __init__ is empty)
    for module in sorted((_ROOT / "src" / "models").glob("[!_]*.py")):
        importlib.import_module(f"src.models.{module.stem}")
    path = tmp_path / "readme.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    return str(path)


def _rows(db_path, sql, **params):
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).fetchall()
    engine.dispose()
    return rows


def test_every_seeded_analysis_counts_on_the_dashboard(db_path):
    """🔴 시드한 분석이 모두 신뢰 가능(`score_unreliable` 거짓)이다 — 아니면 대시보드 집계가 비어 빈 화면이 찍힌다."""
    readme_seed.seed(db_path)
    rows = _rows(db_path, "SELECT score_unreliable FROM analyses")
    assert len(rows) >= 7, rows
    assert all(not row[0] for row in rows), rows


def test_a_featured_analysis_per_locale_fills_the_detail_page(db_path):
    """로케일마다 대표 분석 하나 — 상세 화면이 그리는 키를 모두 채우고, 점수는 항목의 합 · 등급은 정본 임계값을 따른다."""
    from src.scorer.calculator import calculate_grade

    featured = readme_seed.seed(db_path)
    assert set(featured) == {"en", "ko"}
    for locale, analysis_id in featured.items():
        (score, grade, raw), = _rows(db_path, "SELECT score, grade, result FROM analyses WHERE id = :i", i=analysis_id)
        result = json.loads(raw)
        assert all(result.get(key) for key in _DETAIL_KEYS), (locale, [k for k in _DETAIL_KEYS if not result.get(k)])
        breakdown = result["breakdown"]
        assert set(breakdown) == set(_BREAKDOWN_MAX), breakdown
        assert all(0 <= breakdown[key] <= cap for key, cap in _BREAKDOWN_MAX.items()), breakdown
        assert sum(breakdown.values()) == score, (locale, breakdown, score)
        assert grade == calculate_grade(score), (locale, score, grade)


def test_the_seed_invents_no_usage_or_cost(db_path):
    """비용 · 사용량은 지어내지 않는다 — 시드는 분석만 만들고 API 호출 기록은 남기지 않는다(카드는 0 으로 남는다)."""
    readme_seed.seed(db_path)
    assert _rows(db_path, "SELECT COUNT(*) FROM claude_api_calls")[0][0] == 0


def test_the_seed_fills_only_the_tables_it_names(db_path):
    """🔴 시드가 채우는 표를 전부 적는다 — 새 표를 채우면 여기서 드러난다."""
    readme_seed.seed(db_path)
    tables = {row[0] for row in _rows(db_path, "SELECT name FROM sqlite_master WHERE type='table'")}
    filled = {t for t in tables if _rows(db_path, f"SELECT COUNT(*) FROM {t}")[0][0]}
    assert filled == {"analyses", "insight_narrative_cache", "repositories", "security_alert_process_logs", "users"}


def test_the_entry_point_seeds_a_given_file_and_rejects_a_missing_one(db_path, capsys):
    """진입점 — 파일 하나를 받아 시드하고 대표 id 를 찍는다. 인자가 없으면 사용법과 종료 코드 2."""
    assert readme_seed.main([]) == 2
    assert "usage" in capsys.readouterr().out
    assert readme_seed.main([db_path]) == 0
    printed = capsys.readouterr().out
    assert "'en'" in printed and "'ko'" in printed, printed
    assert _rows(db_path, "SELECT COUNT(*) FROM analyses")[0][0] > 0


def _session(db_path):
    """서비스 함수가 워커 스레드에서 같은 세션을 쓴다 — SQLite 의 같은 스레드 검사를 끈다.
    Service functions use the session from a worker thread, so SQLite's same-thread check is off."""
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    return engine, sessionmaker(bind=engine)()


def test_seed_uses_only_demo_identities(db_path):
    """README 는 공개 문서다 — 저장소는 데모 이름 셋뿐, 사용자 메일은 example.com 뿐이다."""
    readme_seed.seed(db_path)
    names = sorted(row[0] for row in _rows(db_path, "SELECT full_name FROM repositories"))
    assert names == sorted(readme_seed.DEMO_REPOS), names
    assert all(name.startswith("owner/demo") for name in names), names
    emails = [row[0] for row in _rows(db_path, "SELECT email FROM users")]
    assert emails and all(email.endswith("@example.com") for email in emails), emails


def test_every_demo_repository_has_history(db_path):
    """포트폴리오 · 저장소 목록이 저장소 하나짜리로 찍히지 않게 — 데모 저장소마다 이력이 있다."""
    readme_seed.seed(db_path)
    counts = dict(_rows(db_path, "SELECT r.full_name, COUNT(a.id) FROM repositories r"
                                 " LEFT JOIN analyses a ON a.repo_id = r.id GROUP BY r.full_name"))
    assert set(counts) == set(readme_seed.DEMO_REPOS), counts
    assert all(count >= 3 for count in counts.values()), counts


def test_seeded_dashboard_insight_is_served_from_cache(db_path):
    """대시보드 인사이트 카드가 캐시에서 나온다 — `call_claude=False` 라 캐시가 빗나가면 `pending` 이지 호출이 아니다."""
    import asyncio

    from src.services import dashboard_service

    readme_seed.seed(db_path)
    engine, db = _session(db_path)
    try:
        for locale in ("en", "ko", "ja"):
            got = asyncio.run(dashboard_service.insight_narrative(
                db, days=7, user_id=1, language=locale, api_key="readme-capture", call_claude=False))
            assert got["status"] == "success", (locale, got["status"])
            assert got["positive_highlights"] and got["focus_areas"] and got["next_actions"], locale
            assert len(got["key_metrics"]) == 4, (locale, got["key_metrics"])
    finally:
        db.close()
        engine.dispose()


def test_seeded_repo_insight_is_served_from_cache(db_path, monkeypatch):
    """저장소 인사이트 서술도 캐시에서 나온다(en · ko) — 페이지 기본 창 30일."""
    import asyncio

    from src.config import settings
    from src.services.repo_insight_service import repo_insight_narrative

    monkeypatch.setattr(settings, "anthropic_api_key", "readme-capture")
    readme_seed.seed(db_path)
    (repo_id,), = _rows(db_path, "SELECT id FROM repositories WHERE full_name = :n", n=readme_seed.REPO)
    engine, db = _session(db_path)
    try:
        for locale in ("en", "ko"):
            got = asyncio.run(repo_insight_narrative(
                db, repo_id, 30, repo_full_name=readme_seed.REPO, kpi={}, recurring=[],
                user_id=1, language=locale, call_claude=False))
            assert got["status"] == "success" and got["text"], (locale, got)
    finally:
        db.close()
        engine.dispose()


def test_seeded_alerts_fill_the_security_view(db_path):
    """보안 화면 — 열린 경보 4 · 닫힌 경보 2, 심각도가 섞여 있다. 다시 시드해도 늘지 않는다."""
    from src.services import dashboard_service

    readme_seed.seed(db_path)
    readme_seed.seed(db_path)
    engine, db = _session(db_path)
    try:
        view = dashboard_service.dashboard_security(db, user_id=1)
    finally:
        db.close()
        engine.dispose()
    assert (view["pending_count"], view["closed_count"]) == (4, 2), view
    assert {row["severity"] for row in view["recent_pending"]} >= {"high", "medium"}, view["recent_pending"]


def test_seeding_twice_keeps_one_history(db_path):
    """다시 돌려도 이력이 두 배가 되지 않는다 — 스크립트를 여러 번 돌려 화면을 다시 찍을 수 있다."""
    first = readme_seed.seed(db_path)
    count = _rows(db_path, "SELECT COUNT(*) FROM analyses")[0][0]
    assert readme_seed.seed(db_path) == first
    assert _rows(db_path, "SELECT COUNT(*) FROM analyses")[0][0] == count
