"""실제 앱의 `/api` 라우트는 자격 없는 요청을 모두 거절한다 — 라우터에서 인증 배선이 떨어지면 red 다.

`tests/unit/api/test_auth.py` 는 장난감 앱에서 의존성만 재고, 나머지 스위트는 `API_AUTH_DISABLED=1` 로 돈다. 그래서
라우터의 `dependencies=[require_api_key]` 가 빠져도 아무 시험이 알리지 못했다. 라우트 목록은 앱의 OpenAPI 에서 읽는다 —
라우트를 더하면 저절로 대상이 된다(스키마에서 숨긴 라우트는 못 본다 — 지금은 없다).
Every `/api` route of the real app must refuse an anonymous request; the routes come from the app's own OpenAPI document.
"""
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.auth.session import CurrentUser, require_login
from src.config import settings
from src.database import Base
from src.main import app

_KEY = "k" * 24
# 자격을 핸들러 안에서 보는 라우트 — 입력 검증(422)을 지나 그 자리까지 가게 하는 값
# Routes that check credentials inside the handler need input that gets past validation.
_INPUT = {
    ("GET", "/api/hook/verify"): {"params": {"repo": "owner/repo"}},
    ("POST", "/api/hook/result"): {"json": {"repo": "owner/repo", "token": "wrong", "commit_sha": "a" * 40, "ai_result": {}}},
    ("GET", "/api/issues/status"): {"params": {"analysis_id": 1}},
    ("POST", "/api/issues/register"): {"json": {
        "analysis_id": 1, "issue_type": "ai_suggestion", "title": "t", "body": "b", "labels": []}},
}


def _operations() -> list[tuple[str, str]]:
    return sorted((method.upper(), path) for path, item in app.openapi()["paths"].items()
                  if path.startswith("/api/") for method in item)


@pytest.fixture()
def client(monkeypatch):
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    monkeypatch.setattr("src.api.hook.SessionLocal", sessionmaker(bind=engine))
    for name, value in (("api_key", _KEY), ("api_auth_disabled", False), ("internal_cron_api_key", _KEY),
                        ("telegram_webhook_secret", _KEY)):
        monkeypatch.setattr(settings, name, value)
    yield TestClient(app, raise_server_exceptions=False, follow_redirects=False)
    engine.dispose()


def _ask(client, method, path, **extra):
    return client.request(method, re.sub(r"\{[^}]+\}", "1", path), **{**_INPUT.get((method, path), {}), **extra})


def test_the_list_reaches_every_kind_of_api_route():
    """목록이 비거나 한 라우터가 통째로 빠지면 아래 시험이 재는 것이 없다 / the measured list must not be hollow."""
    paths = {path for _, path in _operations()}
    assert {"/api/repos/{repo_name}", "/api/repos/{repo_name}/stats", "/api/internal/cron/weekly", "/api/hook/result",
            "/api/admin/operations", "/api/issues/register", "/api/webhook/telegram"} <= paths
    assert {"/admin/rls-audit", "/api/admin/rls-audit"} <= set(_admin_pages())
    assert set(_INPUT) <= set(_operations()), "사라진 라우트의 입력이 남았다"


@pytest.mark.parametrize(("method", "path"), _operations())
def test_an_anonymous_request_is_refused(client, method, path):
    response = _ask(client, method, path)
    signed_out = response.status_code == 302 and response.headers["location"] == "/auth/github"
    assert response.status_code in (401, 403) or signed_out, (response.status_code, response.text[:200])


@pytest.mark.parametrize("path", ["/api/repos", "/api/internal/cron/weekly"])
def test_the_right_key_is_not_refused(client, path, monkeypatch):
    """계기를 뒤집는다 — 맞는 키에도 401 이면 위 시험은 배선이 아니라 다른 것을 잰 것이다."""
    async def done(*_args, **_kwargs):
        return {}
    monkeypatch.setattr("src.api.internal_cron.run_weekly_reports", done)
    method = "POST" if "cron" in path else "GET"
    assert _ask(client, method, path, headers={"X-API-Key": _KEY}).status_code not in (401, 403)


def _admin_pages() -> list[str]:
    return sorted(path for path, item in app.openapi()["paths"].items()
                  if re.match(r"(/api)?/admin/", path) and "get" in item)


@pytest.mark.parametrize("path", _admin_pages())
def test_a_signed_in_user_who_is_not_an_admin_is_refused(client, monkeypatch, path):
    """로그인만으로 관리자 화면이 열리지 않는다 — `require_admin` 이 `require_login` 으로 약해지면 red 다."""
    member = CurrentUser(id=2, github_login="member", email="member@example.com", display_name="M", plaintext_token="x")
    monkeypatch.setattr("src.auth.session.require_login", lambda request: member)
    monkeypatch.setitem(app.dependency_overrides, require_login, lambda: member)
    monkeypatch.setattr(settings, "saas_admin_emails", "admin@example.com")
    assert client.get(path).status_code == 403
