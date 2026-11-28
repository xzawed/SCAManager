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
    from src.constants import GRADE_THRESHOLDS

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
        expected = next((g for g, floor in sorted(GRADE_THRESHOLDS.items(), key=lambda kv: -kv[1]) if score >= floor), "F")
        assert grade == expected, (locale, score, grade)


def test_the_seed_invents_no_usage_or_cost(db_path):
    """비용 · 사용량은 지어내지 않는다 — 시드는 분석만 만들고 API 호출 기록은 남기지 않는다(카드는 0 으로 남는다)."""
    readme_seed.seed(db_path)
    tables = {row[0] for row in _rows(db_path, "SELECT name FROM sqlite_master WHERE type='table'")}
    for table in tables & {"claude_usage", "ai_usage", "usage_records", "insight_cache"}:
        assert _rows(db_path, f"SELECT COUNT(*) FROM {table}")[0][0] == 0, table


def test_the_entry_point_seeds_a_given_file_and_rejects_a_missing_one(db_path, capsys):
    """진입점 — 파일 하나를 받아 시드하고 대표 id 를 찍는다. 인자가 없으면 사용법과 종료 코드 2."""
    assert readme_seed.main([]) == 2
    assert "usage" in capsys.readouterr().out
    assert readme_seed.main([db_path]) == 0
    printed = capsys.readouterr().out
    assert "'en'" in printed and "'ko'" in printed, printed
    assert _rows(db_path, "SELECT COUNT(*) FROM analyses")[0][0] > 0


def test_seeding_twice_keeps_one_history(db_path):
    """다시 돌려도 이력이 두 배가 되지 않는다 — 스크립트를 여러 번 돌려 화면을 다시 찍을 수 있다."""
    first = readme_seed.seed(db_path)
    count = _rows(db_path, "SELECT COUNT(*) FROM analyses")[0][0]
    assert readme_seed.seed(db_path) == first
    assert _rows(db_path, "SELECT COUNT(*) FROM analyses")[0][0] == count
