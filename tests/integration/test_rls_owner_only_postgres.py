"""RLS(0055) — 실 PostgreSQL 에서 사용자는 자기 저장소의 행만 본다 ([WBS] #2053 A-4).
RLS (0055) on real PostgreSQL: a user sees only the rows of the repos they own.

SQLite 에는 RLS 가 없어 못 잰다 — CI `pg-concurrency` job 이 `DATABASE_URL_TEST_POSTGRES` 로 돌린다(ci.yml 에 파일 등재).
"""
# pylint: disable=redefined-outer-name
import os
from datetime import datetime
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from src.models.analysis import Analysis
from src.models.analysis_attempt import AnalysisAttempt
from src.models.claude_api_call import ClaudeApiCall
from src.models.gate_decision import GateDecision
from src.models.issue_registration import IssueRegistration
from src.models.merge_attempt import MergeAttempt
from src.models.merge_retry import MergeRetryQueue
from src.models.repo_config import RepoConfig
from src.models.repository import Repository
from src.models.user import User

_PG_URL = os.environ.get("DATABASE_URL_TEST_POSTGRES", "")
pytestmark = pytest.mark.skipif(
    not _PG_URL, reason="RLS 는 실 PostgreSQL 로만 잰다 — DATABASE_URL_TEST_POSTGRES / needs PostgreSQL")

_ROLE = "rls_probe"
_MINE, _THEIRS, _UNOWNED = "me/r", "you/r", "nobody/r"

# 테이블마다 «이 행이 어느 저장소 것인가» — RLS 가 거른 뒤의 행만 센다 / which repo each visible row belongs to
_REPO_OF_ROW = {
    "repositories": "SELECT id FROM repositories",
    "analyses": "SELECT repo_id FROM analyses",
    "merge_attempts": "SELECT pr_number FROM merge_attempts",
    "repo_configs": "SELECT repo_full_name FROM repo_configs",
    "gate_decisions": "SELECT analysis_id FROM gate_decisions",
    "merge_retry_queue": "SELECT pr_number FROM merge_retry_queue",
    "issue_registrations": "SELECT repo_id FROM issue_registrations",
    "claude_api_calls": "SELECT repo_id FROM claude_api_calls WHERE repo_id IS NOT NULL AND user_id IS NULL",
    "analysis_attempts": "SELECT repo_id FROM analysis_attempts",
}


def _seed_repo(db: Session, number: int, name: str, owner: int | None) -> None:
    """저장소 · 분석 · PR 번호에 같은 수를 써서 어느 테이블이든 저장소 번호로 읽힌다. / one number identifies the repo."""
    sha = str(number) * 40
    db.add(Repository(id=number, full_name=name, user_id=owner))
    db.flush()
    db.add(Analysis(id=number, repo_id=number, commit_sha=sha))
    db.flush()
    db.add_all([
        RepoConfig(repo_full_name=name),
        MergeAttempt(analysis_id=number, repo_name=name, pr_number=number, score=1, threshold=1, success=True),
        GateDecision(analysis_id=number, decision="skip", mode="auto"),
        MergeRetryQueue(repo_full_name=name, analysis_id=number, pr_number=number, commit_sha=sha, score=1,
                        threshold_at_enqueue=1, next_retry_at=datetime(2026, 1, 1)),
        IssueRegistration(repo_id=number, analysis_id=number, issue_type="t", issue_key=sha, github_issue_number=1),
        ClaudeApiCall(repo_id=number, model="m"),
        AnalysisAttempt(repo_id=number, commit_sha=sha),
    ])


def _policies_of(engine) -> list[tuple]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(
            "SELECT tablename, policyname, permissive, roles::text, cmd, qual, with_check FROM pg_policies "
            "WHERE schemaname = 'public' ORDER BY tablename, policyname"))]


@pytest.fixture(scope="module")
def migrated():
    """head 까지 올려 세 저장소를 심고 `(engine, alembic 실행기, 0054 의 정책)` 을 준다. / upgrade, seed three repos."""
    from alembic import command
    from alembic.config import Config

    from src.config import settings as app_settings

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", _PG_URL)
    engine = create_engine(_PG_URL)
    with patch.object(app_settings, "database_url", _PG_URL):
        with engine.begin() as conn:
            conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
        command.upgrade(cfg, "0054")
        before = _policies_of(engine)
        command.upgrade(cfg, "head")
        with Session(engine) as db:
            for uid, login in ((1, "me"), (2, "you")):
                db.add(User(id=uid, github_id=str(uid), github_login=login, email=f"{login}@x.test",
                            display_name=login))
            db.flush()
            for number, (name, owner) in enumerate(((_MINE, 1), (_THEIRS, 2), (_UNOWNED, None)), start=1):
                _seed_repo(db, number, name, owner)
            db.add(ClaudeApiCall(model="global"))
            db.add(ClaudeApiCall(model="my-call-on-unowned", repo_id=3, user_id=1))
            db.commit()
        with engine.begin() as conn:
            conn.execute(text(f"DROP ROLE IF EXISTS {_ROLE}"))
            conn.execute(text(f"CREATE ROLE {_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS"))
            conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {_ROLE}"))
            conn.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {_ROLE}"))
        yield engine, lambda move, revision: getattr(command, move)(cfg, revision), before
        with engine.begin() as conn:
            conn.execute(text(f"DROP OWNED BY {_ROLE}"))
            conn.execute(text(f"DROP ROLE {_ROLE}"))
    engine.dispose()


