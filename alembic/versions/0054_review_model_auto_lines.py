"""repo_configs.review_model — 옛 기본 판으로 고정된 설정을 «최신 자동» 으로 옮긴다

repo_configs.review_model — move settings pinned to the former defaults to the lines that follow the latest model.

Revision ID: 0054
Revises: 0053

사용자 12-26 결정 «둘 다 옮기기»([WBS] #1905 ④): 리뷰 모델의 기본값을 `auto:sonnet` 으로 바꾸면서, 저장소에 적힌
`claude-sonnet-5` · `claude-haiku-4-5` 도 같은 계열의 `auto:` 값으로 옮긴다.

- 설정만 옮긴다. 분석 · 호출 기록은 그때 부른 판 이름 그대로 둔다.
- 다른 판(Opus · Sonnet 5.5 등)으로 고정한 설정과 NULL(= 전역 기본값)은 그대로다.
- 되돌리기는 아무것도 바꾸지 않는다: 옮긴 행과 사용자가 직접 고른 `auto:` 행을 가를 수 없고, 앞 판의 코드도 `auto:` 값을
  읽는다.
- PostgreSQL 에서 이 역할이 RLS 를 우회하지 못하면 일부 행만 바뀐다 — 경고만 남긴다. 안 바뀐 행도 유효한 모델 id 다.
Settings only. Other pins and NULL stay. The downgrade changes nothing: moved rows cannot be told from `auto:` values
users chose, and the previous code reads them too.
"""
from __future__ import annotations

import logging

import sqlalchemy as sa
from alembic import op

from src.shared.alembic_dialect import is_postgresql

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None

LINE_BY_PIN = {"claude-sonnet-5": "auto:sonnet", "claude-haiku-4-5": "auto:haiku"}

logger = logging.getLogger("alembic.runtime.migration")


def move_to_lines(conn) -> int:
    """`review_model` 이 정확히 옛 기본 판인 행만 계열로 — 바꾼 행 수 / move exact matches; returns the row count."""
    moved = 0
    for pin, line in LINE_BY_PIN.items():
        result = conn.execute(
            sa.text("UPDATE repo_configs SET review_model = :line WHERE review_model = :pin"),
            {"line": line, "pin": pin},
        )
        moved += result.rowcount or 0
    return moved


def upgrade() -> None:
    conn = op.get_bind()
    if is_postgresql(conn) and not conn.execute(sa.text(
            "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")).scalar():
        logger.warning("0054: 이 역할은 RLS 를 우회하지 못한다 — 보이는 리포 설정만 옮긴다(나머지도 유효한 모델 id)")
    logger.info("0054: review_model -> auto lines (%d rows)", move_to_lines(conn))


def downgrade() -> None:
    logger.info("0054 downgrade: nothing to undo (the previous code reads auto: values)")
