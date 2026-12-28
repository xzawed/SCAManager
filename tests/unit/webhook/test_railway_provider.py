import os
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GITHUB_WEBHOOK_SECRET", "test_secret")
os.environ.setdefault("GITHUB_TOKEN", "ghp_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123:ABC")
os.environ.setdefault("TELEGRAM_CHAT_ID", "-100123")

import json
from unittest.mock import MagicMock, patch, AsyncMock
from fastapi.testclient import TestClient
from src.main import app

client = TestClient(app)

_TOKEN = "abc123valid_token_hex_32chars_xxxxxx"

_PAYLOAD = json.dumps({
    "type": "DEPLOY",
    "status": "BUILD_FAILED",
    "timestamp": "2026-04-20T10:00:00Z",
    "deployment": {
        "id": "deploy-abc",
        "meta": {
            "commitSha": "deadbeef",
            "commitMessage": "feat: something",
            "repo": "owner/repo",
        },
    },
    "project": {"id": "proj-1", "name": "my-project"},
    "environment": {"name": "production"},
}).encode()


def _mock_config(alerts=True, token=_TOKEN, api_token=None):
    c = MagicMock()
    c.railway_deploy_alerts = alerts
    c.railway_webhook_token = token
    c.railway_api_token = api_token
    c.repo_full_name = "owner/repo"
    return c


def _ctx(db_mock):
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=db_mock)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx


def _db_with_config(config_mock, token=None):
    """RepoConfig query → config_mock, Repository query → 소유자가 `token` 을 가진 저장소(없으면 None)."""
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.side_effect = [
        config_mock,
        MagicMock(owner=MagicMock(plaintext_token=token)) if token else None,
    ]
    return mock_db


def test_invalid_token_returns_404():
    """토큰 불일치 시 404 를 반환해야 한다."""
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = None
    with patch("src.webhook.providers.railway.SessionLocal", return_value=_ctx(mock_db)):
        resp = client.post("/webhooks/railway/wrongtoken", content=_PAYLOAD)
    assert resp.status_code == 404


def test_alerts_disabled_returns_200_ignored():
    """`railway_deploy_alerts=False` 이면 200 ignored 를 반환해야 한다."""
    mock_db = _db_with_config(_mock_config(alerts=False))
    with patch("src.webhook.providers.railway.SessionLocal", return_value=_ctx(mock_db)):
        resp = client.post(f"/webhooks/railway/{_TOKEN}", content=_PAYLOAD)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"


def test_success_status_returns_200_ignored():
    """`status=SUCCESS` 이벤트는 200 ignored 를 반환해야 한다."""
    payload = json.dumps({
        "type": "DEPLOY", "status": "SUCCESS", "timestamp": "T",
        "deployment": {"id": "d1", "meta": {}},
        "project": {}, "environment": {},
    }).encode()
    mock_db = _db_with_config(_mock_config())
    with patch("src.webhook.providers.railway.SessionLocal", return_value=_ctx(mock_db)):
        resp = client.post(f"/webhooks/railway/{_TOKEN}", content=payload)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"


def test_build_failed_without_an_owner_token_opens_no_issue():
    """소유자의 토큰이 없으면 이슈를 만들지 않는다 — 다른 토큰으로 대신하지 않는다."""
    mock_db = _db_with_config(_mock_config())
    with patch("src.webhook.providers.railway.SessionLocal", return_value=_ctx(mock_db)):
        with patch("src.webhook.providers.railway._handle_railway_deploy_failure", new_callable=AsyncMock) as handle:
            resp = client.post(f"/webhooks/railway/{_TOKEN}", content=_PAYLOAD)
    assert (resp.status_code, resp.json()["status"], handle.await_count) == (200, "ignored", 0)


def test_build_failed_returns_202_accepted():
    """빌드 실패 이벤트는 202 accepted 를 반환해야 한다."""
    mock_db = _db_with_config(_mock_config(), token="ghp_owner")
    with patch("src.webhook.providers.railway.SessionLocal", return_value=_ctx(mock_db)):
        with patch("src.webhook.providers.railway._handle_railway_deploy_failure", new_callable=AsyncMock):
            resp = client.post(f"/webhooks/railway/{_TOKEN}", content=_PAYLOAD)
    assert resp.status_code == 202
    assert resp.json()["status"] == "accepted"


def test_non_deploy_type_returns_200_ignored():
    """type != DEPLOY 이면 200 ignored."""
    payload = json.dumps({"type": "BUILD", "status": "FAILED"}).encode()
    mock_db = _db_with_config(_mock_config())
    with patch("src.webhook.providers.railway.SessionLocal", return_value=_ctx(mock_db)):
        resp = client.post(f"/webhooks/railway/{_TOKEN}", content=payload)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"


def test_non_dict_json_body_returns_200_ignored():
    """유효 토큰 + 비-dict JSON 바디(배열) → 500 아닌 graceful 200 ignored.

    감사 P2: 비-dict 바디는 parse_railway_payload 의 body.get(...) AttributeError→500 을
    유발했으나, isinstance(dict) 정규화로 telegram provider 와 대칭(graceful ignore).
    """
    payload = json.dumps([1, 2, 3]).encode()  # 유효 JSON 이나 dict 아님
    mock_db = _db_with_config(_mock_config())
    with patch("src.webhook.providers.railway.SessionLocal", return_value=_ctx(mock_db)):
        resp = client.post(f"/webhooks/railway/{_TOKEN}", content=payload)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"
