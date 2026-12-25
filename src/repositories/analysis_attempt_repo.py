"""AnalysisAttemptRepo — 분석 시작 흔적(AnalysisAttempt) 쿼리 단일 출처.

AnalysisAttemptRepo — single source for AnalysisAttempt queries.

용도: 파이프라인 소실 탐지. 배경·설계 이유는 `src/models/analysis_attempt.py` docstring 참조.
Purpose: pipeline loss detection. See `src/models/analysis_attempt.py` for background/design.
"""
from datetime import datetime, timedelta

from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.models.analysis_attempt import AnalysisAttempt
from src.shared.time_utils import now_naive_utc


# 대상 브랜치가 바뀐 PR 의 재분석이 흔적에 적는 이벤트 이름 — 옛 대상의 분석과 가른다.
# The event name a base-changed PR re-analysis writes, telling it apart from the run for the old base.
BASE_CHANGE_EVENT = "pull_request:base"


def _covered_by(repo_id: int, commit_sha: str, pr_number: int | None, event: str | None):
    """이 실행의 분석이 대신하는 흔적의 조건 — 그런 흔적만 넘겨받고 지운다.

    한 커밋의 실행들이 흔적 한 행을 나눠 쓴다. push 는 PR 전체를 보지 않고, 옛 대상 브랜치의 분석은 새 대상의 판정이
    아니다. 그런 실행이 더 본 실행의 흔적을 지우면 그 실행이 사라져도 고아 정리가 못 찾는다.
    push → push 흔적만 · PR → push 와 그 PR 의 흔적 · 대상이 바뀐 PR → 그 PR 의 어떤 흔적이든. 다른 PR 의 것은 아니다.
    Rows this run's analysis stands in for; only those may be taken over or cleared. Runs of one commit share a
    row: a push does not cover a PR, and a run for the old base is no verdict on the new one.
    """
    covered = AnalysisAttempt.pr_number.is_(None)
    if pr_number is not None:
        same_pr = AnalysisAttempt.pr_number == pr_number
        if event != BASE_CHANGE_EVENT:
            same_pr = and_(same_pr, AnalysisAttempt.event.is_distinct_from(BASE_CHANGE_EVENT))
        covered = or_(covered, same_pr)
    return and_(AnalysisAttempt.repo_id == repo_id, AnalysisAttempt.commit_sha == commit_sha, covered)


def _now_naive() -> datetime:
    """현재 UTC 시각 — naive datetime (ORM 규약, tzinfo=None).
    Current UTC time as a naive datetime (ORM convention, tzinfo=None).

    started_at 은 naive DateTime 컬럼이라 aware 값과 비교하면 PG(TIMESTAMP WITHOUT TIME ZONE)
    에서 의미가 어긋난다 (SQLite 는 tzinfo 를 조용히 버려 통과 — 테스트가 못 잡는 영역).
    started_at is a naive DateTime column; comparing it against an aware value diverges on PG
    (TIMESTAMP WITHOUT TIME ZONE), while SQLite silently drops tzinfo and passes — untestable drift.
    """
    return now_naive_utc()


def begin_attempt(
    db: Session,
    *,
    repo_id: int,
    commit_sha: str,
    pr_number: int | None = None,
    event: str | None = None,
) -> bool:
    """분석 시작 흔적을 남긴다 — 이미 있으면 False (first-writer-wins).

    Record that an analysis started — returns False if one already exists (first-writer-wins).

    🔴 이 함수는 **dedup 게이트가 아니다.** False 를 반환해도 호출자는 파이프라인을 계속
    진행해야 한다 — 중복 분석 차단은 `Analysis.find_by_sha`(_ensure_repo/_save_and_gate)의
    책임이며, 여기서 조기 return 하면 그 first-writer-wins 불변식(#794·#780)과 이중으로
    얽혀 동작이 갈라진다.
    🔴 This is NOT a dedup gate. Callers must proceed even when it returns False — duplicate
    analysis is `Analysis.find_by_sha`'s responsibility (_ensure_repo/_save_and_gate); short-
    circuiting here would entangle and diverge from those first-writer-wins invariants.
    """
    db.add(AnalysisAttempt(
        repo_id=repo_id,
        commit_sha=commit_sha,
        pr_number=pr_number,
        event=event,
    ))
    try:
        db.commit()
        return True
    except IntegrityError:
        # 동시 webhook 이 같은 SHA 로 먼저 시작 — 정상 경로다. 예외를 전파하면 워커가
        # 죽으므로 rollback 후 False. 세션은 이후 호출자가 계속 쓸 수 있어야 한다.
        # A concurrent webhook started the same SHA first — a normal path. Propagating would
        # abort the worker, so roll back and return False; the session stays usable afterwards.
        db.rollback()
        return False


