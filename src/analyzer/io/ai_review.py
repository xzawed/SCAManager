"""AI code review using the Anthropic Claude API.

Tier 3 PR-A 후속 (Phase 1 PR #3) — Anthropic prompt caching 도입:
시스템 프롬프트(채점 가이드 + JSON 형식 명세, ~600-800 tokens) 를
`cache_control={"type": "ephemeral"}` 로 마크해 5분 캐시. 동일 시스템
프롬프트가 5분 내 재사용되면 input 토큰 비용이 1/10 (cache read).

Anthropic prompt caching adopted: the system prompt (~600-800 tokens)
is marked `cache_control={"type": "ephemeral"}` so input cost drops 10× on
cache hit (5-minute TTL).
"""
import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field, replace

import anthropic

from src.analyzer.pure.review_prompt import (
    MAX_DIFF_CHARS,
    REVIEW_RESPONSE_SCHEMA,
    build_review_prompt,
    get_system_prompt,
)
from src.config import settings
from src.constants import (
    AI_DEFAULT_COMMIT_RAW, AI_DEFAULT_DIRECTION_RAW, AI_DEFAULT_TEST_RAW,
    AI_RAW_COMMIT_MAX, AI_RAW_DIRECTION_MAX, AI_RAW_TEST_MAX,
)
from src.shared.anthropic_caching import last_text_block, build_cached_system_param
from src.shared.claude_call import (
    CallOutcome, CostRecorder, Unfinished, create_json_message, lowers_effort, record_response,
)
from src.shared.claude_metrics import (
    ANTHROPIC_RETRY_AFTER_CAP_PIPELINE_SECONDS, aclose_anthropic_client, extract_anthropic_usage,
    log_claude_api_call, new_async_anthropic,
)
from src.shared.feature_kill_switch import is_disabled

logger = logging.getLogger(__name__)

# 안전 거절(사슬 전체) — 새 상태 없이 api_error 안쪽을 가르는 원인 라벨(우리 소유 닫힌 어휘) (#1905).
# A refusal by the whole chain: a cause label inside api_error (our closed vocabulary), no new status.
REFUSED_CAUSE = "refused"

# 출력 상한에서 잘린 답은 effort 를 낮춰 한 번만 더 부른다 — 같은 단계로는 생각이 다시 상한을 채운다.
# 실측(12-29 ~ 01-01 운영 로그 · 228건): 잘린 4건은 상한 12,000 중 생각이 9,098 ~ 10,378 이었다.
# An answer cut at the output cap is asked once more at a lower effort; at the same level, thinking fills it again.
_CUT_RETRY_EFFORT = "medium"
_CUT = "max_tokens"
_CALL_TIMEOUT_SECONDS = 90.0
# 첫 호출부터의 합계 — 지금도 있는 최악(90초 × SDK 재시도 1회)을 넘기지 않는다. 남은 시간이 아래보다 적으면 부르지 않는다.
# 컨테이너 교체가 기다리는 120초(deploy.md)는 넘을 수 있다 — SDK 재시도가 이미 그렇다.
# Total from the first call: never beyond the existing worst case (90 s x one SDK retry). Below the minimum, no call.
# It can outlast the 120 s a container swap waits for, as the SDK retry already can.
_REVIEW_TOTAL_SECONDS = 180.0
_CUT_RETRY_MIN_SECONDS = 45.0


