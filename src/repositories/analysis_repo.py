"""AnalysisRepo — Analysis ORM 쿼리 단일 출처."""
import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session
from src.models.analysis import Analysis

logger = logging.getLogger(__name__)


def find_by_sha(db: Session, commit_sha: str, repo_id: int) -> Analysis | None:
    """commit SHA + repo_id 조합으로 조회 (중복 체크·멱등성용)."""
    return db.query(Analysis).filter_by(commit_sha=commit_sha, repo_id=repo_id).first()


def find_by_id(db: Session, analysis_id: int) -> Analysis | None:
    """PK로 조회."""
    return db.query(Analysis).filter_by(id=analysis_id).first()


def rows_with_result_part(db: Session, part: Any, query_for: Callable[[Any], Any]) -> list[Any]:
    """`query_for(열)` 의 행들 — 열은 결과 JSON 에서 꺼낸 `part` 이고, 꺼내지 못하면 결과 전체(dict)다.

    🔴 PostgreSQL 의 `->` 는 결과 어디에든 NUL 이스케이프나 짝 없는 서로게이트가 있으면 쿼리 전체를 실패시킨다. 그런
    행 하나로 화면이 죽지 않게, 그때만 결과를 통째로 읽는다. savepoint 는 실패한 쿼리가 바깥 트랜잭션까지 못 쓰게
    만드는 것을 막는다 — 세션이 아니라 연결에 건다. 세션의 것은 호출부가 남긴 쓰기를 먼저 밀어 넣어
    `release_session_before_claude` 의 거부를 지나치게 한다.
    Rows of the query with one extracted part of the result, or the whole result (a dict) when extraction fails:
    PostgreSQL fails the entire query if any result holds a NUL escape or a lone surrogate. The savepoint keeps the
    outer transaction usable; it is on the connection because a session savepoint flushes the caller's pending writes.
    """
    try:
        with db.connection().begin_nested():
            return list(db.execute(query_for(part)).all())
    except DataError:
        logger.warning("analyses: result part extraction failed, reading whole results")
        return list(db.execute(query_for(Analysis.result)).all())


def lock_if_base_is(db: Session, analysis_id: int, base_ref: str) -> bool:
    """분석 행을 잠그고, 아직 이 대상 브랜치로 한 분석인지 답한다 — 잠금은 호출부의 커밋 · 롤백까지 간다.
    Lock the analysis row and tell whether it still describes this base; held until the caller commits or rolls back.
    """
    row = db.query(Analysis).populate_existing().with_for_update().filter_by(id=analysis_id).one_or_none()
    return row is not None and isinstance(row.result, dict) and row.result.get("pr_base_ref") == base_ref


def save_new(db: Session, analysis: Analysis) -> tuple[Analysis, bool]:
    """신규 Analysis를 저장하고 (analysis, created) 를 반환한다.
    Save a new Analysis and return (analysis, created).

    created=True = 신규 삽입. created=False = DB unique constraint(uq_analyses_repo_sha) 위반으로
    기존 레코드를 반환 (동시 insert race — pipeline TOCTOU 완화 이후 마지막 안전망).
    created=False 는 호출자가 중복 알림/게이트를 차단하는 신호다.
    created=False signals the caller to skip duplicate notify/gate (concurrent-insert race).
    """
    try:
        db.add(analysis)
        db.commit()
        db.refresh(analysis)
        return analysis, True
    except IntegrityError:
        db.rollback()
        logger.warning(
            "Duplicate analysis insert blocked by DB constraint (repo_id=%s, sha=%s)",
            analysis.repo_id,
            analysis.commit_sha,
        )
        existing = find_by_sha(db, analysis.commit_sha, analysis.repo_id)
        if existing is None:
            raise
        return existing, False


def delete_by_repo_id(db: Session, repo_id: int) -> int:
    """Repository FK 기반 Analysis 전체 삭제. 삭제된 행 수 반환. 호출자가 commit."""
    return db.query(Analysis).filter_by(repo_id=repo_id).delete(
        synchronize_session=False
    )
