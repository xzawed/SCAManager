# pylint: disable=too-many-lines
"""Dashboard service — Phase 1 PR 4 + Phase 2 PR 1 (MVP-B + Auto-merge KPI).
Dashboard service for the /dashboard route.

Phase 1 함수 (MVP-B):
- dashboard_kpi — KPI 5 카드 (평균 점수 / 분석 건수 / 보안 HIGH / 활성 리포 / 이번 달 AI 비용)
- dashboard_trend — 날짜별 평균 점수 추세 (라인 차트)
- frequent_issues_v2 — global 자주 발생 이슈 (Q7 신규 · category/language/tool)

Phase 2 함수 (운영 데이터 기반 — MCP 검증 결과: success_rate 16.6% / unstable_ci 79%):
- auto_merge_kpi — Auto-merge 시도 success rate (단순 + retry-aware distinct PR 기준)
- merge_failure_distribution — 실패 사유 Top N + 비율 (운영 신호: unstable_ci 압도적)

Phase 3 함수 (PR 2):
- insight_narrative — Claude AI 기반 4 카드 인사이트 (positive / focus / metrics / next).
  PR 1 의 `build_cached_system_param` 헬퍼로 system prompt cache 5분 적용.

C1 Phase 4 — dashboard_kpi 에 monthly_cost 카드 추가 (Phase 2 cost_metrics_service.user_cost_summary 위임).

now 인자 의존성 주입 패턴 (analytics_service 와 동일).
"""
from __future__ import annotations

import asyncio
import functools
import json
import logging
import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import anthropic
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from src.config import settings
from src.models.analysis import Analysis
from src.models.analysis_feedback import AnalysisFeedback
from src.gate import _merge_attempt_states as _states
from src.models.merge_attempt import MergeAttempt
from src.models.repository import Repository
from src.scorer.calculator import calculate_grade
from src.shared.anthropic_caching import last_text_block, build_cached_system_param
from src.shared.claude_metrics import (
    ANTHROPIC_PAGE_DEADLINE_SECONDS, ANTHROPIC_RETRY_AFTER_CAP_PAGE_SECONDS, aclose_anthropic_client,
    extract_anthropic_usage, log_claude_api_call, new_async_anthropic, release_session_before_claude,
)
from src.shared.feature_kill_switch import is_disabled
from src.shared.claude_call import CallOutcome, Unfinished, create_json_message, record_response
from src import constants
from src.services import insight_cost_guard
from src.repositories import analysis_repo, insight_narrative_cache_repo
from src.shared.lang_names import LANG_NAMES
from src.shared.time_utils import to_naive_utc

logger = logging.getLogger(__name__)


# ─── KPI ──────────────────────────────────────────────────────────────────


def _rows_with_issues(db: Session, query_for: Callable[[Any], Any]) -> list[Any]:
    """`query_for(이슈 열)` 의 행들 — 이슈 열은 `_issue_dicts` 로 읽는다. / Rows of the query; read the column with `_issue_dicts`."""
    return analysis_repo.rows_with_result_part(
        db, Analysis.result["issues"], lambda column: query_for(column.label("issues")))


def _apply_analysis_user_filter(query, user_id: int | None):
    """Phase 3 PR 5 — Analysis 쿼리에 Repository.user_id 기반 권한 필터 적용.

    Phase 3 PR 5 — apply Repository.user_id-based permission filter to Analysis queries.

    user_id is None → 필터 미적용 (admin / legacy 호환).
    user_id 명시 → Repository.user_id == user_id OR Repository.user_id IS NULL (legacy 리포 호환).

    Pattern matches `src/ui/routes/overview.py:29` for app-level isolation.
    DB-level RLS policy (alembic 0026) provides 2nd layer for PG/Supabase environments.
    """
    if user_id is None:
        return query
    return query.join(Repository, Analysis.repo_id == Repository.id).where(
        (Repository.user_id == user_id) | (Repository.user_id.is_(None))
    )


def _apply_merge_attempt_user_filter(query, user_id: int | None):
    """Phase 3 PR 5 — MergeAttempt 쿼리에 Repository.full_name 기반 권한 필터 적용.

    MergeAttempt 는 repo_name (Repository.full_name) 으로 간접 격리.
    """
    if user_id is None:
        return query
    return query.join(Repository, MergeAttempt.repo_name == Repository.full_name).where(
        (Repository.user_id == user_id) | (Repository.user_id.is_(None))
    )


