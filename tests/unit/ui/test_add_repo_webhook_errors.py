"""저장소 등록에서 GitHub 이 거절하거나 닿지 않을 때 — 오류 상태가 아니라 등록 화면의 안내를 준다 ([WBS] #2119 P2-7 · P2-63).

GitHub 을 부르는 함수를 바꿔치지 않고 GitHub 의 응답만 흉내 낸다 — 실제 예외 종류가 그대로 라우트에 닿는다.
Only GitHub's response is faked, so the route sees the exceptions the real client raises.
"""
# pylint: disable=redefined-outer-name
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient
from markupsafe import escape
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.auth.session import CurrentUser, require_login
from src.database import Base
from src.github_client import repos
from src.i18n.loader import get_text
from src.main import app
from src.models.repository import Repository
from src.models.user import User
from src.ui.routes import add_repo

_TOKEN = "tok-in-memory-only"
_NAME = "org/new"
_UNOWNED = "org/unowned"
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

    def answer(result, *, call=("POST", f"/repos/{_NAME}/hooks")):
        def handle(request):
            assert (request.method, request.url.path) == call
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


def _register(name=_NAME):
    return _client.post("/repos/add", data={"repo_full_name": name})


def test_a_hidden_repository_means_missing_admin_rights(github):
    """GitHub 은 권한이 없으면 저장소가 없는 것처럼 404 를 준다. / GitHub hides missing rights behind a 404."""
    stored = github(httpx.Response(404, json={"message": "Not Found"}))
    resp = _register()
    assert (resp.status_code, resp.headers.get("location")) == (303, "/repos/add?error=admin_required")
    assert stored() == []


# 403 은 관리자에게도 온다 — 까닭을 권한 하나로 단정하지 않는다 / admins get 403 too, so do not blame rights alone
_REFUSED = {
    "보관된 저장소": httpx.Response(403, json={"message": "Repository was archived so is read-only."}),
    "조직의 앱 접근 제한": httpx.Response(403, json={"message": "the `org` organization has enabled OAuth App access restrictions"}),
    "SSO 미승인": httpx.Response(403, headers={"x-github-sso": "required; url=https://x.test"}, json={}),
    "관리 권한 없음": httpx.Response(403, json={"message": "Must have admin rights to Repository."}),
    "본문이 JSON 이 아님": httpx.Response(403, text="<html>"),
    "본문이 객체가 아님": httpx.Response(403, json=["x"]),
}


@pytest.mark.parametrize("case", _REFUSED)
def test_a_refusal_does_not_claim_a_single_cause(github, case):
    stored = github(_REFUSED[case])
    resp = _register()
    assert (resp.status_code, resp.headers.get("location")) == (303, "/repos/add?error=github_refused")
    assert stored() == []


@pytest.mark.parametrize("code", ("github_refused", "webhook_failed", "github_unavailable", "unknown"))
@pytest.mark.parametrize("locale", ("ko", "en", "ja"))
def test_the_page_turns_the_error_code_into_words(github, locale, code):
    """화면이 코드를 글로 바꾼다 — 짝이 없으면 까닭 대신 일반 문구가 보인다. / An unmapped code shows only the generic text."""
    github(httpx.Response(500))
    page = _client.get("/repos/add", cookies={"preferred_language": locale}).text
    name = "".join(part.capitalize() for part in code.split("_"))
    assert f'data-i18n-error-{code.replace("_", "-")}="{escape(get_text(f"add_repo.error_{code}", locale))}"' in page
    assert (f"{code}: I18N.error{name}" if code != "unknown" else ": I18N.errorUnknown;") in page
    assert f"error{name}: i18nForm.dataset.i18nError{name}" in page


_UPSTREAM = {
    "만료된 토큰": httpx.Response(401, json={"message": "Bad credentials"}),
    "속도 제한 403 — 남은 횟수 0": httpx.Response(403, headers={"x-ratelimit-remaining": "0"}, json={}),
    "속도 제한 403 — 잠시 뒤에": httpx.Response(403, headers={"retry-after": "60"}, json={}),
    "2차 속도 제한 403 — 헤더 없음": httpx.Response(403, json={"message": "You have exceeded a secondary rate limit."}),
    "속도 제한 429": httpx.Response(429, json={}),
    "검증 실패": httpx.Response(422, json={"message": "Validation Failed"}),
    "서버 오류": httpx.Response(500),
    "시간 초과": httpx.ReadTimeout(f"timed out {_TOKEN}"),
    "연결 실패": httpx.ConnectError(f"refused {_TOKEN}"),
    "JSON 이 아닌 답": httpx.Response(201, text="<html>"),
    "id 없는 답": httpx.Response(201, json={}),
    "객체가 아닌 답 — 배열": httpx.Response(201, json=["x"]),
    "객체가 아닌 답 — null": httpx.Response(201, text="null"),
    "해독할 수 없는 문자셋의 403": httpx.Response(403, headers={"content-type": "text/plain; charset=base64"},
                                                  content=b"rate limit x"),
}


@pytest.mark.parametrize("case", _UPSTREAM)
def test_an_upstream_failure_returns_to_the_page_with_guidance_and_never_the_token(github, case, caplog):
    """오류 상태로 답하면 이 화면은 일반 문구만 띄운다 — 등록 화면으로 돌려보내야 안내가 보인다.
    An error status only shows the generic notice here, so the guidance needs a redirect."""
    stored = github(_UPSTREAM[case])
    resp = _register()
    assert (resp.status_code, resp.headers.get("location")) == (303, "/repos/add?error=webhook_failed")
    assert _TOKEN not in resp.text
    assert "웹훅 생성 실패" in caplog.text, "로그가 비어 있으면 아래 단언이 공허하다"
    assert _TOKEN not in caplog.text
    assert stored() == []


