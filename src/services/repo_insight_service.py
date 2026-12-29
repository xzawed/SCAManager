"""리포별 코드 인사이트 서비스 — 집계 함수 + AI narrative.

Repository-level code insight service — aggregation functions + AI narrative.

점수 지표(분석 수 · 평균 · 등급 · 변화)는 고른 기간 전체를 저장된 열(`score` · `score_unreliable`)로 SQL 집계하고,
추세는 기간 안 점수 열을 전부 읽어 날짜로 묶는다. 이슈 계열은 Analysis.result JSON 을 Python 루프로 읽어서
기간 안 최근 `constants.ISSUE_AGGREGATE_MAX_ANALYSES` 건으로 자른다.
Score metrics (count, average, grade, delta) aggregate the whole window in SQL from stored columns and the
trend bins every score column in it; issue figures read the result JSON in Python and keep the latest
`constants.ISSUE_AGGREGATE_MAX_ANALYSES`.
"""
from __future__ import annotations

import asyncio
import functools
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple

import anthropic
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from src import constants
from src.services import insight_cost_guard
from src.shared.anthropic_caching import last_text_block
from src.config import settings
from src.models.analysis import Analysis
from src.scorer.calculator import calculate_grade
from src.shared.claude_metrics import (
    ANTHROPIC_PAGE_DEADLINE_SECONDS, ANTHROPIC_RETRY_AFTER_CAP_PAGE_SECONDS, aclose_anthropic_client,
    extract_anthropic_usage, log_claude_api_call, new_async_anthropic, release_session_before_claude,
)
from src.shared.feature_kill_switch import is_disabled
from src.shared.claude_call import (
    CallOutcome, SchemaEnforcementError, Unfinished, create_json_message, record_response,
)
from src.shared.lang_names import LANG_NAMES
from src.shared.time_utils import to_naive_utc

logger = logging.getLogger(__name__)

# 서술 출력 상한 — 상한 경고 · 기록이 이 값을 싣는다 (#1702)
# Narrative output cap; the cap warning and record carry this value.
_NARRATIVE_MAX_TOKENS = constants.INSIGHT_MAX_TOKENS


class _NarrativeTruncated(Exception):
    """상한에서 멈췄고 본문도 읽을 수 없는 응답 — 파서 버그와 구별해 `max_tokens` 로 기록한다.
    Stopped at the output cap with an unreadable body; recorded as `max_tokens`, not a parser failure.
    """


def _fetch_analyses(
    db: Session, repo_id: int, days: int, now: datetime
) -> list[Analysis]:
    """최근 days 내 분석 최대 `constants.ISSUE_AGGREGATE_MAX_ANALYSES` 건 조회 (created_at 내림차순) — 이슈 집계용.

    Fetch up to `constants.ISSUE_AGGREGATE_MAX_ANALYSES` analyses in the window, newest first, for the issue
    aggregates.
    """
    since = now - timedelta(days=days)
    return list(
        db.scalars(
            select(Analysis)
            .where(Analysis.repo_id == repo_id)
            .where(Analysis.created_at >= since)
            .where(Analysis.created_at <= now)
            .where(Analysis.result.isnot(None))
            .order_by(Analysis.created_at.desc())
            .limit(constants.ISSUE_AGGREGATE_MAX_ANALYSES)
        ).all()
    )


class WindowScores(NamedTuple):
    """한 리포 · 한 기간의 점수 집계 — 분석 수, 검증된 점수의 합과 개수.

    Score aggregate for one repo and one window: analyses, plus the sum and count of verified scores.
    """

    analyses: int
    verified_sum: int
    verified_count: int


def window_scores(
    db: Session, repo_ids: list[int], start: datetime, end: datetime, *, end_inclusive: bool = False,
) -> dict[int, WindowScores]:
    """리포마다 기간 «전체» 의 점수 집계 — 쿼리 한 번(`GROUP BY repo_id`), 결과 JSON 은 읽지 않는다.

    검증 여부는 쓰기 시점에 채운 캐시 열 `score_unreliable`(0046)로 가른다(R46). 분석 수는 `result` 가
    SQL NULL 이 아닌 행 전부 — 이슈 집계(`_fetch_analyses`)와 같은 모집단이다. 합과 개수를 정수로 받아
    파이썬에서 나눈다 — 행을 읽어 평균 내던 값과 끝자리까지 같다.
    Whole-window score aggregate per repo in one query, without reading the result JSON. Verified means
    the write-time cache column says so (0046); the count covers every row with a non-NULL result, the
    same population as the issue aggregates. Integer sum and count are divided in Python, matching the
    old row-based average to the last digit.
    """
    verified = and_(Analysis.score.isnot(None), Analysis.score_unreliable.isnot(True))
    end_filter = (Analysis.created_at <= end) if end_inclusive else (Analysis.created_at < end)
    rows = db.execute(
        select(
            Analysis.repo_id,
            func.count(),  # pylint: disable=not-callable
            func.sum(Analysis.score).filter(verified),
            func.count().filter(verified),  # pylint: disable=not-callable
        )
        .where(Analysis.repo_id.in_(repo_ids))
        .where(Analysis.created_at >= start)
        .where(end_filter)
        .where(Analysis.result.isnot(None))
        .group_by(Analysis.repo_id)
    )
    return {
        repo_id: WindowScores(analyses, int(total or 0), verified_count)
        for repo_id, analyses, total, verified_count in rows
    }


def _verified_average(scores: WindowScores | None) -> float | None:
    """검증된 점수의 평균(소수 1자리) — 하나도 없으면 None.
    Average of the verified scores to one decimal; None when there are none.
    """
    if scores is None or not scores.verified_count:
        return None
    return round(scores.verified_sum / scores.verified_count, 1)


