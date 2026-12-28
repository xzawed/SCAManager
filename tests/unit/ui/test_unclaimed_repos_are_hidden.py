"""소유자가 없는 저장소는 관리자의 안내에만 보이고, GitHub 관리 권한이 있는 사람만 등록한다 ([WBS] #2053 A-4).

진짜 앱을 파일 SQLite 위에서 부른다. 저장소를 받는 라우트는 손으로 적지 않고 앱의 라우트 표에서 고른다.
A repository without an owner is shown only in the admins' notice, and only a GitHub admin of it can claim it.
"""
# pylint: disable=redefined-outer-name
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from src.api import issue_registration
from src.auth.session import CurrentUser, get_current_user, require_login
from src.config import settings
from src.database import Base
from src.main import app
from src.models.analysis import Analysis
from src.models.analysis_feedback import AnalysisFeedback
from src.models.repo_config import RepoConfig
from src.models.repository import Repository
from src.models.user import User
from src.repositories import analysis_feedback_repo, repository_repo
from src.services import dashboard_service
from src.ui.routes import actions, add_repo, dashboard, detail, overview, repo_insights
from src.ui.routes import settings as settings_routes
from tests.unit._route_helpers import registered_paths

_MINE, _UNOWNED, _THEIRS = "me/mine", "org/unowned", "you/theirs"
_ME = CurrentUser(id=1, github_login="me", email="me@x.test", display_name="Me", plaintext_token="t")


@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'hidden.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine)
    with make() as db:
        for n, login in ((1, "me"), (2, "you")):
            db.add(User(id=n, github_id=str(n), github_login=login, email=f"{login}@x.test", display_name=login))
        db.flush()
        for n, name, owner in ((1, _MINE, 1), (2, _UNOWNED, None), (3, _THEIRS, 2)):
            db.add(Repository(id=n, full_name=name, user_id=owner))
            db.flush()
            db.add(Analysis(id=n, repo_id=n, commit_sha=f"{n}" * 40, score=70, grade="B", result={},
                            created_at=datetime.now(timezone.utc)))
        db.commit()
    for module in (actions, add_repo, dashboard, detail, overview, repo_insights, settings_routes, issue_registration):
        for name in ("SessionLocal", "WorkerSessionLocal"):
            if hasattr(module, name):
                monkeypatch.setattr(module, name, make)

    def session():
        with make() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, require_login, lambda: _ME)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: _ME)
    monkeypatch.setitem(app.dependency_overrides, repo_insights._get_db, session)  # pylint: disable=protected-access
    monkeypatch.setattr(issue_registration, "get_current_user", lambda _request: _ME)
    yield make
    engine.dispose()


_client = TestClient(app, follow_redirects=False)

# 화면이 저장소 이름을 받는 자리 전부 — (메서드, 경로). 자동화용 `/api/` 는 API 키로 지킨다.
_REPO_ROUTES = sorted(
    (method.upper(), path) for path, methods in app.openapi()["paths"].items()
    if path.startswith("/repos/{repo_name}") for method in methods
)


def _call(method: str, path: str, repo: str, analysis_id: int):
    url = path.replace("{repo_name}", repo).replace("{analysis_id}", str(analysis_id))
    body = {"json": {"thumbs": 1}} if path.endswith("/feedback") and method == "POST" else {}
    return _client.request(method, url, **body)


@pytest.mark.parametrize(("method", "path"), _REPO_ROUTES)
def test_every_repo_page_is_missing_without_an_owner(world, method, path):
    """소유자 없는 저장소는 남의 저장소와 똑같이 404 다 — 읽기든 쓰기든, 새 라우트가 생겨도."""
    assert _call(method, path, _UNOWNED, 2).status_code == 404
    assert _call(method, path, _THEIRS, 3).status_code == 404
    with world() as db:
        assert db.query(Repository).filter_by(full_name=_UNOWNED).one().user_id is None


def test_the_route_list_is_not_empty_and_my_own_pages_open(world):
    """대조 — 고른 것이 앱에 등록된 저장소 경로 전부이고, 내 저장소의 화면은 모두 열린다."""
    registered = {p.replace(":path}", "}") for p in registered_paths(app) if p.startswith("/repos/{repo_name")}
    assert registered and {path for _, path in _REPO_ROUTES} == registered
    opened = {path: _call("GET", path, _MINE, 1).status_code for method, path in _REPO_ROUTES if method == "GET"}
    assert all(status in (200, 303) for status in opened.values()), opened


