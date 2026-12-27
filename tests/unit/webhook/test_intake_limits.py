"""외부에서 오는 본문 — 서명 · 토큰을 확인하기 전에 하는 일과 받는 크기의 상한.
Untrusted bodies: what happens before the signature or token is checked, and how much is accepted.
"""
import hashlib
import hmac
import json
import sys
import threading
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from src.main import app
from src.webhook import _helpers
from src.webhook.providers import github as gh
from src.webhook.providers import telegram

_MB = 1024 * 1024
client = TestClient(app)


def _signed(body: bytes) -> dict:
    mac = hmac.new(gh.settings.github_webhook_secret.encode(), body, hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": f"sha256={mac}", "X-GitHub-Event": "ping"}


# ── 경로마다의 크기 상한 / per-path size limits ─────────────────────────────


@pytest.mark.parametrize("chunked", [False, True], ids=["길이 헤더", "chunked"])
@pytest.mark.parametrize("path, limit", [
    ("/webhooks/github", 2 * _MB), ("/webhooks/railway/none", 2 * _MB), ("/api/webhook/telegram", 2 * _MB),
    ("/api/hook/result", _MB // 2),
])
def test_an_oversized_body_is_refused(path, limit, chunked):
    """상한 바로 위는 413, 상한까지는 받는다 — 길이 헤더가 없어도 센다."""
    headers = {"X-Hub-Signature-256": "sha256=" + "0" * 64, "Content-Type": "application/json",
               "X-Telegram-Bot-Api-Secret-Token": "t"}
    row = MagicMock(railway_webhook_token="none", railway_deploy_alerts=True, repo_full_name="o/r", railway_api_token=None)

    def send(size):
        body = b" " * size
        return client.post(path, headers=headers, content=iter([body[:1000], body[1000:]]) if chunked else body)

    # 라우트가 쥔 객체를 바꾼다 — `src.config` 를 다시 불러오는 시험 뒤에는 둘이 다르다 / patch the route's own object
    with patch.object(telegram.settings, "telegram_webhook_secret", "t"), \
            patch("src.webhook.providers.railway.SessionLocal"), \
            patch("src.webhook.providers.railway.repository_repo.find_by_full_name", return_value=None), \
            patch("src.notifier._language.resolve_notification_language", return_value="ko"), \
            patch("src.webhook.providers.railway.repo_config_repo.find_by_railway_webhook_token", return_value=row):
        assert send(limit + 1).status_code == 413
        assert send(limit).status_code not in (413, 500)


def test_other_paths_keep_the_general_limit():
    assert client.post("/no-such-path", content=b" " * (3 * _MB)).status_code != 413


# ── 서명 전 / before the signature check ─────────────────────────────────


@pytest.mark.parametrize("header", [None, "", "sha1=" + "0" * 40, "sha256=", "sha256=" + "0" * 63, "sha256=" + "z" * 64])
def test_a_missing_or_malformed_signature_is_refused_unread(header):
    """서명 꼴이 아니면 본문을 읽지도, 시크릿을 찾지도 않는다."""
    with patch.object(gh, "get_webhook_secret") as lookup, \
            patch("starlette.requests.Request.body", AsyncMock(return_value=b"{}")) as read:
        got = client.post("/webhooks/github", content=b"{}", headers={"X-Hub-Signature-256": header} if header else {})
    assert got.status_code == 401
    lookup.assert_not_called()
    read.assert_not_awaited()


@pytest.mark.parametrize("name", [["o/r"], {"a": 1}, 7, True, "o/" + "r" * 300, "o/\ud800", "o/r\x00", "저장소/이름", "o", "o/r/x"],
                         ids=["목록", "객체", "수", "참", "김", "짝 없는 서로게이트", "NUL", "한글", "소유자만", "빗금 둘"])
def test_an_unusable_repository_name_is_never_looked_up(name):
    """GitHub 저장소 이름의 꼴이 아니면 DB 를 찾지 않고 전역 시크릿으로 견준다 — 500 이 아니다."""
    body = json.dumps({"repository": {"full_name": name}}).encode()
    with patch.object(gh, "get_webhook_secret") as lookup:
        got = client.post("/webhooks/github", content=body, headers={"X-Hub-Signature-256": "sha256=" + "0" * 64})
    assert got.status_code == 401
    lookup.assert_not_called()


@pytest.mark.parametrize("name", ["o/r", "owner/.github", "my-org/a_b.c-d", "emu_user/1"])
def test_a_real_repository_name_selects_its_own_secret(name):
    """점으로 시작하는 저장소도 제 시크릿으로 견준다."""
    body = json.dumps({"repository": {"full_name": name}}).encode()
    with patch.object(gh, "get_webhook_secret", return_value="own") as lookup:
        mac = hmac.new(b"own", body, hashlib.sha256).hexdigest()
        got = client.post("/webhooks/github", content=body,
                          headers={"X-Hub-Signature-256": f"sha256={mac}", "X-GitHub-Event": "ping"})
    assert got.status_code == 202
    lookup.assert_called_once_with(name)


@pytest.mark.parametrize("body", [b"[" * 100_000, b"\xff\xfe\x00", b"{", b"null", b"[1]", b'{"repository": 1}'],
                         ids=["깊은 중첩", "UTF-8 아님", "깨짐", "null", "목록", "저장소가 수"])
def test_an_unreadable_body_is_not_a_server_error(body):
    """읽을 수 없는 본문은 서명이 틀리면 401, 맞으면 무시한다."""
    assert client.post("/webhooks/github", content=body,
                       headers={"X-Hub-Signature-256": "sha256=" + "0" * 64}).status_code == 401
    got = client.post("/webhooks/github", content=body, headers=_signed(body))
    assert (got.status_code, got.json()) == (202, {"status": "ignored"})


async def test_the_secret_lookup_leaves_the_event_loop():
    """시크릿을 찾는 DB 조회가 이벤트 루프를 붙잡지 않는다."""
    seen = []

    def lookup(name):
        seen.append((name, threading.current_thread() is threading.main_thread()))
        return "s"

    body = json.dumps({"repository": {"full_name": "o/r"}}).encode()
    with patch.object(gh, "get_webhook_secret", side_effect=lookup):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as ac:
            got = await ac.post("/webhooks/github", content=body, headers={"X-Hub-Signature-256": "sha256=" + "0" * 64})
    assert got.status_code == 401
    assert seen == [("o/r", False)]


def test_the_secret_cache_survives_concurrent_writers():
    """여러 스레드가 함께 저장해도 정리 중에 예외가 나거나 상한을 넘지 않는다."""
    errors, before = [], sys.getswitchinterval()

    def write(worker):
        try:
            for i in range(1500):
                _helpers._store_secret(f"o/{worker}-{i}", "s", float(i))
        except RuntimeError as exc:
            errors.append(exc)

    sys.setswitchinterval(1e-6)
    try:
        threads = [threading.Thread(target=write, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        sys.setswitchinterval(before)
    assert errors == []
    assert len(_helpers._webhook_secret_cache) <= _helpers.WEBHOOK_SECRET_CACHE_MAX


def test_an_unknown_railway_token_is_refused_unread():
    """주소의 토큰이 틀리면 본문을 읽지 않는다."""
    with patch("src.webhook.providers.railway.repo_config_repo.find_by_railway_webhook_token", return_value=None), \
            patch("starlette.requests.Request.json", AsyncMock(return_value={})) as read:
        assert client.post("/webhooks/railway/none", json={"a": 1}).status_code == 404
    read.assert_not_awaited()


# ── 훅 결과의 필드 / fields of a hook result ────────────────────────────────


@pytest.mark.parametrize("field, size", [("repo", 256), ("token", 256), ("commit_sha", 65)])
def test_an_overlong_hook_field_is_refused(field, size):
    """상한 바로 위는 422, 상한까지는 토큰 확인으로 넘어간다."""
    body = {"repo": "o/r", "token": "t", "commit_sha": "a" * 40, "ai_result": {}}
    with patch("src.api.hook.repo_config_repo.find_by_full_name", return_value=None), \
            patch("src.api.hook._resolve_hook_locale", return_value="ko"):
        assert client.post("/api/hook/result", json={**body, field: "a" * size}).status_code == 422
        assert client.post("/api/hook/result", json={**body, field: "a" * (size - 1)}).status_code == 403