def dashboard_kpi(  # pylint: disable=too-many-locals
    db: Session,
    days: int = 7,
    *,
    now: datetime | None = None,
    user_id: int | None = None,
) -> dict[str, Any]:
    """KPI 5 카드 데이터 — 현재 days 윈도우 + 직전 동일 days 윈도우 비교 (delta).

    Phase 3 PR 5: `user_id` 명시 시 Repository.user_id 기반 격리 + legacy NULL 호환.
    user_id=None (default) 시 모든 리포 (admin / 단위 테스트 호환).
    pylint too-many-locals — Phase 3 PR 5 user_id 필터 추가로 16/15. cur/prev/total
    3 윈도우 페어 (각 query + 결과) = 6 + delta calc + KPI 5 카드 빌더(C1 Phase 4 monthly_cost 추가) = 본 한도 자연.

    C1 Phase 4: `monthly_cost` — 항상 30일 고정 윈도우 (`days` 인자와 무관, "이번 달" 의미 고정).

    Returns:
        {
          "avg_score": {"value": float|None, "grade": str|None, "delta": float|None},
          "analysis_count": {"value": int, "delta": int},
          "high_security_issues": {"value": int, "delta": int},
          "active_repos": {"value": int, "total": int, "delta": int},
          "monthly_cost": {"value": float, "delta": float|None, "by_model": dict[str, float]},
        }
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    cur_since = _now - timedelta(days=days)
    prev_since = _now - timedelta(days=days * 2)

    # 현재 + 직전 윈도우 분석 (delta 비교용) + user_id 권한 필터
    # Pull current and previous window analyses (for delta) + user_id permission filter
    def window(*bounds):
        return lambda issues: _apply_analysis_user_filter(
            select(Analysis.score, Analysis.repo_id, Analysis.score_unreliable, issues).where(*bounds), user_id)

    cur_analyses = _rows_with_issues(db, window(Analysis.created_at >= cur_since, Analysis.created_at <= _now))
    prev_analyses = _rows_with_issues(db, window(Analysis.created_at >= prev_since, Analysis.created_at < cur_since))

    # 활성 리포 total — user_id 기준
    # Active repos total — by user_id
    total_q = select(func.count(Repository.id))  # pylint: disable=not-callable
    if user_id is not None:
        total_q = total_q.where(
            (Repository.user_id == user_id) | (Repository.user_id.is_(None))
        )
    total_repos = db.scalar(total_q)

    return {
        "avg_score": _kpi_avg(cur_analyses, prev_analyses),
        "analysis_count": {
            "value": len(cur_analyses),
            "delta": len(cur_analyses) - len(prev_analyses),
        },
        "high_security_issues": _kpi_security(cur_analyses, prev_analyses),
        "active_repos": _kpi_active_repos(cur_analyses, prev_analyses, int(total_repos or 0)),
        "monthly_cost": _kpi_cost(db, user_id, _now),
    }


def _kpi_cost(db: Session, user_id: int | None, now: datetime) -> dict[str, Any]:
    """이번 달(30일 고정) Anthropic 비용 KPI — 사용자 귀속. user_id 없으면 집계 skip(0).

    Monthly (fixed 30d) Anthropic cost KPI — user-attributed. Skips aggregation (0) when
    user_id is None (admin/legacy path — no owner to attribute cost to).

    C1 Phase 4 — Phase 2 의 cost_metrics_service.user_cost_summary 위임. 항상 30일 고정
    윈도우 사용 (dashboard_kpi 의 `days` 인자와 무관 — "이번 달" 의미 고정).
    C1 Phase 4 — delegates to Phase 2's cost_metrics_service.user_cost_summary. Always uses
    a fixed 30-day window (independent of dashboard_kpi's `days` arg — "this month" is fixed).
    """
    if user_id is None:
        return {"value": 0.0, "delta": None,
                "by_model": {"sonnet": 0.0, "haiku": 0.0, "opus": 0.0, "fable": 0.0, "other": 0.0}}
    from src.services import cost_metrics_service  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    s = cost_metrics_service.user_cost_summary(db, user_id=user_id, days=30, now=now)
    return {"value": s["total_usd"], "delta": s["delta_usd"], "by_model": s["by_model"]}


def _issue_dicts(issues: Any) -> list[dict]:
    """이슈 목록(또는 그것을 담은 결과 전체)에서 dict 만 — 목록이 없으면 빈 목록.
    Dict items of an issue list, or of the whole result holding one; empty when there is no list.
    """
    if isinstance(issues, dict):
        issues = issues.get("issues")
    return [issue for issue in issues if isinstance(issue, dict)] if isinstance(issues, list) else []


def _reliable_scores(rows: list[Any]) -> list[float]:
    """검증된 점수만 — score 가 있고 저장할 때 판정해 둔 `score_unreliable` 이 참이 아닌 행(인사이트 화면과 같은 기준).
    Verified scores only: a score, and the write-time `score_unreliable` verdict is not true (as on the insights page).
    """
    return [float(row.score) for row in rows if row.score is not None and row.score_unreliable is not True]


def _kpi_avg(cur: list[Any], prev: list[Any]) -> dict[str, Any]:
    """평균 점수 + 등급 + delta 카드 빌더 (R46: 신뢰 불가 점수 제외 + 제외 건수 공개).

    cur/prev 는 `score` · `score_unreliable` 을 가진 행이다.
    R46: verified scores only; expose how many scored rows were excluded as unreliable.
    """
    cur_scored_total = sum(1 for a in cur if a.score is not None)
    prev_scored_total = sum(1 for a in prev if a.score is not None)
    cur_scored = _reliable_scores(cur)
    prev_scored = _reliable_scores(prev)
    avg_value = round(sum(cur_scored) / len(cur_scored), 1) if cur_scored else None
    prev_avg = round(sum(prev_scored) / len(prev_scored), 1) if prev_scored else None
    grade = calculate_grade(int(avg_value)) if avg_value is not None else None
    delta = (
        round(avg_value - prev_avg, 1) if (avg_value is not None and prev_avg is not None) else None
    )
    return {
        "value": avg_value,
        "grade": grade,
        "delta": delta,
        # 사용자가 숫자가 내려간 이유를 볼 수 있게 제외 건수를 공개 (R46 Axis B 가시성).
        # Surface exclusion count so the lower average is explainable (R46 Axis B visibility).
        "excluded_unreliable": cur_scored_total - len(cur_scored),
        "scored_total": cur_scored_total,
        "prev_excluded_unreliable": prev_scored_total - len(prev_scored),
    }


def _kpi_security(cur: list[Any], prev: list[Any]) -> dict[str, int]:
    """보안 HIGH 이슈 카운트 + delta 카드 빌더."""
    cur_high = _count_high_security(cur)
    return {"value": cur_high, "delta": cur_high - _count_high_security(prev)}


def _kpi_active_repos(
    cur: list[Any], prev: list[Any], total: int
) -> dict[str, int]:
    """활성 리포 수 + 전체 + delta 카드 빌더."""
    cur_active = len({a.repo_id for a in cur})
    return {
        "value": cur_active,
        "total": total,
        "delta": cur_active - len({a.repo_id for a in prev}),
    }


def _count_high_security(analyses: list[Any]) -> int:
    """행의 `issues`(결과 JSON 의 이슈 목록) 중 category=security AND severity=HIGH/ERROR 카운트.

    Count security issues with HIGH or ERROR severity from Analysis.result['issues'] JSON.

    PR #185 회귀 가드로 issues JSON 에 category/severity 필드 보장됨.
    PR #185 guard ensures category/severity fields are present in issues JSON.

    severity 이중 표현 — bandit 파서가 issue_severity=="HIGH" 를 Severity.ERROR="error"
    (소문자) 로 변환 저장하므로 "HIGH" (대소문자 무관) 과 "ERROR" (소문자) 모두 허용.
    Dual severity representation — bandit parser stores issue_severity=="HIGH" as
    Severity.ERROR="error" (lowercase), so we accept both "HIGH" (case-insensitive)
    and "error" from the stored JSON.
    """
    total = 0
    for a in analyses:
        for issue in _issue_dicts(a.issues):
            # severity 이중 표현 허용: bandit 파서가 "HIGH" → Severity.ERROR="error" 변환 저장
            # Accept dual forms: bandit parser converts issue_severity="HIGH" → stored as "error"
            sev = issue.get("severity", "").upper()
            if issue.get("category") == "security" and sev in ("HIGH", "ERROR"):
                total += 1
    return total


# ─── 추세 (라인 차트) ─────────────────────────────────────────────────────


def dashboard_trend(
    db: Session,
    days: int = 7,
    *,
    now: datetime | None = None,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    """날짜별 평균 점수 추세 (라인 차트용). Phase 3 PR 5: user_id 권한 필터.

    Returns:
        [{"date": "YYYY-MM-DD", "avg_score": float, "count": int}, ...]
        날짜 오름차순.
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    since = _now - timedelta(days=days)

    # R46: 신뢰 불가 점수는 일자 평균에서 제외 — 저장할 때 판정해 둔 열로 거르고 결과 JSON 은 읽지 않는다.
    # R46: exclude unreliable scores from daily averages by the write-time column; the result JSON is not read.
    base = (
        select(Analysis.score, Analysis.created_at)
        .where(Analysis.created_at >= since)
        .where(Analysis.score.isnot(None))
        .where(Analysis.score_unreliable.isnot(True))
        .order_by(Analysis.created_at.asc())
    )
    rows = db.execute(_apply_analysis_user_filter(base, user_id)).all()

    # Python-side 날짜별 그룹화 — SQLite/PG 날짜 함수 불일치 회피
    daily: dict[str, list[float]] = {}
    for score, created_at in rows:
        date_str = created_at.strftime("%Y-%m-%d") if created_at else ""
        if date_str:
            daily.setdefault(date_str, []).append(float(score))

    return [
        {
            "date": date_str,
            "avg_score": round(sum(scores) / len(scores), 1),
            "count": len(scores),
        }
        for date_str, scores in sorted(daily.items())
    ]


# ─── 자주 발생 이슈 (Q7 신규) ─────────────────────────────────────────────


def frequent_issues_v2(  # pylint: disable=too-many-locals
    db: Session,
    days: int = 7,
    *,
    n: int = 5,
    now: datetime | None = None,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    """global 자주 발생 이슈 — category/language/tool 보존. Phase 3 PR 5: user_id 권한 필터.

    Returns:
        [{"message": str, "count": int, "category": str, "language": str, "tool": str}, ...]
        빈도 내림차순, 최대 n 개.
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    since = _now - timedelta(days=days)

    rows = _rows_with_issues(db, lambda issues: _apply_analysis_user_filter(
        select(issues).where(Analysis.created_at >= since).where(Analysis.result.isnot(None)), user_id))

    # message 키로 카운트 + 첫 번째 발견 시점의 category/language/tool 저장
    counter: dict[str, int] = {}
    meta: dict[str, dict[str, str]] = {}
    for (issues,) in rows:
        for issue in _issue_dicts(issues):
            key = issue.get("message") or issue.get("code")
            if not key:
                continue
            counter[key] = counter.get(key, 0) + 1
            if key not in meta:
                meta[key] = {
                    "category": issue.get("category", ""),
                    "language": issue.get("language", ""),
                    "tool": issue.get("tool", ""),
                }

    sorted_items = sorted(counter.items(), key=lambda x: x[1], reverse=True)
    return [
        {
            "message": msg,
            "count": cnt,
            "category": meta[msg]["category"],
            "language": meta[msg]["language"],
            "tool": meta[msg]["tool"],
        }
        for msg, cnt in sorted_items[:n]
    ]


# ─── Phase 2: Auto-merge KPI ────────────────────────────────────────────────


def auto_merge_kpi(
    db: Session,
    days: int = 7,
    *,
    now: datetime | None = None,
    user_id: int | None = None,
) -> dict[str, Any]:
    """Auto-merge 성공률 카드 데이터. Phase 3 PR 5: user_id 권한 필터.

    운영 데이터 (MCP 검증, 2026-05-02): single-attempt success rate 16.6%, unstable_ci 79%
    → 단순 시도 기준 외 distinct PR 의 final success rate 도 함께 반환 (retry queue 영향 보정).
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    cur_since = _now - timedelta(days=days)
    prev_since = _now - timedelta(days=days * 2)

    cur_q = (
        select(MergeAttempt)
        .where(MergeAttempt.attempted_at >= cur_since)
        .where(MergeAttempt.attempted_at <= _now)
    )
    prev_q = (
        select(MergeAttempt)
        .where(MergeAttempt.attempted_at >= prev_since)
        .where(MergeAttempt.attempted_at < cur_since)
    )
    cur = list(db.scalars(_apply_merge_attempt_user_filter(cur_q, user_id)).all())
    prev = list(db.scalars(_apply_merge_attempt_user_filter(prev_q, user_id)).all())

    return {
        **_simple_success(cur, prev),
        **_retry_aware_success(cur),
    }


def _simple_success(cur: list[MergeAttempt], prev: list[MergeAttempt]) -> dict[str, Any]:
    """단순 시도 기준 success rate + delta + count breakdown."""
    # 🔴 `a.success` 가 아니다 — 켜기만 한 auto-merge 도 success=True 다.
    #    판정 정의는 `_merge_attempt_states.is_merged` 한 곳이고, operations 카드의
    #    SQL 술어와 차등 테스트로 대조된다(같은 제품의 두 머지율이 갈리지 않도록).
    cur_success = [a for a in cur if _states.is_merged(a.state, a.success)]
    cur_value = round(100.0 * len(cur_success) / len(cur), 1) if cur else None
    prev_value = (
        round(100.0 * sum(1 for a in prev if _states.is_merged(a.state, a.success)) / len(prev), 1)
        if prev else None
    )
    delta = (
        round(cur_value - prev_value, 1)
        if (cur_value is not None and prev_value is not None)
        else None
    )
    return {
        "value": cur_value,
        "total_attempts": len(cur),
        "success_count": len(cur_success),
        "failure_count": len(cur) - len(cur_success),
        "delta": delta,
    }


def _retry_aware_success(cur: list[MergeAttempt]) -> dict[str, Any]:
    """retry-aware: distinct (repo_name, pr_number) 기준 final success."""
    pr_keys = {(a.repo_name, a.pr_number) for a in cur}
    success_pr_keys = {
        (a.repo_name, a.pr_number) for a in cur if _states.is_merged(a.state, a.success)
    }
    distinct_prs = len(pr_keys)
    final_success = len(success_pr_keys)
    return {
        "distinct_prs": distinct_prs,
        "final_success_prs": final_success,
        "final_success_rate_pct": (
            round(100.0 * final_success / distinct_prs, 1) if distinct_prs else None
        ),
    }


def merge_failure_distribution(
    db: Session,
    days: int = 7,
    *,
    n: int = 5,
    now: datetime | None = None,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    """실패 사유 Top N + 비율. Phase 3 PR 5: user_id 권한 필터.

    운영 신호: unstable_ci 가 79% 점유 — Phase 3 advisor 의 우선 처리 사유 식별.

    Returns:
        [{"reason": str, "count": int, "share_pct": float}, ...]
        count 내림차순, 최대 n 개. share_pct = count / total_failure × 100.
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    since = _now - timedelta(days=days)

    base = (
        select(MergeAttempt)
        .where(MergeAttempt.attempted_at >= since)
        .where(MergeAttempt.success.is_(False))
    )
    failures = list(db.scalars(_apply_merge_attempt_user_filter(base, user_id)).all())

    if not failures:
        return []

    counter: dict[str, int] = {}
    for f in failures:
        key = f.failure_reason or "(none)"
        counter[key] = counter.get(key, 0) + 1

    total = len(failures)
    sorted_items = sorted(counter.items(), key=lambda x: x[1], reverse=True)
    return [
        {
            "reason": reason,
            "count": cnt,
            "share_pct": round(100.0 * cnt / total, 1),
        }
        for reason, cnt in sorted_items[:n]
    ]


# ─── Phase 2 PR 2: feedback CTA ────────────────────────────────────────────


def feedback_status(db: Session, *, threshold: int = 10, user_id: int | None = None) -> dict[str, Any]:
    """Dashboard CTA 카드 데이터 — feedback 누적 부족 시 사용자 행동 유도.

    운영 데이터 (MCP 검증, 2026-05-02): analysis_feedbacks row=0
    → CTA 카드로 thumbs +/- 클릭 유도. count >= threshold 시 자동 숨김.

    🔴 `user_id` 명시 시 count·recent_analysis 를 소유자 스코프로 필터한다(== user_id OR NULL,
    6 형제 집계와 동일 컨벤션). 미전달 시 owner 무관 전역 최신 1건을 뽑아 **타 테넌트 private repo
    full_name + analysis id 를 CTA 링크로 노출**했다(준비도 감사 #9 — app-layer 방어심층 갭, overview
    7 집계 중 유일하게 owner 필터 부재). RLS 2차가 prod 에서 막으나 1차 앱-필터를 형제와 일치시킨다.
    🔴 With user_id, scope count/recent to the owner (matches the 6 sibling aggregates); without it
    the recent query leaked another tenant's private repo full_name + analysis id via the CTA link.

    Returns:
        {"show_cta": bool, "count": int, "recent_analysis": {"id": int, "repo_full_name": str} | None}
    """
    count_q = select(func.count(AnalysisFeedback.id))  # pylint: disable=not-callable
    recent_q = (
        select(Analysis.id, Repository.full_name)
        .join(Repository, Analysis.repo_id == Repository.id)
        .order_by(Analysis.created_at.desc())
        .limit(1)
    )
    if user_id is not None:
        _owner = (Repository.user_id == user_id) | (Repository.user_id.is_(None))
        # count 는 AnalysisFeedback → Analysis → Repository 조인 후 owner 필터
        count_q = (
            count_q
            .join(Analysis, AnalysisFeedback.analysis_id == Analysis.id)
            .join(Repository, Analysis.repo_id == Repository.id)
            .where(_owner)
        )
        # recent 는 이미 Repository 조인이 있으므로 where 만 추가 (이중 조인 회피)
        recent_q = recent_q.where(_owner)

    count = db.scalar(count_q) or 0
    row = db.execute(recent_q).first()
    recent: dict[str, Any] | None = (
        {"id": row.id, "repo_full_name": row.full_name} if row is not None else None
    )

    return {
        "show_cta": count < threshold,
        "count": int(count),
        "recent_analysis": recent,
    }


# ─── 0031: 리포별 인사이트 카드 (대시보드 섹션용) ───────────────────────────
# ─── 0031: Per-repo insight cards (dashboard section) ────────────────────────


def _latest_per_repo(
    db: Session,
    repo_ids: list[int],
    start: datetime,
    end: datetime,
    per_repo: int,
    *,
    end_inclusive: bool = False,
) -> dict[int, list[Any]]:
    """리포마다 기간 안 최신 `per_repo` 건의 이슈 목록(최신순) — 쿼리 한 번, 순위는 리포 안에서만 매긴다.

    🔴 모든 리포를 한꺼번에 최신순으로 «리포 수 × 상한» 건 자르면 바쁜 리포가 한도를 채워
    조용한 리포의 카드가 사라지거나 값이 바뀐다. 리포 안 순위라야 인사이트 페이지
    (`src/services/repo_insight_service.py::def _fetch_analyses`)와 같은 행이다 — 시각이 겹칠 때만 다를 수 있다.
    The issue lists of each repo's newest `per_repo` analyses in the window, newest first, in one query. Ranking within
    each repo keeps a busy repo from filling a shared LIMIT and hiding or changing a quiet repo's card.
    """
    end_filter = (Analysis.created_at <= end) if end_inclusive else (Analysis.created_at < end)
    rank = func.row_number().over(  # pylint: disable=not-callable
        partition_by=Analysis.repo_id,
        order_by=(Analysis.created_at.desc(), Analysis.id.desc()),
    ).label("rank")
    ranked = (
        select(Analysis.id, rank)
        .where(Analysis.repo_id.in_(repo_ids))
        .where(Analysis.created_at >= start)
        .where(end_filter)
        .where(Analysis.result.isnot(None))
        .subquery()
    )
    by_repo: dict[int, list[Any]] = {}
    for repo_id, issues in _rows_with_issues(
        db,
        lambda column: select(Analysis.repo_id, column)
        .join(ranked, Analysis.id == ranked.c.id)
        .where(ranked.c.rank <= per_repo)
        .order_by(Analysis.created_at.desc(), Analysis.id.desc()),
    ):
        by_repo.setdefault(repo_id, []).append(issues)
    return by_repo


def _build_repo_card(repo, cur: list, cur_scores, prev_scores) -> dict[str, Any]:
    """단일 리포의 인사이트 카드 dict 생성 — 점수·등급·추세는 기간 전체 집계, 반복 이슈는 기간 안 최신 행.

    Build one repo's insight card: score, grade and trend from the whole-window aggregates
    (`window_scores`), the recurring issue count from the newest rows in the window.
    """
    from src.services.repo_insight_service import compute_score_kpi  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    avg_score, score_delta, grade = compute_score_kpi(cur_scores, prev_scores)

    # 이슈 빈도 카운트 → count >= 2 만 recurring 집계 (1회성 이슈 제외)
    # Count issue frequency → only issues appearing >= 2 times are "recurring"
    issue_counter: dict[str, int] = {}
    for issues in cur:
        for issue in _issue_dicts(issues):
            key = issue.get("message") or issue.get("code")
            if key:
                issue_counter[key] = issue_counter.get(key, 0) + 1
    recurring_count = sum(1 for cnt in issue_counter.values() if cnt >= 2)

    return {
        "repo_id": repo.id,
        "full_name": repo.full_name,
        "avg_score": avg_score,
        "grade": grade,
        "recurring_issue_count": recurring_count,
        "score_trend": _score_trend(score_delta),
        "insights_url": f"/repos/{repo.full_name}/insights",
    }


def repo_insight_cards(  # pylint: disable=too-many-locals
    db: Session,
    days: int = 30,
    *,
    user_id: int | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """사용자 소유 리포별 인사이트 카드 요약 — 대시보드 카드 섹션용 (최대 10개).

    Per-repo insight card summary for the dashboard section (max 10 repos).

    N+1 개선 (Issue #408): 리포별 개별 쿼리 대신 배치 조회 (3 쿼리 — 현재·직전 기간 점수 집계 + 현재 기간 최신 행).
    점수는 그 리포 인사이트 페이지 KPI 와 같은 기간 전체 집계라 카드 = KPI 다. 반복 이슈는 리포마다 최신
    `constants.ISSUE_AGGREGATE_MAX_ANALYSES` 건(인사이트 페이지와 같은 상한).
    N+1 fix (Issue #408): batch queries for all repos instead of per-repo individual queries.
    Scores use the same whole-window aggregate as that repo's insights KPI, so a card equals it;
    recurring issues are counted over each repo's newest `constants.ISSUE_AGGREGATE_MAX_ANALYSES` rows.

    Returns list of dicts with: repo_id, full_name, avg_score, grade,
    recurring_issue_count, score_trend, insights_url.
    """
    _now = to_naive_utc(now or datetime.now(timezone.utc))

    # 사용자 소유 리포 조회 (legacy NULL 포함)
    # Fetch user-owned repos (legacy NULL user_id included)
    repo_q = select(Repository)
    if user_id is not None:
        repo_q = repo_q.where(
            (Repository.user_id == user_id) | (Repository.user_id.is_(None))
        )
    repos = list(db.scalars(repo_q.limit(50)).all())
    if not repos:
        return []

    repo_ids = [r.id for r in repos]
    repo_map = {r.id: r for r in repos}
    since = _now - timedelta(days=days)
    prev_since = _now - timedelta(days=days * 2)
    prev_until = since

    # 리포당 이슈 집계 행 수 — 인사이트 페이지와 같은 상한(한 곳)
    # Per-repo cap on the rows the issue count reads, the same constant as the insights page
    max_per_repo = constants.ISSUE_AGGREGATE_MAX_ANALYSES

    # 점수 = 현재·직전 기간 전체 집계, 반복 이슈 = 리포마다 자기 최신 max_per_repo 건
    # Scores from whole-window aggregates (current and previous); issues from each repo's newest rows
    from src.services.repo_insight_service import (  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
        window_scores,
    )
    cur_scores = window_scores(db, repo_ids, since, _now, end_inclusive=True)
    prev_scores = window_scores(db, repo_ids, prev_since, prev_until)
    cur_by_repo = _latest_per_repo(db, repo_ids, since, _now, max_per_repo, end_inclusive=True)

    # 각 리포별 요약 집계 (DB 쿼리 없이 Python-side 처리)
    # Aggregate per-repo summary using pre-loaded analyses (no DB calls in loop)
    cards = []
    for repo_id, repo in repo_map.items():
        cur = cur_by_repo.get(repo_id, [])
        if not cur:
            continue  # 해당 기간 내 분석 없는 리포 제외 / Skip repos with no analyses in window
        cards.append(_build_repo_card(repo, cur, cur_scores.get(repo_id), prev_scores.get(repo_id)))

    # avg_score 내림차순 정렬 후 최대 10개 반환
    # Sort by avg_score descending, return max 10
    cards.sort(key=lambda c: c["avg_score"] or 0, reverse=True)
    return cards[:10]


def _score_trend(score_delta: float | None) -> str:
    """점수 delta → 추세 문자열 변환.

    Convert score delta to trend string.
    """
    if score_delta is None:
        return "flat"
    if score_delta > 1.0:
        return "up"
    if score_delta < -1.0:
        return "down"
    return "flat"


# ─── Phase 3 PR 2: Insight 모드 narrative ──────────────────────────────────


# Phase 2 신규 1 (사이클 74) — Anthropic prompt caching ≥ 1024 토큰 권장 충족.
# JSON Schema + 분류 가이드 보강으로 cache hit rate 활성화 (silent fallback 차단).
# Phase 2 #1 (Cycle 74) — pad to ≥ 1024 tokens (Anthropic caching threshold).
# Schema + classification guide enrichment activates cache_read (silent-fallback guard).
_INSIGHT_SYSTEM_PROMPT = (
    "You are SCAManager's code-quality insight analyst. "
    "SCAManager is a self-hosted GitHub PR/Push code review service that runs "
    "static analysis (pylint, flake8, bandit, semgrep across 22 languages, "
    "eslint, shellcheck, cppcheck, slither, rubocop, golangci-lint) plus "
    "Claude AI review on every commit. It scores PRs on a 100-point scale "
    "(code quality 25 + security 20 + commit message 15 + direction 25 + "
    "tests 15) and emits A (90+), B (75+), C (60+), D (45+), F (44-) grades. "
    "It also gates PRs (auto-approve / semi / auto-merge) and notifies via "
    "Telegram, Discord, Slack, GitHub PR comment, email, n8n, and webhooks.\n\n"
    "Given recent dashboard metrics for a developer, generate a concise "
    "narrative as 4 cards. Output strict JSON only "
    "(no preamble, no trailing text, no code fences, no markdown). Match the "
    "schema below exactly — extra keys, missing keys, or wrong types break "
    "the dashboard parser and force a fallback.\n\n"
    "Cards (JSON keys, in order):\n"
    "1. positive_highlights (list[str], length 3 to 5): ✨ recent strengths — "
    "high-grade PRs, secure commits, repos that improved week-over-week, "
    "test coverage wins, fast review cycle. Reference actual numbers from the "
    "user prompt (e.g. average score, A-grade count, repo-level wins).\n"
    "2. focus_areas (list[str], length 3 to 5): 🔍 attention items — "
    "recurring static-analysis issues (pylint/flake8/bandit/semgrep tags), "
    "declining trends across the window, low-score files, security findings, "
    "auto-merge failures or retry exhaustion. Cite the failing rule or repo.\n"
    "3. key_metrics (list[dict], exactly 4 items): 📊 numeric highlights — "
    'each item must be {"label": str, "value": str, "delta": str}. The label '
    "is the metric name in the response language. The value is the current "
    "window value as a string (e.g. 87.5). The delta uses + / - prefix vs "
    "the previous window (e.g. +2.3 or -5). If no prior window data, use 0.\n"
    "4. next_actions (list[str], length 2 to 4): 💬 suggested next moves — "
    "specific, actionable, prioritized for the next 1-7 days. Tie each "
    "action to a card 1 strength to amplify or a card 2 focus area to fix. "
    "Avoid generic advice ('write more tests') — name the file, repo, or "
    "rule (e.g. 'src/foo.py pylint W0611 4 occurrences').\n\n"
    "Tone: concise, encouraging but honest. Refer to actual numbers from the "
    "user prompt rather than generic advice. Each list item ≤ 80 characters. "
    "Use full sentences.\n\n"
    'Return strict JSON conforming to: {"positive_highlights": list[str], '
    '"focus_areas": list[str], "key_metrics": list[{"label": str, "value": '
    'str, "delta": str}], "next_actions": list[str]}.'
)


def _empty_narrative_cards() -> dict[str, list]:
    """4 카드 모두 빈 list — no_api_key / no_data / api_error / parse_error 공용 fallback.

    Empty 4-card structure used as the fallback for non-success status values.
    """
    return {
        "positive_highlights": [],
        "focus_areas": [],
        "key_metrics": [],
        "next_actions": [],
    }


def _build_insight_response(
    *, status: str, days: int, cards: dict[str, list] | None = None
) -> dict[str, Any]:
    """insight_narrative 응답 dict 빌더 — status + 4 카드 + generated_at + days.

    Helper that builds the insight_narrative response dict.
    """
    base = cards if cards is not None else _empty_narrative_cards()
    return {
        **base,
        "status": status,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": days,
    }


def _handle_insight_error(
    db: Session,
    *,
    user_id: int | None,
    days: int,
    language: str,
    error_type: str,
    now: datetime | None,
) -> dict[str, Any]:
    """에러 발생 시 cache에 기록(user_id 있을 때만) 후 error 응답 dict 반환.
    Records error in cache when user_id is set, then returns error response dict.
    `now=None` 이면 기록 시각은 저장소가 찍는 **지금**이다. `None` stamps the failure at record time.
    """
    if user_id is not None:
        insight_narrative_cache_repo.record_error(
            db, user_id=user_id, days=days, language=language, error_type=error_type, now=now,
        )
    return _build_insight_response(status=error_type, days=days)


def invalidate_insight_narrative(db: Session, *, user_id: int, days: int) -> None:
    """새로 고침 — (user_id, days) 대시보드 서술 캐시를 언어 무관하게 지운다(성공·실패 행 모두).
    라우트의 PRG(새로 고침)만 부른다 — 지우기만 하고 Claude 는 부르지 않는다. 재생성은 그 뒤 GET 의 캐시 miss 다.
    Refresh: drop the (user_id, days) dashboard narrative rows in every language, success and
    failure alike. Called only by the route's PRG; deletes only, never calls Claude.
    """
    insight_narrative_cache_repo.invalidate(db, user_id=user_id, days=days)


def _recorded_insight_status(recorded: str) -> str:
    """부정 캐시가 돌려준 유형 → 응답 status. 이 키에는 api_error·parse_error 만 기록되지만,
    그 밖의 값이 있어도 응답 status 계약 밖으로 새지 않게 api_error 로 접는다.
    Map a negative-cache hit to the response status; anything outside the two recorded
    statuses folds to api_error so the documented status set holds.
    """
    return recorded if recorded in ("api_error", "parse_error") else "api_error"


# 서술 출력 상한 — 상한 경고 · 기록이 이 값을 싣는다 (#1702)
# Narrative output cap; the cap warning and record carry this value.
_INSIGHT_MAX_TOKENS = constants.INSIGHT_MAX_TOKENS


def _is_card_payload(candidate: str) -> bool:
    """후보가 4 카드 본문인가 — JSON 객체이고 스키마의 required 키가 «키로» 하나 이상 있다
    (문자열 속 키 이름은 아니다). 키 목록은 손으로 적지 않고 응답 스키마에서 읽는다.
    True when the candidate parses into an object holding at least one of the response schema's
    required keys as a key; the keys come from the schema, not a hand-written list.
    """
    try:
        data = json.loads(candidate)
    except ValueError:
        return False
    return isinstance(data, dict) and any(key in data for key in _INSIGHT_RESPONSE_SCHEMA["required"])


def _extract_insight_json(text: str) -> str:
    """Claude 응답에서 JSON 페이로드 추출 — 카드 본문인 바깥 객체 우선, 그다음 코드 블록, 첫 `{` ~ 마지막 `}`.

    🔴 펜스를 먼저 고르면 카드 문자열 속 ```` ```{}``` ```` 의 `{}` 를 읽어 빈 카드 success 가 된다 (#1702).
    Extract a JSON payload — the outer object when it is a card body, then a fenced block, then
    the first `{` to the last `}`. Fence-first read the `{}` of a fence inside a card string.
    """
    cleaned = text.strip()
    first, last = cleaned.find("{"), cleaned.rfind("}")
    outer = cleaned[first:last + 1] if first != -1 and last > first else None
    if outer is not None and _is_card_payload(outer):
        return outer
    block = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL | re.IGNORECASE)
    if block:
        return block.group(1)
    return outer if outer is not None else cleaned


def _build_insight_user_prompt(
    *,
    days: int,
    kpi: dict[str, Any],
    trend: list[dict[str, Any]],
    frequent: list[dict[str, Any]],
    auto_merge: dict[str, Any],
    language: str = "en",
) -> str:
    """4 헬퍼 결과를 Claude 가 읽을 수 있는 user message 로 직렬화.

    Serializes the 4 dashboard helper outputs into a Claude-friendly user message.
    """
    payload = {
        "window_days": days,
        "kpi": kpi,
        "trend_last_n_points": trend[-min(len(trend), 14):],  # 최근 N 포인트만 (토큰 절약)
        "frequent_issues": frequent,
        "auto_merge": auto_merge,
    }
    lang_name = LANG_NAMES.get(language, "Korean")
    return (
        f"다음은 최근 {days}일간의 dashboard 데이터입니다. "
        f"위 4 카드 JSON 형식으로 narrative 를 생성해주세요. "
        f"Please respond in {lang_name}.\n\n"
        f"```json\n{json.dumps(payload, ensure_ascii=False, default=str)}\n```"
    )


async def _record_insight_cost(  # pylint: disable=too-many-arguments
        *, user_id: int | None, model: str, duration_ms: float, status: str, error_type: str, input_tokens: int,
        output_tokens: int, cache_read_tokens: int, cache_creation_tokens: int) -> None:
    """인사이트 비용 행 하나 — INSERT(WorkerSessionLocal)는 동기 DB 다, 루프 밖에서 (#1701).

    One insight cost row; the INSERT is sync DB work, so it runs off the loop.
    """
    await run_in_threadpool(
        log_claude_api_call, model=model, duration_ms=duration_ms, status=status, error_type=error_type,
        user_id=user_id, input_tokens=input_tokens, output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens, cache_creation_tokens=cache_creation_tokens,
    )


async def _call_insight_claude_api(
    client: anthropic.AsyncAnthropic, model_value: str | None, user_prompt: str,
    *, user_id: int | None = None,
) -> str | None:
    """공용 도우미로 Claude 를 부른다(저장값 해석 · effort · 거절 재시도) + caching system 인자. 실패 시 None.

    Calls Claude through the shared helper (stored-value resolution, effort, refusal retry) with the cached
    system param. Returns response text on success, None on any failure or refusal (caller maps to api_error).

    C1 Phase 3 T3.3 — user_id 는 비용 귀속용(log_claude_api_call 로 그대로 전달).
    C1 Phase 3 T3.3 — user_id is for cost attribution (forwarded to log_claude_api_call).
    🔴 **실제로 소비된 토큰은 error 경로에서도 보고한다** (backlog R65) — 응답이 있으면 `record_response` 가
    그 응답의 토큰을 적는다. 호출 자체가 실패했으면 도우미가 0 으로 적는다 — 그 경우엔 0 이 맞다.
    Tokens actually consumed are reported on the error path too: record_response reads them from the response.
    """
    record = functools.partial(_record_insight_cost, user_id=user_id)
    unfinished = Unfinished()
    outcome: CallOutcome | None = None
    try:
        # 전체 기한은 이 try 안에 둔다 — 호출부에서 감싸면 취소가 아래 except 를 건너뛴다 (#1697).
        # 기한에 걸린 시도는 `unfinished` 에 남아 아래 except 가 TimeoutError 로 적는다.
        # The deadline lives inside this try; the attempt it cuts off is written below as TimeoutError.
        async with asyncio.timeout(ANTHROPIC_PAGE_DEADLINE_SECONDS):
            outcome = await create_json_message(
                client, model_value=model_value, default_value=settings.claude_insight_model,
                max_tokens=_INSIGHT_MAX_TOKENS,
                system=build_cached_system_param(_INSIGHT_SYSTEM_PROMPT),
                # 🔴 응답 형식을 스키마로 강제 (backlog R51) — 위 프롬프트가 선언하는 4 카드와
                #    같은 계약이다. 닫히는 것은 스키마 축뿐이고, non-dict·null 배열 방어
                #    (`_parse_insight_cards`)는 절단·호출실패를 위해 그대로 둔다.
                # Schema-enforced shape; the non-dict/null guards below stay for truncation/failure.
                schema=_INSIGHT_RESPONSE_SCHEMA,
                messages=[{"role": "user", "content": user_prompt}],
                record=record, unfinished=unfinished, effort=constants.INSIGHT_EFFORT,
            )
        response = outcome.response
        duration_ms = (time.perf_counter() - outcome.started) * 1000
        if outcome.refused:
            # 거절(사슬 전체) — 본문이 없다. 새 status 없이 None(호출자가 api_error) (#1905).
            # A refusal by the whole chain has no body: None, which the caller maps to api_error.
            await record_response(record, response, model=outcome.requested, duration_ms=duration_ms,
                                  status="refused")
            return None
        _, output_tokens = extract_anthropic_usage(response)
        # 🔴 **추출을 로그보다 먼저** (backlog R63). 이전에는 `status="success"` 를 먼저
        # 기록하고 그 뒤 추출이 실패하면 except 가 `status="error"` 를 **또** 남겨,
        # 한 번의 API 호출이 비용 테이블에 **2행**을 만들었다(성공률·비용 집계 왜곡).
        # 추출이 실패하면 그것은 성공이 아니므로 success 로그 자체가 남으면 안 된다.
        # Extract before logging: the old order logged success, then error on failure — two
        # rows for one call, skewing cost and success-rate aggregates.
        # 🔴 상한 판정은 `stop_reason` 으로만 한다 — 리포 서술(#1700)과 같은 관용 (#1702).
        #   4 카드로 닫힌 본문은 success + 경고, 못 읽으면 비용 행이 `max_tokens` 다. 카드 status 는
        #   새로 만들지 않는다 — 돌려준 원문을 `_finish_insight` 가 못 읽어 기존 `parse_error` 가 된다.
        # Cap detection reads stop_reason only. A closed 4-card body is kept with a warning; an
        # unreadable one logs max_tokens and the returned text still becomes the existing parse_error.
        at_cap = getattr(response, "stop_reason", None) == "max_tokens"
        text = _insight_text_at_cap(response) if at_cap else last_text_block(response)
        if at_cap and _parse_insight_cards(text, quiet=True) is None:
            logger.warning(
                "insight_narrative truncated at max_tokens=%d (output_tokens=%d)",
                _INSIGHT_MAX_TOKENS, output_tokens,
            )
            await record_response(record, response, model=outcome.requested, duration_ms=duration_ms,
                                  status="error", error_type="max_tokens")
            return text
        if at_cap:
            logger.warning(
                "insight_narrative reached max_tokens=%d (output_tokens=%d), body closed and kept",
                _INSIGHT_MAX_TOKENS, output_tokens,
            )
        await record_response(record, response, model=outcome.requested, duration_ms=duration_ms,
                              status="success")
        return text
    except Exception as exc:  # pylint: disable=broad-exception-caught  # noqa: BLE001
        # anthropic / httpx / 네트워크 오류 모두 graceful fallback (caller 가 api_error 처리)
        # All anthropic/httpx/network errors fall through to graceful fallback (caller maps to api_error)
        # 응답을 받은 뒤의 실패는 그 응답의 행 · 기한에 걸린 시도는 unfinished 의 행 — 호출 자체의 예외는
        # 도우미가 이미 적었다. 어느 쪽이든 호출당 1행이다 (R63).
        # A failure after a response writes that response's row; a deadline writes the unfinished attempt;
        # an exception from the call itself was already written by the helper. One row per call either way.
        if outcome is not None:
            await record_response(record, outcome.response, model=outcome.requested,
                                  duration_ms=(time.perf_counter() - outcome.started) * 1000,
                                  status="error", error_type=type(exc).__name__)
        await unfinished.flush(record, error_type=type(exc).__name__)
        logger.exception("insight_narrative API call failed, returning api_error")
        return None
    finally:
        # 바깥 취소는 위 except 를 거치지 않는다 — 나가 있던 호출의 행을 여기서 적는다(다른 길에선 이미 비어 있다).
        # An outside cancel skips the except above; the call that was out is written here (empty on other paths).
        await unfinished.flush(record, error_type="CancelledError")


# 🔴 insight 4 카드 응답 스키마 (구조화 출력, backlog R51) — 위 `_INSIGHT_SYSTEM_PROMPT` 가
# 선언하는 계약과 같다. `key_metrics` 원소는 프롬프트가 명시한 {label, value, delta} 3키.
# Response schema mirroring the 4-card contract declared in _INSIGHT_SYSTEM_PROMPT.
_INSIGHT_RESPONSE_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "positive_highlights": {"type": "array", "items": {"type": "string"}},
        "focus_areas": {"type": "array", "items": {"type": "string"}},
        "key_metrics": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "value": {"type": "string"},
                    "delta": {"type": "string"},
                },
                "required": ["label", "value", "delta"],
                "additionalProperties": False,
            },
        },
        "next_actions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["positive_highlights", "focus_areas", "key_metrics", "next_actions"],
    "additionalProperties": False,
}


def _insight_text_at_cap(response: object) -> str:
    """상한에서 멈춘 응답의 text — text 블록이 없으면 `""`(못 읽는 본문 → 잘림)다 (#1702).
    상한이 아니면 이 함수를 쓰지 않는다 — `last_text_block` 의 ValueError 가 기존 api_error 경로로 간다.
    Text of a response stopped at the cap; no text block means an unreadable body (truncation).
    """
    try:
        return last_text_block(response)
    except ValueError:
        return ""


def _parse_insight_cards(text: str, *, quiet: bool = False) -> dict[str, list] | None:
    """Claude 응답 text 에서 4 카드 dict 추출. invalid JSON 시 None.
    `quiet=True` 는 상한 판정용 — 같은 기준으로 읽되 경고는 `_finish_insight` 의 판정이 남긴다.

    Parses 4-card dict from Claude response text. Returns None on invalid JSON.
    `quiet=True` is for the cap check: same criterion, the warning is left to `_finish_insight`.
    """
    try:
        data = json.loads(_extract_insight_json(text))
    except (json.JSONDecodeError, ValueError):
        if not quiet:
            logger.warning("insight_narrative parse_error: %s", text[:200])
        return None
    # 🔴 non-dict(스칼라/배열 JSON) + null 배열 방어 — sibling(repo_insight)·ai_review 와 대칭.
    #   `.get(k, [])` 는 present-null 을 coerce 안 하므로 `for s in None` TypeError → 이 함수는
    #   try 밖이라 미포착 → /dashboard?mode=insight 500. `or []` + isinstance 로 parse_error 카드 경로 유지.
    # Non-dict/null guard (mirrors sibling repo_insight + ai_review) — a scalar-JSON or null array
    #   must yield the graceful parse_error card (None), not a 500.
    if not isinstance(data, dict):
        if not quiet:
            logger.warning("insight_narrative non-dict payload: %s", str(data)[:200])
        return None
    return {
        "positive_highlights": [str(s) for s in _card_list(data, "positive_highlights")],
        "focus_areas": [str(s) for s in _card_list(data, "focus_areas")],
        "key_metrics": [m for m in _card_list(data, "key_metrics") if isinstance(m, dict)],
        "next_actions": [str(s) for s in _card_list(data, "next_actions")],
    }


def _card_list(data: dict, key: str) -> list:
    """카드 값 — 목록일 때만 그대로, 아니면(없음·null·`true`·숫자·문자열·객체) 빈 목록이다.
    `or []` 만으로는 `true`·숫자가 TypeError(미포착 500)이고 문자열·객체는 글자·키가 카드가 됐다.
    A card value only when it is a list; anything else is an empty list. `or []` alone raised
    TypeError for true/numbers and turned a string or object into one card per character/key.
    """
    value = data.get(key)
    return value if isinstance(value, list) else []


async def insight_narrative(  # pylint: disable=too-many-locals,too-many-return-statements
    db: Session,
    days: int = 7,
    *,
    now: datetime | None = None,
    api_key: str | None = None,
    user_id: int | None = None,
    language: str = "en",
    call_claude: bool = True,
) -> dict[str, Any]:
    """Claude AI 기반 4 카드 인사이트 narrative — Phase 3 PR 2 + PR 5 (user_id 격리).

    Generates a 4-card narrative (positive / focus / metrics / next) using Claude AI.
    Reuses the PR 1 `build_cached_system_param` helper for 5-minute system prompt caching.
    Phase 3 PR 5: `user_id` 명시 시 4 dashboard 헬퍼에 전파해 사용자별 격리 컨텍스트 사용.

    Args:
        db: SQLAlchemy 세션. SQLAlchemy session.
        days: 윈도우 일수 (default 7). Window size in days.
        now: 의존성 주입용 — None 시 현재 시각. Injection point — defaults to now.
        api_key: None 시 settings.anthropic_api_key 사용. Defaults to settings on None.
        user_id: PR 5 — 사용자별 데이터 격리. None 시 모든 리포 (admin/legacy 호환).
        language: 응답 언어 코드 ("ko"/"en"/"ja"). Response language code.
        call_claude: False 면 유료 호출 바로 앞에서 멈추고 `status="pending"` 을 돌려준다 — 대시보드 페이지는
            자리만 그리고 조각 요청(`GET /dashboard/insight`)이 부른다(회고 원장 #1706 안 C). 캐시 · 부정 캐시 ·
            하루 한도 · 데이터 0건은 그대로 여기서 끝난다.
            False stops right before the paid call with status "pending"; the page draws a placeholder
            and the fragment request makes the call. Cache, negative cache, daily cap and no-data still end here.

    Returns:
        {
            "positive_highlights": list[str],   # ✨ 잘한 것 (3~5건)
            "focus_areas": list[str],           # 🔍 신경 쓸 것 (3~5건)
            "key_metrics": list[dict],          # 📊 숫자 [{"label", "value", "delta"}] × 4
            "next_actions": list[str],          # 💬 다음 (2~4건)
            "status": "success" | "no_api_key" | "no_data" | "api_error" | "parse_error" | "disabled"
                      | "daily_limit" | "pending",
            "generated_at": "YYYY-MM-DDTHH:MM:SSZ",
            "days": int,
        }
    """
    # 비용 제어 — INSIGHT_DISABLED=1 시 대시보드 내러티브 전면 차단(API 호출 0).
    # Cost control — INSIGHT_DISABLED=1 disables the dashboard narrative entirely.
    if is_disabled("INSIGHT"):
        return _build_insight_response(status="disabled", days=days)
    # 생성 기간은 화면 값으로만 — 화면의 기간 링크와 같은 키를 쓴다(회고 원장 L17 P2-7).
    # Generation windows are on-screen values only, the same keys the period links use.
    days = insight_cost_guard.snap_days(days, constants.INSIGHT_DAYS_DASHBOARD)

    # API key fallback — 명시 인자 우선, 없으면 settings
    # API key fallback — explicit arg wins, otherwise settings
    effective_key = api_key if api_key is not None else settings.anthropic_api_key
    if not effective_key:
        return _build_insight_response(status="no_api_key", days=days)

    # 같은 인사이트를 겹쳐 만들지 않는다 — 기다린 요청은 앞 요청이 남긴 캐시(실패면 부정 캐시)로 끝난다.
    # Never generate the same insight twice at once; a waiting request ends on what the first one cached.
    turn = ("dashboard", user_id, days, language) if call_claude and user_id is not None else None
    async with insight_cost_guard.generation_turn(db, turn):
        return await _generate_insight(
            db, days, now=now, api_key=effective_key, user_id=user_id, language=language, call_claude=call_claude,
        )


async def _generate_insight(  # pylint: disable=too-many-arguments
    db: Session, days: int, *, now: datetime | None, api_key: str, user_id: int | None, language: str,
    call_claude: bool,
) -> dict[str, Any]:
    """`insight_narrative` 의 본체 — 캐시 · 한도를 보고, 필요하면 Claude 를 부른다(차례를 얻은 뒤).

    The body of `insight_narrative`: caches and caps first, then the Claude call, once it has its turn.
    """
    # 🔴 aware 유지 (회고 P1-B) — 이 _now 는 insight_narrative_cache_repo(aware 규약)에 전달된다
    #   (get_fresh/upsert/record_error via _handle_insight_error). 하위 dashboard_kpi/trend 등은
    #   내부에서 to_naive_utc 로 재정규화하므로 aware 전달 무해. (repo_insight_narrative 와 동일 판단.)
    # Keep aware — this _now feeds the aware-convention cache repo; downstream KPI fns re-normalize.
    _now = now or datetime.now(timezone.utc)

    # 🔴 Claude await 앞뒤의 동기 DB 는 워커 스레드에서 — 루프에서 돌면 운영 왕복(DB 이전 전 ≈0.21 s · 뒤 ≈2 ms)마다
    #   프로세스의 모든 요청(웹훅 202 포함)이 선다 (#1701). 세션은 한 번에 한 스레드만 쓴다(순차 인계):
    #   anyio 취소는 스레드가 끝날 때까지 기다린다. Claude await 만 루프에 남는다.
    # Sync DB work around the Claude await runs in a worker thread; on the loop every production round
    #   trip stalled the whole process. The session is handed over sequentially, one thread at a time.
    prepared = await run_in_threadpool(
        _prepare_insight_prompt, db, days=days, now=_now, user_id=user_id, language=language,
    )
    if isinstance(prepared, dict):
        return prepared
    if not call_claude:
        # 유료 호출 바로 앞 — 페이지 요청은 Claude 를 기다리지 않는다(캐시 미스 응답 10 s 실측 · 원장 #1706 안 C).
        # Right before the paid call: the page request does not wait for Claude.
        return _build_insight_response(status="pending", days=days)

    # timeout/max_retries 는 명시한다. SDK 는 재시도 대기를 묶지 않아 페이지 상한을 건다 (#1690)
    # Explicit timeout/max_retries; the SDK does not bound retry waits, so apply the page cap
    client = new_async_anthropic(
        api_key=api_key, timeout=60.0, max_retries=2,
        caller="dashboard_insight", retry_after_cap=ANTHROPIC_RETRY_AFTER_CAP_PAGE_SECONDS,
    )
    try:
        # Phase 2 d-🅓 (사이클 74) — Insight 영역 한정 Haiku (67% 비용 절감, AI 리뷰 Sonnet 보존)
        # Phase 2 d-🅓 (Cycle 74) — Insight-only Haiku (67% cheaper, AI review keeps Sonnet)
        text = await _call_insight_claude_api(client, settings.claude_insight_model, prepared, user_id=user_id)
    finally:
        # 취소(CancelledError)에도 AsyncAnthropic httpx 커넥션 풀을 닫는다 — FD 누수 차단 (WBS P1 · #1697).
        # Close the AsyncAnthropic pool even when the await is cancelled.
        await aclose_anthropic_client(client)
    return await run_in_threadpool(
        _finish_insight, db, text, days=days, user_id=user_id, language=language,
        now=now, cache_now=_now,
    )


def _prepare_insight_prompt(
    db: Session, *, days: int, now: datetime, user_id: int | None, language: str,
) -> dict[str, Any] | str:
    """Claude 호출 앞의 동기 단계 — 끝낼 응답(dict)이나 보낼 프롬프트(str)를 돌려준다(워커 스레드에서).

    캐시·부정 캐시·데이터 0건이면 응답 dict 로 끝낸다. 프롬프트를 돌려줄 때는 세션의
    트랜잭션을 끝내 풀 연결을 돌려준 뒤다 (#1697).
    Sync phase before the Claude call (worker thread): a final response dict on cache / negative
    cache / no data, otherwise the prompt string, after releasing the pooled connection.
    """
    # Phase 2-B 🅑 (사이클 74 PR-B) — DB 캐싱 1h TTL (UX 영향 최소 + 60% 비용 절감)
    # 새로 고침은 라우트의 PRG 가 행을 지운 뒤 다시 부른다 — 여기에 «캐시를 건너뛰는» 길은 두지 않는다(유료 호출).
    # `user_id` 명시 시만 캐싱 (admin/legacy 영역 = 캐싱 X)
    # Phase 2-B 🅑 (Cycle 74 PR-B) — DB cache 1h TTL (min UX impact + 60% cost cut).
    # Refresh is the route's PRG deleting the rows first; no cache-skipping path here (a paid call).
    # Caching only when `user_id` set (admin/legacy paths bypass cache).
    if user_id is not None:
        cached = insight_narrative_cache_repo.get_fresh(
            db, user_id=user_id, days=days, language=language, now=now,
        )
        if cached is not None:
            return cached
        # 부정 캐시 — 창 안의 최근 실패면 KPI 집계·Claude 호출 전에 같은 실패 카드를 돌려준다.
        #   부르지 않았으니 실패를 다시 기록하지도 비용 행을 남기지도 않는다. 새로 고침(PRG)은 행을 지워 넘는다.
        # Negative cache: a recent failure returns the same card before any KPI work or Claude call.
        #   No call was made, so nothing is recorded or logged; Refresh (PRG) gets past it by deleting the row.
        recorded = insight_narrative_cache_repo.recent_error(
            db, user_id=user_id, days=days, language=language, now=now,
        )
        if recorded is not None:
            return _build_insight_response(status=_recorded_insight_status(recorded), days=days)
        # 하루 한도 — 이 사용자의 오늘 호출이 한도면 부르지 않고 마지막 결과(없으면 한도 상태)로 끝낸다
        #   (회고 원장 L17 P2-7). 캐시 · 부정 캐시 뒤 — 부를 일이 없으면 세지도 않는다.
        # Daily cap: at the cap, end with the latest result (or the limit status) instead of a new call.
        if insight_cost_guard.daily_limit_reached(db, user_id=user_id, now=now):
            latest = insight_narrative_cache_repo.get_latest(db, user_id=user_id, days=days, language=language)
            return insight_cost_guard.limited(latest, _build_insight_response(status="daily_limit", days=days))

    # 4 dashboard 헬퍼 호출로 컨텍스트 수집 + Phase 3 PR 5 user_id 격리
    # Collect context by invoking the 4 dashboard helpers + PR 5 user_id isolation
    kpi = dashboard_kpi(db, days, now=now, user_id=user_id)
    trend = dashboard_trend(db, days, now=now, user_id=user_id)
    frequent = frequent_issues_v2(db, days, now=now, user_id=user_id)
    auto_merge = auto_merge_kpi(db, days, now=now, user_id=user_id)

    # 데이터 0건이면 Claude API 호출 비용 발생 안 시킴 (cost-saver early return)
    # Skip Claude API call when there's no data (cost-saver early return)
    if int(kpi.get("analysis_count", {}).get("value", 0) or 0) == 0:
        return _handle_insight_error(
            db, user_id=user_id, days=days, language=language, error_type="no_data", now=now,
        )

    user_prompt = _build_insight_user_prompt(
        days=days, kpi=kpi, trend=trend, frequent=frequent, auto_merge=auto_merge,
        language=language,
    )

    # 🔴 Claude 를 기다리는 동안 풀 연결·열린 트랜잭션을 쥐지 않는다 — 이후 캐시 쓰기는 새 트랜잭션 (#1697).
    # Release the pooled connection before the Claude await; later cache writes open a new transaction.
    release_session_before_claude(db)
    return user_prompt


def _finish_insight(
    db: Session, text: str | None, *, days: int, user_id: int | None, language: str,
    now: datetime | None, cache_now: datetime,
) -> dict[str, Any]:
    """Claude 호출 뒤의 동기 단계 — 파싱 후 성공은 캐시, 실패는 기록(워커 스레드에서).

    Sync phase after the Claude call (worker thread): parse, cache a success or record a failure.
    """
    # 호출 뒤 실패는 주입된 `now`(운영에선 None → 기록 시점)로 찍는다 — 요청 시작(`cache_now`)으로 찍으면
    #   45 s 기한 실패 뒤 부정 캐시 창이 그만큼 줄어든다.
    # Post-call failures are stamped with the injected `now` (None in production → record time);
    #   stamping the request start would shrink the negative window by the 45 s the call took.
    if text is None:
        return _handle_insight_error(
            db, user_id=user_id, days=days, language=language, error_type="api_error", now=now,
        )

    cards = _parse_insight_cards(text)
    if cards is None:
        return _handle_insight_error(
            db, user_id=user_id, days=days, language=language, error_type="parse_error", now=now,
        )

    response = _build_insight_response(status="success", days=days, cards=cards)
    # Phase 2-B 🅑 — 성공 응답만 캐시 upsert (error/parse_error 는 재시도 필요)
    # Phase 2-B 🅑 — cache only success (error/parse_error need retry).
    if user_id is not None:
        insight_narrative_cache_repo.upsert(
            db, user_id=user_id, days=days, language=language, response=response, now=cache_now,
        )
    return response


# ── Cycle 73 F2 — Security Mode (Code Scanning + Secret Scanning audit) ──
# Cycle 73 F2 — Security mode: Code Scanning + Secret Scanning audit overview.
def dashboard_security(
    db: Session, *, user_id: int | None = None,
) -> dict[str, Any]:
    """`/dashboard?mode=security` 카드 데이터 — F2 Phase 1 MVP (read-only).

    `/dashboard?mode=security` card data — F2 Phase 1 MVP (read-only).
    3 카드: GitHub 에서 닫힘(+ 누적) / 열린 alert / 최근 열린 alert (Top 5). AI 분류 · 사용자 결정은 쓰는 곳이 없어
    보여 주지 않는다(회고 원장 L05 P2-87). Cards: closed on GitHub (+ cumulative), open alerts, the 5 most recent open alerts.
    """
    # 신규 import 는 함수 안에 배치 — 정책 16 default (모듈 import 영향 0)
    # Inline import — keeps top-level import surface minimal (policy 16 default).
    from src.repositories import security_alert_log_repo  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    # 🔴 사용자별 격리 (1차 앱 필터 — U0 cross-tenant 노출 차단): pending list·audit 카운트 모두
    # user_id(repo 소유권)로 필터. user_id None(admin/legacy) 시 전체. 라우트는 require_login +
    # current_user.id 전달 — 이전엔 미전달돼 모든 로그인 사용자가 타 테넌트 알림 노출했다.
    # Per-user isolation (app-level 1st layer — blocks U0 cross-tenant exposure): both the pending list
    # and audit counts are filtered by user_id (repo ownership). None → admin/legacy = all.
    pending = security_alert_log_repo.list_pending(db, user_id=user_id, limit=5)
    counts = security_alert_log_repo.count_alerts(db, user_id=user_id)

    return {
        "total_alerts": counts.get("total", 0),
        "pending_count": counts.get("pending", 0),
        "closed_count": counts.get("closed", 0),
        "recent_pending": [
            {
                "id": row.id,
                "alert_type": row.alert_type,
                "alert_number": row.alert_number,
                "severity": row.severity or "unknown",
                "rule_id": row.rule_id or "-",
            }
            for row in pending
        ],
        "kill_switch_active": _is_security_kill_switch_active(),
    }


def _is_security_kill_switch_active() -> bool:
    """kill-switch 환경변수 검사 — UI 표시용 (Cycle 78 helper 위임).

    Check kill-switch env — for UI display (Cycle 78 helper delegation).
    """
    return is_disabled("SECURITY_AUTO_PROCESS")


# ── Cycle 79 PR 3b — Usage Mode (본인 사용량 — SaaS Phase 1 MVP read-only) ──
# Cycle 79 PR 3b — Usage mode: own usage (SaaS Phase 1 MVP read-only).
def dashboard_usage(
    db: Session, *, user_id: int, days: int = 30,
) -> dict[str, Any]:
    """`/dashboard?mode=usage` 카드 데이터 — 본인 사용량 (SaaS Phase 1 read-only).

    `/dashboard?mode=usage` card data — own usage (SaaS Phase 1 read-only).
    4 카드: 📁 본인 리포 / 📊 누적 분석 / 🕒 최근 N일 분석 / ⭐ 평균 점수 (최근 N일).

    user_id 직접 격리 (admin allow-list 외 — 본인 데이터만).
    user_id direct isolation (no admin allow-list — own data only).
    """
    now = to_naive_utc(datetime.now(timezone.utc))
    since = now - timedelta(days=days)

    # 본인 리포 카운트 (Repository.user_id == user_id 직접)
    # Own repo count (Repository.user_id == user_id direct)
    repo_count = db.scalar(
        select(func.count(Repository.id))  # pylint: disable=not-callable
        .where(Repository.user_id == user_id)
    ) or 0

    # 본인 누적 분석 + 최근 N일 분석 + 평균 점수 (Repository.user_id 간접)
    # Own total analyses + recent N-day analyses + avg score (Repository.user_id indirect)
    total_analyses_q = (
        select(func.count(Analysis.id))  # pylint: disable=not-callable
        .join(Repository, Analysis.repo_id == Repository.id)
        .where(Repository.user_id == user_id)
    )
    total_analyses = db.scalar(total_analyses_q) or 0

    recent_analyses_q = (
        select(func.count(Analysis.id))  # pylint: disable=not-callable
        .join(Repository, Analysis.repo_id == Repository.id)
        .where(Repository.user_id == user_id)
        .where(Analysis.created_at >= since)
    )
    recent_analyses = db.scalar(recent_analyses_q) or 0

    # R46: 신뢰 불가 점수 제외 — 저장할 때 판정해 둔 열로 거른다. / R46: excluded by the write-time column.
    reliable = [float(score) for score in db.scalars(
        select(Analysis.score)
        .join(Repository, Analysis.repo_id == Repository.id)
        .where(Repository.user_id == user_id)
        .where(Analysis.created_at >= since)
        .where(Analysis.score.isnot(None))
        .where(Analysis.score_unreliable.isnot(True))
    )]
    avg_score_value = round(sum(reliable) / len(reliable), 1) if reliable else None

    last_analysis_q = (
        select(func.max(Analysis.created_at))
        .join(Repository, Analysis.repo_id == Repository.id)
        .where(Repository.user_id == user_id)
    )
    last_analysis_at = db.scalar(last_analysis_q)

    return {
        "repo_count": int(repo_count),
        "total_analyses": int(total_analyses),
        "recent_analyses": int(recent_analyses),
        "avg_score": avg_score_value,
        "last_analysis_at": last_analysis_at,
        "days": days,
    }