def restart_attempt(
    db: Session, *, repo_id: int, commit_sha: str, pr_number: int | None, event: str | None,
) -> int:
    """이미 있는 흔적을 이 실행의 것으로 넘겨받고 시작 시각을 지금으로 — 고친 행 수.

    더 본 실행의 흔적(`_covered_by` 밖)은 건드리지 않는다 — 그 실행의 이름도 시계도 그대로 둔다.
    Take over an existing breadcrumb and restart its clock; returns the number of rows updated. A breadcrumb of
    a run that sees more (outside `_covered_by`) keeps its owner and its clock.

    슬롯 대기 전에 남긴 흔적은 대기 시간까지 «시작 뒤 경과» 로 센다 — 본문이 시작할 때 다시 잡아야 긴 대기 뒤
    정상 분석이 고아 판정 기준(`find_orphaned`)을 넘지 않는다.
    A breadcrumb written before the slot wait would count the wait itself toward the orphan threshold.
    """
    updated = (
        db.query(AnalysisAttempt)
        .filter(_covered_by(repo_id, commit_sha, pr_number, event))
        .update({AnalysisAttempt.started_at: _now_naive(), AnalysisAttempt.pr_number: pr_number,
                 AnalysisAttempt.event: event}, synchronize_session=False)
    )
    db.commit()
    return updated


def claim_attempt(
    db: Session, *, repo_id: int, commit_sha: str, pr_number: int | None, event: str | None,
) -> None:
    """이 실행의 흔적을 남긴다 — 새로 쓰거나, 이 실행이 대신하는 흔적이 있으면 넘겨받는다.

    두 번 돈다: «이미 있다» 를 본 뒤 넘겨받기 전에 앞 실행이 끝나 행을 지우면 넘겨받을 것이 없으니 새로 쓴다.
    두 번 다 못 하면 이 실행이 대신하지 않는 흔적(더 본 실행 · 다른 PR)이 있는 것이라 그대로 둔다.
    Leave this run's breadcrumb: insert it, or take over one it covers. Two rounds, because the earlier run may
    finish and delete the row between the conflict and the takeover; if both rounds miss, the row
    belongs to a run this one does not cover (one that sees more, or another PR).
    """
    run = {"repo_id": repo_id, "commit_sha": commit_sha, "pr_number": pr_number, "event": event}
    for _ in range(2):
        if begin_attempt(db, **run) or restart_attempt(db, **run):
            return


def finish_attempt(
    db: Session, *, repo_id: int, commit_sha: str, pr_number: int | None, event: str | None,
) -> None:
    """이 실행이 대신하는 흔적을 지운다(`_covered_by`) — 정상 종료 신호. 행이 없으면 no-op (멱등).

    Delete the breadcrumb this run covers (`_covered_by`) — the normal-completion signal. No-op if absent.

    🔴 실패·크래시 경로에서는 **호출하지 말 것.** 남은 행이 곧 소실 증거다.
    🔴 Never call this on a failure/crash path — the surviving row is the evidence of loss.
    """
    db.query(AnalysisAttempt).filter(
        _covered_by(repo_id, commit_sha, pr_number, event)).delete(synchronize_session=False)
    db.commit()


def find_orphaned(db: Session, *, older_than_minutes: int) -> list[AnalysisAttempt]:
    """소실 후보를 반환한다 — `older_than_minutes` 보다 오래 남아 있는 흔적.

    Return loss candidates — breadcrumbs older than `older_than_minutes`.

    정상 분석은 수 분 내 `finish_attempt` 로 지워지므로, 임계를 넘겨 남은 행은
    SIGTERM/OOM/크래시로 증발한 분석이다. 오름차순(오래된 것 먼저) 정렬.
    A healthy analysis is cleared within minutes, so a row past the threshold means the analysis
    vanished to a SIGTERM/OOM/crash. Ordered oldest-first.
    """
    cutoff = _now_naive() - timedelta(minutes=older_than_minutes)
    return (
        db.query(AnalysisAttempt)
        .filter(AnalysisAttempt.started_at < cutoff)
        .order_by(AnalysisAttempt.started_at.asc())
        .all()
    )


def purge_by_ids(db: Session, ids: list[int]) -> int:
    """주어진 흔적 행 id 만 삭제하고 삭제 건수를 반환한다 — sweep 이 surfacing 후 호출.

    Delete exactly the given breadcrumb rows by id and return the count.

    🔴 **표면화한 행 id 만** 받아 삭제한다 — `find_orphaned` 로 로그·알림에 표면화한 스냅샷과
    정확히 일치. 만약 `older_than` cutoff 를 여기서 재계산하면 find 시점 이후 임계를 갓 넘긴
    행까지 지워, **표면화되지 않은 소실을 은폐**할 수 있다(TOCTOU). id 기반이라 그 창이 닫힌다.
    🔴 Takes the exact ids that were surfaced by find_orphaned — recomputing an older-than cutoff
    here could delete a row that just crossed the threshold, hiding an un-surfaced loss (TOCTOU).
    """
    if not ids:
        return 0
    deleted = (
        db.query(AnalysisAttempt)
        .filter(AnalysisAttempt.id.in_(ids))
        .delete(synchronize_session=False)
    )
    db.commit()
    return deleted