@dataclass
class AiReviewResult:  # pylint: disable=too-many-instance-attributes
    """Structured result from the Claude AI code review, including scores and per-category feedback."""
    commit_score: int        # 0-20: 커밋 메시지 품질
    ai_score: int            # 0-20: 구현 방향성
    test_score: int          # 0-10: 테스트 커버리지 점수
    summary: str
    suggestions: list[str] = field(default_factory=list)
    commit_message_feedback: str = ""    # 커밋 메시지 평가 상세
    code_quality_feedback: str = ""      # 코드 품질 평가 상세
    security_feedback: str = ""          # 보안 평가 상세
    direction_feedback: str = ""         # 구현 방향성 평가 상세
    test_feedback: str = ""              # 테스트 평가 상세
    file_feedbacks: list[dict] = field(default_factory=list)  # 파일별 피드백
    status: str = "success"  # "success" | "no_api_key" | "disabled" | "empty_diff" | "api_error" | "parse_error"
    detected_languages: list[str] = field(default_factory=list)  # 감지된 언어 목록
    # Anthropic API 실제 토큰 사용량 — 비용 추적용 (0 = API 미호출 또는 오류)
    # Actual Anthropic API token usage — for cost tracking (0 = not called or error)
    input_tokens: int = 0
    output_tokens: int = 0
    # 실제 사용된 모델명 — None = 전역 기본값 사용
    # Actual model used — None means global default was used
    used_model: str | None = None
    # 🔴 폴백 원인 — `status=="api_error"` 안쪽을 가른다 (#1446).
    # `api_error` 는 벤더 실패와 **우리 코드 버그**를 같은 라벨로 덮는다
    # (`src/shared/anthropic_caching.py:62-71` — 호출부 4곳이 `except Exception`
    # 안이라 `AttributeError` 가 조용히 삼켜진다). 클래스명이 그 둘을 가른다.
    # 상태코드를 **함께** 두는 이유: 클래스명은 SDK 소유 어휘라 버전에 종속된다
    # (0.94.0 은 529→OverloadedError, 구버전은 InternalServerError). 코드가 안정 축이다.
    # 🔴 예외 **본문**(`str(exc)`)은 담지 않는다 — anthropic 오류 본문은 요청 내용을
    # 되비추므로 diff 조각·자격증명이 `analyses.result` 로 새고, 그 JSON 은 대시보드와
    # 알림으로 그대로 흐른다. 담는 것은 「무엇이 실패했나」이지 「무엇이 들어 있었나」가 아니다.
    # Fallback cause, splitting the inside of `api_error` (#1446): the class name separates a
    # vendor failure from our own bug; the status code is the SDK-version-stable axis.
    # Never store str(exc) — anthropic error bodies echo request content.
    error_type: str | None = None
    error_status_code: int | None = None
    # 🔴 벤더의 **구조화** 오류 필드 (#1506) — 클래스명이 원인을 잘못 가리킨 사고의 대응.
    # 2026-08-20~25 의 5일 100% 실패는 전부 `BadRequestError`/400 이었다. 그 이름은
    # 「우리 요청이 malformed」를 가리키지만 실제 원인은 **조직 지출 한도**였다 —
    # 벤더 장애도 우리 버그도 아닌 **계정 상태**다. 클래스명+상태코드만으로는 그 셋을
    # 원리적으로 못 가른다.
    #
    # 실측 (anthropic 1.0.0, 공식 문서 페이로드):
    #   티어 월 상한(429)  vendor_type=rate_limit_error   code=enforced_spend_limit_reached
    #   일반 rate limit    vendor_type=rate_limit_error   code=None, retry_after 있음
    #   내 한도(400)       vendor_type=invalid_request_error  code=None, retry_after 없음
    #   malformed(400)     vendor_type=invalid_request_error  code=None, retry_after 없음
    # → **429 축은 완전히 갈리고 400 축은 안 갈린다.** 400 은 `request_id` 가 유일한 실마리다.
    #
    # 🔴 담는 값은 전부 **요청 내용을 담을 수 없는 형태**다 — 고정 어휘 2, 불투명 ID 1,
    # 숫자 1. 메시지는 위 규칙대로 절대 담지 않는다.
    # Vendor's structured error fields: fixed vocabulary + opaque id only, never the message.
    error_vendor_type: str | None = None      # body.error.type — 벤더 고정 어휘
    error_code: str | None = None             # body.error.details.error_code — 429 상한 판별
    error_request_id: str | None = None       # 불투명 ID — 400 축의 유일한 추적 수단
    error_retry_after: str | None = None      # retry-after 헤더 — 상한 429 에는 없다
    # 🔴 위 넷만으로는 **이번 사고를 진단하지 못한다** (Grok 반박, 판정 USELESS).
    # 400 케이스에서 vendor_type/error_code/retry_after 가 malformed 요청과 완전히
    # 같고, request_id 는 원인이 아니라 지원 티켓 손잡이다. 400 축을 실제로 가르는
    # 유일한 신호는 **문서화된 메시지 접두사**다.
    # 🔴 메시지를 **읽되 저장하지 않는다** — 규칙은 「str(exc) 를 저장하지 마라」이지
    # 「읽지 마라」가 아니다. 프로세스 안에서 접두사를 보고 **우리가 소유한 닫힌
    # 어휘**의 라벨만 남긴다: spend_limit_org | spend_limit_workspace | refused(안전 거절, #1905) | None.
    # 저장되는 값에 벤더 문장은 한 조각도 들어가지 않는다.
    # The four fields above cannot diagnose the incident that motivated them; only the
    # documented message prefix can. Read the message, store a closed-vocabulary label.
    error_derived_cause: str | None = None
    # C22: diff 가 MAX_DIFF_CHARS 로 잘렸는지 — 잘린 부분 미검토로 점수가 인플레될 수 있어
    # auto-merge/auto-approve 차단 마커(ai_review_truncated)로 전파된다(static_analysis_incomplete 대칭).
    # C22: whether the diff was truncated at MAX_DIFF_CHARS — the unseen part may inflate the score,
    # so it propagates as an auto-merge/approve block marker (mirrors static_analysis_incomplete).
    truncated: bool = False


def _is_cut(outcome: CallOutcome) -> bool:
    return getattr(outcome.response, "stop_reason", None) == _CUT


def _ms_since(outcome: CallOutcome) -> float:
    return (time.perf_counter() - outcome.started) * 1000


