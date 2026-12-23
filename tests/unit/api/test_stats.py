import os
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GITHUB_WEBHOOK_SECRET", "test_secret")
os.environ.setdefault("GITHUB_TOKEN", "ghp_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123:ABC")
os.environ.setdefault("TELEGRAM_CHAT_ID", "-100123")
os.environ.setdefault("ANTHROPIC_API_KEY", "")
os.environ.setdefault("API_KEY", "")

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest  # noqa: E402 — 환경변수 setdefault 이후 import
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.database import Base
from src.main import app
from src.models.analysis import Analysis
from src.models.repository import Repository

client = TestClient(app)


def _ctx(db_mock):
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=db_mock)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx


def test_get_analysis_detail():
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(
        id=1, commit_sha="abc", commit_message="feat: test",
        pr_number=1, score=85, grade="B",
        result={"breakdown": {}}, created_at=None)
    with patch("src.api.stats.SessionLocal", return_value=_ctx(mock_db)):
        r = client.get("/api/analyses/1")
    assert r.status_code == 200
    assert r.json()["score"] == 85
    assert r.json()["commit_message"] == "feat: test"


def test_get_analysis_detail_404():
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = None
    with patch("src.api.stats.SessionLocal", return_value=_ctx(mock_db)):
        r = client.get("/api/analyses/999")
    assert r.status_code == 404


@pytest.fixture()
def stats_db():
    """실제 SQLite — 정렬과 LIMIT 은 진짜 쿼리로만 잴 수 있다 / ordering and LIMIT need a real query."""
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with patch("src.api.stats.SessionLocal", factory):
        yield factory
    engine.dispose()


def _seed(factory, full_name, scores, *, start=datetime(2026, 4, 1, tzinfo=timezone.utc)):
    """하루에 하나씩, 준 순서대로 오래된 것부터 / one analysis per day, oldest first."""
    with factory() as db:
        repo = Repository(full_name=full_name)
        db.add(repo)
        db.flush()
        for day, score in enumerate(scores):
            db.add(Analysis(repo_id=repo.id, commit_sha=f"{full_name}-{day}", score=score, grade="B",
                            result={}, created_at=start + timedelta(days=day)))
        db.commit()


def _stats(limit):
    response = client.get(f"/api/repos/owner%2Frepo/stats?limit={limit}")
    assert response.status_code == 200
    return response.json()


def test_repo_stats_cover_the_latest_analyses_in_time_order(stats_db):
    """`limit` 보다 많으면 최신 구간을, 오래된 것부터 / the latest window, oldest first."""
    _seed(stats_db, "owner/repo", [10, 20, 30, 80, 90])
    data = _stats(limit=2)
    assert [point["score"] for point in data["trend"]] == [80, 90]
    assert [point["date"][:10] for point in data["trend"]] == ["2026-04-04", "2026-04-05"]
    assert data["average_score"] == pytest.approx(85.0)


def test_repo_stats_total_counts_every_analysis_of_that_repo(stats_db):
    """`total_analyses` 는 돌려준 구간의 길이가 아니라 그 리포의 전체 수다."""
    _seed(stats_db, "owner/repo", [10, 20, 30, 80, 90])
    _seed(stats_db, "owner/other", [1, 2, 3])
    assert _stats(limit=2)["total_analyses"] == 5


def test_repo_stats_break_time_ties_by_insertion(stats_db):
    """같은 시각이면 나중에 저장한 것이 최신이다 / on equal timestamps the later row is newer."""
    with stats_db() as db:
        # 색인을 거꾸로 읽으면 동순위가 우연히 맞는다 — 색인을 빼고 정렬 자체를 잰다
        # A reverse index scan orders ties by luck; drop the indexes so the ORDER BY itself is measured.
        for index in Analysis.__table__.indexes:
            index.drop(db.connection())
        repo = Repository(full_name="owner/repo")
        db.add(repo)
        db.flush()
        for n, score in enumerate([10, 20, 30]):
            db.add(Analysis(repo_id=repo.id, commit_sha=f"tie-{n}", score=score, grade="B", result={},
                            created_at=datetime(2026, 4, 1, tzinfo=timezone.utc)))
            db.flush()
        db.commit()
    assert [point["score"] for point in _stats(limit=2)["trend"]] == [20, 30]


def test_repo_stats_without_analyses(stats_db):
    _seed(stats_db, "owner/repo", [])
    assert _stats(limit=2) == {"total_analyses": 0, "average_score": 0, "trend": []}