def test_issue_registration_does_not_see_it(world):
    """이슈 등록 상태 조회와 등록도 같은 규칙이다."""
    assert _client.get("/api/issues/status", params={"analysis_id": 2}).status_code == 404
    assert _client.get("/api/issues/status", params={"analysis_id": 1}).status_code == 200


def test_lists_and_totals_leave_it_out(world):
    """목록과 대시보드 집계에 소유자 없는 저장소가 섞이지 않는다."""
    with world() as db:
        assert [r.full_name for r in repository_repo.find_all_by_user(db, 1)] == [_MINE]
        kpi = dashboard_service.dashboard_kpi(db, 7, user_id=1)
    assert (kpi["analysis_count"]["value"], kpi["active_repos"]["total"]) == (1, 1)


def test_the_feedback_table_leaves_it_out(world):
    """첫 화면의 점수 정합도 표도 소유자 없는 저장소의 피드백은 세지 않는다. / nor does the score-feedback table."""
    with world() as db:
        db.add_all([AnalysisFeedback(analysis_id=1, user_id=1, thumbs=-1),
                    AnalysisFeedback(analysis_id=2, user_id=1, thumbs=1)])
        db.commit()
        table = analysis_feedback_repo.get_calibration_by_score_range(db)
    assert table["60-74"] == {"count": 1, "up_ratio": 0.0}


@pytest.mark.parametrize(("admins", "shown"), [("me@x.test", True), ("someone@x.test", False), ("", False)])
def test_only_an_admin_is_told_which_repos_wait_for_an_owner(world, monkeypatch, admins, shown):
    """첫 화면의 안내는 관리자에게만 간다 — 이름도 보통 사용자의 응답에는 없다."""
    monkeypatch.setattr(settings, "saas_admin_emails", admins)
    page = _client.get("/").text
    assert _MINE in page
    assert (_UNOWNED in page) is shown
    assert _THEIRS not in page


def test_the_first_page_survives_a_failed_notice(world, monkeypatch):
    """안내는 덤이다 — 그 조회가 실패해도 관리자의 첫 화면은 열린다. / The notice failing must not take the page down."""
    def down():
        raise OperationalError("SELECT 1", {}, Exception("worker db down"))

    monkeypatch.setattr(settings, "saas_admin_emails", "me@x.test")
    monkeypatch.setattr(overview, "WorkerSessionLocal", down)
    page = _client.get("/")
    assert page.status_code == 200
    assert _MINE in page.text and _UNOWNED not in page.text


_DENIED = "/repos/add?error=admin_required"


@pytest.mark.parametrize(("listed", "location", "owner"), [
    ([{"full_name": _UNOWNED, "admin": True}], f"/repos/{_UNOWNED}", 1),
    ([{"full_name": _UNOWNED, "admin": False}], _DENIED, None),
    ([{"full_name": _UNOWNED}], _DENIED, None),
    ([], _DENIED, None),
], ids=["admin", "read-only", "permissions-missing", "not-listed"])
def test_claiming_needs_admin_rights_on_github(world, monkeypatch, listed, location, owner):
    """볼 수만 있는 저장소는 등록하지 못한다. 권한이 응답에 없으면 없는 것으로 본다."""
    async def user_repos(_token):
        return listed

    monkeypatch.setattr(add_repo, "list_user_repos", user_repos)
    response = _client.post("/repos/add", data={"repo_full_name": _UNOWNED})
    assert (response.status_code, response.headers["location"]) == (303, location)
    with world() as db:
        assert db.query(Repository).filter_by(full_name=_UNOWNED).one().user_id == owner


def test_the_owner_sees_every_saved_channel_value(world, monkeypatch):
    """설정 화면은 소유자에게 저장된 값을 모두 채워 준다 — 비면 저장할 때 지워진다."""
    async def not_stale(**_kwargs):
        return False

    monkeypatch.setattr(settings_routes, "_detect_stale_webhook", not_stale)
    saved = {name: f"https://hooks.example.com/{name}" for name in settings_routes.WEBHOOK_URL_FIELDS}
    saved |= {"notify_chat_id": "-100777", "email_recipients": "team@x.test", "railway_webhook_token": "tok-abc"}
    with world() as db:
        db.add(RepoConfig(repo_full_name=_MINE, **saved))
        db.commit()
    page = _client.get(f"/repos/{_MINE}/settings").text
    assert [name for name, value in saved.items() if value not in page] == []