async def _ask_again_if_cut(  # pylint: disable=too-many-arguments
    client, request: dict, cut: CallOutcome, *, asked_effort: str, review_started: float,
    record: CostRecorder, unfinished: Unfinished,
) -> tuple[CallOutcome, CallOutcome | None]:
    """잘린 답이면 낮은 effort 로 한 번 더 — (읽을 답, 비용 행이 아직 없는 답)을 돌려준다.
    Ask once more at a lower effort; returns (the answer to read, the answer whose cost row is still unwritten).

    두 번째 답이 끝까지 왔으면 그것을, 아니면 첫 답을 읽는다 — 실패해도 지금보다 나빠지지 않는다.
    🔴 취소 말고는 예외를 올리지 않는다. 적은 행의 답은 두 번째 자리에서 빠진다(호출부의 finally 가 두 번 적지 않게).
    The second answer is read only when it is complete, else the first one. Nothing but cancellation is raised, and
    an answer whose row is written here is left out of the second slot so the caller's finally never repeats it.
    """
    def left() -> float:
        return _REVIEW_TOTAL_SECONDS - (time.perf_counter() - review_started)

    lowers = lowers_effort(cut.requested, asked_effort, _CUT_RETRY_EFFORT)
    if left() < _CUT_RETRY_MIN_SECONDS or not lowers:
        logger.info("AI review cut and not asked again (%.0fs left, lower effort possible=%s)", left(), lowers)
        return cut, cut
    logger.info("AI review cut at max_tokens=%d — asking once more at effort=%s",
                request["max_tokens"], _CUT_RETRY_EFFORT)
    await record_response(record, cut.response, model=cut.requested, duration_ms=_ms_since(cut), status="error",
                          error_type=_CUT)
    seconds = left()  # 행을 쓴 시간도 합계에 든다 / writing the row counts toward the total
    try:
        # 기한은 호출 전체에 건다 — 도우미는 안에서 여러 번 부를 수 있고, SDK 의 timeout 은 시도마다다.
        # The deadline covers the whole call: the helper may call several times and the SDK timeout is per attempt.
        again = await asyncio.wait_for(create_json_message(
            client.with_options(timeout=min(_CALL_TIMEOUT_SECONDS, seconds), max_retries=0),
            # 잘린 바로 그 판에 다시 묻는다 — 저장값(auto · Haiku)부터 다시 풀면 거절한 판을 한 번 더 부른다.
            # Ask the very model that was cut: resolving the stored value again would call a model that refused.
            **{**request, "model_value": cut.requested}, effort=_CUT_RETRY_EFFORT, record=record, unfinished=unfinished,
        ), timeout=seconds)
    except Exception as exc:  # pylint: disable=broad-exception-caught  # noqa: BLE001
        # 기한에 걸린 시도는 도우미가 적지 못했다 — 여기서 적는다 / a timed-out attempt has no row yet
        await unfinished.flush(record, error_type=type(exc).__name__)
        logger.warning("AI review: the second call failed (%s) — keeping the cut answer", type(exc).__name__)
        return cut, None
    if not (again.refused or _is_cut(again)):
        return again, again
    status, error_type = ("refused", "") if again.refused else ("error", _CUT)
    logger.warning("AI review: the second call was not complete (%s) — keeping the cut answer", error_type or status)
    await record_response(record, again.response, model=again.requested, duration_ms=_ms_since(again), status=status,
                          error_type=error_type)
    return cut, None


