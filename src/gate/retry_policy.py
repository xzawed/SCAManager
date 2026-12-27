"""Auto-merge 재시도 정책 순수 함수 모음 — Phase 12 T2.
Pure functions for auto-merge retry policy — Phase 12 T2.

DB / HTTP 의존 없음 — 단위 테스트 고속 실행 가능.
No DB / HTTP dependencies — enables fast unit testing.
"""
import random
from datetime import datetime, timedelta

from src.gate.merge_reasons import (
    BASE_UNREADABLE, BRANCH_PROTECTION_BLOCKED, GITHUB_UNANSWERED, UNKNOWN_STATE_TIMEOUT, UNSTABLE_CI,
    is_retriable_tag,
)
from src.shared.time_utils import to_naive_utc


def parse_reason_tag(reason: str | None) -> str:
    """reason 문자열에서 기본 태그 추출 (콜론 이전 부분).
    Extract the base tag from a reason string (part before the colon).

    Examples:
        "unstable_ci: state=unstable, merged=False" → "unstable_ci"
        "dirty_conflict" → "dirty_conflict"
        None → "unknown"
        "" → "unknown"
    """
    # None 또는 빈 문자열이면 'unknown' 반환
    # Return 'unknown' for None or empty string
    if not reason:
        return "unknown"

    # 콜론 앞 부분만 추출하고 공백 제거
    # Extract the part before the colon and strip surrounding whitespace
    return reason.split(":")[0].strip() or "unknown"


def should_retry(reason_tag: str, ci_status: str) -> bool:
    """재시도 여부 결정 — reason_tag 와 ci_status 조합으로 판단.
    Determines whether to retry based on reason_tag and ci_status combination.

    Args:
        reason_tag: 정규화된 실패 사유 태그 (parse_reason_tag 결과).
                    Normalized failure reason tag (output of parse_reason_tag).
        ci_status:  CI 현재 상태 — 'running'|'passed'|'failed'|'unknown'.
                    Current CI status — 'running'|'passed'|'failed'|'unknown'.

    Returns:
        True이면 재시도 큐에 추가, False이면 최종 실패 처리.
        True to enqueue for retry, False to treat as terminal failure.
    """
    # 재시도 가능 태그가 아니면 즉시 종료 — retriable 판별은 merge_reasons.is_retriable_tag 단일 출처.
    # (아래 태그별 분기는 '언제(ci_status)' 재시도할지 세부 타이밍만 담당)
    # Non-retriable tags terminate immediately — retriable membership is single-sourced via
    # merge_reasons.is_retriable_tag. (The per-tag branches below only decide the WHEN/ci_status timing.)
    if not is_retriable_tag(reason_tag):
        return False

    if reason_tag in (BASE_UNREADABLE, GITHUB_UNANSWERED):
        # 머지가 되는지 GitHub 의 답을 듣지 못했다 — CI 가 실패로 끝난 때만 그만둔다
        # GitHub never said whether the PR can merge; give up only when CI has actually failed
        return ci_status != "failed"

    if reason_tag == UNSTABLE_CI:
        # CI 진행 중이거나 방금 통과했으면 재시도 — merge API 갱신 지연(lag) 또는 일부 check suite pending 대비
        # Retry when CI is still running or just passed — merge API may lag, or some check suites still pending.
        # 🔴 'passed' 재시도는 의도적·bounded (정합성 감사 #23, 사용자 결정 A — 현 설계 유지):
        #    재시도 예산은 (a) is_expired(created_at + max_age, 기본 24h=MERGE_RETRY_MAX_AGE_HOURS) +
        #    (b) 재시도 서비스의 max_attempts cap(기본 30=MERGE_RETRY_MAX_ATTEMPTS, 초과 시 abandoned)으로 상한.
        #    (is_expired 자체는 max_age 만 검사 — max_attempts 는 process_pending_retries 가 강제.)
        #    비머지 PR 의 예산 소모는 merge-API-lag 허용을 위한 수용된 트레이드오프이며 '영구 재시도'가 아니다.
        #    terminal 로 바꾸면 CI 통과 직후 mergeable_state 미반영(lag) 정상 케이스를 오판(false terminal)한다.
        # 🔴 'passed' retry is intentional and bounded (#23): capped by is_expired (max_age, ~24h) AND a
        #    separate max_attempts cap (~30, enforced in the retry service → abandoned), not is_expired alone;
        #    making it terminal would falsely fail legitimate merge-API-lag cases.
        # unknown: GitHub API 일시 오류 시 영구 종료 방지 — running으로 간주 재시도
        # unknown: prevents permanent terminal on transient GitHub API errors — treat as running
        return ci_status in ("running", "passed", "unknown")

    if reason_tag == BRANCH_PROTECTION_BLOCKED:
        # 🔴 `blocked` 은 (a)required check 진행 중 · (b)규칙상 충족 불가 를 뭉뚱그린다
        #    (backlog R68). **CI 가 도는 중일 때만** 재시도한다 — 그것이 (a)의 유일한 신호다.
        #
        # 🔴 `passed` 를 넣지 않는 이유: CI 가 끝났는데도 여전히 blocked 면 그것은 (b)다
        #    (리뷰 미승인 등) — 기다려도 안 풀리므로 재시도 예산만 태운다.
        #    `UNSTABLE_CI` 가 `passed` 를 허용하는 것은 merge-API lag 때문인데, 그 축은
        #    이미 그 태그가 담당한다.
        # 🔴 `unknown` 도 넣지 않는다: GitHub 응답이 불명확한데 `blocked` 를 재시도로
        #    확정하면 (b)를 무한히 기다리게 된다. 불명확할 때는 종결이 안전하다 —
        #    사람이 다시 PR 을 밀면 새 게이트가 돈다.
        # Retry only while CI is genuinely running; that is the sole signal of case (a).
        return ci_status == "running"

    if reason_tag == UNKNOWN_STATE_TIMEOUT:
        # GitHub가 아직 상태 계산 중일 때만 재시도
        # Retry only while GitHub is still computing its state
        return ci_status == "running"

    # _RETRIABLE_TAGS 에 추가됐으나 위 타이밍 분기가 없는 태그 — drift 방어 (parity 테스트가 가드)
    # A tag in _RETRIABLE_TAGS but missing a timing branch above — drift guard (parity test enforces)
    return False


