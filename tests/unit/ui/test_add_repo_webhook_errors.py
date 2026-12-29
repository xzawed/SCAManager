"""새 저장소 등록에서 GitHub 이 웹훅을 거절하거나 닿지 않을 때 — 까닭 없는 500 이 아니라 안내를 준다 ([WBS] #2119 P2-7).

웹훅 생성 함수를 바꿔치지 않고 GitHub 의 응답만 흉내 낸다 — 실제 예외 종류가 그대로 라우트에 닿는다.
Only GitHub's response is faked, so the route sees the exceptions the real client raises.
"""
# pylint: disable=redefined-outer-name
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.auth.session import CurrentUser, require_login
from src.database import Base
from src.github_client import repos
from src.main import app
from src.models.repository import Repository
from src.models.user import User
from src.ui.routes import add_repo

_TOKEN = "tok-in-memory-only"
_NAME = "org/new"
_ME = CurrentUser(id=1, github_login="me", email="me@x.test", display_name="Me", plaintext_token=_TOKEN)
_client = TestClient(app, follow_redirects=False, raise_server_exceptions=False)


@pytest.fixture()
def github(tmp_path, monkeypatch):
    """GitHub 의 답을 정하는 함수를 준다 — `answer(응답 또는 예외)`. / Sets what GitHub answers."""
    engine = create_engine(f"sqlite:///{tmp_path / 'add.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine)
    with make() as db:
        db.add(User(id=1, github_id="1", github_login="me", email="me@x.test", display_name="Me"))
        db.commit()
    monkeypatch.setattr(add_repo, "SessionLocal", make)
    monkeypatch.setattr(add_repo, "WorkerSessionLocal", make)
    monkeypatch.setitem(app.dependency_overrides, require_login, lambda: _ME)

    async def no_files(*_args):
        return False

    monkeypatch.setattr(add_repo, "commit_scamanager_files", no_files)

    def answer(result):
        def handle(request):
            assert request.method == "POST" and request.url.path == f"/repos/{_NAME}/hooks"
            if isinstance(result, Exception):
                raise result
            return result

        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        monkeypatch.setattr(repos, "get_http_client", lambda: client)

        def stored():
            with make() as db:
                return [r.full_name for r in db.query(Repository).all()]
        return stored

    yield answer
    engine.dispose()


def _register():
    return _client.post("/repos/add", data={"repo_full_name": _NAME})


# GitHub 은 권한이 없으면 저장소가 없는 것처럼 404 를 주기도 한다 / GitHub hides missing rights behind a 404
@pytest.mark.parametrize("status", (403, 404))
def test_missing_admin_rights_send_the_user_back_with_the_reason(github, status):
    stored = github(httpx.Response(status, json={"message": "Must have admin rights to Repository."}))
    resp = _register()
    assert (resp.status_code, resp.headers.get("location")) == (303, "/repos/add?error=admin_required")
    assert stored() == []


_UPSTREAM = {
    "만료된 토큰": httpx.Response(401, json={"message": "Bad credentials"}),
    "속도 제한 403 — 남은 횟수 0": httpx.Response(403, headers={"x-ratelimit-remaining": "0"}, json={}),
    "속도 제한 403 — 잠시 뒤에": httpx.Response(403, headers={"retry-after": "60"}, json={}),
    "속도 제한 429": httpx.Response(429, json={}),
    "검증 실패": httpx.Response(422, json={"message": "Validation Failed"}),
    "서버 오류": httpx.Response(500),
    "시간 초과": httpx.ReadTimeout(f"timed out {_TOKEN}"),
    "연결 실패": httpx.ConnectError(f"refused {_TOKEN}"),
    "JSON 이 아닌 답": httpx.Response(201, text="<html>"),
    "id 없는 답": httpx.Response(201, json={}),
}


@pytest.mark.parametrize("case", _UPSTREAM)
def test_an_upstream_failure_is_a_502_with_a_message_and_never_the_token(github, case, caplog):
    stored = github(_UPSTREAM[case])
    resp = _register()
    assert resp.status_code == 502
    assert "GitHub" in resp.text
    assert _TOKEN not in resp.text
    assert _TOKEN not in caplog.text
    assert stored() == []


def test_a_created_webhook_still_registers_the_repository(github):
    """대조 — 웹훅이 만들어지면 그대로 등록된다. / Control: the normal path still registers."""
    stored = github(httpx.Response(201, json={"id": 77}))
    resp = _register()
    assert (resp.status_code, resp.headers["location"]) == (303, "/repos/org%2Fnew")
    assert stored() == [_NAME]