# 다국어 + caching + 예외 분기 + 거절 분기로 인한 누적 (사이클 84 i18n · #1905) / i18n, caching, error and refusal branches
async def review_code(  # pylint: disable=too-many-arguments,too-many-locals,too-many-return-statements
    api_key: str,
    commit_message: str,
    patches: list[tuple[str, str]],
    language: str = "en",
    model: str | None = None,
    *,
    enabled: bool = True,
    repo_id: int | None = None,
    effort: str | None = None,
    patches_omitted: bool = False,
) -> AiReviewResult:
    """Claude API로 코드를 리뷰하고 점수를 반환한다. API key가 없으면 기본값 반환.

    Phase 4 PR-12 (사이클 84) — language 인자 추가. system prompt 가 출력 언어를 결정 (en/ko/ja).
    Anthropic prompt cache key = system text hash → language 별 system text 다름 → 자동 cache 분기.

    Phase 4 PR-12 (Cycle 84) — language arg added. System prompt determines output language.
    Cache key (system text hash) auto-diverges per language → independent cache per language.

    C1 Phase 3 T3.2 — repo_id 는 비용 귀속용(log_claude_api_call 로 그대로 전달).
    호출자가 확보하지 못하면 None(귀속 미확보 — fail-safe, 오류 아님).
    C1 Phase 3 T3.2 — repo_id is for cost attribution (forwarded to log_claude_api_call
    as-is). None when the caller couldn't obtain it (missing attribution is fail-safe,
    not an error).

    patches_omitted — GitHub 이 diff 를 빼고 준 파일이 있다. `patches` 에는 없으므로 여기서만 알 수 있고, 리뷰가
    끝까지 가도(전부 빠져 볼 것이 없어도) `truncated` 로 남긴다.
    patches_omitted: some files' diffs were never delivered; the result is marked `truncated` even when the
    review succeeds or nothing was left to review.
    """
    # 비용 제어 — 전역 kill-switch(AI_REVIEW_DISABLED) 또는 리포별 enabled=False 시
    # API 호출 없이 disabled 반환. api_key 검사보다 우선(전역이 리포별·키부재보다 우선).
    # Cost control — global kill-switch or per-repo enabled=False short-circuits before any
    # API call; checked before api_key so disabled wins over no_api_key.
    if not enabled or is_disabled("AI_REVIEW"):
        return _default_result("disabled")

    if not api_key:
        return _default_result("no_api_key")

    prompt, languages = build_review_prompt(commit_message, patches, language=language)

    if not prompt.strip():
        return replace(_default_result("empty_diff"), truncated=patches_omitted)

    # diff 유무 확인 — build_review_prompt가 diff_text를 포함하므로 "(없음)" 체크
    diff_text = "\n".join(
        f"--- {fname}\n{patch}" for fname, patch in patches
    )
    if not diff_text.strip():
        return replace(_default_result("empty_diff"), truncated=patches_omitted)

    # C22: 프롬프트에 들어가는 diff 가 MAX_DIFF_CHARS 로 잘렸는지 판정 (build_review_prompt 와 동일 길이 기준).
    # 잘렸다면 리뷰는 성공해도 일부만 보고 채점한 것이라 점수가 인플레될 수 있어 마커로 전파한다.
    # C22: detect whether the diff fed into the prompt was truncated at MAX_DIFF_CHARS (same length basis
    # as build_review_prompt). If so, the review scored only a partial diff → propagate as a marker.
    was_truncated = len(diff_text) > MAX_DIFF_CHARS

    # 🔴 **운영 실측으로 정한 값** (2026-08-21, claude_api_calls 847 시도).
    #
    #   단일 시도로 끝난 790건: p50 **38.7s** · p95 **55.5s** · max **59.7s**
    #   → max 가 59.7s 인 것은 여유가 아니라 **분포가 상한에서 잘렸다**는 뜻이다.
    #
    #   60s 상한에 걸린 것: **48 / 847 (5.7%)**
    #     - 36건(4.4%)은 SDK 재시도로 살아났다 — 그 대가가 p50 **117s**, max 182s.
    #     - 12건(1.4%)은 **3회를 전부 소진하고 실패**했다(전부 ~180s 실측).
    #
    #   지연은 **출력 토큰에 거의 선형**이다: <1500 out → p50 21.5s / 3000+ out → p50 56.8s.
    #   즉 상한에 걸리는 것은 「느린 네트워크」가 아니라 **길게 쓰는 리뷰**다.
    #
    # 90s 인 이유: 3000+ 출력 구간의 p50 이 56.8s 라, 잘리지 않으면 대개 50~70s 에 끝난다.
    # 120s 이상으로 올리면 실패 건이 슬롯을 6분 이상 점유해 Railway SIGTERM 창이 넓어진다.
    #
    # 🔴 `max_retries=1` — 재시도는 **생성을 처음부터 다시 시작**한다. 긴 출력이 원인일 때
    #    재시도는 해법이 아니라 같은 벽에 다시 부딪히는 것이다(위 12건이 그 증거다).
    #    일시적 5xx·연결 오류에는 1회로 충분하다. 2회를 유지하면 90s × 3 = 4.5분에 재시도 대기가 더해진다
    #    (SDK 는 그 대기를 묶지 않는다 — 상한은 `new_async_anthropic` 이 건다, #1690).
    #    (2번째 재시도까지 간 건은 실측 7 / 847.)
    #
    # Measured in production: the 60s cap truncated the distribution (single-attempt max 59.7s).
    # Latency is near-linear in OUTPUT tokens, so retries restart the same long generation.
    # 90s covers the p50 of the slowest output bucket; retries drop to 1. The SDK does not bound
    # the wait between attempts, so the factory caps Retry-After (#1690).
    client = new_async_anthropic(
        api_key=api_key, timeout=_CALL_TIMEOUT_SECONDS, max_retries=1,
        caller="ai_review", retry_after_cap=ANTHROPIC_RETRY_AFTER_CAP_PIPELINE_SECONDS,
    )
    # 출력 토큰 상한 — settings 경유 configurable.
    # 구값 1500 은 한국어 리뷰 JSON(~2660 토큰)을 잘라 stop_reason=max_tokens → parse_error 로
    # 출시 이래 ~80% 실패 (운영 DB + 실제 API 재현, 2026-06-18). 기본값의 근거는 `Settings.claude_review_max_tokens`.
    # Output-token cap via settings — configurable for low-output-limit model overrides.
    max_output_tokens = settings.claude_review_max_tokens
    # Phase 4 PR-12 — language 별 system prompt (출력 언어 지시 포함).
    # Phase 4 PR-12 — per-language system prompt (with output language directive).
    system_text = get_system_prompt(language)

    async def _record(*, model: str, duration_ms: float, status: str, error_type: str, input_tokens: int,
                      output_tokens: int, cache_read_tokens: int, cache_creation_tokens: int,
                      thinking_tokens: int | None = None) -> None:
        # 비용 행의 유일한 자리 — 도우미의 앞선 시도 · 취소된 시도 · 마지막 응답이 모두 여기로 (R63).
        # The single cost-row site: the helper's earlier attempts, a cancelled one and the final response.
        log_claude_api_call(
            model=model, repo_id=repo_id, duration_ms=duration_ms, status=status, error_type=error_type,
            input_tokens=input_tokens, output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens, cache_creation_tokens=cache_creation_tokens,
            thinking_tokens=thinking_tokens,
        )

    unfinished = Unfinished()
    outcome: CallOutcome | None = None
    # 🔴 **API 호출 1건 = 비용 로그 1행** (backlog R63). 이전에는 `log_claude_api_call` 이
    # try 안에서 `status="success"` 로 **먼저** 불리고, 그 뒤 파싱이 실패하면 except 가
    # `status="error"` 를 **또** 남겼다 — 한 호출이 2행이 되어 성공률·비용 집계가 왜곡됐다
    # (실측: 추출 실패 시 status 시퀀스 `['success', 'error']`).
    # 그래서 마지막 응답의 결과를 여기 모아 두고 `finally` 에서 **정확히 한 번** 기록한다 — 그 앞의 시도(거절 ·
    # 거부 · 오류)는 도우미가, 취소로 끝난 시도는 `unfinished` 가 같은 `_record` 로 적는다.
    # One API call must yield exactly one cost row; the old code logged success then error. Earlier attempts
    # are written by the helper and cancelled ones through `unfinished`, all via the same `_record`.
    _log: dict[str, object] = {"status": "error"}
    try:
        # 시스템 프롬프트에 cache_control 적용 — 5분 ephemeral 캐시 (공용 헬퍼 경유).
        # `settings.disable_prompt_cache=True` 시 운영 opt-out (cache_control 미적용).
        # 저장값(auto:<계열> · 판 id · 빈 값)의 해석 · effort · 서버 대체 · 거절 재시도는 도우미가 한다 (#1905).
        # System prompt with cache_control (ephemeral 5-min) via shared helper; the helper resolves the stored
        # value and owns effort, server fallback and the refusal retry (#1905).
        request = {
            "model_value": model, "default_value": settings.claude_review_model,
            "max_tokens": max_output_tokens,
            "system": build_cached_system_param(system_text),
            # 🔴 응답 형식을 프롬프트로 부탁하지 않고 스키마로 강제한다 (backlog R51).
            #    닫히는 것은 **스키마 축뿐**이다 — 응답 절단(max_tokens)·호출 실패·
            #    점수 범위 이탈은 그대로 열려 있고 아래 `_parse_response`/`_coerce_score`
            #    방어가 계속 맡는다. 즉 스키마는 방어의 대체물이 아니라 재발 동인 제거다.
            # Enforce the response shape via schema; truncation/failure/range guards stay.
            "schema": REVIEW_RESPONSE_SCHEMA,
            "messages": [{"role": "user", "content": prompt}],
        }
        # 리포가 고른 단계가 먼저, 비면 운영 변수(기본 high) — 그 판이 받는 단계로 맞춰 보낸다(사용자 11-22 A안)
        # The repo's level first, else the global setting (default high), fitted to what the model takes.
        asked_effort = effort or settings.claude_call_effort
        review_started = time.perf_counter()
        outcome = await create_json_message(
            client, **request, effort=asked_effort, record=_record, unfinished=unfinished)
        answer = outcome
        if _is_cut(answer):
            # outcome 은 «비용 행이 아직 없는 답» 이다 — 비워 두고 부르고, 남은 것만 돌려받는다(취소돼도 두 번 적지 않게).
            # `outcome` is the answer without a cost row yet: emptied first, so a cancel never writes it twice.
            outcome = None
            answer, outcome = await _ask_again_if_cut(
                client, request, answer, asked_effort=asked_effort, review_started=review_started,
                record=_record, unfinished=unfinished)
        response = answer.response
        _log["duration_ms"] = _ms_since(answer)
        if answer.refused:
            # 🔴 본문을 읽기 전에 거절부터 본다 — 거절 응답은 본문이 비어 있다. 리뷰가 없으니 기존 실패
            #    상태(api_error)로 두고 원인만 가른다: 게이트 · 점수 신뢰 판정 · 알림 문구가 그대로다.
            # Check the refusal before reading content (a refusal has none); keep the existing failure status.
            _log["status"] = "refused"
            return _default_result("api_error", error_derived_cause=REFUSED_CAUSE)
        input_tokens, output_tokens = extract_anthropic_usage(response)
        # 🔴 파싱이 끝난 **뒤에** success 로 승격한다 — 추출/파싱 실패는 성공이 아니다.
        result = _parse_response(last_text_block(response))
        _log["status"] = "success"
        result.detected_languages = languages
        result.input_tokens = input_tokens
        result.output_tokens = output_tokens
        # 답한 판 — Haiku 거절 뒤 Sonnet · 새 판 거부 뒤 앞 판 · 서버 대체가 답했으면 그 판이다.
        # The model that answered: Sonnet after a Haiku refusal, the previous one after a rejection, or the fallback.
        result.used_model = answer.model
        # 🔴 출력 토큰 절단 감지 — stop_reason=="max_tokens" 면 응답 JSON 이 _REVIEW_MAX_TOKENS
        # 에서 잘림. 대부분 불완전 JSON → parse_error(ai_review_failed 가 차단)지만, 운좋게
        # 유효 JSON(success)이어도 부분 응답이라 점수 인플레 위험 → 명시 로깅 + truncated 마커.
        # Output truncation: stop_reason=="max_tokens" means the JSON was cut at _REVIEW_MAX_TOKENS.
        # Usually parse_error; even a parsable partial is unreliable → log + mark truncated.
        output_truncated = _is_cut(answer)
        if output_truncated:
            logger.warning(
                "AI review truncated at max_tokens=%d (status=%s) — raise CLAUDE_REVIEW_MAX_TOKENS if frequent",
                max_output_tokens, result.status,
            )
        # C22: 절단 마커 — 응답을 받은 뒤에는 파싱까지 성공(status=="success")한 경우에만 설정. parse_error 는
        # ai_review_failed 가 차단을 담당하므로 truncated 는 False 유지.
        # 입력 diff 절단(was_truncated, C22) + 출력 토큰 절단(output_truncated) + 받지 못한 diff 를 OR 결합.
        # C22: once a response arrives, set the marker only on success (ai_review_failed handles parse_error).
        # Combines input-diff truncation, output-token truncation and diffs that never arrived.
        if result.status == "success":
            result.truncated = was_truncated or output_truncated or patches_omitted
        return result
    except Exception as exc:  # pylint: disable=broad-exception-caught  # noqa: BLE001
        # anthropic/httpx 는 다양한 예외를 발생시킬 수 있음 — 모두 graceful fallback
        _log.update(status="error", error_type=type(exc).__name__)
        logger.exception("AI review failed, using default scores")
        # 🔴 SDK 는 `max_retries=2` 로 5xx/연결/타임아웃을 내부 재시도하고 **마지막**
        #    예외만 올린다. 그래서 여기 남는 것은 마지막 시도의 원인이다 — 그것이
        #    「이 분석이 왜 폴백했나」의 정답이다(재시도로 회복된 529 는 애초에
        #    여기 오지 않는다). 시도 횟수는 남기지 않는다.
        # The SDK retries internally and raises only the last exception; that is the
        # correct answer to "why did this analysis fall back".
        return _default_result(
            "api_error",
            error_type=type(exc).__name__,
            # 🔴 `getattr(exc, "status_code", None)` 이 아니다 (Grok claim-review 01a01997).
            #    덕타이핑이면 `.status_code` 를 가진 **아무 예외**나 값을 채운다 —
            #    Starlette `HTTPException` 같은 우리 쪽 오류가 벤더 401/429 로 위장하고,
            #    코드만 보는 관측자는 벤더 탓을 한다. 상태코드는 **벤더 HTTP 응답**이
            #    있었다는 뜻이어야 한다. 그 밖은 None 이고 클래스명이 답을 준다.
            # Not duck-typed: any exception carrying .status_code would forge a vendor code.
            error_status_code=(
                exc.status_code if isinstance(exc, anthropic.APIStatusError) else None
            ),
            **_vendor_error_fields(exc),
        )
    finally:
        # 🔴 마지막 응답의 비용 행은 **여기서 한 번만** — 성공·실패 어느 경로든 응답당 1행 (R63).
        #    도우미가 예외로 끝낸 시도는 이미 적었고(outcome 없음), 취소(CancelledError)로 끝난 시도는
        #    `unfinished` 에 남아 여기서 적힌다 — 예전 finally 의 setdefault 가 맡던 취소 경로다.
        # 🔴 `_record` 는 `duration_ms` 를 **명시 인자**로 넘긴다 — `**` 안에 숨기면 필수 keyword-only
        #    인자가 정적으로 보이지 않아 pylint E1125(missing-kwoa)가 뜬다.
        # The final response's row is written here exactly once; raised attempts were written by the helper
        # and a cancelled one is left in `unfinished` and written here (the old setdefault's cancel path).
        if outcome is not None:
            # outcome 과 duration_ms 사이에는 await 가 없다 — outcome 이 있으면 duration_ms 도 있다.
            # No await between outcome and duration_ms: when there is an outcome there is a duration.
            await record_response(
                _record, outcome.response, model=outcome.requested, duration_ms=float(_log["duration_ms"]),
                status=str(_log["status"]), error_type=str(_log.get("error_type", "")),
            )
        await unfinished.flush(_record, error_type=str(_log.get("error_type", "")))
        # 호출당 생성한 AsyncAnthropic httpx 커넥션 풀 해제 — 미종료 시 FD 누수 (WBS P1).
        # Close the per-call AsyncAnthropic httpx pool — leaks FDs/connections if left open.
        await aclose_anthropic_client(client)


