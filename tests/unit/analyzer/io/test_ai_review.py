# tests/test_ai_review.py
import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from src.analyzer.io.ai_review import (
    AiReviewResult, review_code, _parse_response, _default_result, _extract_test_score
)


async def test_empty_api_key_returns_default():
    result = await review_code("", "feat: test", [("test.py", "+ x = 1")])
    assert isinstance(result, AiReviewResult)
    assert result.commit_score == 17
    assert result.ai_score == 17
    assert result.test_score == 7


async def test_empty_patches_returns_default():
    result = await review_code("sk-key", "feat: test", [])
    assert result.commit_score == 17
    assert result.test_score == 7


def test_parse_response_valid_json():
    text = json.dumps({
        "commit_message_score": 18, "direction_score": 16,
        "test_score": 8, "summary": "Good refactoring",
        "suggestions": ["Add type hints"],
        "commit_message_feedback": "커밋 메시지가 명확합니다",
        "code_quality_feedback": "코드 품질이 우수합니다",
        "security_feedback": "보안 이슈 없음",
        "direction_feedback": "설계 방향이 적절합니다",
        "test_feedback": "테스트가 부분적으로 포함",
        "file_feedbacks": [{"file": "app.py", "issues": ["라인 10: 변수명 개선 필요"]}],
    })
    result = _parse_response(text)
    assert result.commit_score == 18
    assert result.ai_score == 16
    assert result.test_score == 8
    assert result.summary == "Good refactoring"
    assert "Add type hints" in result.suggestions
    assert result.commit_message_feedback == "커밋 메시지가 명확합니다"
    assert result.test_feedback == "테스트가 부분적으로 포함"
    assert len(result.file_feedbacks) == 1


def test_parse_response_clamps_above_max():
    text = '{"commit_message_score": 99, "direction_score": 99, "test_score": 15, "summary": "", "suggestions": []}'
    result = _parse_response(text)
    assert result.commit_score == 20
    assert result.ai_score == 20
    assert result.test_score == 10


def test_parse_response_clamps_below_min():
    text = '{"commit_message_score": -5, "direction_score": -3, "test_score": -1, "summary": "", "suggestions": []}'
    result = _parse_response(text)
    assert result.commit_score == 0
    assert result.ai_score == 0
    assert result.test_score == 0


def test_parse_response_present_null_string_fields_not_literal_none():
    """🔴 present-null 문자열 필드는 리터럴 "None" 이 아니라 "" 로 정규화된다 (종합감사 P2).

    LLM 이 `"summary": null` 같은 유효-JSON 을 emit 하면 `str(data.get("summary", ""))` 는
    default(키 부재 전용)를 적용하지 않아 `str(None)` = "None" 이 되어 발신 채널(요약·피드백)에
    리터럴 "None" 이 노출됐다. `str(data.get(k) or "")` 로 coerce.
    A present-null value must become "" (not the literal "None") in outbound summary/feedback.
    """
    text = json.dumps({
        "commit_message_score": 15, "direction_score": 16, "test_score": 8,
        "summary": None, "suggestions": None,
        "commit_message_feedback": None, "code_quality_feedback": None,
        "security_feedback": None, "direction_feedback": None, "test_feedback": None,
    })
    result = _parse_response(text)
    assert result.summary == ""
    assert result.commit_message_feedback == ""
    assert result.security_feedback == ""
    assert result.suggestions == []
    combined = (
        result.summary + result.commit_message_feedback + result.code_quality_feedback
        + result.security_feedback + result.direction_feedback + result.test_feedback
    )
    assert "None" not in combined, f"리터럴 'None' 이 필드에 노출됐다: {combined!r}"


def test_parse_response_invalid_json_returns_default():
    result = _parse_response("not valid json at all")
    assert result.commit_score == 17
    assert result.test_score == 7


def test_parse_response_json_in_markdown_code_block():
    inner = json.dumps({"commit_message_score": 17, "direction_score": 19,
                        "test_score": 9, "summary": "ok", "suggestions": []})
    text = f"```json\n{inner}\n```"
    result = _parse_response(text)
    assert result.commit_score == 17
    assert result.ai_score == 19
    assert result.test_score == 9


def test_default_result_values():
    result = _default_result()
    assert result.commit_score == 17
    assert result.ai_score == 17
    assert result.test_score == 7
    assert isinstance(result.suggestions, list)
    assert result.commit_message_feedback == ""
    assert result.file_feedbacks == []


