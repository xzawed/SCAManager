"""Native Auto-Merge orchestration 단위 테스트 — Tier 3 PR-A.
Native Auto-Merge orchestration unit tests — Tier 3 PR-A.

테스트 대상 — `src.gate.native_automerge.enable_or_fallback`
  - enable 성공 / 폴백 / 즉시 실패 분기 (6 가지 status 경로)
  - expected_sha 전달 여부에 따른 get_pr_mergeable_state 호출 제어
  - merge_pr 폴백 결과 그대로 반환 검증
"""
import os

# 환경변수는 src 임포트 전 주입 필수
# Env vars must be injected before any src import
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GITHUB_WEBHOOK_SECRET", "test_secret")
os.environ.setdefault("GITHUB_TOKEN", "ghp_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123:ABC")
os.environ.setdefault("TELEGRAM_CHAT_ID", "-100123")
os.environ.setdefault("ANTHROPIC_API_KEY", "sk-test-key")

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from src.gate.native_automerge import enable_or_fallback
from src.gate.merge_reasons import NETWORK_ERROR
from src.github_client.graphql import (
    ENABLE_API_ERROR,
    ENABLE_DISABLED_IN_REPO,
    ENABLE_FORCE_PUSHED,
    ENABLE_OK,
    ENABLE_PERMISSION_DENIED,
    EnableAutoMergeResult,
)

TOKEN = "ghp_testtoken"
REPO = "owner/myrepo"
PR = 17
NODE_ID = "PR_kwDO_NodeId123"
HEAD_SHA = "deadbeef1234567890"
CALLER_SHA = "caller_sha_aabbccdd"


# ── 헬퍼 ────────────────────────────────────────────────────────────────────
# ── Helpers ─────────────────────────────────────────────────────────────────


def _patch_native(
    *,
    enable_result: EnableAutoMergeResult,
    merge_result: tuple = (True, None, HEAD_SHA),
    node_id: str | None = NODE_ID,
    state_result: tuple | Exception = ("clean", HEAD_SHA),
):
    """공통 patch helper — enable, merge_pr, get_pr_node_id, get_pr_mergeable_state mock 묶음.
    Common patch helper that wires up enable, merge_pr, node_id, mergeable_state mocks.

    호출자가 with-stack 으로 사용해 각 mock 의 호출 검증 가능.
    Caller uses as a with-stack to assert call counts on each mock.
    """
    enable_mock = AsyncMock(return_value=enable_result)
    merge_mock = AsyncMock(return_value=merge_result)
    node_id_mock = AsyncMock(return_value=node_id)
    if isinstance(state_result, Exception):
        state_mock = AsyncMock(side_effect=state_result)
    else:
        state_mock = AsyncMock(return_value=state_result)

    return (
        patch("src.gate.native_automerge.enable_pull_request_auto_merge", enable_mock),
        patch("src.gate.native_automerge.merge_pr", merge_mock),
        patch("src.gate.native_automerge.get_pr_node_id", node_id_mock),
        patch("src.gate.native_automerge.get_pr_mergeable_state", state_mock),
        enable_mock, merge_mock, node_id_mock, state_mock,
    )


# ── 시나리오 1: enable 성공 ────────────────────────────────────────────────
# ── Scenario 1: enable success ─────────────────────────────────────────────


async def test_enable_success_returns_ok():
    """enable → ENABLE_OK → (True, None, head_sha) 반환, merge_pr 미호출.
    enable → ENABLE_OK → returns (True, None, head_sha); merge_pr is NOT called.
    """
    p_enable, p_merge, p_node, p_state, enable_mock, merge_mock, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_OK),
    )
    with p_enable, p_merge, p_node, p_state:
        ok, reason, sha = await enable_or_fallback(
            TOKEN, REPO, PR, expected_sha=CALLER_SHA,
        )

    assert ok is True
    assert reason is None
    assert sha == CALLER_SHA
    enable_mock.assert_awaited_once()
    merge_mock.assert_not_called()


# ── 시나리오 2: 폴백 가능 status — DISABLED / PERMISSION_DENIED ────────────
# ── Scenario 2: fallback-eligible status — DISABLED / PERMISSION_DENIED ────