def _coerce_score(raw: object, max_val: int, default: int) -> "tuple[int, bool]":
    """raw 점수를 [0, max_val] 정수로 안전 클램프 — 비숫자/Infinity 시 default 폴백 + ok=False.
    Safely clamp a raw score to [0, max_val]; fall back to default on non-numeric/Infinity (ok=False).

    🔴 PARITY GUARD: src/api/hook.py::_coerce_raw_score 와 행동 동등(반환 (int, ok)). 둘 중 하나
    변경 시 양쪽 동시 수정 + parity 회귀 가드(test_ai_review_errors.py) 갱신 의무 (testing.md
    의도적 중복 패턴 — 사용처 2곳이라 공유 추출 대신 인라인+가드, 정책16 최소 추상화).
    int(raw) 가 TypeError/ValueError(float-string)/OverflowError(Infinity)를 던지면 default·ok=False.
    유효한 float(예: 8.9)은 int() 가 0 방향 절삭(양수=floor, 반올림 X) → 8 — 점수 보수적 하향(인플레 방지), ok=True.
    A valid float (e.g. 8.9) is truncated toward zero by int() (floor for positives, no rounding) → 8 (ok=True).
    🔴 PARITY GUARD with src/api/hook.py::_coerce_raw_score — keep behaviour identical; update both
    plus the parity regression test together when changing either.
    """
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError):
        return max(0, min(max_val, default)), False
    return max(0, min(max_val, value)), True