def test_parse_response_without_new_fields_uses_defaults():
    """구 포맷(test_score 없음, has_tests boolean)도 정상 파싱되어야 함."""
    text = '{"commit_message_score": 18, "direction_score": 16, "has_tests": true, "summary": "ok", "suggestions": []}'
    result = _parse_response(text)
    assert result.commit_score == 18
    assert result.test_score == 10  # has_tests=true → test_score=10


def test_parse_response_backward_compat_has_tests_false():
    """구 포맷 has_tests=false → test_score=0."""
    text = '{"commit_message_score": 18, "direction_score": 16, "has_tests": false, "summary": "ok", "suggestions": []}'
    result = _parse_response(text)
    assert result.test_score == 0


def test_extract_test_score_prefers_test_score_over_has_tests():
    """test_score가 있으면 has_tests는 무시."""
    data = {"test_score": 7, "has_tests": False}
    assert _extract_test_score(data) == 7


async def test_review_code_calls_anthropic_and_parses():
    mock_response = MagicMock()
    mock_text = json.dumps({"commit_message_score": 18, "direction_score": 17,
                            "test_score": 10, "summary": "ok", "suggestions": []})
    mock_response.content = [MagicMock(text=mock_text)]

    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic") as mock_cls:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_cls.return_value = mock_client

        result = await review_code("sk-test", "feat: add feature", [("app.py", "+ x = 1")])

    assert result.commit_score == 18
    assert result.ai_score == 17
    assert result.test_score == 10


def test_ai_review_result_truncated_defaults_false():
    """🔴 C22: AiReviewResult.truncated 기본값은 False (잘리지 않음)."""
    assert AiReviewResult(commit_score=1, ai_score=1, test_score=1, summary="").truncated is False


async def test_review_code_marks_truncated_when_diff_exceeds_limit():
    """🔴 C22: 합쳐진 diff 가 MAX_DIFF_CHARS 초과 시 result.truncated=True (성공 경로).
    Truncation marker is set when the assembled diff exceeds MAX_DIFF_CHARS.
    """
    from src.analyzer.pure.review_prompt import MAX_DIFF_CHARS  # pylint: disable=import-outside-toplevel

    mock_response = MagicMock()
    mock_text = json.dumps({"commit_message_score": 18, "direction_score": 17,
                            "test_score": 10, "summary": "ok", "suggestions": []})
    mock_response.content = [MagicMock(text=mock_text)]

    big_patch = [("big.py", "x" * (MAX_DIFF_CHARS + 5000))]  # 절단 유발
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic") as mock_cls:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_cls.return_value = mock_client

        result = await review_code("sk-test", "feat: big change", big_patch)

    assert result.truncated is True
    assert result.status == "success"  # 절단이어도 리뷰 자체는 성공


async def test_review_code_truncated_false_when_parse_error_on_large_diff():
    """🔴 C22 NG-1 fix: 큰 diff 라도 응답 파싱 실패(parse_error)면
    truncated=False 유지 — success 경로 한정 불변식 (차단은 ai_review_failed 담당).
    A large diff with a parse_error must NOT set truncated (success-path-only invariant).
    """
    from src.analyzer.pure.review_prompt import MAX_DIFF_CHARS  # pylint: disable=import-outside-toplevel

    mock_response = MagicMock()
    mock_response.content = [MagicMock(text="not valid json at all")]  # → parse_error

    big_patch = [("big.py", "x" * (MAX_DIFF_CHARS + 5000))]
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic") as mock_cls:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_cls.return_value = mock_client

        result = await review_code("sk-test", "feat: big", big_patch)

    assert result.status == "parse_error"
    assert result.truncated is False  # success 경로 아님 → 마커 미설정


async def test_review_code_not_truncated_for_small_diff():
    """🔴 C22: 작은 diff 는 result.truncated=False."""
    mock_response = MagicMock()
    mock_text = json.dumps({"commit_message_score": 18, "direction_score": 17,
                            "test_score": 10, "summary": "ok", "suggestions": []})
    mock_response.content = [MagicMock(text=mock_text)]

    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic") as mock_cls:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_cls.return_value = mock_client

        result = await review_code("sk-test", "feat: small", [("app.py", "+ x = 1")])

    assert result.truncated is False


