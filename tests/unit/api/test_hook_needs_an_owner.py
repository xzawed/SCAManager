"""CLI 훅도 소유자가 있는 저장소만 받는다 ([WBS] #2053 A-4).
The CLI hook only serves a repo that has an owner.
"""
# pylint: disable=redefined-outer-name
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.api import hook
from src.database import Base
from src.main import app
from src.models.analysis import Analysis
from src.models.repo_config import RepoConfig
from src.models.repository import Repository
from src.models.user import User

_REPO, _TOKEN = "o/r", "hook-token"
_client = TestClient(app)


@pytest.fixture()
def seed(monkeypatch):
    """`seed(has_owner)` — 훅 토큰이 있는 저장소를 넣고 세션 공장을 돌려준다. 소유자의 GitHub 토큰은 비어 있다."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine)
    monkeypatch.setattr(hook, "SessionLocal", make)

    def _seed(has_owner: bool):
        with make() as db:
            db.add(User(id=1, github_id="1", github_login="own", email="own@x.test", display_name="Own"))
            db.flush()
            db.add(Repository(full_name=_REPO, user_id=1 if has_owner else None))
            db.add(RepoConfig(repo_full_name=_REPO, hook_token=_TOKEN))
            db.commit()
        return make

    yield _seed
    engine.dispose()


# 훅은 GitHub 을 부르지 않아 소유자의 GitHub 토큰이 없어도 받는다 / the hook never calls GitHub, so no token is needed
@pytest.mark.parametrize(("has_owner", "status", "rows"), [(True, 200, 1), (False, 404, 0)], ids=["owned", "unowned"])
def test_a_hook_result_is_kept_only_for_an_owned_repo(seed, has_owner, status, rows):
    make = seed(has_owner)
    verified = _client.get("/api/hook/verify", params={"repo": _REPO}, headers={"Authorization": f"Bearer {_TOKEN}"})
    saved = _client.post("/api/hook/result", json={
        "repo": _REPO, "token": _TOKEN, "commit_sha": "a" * 40, "commit_message": "feat: x",
        "ai_result": {"commit_message_score": 15, "direction_score": 15, "test_score": 7}})
    assert (verified.status_code, saved.status_code) == (status, status)
    with make() as db:
        assert db.query(Analysis).count() == rows
