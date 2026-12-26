"""0054 — 옛 기본 판으로 고정된 리포 설정을 «최신 자동» 으로 옮긴다([WBS] #1905 ④ · 사용자 12-26 결정).

기존 행을 심고 마이그레이션의 옮기기 함수를 직접 불러, 두 판만 바뀌고 나머지는 그대로인지 본다. 빈 테이블에서 도는 CI PG
왕복은 이 갈래를 돌리지 않는다.
Seeds rows and calls the move directly: only the two former defaults change.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, text
from sqlalchemy.pool import StaticPool

from src.shared import model_catalog as mc

_ROOT = Path(__file__).resolve().parents[3]
_REV = _ROOT / "alembic" / "versions" / "0054_review_model_auto_lines.py"

# witness-corpus: 옮길 두 판 · 이미 자동 · 다른 고정 판 · NULL · 앞뒤가 다른 비슷한 문자열
_SEED = {
    1: "claude-sonnet-5",
    2: "claude-haiku-4-5",
    3: "auto:sonnet",
    4: "auto:opus",
    5: "claude-opus-5",
    6: "claude-sonnet-5-5",
    7: None,
    8: " claude-sonnet-5",
}


def _module():
    spec = importlib.util.spec_from_file_location("rev0054", _REV)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(name="db")
def _db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    meta = MetaData()
    Table("repo_configs", meta,
          Column("id", Integer, primary_key=True),
          Column("repo_full_name", String(255)),
          Column("review_model", String(50), nullable=True))
    meta.create_all(engine)
    with engine.begin() as conn:
        for row_id, model in _SEED.items():
            conn.execute(text("INSERT INTO repo_configs (id, repo_full_name, review_model) VALUES (:i, :n, :m)"),
                         {"i": row_id, "n": f"o/r{row_id}", "m": model})
    yield engine
    engine.dispose()


def _models(engine) -> dict:
    with engine.connect() as conn:
        return dict(conn.execute(text("SELECT id, review_model FROM repo_configs ORDER BY id")).all())


def test_only_the_two_former_defaults_move(db):
    """🔴 옛 기본 판 둘만 계열로 — 사용자가 따로 고른 판(Opus · Sonnet 5.5)과 NULL 은 그대로."""
    with db.begin() as conn:
        moved = _module().move_to_lines(conn)
    assert moved == 2, moved
    assert _models(db) == {**_SEED, 1: "auto:sonnet", 2: "auto:haiku"}


def test_the_move_is_idempotent(db):
    with db.begin() as conn:
        _module().move_to_lines(conn)
    with db.begin() as conn:
        assert _module().move_to_lines(conn) == 0


def test_every_target_is_a_value_the_app_accepts():
    """옮겨 적는 값이 저장 검사를 지난다 — 못 지나면 그 리포의 설정을 더는 저장할 수 없다."""
    targets = list(_module().LINE_BY_PIN.values())
    assert targets and [mc.validate_model_value(t) for t in targets] == targets