def _coerce_test_score(data: dict) -> "tuple[int, bool]":
    """test_score 안전 추출 (int, ok). 구 포맷(has_tests boolean) 하위 호환 — 키 부재는 ok=True."""
    if "test_score" in data:
        return _coerce_score(data["test_score"], AI_RAW_TEST_MAX, AI_DEFAULT_TEST_RAW)
    return (AI_RAW_TEST_MAX if data.get("has_tests", False) else 0), True


def _extract_test_score(data: dict) -> int:
    """test_score 추출(int) — 하위 호환 wrapper. 안전 변환·ok 플래그는 _coerce_test_score 사용."""
    return _coerce_test_score(data)[0]


def _extract_json_payload(text: str) -> str:
    """Claude 응답에서 JSON 페이로드만 추출.

    우선순위: (1) ```json/```JSON 코드 블록 → (2) 첫 `{` ~ 마지막 `}` 구간.
    Claude 가 종종 preamble 또는 trailing text 를 붙이거나 언어 태그 대소문자를
    섞어 응답 — 프로덕션 분석 #543 "parse_error" 원인.
    """
    cleaned = text.strip()
    block_match = re.search(
        r"```(?:json)?\s*(\{.*?\})\s*```",
        cleaned,
        re.DOTALL | re.IGNORECASE,
    )
    if block_match:
        return block_match.group(1)
    first = cleaned.find("{")
    last = cleaned.rfind("}")
    if first != -1 and last > first:
        return cleaned[first:last + 1]
    return cleaned