def compute_next_retry_at(
    attempts_count: int,
    *,
    now: datetime,
    initial_backoff: int = 60,
    max_backoff: int = 600,
) -> datetime:
    """지수 백오프 + 지터로 다음 재시도 시각 계산.
    Compute next retry time using exponential backoff with jitter.

    Args:
        attempts_count:  지금까지 시도한 횟수 (0 = 첫 번째 재시도 예약).
                         Number of attempts so far (0 = scheduling first retry).
        now:             현재 시각 (timezone-aware 권장).
                         Current time (timezone-aware recommended).
        initial_backoff: 첫 번째 재시도 기본 대기 시간(초). 기본값 60.
                         Base wait time for the first retry in seconds. Default 60.
        max_backoff:     최대 대기 시간(초). 기본값 600.
                         Maximum wait time in seconds. Default 600.

    Returns:
        다음 재시도를 예약할 datetime (now 기준 최소 1초 이상 미래).
        Datetime for the next retry (at least 1 second after now).

    Formula:
        base   = min(initial_backoff * 2**attempts_count, max_backoff)
        jitter = uniform(-0.25 * base, +0.25 * base)
        delay  = max(base + jitter, 1)
    """
    # 지수 백오프 기본값 계산 (max_backoff 으로 상한)
    # Compute exponential base with max_backoff cap
    base = min(initial_backoff * (2 ** attempts_count), max_backoff)

    # ±25% 균등 분포 지터 적용 — 동시 재시도 충돌 방지 (thundering-herd 완화)
    # Apply ±25% uniform jitter — prevents thundering-herd on simultaneous retries
    jitter = random.uniform(-0.25 * base, 0.25 * base)  # nosec B311

    # 최소 1초 보장 — 극단적 지터 시 음수 방지
    # Guarantee at least 1 second — prevents non-positive delay under extreme jitter
    delay = max(base + jitter, 1)

    return now + timedelta(seconds=delay)


def is_expired(row, *, now: datetime, max_age_hours: int = 24) -> bool:
    """재시도 큐 행이 만료되었는지 확인 (created_at 기준 max_age_hours 초과).
    Check if a retry queue row has expired (created_at + max_age_hours <= now).

    Args:
        row:           .created_at 속성을 가진 임의 객체 (ORM duck typing).
                       Any object with a .created_at attribute (ORM duck typing).
        now:           현재 시각 (timezone-aware).
                       Current time (timezone-aware).
        max_age_hours: 허용 최대 경과 시간(시간 단위). 기본값 24.
                       Maximum allowed age in hours. Default 24.

    Returns:
        True  — 만료됨 (max_age_hours 경과 또는 정확히 도달)
                Expired (max_age_hours have passed or exactly reached)
        False — 아직 유효함
                Still valid

    Note:
        ORM의 created_at 은 timezone-naive (UTC 저장 관례).
        now 는 timezone-aware 로 전달되므로 비교 전 naive 로 변환.
        The ORM created_at is timezone-naive (stored as UTC by convention).
        'now' is passed as timezone-aware, so we strip tzinfo before comparing.
    """
    # timezone-aware now를 naive UTC로 변환 후 비교
    # Convert timezone-aware now to naive UTC for comparison with naive created_at
    now_naive = to_naive_utc(now)
    expiry = row.created_at + timedelta(hours=max_age_hours)
    return now_naive >= expiry