# witness-corpus: 속도 제한인데 헤더도 «rate limit» 문구도 없어 거절로 읽는 GitHub 의 옛 글 — «알려진 한계», 그래도 500 은 아니다
_UNRECOGNISED_LIMITS = (
    "You have triggered an abuse detection mechanism. Please wait a few minutes before you try again.",
    "You have triggered an abuse detection mechanism and have been temporarily blocked from content creation.",
)


@pytest.mark.parametrize("message", _UNRECOGNISED_LIMITS)
def test_a_limit_we_cannot_recognise_still_gets_guidance_not_a_500(github, message):
    stored = github(httpx.Response(403, json={"message": message}))
    resp = _register()
    assert (resp.status_code, resp.headers.get("location")) == (303, "/repos/add?error=github_refused")
    assert stored() == []


@pytest.mark.parametrize("answer, reason", [
    (httpx.Response(401, json={}), "HTTPStatusError 401"),
    (httpx.Response(422, json={}), "HTTPStatusError 422"),
    (httpx.ConnectError(f"refused {_TOKEN}"), "ConnectError"),
])
def test_a_failed_webhook_logs_the_status(github, answer, reason, caplog):
    github(answer)
    _register()
    assert f"add_repo: 웹훅 생성 실패 ({_NAME}): {reason}" in [r.getMessage() for r in caplog.records]


def test_a_created_webhook_still_registers_the_repository(github):
    """대조 — 웹훅이 만들어지면 그대로 등록된다. / Control: the normal path still registers."""
    stored = github(httpx.Response(201, json={"id": 77}))
    resp = _register()
    assert (resp.status_code, resp.headers["location"]) == (303, "/repos/org%2Fnew")
    assert stored() == [_NAME]


_LOOKUP_FAILURES = {
    "만료된 토큰": httpx.Response(401, json={"message": "Bad credentials"}),
    "속도 제한 403": httpx.Response(403, headers={"x-ratelimit-remaining": "0"}, json={}),
    "서버 오류": httpx.Response(500),
    "시간 초과": httpx.ReadTimeout(f"timed out {_TOKEN}"),
    "연결 실패": httpx.ConnectError(f"refused {_TOKEN}"),
    "JSON 이 아닌 답": httpx.Response(200, text="<html>"),
    "목록이 아닌 답": httpx.Response(200, json={"message": "x"}),
}


# 로그에 남는 까닭 — 상태 코드가 있어야 만료된 로그인 · 거절 · 장애를 가른다. 예외 문구는 토큰이 섞일 수 있어 싣지 않는다.
# What the log says: the status code tells an expired login from a refusal or an outage; the message may hold the token.
_LOGGED = {
    "만료된 토큰": "HTTPStatusError 401",
    "속도 제한 403": "HTTPStatusError 403",
    "서버 오류": "HTTPStatusError 500",
    "시간 초과": "ReadTimeout",
    "연결 실패": "ConnectError",
    "JSON 이 아닌 답": "JSONDecodeError",
    "목록이 아닌 답": "ValueError",
}


@pytest.mark.parametrize("case", _LOOKUP_FAILURES)
def test_a_failed_repository_list_logs_the_status_and_not_the_token(github, case, caplog, monkeypatch):
    """등록 화면의 목록을 못 받았을 때도 같은 까닭을 남긴다. / The page's repository list logs the same reason."""
    monkeypatch.setattr(add_repo, "_user_repos_cache", {})
    github(_LOOKUP_FAILURES[case], call=("GET", "/user/repos"))
    resp = _client.get("/api/github/repos")
    assert (resp.status_code, resp.json()) == (502, {"detail": "github_unavailable"})
    assert f"GitHub repo list fetch failed for user 1: {_LOGGED[case]}" in [r.getMessage() for r in caplog.records]
    assert _TOKEN not in caplog.text


@pytest.mark.parametrize("case", _LOOKUP_FAILURES)
def test_a_claim_that_cannot_check_rights_returns_to_the_page_and_changes_no_owner(github, case, caplog):
    """소유자 없는 저장소를 넘겨받을 때도 같다 — 권한을 확인하지 못하면 안내로 돌려보내고 소유자는 그대로다.
    Claiming an ownerless repository follows the same rule, and the owner must not change."""
    github(_LOOKUP_FAILURES[case], call=("GET", "/user/repos"))
    with add_repo.WorkerSessionLocal() as db:
        db.add(Repository(full_name=_UNOWNED, user_id=None))
        db.commit()
    resp = _register(_UNOWNED)
    assert (resp.status_code, resp.headers.get("location")) == (303, "/repos/add?error=github_unavailable")
    assert _TOKEN not in resp.text
    assert f"add_repo: GitHub 리포 목록 조회 실패 ({_UNOWNED}): {_LOGGED[case]}" in [r.getMessage() for r in caplog.records]
    assert _TOKEN not in caplog.text
    with add_repo.WorkerSessionLocal() as db:
        assert db.query(Repository).filter_by(full_name=_UNOWNED).one().user_id is None
