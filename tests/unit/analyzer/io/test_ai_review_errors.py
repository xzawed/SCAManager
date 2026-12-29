"""Phase 4 PR-T1 — ai_review.py 에러 경로 + cache_control 동작 단위 테스트.

기존 test_ai_review.py 는 happy path 위주 — 에러 경로를 별도 파일로 분리해
가독성 + 14-에이전트 감사 R1-B 의 "AI review 에러 케이스 부족" 갭 해소.

검증 대상:
  - anthropic API 예외 (timeout / rate-limit / auth / connection) → graceful
  - log_claude_api_call 호출 검증 (status="error" + error_type)
  - prompt cache 토큰 추출 (Phase 1 PR-B caching 후속)
  - response 파싱 fallback (preamble + JSON, malformed)
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GITHUB_WEBHOOK_SECRET", "test-secret")
os.environ.setdefault("GITHUB_TOKEN", "test-token")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123456:test")
os.environ.setdefault("TELEGRAM_CHAT_ID", "-100123456")
os.environ.setdefault("ANTHROPIC_API_KEY", "sk-test-key")
os.environ.setdefault("GITHUB_CLIENT_ID", "test-client-id")
os.environ.setdefault("GITHUB_CLIENT_SECRET", "test-client-secret")
os.environ.setdefault("SESSION_SECRET", "test-session-secret-32-chars-long!")

# pylint: disable=wrong-import-position
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from types import SimpleNamespace

from src.analyzer.io.ai_review import (
    _coerce_score,
    _default_result,
    _extract_json_payload,
    _parse_response,
    review_code,
)
from src.config import Settings


# ──────────────────────────────────────────────────────────────────────────
# 점수 키 누락 → parse_error (C2 — hook keys_present 와 parity, 인플레 fail-open 봉인)
# ──────────────────────────────────────────────────────────────────────────


def test_parse_response_missing_commit_score_key_is_parse_error():
    """🔴 commit_message_score 키 누락 → parse_error (인플레 default 17 로 success 위장 차단).

    data.get(key, DEFAULT) 가 키 부재 시 17(인플레)을 ok=True 로 반환 → 이전엔 success →
    #804 ai_review_failed 게이트 미작동(auto-merge/approve fail-open). 키 누락은 채점 안 된
    응답이므로 parse_error 로 표시해 NULL-persist + 게이트 차단을 유지한다.
    """
    result = _parse_response('{"direction_score": 18, "test_score": 9, "summary": "ok"}')
    assert result.status == "parse_error"


def test_parse_response_missing_direction_score_key_is_parse_error():
    """direction_score 키 누락 → parse_error (commit 과 동일 인플레 봉인)."""
    result = _parse_response('{"commit_message_score": 15, "test_score": 9, "summary": "ok"}')
    assert result.status == "parse_error"


def test_parse_response_all_score_keys_present_is_success():
    """commit/direction/test 키 모두 존재 + 숫자 → success 보존 (회귀 가드)."""
    result = _parse_response(
        '{"commit_message_score": 15, "direction_score": 18, "test_score": 9, "summary": "ok"}'
    )
    assert result.status == "success"


def test_parse_response_missing_test_score_key_stays_success():
    """test_score 키 부재 → has_tests 폴백(부재=0, 인플레 X)이라 success 보존 (정당 처리).

    test_score 는 commit/direction 과 달리 _coerce_test_score 의 has_tests 레거시 폴백으로
    부재 시 0(보수적, 인플레 아님)을 정당하게 처리하므로 keys_present 검사에서 제외한다.
    """
    result = _parse_response(
        '{"commit_message_score": 15, "direction_score": 18, "summary": "ok"}'
    )
    assert result.status == "success"


# ──────────────────────────────────────────────────────────────────────────
# anthropic API 예외 경로 — 모든 케이스 graceful "api_error" fallback
# ──────────────────────────────────────────────────────────────────────────


async def test_review_code_handles_httpx_connect_error():
    """httpx.ConnectError 발생 시 _default_result("api_error") 반환."""
    fake_client = MagicMock()
    fake_client.messages = MagicMock()
    fake_client.messages.create = AsyncMock(
        side_effect=httpx.ConnectError("DNS lookup failed"),
    )
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client):
        result = await review_code(
            "sk-test", "feat: test", [("app.py", "+ x = 1")],
        )
    assert result.status == "api_error"
    assert result.commit_score == 17
    assert result.ai_score == 17
    assert result.test_score == 7


async def test_review_code_handles_httpx_timeout_error():
    """httpx.TimeoutException → api_error fallback."""
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(
        side_effect=httpx.TimeoutException("read timeout"),
    )
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client):
        result = await review_code(
            "sk-test", "feat: test", [("app.py", "+ x = 1")],
        )
    assert result.status == "api_error"


async def test_review_code_handles_runtime_error():
    """RuntimeError (예: anthropic 내부 정책 거부) → api_error fallback.

    실제 anthropic 예외 클래스(APIError 등)는 SDK 의존성 — 광역 Exception catch
    가 의도적이므로 RuntimeError 로 동작 검증.
    """
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(
        side_effect=RuntimeError("policy denied"),
    )
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client):
        result = await review_code(
            "sk-test", "feat: test", [("app.py", "+ x = 1")],
        )
    assert result.status == "api_error"


async def test_review_code_logs_claude_api_call_with_error_status():
    """예외 발생 시 log_claude_api_call(status='error', error_type=...) 호출 검증."""
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(side_effect=httpx.ConnectError("net"))
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client), \
         patch("src.analyzer.io.ai_review.log_claude_api_call") as mock_log:
        await review_code("sk-test", "feat: test", [("app.py", "+ x = 1")])
    mock_log.assert_called_once()
    kwargs = mock_log.call_args.kwargs
    assert kwargs["status"] == "error"
    assert kwargs["error_type"] == "ConnectError"
    assert kwargs["input_tokens"] == 0
    assert kwargs["output_tokens"] == 0


async def test_review_code_logs_claude_api_call_with_success_status():
    """정상 응답 시 log_claude_api_call(status='success' + cache token) 호출 검증."""
    response_obj = MagicMock()
    response_obj.content = [MagicMock(text=json.dumps({
        "commit_message_score": 18, "direction_score": 17, "test_score": 8,
        "summary": "ok", "suggestions": [],
        "commit_message_feedback": "", "code_quality_feedback": "",
        "security_feedback": "", "direction_feedback": "", "test_feedback": "",
        "file_feedbacks": [],
    }))]
    response_obj.usage = MagicMock(
        input_tokens=120, output_tokens=300,
        cache_read_input_tokens=80, cache_creation_input_tokens=0,
    )
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(return_value=response_obj)
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client), \
         patch("src.analyzer.io.ai_review.log_claude_api_call") as mock_log:
        result = await review_code("sk-test", "feat: test", [("app.py", "+ x = 1")])
    assert result.status == "success"
    mock_log.assert_called_once()
    kwargs = mock_log.call_args.kwargs
    assert kwargs["status"] == "success"
    assert kwargs["input_tokens"] == 120
    assert kwargs["output_tokens"] == 300
    # Phase 1 PR-B caching 후속 — cache 토큰 전달 검증
    assert kwargs["cache_read_tokens"] == 80
    assert kwargs["cache_creation_tokens"] == 0


async def test_review_code_uses_cache_control_in_system_prompt():
    """Phase 1 PR-B: messages.create 호출에 system=[{cache_control: ephemeral}] 포함 검증."""
    response_obj = MagicMock()
    response_obj.content = [MagicMock(text='{"summary": "ok"}')]
    response_obj.usage = MagicMock(input_tokens=10, output_tokens=20)
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(return_value=response_obj)
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client):
        await review_code("sk-test", "feat: test", [("app.py", "+ x = 1")])
    call_kwargs = fake_client.messages.create.call_args.kwargs
    assert "system" in call_kwargs
    system_blocks = call_kwargs["system"]
    assert isinstance(system_blocks, list)
    assert system_blocks[0]["type"] == "text"
    assert system_blocks[0]["cache_control"] == {"type": "ephemeral"}
    assert system_blocks[0]["text"]  # 비어있지 않음


async def test_review_code_propagates_detected_languages():
    """build_review_prompt 가 detected_languages 반환 → result.detected_languages 전달."""
    response_obj = MagicMock()
    response_obj.content = [MagicMock(text='{"summary": "ok"}')]
    response_obj.usage = MagicMock(input_tokens=10, output_tokens=20)
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(return_value=response_obj)
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client), \
         patch(
             "src.analyzer.io.ai_review.build_review_prompt",
             return_value=("user prompt", ["python", "go"]),
         ):
        result = await review_code(
            "sk-test", "feat: test", [("app.py", "+ x = 1")],
        )
    assert result.detected_languages == ["python", "go"]


async def test_review_code_returns_empty_diff_status_for_empty_patches():
    """patches list 가 비어있을 때 status=empty_diff (build_review_prompt → empty)."""
    result = await review_code("sk-test", "feat: x", [])
    assert result.status == "empty_diff"


async def test_review_code_returns_no_api_key_for_missing_key():
    """api_key 가 빈 문자열일 때 status=no_api_key (empty_diff 보다 우선)."""
    result = await review_code("", "feat: x", [("a.py", "+ x = 1")])
    assert result.status == "no_api_key"


# ──────────────────────────────────────────────────────────────────────────
# _extract_json_payload 응답 파싱 fallback
# ──────────────────────────────────────────────────────────────────────────


def test_extract_json_payload_codeblock_lowercase():
    """```json {...} ``` → JSON 본문만 추출."""
    text = '```json\n{"key": "value"}\n```'
    assert _extract_json_payload(text) == '{"key": "value"}'


def test_extract_json_payload_codeblock_uppercase():
    """대문자 ```JSON 도 case-insensitive 매칭."""
    text = '```JSON\n{"key": "value"}\n```'
    assert _extract_json_payload(text) == '{"key": "value"}'


def test_extract_json_payload_codeblock_no_lang_tag():
    """언어 태그 없는 ``` ``` → 동일 매칭."""
    text = '```\n{"key": "value"}\n```'
    assert _extract_json_payload(text) == '{"key": "value"}'


def test_extract_json_payload_with_preamble_and_trailing_text():
    """JSON 앞뒤 설명 텍스트 → 첫 { ~ 마지막 } 구간 추출."""
    text = (
        "Here is the analysis:\n"
        '{"commit_message_score": 18, "summary": "ok"}\n'
        "End of response."
    )
    extracted = _extract_json_payload(text)
    assert extracted.startswith("{")
    assert extracted.endswith("}")
    assert "commit_message_score" in extracted


def test_extract_json_payload_returns_cleaned_when_no_braces():
    """{ } 없으면 cleaned text 그대로 반환."""
    text = "no JSON here at all"
    assert _extract_json_payload(text) == "no JSON here at all"


# ──────────────────────────────────────────────────────────────────────────
# _parse_response — JSON decode/value/key 에러 모두 parse_error fallback
# ──────────────────────────────────────────────────────────────────────────


def test_parse_response_value_error_returns_default():
    """int(non-numeric) ValueError → status=parse_error."""
    text = '{"commit_message_score": "not-a-number"}'
    result = _parse_response(text)
    assert result.status == "parse_error"
    assert result.commit_score == 17


def test_parse_response_invalid_json_returns_default():
    """완전 깨진 JSON → status=parse_error."""
    result = _parse_response("totally broken {][")
    assert result.status == "parse_error"


def test_parse_response_clamps_out_of_range_scores():
    """commit_message_score=99 → max(0, min(20, 99)) = 20."""
    text = json.dumps({
        "commit_message_score": 99, "direction_score": -5, "test_score": 50,
        "summary": "x",
    })
    result = _parse_response(text)
    assert result.commit_score == 20  # clamped to max
    assert result.ai_score == 0       # clamped to min
    assert result.test_score == 10    # clamped to test max


# ──────────────────────────────────────────────────────────────────────────
# #24 — 점수 필드 per-field 안전 변환 (단일 비숫자/Infinity 가 리뷰 전체를 붕괴시키지 않음)
# ──────────────────────────────────────────────────────────────────────────


def test_coerce_score_parity_with_hook_coerce_raw_score():
    """🔴 PARITY GUARD: ai_review._coerce_score 가 hook._coerce_raw_score 와 행동 동등 (#24/#784).

    의도적 중복(인라인, 정책16 사용처 2곳) 두 구현이 drift 하지 않도록 입력 배터리로 (int, ok)
    동등성을 봉인한다. 한쪽 변경 시 본 테스트가 fail → 양쪽 동시 수정 강제.
    """
    from src.api.hook import _coerce_raw_score  # pylint: disable=import-outside-toplevel
    battery = [
        ("88.0", 20, 17),        # float-string → ValueError → default
        (float("inf"), 20, 17),  # Infinity → OverflowError → default
        (float("nan"), 20, 17),  # NaN → ValueError → default
        ("abc", 20, 17),         # 비숫자 문자열 → ValueError → default
        (None, 20, 17),          # None → TypeError → default
        (18, 20, 17),            # 정상 → 18
        (99, 20, 17),            # 범위 초과 → clamp 20
        (-5, 20, 17),            # 음수 → clamp 0
        (3.9, 20, 17),           # float → int 절단 3
        (10, 10, 7),             # test 범위
    ]
    for raw, mx, default in battery:
        assert _coerce_score(raw, mx, default) == _coerce_raw_score(raw, mx, default), \
            f"parity drift for raw={raw!r}"


def test_coerce_score_truncates_valid_float_toward_zero():
    """유효한 float 은 int() 0방향 절삭(반올림 X) — docstring 정수 의미 가드 (사이클166 follow-up).

    문서화한 '정수 변환 의미'(8.9 → 8, 반올림이면 9)를 값으로 명시 봉인. int()→round() 같은
    무심코 변경 시 본 가드가 fail. PARITY 대상이라 양쪽 동일 단언.
    Valid floats are truncated toward zero (no rounding) — guards the documented int() semantics.
    """
    from src.api.hook import _coerce_raw_score  # pylint: disable=import-outside-toplevel
    # 8.9 → 8 (절삭; 반올림이면 9), 유효 숫자라 ok=True
    assert _coerce_score(8.9, 20, 17) == (8, True)
    assert _coerce_raw_score(8.9, 20, 17) == (8, True)
    # 음수 float 은 0 방향 절삭(-2.9 → -2) 후 [0,max] clamp → 0
    assert _coerce_score(-2.9, 20, 17) == (0, True)
    assert _coerce_raw_score(-2.9, 20, 17) == (0, True)


def test_parse_response_preserves_feedback_on_nonnumeric_score():
    """#24: 단일 점수 필드 float-string 이어도 리뷰 전체를 폐기하지 않고 feedback·정상 점수 보존.

    상태는 parse_error 로 표시(#804 게이트 fail-closed 유지)하되, 이전처럼 _default_result 로
    feedback 까지 폐기하지 않는다.
    """
    text = json.dumps({
        "commit_message_score": "88.0",  # float-string → ValueError → default + parse_error
        "direction_score": 18,
        "test_score": 9,
        "summary": "great review",
        "security_feedback": "no issues",
        "suggestions": ["add tests"],
    })
    result = _parse_response(text)
    assert result.status == "parse_error"          # 비숫자 필드 → 게이트 fail-closed 유지
    assert result.commit_score == 17               # 복구 불가 필드는 default
    assert result.ai_score == 18                   # 정상 필드 보존 (전량 폐기 아님)
    assert result.test_score == 9                  # 정상 필드 보존
    assert result.summary == "great review"        # 🔴 feedback 보존 (이전엔 _default_result 로 폐기)
    assert result.security_feedback == "no issues"
    assert "add tests" in result.suggestions


def test_parse_response_infinity_marked_parse_error_preserves():
    """#24: direction_score=Infinity(int(inf) OverflowError) → 전량 폐기/api_error 아닌 parse_error + 보존."""
    text = '{"commit_message_score": 18, "direction_score": Infinity, "test_score": 9, "summary": "ok"}'
    result = _parse_response(text)
    assert result.status == "parse_error"
    assert result.commit_score == 18    # 보존
    assert result.ai_score == 17        # Infinity → default
    assert result.test_score == 9       # 보존
    assert result.summary == "ok"       # feedback 보존


def test_parse_response_non_dict_payload_returns_parse_error():
    """#24: JSON 이 유효해도 비-dict(array/scalar) 페이로드는 parse_error (data.get AttributeError 방어)."""
    # _extract_json_payload 는 {} 구간을 찾지만, 중괄호 없는 순수 배열/스칼라는 그대로 통과 가능
    assert _parse_response("[1, 2, 3]").status == "parse_error"
    assert _parse_response("42").status == "parse_error"


# ──────────────────────────────────────────────────────────────────────────
# _default_result — status enum 정확성
# ──────────────────────────────────────────────────────────────────────────


def test_default_result_carries_status_field():
    """_default_result(reason) 의 status 필드가 reason 그대로."""
    assert _default_result("api_error").status == "api_error"
    assert _default_result("no_api_key").status == "no_api_key"
    assert _default_result("empty_diff").status == "empty_diff"
    assert _default_result("parse_error").status == "parse_error"


def test_default_result_default_reason_is_no_api_key():
    """기본값 호출 시 status='no_api_key'."""
    assert _default_result().status == "no_api_key"


def test_default_result_neutral_scores():
    """모든 default 결과가 동일한 중립 점수 (commit=17, ai=17, test=7)."""
    for reason in ("no_api_key", "empty_diff", "api_error", "parse_error"):
        result = _default_result(reason)
        assert result.commit_score == 17
        assert result.ai_score == 17
        assert result.test_score == 7
        # summary 는 빈 문자열 — 발신 시 status 기반 현지화 (사이클 155). status 가 사유 추적.
        # summary is empty; notifiers localize via status (Cycle 155). status carries the reason.
        assert result.summary == ""
        assert result.status == reason


# ──────────────────────────────────────────────────────────────────────────
# 회귀 방지 — Phase H PR-1A: anthropic.AsyncAnthropic timeout 명시 전달
# Regression guard — Phase H PR-1A: AsyncAnthropic timeout kwarg passed
# ──────────────────────────────────────────────────────────────────────────


async def test_review_code_passes_explicit_timeout_to_anthropic_client():
    """Anthropic SDK hang 방어 — AsyncAnthropic 인스턴스화 시 timeout 명시.

    SDK 기본 timeout=600초 — Claude API hang 시 BackgroundTask 슬롯 10분
    점유 → 다른 webhook 분석 큐잉 정체. 명시적 timeout 으로 차단.
    """
    response_obj = MagicMock()
    response_obj.content = [MagicMock(text='{"summary": "ok"}')]
    response_obj.usage = MagicMock(input_tokens=10, output_tokens=20)
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(return_value=response_obj)

    captured_kwargs = {}

    def _capture_init(*args, **kwargs):
        captured_kwargs.update(kwargs)
        return fake_client

    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", side_effect=_capture_init):
        await review_code("sk-test", "feat: x", [("a.py", "+ x = 1")])

    assert "timeout" in captured_kwargs, "AsyncAnthropic 인스턴스화에 timeout 인자 필수"
    timeout_val = captured_kwargs["timeout"]
    assert isinstance(timeout_val, (int, float))
    assert 0 < timeout_val <= 120  # SDK 600초 default 보다 훨씬 짧아야 함


async def test_review_code_passes_explicit_max_retries_to_anthropic_client():
    """Anthropic SDK 5xx/timeout 재시도 정책 명시 — Phase H PR-1B-1 회귀 가드.

    SDK 기본 max_retries=2 (현재 동작 중이지만 명시되지 않음). SDK 업그레이드
    시 default 변경되면 운영 영향 — 명시적 인자로 면역 + 미래 검증 가능.
    """
    response_obj = MagicMock()
    response_obj.content = [MagicMock(text='{"summary": "ok"}')]
    response_obj.usage = MagicMock(input_tokens=10, output_tokens=20)
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(return_value=response_obj)

    captured_kwargs = {}

    def _capture_init(*args, **kwargs):
        captured_kwargs.update(kwargs)
        return fake_client

    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", side_effect=_capture_init):
        await review_code("sk-test", "feat: x", [("a.py", "+ x = 1")])

    assert "max_retries" in captured_kwargs, "AsyncAnthropic 인스턴스화에 max_retries 명시 필수"
    retries = captured_kwargs["max_retries"]
    assert isinstance(retries, int)
    assert 1 <= retries <= 5  # 합리적 범위 (무한 재시도 차단)


# ── Phase 2 a-B (사이클 74) — Multi-block 인프라 회귀 가드 ──
def test_build_review_blocks_returns_three_tuple():
    """신규 helper = (lang_guides_block, user_prompt, languages) 3-튜플 반환."""
    from src.analyzer.pure.review_prompt import build_review_blocks
    result = build_review_blocks(
        "fix bug", [("src/foo.py", "+def f():\n+    pass")],
    )
    assert len(result) == 3
    lang_block, user_prompt, langs = result
    assert isinstance(lang_block, str)
    assert isinstance(user_prompt, str)
    assert "python" in langs


def test_build_review_blocks_separates_lang_guides_from_user():
    """lang_guides 가 system block 으로 분리 — user_prompt 안 inline X.

    Phase 4 PR-12 (사이클 84) — lang_guides header 영문 통일 ("## Per-language review criteria").
    Phase 4 PR-12 (Cycle 84) — lang_guides header unified to English.
    """
    from src.analyzer.pure.review_prompt import build_review_blocks
    lang_block, user_prompt, _ = build_review_blocks(
        "fix bug", [("src/foo.py", "+def f():\n+    pass")],
    )
    if lang_block:  # 언어 감지 시
        assert "## Per-language review criteria" in lang_block
        assert "## Per-language review criteria" not in user_prompt


def test_build_review_prompt_backwards_compat_unchanged():
    """기존 build_review_prompt 시그니처 + 반환 형식 100% 보존 (호출자 영향 0).

    Phase 4 PR-12 (사이클 84) — lang_guides header 영문 통일.
    """
    from src.analyzer.pure.review_prompt import build_review_prompt
    user_prompt, langs = build_review_prompt(
        "fix bug", [("src/foo.py", "+def f():\n+    pass")],
    )
    assert isinstance(user_prompt, str)
    assert isinstance(langs, list)
    # lang_guides 가 user_prompt 안 inline 보존 (multi-block 미적용)
    if "python" in langs:
        # 단일 언어 시 ## Per-language review criteria inline
        assert "## Per-language review criteria" in user_prompt or "(none)" not in user_prompt


async def test_review_code_closes_anthropic_client():
    """review_code 가 호출 후 AsyncAnthropic httpx 풀을 닫는지 검증 — FD 누수 차단 회귀 가드 (WBS P1).

    finally 가 성공/에러 양 경로에서 aclose_anthropic_client 호출 → 풀 해제. 에러 경로로 검증.
    """
    fake_client = MagicMock()
    fake_client.messages = MagicMock()
    fake_client.messages.create = AsyncMock(side_effect=httpx.ConnectError("boom"))
    # 🔴 실 SDK 의 종료 메서드는 `close` 다 — 더블이 `aclose` 를 쓰면 헬퍼가 실물 앞에서
    #    no-op 여도 이 테스트는 초록이었다. 이름을 실물에 맞춘다.
    #    The real SDK closes via `close`; an `aclose` double kept this green while the helper
    #    was a no-op against the real client.
    fake_client.close = AsyncMock()
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client):
        await review_code("sk-test", "feat: x", [("app.py", "+ x = 1")])
    fake_client.close.assert_awaited_once()


# ──────────────────────────────────────────────────────────────────────────
# 🔴 출력 토큰 절단 봉인 — max_tokens 상향 + stop_reason="max_tokens" 감지
# 🔴 Output-token truncation seal — raise max_tokens + detect stop_reason="max_tokens"
#
# 근본 사고: max_tokens=1500 이 한국어 리뷰 JSON(점수 + 5 feedback + file_feedbacks,
# 실측 ~2660 토큰)을 잘라 stop_reason=max_tokens → 불완전 JSON → parse_error 로 출시
# 이래 ~80% AI 리뷰 실패. 운영 DB + 실제 API 재현으로 확정 (2026-06-18).
# Root incident: max_tokens=1500 truncated Korean review JSON (~2660 tokens measured),
# yielding stop_reason=max_tokens → broken JSON → parse_error ~80% since launch.
# ──────────────────────────────────────────────────────────────────────────

_FULL_REVIEW_JSON = json.dumps({
    "commit_message_score": 15, "direction_score": 18, "test_score": 9,
    "summary": "ok", "suggestions": [],
    "commit_message_feedback": "", "code_quality_feedback": "",
    "security_feedback": "", "direction_feedback": "", "test_feedback": "",
    "file_feedbacks": [],
})


async def test_review_code_passes_sufficient_max_tokens_to_create(monkeypatch):
    """🔴 회귀 가드 — messages.create 의 기본 max_tokens 가 충분히 커야 함 (1500 절단 사고 재발 방지).

    max_tokens=1500 은 한국어 리뷰 JSON(~2660 토큰)을 잘라 stop_reason=max_tokens →
    불완전 JSON → parse_error 로 출시 이래 ~80% 실패. 기본값으로 복귀하면 본 테스트 fail.
    🔴 ambient CLAUDE_REVIEW_MAX_TOKENS(ge=1 허용)에 독립적이도록 `Settings` 의 기본값을 읽어 고정.
    Regression guard: pin the declared default so a valid low env override cannot fail the suite.
    """
    default = Settings.model_fields["claude_review_max_tokens"].default
    monkeypatch.setattr("src.analyzer.io.ai_review.settings.claude_review_max_tokens", default)
    response_obj = MagicMock()
    response_obj.content = [MagicMock(text=_FULL_REVIEW_JSON)]
    response_obj.usage = MagicMock(input_tokens=10, output_tokens=20)
    response_obj.stop_reason = "end_turn"
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(return_value=response_obj)
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client):
        await review_code("sk-test", "feat: x", [("a.py", "+ x = 1")])
    create_kwargs = fake_client.messages.create.call_args.kwargs
    assert "max_tokens" in create_kwargs
    assert create_kwargs["max_tokens"] == default >= 4096, (
        "max_tokens 가 작으면 리뷰 응답 절단 → parse_error 재발 (실측 필요량 ~2660)"
    )


async def test_review_code_marks_truncated_on_max_tokens_stop_reason():
    """🔴 stop_reason='max_tokens'(출력 절단) → result.truncated=True (부분 응답 점수 신뢰 불가).

    출력이 잘리면 대부분 parse_error 지만, 운좋게 유효 JSON(success)이어도 부분 응답이라
    점수 인플레 위험 → truncated 마커로 auto-merge/approve 차단(C22 입력 절단과 대칭).
    Output truncation: even a parsable partial response is unreliable → mark truncated.
    """
    response_obj = MagicMock()
    response_obj.content = [MagicMock(text=_FULL_REVIEW_JSON)]
    response_obj.usage = MagicMock(input_tokens=10, output_tokens=20)
    response_obj.stop_reason = "max_tokens"
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(return_value=response_obj)
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client):
        result = await review_code("sk-test", "feat: x", [("a.py", "+ x = 1")])
    assert result.status == "success"
    assert result.truncated is True


async def test_review_code_no_truncation_marker_on_normal_stop():
    """stop_reason='end_turn' + 작은 diff → result.truncated=False (정상 회귀 가드).

    정상 완료 응답에 truncated 마커가 잘못 붙으면 모든 리뷰가 auto-merge 차단됨 → 보존 가드.
    """
    response_obj = MagicMock()
    response_obj.content = [MagicMock(text=_FULL_REVIEW_JSON)]
    response_obj.usage = MagicMock(input_tokens=10, output_tokens=20)
    response_obj.stop_reason = "end_turn"
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(return_value=response_obj)
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client):
        result = await review_code("sk-test", "feat: x", [("a.py", "+ x = 1")])
    assert result.status == "success"
    assert result.truncated is False


async def test_review_code_max_tokens_configurable_via_settings(monkeypatch):
    """🔴 max_tokens 는 settings.claude_review_max_tokens 에서 가져옴.

    claude-3-haiku/opus(출력 한도 4096)를 CLAUDE_REVIEW_MODEL/repo override 로 선택하면 기본값 일괄
    적용 시 Anthropic 이 400 거부 → api_error(1500 일 땐 작동하던 모델 회귀). env 로 낮춰 대응.
    Configurable so low-output-limit models (e.g. claude-3-haiku/opus=4096) still work.
    """
    monkeypatch.setattr("src.analyzer.io.ai_review.settings.claude_review_max_tokens", 4096)
    response_obj = MagicMock()
    response_obj.content = [MagicMock(text=_FULL_REVIEW_JSON)]
    response_obj.usage = MagicMock(input_tokens=10, output_tokens=20)
    response_obj.stop_reason = "end_turn"
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(return_value=response_obj)
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client):
        await review_code("sk-test", "feat: x", [("a.py", "+ x = 1")])
    create_kwargs = fake_client.messages.create.call_args.kwargs
    assert create_kwargs["max_tokens"] == 4096


# ---------------------------------------------------------------------------
# duration_ms — 지연 계측 관측자 (2026-08-12, Grok claim-review 019ff38f 지적)
#
# 🔴 이 축에는 단언이 **0건**이었다. mock 이 `**kwargs` 를 전부 삼키므로 `duration_ms` 가
#    빠져도 기존 테스트는 전건 green 이다. 계획서는 pylint E1125 를 *"지연 계측이 조용히
#    누락 중"* 이라 적었는데 그것은 거짓(오탐)이었고 — 진짜 문제는 **관측자가 없다**는 것이다.
# The metric had zero assertions; a mock swallowing **kwargs hides its absence entirely.
# ---------------------------------------------------------------------------

async def test_duration_ms_is_logged_on_success_path():
    """성공 경로가 `duration_ms` 를 **수치로** 넘기는가."""
    response_obj = MagicMock()
    response_obj.content = [MagicMock(text=json.dumps({
        "commit_message_score": 18, "direction_score": 17, "test_score": 8,
        "summary": "ok", "suggestions": [],
        "commit_message_feedback": "", "code_quality_feedback": "",
        "security_feedback": "", "direction_feedback": "", "test_feedback": "",
        "file_feedbacks": [],
    }))]
    response_obj.usage = MagicMock(
        input_tokens=10, output_tokens=20,
        cache_read_input_tokens=0, cache_creation_input_tokens=0,
    )
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(return_value=response_obj)
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client), \
         patch("src.analyzer.io.ai_review.log_claude_api_call") as mock_log:
        await review_code("sk-test", "feat: t", [("a.py", "+ x = 1")])
    kwargs = mock_log.call_args.kwargs
    assert "duration_ms" in kwargs, "성공 경로에서 duration_ms 가 누락됐다"
    assert isinstance(kwargs["duration_ms"], (int, float))
    assert kwargs["duration_ms"] >= 0


async def test_duration_ms_is_logged_on_error_path():
    """예외 경로도 `duration_ms` 를 넘기는가 (finally 가 항상 채운다)."""
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(side_effect=httpx.ConnectError("net"))
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client), \
         patch("src.analyzer.io.ai_review.log_claude_api_call") as mock_log:
        await review_code("sk-test", "feat: t", [("a.py", "+ x = 1")])
    kwargs = mock_log.call_args.kwargs
    assert "duration_ms" in kwargs, "예외 경로에서 duration_ms 가 누락됐다"
    assert isinstance(kwargs["duration_ms"], (int, float))
    assert kwargs["duration_ms"] >= 0


async def test_duration_ms_reflects_real_elapsed_time():
    """🔴 **의미 축** — 상수 0 을 넣어도 위 두 단언은 통과한다. 실제로 흐른 시간을 재는가.

    API 호출을 인위적으로 지연시키고 그 지연이 계측에 반영되는지 본다.
    Assert the value tracks real elapsed time; a hardcoded 0 would pass the checks above.
    """
    import asyncio  # pylint: disable=import-outside-toplevel

    async def _slow(*_args, **_kwargs):
        await asyncio.sleep(0.1)  # 문턱(40ms)보다 타이머 해상도(Windows 약 16ms)만큼 넉넉히
        raise httpx.ConnectError("net")

    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(side_effect=_slow)
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client), \
         patch("src.analyzer.io.ai_review.log_claude_api_call") as mock_log:
        await review_code("sk-test", "feat: t", [("a.py", "+ x = 1")])
    elapsed = mock_log.call_args.kwargs["duration_ms"]
    assert elapsed >= 40, f"100ms 지연이 계측에 반영되지 않았다: {elapsed}ms"


async def test_duration_ms_is_logged_even_on_cancellation():
    """🔴 `finally` 의 setdefault 가 존재하는 **유일한 이유** — `BaseException` 경로.

    성공 경로는 `_log.update`(:174)가, `except Exception` 경로는 `:209` 가 먼저 채우므로
    finally 의 setdefault 는 그 둘에서 **no-op** 이다. 실제로 그것이 값을 만드는 것은
    `asyncio.CancelledError` 처럼 `Exception` 하위가 **아닌** 예외뿐이다(Grok `019ff38f`).
    이 테스트가 없을 때 뮤테이션 MD3(그 setdefault 를 0 으로 고정)가 green 이었다 —
    즉 취소된 호출의 지연이 조용히 0 으로 기록돼도 아무도 몰랐다.
    The finally-setdefault only ever fires on BaseException; without this test it was unobserved.
    """
    import asyncio  # pylint: disable=import-outside-toplevel

    import pytest as _pytest  # pylint: disable=import-outside-toplevel

    async def _slow_cancel(*_args, **_kwargs):
        await asyncio.sleep(0.1)  # 문턱(40ms)보다 타이머 해상도(Windows 약 16ms)만큼 넉넉히
        raise asyncio.CancelledError()

    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(side_effect=_slow_cancel)
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client), \
         patch("src.analyzer.io.ai_review.log_claude_api_call") as mock_log:
        with _pytest.raises(asyncio.CancelledError):
            await review_code("sk-test", "feat: t", [("a.py", "+ x = 1")])
    mock_log.assert_called_once()
    elapsed = mock_log.call_args.kwargs["duration_ms"]
    assert elapsed >= 40, f"취소 경로의 지연이 계측되지 않았다: {elapsed}ms"


def test_log_call_passes_duration_ms_explicitly():
    """🔴 **구조 축** — 호출부가 `duration_ms=` 를 **명시 키워드로** 넘기는가.

    위 4축은 값의 *행동*을 보는데, 그 행동은 `**_log` 로 넘기든 명시로 넘기든 동일하다
    (이 변경은 의도적으로 동작 보존이다). 그래서 CI 역-뮤테이션 게이트가 *"이 PR 의 테스트가
    이 PR 의 변경을 관측하지 않는다"* 고 정확히 지적했다 — 되돌려도 43건이 green 이었다.
    이 단언이 그 축을 관측한다: `**_log` 로 되돌리면 키워드가 사라져 red 다.
    Structural axis: the refactor is behavior-preserving, so only the call shape observes it.
    """
    import ast  # pylint: disable=import-outside-toplevel
    from pathlib import Path  # pylint: disable=import-outside-toplevel

    src = Path(__file__).resolve().parents[4] / "src" / "analyzer" / "io" / "ai_review.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "log_claude_api_call"
    ]
    assert calls, "log_claude_api_call 호출이 사라졌다 — 비용 로그 자체가 없어졌는지 확인"
    for call in calls:
        names = {kw.arg for kw in call.keywords if kw.arg is not None}
        assert "duration_ms" in names, (
            "duration_ms 가 명시 키워드로 전달되지 않는다 — `**_log` 안에 숨으면 필수 인자가 "
            "정적으로 보이지 않아 pylint E1125 가 재발한다"
        )


# ══════════════════════════════════════════════════════════════════════════
# api_error 안쪽을 구별한다 (#1446)
#
# 🔴 이슈는 「실패 원인이 분석 행에 없다」고 했으나 실측은 그것을 정정했다:
#    `ai_review_status` 는 6337/6466 행에 이미 있다(운영 DB). 남은 공백은
#    **`api_error` 안쪽이 무엇인가** 뿐이다 — 그리고 그 클래스는
#    `src/shared/anthropic_caching.py:62-71` 이 적어 둔 대로 **벤더 실패와
#    우리 코드 버그를 같은 라벨로 덮는다**. 실측 뒷받침: 리뷰 경로의
#    `claude_api_calls.error_type` 에 `JSONDecodeError` 3건이 있는데, 이는
#    파싱 실패가 `_parse_response` 가드를 빠져나가 `api_error` 로 **오분류된**
#    것이다. 143건 중 117건(82%)이 2026-05-19 하루인데 그날이 장애였는지
#    배포 버그였는지 지금은 구별할 수 없다.
#
# 🔴 이 PR 은 **기록만** 한다. status **값** 재분류는 하지 않는다 —
#    값 소비자가 6곳이고 그중 하나가 i18n 배너(analysis_detail.html:589-591)라
#    사람이 눈으로 봐야 하는 축이다. 별도 이슈로 분리했다.
# ══════════════════════════════════════════════════════════════════════════


def _vendor_error(message, status_code):
    """🔴 **실제** anthropic 예외를 만든다 — 더블이 아니다 (Grok claim-review `01a01997`).

    구현이 `isinstance(exc, anthropic.APIStatusError)` 로 좁혀졌으므로, `.status_code`
    만 가진 더블은 (의도대로) 코드를 못 채운다. 완료 판정을 진짜로 재려면 SDK 가
    400/529 에 실제로 매핑하는 클래스를 써야 한다 — SDK 를 올려 매핑이 바뀌면
    이 테스트가 red 가 된다. 그것이 여기서 원하는 신호다.
    """
    # 🔴 top-level 미노출 — `anthropic.OverloadedError` 는 없다(0.94.0 실측).
    #    `_exceptions` 경유가 유일한 경로다.
    from anthropic import _exceptions  # pylint: disable=import-outside-toplevel

    cls = {
        400: _exceptions.BadRequestError,
        401: _exceptions.AuthenticationError,
        529: _exceptions.OverloadedError,
    }[status_code]
    response = httpx.Response(
        status_code,
        request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"),
    )
    return cls(message, response=response, body=None)


async def _review_raising(exc):
    """주어진 예외를 던지는 클라이언트로 review_code 를 돌린다."""
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(side_effect=exc)
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", return_value=fake_client):
        return await review_code("sk-test", "feat: test", [("app.py", "+ x = 1")])


class TestApiErrorCarriesItsCause:
    """`api_error` 로 폴백한 이유가 결과에 남는가."""

    async def test_exception_class_name_is_recorded(self):
        """예외 클래스명이 남는다 — 이것이 「벤더인가 우리 코드인가」의 축이다."""
        result = await _review_raising(httpx.ConnectError("DNS lookup failed"))
        assert result.status == "api_error"
        assert result.error_type == "ConnectError"

    async def test_attribute_error_is_recorded_as_itself_not_as_a_vendor_failure(self):
        """🔴 코드 버그가 벤더 실패와 구별된다 — 이 PR 의 존재 이유.

        `anthropic_caching.py:62-71` 이 명시한 실패 모드: 응답 블록 배열의 첫
        블록이 text 가 아니면 `AttributeError` 가 나고 4곳 전부 `except Exception`
        안이라 **조용히 `api_error` 로 삼켜진다**. status 는 여전히 `api_error`
        이지만(이 PR 은 재분류하지 않는다) 이제 원인이 남는다.
        """
        result = await _review_raising(AttributeError("'ThinkingBlock' object has no attribute 'text'"))
        assert result.status == "api_error"
        assert result.error_type == "AttributeError"

    async def test_400_and_529_land_as_different_values(self):
        """🔴 이슈 #1446 의 완료 판정 그 자체.

        anthropic 0.94.0 `_make_status_error`: 400→BadRequestError,
        529→OverloadedError. 클래스명과 상태코드 **둘 다** 달라야 한다.
        """
        bad = await _review_raising(_vendor_error("bad request", 400))
        overloaded = await _review_raising(_vendor_error("overloaded", 529))

        assert bad.error_status_code == 400
        assert overloaded.error_status_code == 529
        assert bad.error_status_code != overloaded.error_status_code

    async def test_timeout_has_no_status_code_but_still_names_its_class(self):
        """상태코드가 없는 실패 모드 — 클래스명 축은 살아 있어야 한다.

        타임아웃·연결오류는 HTTP 응답이 없어 `status_code` 가 없다. 그때
        `None` 으로 조용히 비는 것이 아니라 **클래스명이 답을 준다**.
        """
        result = await _review_raising(httpx.TimeoutException("read timeout"))
        assert result.error_type == "TimeoutException"
        assert result.error_status_code is None

    async def test_a_foreign_exception_cannot_forge_a_vendor_status_code(self):
        """🔴 우리 쪽 오류가 벤더 상태코드로 위장하지 못한다 (Grok claim-review `01a01997`).

        초판은 `getattr(exc, "status_code", None)` 이었다. 그러면 `.status_code` 를
        가진 **아무 예외**나 값을 채운다 — Starlette `HTTPException`, 사내 HTTP 래퍼,
        커스텀 오류 전부. 코드만 보는 관측자(대시보드·집계)는 우리 버그를 벤더 429 로
        읽는다. 이 PR 의 목적이 「벤더인가 우리 코드인가」를 가르는 것인데 정확히
        그 축을 거짓말하게 만든다.

        🔴 이 테스트가 없으면 `isinstance` 를 `getattr` 로 되돌려도 스위트가 전부
        초록이다(실측: 뮤테이션 M5 생존). 좁힌 것을 아무도 안 재고 있었다.
        """
        class _ForeignHttpError(Exception):
            """벤더가 아닌 오류인데 `.status_code` 를 갖는다 (Starlette HTTPException 형)."""

            status_code = 429

        result = await _review_raising(_ForeignHttpError("our own wrapper blew up"))

        assert result.status == "api_error"
        assert result.error_type == "_ForeignHttpError", "클래스명 축은 살아 있어야 한다"
        assert result.error_status_code is None, (
            "벤더가 아닌 예외가 상태코드를 채웠다 — 우리 버그가 벤더 429 로 위장한다"
        )

    async def test_exception_message_is_never_stored(self):
        """🔴 금지선 — 예외 **본문**은 저장하지 않는다.

        anthropic 오류 본문은 요청 내용을 되비춘다. diff 조각·자격증명이
        `analyses.result` 로 새면 그 JSON 은 대시보드·알림으로 그대로 흐른다.
        클래스명과 상태코드는 「무엇이 실패했나」를 답하고 본문은 답하지 않는다.
        (#1445 의 「지문이지 본문이 아니다」와 같은 선.)
        """
        secret = "sk-ant-api03-LEAKED-SECRET-VALUE"
        result = await _review_raising(_vendor_error(f"auth failed for {secret}", 401))

        for name, value in vars(result).items():
            assert secret not in str(value), f"필드 {name} 에 예외 본문이 새어 나왔다"



    async def test_exception_message_never_reaches_the_stored_dict(self):
        """🔴 시크릿 검사를 **저장되는 것**까지 넓힌다 (Grok claim-review `01a01997`).

        위 테스트는 `vars(result)` 만 훑는다 — 결과 객체는 깨끗한데 직렬화 단계가
        본문을 실으면 못 잡는다. DB 로 가는 것은 `build_analysis_result_dict` 의
        반환값(`analyses.result`)이므로 **그것**을 훑어야 관측이 닫힌다.
        """
        from src.worker.pipeline import (  # pylint: disable=import-outside-toplevel
            build_analysis_result_dict,
        )

        secret = "sk-ant-api03-LEAKED-SECRET-VALUE"
        result = await _review_raising(_vendor_error(f"auth failed for {secret}", 401))

        stored = build_analysis_result_dict(
            ai_review=result,
            score_result=SimpleNamespace(total=44, grade="D", breakdown={}),
            analysis_results=[],
            source="push",
        )
        assert secret not in json.dumps(stored, default=str), (
            "예외 본문이 analyses.result 로 새어 나왔다 — 대시보드·알림까지 그대로 흐른다"
        )
        # 대조군 — 이 경로가 실제로 실패를 담고 있어야 위 단언이 공허하지 않다.
        assert stored["ai_review_error_type"] == "AuthenticationError"
        assert stored["ai_review_error_status_code"] == 401


class TestNonErrorPathsCarryNoCause:
    """🔴 대조군 — 실패가 아닌 폴백에는 원인 필드가 붙지 않는다.

    이 축이 없으면 「모든 경로에 상수를 채우는」 구현이 위 테스트를 전부
    통과시킨다. 그러면 `error_type` 이 있다는 사실이 아무것도 뜻하지 않는다.
    """

    async def test_success_has_no_error_fields(self):
        payload = json.dumps({
            "commit_message_score": 18, "direction_score": 19, "test_score": 8,
            "summary": "ok", "suggestions": [],
        })
        result = _parse_response(payload)
        assert result.status == "success"
        assert result.error_type is None
        assert result.error_status_code is None

    async def test_disabled_has_no_error_fields(self):
        result = await review_code("sk-test", "m", [("a.py", "+1")], enabled=False)
        assert result.status == "disabled"
        assert result.error_type is None
        assert result.error_status_code is None

    async def test_empty_diff_has_no_error_fields(self):
        result = await review_code("sk-test", "m", [])
        assert result.status == "empty_diff"
        assert result.error_type is None
        assert result.error_status_code is None


class TestTheGapIsDeliberate:
    """🔴 `None` 은 「AI 실패가 없었다」를 뜻하지 **않는다** (Grok claim-review `01a01997`).

    `ai_review_error_type` 이라는 이름과 「항상 나오는 키」는 다음 독자에게
    *"이것이 AI 오류 분류기"* 라고 가르친다. 그러나 `parse_error` 는 실패인데도
    `None` 이다 — 이 PR 이 `api_error` 안쪽만 겨냥했기 때문이다.

    다음 독자는 이 구멍을 「버그」로 읽고 모든 경로를 채우려 할 것이다.
    그 순간 이 테스트가 red 가 되고, 왜 비워 뒀는지를 읽게 된다:
    **status 값 소비자가 6곳**이고 그중 하나가 i18n 배너
    (`src/templates/analysis_detail.html:589-591`)라 사람이 눈으로 봐야 한다.
    분류 자체는 별도 이슈다.
    """

    async def test_parse_error_carries_no_cause_by_design(self):
        result = _parse_response("this is not json at all")
        assert result.status == "parse_error"
        assert result.error_type is None, (
            "parse_error 에 원인을 채웠다면 그것은 이 PR 의 범위가 아니다 — "
            "status 값 재분류는 소비자 6곳(i18n 배너 포함)을 건드린다. 별도 이슈로 낼 것."
        )


# ══════════════════════════════════════════════════════════════════════════
# 타임아웃·재시도 값은 **운영 실측**에서 나왔다 (2026-08-21)
#
# 기존 가드 두 개는 「인자가 존재하는가」와 「범위 안인가」만 본다. 그래서 60 → 90
# 이든 90 → 15 든 통과한다. 아래는 **값 자체**를 실측 근거와 함께 못박는다.
#
# 실측(claude_api_calls 847 시도):
#   · 단일 시도 790건 — p50 38.7s · p95 55.7s · **max 59.7s**
#     max 가 상한 바로 아래인 것은 여유가 아니라 **분포가 잘렸다**는 뜻이다.
#   · 60s 상한에 걸린 것 48 / 847 (5.7%) — 36건은 재시도로 회복(p50 117s),
#     **12건은 3회를 전부 소진하고 실패**(전부 ~180s).
#   · 지연은 **출력 토큰에 거의 선형** — <1500 out p50 21.5s / 3000+ out p50 56.8s.
#
# 🔴 그래서 재시도를 늘리는 것은 해법이 아니다 — 재시도는 **긴 생성을 처음부터
#    다시** 시작하므로 같은 벽에 다시 부딪힌다. 12건이 그 증거다.
# ══════════════════════════════════════════════════════════════════════════


async def _capture_client_kwargs() -> dict:
    """`AsyncAnthropic(...)` 에 실제로 넘어간 kwargs."""
    response_obj = MagicMock()
    response_obj.content = [MagicMock(text='{"summary": "ok"}')]
    response_obj.usage = MagicMock(input_tokens=10, output_tokens=20)
    fake_client = MagicMock()
    fake_client.messages.create = AsyncMock(return_value=response_obj)
    captured: dict = {}

    def _init(*_args, **kwargs):
        captured.update(kwargs)
        return fake_client

    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic", side_effect=_init):
        await review_code("sk-test", "feat: x", [("a.py", "+ x = 1")])
    return captured


class TestTimeoutIsSetFromMeasuredLatency:
    """상한이 실측 분포를 덮는가."""

    async def test_timeout_exceeds_the_slowest_measured_single_attempt(self):
        """🔴 단일 시도 max 가 **59.7s** 였다 — 60s 는 그 위에 여유가 없었다.

        3000+ 출력 구간의 p50 이 56.8s 이므로, 잘리지 않으면 그 구간도 대개
        50~70s 에 끝난다. 상한은 그것을 덮어야 한다.
        """
        timeout = (await _capture_client_kwargs())["timeout"]

        assert timeout >= 75, (
            f"timeout={timeout}s — 실측 단일시도 max 59.7s · 3000+ 출력 p50 56.8s 를 "
            "덮지 못한다. 상한에 걸린 48/847(5.7%) 이 그대로 남는다."
        )

    async def test_timeout_is_not_so_large_that_a_stuck_call_holds_the_slot(self):
        """🔴 반대 방향 — 너무 크면 실패 건이 슬롯을 오래 점유한다.

        이 파이프라인은 in-process BackgroundTask 이고 Railway 재배포가 SIGTERM 을
        보낸다. 실패 1건이 차지하는 최악 시간 = timeout × (max_retries + 1)
        + max_retries × Retry-After 상한. SDK ≥1.6 은 그 대기를 스스로 묶지 않으므로(#1690)
        상한은 **실제로 넘어간 미들웨어**에서 읽는다 — 없으면 대기가 무한이다.
        """
        kw = await _capture_client_kwargs()
        caps = [m.retry_after_cap for m in kw.get("middleware") or () if hasattr(m, "retry_after_cap")]
        assert len(caps) == 1, f"Retry-After 상한 미들웨어가 없다 — 재시도 대기가 무한이다: {kw.get('middleware')}"
        worst_case = kw["timeout"] * (kw["max_retries"] + 1) + kw["max_retries"] * caps[0]

        assert worst_case <= 240, (
            f"최악 {worst_case}s — 실패 1건이 슬롯을 4분 넘게 점유한다. "
            "SIGTERM 창이 넓어져 분석이 조용히 증발한다(analysis_attempts 가 그 탐지 수단)."
        )


class TestRetriesDoNotRestartLongGenerations:
    """재시도가 긴 생성 문제의 해법이 아니라는 판단을 고정한다."""

    async def test_retries_are_minimal(self):
        """🔴 실측: 3회를 전부 소진하고 실패한 것이 12건, 2번째 재시도까지 간 것이 7건.

        지연 원인이 **출력 길이**이므로 재시도는 같은 벽에 다시 부딪힌다.
        일시적 5xx·연결 오류에는 1회면 충분하다.
        """
        retries = (await _capture_client_kwargs())["max_retries"]

        assert retries <= 1, (
            f"max_retries={retries} — 재시도는 생성을 처음부터 다시 시작한다. "
            "긴 출력이 원인일 때 횟수를 늘리면 대기만 길어진다(실측 12건이 ~180s 소진)."
        )
        assert retries >= 1, "0 이면 일시적 5xx·연결 오류에 회복 기회가 없다"
