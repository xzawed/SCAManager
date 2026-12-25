"""점수 신뢰도 분류 — 집계 오염 방지와 상세 페이지 표시를 분리한다.
Score reliability classification — keep detail scores while excluding unverified ones from averages.

R46 선택 (flag, not NULL for new categories):
- NULL-persist 는 genuine AI 실패(`api_error`/`parse_error`)만 — 기존 계약 유지.
- CLI / AI 기본값 / disabled / uncovered 는 **점수를 저장하되** 집계에서 제외.
  이유: 역사 행 rewrite 금지 + 상세 페이지가 점수·breakdown 을 보여줘야 함.
  집계는 `score_is_unreliable(result)` 로 판정한다.
  🔴 **「마이그레이션 0」은 더 이상 사실이 아니다** (0046). 집계 경로가 result 블롭을
     전량 읽는 대가가 커서(실측 33 MB·422 ms) 판정 결과를 `analyses.score_unreliable`
     컬럼에 **캐시**한다. 정의는 여전히 이 함수 하나지만, 판정을 바꾸면 기존 행의
     캐시가 낡으므로 **백필 리비전이 필요하다** —
     `tests/unit/scorer/test_reliability_cache_contract.py` 가 그것을 강제한다.

R46 choice (flag, not NULL for new categories):
- NULL-persist stays limited to genuine AI failures (existing contract).
- CLI / AI-defaults / disabled / uncovered **persist the score** but aggregates exclude them.
  Historical rows are not rewritten; the detail page keeps score/breakdown visible.
  Aggregates filter via this predicate. "Zero migrations" no longer holds (0046): the
  verdict is cached in `analyses.score_unreliable`, so changing the predicate requires a
  backfill revision (enforced by a behaviour-hash guard).
"""
from __future__ import annotations

from src.gate._common import ai_review_failed

# AI 미수행·기본값 적용 상태 — 점수 컬럼은 유지하되 검증 평균에서 제외.
# AI skipped / default-applied statuses — keep the score column, exclude from verified averages.
_AI_UNVERIFIED_STATUSES = frozenset({
    "disabled",
    "no_api_key",
    "empty_diff",
})


def score_is_unreliable(result: dict | None) -> bool:
    """집계(평균·리더보드)에서 제외해야 하는 점수면 True.
    True when this analysis must not enter verified score averages.

    판정은 result dict 마커만 본다 — Analysis.score 컬럼 NULL 여부와 독립.
    Reads only result-dict markers — independent of whether Analysis.score is NULL.
    """
    if not result:
        return False
    if ai_review_failed(result):
        return True
    if result.get("static_analysis_incomplete"):
        return True
    if result.get("source") == "cli":
        return True
    status = result.get("ai_review_status")
    if status in _AI_UNVERIFIED_STATUSES:
        return True
    breakdown = result.get("breakdown")
    # 🔴 `is True` 가 아니라 truthy 다 (2026-08-24).
    #    `is True` 는 불린이 아닌 참값(숫자 1·문자열)을 **신뢰 가능**으로 흘려보낸다 —
    #    기본값이 적용됐는데 집계에 남는 fail-open 이다. truthy 는 fail-closed 다.
    #    운영 실측: `ai_defaults_applied` 는 boolean 3,599행 + 키 없음 1,564행,
    #    **비-불린 0행** — 현재 데이터에서 이 변경은 증명 가능한 no-op 이다.
    #    Truthy, not `is True`: a non-boolean truthy marker must not slip through as reliable.
    #    Measured: 0 non-boolean values in production, so this is a provable no-op today.
    if isinstance(breakdown, dict) and breakdown.get("ai_defaults_applied"):
        return True
    # 못 읽은 언어가 있어도 전담 분석기가 읽은 파일이 하나라도 있으면 집계에 넣는다(사용자 결정 2026-12-25) —
    # 파일 하나 때문에 분석 전체가 평균 · 추세에서 빠지지 않게. 알림의 안내는 이 판정과 무관하게 남는다.
    # 🔴 이 표시가 없는 옛 행은 전처럼 뺀다 — 일부였는지 알 수 없다. 그래서 기존 캐시는 낡지 않는다.
    # Languages we could not read exclude the score only when no file got a dedicated check (user decision); notices
    # stay either way. Older rows without the marker remain excluded, so their cached verdict does not change.
    if result.get("static_dedicated_observer_ran") is True:
        return False
    uncovered = result.get("static_uncovered_languages") or []
    if uncovered:
        return True
    # 🔴 지원은 되는데 전담 관측면이 하나도 안 돌았다 — 범용 semgrep 하나만 본 결과다.
    #    그런 언어에서는 취약 코드가 이슈 0건·정적 만점으로 나온다(실측 2026-08-29).
    #    「검사됨」과 구별되지 않으면 그 만점이 신뢰 가능으로 취급된다.
    #    `uncovered` 와 같은 계약 — 점수 신뢰도만 뒤집고 게이트는 건드리지 않는다.
    # Only the generic fallback saw these languages; a full mark there is not "clean".
    if result.get("static_no_dedicated_observers"):
        return True
    return False


def should_null_persist_score(result: dict | None) -> bool:
    """score/grade 컬럼을 NULL 로 저장해야 하면 True (genuine AI 실패만).
    True when score/grade columns must be NULL-persisted (genuine AI failure only).

    그 외 신뢰 불가 사유는 점수를 남기고 `score_is_unreliable` 로 집계만 제외한다.
    Other unreliable reasons keep the score and only filter aggregates.
    """
    if not result:
        return False
    return ai_review_failed(result)