def compute_score_kpi(
    cur: WindowScores | None,
    prev: WindowScores | None,
) -> tuple[float | None, float | None, str]:
    """평균점수/score_delta/등급 계산 공유 헬퍼 — 입력은 `window_scores` 의 기간 전체 집계(R46: 신뢰 불가 점수 제외).
    Shared helper: avg_score, score_delta, grade from `window_scores` aggregates (R46: unreliable excluded).
    """
    avg_score = _verified_average(cur)
    prev_avg = _verified_average(prev)
    score_delta = (
        round(avg_score - prev_avg, 1)
        if (avg_score is not None and prev_avg is not None)
        else None
    )
    grade = calculate_grade(int(avg_score)) if avg_score is not None else "?"
    return avg_score, score_delta, grade


def _count_issues_and_high_security(analyses: list) -> tuple[dict[str, int], int]:
    """분석 목록에서 이슈 빈도 카운터 + 보안 HIGH/ERROR 카운트 집계.

    Aggregate the issue-frequency counter + count of HIGH/ERROR security issues from analyses.
    """
    issue_counter: dict[str, int] = {}
    high_security = 0
    for a in analyses:
        for issue in (a.result or {}).get("issues", []):
            if not isinstance(issue, dict):
                continue
            key = issue.get("message") or issue.get("code")
            if key:
                issue_counter[key] = issue_counter.get(key, 0) + 1
            if (
                issue.get("category") == "security"
                and issue.get("severity", "").upper() in ("HIGH", "ERROR")
            ):
                high_security += 1
    return issue_counter, high_security


def issue_basis(analysis_count: int) -> int:
    """이슈 수치(반복 이슈 · 보안 HIGH · 카테고리 · 문제 파일 · AI 제안)가 읽는 분석 수 — 기간 안 최근 `constants.ISSUE_AGGREGATE_MAX_ANALYSES` 건까지.
    화면은 이 값이 `analysis_count` 보다 작을 때만 «최근 N건 기준» 을 적는다.
    How many analyses the issue figures read; screens say so only when it is below analysis_count.
    """
    return min(analysis_count, constants.ISSUE_AGGREGATE_MAX_ANALYSES)


def repo_kpi(  # pylint: disable=too-many-locals
    db: Session, repo_id: int, days: int = 30, now: datetime | None = None
) -> dict[str, Any]:
    """KPI 4종 — 평균 점수/등급/분석수/최다 반복 이슈/보안 HIGH/점수 delta.

    분석 수 · 평균 · 등급 · delta 는 기간 전체, 최다 반복 이슈 · 보안 HIGH 는 기간 안 최근 `constants.ISSUE_AGGREGATE_MAX_ANALYSES` 건이다.
    Returns KPI dict with avg_score, grade, analysis_count, top_recurring_issue,
    top_recurring_count, high_security_count, score_delta. Count, average, grade and delta cover the
    whole window; the recurring issue and HIGH security count come from its latest analyses.
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    since = _now - timedelta(days=days)
    cur = window_scores(db, [repo_id], since, _now, end_inclusive=True).get(repo_id)

    # 직전 동일 기간 (delta 비교용) — 끝은 열린 구간이다(`since` 는 이번 기간 몫)
    # Previous identical window for delta comparison; open at its end (`since` belongs to this window)
    prev = window_scores(db, [repo_id], _now - timedelta(days=days * 2), since).get(repo_id)

    avg_score, score_delta, grade = compute_score_kpi(cur, prev)

    issue_counter, high_security = _count_issues_and_high_security(_fetch_analyses(db, repo_id, days, _now))

    top_issue, top_count = None, 0
    if issue_counter:
        top_issue, top_count = max(issue_counter.items(), key=lambda x: x[1])

    return {
        "avg_score": avg_score,
        "grade": grade,
        "analysis_count": cur.analyses if cur else 0,
        "top_recurring_issue": top_issue,
        "top_recurring_count": top_count,
        "high_security_count": high_security,
        "score_delta": score_delta,
    }


def _trend_rows(repo_id: int, days: int, now: datetime) -> tuple:
    """추세가 평균하는 행의 조건 — 기간 안 · 결과가 SQL NULL 아님 · 점수 NULL 아님. `now` 는 naive UTC.

    추세와 그 «미검증 포함» 표기가 같은 모집단을 세도록 둘이 이 조건 하나를 쓴다.
    WHERE clauses for the rows the trend averages; the trend and its unverified note share them.
    """
    return (
        Analysis.repo_id == repo_id,
        Analysis.created_at >= now - timedelta(days=days),
        Analysis.created_at <= now,
        Analysis.result.isnot(None),
        Analysis.score.isnot(None),
    )


def repo_trend_unverified_count(
    db: Session, repo_id: int, days: int = 30, now: datetime | None = None
) -> int:
    """추세가 평균하는 행 중 미검증(`score_unreliable`) 수 — repos 레포트의 «미검증 포함» 표기용.

    추세 값은 바꾸지 않는다(API·MCP 그대로). KPI 평균·등급은 검증된 점수만 쓰므로 화면이 그 차이를 적는다.
    How many of the rows the trend averages are unverified, for the repos report note; trend values
    stay as they are, while the KPI average and grade use verified scores only.
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    # 미검증 = `score_unreliable IS TRUE` — KPI 의 검증(`IS NOT TRUE`)과 겹치지도 비지도 않게 가른다.
    # Unverified is IS TRUE, the exact complement of the KPI's verified (IS NOT TRUE).
    count = db.execute(
        select(func.count()).select_from(Analysis)  # pylint: disable=not-callable
        .where(*_trend_rows(repo_id, days, _now))
        .where(Analysis.score_unreliable.is_(True))
    ).scalar_one()
    return int(count)


