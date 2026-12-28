"""RLS — 소유자가 없는 저장소의 행을 아무에게도 보이지 않는다

RLS — rows of a repository without an owner are visible to no web user.

Revision ID: 0055
Revises: 0054

앞 정책들은 소유자가 없는 저장소를 모든 사용자에게 열어 두었다. 화면과 API 가 소유자만 보게 되었으므로 DB 도 같은 규칙으로
맞춘다([WBS] #2053 A-4). 관리자에게 이름을 알리는 조회 · 등록 · 백그라운드 작업은 RLS 를 우회하는 worker 세션이 한다.

- `claude_api_calls` 에서 사용자도 저장소도 없는 전역 호출과 내가 부른 호출은 전처럼 보인다 — 하루 한도가 그 행을 센다.
- 잠금 대기 상한은 0048 과 같다. 한 트랜잭션이라 정책이 비는 순간은 없다.
Matches the owner-only rule of the screens and the API. Global calls and the calls a user made stay visible
(the daily cap counts them).
"""
from alembic import op

from src.shared.alembic_dialect import is_postgresql

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None

_ME = "NULLIF(current_setting('app.user_id', true), '')::integer"
_BY_REPO = "{column} IN (SELECT {key} FROM repositories WHERE {owner})"

# (테이블, 식) — `{owner}` 자리에 소유자 조건이 들어간다 / the owner condition fills `{owner}`
_POLICIES = (
    ("repositories", "{owner}"),
    ("analyses", _BY_REPO.format(column="repo_id", key="id", owner="{owner}")),
    ("merge_attempts", _BY_REPO.format(column="repo_name", key="full_name", owner="{owner}")),
    ("repo_configs", _BY_REPO.format(column="repo_full_name", key="full_name", owner="{owner}")),
    ("gate_decisions",
     "analysis_id IN (SELECT a.id FROM analyses a JOIN repositories r ON r.id = a.repo_id WHERE {owner})"),
    ("merge_retry_queue", _BY_REPO.format(column="repo_full_name", key="full_name", owner="{owner}")),
    ("issue_registrations", _BY_REPO.format(column="repo_id", key="id", owner="{owner}")),
    ("claude_api_calls",
     f"(user_id IS NULL AND repo_id IS NULL) OR user_id = {_ME} OR "
     + _BY_REPO.format(column="repo_id", key="id", owner="{owner}")),
    ("analysis_attempts", _BY_REPO.format(column="repo_id", key="id", owner="{owner}")),
)


def _replace_policies(owner: str) -> None:
    if not is_postgresql(op.get_bind()):
        return
    op.execute("SET LOCAL lock_timeout = '5s'")
    for table, using in _POLICIES:
        # `gate_decisions` 는 조인이라 소유자 컬럼에 별칭이 붙는다 / the join needs the alias on the owner column
        condition = owner.format(column="r.user_id" if table == "gate_decisions" else "user_id")
        op.execute(f"DROP POLICY IF EXISTS {table}_user_isolation ON {table}")
        op.execute(f"CREATE POLICY {table}_user_isolation ON {table} FOR ALL USING ({using.format(owner=condition)})")


def upgrade() -> None:
    _replace_policies(f"{{column}} = {_ME}")


def downgrade() -> None:
    _replace_policies(f"({{column}} IS NULL OR {{column}} = {_ME})")
