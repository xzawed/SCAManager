"""0055 — 소유자가 없는 저장소를 허용하던 정책을 빠짐없이 바꾼다 ([WBS] #2053 A-4).

만들어지는 SQL 만 본다. 실제로 어느 행이 보이는지는 `tests/integration/test_rls_owner_only_postgres.py` 가 잰다.
0055 replaces every policy that let unowned repos through; the row-level effect is measured on real PostgreSQL.
"""
import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

_VERSIONS = Path(__file__).resolve().parents[3] / "alembic" / "versions"
_POLICY = re.compile(
    r"CREATE POLICY (\w+)_user_isolation ON (\w+)\s+FOR ALL\s+USING \((.*?)\)\s*;?\s*(?:\"\"\"|$)", re.DOTALL)
# 전역 호출(사용자도 저장소도 없음)은 저장소의 행이 아니다 / a global call is not a repo's row
_GLOBAL_CALLS = "(user_id IS NULL AND repo_id IS NULL)"


def _emitted(monkeypatch, move: str, dialect: str) -> list[str]:
    spec = importlib.util.spec_from_file_location("rev0055", _VERSIONS / "0055_rls_owner_only.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sql: list[str] = []
    bind = SimpleNamespace(dialect=SimpleNamespace(name=dialect))
    monkeypatch.setattr(module, "op", SimpleNamespace(get_bind=lambda: bind, execute=sql.append))
    getattr(module, move)()
    return sql


def _policies(sql: list[str]) -> list[tuple[str, str]]:
    """(테이블, 조건) 목록 — 한 파일이 새 정책과 되돌릴 정책을 함께 담아도 둘 다 본다. / every policy, not the last one."""
    found = [match for statement in sql for match in _POLICY.findall(statement)]
    assert all(name == table for name, table, _ in found)
    return [(table, using.replace(_GLOBAL_CALLS, "")) for _, table, using in found]


def _open_to_unowned(policies: list[tuple[str, str]]) -> set[str]:
    return {table for table, using in policies if "user_id IS NULL" in using}


def _tables_that_let_unowned_repos_through() -> set[str]:
    """앞 마이그레이션이 만든 정책 가운데 «소유자 없음» 을 허용하는 테이블 — 손으로 적지 않는다. / read from the files."""
    earlier = [path for path in _VERSIONS.glob("0*.py") if path.name[:4] < "0055"]
    return _open_to_unowned(_policies([path.read_text(encoding="utf-8") for path in earlier]))


def test_every_policy_that_let_unowned_repos_through_is_replaced(monkeypatch):
    replaced = _policies(_emitted(monkeypatch, "upgrade", "postgresql"))
    assert {table for table, _ in replaced} == _tables_that_let_unowned_repos_through()
    assert _open_to_unowned(replaced) == set()


def test_the_way_back_lets_them_through_again(monkeypatch):
    restored = _policies(_emitted(monkeypatch, "downgrade", "postgresql"))
    assert _open_to_unowned(restored) == _tables_that_let_unowned_repos_through()


@pytest.mark.parametrize("move", ["upgrade", "downgrade"])
def test_sqlite_is_left_alone(monkeypatch, move):
    assert _emitted(monkeypatch, move, "sqlite") == []