async def test_review_code_returns_default_on_api_exception():
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic") as mock_cls:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(side_effect=Exception("API error"))
        mock_cls.return_value = mock_client

        result = await review_code("sk-test", "feat: add", [("app.py", "+ x = 1")])

    assert result.commit_score == 17
    assert result.test_score == 7


# ---------------------------------------------------------------------------
# Task 1 — AiReviewResult.status 필드 및 _default_result(reason) 파라미터 테스트
# (Red 단계: AiReviewResult에 status 필드 없음, _default_result에 reason 파라미터 없음)
# ---------------------------------------------------------------------------

def test_default_result_has_no_api_key_status():
    # _default_result("no_api_key") 호출 시 status == "no_api_key" 이어야 한다
    result = _default_result("no_api_key")
    assert result.status == "no_api_key"


def test_default_result_has_api_error_status():
    # _default_result("api_error") 호출 시 status == "api_error" 이어야 한다
    result = _default_result("api_error")
    assert result.status == "api_error"


def test_default_result_has_empty_diff_status():
    # _default_result("empty_diff") 호출 시 status == "empty_diff" 이어야 한다
    result = _default_result("empty_diff")
    assert result.status == "empty_diff"


def test_default_result_has_parse_error_status():
    # _default_result("parse_error") 호출 시 status == "parse_error" 이어야 한다
    result = _default_result("parse_error")
    assert result.status == "parse_error"


async def test_review_code_no_key_returns_no_api_key_status():
    # api_key=""로 호출하면 status == "no_api_key" 이어야 한다
    result = await review_code("", "feat: test", [("test.py", "+ x = 1")])
    assert result.status == "no_api_key"


async def test_review_code_empty_diff_returns_empty_diff_status():
    # diff가 빈 문자열(패치 없음)이면 status == "empty_diff" 이어야 한다
    result = await review_code("sk-key", "feat: test", [])
    assert result.status == "empty_diff"


async def test_review_code_api_error_returns_api_error_status():
    # API 호출 중 예외 발생 시 status == "api_error" 이어야 한다
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic") as mock_cls:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(side_effect=Exception("network error"))
        mock_cls.return_value = mock_client

        result = await review_code("sk-test", "feat: add", [("app.py", "+ x = 1")])

    assert result.status == "api_error"


# ---------------------------------------------------------------------------
# Task 2 (2026-04-23) — _parse_response 견고화
# 실제 프로덕션 분석 #543 에서 "AI 응답 파싱 실패" 경고가 관찰됨.
# "AI response parsing failure" warning was observed in production analysis #543.
# Claude 가 종종 (1) preamble + 순수 JSON, (2) 대문자 언어 태그,
# (3) JSON 뒤 trailing text 형태로 응답 — 현재 파서는 이 3가지에서 실패.
# ---------------------------------------------------------------------------

def test_parse_response_preamble_without_code_block():
    """Preamble 텍스트 뒤 순수 JSON (코드 블록 없음) — 가장 흔한 실패 패턴."""
    text = (
        "분석 결과는 다음과 같습니다:\n\n"
        '{"commit_message_score": 18, "direction_score": 15, '
        '"test_score": 8, "summary": "OK", "suggestions": []}'
    )
    result = _parse_response(text)
    assert result.status == "success"
    assert result.commit_score == 18
    assert result.ai_score == 15
    assert result.test_score == 8


def test_parse_response_uppercase_json_language_tag():
    """```JSON (대문자) 코드 블록도 정상 파싱되어야 함."""
    text = (
        "```JSON\n"
        '{"commit_message_score": 17, "direction_score": 19, '
        '"test_score": 9, "summary": "ok", "suggestions": []}\n'
        "```"
    )
    result = _parse_response(text)
    assert result.status == "success"
    assert result.commit_score == 17
    assert result.ai_score == 19


def test_parse_response_trailing_text_after_json():
    """JSON 뒤에 설명 텍스트가 붙는 경우 — 코드 블록 없음."""
    text = (
        '{"commit_message_score": 16, "direction_score": 14, '
        '"test_score": 7, "summary": "ok", "suggestions": []}\n\n'
        "추가 의견: 테스트 커버리지를 더 높여주세요."
    )
    result = _parse_response(text)
    assert result.status == "success"
    assert result.commit_score == 16
    assert result.test_score == 7


