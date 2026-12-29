"""점수 신뢰도 고지 — 채널 공통 (R46 Axis C).
Score reliability disclosure shared across notification channels (R46 Axis C).

github_comment 가 쓰던 배너를 단일 출처로 옮기고, 점수를 렌더하는 모든 채널이 경유한다.
Moves the github_comment banner to a single source; every score-rendering channel uses it.
"""
from __future__ import annotations

from html import escape

from src.gate._common import ai_review_failed, saw_only_part
from src.i18n.loader import get_text

# i18n 키 접두 — github_pr_comment 에 기존 키가 있어 그 네임스페이스를 공유한다 (복제 drift 방지).
# i18n key prefix — reuse github_pr_comment keys to avoid duplicating copy.
_KEY_PREFIX = "notifier.github_pr_comment"

# 안내일 뿐 신뢰도 사유가 아닌 코드 — 기계 채널의 신뢰도 값에 넣지 않는다.
# A notice, not a reliability reason; kept out of the machine channels' reliability fields.
_SUPPRESSIONS_CODE = "suppressions_added"
_HELD_CODE = "partly_analyzed_not_automatic"
_TYPE_CHECK_CODE = "type_check_skipped"
_NOTICE_CODES = frozenset({_SUPPRESSIONS_CODE, _HELD_CODE, _TYPE_CHECK_CODE})


def unreliable_score_warning_lines(
    result: dict | None,
    language: str = "en",
    *,
    flavor: str = "md",
    tell_held: bool = True,
) -> list[str]:
    """점수 신뢰 불가 경고 줄 목록. 비어 있으면 고지 불필요.
    Warning lines when the rendered score is inflated/unreliable; empty when none apply.

    flavor:
      - "md": GitHub markdown blockquote
      - "html": Telegram/email HTML-safe plain emphasis
      - "plain": Discord/Slack plain text
      - "codes": machine channels — reason code strings only

    tell_held: 일부만 분석한 PR 은 자동 승인 · 머지하지 않는다고 적는가 — 승인 요청처럼 따로 말하는 곳은 끈다.
    Whether to say that a partly analyzed PR is not approved or merged automatically; off where the caller says it.
    """
    if not result:
        return []
    raw: list[str] = []
    codes: list[str] = []

    if result.get("static_analysis_incomplete"):
        key = (
            "static_skipped_cli_warning"
            if result.get("source") == "cli"
            else "static_incomplete_warning"
        )
        raw.append(get_text(f"{_KEY_PREFIX}.{key}", language))
        codes.append("static_incomplete" if key == "static_incomplete_warning" else "static_skipped_cli")

    # push 에는 승인 · 머지할 것이 없다. / A push has nothing to approve or merge.
    if tell_held and result.get("source") == "pr" and saw_only_part(result):
        raw.append(get_text(f"{_KEY_PREFIX}.partly_analyzed_not_automatic_warning", language))
        codes.append(_HELD_CODE)

    if ai_review_failed(result):
        raw.append(get_text(f"{_KEY_PREFIX}.ai_failed_warning", language))
        codes.append("ai_failed")

    # R46: AI 기본값·disabled 도 고지 — gate 차단은 안 하지만 점수는 미검증.
    # R46: also disclose AI defaults/disabled — not a gate block, but the score is unverified.
    status = result.get("ai_review_status")
    breakdown = result.get("breakdown") if isinstance(result.get("breakdown"), dict) else {}
    defaults_applied = breakdown.get("ai_defaults_applied") is True
    if status in ("disabled", "no_api_key", "empty_diff") or (
        defaults_applied and not ai_review_failed(result)
    ):
        raw.append(get_text(f"{_KEY_PREFIX}.ai_defaults_warning", language))
        codes.append("ai_defaults")

    uncovered = result.get("static_uncovered_languages") or []
    if uncovered:
        raw.append(get_text(
            f"{_KEY_PREFIX}.static_uncovered_warning", language,
            languages=", ".join(uncovered),
        ))
        codes.append("static_uncovered")

    # 🔴 지원은 되는데 전담 관측면이 하나도 안 돈 언어 — 범용 하나만 봤다.
    # `static_uncovered`(분석기 0개)와 다른 축이라 문구도 따로 둔다.
    # Only the generic fallback saw these; distinct from "no analyzer at all".
    no_dedicated = result.get("static_no_dedicated_observers") or []
    if no_dedicated:
        raw.append(get_text(
            f"{_KEY_PREFIX}.static_no_dedicated_observer_warning", language,
            languages=", ".join(no_dedicated),
        ))
        codes.append("static_no_dedicated_observer")

    # tsc 는 문법만 본다 — 점수를 못 믿을 까닭은 아니고, 하지 않은 검사를 알린다.
    # tsc checks syntax only: a notice about a check that did not happen, not a reliability reason.
    if "tsc" in ((result.get("static_provenance") or {}).get("tools") or {}):
        raw.append(get_text(f"{_KEY_PREFIX}.static_type_check_skipped_notice", language))
        codes.append(_TYPE_CHECK_CODE)

    # 점수를 못 믿을 까닭이 아니라 «직접 볼 줄» 의 안내다. / Not a reliability reason; it points at lines to look at.
    suppressions = result.get("static_suppressions_added") or 0
    if suppressions:
        raw.append(get_text(f"{_KEY_PREFIX}.static_suppressions_added_notice", language, count=suppressions))
        codes.append(_SUPPRESSIONS_CODE)

    if not raw:
        return []

    if flavor == "codes":
        return codes

    lines = [_format_line(line, flavor) for line in raw]
    if flavor == "md":
        lines.append("")  # 배너와 헤더 사이 빈 줄
    return lines


def _format_line(line: str, flavor: str) -> str:
    """채널 flavor 에 맞게 마크다운 장식을 조정한다.
    Adjust markdown decoration for the channel flavor.
    """
    if flavor == "md":
        return line
    plain = line.lstrip("> ").strip().replace("**", "")
    if flavor == "html":
        # 안내(ℹ️)는 자기 아이콘을 그대로 둔다 — 경고 아이콘을 덧붙이면 둘이 겹친다.
        # A notice keeps its own ℹ️; prefixing the warning sign would show both.
        return escape(plain) if plain.startswith("ℹ️") else f"⚠️ {escape(plain.lstrip('⚠️').strip())}"
    # plain / slack
    return plain


def reliability_payload(result: dict | None) -> dict:
    """기계 채널(n8n/webhook)용 구조화 신뢰도 필드.
    Structured reliability fields for machine channels (n8n/webhook).
    """
    codes = [c for c in unreliable_score_warning_lines(result, "en", flavor="codes") if c not in _NOTICE_CODES]
    return {
        "score_unreliable": bool(codes),
        "reliability_reasons": codes,
    }