async def test_enable_disabled_in_repo_falls_back_to_merge_pr():
    """enable → ENABLE_DISABLED_IN_REPO → merge_pr 폴백 결과 그대로 반환.
    enable → ENABLE_DISABLED_IN_REPO → falls back to merge_pr and returns its result.
    """
    fallback_result = (True, None, HEAD_SHA)
    p_enable, p_merge, p_node, p_state, enable_mock, merge_mock, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_DISABLED_IN_REPO, "settings off"),
        merge_result=fallback_result,
    )
    with p_enable, p_merge, p_node, p_state:
        result = await enable_or_fallback(TOKEN, REPO, PR, expected_sha=HEAD_SHA)

    assert result == fallback_result
    enable_mock.assert_awaited_once()
    merge_mock.assert_awaited_once()


async def test_enable_permission_denied_falls_back_to_merge_pr():
    """enable → ENABLE_PERMISSION_DENIED → merge_pr 폴백 (REST 권한은 있을 수 있음).
    enable → ENABLE_PERMISSION_DENIED → falls back to merge_pr (REST may still work).
    """
    fallback_result = (True, None, HEAD_SHA)
    p_enable, p_merge, p_node, p_state, _, merge_mock, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_PERMISSION_DENIED, "no graphql perm"),
        merge_result=fallback_result,
    )
    with p_enable, p_merge, p_node, p_state:
        result = await enable_or_fallback(TOKEN, REPO, PR, expected_sha=HEAD_SHA)

    assert result == fallback_result
    merge_mock.assert_awaited_once()


# ── 시나리오 3: 폴백 불가 — FORCE_PUSHED ────────────────────────────────────
# ── Scenario 3: no-fallback — FORCE_PUSHED ─────────────────────────────────


async def test_enable_force_pushed_returns_failure_without_fallback():
    """enable → ENABLE_FORCE_PUSHED → 즉시 (False, "force_pushed: ...", head_sha) 반환.
    enable → ENABLE_FORCE_PUSHED → immediate (False, "force_pushed: ...", head_sha).
    merge_pr 호출 안 됨 (REST 도 stale 상태로 실패할 것).
    merge_pr is NOT called (REST would also fail stale).
    """
    p_enable, p_merge, p_node, p_state, _, merge_mock, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_FORCE_PUSHED, "Head sha didn't match"),
    )
    with p_enable, p_merge, p_node, p_state:
        ok, reason, sha = await enable_or_fallback(
            TOKEN, REPO, PR, expected_sha=HEAD_SHA,
        )

    assert ok is False
    assert reason is not None
    assert reason.startswith("force_pushed")
    assert sha == HEAD_SHA
    merge_mock.assert_not_called()


# ── 시나리오 4: node_id 조회 실패 — 즉시 폴백 ─────────────────────────────
# ── Scenario 4: node_id lookup failure — immediate fallback ────────────────


async def test_node_id_lookup_failure_falls_back_immediately():
    """get_pr_node_id → None → enable 시도 자체 안 하고 merge_pr 호출.
    get_pr_node_id → None → skip enable entirely and call merge_pr.
    """
    fallback_result = (True, None, HEAD_SHA)
    p_enable, p_merge, p_node, p_state, enable_mock, merge_mock, node_id_mock, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_OK),  # enable 호출되면 성공이 되겠지만 호출 안 돼야 함
        merge_result=fallback_result,
        node_id=None,
    )
    with p_enable, p_merge, p_node, p_state:
        result = await enable_or_fallback(TOKEN, REPO, PR, expected_sha=HEAD_SHA)

    assert result == fallback_result
    node_id_mock.assert_awaited_once()
    enable_mock.assert_not_called()
    merge_mock.assert_awaited_once()


# ── 시나리오 5: 미분류 status — 폴백 ───────────────────────────────────────
# ── Scenario 5: unclassified status — fallback ─────────────────────────────


async def test_unclassified_status_falls_back():
    """enable → ENABLE_API_ERROR (분류 외) → merge_pr 폴백 시도.
    enable → ENABLE_API_ERROR (unclassified bucket) → falls back to merge_pr.
    """
    fallback_result = (True, None, HEAD_SHA)
    p_enable, p_merge, p_node, p_state, _, merge_mock, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_API_ERROR, "weird"),
        merge_result=fallback_result,
    )
    with p_enable, p_merge, p_node, p_state:
        result = await enable_or_fallback(TOKEN, REPO, PR, expected_sha=HEAD_SHA)

    assert result == fallback_result
    merge_mock.assert_awaited_once()


