"""설정 · 리포 추가 · 삭제 · 로그아웃은 동기 DB 를 이벤트 루프 밖에서 쓰고, GitHub 을 기다리는 동안 연결을 쥐지 않는다.

루프 위의 문장은 그동안 다른 요청(웹훅 포함)을 모두 세우고, 쥔 채 기다린 연결은 풀(기본 5)을 말린다.
계기 — 실제 SQLite 파일과 `QueuePool`. 문장마다 실행 스레드를 적고, GitHub 가짜가 불릴 때 풀에서 나가 있는 연결을 센다.
These page routes run sync DB off the event loop and hold no pooled connection while awaiting GitHub, measured on a
real file database and QueuePool.
"""
# pylint: disable=redefined-outer-name
from __future__ import annotations

import threading
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import QueuePool

from src.auth import github as auth_github
from src.auth.session import CurrentUser, require_login
from src.database import Base, FailoverSessionFactory
from src.main import app
from src.models.repo_config import RepoConfig
from src.models.repository import Repository
from src.models.user import User
from src.ui import _helpers
from src.ui.routes import actions, add_repo, settings
from src.webhook import _helpers as webhook_helpers

_MINE = "me/mine"
_UNOWNED = "me/unowned"
_HOOK_URL = "https://old.example/webhooks/github"


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """사용자 둘 · 내 리포 · 소유자 없는 리포 + 문장별 스레드와 GitHub 호출 때의 연결 수 기록."""
    engine = create_engine(f"sqlite:///{tmp_path / 'pages.db'}", poolclass=QueuePool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    make = FailoverSessionFactory(engine)  # 앱과 같은 세션 설정 / the app's own session settings
    with make() as db:
        db.add_all([User(id=1, github_id="1", github_login="me", email="me@x.com", display_name="Me",
                         github_access_token="stored"),
                    User(id=2, github_id="2", github_login="you", email="you@x.com", display_name="You")])
        db.flush()
        db.add_all([Repository(full_name=_MINE, user_id=1, webhook_id=7, webhook_secret="old"),
                    Repository(full_name=_UNOWNED)])
        db.commit()
    w = SimpleNamespace(make=make, engine=engine, sql_threads=[], held=[], during=None)

    def on_sql(*_args):
        w.sql_threads.append(threading.current_thread())

    def github(result):
        async def call(*_args, **_kwargs):
            w.held.append(engine.pool.checkedout())
            if w.during:
                w.during()
            return result
        return call

    event.listen(engine, "before_cursor_execute", on_sql)
    for module in (settings, add_repo, actions, auth_github, webhook_helpers):
        monkeypatch.setattr(module, "SessionLocal", make)
    hooks = [{"id": 7, "config": {"url": _HOOK_URL}}]
    for module, name, result in (
        (settings, "_detect_stale_webhook", False), (settings, "commit_scamanager_files", True),
        (settings, "list_webhooks", hooks), (settings, "delete_webhook", True), (settings, "create_webhook", 99),
        (add_repo, "list_user_repos", [{"full_name": _UNOWNED}]), (add_repo, "create_webhook", 98),
        (add_repo, "commit_scamanager_files", True), (_helpers, "delete_webhook", True),
    ):
        monkeypatch.setattr(module, name, github(result))
    monkeypatch.setitem(app.dependency_overrides, require_login, lambda: CurrentUser(
        id=1, github_login="me", email="me@x.com", display_name="Me", plaintext_token="t"))
    monkeypatch.setattr(add_repo, "_user_repos_cache", {}, raising=False)
    yield w
    engine.dispose()


async def _send(method: str, url: str, data: dict | None = None) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        return await client.request(method, url, data=data)


async def _logout() -> httpx.Response:
    return await auth_github.logout(SimpleNamespace(session={"user_id": 1}, headers={}))


def _repo(world, name: str) -> Repository | None:
    with world.make() as db:
        return db.query(Repository).filter_by(full_name=name).one_or_none()


_BASE = "/repos/me%2Fmine"
_REQUESTS = {
    # 이름: (요청, 상태, GitHub 을 부르는가) / name: (request, status, awaits GitHub)
    "settings": (lambda: _send("GET", f"{_BASE}/settings"), 200, True),
    "save": (lambda: _send("POST", f"{_BASE}/settings", {"pr_review_comment": "on"}), 303, False),
    "reinstall-hook": (lambda: _send("POST", f"{_BASE}/reinstall-hook"), 303, True),
    "reinstall-webhook": (lambda: _send("POST", f"{_BASE}/reinstall-webhook"), 303, True),
    "delete": (lambda: _send("POST", f"{_BASE}/delete"), 303, True),
    "add-new": (lambda: _send("POST", "/repos/add", {"repo_full_name": "me/new"}), 303, True),
    "claim": (lambda: _send("POST", "/repos/add", {"repo_full_name": _UNOWNED}), 303, True),
    "repo-list": (lambda: _send("GET", "/api/github/repos"), 200, True),
    "logout": (_logout, 302, False),
}


@pytest.mark.parametrize("name", _REQUESTS)
async def test_a_page_route_leaves_the_loop_free_and_the_pool_full(world, name):
    """🔴 문장은 모두 루프 밖에서 돌고, GitHub 을 기다리는 동안 쥔 연결은 0개다."""
    request, status, awaits_github = _REQUESTS[name]
    response = await request()
    assert response.status_code == status
    assert world.sql_threads, "문장이 하나도 기록되지 않았다(공허)"
    assert bool(world.held) is awaits_github, world.held
    on_loop = [t for t in world.sql_threads if t is threading.current_thread()]
    assert not on_loop, f"루프에서 돈 문장 {len(on_loop)}/{len(world.sql_threads)}"
    assert not any(world.held), f"GitHub 을 기다리며 쥔 연결 {world.held}"


async def test_the_instruments_see_a_statement_on_the_loop_and_a_held_connection(world):
    """대조 — 루프에서 돈 문장과 쥔 연결을 계기가 잡는다."""
    with world.make() as db:
        db.execute(text("SELECT 1"))
        await settings.list_webhooks("t", _MINE)
    assert world.sql_threads == [threading.current_thread()] and world.held == [1]


async def test_the_page_routes_still_write_what_they_wrote(world):
    """옮긴 뒤에도 저장되는 값은 같다."""
    await _REQUESTS["claim"][0]()
    await _REQUESTS["reinstall-webhook"][0]()
    await _REQUESTS["add-new"][0]()
    await _REQUESTS["save"][0]()
    await _REQUESTS["logout"][0]()
    assert _repo(world, _UNOWNED).user_id == 1
    mine, new = _repo(world, _MINE), _repo(world, "me/new")
    assert mine.webhook_id == 99 and mine.webhook_secret != "old"
    assert (new.user_id, new.webhook_id) == (1, 98)
    with world.make() as db:
        assert db.query(RepoConfig).filter_by(repo_full_name=_MINE).one().railway_webhook_token
        assert db.get(User, 1).github_access_token is None
    await _REQUESTS["delete"][0]()
    assert _repo(world, _MINE) is None


@pytest.mark.parametrize("name", ["reinstall-webhook", "delete", "claim"])
async def test_a_repo_that_changed_hands_during_the_github_call_is_left_alone(world, name):
    """🔴 GitHub 을 기다리는 동안 다른 사용자의 리포가 됐으면 쓰지 않는다 — 다시 연 세션에서 권한을 다시 본다."""
    target = _UNOWNED if name == "claim" else _MINE

    def change_hands():
        with world.make() as db:
            db.query(Repository).filter_by(full_name=target).update({"user_id": 2})
            db.commit()

    world.during = change_hands
    response = await _REQUESTS[name][0]()
    after = _repo(world, target)
    assert after is not None and after.user_id == 2
    assert after.webhook_secret in ("old", None)
    if name == "claim":
        assert response.headers["location"] == "/repos/add?error=already_registered"
    else:
        assert response.status_code == 404


@pytest.mark.parametrize("name, full_name", [("reinstall-webhook", _MINE), ("add-new", "me/new")])
async def test_deliveries_are_checked_with_the_new_secret_right_away(world, name, full_name):
    """🔴 비밀값을 바꾸면 캐시된 옛 값을 바로 버린다 — 남으면 최대 5분 동안 새 웹훅의 배달이 모두 401 이다."""
    before = webhook_helpers.get_webhook_secret(full_name)
    other = webhook_helpers.get_webhook_secret(_UNOWNED)
    await _REQUESTS[name][0]()
    stored = _repo(world, full_name).webhook_secret
    assert stored != before
    assert webhook_helpers.get_webhook_secret(full_name) == stored
    world.sql_threads.clear()
    assert webhook_helpers.get_webhook_secret(_UNOWNED) == other and not world.sql_threads, "다른 리포의 캐시까지 비웠다"


@pytest.mark.parametrize("name, location", [("claim", f"/repos/{_UNOWNED}"), ("delete", "/?deleted=1")])
async def test_my_own_overlapping_request_is_not_an_error(world, name, location):
    """🔴 탭 두 개에서 같은 등록 · 삭제를 겹쳐 보내면 늦은 쪽도 성공이다 — 원하던 결과가 이미 됐다."""
    def the_other_tab_finishes():
        with world.make() as db:
            if name == "claim":
                db.query(Repository).filter_by(full_name=_UNOWNED).update({"user_id": 1})
            else:
                db.query(Repository).filter_by(full_name=_MINE).delete()
            db.commit()

    world.during = the_other_tab_finishes
    response = await _REQUESTS[name][0]()
    assert (response.status_code, response.headers.get("location")) == (303, location)


@pytest.mark.parametrize("name", ["save", "reinstall-hook"])
async def test_two_first_writes_of_the_settings_row_both_succeed(world, name):
    """🔴 설정 행이 없는 리포에 두 요청이 겹쳐 행을 만들면, 진 쪽은 다시 읽어 저장한다(500 이 아니다)."""
    lost = []

    def the_other_tab_inserts_first(_conn, _cursor, statement, *_args):
        if statement.startswith("INSERT INTO repo_configs") and not lost:
            lost.append(statement)
            with world.make() as db:
                db.add(RepoConfig(repo_full_name=_MINE, hook_token="theirs"))
                db.commit()

    event.listen(world.engine, "before_cursor_execute", the_other_tab_inserts_first)
    response = await _REQUESTS[name][0]()
    assert lost, "겹침이 만들어지지 않았다(공허)"
    assert response.status_code == 303 and "error" not in response.headers["location"]
    with world.make() as db:
        row = db.query(RepoConfig).filter_by(repo_full_name=_MINE).one()
        assert row.hook_token == "theirs"
        assert row.pr_review_comment or name != "save"


async def test_two_users_claiming_at_once_leave_one_owner(world):
    """🔴 확인과 저장 사이에 다른 사용자가 등록을 마치면 덮어쓰지 않는다 — 확인과 저장이 한 문장이다."""
    other = []

    def the_other_user_commits_first(_conn, _cursor, statement, *_args):
        if statement.startswith("UPDATE repositories") and not other:
            other.append(statement)
            with world.make() as db:
                db.query(Repository).filter_by(full_name=_UNOWNED).update({"user_id": 2})
                db.commit()

    event.listen(world.engine, "before_cursor_execute", the_other_user_commits_first)
    response = await _REQUESTS["claim"][0]()
    assert other, "겹침이 만들어지지 않았다(공허)"
    assert response.headers["location"] == "/repos/add?error=already_registered"
    assert _repo(world, _UNOWNED).user_id == 2


async def test_delete_leaves_a_repo_that_was_registered_again_meanwhile(world):
    """🔴 GitHub 을 기다리는 동안 지우고 다시 등록한 리포는 지우지 않는다 — 지우겠다고 한 그 행이 아니다."""
    def register_again():
        with world.make() as db:
            db.query(Repository).filter_by(full_name=_MINE).delete()
            db.add(Repository(full_name=_MINE, user_id=1, webhook_id=8))
            db.commit()

    world.during = register_again
    response = await _REQUESTS["delete"][0]()
    assert response.status_code == 303
    assert _repo(world, _MINE).webhook_id == 8
