"""일부만 분석해 자동 승인 · 자동 머지를 하지 않은 PR 의 알림이 그 까닭을 말한다.

A pull request that was not auto-approved or auto-merged because only part of it was analyzed says so in every channel.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from src.gate.telegram_gate import send_gate_request
from src.notifier.score_warnings import reliability_payload, unreliable_score_warning_lines
from src.scorer.calculator import ScoreResult

_SAYS_SO = {"ko": "자동 승인과 자동 머지를 하지 않습니다", "en": "will not be approved or merged automatically",
            "ja": "自動承認と自動マージは行いません"}
_PR = {"source": "pr"}


def _notices(result, language="ko", flavor="md"):
    return [x for x in unreliable_score_warning_lines(result, language, flavor=flavor) if _SAYS_SO[language] in x]


@pytest.mark.parametrize("language", sorted(_SAYS_SO))
@pytest.mark.parametrize("flavor", ["md", "html", "plain"])
@pytest.mark.parametrize("marker", ["static_analysis_incomplete", "ai_review_truncated"])
def test_a_partly_analyzed_pull_request_says_why_nothing_was_automatic(marker, flavor, language):
    """🔴 까닭이 서버 로그에만 남아, 받는 사람은 왜 멈췄는지 알 수 없었다."""
    assert len(_notices({**_PR, marker: True}, language, flavor)) == 1


@pytest.mark.parametrize("result", [
    {**_PR},
    {**_PR, "static_analysis_incomplete": False, "ai_review_truncated": False},
    {"ai_review_truncated": True},
    {"static_analysis_incomplete": True, "source": "push"},
], ids=["전부 본 PR", "표시가 거짓", "PR 이 아님", "push"])
def test_the_notice_stays_away_otherwise(result):
    assert _notices(result) == []


def test_both_causes_are_told_once():
    assert len(_notices({**_PR, "static_analysis_incomplete": True, "ai_review_truncated": True})) == 1


def test_the_machine_reliability_fields_do_not_change():
    """웹훅 · n8n 의 신뢰도 값은 받는 쪽 자동화가 읽는다 — 안내 때문에 바뀌지 않는다."""
    assert reliability_payload({**_PR, "ai_review_truncated": True}) == {
        "score_unreliable": False, "reliability_reasons": []}
    assert reliability_payload({**_PR, "static_analysis_incomplete": True})["reliability_reasons"] == [
        "static_incomplete"]


async def test_the_approval_request_does_not_say_it_twice():
    """승인 버튼이 있는 요청은 «승인해도 자동으로 머지하지 않습니다» 를 이미 말한다."""
    with patch("src.gate.telegram_gate.telegram_post_message", new_callable=AsyncMock) as post:
        await send_gate_request(
            bot_token="t", chat_id="1", analysis_id=1, repo_full_name="o/r", pr_number=1,
            score_result=ScoreResult(total=90, grade="A", code_quality_score=25, security_score=20, breakdown={}),
            language="ko", result={**_PR, "ai_review_truncated": True})
    text = post.await_args.args[2]["text"]
    assert "승인해도 SCAManager 가 이 PR 을 자동으로 머지하지는 않습니다" in text and _SAYS_SO["ko"] not in text