# ── 시나리오 6: expected_sha 처리 ──────────────────────────────────────────
# ── Scenario 6: expected_sha handling ──────────────────────────────────────


async def test_expected_sha_caller_provided_skips_get_pr_state():
    """expected_sha 가 전달되면 get_pr_mergeable_state 호출 안 됨 (중복 GET 회피).
    When expected_sha is passed, get_pr_mergeable_state is NOT called (avoid duplicate GET).
    """
    p_enable, p_merge, p_node, p_state, _, _, _, state_mock = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_OK),
    )
    with p_enable, p_merge, p_node, p_state:
        await enable_or_fallback(TOKEN, REPO, PR, expected_sha=CALLER_SHA)

    state_mock.assert_not_called()


async def test_expected_sha_none_calls_get_pr_state():
    """expected_sha=None 이면 get_pr_mergeable_state 직접 호출.
    expected_sha=None → get_pr_mergeable_state is called by the function.
    """
    p_enable, p_merge, p_node, p_state, _, _, _, state_mock = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_OK),
        state_result=("clean", HEAD_SHA),
    )
    with p_enable, p_merge, p_node, p_state:
        ok, _reason, sha = await enable_or_fallback(TOKEN, REPO, PR, expected_sha=None)

    state_mock.assert_awaited_once()
    assert ok is True
    assert sha == HEAD_SHA


async def test_get_pr_state_failure_blocks_enable_fail_closed():
    """🔴 fail-closed: head_sha 미확보(expected_sha 미전달 + 조회 실패) 시 SHA 원자성 가드 없는
    enable/merge 를 시도하지 않고 terminal(NETWORK_ERROR)로 반환 — engine 이 머지 없이 실패로
    가시화(force-push 차단 계약 보존, guardless merge 차단). NETWORK_ERROR 는 _RETRIABLE_TAGS 미포함.
    Fail-closed: when head_sha is unavailable (no expected_sha + fetch failed), do NOT attempt a
    guardless enable/merge — return terminal NETWORK_ERROR so no merge happens (preserves the
    SHA-atomicity / force-push protection contract).
    """
    p_enable, p_merge, p_node, p_state, enable_mock, _, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_OK),
        state_result=httpx.ConnectError("DNS down"),
    )
    with p_enable, p_merge, p_node, p_state:
        ok, reason, sha = await enable_or_fallback(TOKEN, REPO, PR, expected_sha=None)

    # SHA 가드 없이 머지 시도 금지 — enable 자체가 호출되지 않아야 함
    enable_mock.assert_not_awaited()
    assert ok is False
    assert reason == NETWORK_ERROR
    assert sha == ""


# ── 시나리오 7: 폴백 실패 reason 보존 ─────────────────────────────────────
# ── Scenario 7: fallback failure reason preserved ──────────────────────────


async def test_fallback_failure_returns_rest_reason():
    """폴백 머지 실패 시 merge_pr 의 reason 그대로 반환.
    On fallback merge failure, the merge_pr reason is returned verbatim.
    """
    rest_failure = (False, "branch_protection_blocked: required check missing", HEAD_SHA)
    p_enable, p_merge, p_node, p_state, _, _, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_DISABLED_IN_REPO, "off"),
        merge_result=rest_failure,
    )
    with p_enable, p_merge, p_node, p_state:
        result = await enable_or_fallback(TOKEN, REPO, PR, expected_sha=HEAD_SHA)

    assert result == rest_failure
    assert result[0] is False
    assert result[1] == "branch_protection_blocked: required check missing"


# ── Phase 3 PR-B1: enable_or_fallback_with_path() — path-aware version ────


async def test_enable_with_path_native_success_returns_native_enable_path():
    """Phase 3 PR-B1: enable 성공 → MergeOutcome(path=PATH_NATIVE_ENABLE)."""
    from src.gate.native_automerge import (
        PATH_NATIVE_ENABLE, MergeOutcome, enable_or_fallback_with_path,
    )

    p_enable, p_merge, p_node, p_state, _, _, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_OK),
    )
    with p_enable, p_merge, p_node, p_state:
        outcome = await enable_or_fallback_with_path(
            TOKEN, REPO, PR, expected_sha=HEAD_SHA,
        )

    assert isinstance(outcome, MergeOutcome)
    assert outcome.ok is True
    assert outcome.reason is None
    assert outcome.head_sha == HEAD_SHA
    assert outcome.path == PATH_NATIVE_ENABLE


