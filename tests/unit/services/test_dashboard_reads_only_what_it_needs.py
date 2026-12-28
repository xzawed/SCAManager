"""대시보드의 집계는 저장된 분석 결과에서 필요한 조각만 읽는다 — AI 리뷰 본문까지 풀면 화면이 느려지고, 푸는 동안 다른
요청도 기다린다. SQL 글자가 아니라 드라이버가 실제로 푼 JSON 으로 잰다.
The dashboard aggregates decode only the parts they need; measured on the JSON the driver actually decodes.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from src.database import Base
from src.models.analysis import Analysis
from src.models.repository import Repository
from src.services import dashboard_service

_REVIEW = "AI-REVIEW-BODY"
_ISSUES = [{"message": "same", "category": "security", "severity": "HIGH", "language": "python", "tool": "bandit"},
           {"message": "same", "category": "code_quality", "severity": "LOW", "language": "python", "tool": "pylint"}]


@pytest.fixture()
def decoded():
    return []


@pytest.fixture()
def db(decoded):
    """푼 JSON 글자를 모두 적는 세션 — 이번 기간과 직전 기간에 분석이 하나씩 있다."""
    def record(text):
        decoded.append(text)
        return json.loads(text)
    engine = create_engine("sqlite://", json_deserializer=record)
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with Session(engine) as session:
        session.add(Repository(id=1, full_name="o/r"))
        for days_ago in (1, 10):
            session.add(Analysis(repo_id=1, commit_sha=str(days_ago), score=80, grade="B", score_unreliable=False,
                                 created_at=now - timedelta(days=days_ago),
                                 result={"issues": _ISSUES, "ai_summary": _REVIEW}))
        session.commit()
        yield session
    engine.dispose()


_AGGREGATES = {
    "dashboard_kpi": lambda got: got["high_security_issues"]["value"] == 1 and got["avg_score"]["value"] == 80.0,
    "dashboard_trend": lambda got: [day["avg_score"] for day in got] == [80.0],
    "frequent_issues_v2": lambda got: [(i["message"], i["count"]) for i in got] == [("same", 2)],
    "repo_insight_cards": lambda got: [(c["avg_score"], c["recurring_issue_count"]) for c in got] == [(80.0, 1)],
}


@pytest.mark.parametrize("name", sorted(_AGGREGATES))
def test_a_dashboard_aggregate_never_decodes_the_review_body(db, decoded, name):
    """🔴 값은 그대로이고, AI 리뷰 본문은 한 번도 풀지 않는다."""
    got = getattr(dashboard_service, name)(db, days=7)
    assert _AGGREGATES[name](got), got
    assert not [text for text in decoded if _REVIEW in text], f"{name} 이 분석 결과를 통째로 풀었다"


def test_the_instrument_sees_a_whole_result_being_decoded(db, decoded):
    """대조 — 통째로 읽으면 계기가 잡는다."""
    assert db.query(Analysis).first().result["ai_summary"] == _REVIEW
    assert [text for text in decoded if _REVIEW in text]


@pytest.mark.parametrize("name", sorted(set(_AGGREGATES) - {"dashboard_trend"}))
def test_a_result_the_database_cannot_extract_from_is_read_whole(db, decoded, name):
    """🔴 데이터베이스가 조각을 꺼내지 못하면 결과를 통째로 읽어 같은 값을 낸다(실제 오류는 *_postgres 시험이 잰다)."""
    refused = []

    @event.listens_for(db.get_bind(), "before_cursor_execute")
    def refuse(_conn, _cursor, statement, params, *_rest):
        if "JSON_EXTRACT" in statement:
            refused.append(statement)
            raise DataError(statement, params, ValueError("unsupported Unicode escape sequence"))

    assert _AGGREGATES[name](getattr(dashboard_service, name)(db, days=7))
    assert refused and [text for text in decoded if _REVIEW in text]