def test_parse_response_preamble_with_nested_file_feedbacks():
    """Preamble + 중첩된 file_feedbacks 배열도 정상 파싱되어야 함."""
    text = (
        "다음은 리뷰 결과입니다:\n"
        '{"commit_message_score": 18, "direction_score": 16, '
        '"test_score": 8, "summary": "Good", "suggestions": ["tip1"], '
        '"file_feedbacks": [{"file": "a.py", "issues": ["L10"]}]}'
    )
    result = _parse_response(text)
    assert result.status == "success"
    assert len(result.file_feedbacks) == 1
    assert result.file_feedbacks[0]["file"] == "a.py"


async def test_successful_review_has_success_status():
    # 정상적으로 파싱된 결과는 status == "success" 이어야 한다
    import json as _json
    mock_response = MagicMock()
    mock_text = _json.dumps({
        "commit_message_score": 18, "direction_score": 17,
        "test_score": 10, "summary": "ok", "suggestions": [],
    })
    mock_response.content = [MagicMock(text=mock_text)]

    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic") as mock_cls:
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_cls.return_value = mock_client

        result = await review_code("sk-test", "feat: add feature", [("app.py", "+ x = 1")])

    assert result.status == "success"


# ── 구조화 출력 배선 (backlog R51) ──

@pytest.mark.asyncio
async def test_review_request_carries_the_response_schema():
    """🔴 배선 — 스키마를 정의해도 요청에 실리지 않으면 API 는 아무것도 강제하지 않는다.

    실측: `output_config` 배선을 통째로 지웠을 때 analyzer 단위 1022건이 **전부 green**
    이었다(공허한 가드). 이 테스트가 그 구멍을 닫는다.
    """
    from src.analyzer.pure.review_prompt import REVIEW_RESPONSE_SCHEMA  # noqa: PLC0415
    mock_response = MagicMock()
    mock_response.content = [MagicMock(text=json.dumps({
        "commit_message_score": 18, "direction_score": 17, "test_score": 10,
        "summary": "ok", "suggestions": [],
    }))]
    captured: dict = {}

    async def _create(**kwargs):
        captured.update(kwargs)
        return mock_response

    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic") as mock_cls:
        mock_client = AsyncMock()
        mock_client.messages.create = _create
        mock_cls.return_value = mock_client
        await review_code("sk-test", "feat: x", [("app.py", "+ x = 1")])

    fmt = captured["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["schema"] is REVIEW_RESPONSE_SCHEMA, "프롬프트와 짝인 스키마가 아니다"
    # 프롬프트가 선언하는 11 키가 모두 required — 하나라도 빠지면 모델이 안 채운다
    assert len(fmt["schema"]["required"]) == 11
    assert fmt["schema"]["additionalProperties"] is False


# ── GitHub 이 patch 를 빼고 준 파일 / files whose patch GitHub left out ───────


@pytest.mark.parametrize("omitted", [True, False])
async def test_omitted_patches_mark_a_successful_review_as_partial(omitted):
    """리뷰가 성공해도 못 본 파일이 있으면 일부만 본 것이다 / a successful review still saw only part."""
    payload = json.dumps({"commit_message_score": 18, "direction_score": 18, "test_score": 8,
                          "summary": "s", "suggestions": []})
    response = MagicMock(content=[MagicMock(text=payload)])
    with patch("src.analyzer.io.ai_review.anthropic.AsyncAnthropic") as mock_cls:
        mock_cls.return_value = AsyncMock()
        mock_cls.return_value.messages.create = AsyncMock(return_value=response)
        result = await review_code("sk-test", "feat: x", [("a.py", "+x = 1")], patches_omitted=omitted)
    assert (result.status, result.truncated) == ("success", omitted)


@pytest.mark.parametrize("omitted", [True, False])
async def test_a_diff_that_was_entirely_omitted_is_not_an_empty_diff(omitted):
    """전부 빠졌으면 볼 것이 없던 게 아니라 못 본 것이다 — 진짜 빈 diff 는 전처럼 막지 않는다."""
    result = await review_code("sk-test", "chore: lock", [], patches_omitted=omitted)
    assert (result.status, result.truncated) == ("empty_diff", omitted)


async def test_a_disabled_review_is_not_partial():
    """AI 리뷰를 끈 리포는 못 본 것이 아니라 보지 않기로 한 것이다."""
    result = await review_code("sk-test", "feat: x", [], enabled=False, patches_omitted=True)
    assert (result.status, result.truncated) == ("disabled", False)