def _parse_response(text: str) -> AiReviewResult:
    try:
        data = json.loads(_extract_json_payload(text))
    except json.JSONDecodeError:
        # 진짜 구조 붕괴(JSON 파싱 실패)만 전량 parse_error — 점수 필드 문제는 아래서 per-field 흡수.
        # Only genuine structural failure (JSON decode) collapses to parse_error; score-field issues
        # are absorbed per-field below.
        logger.warning("Failed to parse AI review response: %s", text[:200])
        return _default_result("parse_error")
    if not isinstance(data, dict):
        # JSON array/scalar 등 비-dict 페이로드 — data.get 불가 → parse_error
        # Non-dict payload (array/scalar) — data.get unavailable → parse_error
        logger.warning("AI review response is not a JSON object: %s", text[:200])
        return _default_result("parse_error")
    # 🔴 #24: 점수 필드 per-field 안전 변환 — 단일 필드 float-string("88.0")/Infinity 가 리뷰 전체
    # (복구 가능한 점수 + 모든 feedback 텍스트)를 붕괴시키지 않도록 한다. hook.py _coerce_raw_score
    # 하드닝(#784)과 대칭(PARITY GUARD).
    # #24: per-field score coercion so one bad numeric field (float-string/Infinity) doesn't collapse
    # the whole review (recoverable scores + all feedback text); mirrors hook.py _coerce_raw_score.
    commit, commit_ok = _coerce_score(
        data.get("commit_message_score", AI_DEFAULT_COMMIT_RAW), AI_RAW_COMMIT_MAX, AI_DEFAULT_COMMIT_RAW)
    direction, direction_ok = _coerce_score(
        data.get("direction_score", AI_DEFAULT_DIRECTION_RAW), AI_RAW_DIRECTION_MAX, AI_DEFAULT_DIRECTION_RAW)
    test, test_ok = _coerce_test_score(data)
    result = AiReviewResult(
        commit_score=commit,
        ai_score=direction,
        test_score=test,
        summary=str(data.get("summary") or ""),
        suggestions=[str(s) for s in (data.get("suggestions") or [])],
        commit_message_feedback=str(data.get("commit_message_feedback") or ""),
        code_quality_feedback=str(data.get("code_quality_feedback") or ""),
        security_feedback=str(data.get("security_feedback") or ""),
        direction_feedback=str(data.get("direction_feedback") or ""),
        test_feedback=str(data.get("test_feedback") or ""),
        # 🔴 null/비-dict 방어 — LLM 이 빈 컬렉션을 [] 대신 null 로, 원소를 dict 대신 str 로
        #   emit 하는 유효-JSON 패턴에 대비. `.get(k, [])` 는 present-null 을 coerce 안 함(→ None
        #   순회 TypeError → 정상 리뷰가 api_error·점수 NULL 로 붕괴). 비-dict file_feedback 은
        #   소비처(github_comment)에서 .get() AttributeError 를 유발하므로 원천에서 걸러낸다.
        #   🔴 문자열 필드도 동일 — `str(get(k, ""))` 는 present-null 시 리터럴 "None" 을 발신
        #   채널(요약·피드백)에 노출하므로 `str(get(k) or "")` 로 coerce (종합감사 P2).
        # Null/non-dict guard — a valid-JSON null collection or str element must not collapse a
        #   scored review into api_error, nor crash the PR-comment consumer downstream. String fields
        #   use `str(get(k) or "")` so a present-null does not surface the literal "None" to channels.
        file_feedbacks=[ff for ff in (data.get("file_feedbacks") or []) if isinstance(ff, dict)],
    )
    # 🔴 점수 키 누락 = parse_error (hook _coerce_ai_scores keys_present 와 대칭 — PARITY GUARD).
    # data.get(key, DEFAULT) 는 키 부재 시 인플레 기본값(17/17→~89/B)을 ok=True 로 반환하므로,
    # 키 자체가 없으면(채점 안 된 응답) success 로 위장돼 #804 fail-closed 가 작동하지 않는다.
    # commit/direction 만 검사 — test_score 는 _coerce_test_score 가 has_tests 폴백(부재=0, 인플레 X)
    # 으로 정당 처리하므로 제외(인플레 위험 없음).
    # Missing score key = parse_error (mirrors hook _coerce_ai_scores keys_present — PARITY GUARD).
    # data.get(key, DEFAULT) returns the inflated default (17/17→~89/B) with ok=True when a key is
    # absent, so a non-scored response would masquerade as success and #804 fail-closed would not fire.
    # Only commit/direction are checked — test_score's has_tests fallback (absent → 0, not inflated)
    # legitimately handles absence.
    score_keys_present = "commit_message_score" in data and "direction_score" in data
    if not (score_keys_present and commit_ok and direction_ok and test_ok):
        # 점수 필드 비숫자/Infinity/키누락 — feedback·복구가능 점수는 보존하되 parse_error 로 표시해
        # #804(#8) ai_review_failed 게이트의 fail-closed(auto-merge/approve 차단)를 유지한다.
        # (이전: 전량 _default_result 로 feedback 까지 폐기. 게이트 동작은 동일, 데이터만 보존.)
        # Non-numeric/Infinity/missing-key score field: keep feedback/recoverable scores but mark
        # parse_error so the #804 gate stays fail-closed (was: total discard via _default_result).
        result.status = "parse_error"
    return result


# 벤더 구조화 필드의 길이 상한 — 실측상 가장 긴 값이 `enforced_spend_limit_reached`(29자)
# 이고 `request_id` 가 `req_` + 24자다. 200 은 그 어휘가 늘어날 여지를 두면서도
# 자유 텍스트가 통과하지 못하는 폭이다.
# Longest measured value is 29 chars (`enforced_spend_limit_reached`); 200 leaves room for
# vocabulary growth while excluding free text.
# 🔴 문서화된 지출-한도 문구의 **접두사**. 400 축을 가르는 유일한 신호다
# (https://platform.claude.com/docs/en/api/rate-limits — "Setting your own spend limit").
# 🔴 **접두사**이지 부분 문자열이 아니다. 오류 본문은 요청 내용을 되비추므로,
#   부분 문자열이면 사용자가 diff 에 이 문장을 넣는 것만으로 라벨을 조작할 수 있다.
# 🔴 긴 것부터 검사한다 — workspace 문구가 org 문구를 포함하는 형태라
#   순서를 바꾸면 워크스페이스 한도가 org 로 오분류된다.
# Prefix (not substring): error bodies echo request content, so a substring test would let a
# user forge the label from their own diff. Longest-first: the workspace phrase contains the
# org phrase as a prefix.
_SPEND_LIMIT_PREFIXES = (
    ("You have reached your specified workspace API usage limits", "spend_limit_workspace"),
    ("You have reached your specified API usage limits", "spend_limit_org"),
)