def repo_score_trend(
    db: Session, repo_id: int, days: int = 30, now: datetime | None = None
) -> list[dict[str, Any]]:
    """날짜별 평균 점수 시계열 — 트렌드 차트용, 고른 기간 전체.

    점수가 기록된 분석 전부(미검증 포함 · 점수 NULL 만 뺀다)를 묶는다. 결과 JSON 은 읽지 않는다.
    Returns daily avg score series for trend chart over the whole window.
    Bins every recorded score (unverified included, NULL skipped) by date (UTC), oldest first.
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    rows = db.execute(
        select(Analysis.created_at, Analysis.score).where(*_trend_rows(repo_id, days, _now))
    )

    # 날짜별 점수 집계 (KST 아닌 UTC 기준)
    # Group scores by date (UTC)
    buckets: dict[str, list[float]] = {}
    for created_at, score in rows:
        buckets.setdefault(created_at.strftime("%Y-%m-%d"), []).append(float(score))

    return [
        {
            "date": date_key,
            "avg_score": round(sum(scores) / len(scores), 1),
            "count": len(scores),
        }
        for date_key, scores in sorted(buckets.items())
    ]


def repo_recurring_issues(
    db: Session, repo_id: int, days: int = 30, n: int = 10, now: datetime | None = None
) -> list[dict[str, Any]]:
    """이슈 빈도 Top N — category/severity/tool/language 포함, 빈도 내림차순.

    Top N issues by frequency, sorted descending.
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    analyses = _fetch_analyses(db, repo_id, days, _now)

    counter: dict[str, int] = {}
    meta: dict[str, dict[str, str]] = {}
    for a in analyses:
        for issue in (a.result or {}).get("issues", []):
            if not isinstance(issue, dict):
                continue
            key = issue.get("message") or issue.get("code")
            if not key:
                continue
            counter[key] = counter.get(key, 0) + 1
            if key not in meta:
                meta[key] = {
                    "category": issue.get("category", ""),
                    "severity": issue.get("severity", ""),
                    "tool": issue.get("tool", ""),
                    "language": issue.get("language", ""),
                }

    return [
        {
            "message": msg,
            "count": cnt,
            "category": meta[msg]["category"],
            "severity": meta[msg]["severity"],
            "tool": meta[msg]["tool"],
            "language": meta[msg]["language"],
        }
        for msg, cnt in sorted(counter.items(), key=lambda x: x[1], reverse=True)[:n]
    ]


def repo_problem_files(
    db: Session, repo_id: int, days: int = 30, n: int = 5, now: datetime | None = None
) -> list[dict[str, Any]]:
    """문제 파일 Top N — file_feedbacks[].file 빈도 집계 + 프로그레스 바용 pct.

    Top N problem files by frequency, with pct relative to max count.
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    analyses = _fetch_analyses(db, repo_id, days, _now)

    counter: dict[str, int] = {}
    for a in analyses:
        for fb in (a.result or {}).get("file_feedbacks", []):
            if not isinstance(fb, dict):
                continue
            fname = fb.get("file")
            if fname:
                counter[fname] = counter.get(fname, 0) + 1

    if not counter:
        return []

    sorted_items = sorted(counter.items(), key=lambda x: x[1], reverse=True)[:n]
    max_count = sorted_items[0][1]
    return [
        {"file": fname, "count": cnt, "pct": round(cnt / max_count * 100)}
        for fname, cnt in sorted_items
    ]


def repo_ai_suggestions(
    db: Session, repo_id: int, days: int = 30, n: int = 10, now: datetime | None = None
) -> list[dict[str, Any]]:
    """AI 제안 Top N — 60자 prefix 그룹화, ai_review_status=success 분석만 포함.

    Top N AI suggestions grouped by 60-char prefix, success analyses only.
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    analyses = _fetch_analyses(db, repo_id, days, _now)

    counter: dict[str, int] = {}
    for a in analyses:
        if (a.result or {}).get("ai_review_status") != "success":
            continue
        for suggestion in (a.result or {}).get("ai_suggestions", []):
            if not isinstance(suggestion, str) or not suggestion.strip():
                continue
            prefix = suggestion[:60]
            counter[prefix] = counter.get(prefix, 0) + 1

    return [
        {"suggestion": prefix, "count": cnt}
        for prefix, cnt in sorted(counter.items(), key=lambda x: x[1], reverse=True)[:n]
    ]


def _classify_issue_bucket(issue: object) -> str | None:
    """이슈를 category×severity 4-way 버킷 키로 분류 (해당 없으면 None).

    Classify an issue into one of the 4-way category×severity bucket keys (None if not applicable).
    """
    if not isinstance(issue, dict):
        return None
    category = issue.get("category", "")
    is_error = issue.get("severity", "").upper() in ("HIGH", "ERROR")
    if category == "security":
        return "security_error" if is_error else "security_warning"
    if category == "code_quality":
        return "code_quality_error" if is_error else "code_quality_warning"
    return None