def _as_user(conn, user_id):
    conn.execute(text(f"SET LOCAL ROLE {_ROLE}"))
    conn.execute(text("SELECT set_config('app.user_id', :uid, true)"), {"uid": user_id})


def _visible(engine, user_id: str) -> dict[str, set]:
    """`{테이블: 보이는 저장소}` — `user_id` 가 빈 글이면 로그인하지 않은 연결이다. / empty id = anonymous."""
    names = {1: _MINE, 2: _THEIRS, 3: _UNOWNED}
    with engine.connect() as conn:
        _as_user(conn, user_id)
        return {table: {names.get(value, value) for value in conn.execute(text(sql)).scalars()}
                for table, sql in _REPO_OF_ROW.items()}


@pytest.mark.parametrize(("user_id", "repos"), [("1", {_MINE}), ("2", {_THEIRS}), ("", set())],
                         ids=["me", "you", "anonymous"])
def test_only_the_owner_sees_the_rows_of_a_repo(migrated, user_id, repos):
    assert _visible(migrated[0], user_id) == dict.fromkeys(_REPO_OF_ROW, repos)


def test_the_previous_policies_showed_unowned_repos_and_the_way_back_works(migrated):
    """내리면 소유자 없는 저장소가 다시 보이고(= 이 시험이 차이를 잰다) 올리면 사라진다. / proves the probe can tell."""
    engine, alembic, before = migrated
    alembic("downgrade", "0054")
    try:
        assert _visible(engine, "1") == dict.fromkeys(_REPO_OF_ROW, {_MINE, _UNOWNED})
        assert _policies_of(engine) == before
    finally:
        alembic("upgrade", "head")
    assert _visible(engine, "1") == dict.fromkeys(_REPO_OF_ROW, {_MINE})


@pytest.mark.parametrize(("repo_id", "allowed"), [(1, True), (2, False), (3, False)], ids=["mine", "theirs", "unowned"])
def test_writes_follow_the_same_rule(migrated, repo_id, allowed):
    """내 저장소에는 쓰고, 남의 것과 소유자 없는 것에는 새 행도 고치기도 지우기도 안 된다. / writes obey it too."""
    with migrated[0].connect() as conn:
        _as_user(conn, "1")
        changed = conn.execute(text("UPDATE analyses SET score = 5 WHERE repo_id = :r"), {"r": repo_id}).rowcount
        deleted = conn.execute(text("DELETE FROM analysis_attempts WHERE repo_id = :r"), {"r": repo_id}).rowcount
        assert (changed, deleted) == ((1, 1) if allowed else (0, 0))
        with Session(bind=conn) as db:
            db.add(Analysis(id=99, repo_id=repo_id, commit_sha="f" * 40))
            if allowed:
                db.flush()
            else:
                with pytest.raises(ProgrammingError, match="row-level security"):
                    db.flush()


def test_calls_that_belong_to_no_repo_stay_visible(migrated):
    with migrated[0].connect() as conn:
        _as_user(conn, "1")
        models = conn.execute(text("SELECT model FROM claude_api_calls WHERE repo_id IS NULL")).scalars().all()
    assert models == ["global"]


@pytest.mark.parametrize(("user_id", "models"), [("1", ["my-call-on-unowned"]), ("2", []), ("", [])],
                         ids=["me", "you", "anonymous"])
def test_a_call_i_made_stays_mine_whatever_repo_it_was_about(migrated, user_id, models):
    """내가 부른 호출은 저장소에 소유자가 없어도 내 기록이다 — 하루 한도와 비용이 이 행을 센다. / the daily cap counts it."""
    with migrated[0].connect() as conn:
        _as_user(conn, user_id)
        seen = conn.execute(text("SELECT model FROM claude_api_calls WHERE user_id IS NOT NULL")).scalars().all()
    assert seen == models


def test_every_policy_that_named_unowned_repos_was_replaced(migrated):
    """운영에 남은 정책 어디에도 «소유자 없음» 허용이 없다 — 전역 호출만 예외. / none left but the global calls."""
    with migrated[0].connect() as conn:
        left = conn.execute(text(
            "SELECT tablename FROM pg_policies WHERE schemaname = 'public' AND qual ILIKE '%user_id IS NULL%'"
        )).scalars().all()
    assert left == ["claude_api_calls"]