async def test_enable_with_path_disabled_in_repo_falls_back_returns_rest_path():
    """Phase 3 PR-B1: ENABLE_DISABLED_IN_REPO → 폴백 → path=PATH_REST_FALLBACK."""
    from src.gate.native_automerge import (
        PATH_REST_FALLBACK, enable_or_fallback_with_path,
    )

    p_enable, p_merge, p_node, p_state, _, mock_merge, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_DISABLED_IN_REPO, "off"),
        merge_result=(True, None, HEAD_SHA),
    )
    with p_enable, p_merge, p_node, p_state:
        outcome = await enable_or_fallback_with_path(
            TOKEN, REPO, PR, expected_sha=HEAD_SHA,
        )

    assert outcome.ok is True
    assert outcome.path == PATH_REST_FALLBACK
    mock_merge.assert_awaited_once()


async def test_enable_with_path_force_pushed_returns_no_attempt_path():
    """Phase 3 PR-B1: ENABLE_FORCE_PUSHED → 폴백 미시도 → path=PATH_NO_ATTEMPT."""
    from src.gate.native_automerge import (
        PATH_NO_ATTEMPT, enable_or_fallback_with_path,
    )

    p_enable, p_merge, p_node, p_state, _, mock_merge, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_FORCE_PUSHED, "head sha mismatch"),
    )
    with p_enable, p_merge, p_node, p_state:
        outcome = await enable_or_fallback_with_path(
            TOKEN, REPO, PR, expected_sha=HEAD_SHA,
        )

    assert outcome.ok is False
    assert outcome.path == PATH_NO_ATTEMPT
    assert "force_pushed" in (outcome.reason or "")
    mock_merge.assert_not_called()


async def test_enable_with_path_node_id_failure_falls_back():
    """Phase 3 PR-B1: get_pr_node_id=None → 즉시 폴백 → path=PATH_REST_FALLBACK."""
    from src.gate.native_automerge import (
        PATH_REST_FALLBACK, enable_or_fallback_with_path,
    )

    p_enable, p_merge, p_node, p_state, mock_enable, _, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_OK),  # 호출 안 됨
        node_id=None,  # 조회 실패
        merge_result=(True, None, HEAD_SHA),
    )
    with p_enable, p_merge, p_node, p_state:
        outcome = await enable_or_fallback_with_path(
            TOKEN, REPO, PR, expected_sha=HEAD_SHA,
        )

    assert outcome.ok is True
    assert outcome.path == PATH_REST_FALLBACK
    # node_id None 이므로 enable 자체 호출 안 됨
    mock_enable.assert_not_called()


async def test_enable_with_path_unclassified_status_falls_back():
    """Phase 3 PR-B1: ENABLE_API_ERROR (분류 외) → 폴백 → path=PATH_REST_FALLBACK."""
    from src.gate.native_automerge import (
        PATH_REST_FALLBACK, enable_or_fallback_with_path,
    )

    p_enable, p_merge, p_node, p_state, _, _, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_API_ERROR, "weird"),
        merge_result=(True, None, HEAD_SHA),
    )
    with p_enable, p_merge, p_node, p_state:
        outcome = await enable_or_fallback_with_path(
            TOKEN, REPO, PR, expected_sha=HEAD_SHA,
        )

    assert outcome.ok is True
    assert outcome.path == PATH_REST_FALLBACK


async def test_enable_with_path_fallback_failure_propagates_reason():
    """Phase 3 PR-B1: 폴백 머지 실패 시 reason 그대로 + path=PATH_REST_FALLBACK."""
    from src.gate.native_automerge import (
        PATH_REST_FALLBACK, enable_or_fallback_with_path,
    )

    p_enable, p_merge, p_node, p_state, _, _, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_PERMISSION_DENIED, "no perms"),
        merge_result=(False, "branch_protection_blocked: ...", HEAD_SHA),
    )
    with p_enable, p_merge, p_node, p_state:
        outcome = await enable_or_fallback_with_path(
            TOKEN, REPO, PR, expected_sha=HEAD_SHA,
        )

    assert outcome.ok is False
    assert outcome.reason == "branch_protection_blocked: ..."
    assert outcome.path == PATH_REST_FALLBACK


