"""claude_api_cost_repo — ClaudeApiCall 영속화 + 사용자 비용 집계 단일 출처.
claude_api_cost_repo — persist ClaudeApiCall + user cost aggregation (single source)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from src.models.claude_api_call import ClaudeApiCall
from src.models.repository import Repository
from src.shared.model_catalog import alias_of
from src.shared.time_utils import to_naive_utc

# 모델 패밀리 매핑 — claude_metrics 와 동일 규칙(sonnet/haiku/opus/other)
# Model-family mapping — same rule as claude_metrics.
_FAMILIES = ("opus", "sonnet", "haiku", "fable")


def count_user_calls_since(db: Session, *, user_id: int, since: datetime) -> int:
    """`since`(naive UTC) 이후 이 사용자에게 귀속된 호출 수 — 인사이트 경로만 `user_id` 를 단다(리뷰는 `repo_id`).

    Calls attributed to this user since `since` (naive UTC); only insight calls carry `user_id`.
    """
    return int(db.scalar(
        select(func.count()).select_from(ClaudeApiCall)
        .where(ClaudeApiCall.user_id == user_id, ClaudeApiCall.created_at >= since)
    ) or 0)


def _family(model: str) -> str:
    m = (model or "").lower()
    for fam in _FAMILIES:
        if fam in m:
            return fam
    return "other"


def record(  # pylint: disable=too-many-arguments,too-many-locals
    db: Session, *, model: str, status: str,
    input_tokens: int, output_tokens: int, cache_read_tokens: int, cache_creation_tokens: int,
    cost_usd: float, duration_ms: float,
    repo_id: int | None = None, user_id: int | None = None, error_type: str = "",
    now: datetime | None = None,
) -> None:
    """비용 메트릭 1행 INSERT (항상 신규). 호출자(log_claude_api_call)가 fail-safe 로 감쌈.
    Insert one cost-metric row. Caller (log_claude_api_call) wraps this fail-safe."""
    row = ClaudeApiCall(
        created_at=now or datetime.now(timezone.utc),
        model=model, status=status,
        input_tokens=int(input_tokens or 0), output_tokens=int(output_tokens or 0),
        cache_read_tokens=int(cache_read_tokens or 0), cache_creation_tokens=int(cache_creation_tokens or 0),
        cost_usd=float(cost_usd or 0.0), duration_ms=float(duration_ms or 0.0),
        repo_id=repo_id, user_id=user_id, error_type=error_type or None,
    )
    db.add(row)
    db.commit()


def recent_success_models(db: Session, *, since: datetime) -> list[tuple[str, datetime]]:
    """`since` 이후 성공한 판과 판마다 마지막 성공 시각(naive UTC) — 최근순.

    재시작 직후 모델 카탈로그가 «검증된 판» 을 되살리는 근거다 — 시험 호출의 성공도 같은 행으로 남는다.
    Models that succeeded since `since` with each one's last success (naive UTC), newest first; the model
    catalog rebuilds its verified models from this after a restart (probe successes are rows too).
    """
    last_success = func.max(ClaudeApiCall.created_at)  # pylint: disable=not-callable,assignment-from-no-return
    rows = db.execute(
        select(ClaudeApiCall.model, last_success)
        .where(ClaudeApiCall.status == "success", ClaudeApiCall.created_at >= to_naive_utc(since))
        .group_by(ClaudeApiCall.model)
        .order_by(last_success.desc())
    ).all()
    return [(str(model), at) for model, at in rows]


def failed_models(db: Session, *, since: datetime, error_types: frozenset[str]) -> set[str]:
    """`since` 이후 마지막 행의 error_type 이 `error_types` 에 드는 판 — 뒤에 성공했으면 빠진다.

    Models whose latest row since `since` has an error_type in `error_types`; a later success clears it.
    """
    last_ids = (
        select(func.max(ClaudeApiCall.id))  # pylint: disable=not-callable
        .where(ClaudeApiCall.created_at >= to_naive_utc(since))
        .group_by(ClaudeApiCall.model)
    )
    return set(db.scalars(
        select(ClaudeApiCall.model)
        .where(ClaudeApiCall.id.in_(last_ids), ClaudeApiCall.error_type.in_(sorted(error_types)))
    ).all())


# 실제 호출 — 시험 호출에는 리포도 사용자도 없다 / real calls; probes carry neither a repo nor a user
_REAL_CALL = or_(ClaudeApiCall.repo_id.is_not(None), ClaudeApiCall.user_id.is_not(None))
# 거절한 호출과 이어서 답한 호출의 행이 이 안에 적히면 한 요청으로 본다(행에 요청 번호가 없다).
# 한 리뷰의 시간 초과 재시도와 형식 재시도가 겹치면 6분을 넘는다(ai_review 의 90초 × 2 × 2) — 넉넉히 둔다.
# A refusal and the answer that follows count as one request when written within this gap (rows carry no request id).
# One review can take over six minutes when timeout and schema retries stack up (90 s x 2 x 2), hence the margin.
_ANSWER_GAP = timedelta(minutes=15)
# 창보다 앞선 거절을 읽는 폭 — 한 요청의 사슬보다 넉넉히 길다 / how far before the window a chain may have started
_CHAIN_LOOKBACK = timedelta(hours=1)


def first_used_models(db: Session, *, since: datetime, until: datetime) -> list[str]:
    """실제 호출에 돈을 처음 쓴 때가 [since, until) 인 판(가나다순) / models whose first billed real call is in the window."""
    first = func.min(ClaudeApiCall.created_at)  # pylint: disable=not-callable,assignment-from-no-return
    first_at: dict[str, datetime] = {}
    for model, at in db.execute(
        select(ClaudeApiCall.model, first).where(_REAL_CALL, ClaudeApiCall.cost_usd > 0).group_by(ClaudeApiCall.model)
    ).all():
        name = alias_of(model)
        first_at[name] = min(at, first_at.get(name, at))
    return sorted(name for name, at in first_at.items() if to_naive_utc(since) <= at < to_naive_utc(until))


def real_call_errors(db: Session, *, since: datetime, until: datetime, error_type: str) -> dict[str, int]:
    """[since, until) 의 실제 호출 가운데 `error_type` 행 수 — 판마다 / real calls with this error_type, per model."""
    count = func.count()  # pylint: disable=not-callable
    totals: dict[str, int] = {}
    for model, n in db.execute(
        select(ClaudeApiCall.model, count)
        .where(_REAL_CALL, ClaudeApiCall.error_type == error_type,
               ClaudeApiCall.created_at >= to_naive_utc(since), ClaudeApiCall.created_at < to_naive_utc(until))
        .group_by(ClaudeApiCall.model).order_by(ClaudeApiCall.model)
    ).all():
        totals[alias_of(model)] = totals.get(alias_of(model), 0) + int(n)
    return totals


def refusals_answered_by_another(db: Session, *, since: datetime, until: datetime) -> dict[tuple[str, str], int]:
    """거절 뒤 다른 판이 [since, until) 에 답한 요청 수 — (처음 거절한 판, 답한 판)마다. 답한 때로 세어 하루에만 든다.

    같은 리포 · 사용자의 바로 다음 행으로 짝짓는다. 한 리포의 두 리뷰가 겹치면 덜 세거나 더 셀 수 있다. 실패 행은 사슬을 끊지
    않는다 — 형식이 어긋난 답 · 거부된 판의 재시도도 실패 행을 남기고 같은 요청이 이어진다(error rows never end a chain).
    Requests answered in the window by another model after a refusal, per (first refused, answered); the answer's time
    decides the day. Paired by consecutive rows of one repo and user, so overlapping reviews may be miscounted.
    """
    start = to_naive_utc(since)
    rows = db.execute(
        select(ClaudeApiCall.repo_id, ClaudeApiCall.user_id, ClaudeApiCall.model, ClaudeApiCall.status,
               ClaudeApiCall.created_at)
        .where(_REAL_CALL, ClaudeApiCall.status.in_(("refused", "success")),
               ClaudeApiCall.created_at >= start - _CHAIN_LOOKBACK, ClaudeApiCall.created_at < to_naive_utc(until))
        .order_by(ClaudeApiCall.id)
    ).all()
    waiting: dict[tuple, tuple[str, datetime]] = {}  # 사슬의 첫 거절 (판, 마지막 거절 시각) / the chain's first refusal
    pairs: dict[tuple[str, str], int] = {}
    for repo_id, user_id, raw_model, status, at in rows:
        model = alias_of(raw_model)
        held = waiting.pop((repo_id, user_id), None)
        if held is not None and at - held[1] > _ANSWER_GAP:
            held = None
        if status == "refused":
            waiting[(repo_id, user_id)] = (held[0] if held else model, at)
        elif held is not None and held[0] != model and at >= start:
            pairs[(held[0], model)] = pairs.get((held[0], model), 0) + 1
    return pairs


def window_totals(db: Session, *, since: datetime, until: datetime) -> dict:
    """[since, until](naive UTC · 두 끝 포함)에 기록된 모든 호출의 호출 수 · 비용 · 토큰 합 — 테넌트를 거르지 않는다.

    관리자 «운영» 화면 전용이라 워커(BYPASSRLS) 세션으로 부른다. 비용은 기록 경로가 호출마다 매긴 값을 더할 뿐이다.
    Totals of every call recorded in [since, until] (naive UTC, both ends inclusive) — no tenant
    filter; the admin operations page calls it with the BYPASSRLS worker session.
    """
    count, cost, input_tokens, output_tokens = db.execute(
        select(
            func.count(),  # pylint: disable=not-callable
            func.coalesce(func.sum(ClaudeApiCall.cost_usd), 0.0),
            func.coalesce(func.sum(ClaudeApiCall.input_tokens), 0),
            func.coalesce(func.sum(ClaudeApiCall.output_tokens), 0),
        )
        .where(ClaudeApiCall.created_at >= since)
        .where(ClaudeApiCall.created_at <= until)
    ).one()
    return {"call_count": int(count), "cost_usd": float(cost),
            "input_tokens": int(input_tokens), "output_tokens": int(output_tokens)}


def repo_review_totals(db: Session, *, repo_id: int, since: datetime) -> dict:
    """`since`(naive UTC · 포함) 이후 이 리포의 AI 리뷰 호출의 비용 · 토큰(입력 + 출력) 합.

    호출마다 한 행이라 같은 커밋을 다시 분석해 분석 행을 교체해도 앞 리뷰의 비용이 남는다.
    🔴 `user_id` 가 있는 행은 뺀다 — 인사이트 서술도 `repo_id` 를 달지만 리뷰가 아니다.
    Cost and input+output tokens of this repo's AI review calls since `since` (naive UTC, inclusive). One row per
    call, so replacing an analysis row keeps the earlier review's cost. Rows with `user_id` are insight narratives,
    not reviews.
    """
    cost, tokens = db.execute(
        select(
            func.coalesce(func.sum(ClaudeApiCall.cost_usd), 0.0),
            func.coalesce(func.sum(ClaudeApiCall.input_tokens + ClaudeApiCall.output_tokens), 0),
        )
        .where(ClaudeApiCall.repo_id == repo_id)
        .where(ClaudeApiCall.user_id.is_(None))
        .where(ClaudeApiCall.created_at >= since)
    ).one()
    return {"cost_usd": float(cost), "tokens": int(tokens)}


def repo_review_models(db: Session, *, repo_id: int, since: datetime) -> list[str]:
    """`repo_review_totals` 의 금액을 만든 모델 이름(가나다순) — 토큰을 쓰지 않은 호출(실패)은 뺀다.

    The models behind `repo_review_totals`' cost, sorted; calls that used no tokens (failures) are left out.
    """
    return sorted(db.scalars(
        select(ClaudeApiCall.model).distinct()
        .where(ClaudeApiCall.repo_id == repo_id)
        .where(ClaudeApiCall.user_id.is_(None))
        .where(ClaudeApiCall.created_at >= since)
        .where(ClaudeApiCall.cost_usd > 0)
    ).all())


def _owned_repo_ids_subquery(user_id: int):
    """사용자 소유 repo id 서브쿼리 — 레거시 repo(user_id IS NULL) 포함, dashboard owner 필터와 동일 컨벤션
    (`dashboard_service._apply_analysis_user_filter`/`_apply_merge_attempt_user_filter`, db.md: 레거시
    repo 전역 노출). 레거시 repo 는 분석/머지 KPI 에는 이미 노출되므로 비용 KPI 에서만 누락되면
    동일 대시보드 내 owner 시맨틱이 불일치한다.
    Subquery of the user's owned repo ids — includes legacy repos (user_id IS NULL), matching the
    dashboard owner-filter convention (`_apply_analysis_user_filter`/`_apply_merge_attempt_user_filter`,
    db.md: legacy repos are globally visible). Legacy repos already show up in the analysis/merge
    KPIs, so omitting them here alone would make owner semantics inconsistent on the same dashboard."""
    return select(Repository.id).where(
        (Repository.user_id == user_id) | (Repository.user_id.is_(None))
    )


def _window_cost_rows(  # pylint: disable=too-many-arguments
    db: Session, owner, since: datetime, until: datetime, *, until_inclusive: bool,
):
    """윈도우 [since, until) 또는 [since, until] 내 owner 필터링된 (model, cost_usd) 로우 조회.
    Query (model, cost_usd) rows filtered by owner within [since, until) or [since, until].

    하한은 항상 포함 — dashboard_kpi(dashboard_service.py) 와 동일 컨벤션.
    current 윈도우는 상한 포함(until_inclusive=True, "지금" 정확 일치 레코드 포함),
    previous 윈도우는 상한 배타(until_inclusive=False, cur_since 경계 이중 집계 방지).
    Lower bound is always inclusive — same convention as dashboard_kpi (dashboard_service.py).
    The current window's upper bound is inclusive (until_inclusive=True, includes a row whose
    created_at exactly equals "now"); the previous window's upper bound is exclusive
    (until_inclusive=False, avoids double-count at the cur_since seam)."""
    query = (
        select(ClaudeApiCall.model, ClaudeApiCall.cost_usd)
        .where(owner)
        .where(ClaudeApiCall.created_at >= since)
    )
    if until_inclusive:
        query = query.where(ClaudeApiCall.created_at <= until)
    else:
        query = query.where(ClaudeApiCall.created_at < until)
    return db.execute(query).all()


def user_cost_summary(db: Session, *, user_id: int, days: int = 30, now: datetime | None = None) -> dict:
    """사용자 귀속 비용 집계 — user_id 직접 OR repo_id 소유 간접. 모델별·delta 포함.
    Aggregate cost attributed to a user (direct user_id OR owned repo_id). By-model + delta."""
    # 🔴 naive UTC 정규화 (종합감사 P2) — ClaudeApiCall.created_at 은 naive DateTime 컬럼이라 aware
    #   경계와 비교하면 PG(TIMESTAMP WITHOUT TIME ZONE)에서 세션 타임존 의존 → 비용/KPI 윈도우 경계 흔들림.
    # Normalize to naive UTC — comparing aware bounds against the naive column is PG session-tz dependent.
    _now = to_naive_utc(now or datetime.now(timezone.utc))
    cur_since = _now - timedelta(days=days)
    prev_since = _now - timedelta(days=days * 2)
    owner = or_(
        ClaudeApiCall.user_id == user_id,
        ClaudeApiCall.repo_id.in_(_owned_repo_ids_subquery(user_id)),
    )
    cur = _window_cost_rows(db, owner, cur_since, _now, until_inclusive=True)
    prev = _window_cost_rows(db, owner, prev_since, cur_since, until_inclusive=False)
    by_model = {"sonnet": 0.0, "haiku": 0.0, "opus": 0.0, "fable": 0.0, "other": 0.0}
    for model, cost in cur:
        by_model[_family(model)] += float(cost or 0.0)
    total = round(sum(by_model.values()), 6)
    return {
        "total_usd": total,
        "call_count": len(cur),
        "by_model": {k: round(v, 6) for k, v in by_model.items()},
        "delta_usd": round(total - sum(float(c or 0.0) for _, c in prev), 6) if prev else None,
    }