_VENDOR_FIELD_MAX_CHARS = 200


def _vendor_error_fields(exc: Exception) -> dict[str, str | None]:
    """벤더 오류의 **구조화 필드**만 뽑는다 — 메시지는 절대 뽑지 않는다 (#1506).

    🔴 `isinstance(exc, anthropic.APIStatusError)` 로 막는다 — 덕타이핑이면
    `.body` 를 가진 아무 예외나 값을 채워 우리 오류가 벤더로 위장한다
    (`error_status_code` 가 같은 이유로 그렇게 돼 있다).

    🔴 뽑는 값의 형태를 못박는다: `type`·`error_code` 는 벤더 고정 어휘,
    `request_id` 는 불투명 ID, `retry-after` 는 숫자 문자열. 어느 것도 요청 내용을
    담을 수 없다. `message` 는 요청을 되비추므로 **뽑지 않는다**.
    Extracts only fixed-vocabulary / opaque fields; never the message, which echoes
    request content.
    """
    empty: dict[str, str | None] = {
        "error_vendor_type": None, "error_code": None,
        "error_request_id": None, "error_retry_after": None,
        "error_derived_cause": None,
    }
    if not isinstance(exc, anthropic.APIStatusError):
        return empty

    body = exc.body if isinstance(exc.body, dict) else {}
    err = body.get("error") if isinstance(body.get("error"), dict) else {}
    details = err.get("details") if isinstance(err.get("details"), dict) else {}

    def _str_or_none(value: object) -> str | None:
        # 문자열만 통과 — dict/list 가 오면 그 안에 무엇이 있는지 알 수 없다.
        # 🔴 길이 상한도 건다 (Grok 리뷰). 실측상 이 값들은 짧은 고정 토큰이지만
        #   여기엔 allowlist 도 형식 검사도 없다 — 벤더가 그 키에 긴 문자열을 넣거나
        #   응답이 변조되면 그대로 `analyses.result` 를 타고 대시보드·알림까지 간다.
        #   「지금 짧다」는 관측이지 계약이 아니다. 잘라 버리지 않고 **버린다** —
        #   잘린 토큰은 고정 어휘가 아니라서 조회 조건으로 못 쓰고, 남아 있으면
        #   「값이 있다」로 오독된다.
        # Only strings, and only short ones: these reach dashboards/notifications, and
        # nothing else bounds them. Over-length values are dropped, not truncated — a
        # truncated token is not the fixed vocabulary and would read as a real value.
        if not isinstance(value, str):
            return None
        return value if len(value) <= _VENDOR_FIELD_MAX_CHARS else None

    # 🔴 메시지는 **여기서만** 읽고 밖으로 내보내지 않는다 — 접두사 판정에만 쓴다.
    #   나가는 것은 아래 닫힌 어휘의 라벨뿐이다.
    # The message is read here and never leaves: only the closed-vocabulary label does.
    message = err.get("message")
    derived = None
    if isinstance(message, str):
        stripped = message.lstrip()
        for prefix, label in _SPEND_LIMIT_PREFIXES:
            if stripped.startswith(prefix):
                derived = label
                break

    return {
        "error_vendor_type": _str_or_none(err.get("type")),
        "error_code": _str_or_none(details.get("error_code")),
        "error_request_id": _str_or_none(getattr(exc, "request_id", None)),
        "error_retry_after": _str_or_none(exc.response.headers.get("retry-after")),
        "error_derived_cause": derived,
    }


def _default_result(
    reason: str = "no_api_key",
    *,
    error_type: str | None = None,
    error_status_code: int | None = None,
    error_vendor_type: str | None = None,
    error_code: str | None = None,
    error_request_id: str | None = None,
    error_retry_after: str | None = None,
    error_derived_cause: str | None = None,
) -> AiReviewResult:
    """API key 없음, 빈 diff, 또는 오류 시 반환하는 중립적 기본값.

    `error_type`/`error_status_code` 는 **실패 경로에서만** 채운다 — disabled·
    no_api_key·empty_diff 는 실패가 아니라 의도된 건너뜀이므로 `None` 으로 남는다
    (keyword-only: 위치 인자로 `reason` 자리에 잘못 넣는 사고를 막는다).
    """
    # summary 는 빈 문자열 — 발신 시 status 기반으로 notifier 가 현지화 메시지 대체
    # (notifier._common.resolve_ai_summary). 대시보드는 ai_review_status 로 별도 i18n 배너 렌더.
    # summary stays empty — notifiers localize via status (resolve_ai_summary);
    # the dashboard renders its own i18n banner from ai_review_status (사이클 155 P1).
    return AiReviewResult(
        # 상수 단일 출처 — literal 17/17/7 drift 방지 (값 동일, AI_DEFAULT_*_RAW 와 일치)
        # Single-source constants — avoids literal 17/17/7 drift (identical values)
        commit_score=AI_DEFAULT_COMMIT_RAW,
        ai_score=AI_DEFAULT_DIRECTION_RAW,
        test_score=AI_DEFAULT_TEST_RAW,
        summary="",
        suggestions=[],
        status=reason,
        error_type=error_type,
        error_status_code=error_status_code,
        error_vendor_type=error_vendor_type,
        error_code=error_code,
        error_request_id=error_request_id,
        error_retry_after=error_retry_after,
        error_derived_cause=error_derived_cause,
    )
