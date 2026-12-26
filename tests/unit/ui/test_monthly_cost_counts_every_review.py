"""리포 상세의 «이번 달 AI 리뷰 예상 비용» 은 서버가 돌린 리뷰를 빠짐없이 센다 (회고 2026-12-25 P2-3).

같은 커밋을 다시 분석하면(push 뒤에 연 PR · 대상 브랜치 변경) 분석 행은 제자리 교체돼 뒤 리뷰의 토큰만 남는다.
카드가 분석 행을 더하면 앞 리뷰의 비용이 사라진다 — 호출마다 남는 `claude_api_calls` 를 더해야 한다.
진짜 라우트를 메모리 DB 로 그려 화면의 글자를 본다.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.auth.session import CurrentUser, require_login
from src.database import Base
from src.i18n.loader import get_text
from src.main import app
from src.models.analysis import Analysis
from src.models.claude_api_call import ClaudeApiCall
from src.models.repository import Repository
from src.models.user import User

OWNER_ID = 7


@pytest.fixture(name="sessions")
def _sessions():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine)
    with maker() as db:
        db.add(User(id=OWNER_ID, github_id="7", github_login="o", github_access_token="t", email="o@example.com",
                    display_name="O"))
        db.add(Repository(id=1, full_name="o/owned", user_id=OWNER_ID))
        db.add(Repository(id=2, full_name="o/other", user_id=OWNER_ID))
        db.add(Repository(id=3, full_name="o/ownerless", user_id=None))
        db.commit()
    yield maker
    engine.dispose()


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _call(db, cost, tokens, *, repo_id=1, user_id=None, at=None, status="success", model="claude-sonnet-5"):
    db.add(ClaudeApiCall(model=model, status=status, input_tokens=tokens - 1, output_tokens=1,
                         cost_usd=cost, repo_id=repo_id, user_id=user_id, created_at=at or _now()))


def _analysis(db, *, repo_id=1):
    """이번 달 분석 한 건 — claude-sonnet-5 입력 1M 토큰($2.0000)."""
    db.add(Analysis(repo_id=repo_id, commit_sha=f"sha-{repo_id}", commit_message="m", score=80, grade="B", result={},
                    review_model="claude-sonnet-5", input_tokens=1_000_000, output_tokens=0, created_at=_now()))


def _page(maker, name) -> str:
    user = CurrentUser(id=OWNER_ID, github_login="o", email="o@example.com", display_name="O", plaintext_token="t")
    before = app.dependency_overrides.get(require_login)
    app.dependency_overrides[require_login] = lambda: user
    try:
        with patch("src.ui.routes.detail.SessionLocal", maker):
            r = TestClient(app).get(f"/repos/o%2F{name}")
    finally:
        if before is None:
            app.dependency_overrides.pop(require_login, None)
        else:
            app.dependency_overrides[require_login] = before
    assert r.status_code == 200
    return r.text


def test_the_card_adds_every_review_of_a_replaced_analysis(sessions):
    """🔴 한 커밋에 리뷰 셋(push · PR · 대상 변경), 분석 행은 마지막 하나 — 카드는 셋의 합이다."""
    with sessions() as db:
        _analysis(db)
        for cost, tokens in ((0.01, 1_000), (0.02, 2_000), (0.04, 4_000)):
            _call(db, cost, tokens)
        db.commit()
    html = _page(sessions, "owned")
    assert "$0.0700" in html
    assert "7,000" in html
    assert "$2.0000" not in html


def test_only_this_repos_reviews_of_this_month_count(sessions):
    """다른 리포 · 지난달 · 인사이트 서술(`user_id` 있음)은 빼고, 이번 달 첫 순간의 호출은 넣는다."""
    month_start = _now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    with sessions() as db:
        _call(db, 0.03, 3_000, at=month_start)
        _call(db, 0.05, 5_000, status="timeout")  # 끊긴 호출도 쓴 만큼 기록된다
        _call(db, 10.0, 10_000, at=month_start - timedelta(seconds=1))
        _call(db, 20.0, 20_000, repo_id=2)
        _call(db, 40.0, 40_000, user_id=OWNER_ID)
        db.commit()
    html = _page(sessions, "owned")
    assert "$0.0800" in html
    assert "8,000" in html


def test_an_ownerless_repo_still_shows_its_cost(sessions):
    """소유자 없는 리포(모든 사용자가 본다)도 같은 원천으로 센다."""
    with sessions() as db:
        _call(db, 0.06, 6_000, repo_id=3)
        db.commit()
    assert "$0.0600" in _page(sessions, "ownerless")


_UNKNOWN = "claude-sonnet-99"
_NOTE = "not in the rate table yet"


def test_the_card_names_models_whose_rate_is_estimated(sessions):
    """요율표에 없는 모델이 이번 달 금액에 들었으면 카드가 그 모델을 «추정» 으로 적는다 (#1905 ③c).

    같은 모델을 여러 번 불러도 이름은 한 번이고, 요율표에 있는 모델은 적지 않는다.
    """
    with sessions() as db:
        _call(db, 0.01, 1_000)
        _call(db, 0.02, 2_000, model=_UNKNOWN)
        _call(db, 0.03, 3_000, model=_UNKNOWN)
        db.commit()
    html = _page(sessions, "owned")
    assert "$0.0600" in html
    note = html[html.index(_NOTE):].split("</p>", 1)[0]
    assert note.count(_UNKNOWN) == 1
    assert "claude-sonnet-5" not in note


def test_the_card_has_no_estimate_note_when_no_cost_was_estimated(sessions):
    """이 카드의 금액에 들지 않은 호출(다른 리포 · 인사이트 · 지난달)이나 토큰 0 인 실패는 표시를 켜지 않는다."""
    month_start = _now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    with sessions() as db:
        _call(db, 0.01, 1_000)
        _call(db, 0.02, 2_000, model=_UNKNOWN, repo_id=2)
        _call(db, 0.02, 2_000, model=_UNKNOWN, user_id=OWNER_ID)
        _call(db, 0.02, 2_000, model=_UNKNOWN, at=month_start - timedelta(seconds=1))
        db.add(ClaudeApiCall(model=_UNKNOWN, status="error", input_tokens=0, output_tokens=0, cost_usd=0.0,
                             repo_id=1, created_at=_now()))
        db.commit()
    html = _page(sessions, "owned")
    assert "$0.0100" in html
    assert _NOTE not in html


def test_no_estimate_note_when_the_card_shows_no_amount(sessions):
    """카드가 «데이터 없음» 이면(입력 · 출력 토큰 합 0) 추정 표시도 없다 — 가리킬 금액이 없다."""
    with sessions() as db:
        db.add(ClaudeApiCall(model=_UNKNOWN, status="success", input_tokens=0, output_tokens=0,
                             cache_read_tokens=1_000_000, cost_usd=0.10, repo_id=1, created_at=_now()))
        db.commit()
    html = _page(sessions, "owned")
    assert "no token-tracked analyses this month" in html
    assert _NOTE not in html


@pytest.mark.parametrize("locale, same_line", [("ko", "같은 계열"), ("en", "same line"), ("ja", "同じ系列")])
@pytest.mark.parametrize("key", ["repo_detail.cost.rate_estimated", "notifier.models.rate_estimated"])
def test_estimate_wording_holds_for_a_model_of_no_known_line(key, locale, same_line):
    """계열을 모르는 모델은 Sonnet 요율로 매긴다 — 문구가 «같은 계열» 이라고 단정하면 그때 틀린다."""
    text = get_text(key, locale, models=_UNKNOWN)
    assert text != key
    assert same_line not in text