def repo_category_breakdown(
    db: Session, repo_id: int, days: int = 30, now: datetime | None = None
) -> dict[str, int]:
    """이슈 카테고리×심각도 4-way 분포 — Chart.js 도넛용.

    4-way issue distribution for Chart.js donut chart.
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    analyses = _fetch_analyses(db, repo_id, days, _now)

    counts: dict[str, int] = {
        "security_error": 0,
        "security_warning": 0,
        "code_quality_error": 0,
        "code_quality_warning": 0,
    }
    for a in analyses:
        for issue in (a.result or {}).get("issues", []):
            key = _classify_issue_bucket(issue)
            if key:
                counts[key] += 1

    counts["total"] = sum(counts.values())
    return counts


# ─── AI 내러티브 ──────────────────────────────────────────────────────────


def _is_narrative_payload(candidate: str) -> bool:
    """후보가 서술 본문인가 — `{"text": 문자열}` 로 읽힌다(값 속 "text" 라는 글자는 아니다).
    True when the candidate parses into an object whose `text` key holds a string.
    """
    try:
        data = json.loads(candidate)
    except ValueError:
        return False
    return isinstance(data, dict) and isinstance(data.get("text"), str)


def _extract_narrative_json(text: str) -> str:
    """Claude 응답에서 JSON 추출 — 서술 본문인 바깥 객체 우선, 그다음 코드 블록, {~} fallback.

    🔴 펜스를 먼저 고르면 서술 속 ```` ```{}``` ```` 의 `{}` 를 읽어 원문 JSON 전체가 text 로 나간다 (#1702).
    Extract JSON — the outer object when it is a narrative body, then a fenced block, then braces.
    Fence-first read the `{}` of a fence inside the narrative and leaked the raw JSON as text.
    """
    cleaned = text.strip()
    first, last = cleaned.find("{"), cleaned.rfind("}")
    outer = cleaned[first : last + 1] if first != -1 and last > first else None  # noqa: E203
    if outer is not None and _is_narrative_payload(outer):
        return outer
    block = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL | re.IGNORECASE)
    if block:
        return block.group(1)
    return outer if outer is not None else cleaned


def _text_at_cap(response: object) -> str:
    """상한에서 멈춘 응답의 text — text 블록이 없으면 `ValueError` 가 아니라 잘림이다 (#1702).
    상한이 아니면 이 함수를 쓰지 않는다 — `last_text_block` 의 ValueError 가 그대로 기록된다.
    Text of a response stopped at the cap; no text block is truncation, not a ValueError.
    """
    try:
        return last_text_block(response)
    except ValueError as exc:
        raise _NarrativeTruncated from exc


def _narrative_text(raw: str, *, at_cap: bool) -> str:
    """응답에서 서술 문자열을 꺼낸다 — 상한에서 멈췄으면 `{"text": 문자열}` 로 닫힌 본문만 받는다 (#1700).

    스키마가 `{"text": string}` 하나라 본문이 닫혔다는 것은 모델이 문자열을 끝냈다는 뜻이다 — ai_review 와 같은 관용.
    상한에서 멈췄는데 읽을 수 없으면 `_NarrativeTruncated`, 상한이 아니면 원래 예외 그대로다.
    With the {"text": string} schema a closed body means the string was finished, so at the cap it is kept
    (the ai_review idiom); an unreadable body at the cap raises _NarrativeTruncated, otherwise the original error.
    """
    try:
        data = json.loads(_extract_narrative_json(raw))
        text = str(data.get("text", raw))
    except (ValueError, AttributeError) as exc:
        if at_cap:
            raise _NarrativeTruncated from exc
        raise
    # 상한에서는 `text` 폴백(raw)을 받지 않는다 — 기대한 모양이 아니면 읽을 수 없는 본문이다.
    # At the cap the raw-text fallback is refused: anything but {"text": str} is unreadable.
    if at_cap and not isinstance(data.get("text"), str):
        raise _NarrativeTruncated
    return text


def _log_narrative_failure(exc: Exception, status: str, output_tokens: int) -> str:
    """실패를 로그에 남기고 기록할 error_type 을 돌려준다 — 잘림은 WARNING + `max_tokens` (#1700).

    except 블록 안에서 부른다 — `logger.exception` 이 처리 중인 예외를 싣는다.
    Called inside the except block; truncation is a WARNING and `max_tokens`, the rest keep the class name.
    """
    if isinstance(exc, _NarrativeTruncated):
        logger.warning(
            "repo_insight_narrative truncated at max_tokens=%d (output_tokens=%d)",
            _NARRATIVE_MAX_TOKENS, output_tokens,
        )
        return "max_tokens"
    logger.exception("repo_insight_narrative failed (status=%s, exc=%s)", status, type(exc).__name__)
    return type(exc).__name__


def _status_for_recorded_error(error_type: str) -> str:
    """부정 캐시에 기록된 유형을 반환 status 로 되돌린다 — 아래 except 의 #1458 벤더/우리 구분과 같은 축.

    `anthropic.APIError` 하위 클래스 이름이거나 `TimeoutError` · `refused`(안전 거절, #1905) 면 `api_error`, 나머지
    (`max_tokens` · `JSONDecodeError` · 우리 코드 예외)는 `internal_error`.
    🔴 근사다: 기록에는 클래스명만 남아 `deadline.expired()` 를 다시 볼 수 없으므로, 기록된
    `TimeoutError` 는 페이지 기한 초과로 간주한다(우리 코드의 TimeoutError 도 여기선 api_error 가 된다).
    Map a recorded type back to the returned status on the same axis as the #1458 split below: an
    `anthropic.APIError` subclass name or `TimeoutError` is `api_error`, anything else `internal_error`.
    Approximation: only the class name was recorded, so a recorded TimeoutError is assumed to be the
    page deadline (a TimeoutError raised by our own code also maps to api_error here).
    """
    if error_type in ("TimeoutError", _REFUSED, SchemaEnforcementError.__name__):
        return "api_error"
    cls = getattr(anthropic, error_type, None) if error_type else None
    if isinstance(cls, type) and issubclass(cls, anthropic.APIError):
        return "api_error"
    return "internal_error"


# 안전 거절(사슬 전체)의 부정 캐시 유형 — 벤더 쪽 실패라 api_error 로 되살린다 (#1905).
# Negative-cache type for a refusal by the whole chain; a vendor-side failure, so it maps back to api_error.
_REFUSED = "refused"


async def _record_narrative_cost(  # pylint: disable=too-many-arguments
        *, repo_id: int, user_id: int | None, model: str, duration_ms: float, status: str, error_type: str,
        input_tokens: int, output_tokens: int, cache_read_tokens: int, cache_creation_tokens: int,
        thinking_tokens: int | None = None) -> None:
    """리포 서술 비용 행 하나 — INSERT(WorkerSessionLocal)는 동기 DB 다, 루프 밖에서 (#1701).

    One repo-narrative cost row; the INSERT is sync DB work, so it runs off the loop.
    """
    await run_in_threadpool(
        log_claude_api_call, model=model, duration_ms=duration_ms, status=status, error_type=error_type,
        repo_id=repo_id, user_id=user_id, input_tokens=input_tokens, output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens, cache_creation_tokens=cache_creation_tokens,
        thinking_tokens=thinking_tokens,
    )


def _record_narrative_error(
    db: Session, *, user_id: int | None, repo_id: int, days: int,
    language: str, error_type: str, now: datetime | None,
) -> None:
    """user_id 가 있으면 내러티브 캐시에 에러 기록 (no_data/api_error/internal_error 공통).

    기록하는 것은 `error_type` 이지 반환 status 가 아니다 — 예외 클래스명이거나 리터럴
    `no_data` · `max_tokens`(상한에서 멈췄고 본문을 읽을 수 없음, #1700)다. #1458 의
    벤더/우리코드 분류는 반환 dict 에만 있고 캐시 동작은 바뀌지 않는다.
    Records error_type, not the returned status: an exception class name or the literal
    `no_data` / `max_tokens` (stopped at the cap with an unreadable body). The #1458
    vendor/ours split lives in the return dict only and does not change caching behaviour.
    부정 캐시 적중 시 status 는 `_status_for_recorded_error` 가 이 유형에서 되살린다.
    `now=None` 이면 기록 시각은 저장소가 찍는 **지금**이다.
    On a negative-cache hit `_status_for_recorded_error` rebuilds the status from this type;
    `now=None` stamps the failure at record time.
    """
    if user_id is None:
        return
    from src.repositories import insight_narrative_cache_repo  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    insight_narrative_cache_repo.record_error_repo(
        db, user_id=user_id, repo_id=repo_id, days=days,
        language=language, error_type=error_type, now=now,
    )


def invalidate_repo_insight_narrative(db: Session, *, user_id: int, repo_id: int, days: int) -> None:
    """새로 고침 — (user_id, repo_id, days) 리포 서술 캐시를 언어 무관하게 지운다(성공·실패 행 모두).
    라우트의 PRG(새로 고침)만 부른다 — 지우기만 하고 Claude 는 부르지 않는다. 재생성은 그 뒤 GET 의 캐시 miss 다.
    Refresh: drop the (user_id, repo_id, days) narrative rows in every language, success and
    failure alike. Called only by the route's PRG; deletes only, never calls Claude.
    """
    # pylint: disable=import-outside-toplevel
    from src.repositories import insight_narrative_cache_repo  # noqa: PLC0415
    insight_narrative_cache_repo.invalidate_repo(db, user_id=user_id, repo_id=repo_id, days=days)


async def repo_insight_narrative(  # pylint: disable=too-many-arguments,too-many-locals,too-many-return-statements
    db: Session,
    repo_id: int,
    days: int = 30,
    *,
    repo_full_name: str = "",
    kpi: dict[str, Any],
    recurring: list[dict[str, Any]],
    now: datetime | None = None,
    user_id: int | None = None,
    language: str = "en",
    call_claude: bool = True,
) -> dict[str, Any]:
    """리포별 Claude AI 진단 내러티브 — 1h TTL 캐시(새로 고침은 라우트의 PRG 가 지운 뒤 다시 부른다).

    Repo-level Claude AI narrative — 1h TTL cache (Refresh = the route's PRG deleting it first).
    Returns: {"text": str, "status": "success"|"no_api_key"|"no_data"|"api_error"
                                |"internal_error"|"disabled"|"daily_limit"|"pending"}
      🔴 `api_error` = 벤더(`anthropic.APIError` · 페이지 기한 초과), `internal_error` = 우리 코드.
      api_error means the vendor failed; internal_error means our code did.
      `pending` = `call_claude=False` 인데 Claude 를 불러야 할 때(캐시 · 부정 캐시 · 한도 · 데이터 0 을 모두 지난 뒤) —
      페이지는 자리만 그리고 유료 호출은 조각 경로가 한다(원장 #1706 안 C 를 리포 인사이트에).
      `pending` = call_claude=False past every guard: the page draws a placeholder, the fragment route makes the call.
    """
    # 비용 제어 — INSIGHT_DISABLED=1 시 리포 내러티브 전면 차단(API 호출 0).
    # Cost control — INSIGHT_DISABLED=1 disables the per-repo narrative entirely.
    if is_disabled("INSIGHT"):
        return {"text": "", "status": "disabled"}

    api_key = settings.anthropic_api_key
    if not api_key:
        return {"text": "", "status": "no_api_key"}

    # 같은 인사이트를 겹쳐 만들지 않는다 — 기다린 요청은 앞 요청이 남긴 캐시(실패면 부정 캐시)로 끝난다.
    # Never generate the same insight twice at once; a waiting request ends on what the first one cached.
    turn = ("repo", user_id, repo_id, days, language) if call_claude and user_id is not None else None
    async with insight_cost_guard.generation_turn(db, turn):
        return await _generate_repo_narrative(
            db, repo_id, days, repo_full_name=repo_full_name, kpi=kpi, recurring=recurring, now=now,
            api_key=api_key, user_id=user_id, language=language, call_claude=call_claude,
        )


async def _generate_repo_narrative(  # pylint: disable=too-many-arguments,too-many-locals
    db: Session, repo_id: int, days: int, *, repo_full_name: str, kpi: dict[str, Any],
    recurring: list[dict[str, Any]], now: datetime | None, api_key: str, user_id: int | None, language: str,
    call_claude: bool,
) -> dict[str, Any]:
    """`repo_insight_narrative` 의 본체 — 캐시 · 한도를 보고, 필요하면 Claude 를 부른다(차례를 얻은 뒤).

    The body of `repo_insight_narrative`: caches and caps first, then the Claude call, once it has its turn.
    """
    # 🔴 aware 유지 (회고 P1-B) — 이 함수의 _now 는 컬럼 비교가 아니라 insight_narrative_cache_repo
    #   에만 전달된다. 캐시 repo 는 DB 읽기값을 aware 로 정규화해 비교하는 자체 규약이라 aware now 필요.
    #   (형제 함수들은 _fetch_analyses 로 Analysis.created_at[naive] 과 비교하므로 to_naive_utc 사용.)
    # Keep aware here — this _now only feeds the cache repo, which uses an aware-normalization convention.
    _now = now or datetime.now(timezone.utc)

    # 🔴 Claude await 앞뒤의 동기 DB 는 워커 스레드에서 — 루프에서 돌면 운영 왕복(DB 이전 전 ≈0.21 s · 뒤 ≈2 ms)마다
    #   프로세스의 모든 요청(웹훅 202 포함)이 선다 (#1701). 세션은 한 번에 한 스레드만 쓴다(순차 인계):
    #   anyio 취소는 스레드가 끝날 때까지 기다린다. Claude await 만 루프에 남는다.
    # Sync DB work around the Claude await runs in a worker thread; on the loop every production round
    #   trip stalled the whole process. The session is handed over sequentially, one thread at a time.
    prepared = await run_in_threadpool(
        _prepare_repo_narrative, db, repo_id, days, repo_full_name=repo_full_name, kpi=kpi,
        recurring=recurring, now=_now, user_id=user_id, language=language,
    )
    if isinstance(prepared, dict):
        return prepared
    if not call_claude:
        # 캐시 미스 — 페이지는 여기서 멈추고 조각 요청이 다시 부른다(그 요청이 같은 가드를 다시 지난다).
        # Cache miss: the page stops here; the fragment request calls again and passes the same guards.
        return {"text": "", "status": "pending"}
    user_prompt = prepared
    # 🔴 **실제로 소비된 토큰은 error 경로에서도 보고한다** (backlog R65) — 응답이 있으면 `record_response` 가
    # 그 응답의 토큰을 적는다. 호출 자체가 실패하면 도우미가 0 으로 적는다 — 그 경우엔 0 이 맞다.
    # 저장값 해석 · effort · 거절 재시도는 도우미가 한다 — create 와 비용 행이 같은 판을 적는다 (#1905).
    # Tokens actually consumed are reported on the error path too (record_response reads the response); the
    # helper resolves the stored value and owns effort and the refusal retry (#1905).
    record = functools.partial(_record_narrative_cost, repo_id=repo_id, user_id=user_id)
    unfinished = Unfinished()
    outcome: CallOutcome | None = None
    # 마지막 응답의 행을 이미 썼는가 — 그 뒤의 실패(부정 캐시 기록 등)가 같은 응답을 또 적지 않게.
    # Whether the final response's row is written, so a later failure (e.g. the negative cache) never writes it twice.
    final_written = False
    client = new_async_anthropic(
        api_key=api_key, timeout=60.0, max_retries=2,
        caller="repo_insight", retry_after_cap=ANTHROPIC_RETRY_AFTER_CAP_PAGE_SECONDS,
    )
    # 전체 기한 — 안에는 SDK 호출만 둔다. 파싱이 밖이어야 벤더/우리 코드 라벨이 갈린다 (#1697).
    # Total deadline around the SDK call only; parsing stays outside so the vendor/ours split holds.
    deadline = asyncio.timeout(ANTHROPIC_PAGE_DEADLINE_SECONDS)
    try:
        async with deadline:
            outcome = await create_json_message(
                client, model_value=None, default_value=settings.claude_insight_model,
                max_tokens=_NARRATIVE_MAX_TOKENS, system=None,
                # 🔴 응답 형식을 스키마로 강제 (backlog R51). `data.get("text", raw)` 폴백은 상한이
                #    아닌 멈춤에만 쓴다 — 상한(max_tokens)에서 멈추면 `_narrative_text` 가 거절한다.
                # Schema-enforced shape; the raw-text fallback applies only to a non-cap stop
                # (`_narrative_text` refuses it at max_tokens).
                schema={
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                    "additionalProperties": False,
                },
                messages=[{"role": "user", "content": user_prompt}],
                record=record, unfinished=unfinished, effort=constants.INSIGHT_EFFORT,
            )
        response = outcome.response
        duration_ms = (time.perf_counter() - outcome.started) * 1000
        if outcome.refused:
            # 거절(사슬 전체) — 본문이 없다. 벤더 쪽 실패라 api_error · 부정 캐시는 refused (#1905).
            # A refusal by the whole chain has no body: api_error, negative-cached as refused.
            await record_response(record, response, model=outcome.requested, duration_ms=duration_ms,
                                  status="refused")
            final_written = True
            await run_in_threadpool(
                _record_narrative_error,
                db, user_id=user_id, repo_id=repo_id, days=days,
                language=language, error_type=_REFUSED, now=now,
            )
            return {"text": "", "status": "api_error"}
        _, output_tokens = extract_anthropic_usage(response)
        # 🔴 **추출·파싱을 로그보다 먼저** (backlog R63). 이전에는 `status="success"` 를 먼저
        # 기록하고 그 뒤 파싱이 실패하면 except 가 `status="error"` 를 **또** 남겨,
        # 한 번의 API 호출이 비용 테이블에 **2행**을 만들었다(성공률·비용 집계 왜곡).
        # Extract and parse before logging: the old order produced two rows for one call.
        # 🔴 상한 판정은 `stop_reason` 으로만 한다 — 출력 토큰 수로 추정하지 않는다 (#1700).
        #   SDK `StopReason` 의 정확한 값 비교다. 닫힌 본문은 success + 경고, 못 읽으면 `max_tokens`.
        #   `stop_sequence` · `refusal` 등 다른 값은 상한이 아니다 — 파싱 결과가 그대로 판정한다.
        # Cap detection reads stop_reason only; a closed body at the cap is kept with a warning.
        at_cap = getattr(response, "stop_reason", None) == "max_tokens"
        raw = _text_at_cap(response) if at_cap else last_text_block(response)
        result: dict[str, Any] = {"text": _narrative_text(raw, at_cap=at_cap), "status": "success"}
        if at_cap:
            logger.warning(
                "repo_insight_narrative reached max_tokens=%d (output_tokens=%d), body closed and kept",
                _NARRATIVE_MAX_TOKENS, output_tokens,
            )
        # 🔴 로그는 **결과 조립이 끝난 뒤**다 (R63 · Grok `32b9a2f9` 2차 적발).
        # 1차 수정은 `json.loads` 뒤로만 옮겼는데, 유효 JSON 이 **dict 가 아니면**
        # (`"문자열"` · `[1,2]`) 그 다음 줄의 `data.get` 이 터져 여전히
        # `['success', 'error']` 2행이었다. success 로그는 **더 이상 예외가 날 수 없는
        # 지점** 이후에만 찍는다.
        # Log only after the result is fully built: a valid but non-dict JSON made
        # `data.get` raise *after* the success row was already written.
        await record_response(record, response, model=outcome.requested, duration_ms=duration_ms,
                              status="success")
    except Exception as exc:  # pylint: disable=broad-exception-caught  # noqa: BLE001
        # 🔴 **벤더 실패와 우리 코드 버그를 다른 status 로 가른다** (#1458).
        #   try 안에는 API 호출과 **그 뒤의 파싱**이 함께 있다(R63 — 2행 기록을 막느라
        #   의도적으로 넣었다). 그래서 `json.loads` 실패도 여기로 오는데, 예전에는 전부
        #   `api_error` 였다. 운영 실측 3건이 그랬다: `output_tokens=600` — **과금까지 된
        #   뒤 우리 파서가 터진 것**을 벤더 장애로 집계했다.
        #   판정 근거는 `anthropic.APIError` 하위 여부뿐이다(형제 호출부와 동일한 축).
        # Split vendor failures from our own bugs: this try covers the API call AND the
        # parsing that follows it, so a JSONDecodeError used to be recorded as api_error.
        #   기한 초과도 벤더 지연이다 — 단 `TimeoutError` 이고 «우리» 기한이 끝났을 때만 (#1697).
        #   클래스만 보면 우리 코드의 TimeoutError 가, expired() 만 보면 기한 뒤 파싱 실패가 벤더로 샌다.
        # A deadline miss is vendor too, but only a TimeoutError raised when OUR deadline expired.
        # 스키마에 맞지 않은 답이 거듭된 것도 벤더 쪽이다 / repeated schema misses are the vendor's too.
        vendor = isinstance(exc, (anthropic.APIError, SchemaEnforcementError)) or (
            isinstance(exc, TimeoutError) and deadline.expired()
        )
        #   잘림은 새 status 없이 기존 `internal_error`(수정 전 JSONDecodeError 경로와 같은 값)로 두고
        #   error_type 만 `max_tokens` 로 가른다 — 상한은 우리 설정이다.
        # Truncation keeps the existing internal_error status; only error_type says max_tokens.
        status = "api_error" if vendor else "internal_error"
        error_type = _log_narrative_failure(
            exc, status, extract_anthropic_usage(outcome.response)[1] if outcome is not None else 0)
        # 응답을 받은 뒤의 실패는 그 응답의 행 · 기한에 걸린 시도는 unfinished 의 행 — 호출 자체의 예외는
        # 도우미가 이미 적었다. 어느 쪽이든 호출당 1행이다 (R63).
        # A failure after a response writes that response's row; a deadline writes the unfinished attempt;
        # an exception from the call itself was already written by the helper. One row per call either way.
        if outcome is not None and not final_written:
            await record_response(record, outcome.response, model=outcome.requested,
                                  duration_ms=(time.perf_counter() - outcome.started) * 1000,
                                  status="error", error_type=error_type)
        await unfinished.flush(record, error_type=error_type)
        # 주입된 `now`(운영에선 None → 기록 시점)로 찍는다 — 요청 시작으로 찍으면 부정 캐시 창이 호출 시간만큼 준다.
        # Stamp with the injected `now` (None in production → record time), not the request start.
        await run_in_threadpool(
            _record_narrative_error,
            db, user_id=user_id, repo_id=repo_id, days=days,
            language=language, error_type=error_type, now=now,
        )
        return {"text": "", "status": status}
    finally:
        # 바깥 취소는 위 except 를 거치지 않는다 — 나가 있던 호출의 행을 여기서 적는다(다른 길에선 이미 비어 있다).
        # An outside cancel skips the except above; the call that was out is written here (empty on other paths).
        await unfinished.flush(record, error_type="CancelledError")
        # 호출당 생성한 AsyncAnthropic httpx 커넥션 풀 해제 — 미종료 시 FD 누수 (WBS P1).
        # Close the per-call AsyncAnthropic httpx pool — leaks FDs/connections if left open.
        await aclose_anthropic_client(client)

    if user_id is not None:
        await run_in_threadpool(
            _cache_repo_narrative, db, user_id=user_id, repo_id=repo_id, days=days,
            language=language, response=result, now=_now,
        )

    return result


def _issue_scope_line(analysis_count: int) -> str:
    """서술 프롬프트 한 줄 — 이슈 수치가 최근 N건에서 왔다고 밝힌다. 잘리지 않았으면 빈 문자열(화면 표기와 같은 조건).
    Prompt line saying the issue figures come from the latest N analyses; empty when nothing was cut.
    """
    basis = issue_basis(analysis_count)
    if basis < analysis_count:
        return f"Security HIGH and the issues below come from the latest {basis} of these analyses\n"
    return ""


def _prepare_repo_narrative(  # pylint: disable=too-many-arguments
    db: Session, repo_id: int, days: int, *, repo_full_name: str, kpi: dict[str, Any],
    recurring: list[dict[str, Any]], now: datetime, user_id: int | None,
    language: str,
) -> dict[str, Any] | str:
    """Claude 호출 앞의 동기 단계 — 끝낼 응답(dict)이나 보낼 프롬프트(str)를 돌려준다(워커 스레드에서).

    캐시·부정 캐시·데이터 0건이면 응답 dict 로 끝낸다. 프롬프트를 돌려줄 때는 세션의
    트랜잭션을 끝내 풀 연결을 돌려준 뒤다 (#1697).
    Sync phase before the Claude call (worker thread): a final response dict on cache / negative
    cache / no data, otherwise the prompt string, after releasing the pooled connection.
    """
    if user_id is not None:
        # pylint: disable=import-outside-toplevel
        from src.repositories import insight_narrative_cache_repo  # noqa: PLC0415

        # 새로 고침은 라우트의 PRG 가 행을 지운 뒤 다시 부른다 — 여기에 «캐시를 건너뛰는» 길은 두지 않는다(유료 호출).
        # Refresh is the route's PRG deleting the rows first; no cache-skipping path here (a paid call).
        cached = insight_narrative_cache_repo.get_fresh_repo(
            db, user_id=user_id, repo_id=repo_id, days=days, language=language, now=now,
        )
        if cached:
            return cached
        # 부정 캐시 — 창 안의 최근 실패면 Claude 를 부르지 않고 같은 실패를 돌려준다.
        #   부르지 않았으니 실패를 다시 기록하지도 비용 행을 남기지도 않는다. 새로 고침(PRG)은 행을 지워 넘는다.
        # Negative cache: a recent failure is returned without calling Claude.
        #   No call was made, so nothing is recorded or logged; Refresh (PRG) gets past it by deleting the row.
        recorded = insight_narrative_cache_repo.recent_error_repo(
            db, user_id=user_id, repo_id=repo_id, days=days, language=language, now=now,
        )
        if recorded is not None:
            return {"text": "", "status": _status_for_recorded_error(recorded)}
        # 하루 한도 — 이 사용자의 오늘 호출이 한도면 부르지 않고 마지막 결과(없으면 한도 상태)로 끝낸다
        #   (회고 원장 L17 P2-7). 캐시 · 부정 캐시 뒤 — 부를 일이 없으면 세지도 않는다.
        # Daily cap: at the cap, end with the latest result (or the limit status) instead of a new call.
        if insight_cost_guard.daily_limit_reached(db, user_id=user_id, now=now):
            latest = insight_narrative_cache_repo.get_latest_repo(
                db, user_id=user_id, repo_id=repo_id, days=days, language=language,
            )
            return insight_cost_guard.limited(latest, {"text": "", "status": "daily_limit"})

    if not kpi.get("analysis_count"):
        _record_narrative_error(
            db, user_id=user_id, repo_id=repo_id, days=days,
            language=language, error_type="no_data", now=now,
        )
        return {"text": "", "status": "no_data"}

    user_prompt = (
        f"Repository: {repo_full_name}\n"
        f"Period: last {days} days\n"
        f"Avg score: {kpi.get('avg_score')} ({kpi.get('grade')}), "
        f"delta: {kpi.get('score_delta')}\n"
        f"Analyses: {kpi.get('analysis_count')}\n"
        f"{_issue_scope_line(kpi['analysis_count'])}"
        f"Security HIGH: {kpi.get('high_security_count')}\n"
        f"Top recurring issue: {kpi.get('top_recurring_issue')} "
        f"({kpi.get('top_recurring_count')} times)\n"
        f"Top 5 issues: {json.dumps(recurring[:5], ensure_ascii=False)}\n\n"
        f"Please provide a 2-3 paragraph diagnostic narrative "
        f"in {LANG_NAMES.get(language, 'Korean')} summarizing "
        "this repository's code quality status, key recurring problems, and concrete "
        "next steps. Respond with strict JSON only: {\"text\": \"...narrative...\"}"
    )

    # 🔴 Claude 를 기다리는 동안 풀 연결·열린 트랜잭션을 쥐지 않는다 — 이후 캐시 쓰기는 새 트랜잭션 (#1697).
    # Release the pooled connection before the Claude await; later cache writes open a new transaction.
    release_session_before_claude(db)
    return user_prompt


def _cache_repo_narrative(
    db: Session, *, user_id: int, repo_id: int, days: int, language: str,
    response: dict[str, Any], now: datetime,
) -> None:
    """성공 서술을 캐시에 올린다 — 동기 DB 라 워커 스레드에서 부른다.
    Cache a successful narrative; sync DB work, called from a worker thread.
    """
    # pylint: disable=import-outside-toplevel
    from src.repositories import insight_narrative_cache_repo  # noqa: PLC0415

    insight_narrative_cache_repo.upsert_repo(
        db, user_id=user_id, repo_id=repo_id, days=days,
        language=language, response=response, now=now,
    )
