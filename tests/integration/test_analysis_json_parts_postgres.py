"""PostgreSQL 이 JSON 에서 조각을 꺼내지 못하는 분석이 하나 있어도 대시보드와 리포 이력은 답한다.

`json` 열은 NUL 이스케이프와 짝 없는 서로게이트를 그대로 저장하지만, `->` 는 그런 행을 만나면 쿼리 전체를 실패시킨다.
SQLite 는 그대로 꺼내므로 여기서만 잰다. 실행: CI `pg-concurrency` job(`DATABASE_URL_TEST_POSTGRES`).
The dashboard and the repository history still answer when one stored result cannot be extracted from by PostgreSQL's `->`.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from src.database import Base
from src.models.analysis import Analysis
from src.models.repository import Repository
from src.services import dashboard_service
from src.ui.routes.detail import _load_repo_analyses

_PG_URL = os.environ.get("DATABASE_URL_TEST_POSTGRES", "")
pytestmark = pytest.mark.skipif(
    not _PG_URL, reason="JSON 추출 오류는 실 PostgreSQL 에서만 난다 — DATABASE_URL_TEST_POSTGRES / needs PostgreSQL")

_ISSUE = {"message": "same", "category": "security", "severity": "HIGH", "language": "python", "tool": "bandit"}


@pytest.fixture(name="db", params=["a\x00b", "\ud83d"], ids=["nul", "lone-surrogate"])
def _db(request):
    engine = create_engine(_PG_URL)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with Session(engine) as session:
        session.add(Repository(id=1, full_name="o/r"))
        session.flush()
        for n, summary in enumerate(("ok", request.param)):
            session.add(Analysis(repo_id=1, commit_sha=str(n), score=80, grade="B", score_unreliable=False,
                                 created_at=now - timedelta(days=1), result={"issues": [_ISSUE], "source": "cli",
                                                                               "ai_summary": summary}))
        session.commit()
        yield session
    engine.dispose()


def test_the_stored_result_really_breaks_the_extraction(db):
    """대조 — 이 자료에서 조각을 꺼내면 PostgreSQL 이 실제로 실패한다."""
    with pytest.raises(DataError):
        db.execute(select(Analysis.result["issues"])).all()


def test_the_dashboard_aggregates_still_count_every_analysis(db):
    """🔴 한 행 때문에 화면이 죽지 않고, 그 행의 이슈까지 센다."""
    assert dashboard_service.dashboard_kpi(db, days=7)["high_security_issues"]["value"] == 2
    assert [(i["message"], i["count"]) for i in dashboard_service.frequent_issues_v2(db, days=7)] == [("same", 2)]
    assert [c["recurring_issue_count"] for c in dashboard_service.repo_insight_cards(db, days=7)] == [1]


def test_the_repository_history_still_lists_every_analysis(db):
    """🔴 리포 이력도 같다 — 그 행의 출처(source)까지 그대로 보인다."""
    assert [row["source"] for row in _load_repo_analyses(db, 1)] == ["cli", "cli"]