async def test_enable_with_path_get_pr_state_failure_fail_closed():
    """🔴 fail-closed (path 버전): expected_sha 미전달 + 조회 실패 → enable 미시도, terminal
    (NETWORK_ERROR) + PATH_NO_ATTEMPT 반환. SHA 가드 없는 머지 차단."""
    from src.gate.native_automerge import (
        PATH_NO_ATTEMPT, enable_or_fallback_with_path,
    )

    p_enable, p_merge, p_node, p_state, enable_mock, _, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_OK),
        state_result=httpx.HTTPError("network down"),
    )
    with p_enable, p_merge, p_node, p_state:
        # expected_sha 미전달 → 자체 조회 → HTTPError → head_sha 미확보 → fail-closed
        outcome = await enable_or_fallback_with_path(TOKEN, REPO, PR)

    enable_mock.assert_not_awaited()
    assert outcome.ok is False
    assert outcome.reason == NETWORK_ERROR
    assert outcome.head_sha == ""
    assert outcome.path == PATH_NO_ATTEMPT


# ── #1498 배선 단언 — head_sha 조회의 확대된 except 가 fail-closed 를 지키는가 ──────
#
# 🔴 기존 fail-closed 테스트는 `httpx.HTTPError` 하나만 던진다. 확대로 새로 잡히게 된
#    7종은 확대 전에는 이 함수 밖으로 **전파**돼 fail-closed 분기에 도달조차 못 했다
#    (= SHA 가드 판정 없이 호출 스택이 끊겼다). 클래스마다 실제로 던져 확인한다.


@pytest.mark.parametrize("exc", [
    httpx.InvalidURL("bad url"),
    httpx.StreamError("stream misuse"),
    httpx.CookieConflict("cookie"),
])
async def test_fail_closed_covers_newly_reachable_classes(exc):
    """새로 도달 가능해진 예외 → head_sha 미확보 → enable 미시도 + terminal NETWORK_ERROR."""
    from src.gate.native_automerge import (  # noqa: PLC0415
        PATH_NO_ATTEMPT, enable_or_fallback_with_path,
    )

    p_enable, p_merge, p_node, p_state, enable_mock, merge_mock, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_OK),
        state_result=exc,
    )
    with p_enable, p_merge, p_node, p_state:
        outcome = await enable_or_fallback_with_path(TOKEN, REPO, PR)

    enable_mock.assert_not_awaited()
    merge_mock.assert_not_awaited()
    assert outcome.ok is False
    assert outcome.reason == NETWORK_ERROR
    assert outcome.head_sha == ""
    assert outcome.path == PATH_NO_ATTEMPT


async def test_fail_closed_does_not_swallow_unrelated_runtime_error():
    """대조군 — 무관한 `RuntimeError` 는 fail-closed 로 삼키지 않고 전파한다."""
    from src.gate.native_automerge import enable_or_fallback_with_path  # noqa: PLC0415

    p_enable, p_merge, p_node, p_state, _, _, _, _ = _patch_native(
        enable_result=EnableAutoMergeResult(ENABLE_OK),
        state_result=RuntimeError("우리 코드 버그"),
    )
    with p_enable, p_merge, p_node, p_state:
        with pytest.raises(RuntimeError, match="우리 코드 버그"):
            await enable_or_fallback_with_path(TOKEN, REPO, PR)


@pytest.mark.parametrize("node_id, confirmed, ok", [("PR_x", True, True), ("PR_x", False, False), (None, True, False)])
async def test_disable_native_auto_merge_needs_a_node_id_and_a_confirmation(node_id, confirmed, ok):
    """예약 해제는 PR 을 찾고 GitHub 이 확인했을 때만 성공이다."""
    from src.gate import native_automerge as mod

    with patch.object(mod, "get_pr_node_id", AsyncMock(return_value=node_id)), \
            patch.object(mod, "disable_pull_request_auto_merge", AsyncMock(return_value=confirmed)) as disable:
        assert await mod.disable_native_auto_merge("tok", "owner/repo", 42) is ok
    assert disable.await_count == int(node_id is not None)


@pytest.mark.parametrize("error", [ValueError("not json"), AttributeError("list"), TypeError("null")])
async def test_an_unusable_answer_means_not_cancelled(error):
    """풀렸다는 답을 읽지 못하면 «못 풀었다» 다 — 예외가 새면 걸린 예약이 기록 없이 남는다."""
    from src.gate import native_automerge as mod

    with patch.object(mod, "get_pr_node_id", AsyncMock(side_effect=error)):
        assert await mod.disable_native_auto_merge("tok", "owner/repo", 42) is False
