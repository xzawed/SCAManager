"""GateAction ABC + GateContext + Action 구현체 단위 테스트.
Unit tests for GateAction ABC, GateContext, and Action implementations.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def _make_config(pr_review_comment=True, approve_mode="disabled", auto_merge=False):
    cfg = MagicMock()
    cfg.pr_review_comment = pr_review_comment
    cfg.approve_mode = approve_mode
    cfg.auto_merge = auto_merge
    cfg.merge_threshold = 80
    cfg.approve_threshold = 70
    cfg.reject_threshold = 50
    cfg.notify_chat_id = "-100"
    return cfg


# ─── GateContext ──────────────────────────────────────────────────────────────

def test_gate_context_is_frozen():
    """GateContext는 frozen dataclass여야 한다.
    GateContext must be a frozen dataclass (immutable).
    """
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    ctx = GateContext(
        repo_name="owner/repo",
        pr_number=42,
        analysis_id=1,
        result={"score": 85},
        github_token="ghp_test",
        config=_make_config(),
        score=85,
    )
    with pytest.raises(Exception):  # FrozenInstanceError
        ctx.score = 90  # type: ignore[misc]


def test_gate_context_score_field():
    """GateContext.score는 직접 설정한 값을 반환해야 한다.
    GateContext.score must return the value set at construction.
    """
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    ctx = GateContext(
        repo_name="owner/repo", pr_number=1, analysis_id=1,
        result={"score": 72}, github_token="tok",
        config=_make_config(), score=72,
    )
    assert ctx.score == 72


def test_gate_action_is_abstract():
    """GateAction을 직접 인스턴스화할 수 없어야 한다.
    GateAction must not be directly instantiable.
    """
    from src.gate.actions import GateAction  # pylint: disable=import-outside-toplevel
    with pytest.raises(TypeError):
        GateAction()  # type: ignore[abstract]


def test_gate_actions_list_exists():
    """GATE_ACTIONS 리스트가 존재해야 한다.
    GATE_ACTIONS list must exist as a list.
    """
    from src.gate.actions import GATE_ACTIONS  # pylint: disable=import-outside-toplevel
    assert isinstance(GATE_ACTIONS, list)


# ─── ReviewCommentAction ─────────────────────────────────────────────────────

def _make_ctx(pr_review_comment=True, score=85, approve_mode="disabled", auto_merge=False,
              commit_sha=None):
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    cfg = _make_config(
        pr_review_comment=pr_review_comment,
        approve_mode=approve_mode,
        auto_merge=auto_merge,
    )
    return GateContext(
        repo_name="owner/repo", pr_number=42, analysis_id=1,
        result={"score": score}, github_token="ghp_test",
        config=cfg, score=score, commit_sha=commit_sha,
    )


def test_review_comment_action_is_applicable_when_enabled():
    """pr_review_comment=True이면 is_applicable이 True를 반환해야 한다."""
    from src.gate.actions.review_comment import ReviewCommentAction  # pylint: disable=import-outside-toplevel
    assert ReviewCommentAction().is_applicable(_make_config(pr_review_comment=True)) is True


def test_review_comment_action_is_not_applicable_when_disabled():
    """pr_review_comment=False이면 is_applicable이 False를 반환해야 한다."""
    from src.gate.actions.review_comment import ReviewCommentAction  # pylint: disable=import-outside-toplevel
    assert ReviewCommentAction().is_applicable(_make_config(pr_review_comment=False)) is False


@pytest.mark.asyncio
async def test_review_comment_action_execute_calls_post_pr_comment():
    """execute()가 post_pr_comment를 호출해야 한다."""
    from src.gate.actions.review_comment import ReviewCommentAction  # pylint: disable=import-outside-toplevel
    ctx = _make_ctx(pr_review_comment=True)
    # Action이 직접 구현 보유 → actions.review_comment 네임스페이스로 패치
    # Action owns the implementation → patch actions.review_comment namespace
    with patch("src.gate.actions.review_comment.post_pr_comment", new=AsyncMock()) as mock_post, \
         patch("src.gate.actions.review_comment.SessionLocal") as mock_sess, \
         patch("src.gate.actions.review_comment.resolve_notification_language", return_value="en"):
        mock_sess.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_sess.return_value.__exit__ = MagicMock(return_value=False)
        await ReviewCommentAction().execute(ctx)
    mock_post.assert_awaited_once()


@pytest.mark.asyncio
async def test_review_comment_action_skips_when_disabled():
    """pr_review_comment=False이면 execute()가 post_pr_comment를 호출하지 않아야 한다."""
    from src.gate.actions.review_comment import ReviewCommentAction  # pylint: disable=import-outside-toplevel
    ctx = _make_ctx(pr_review_comment=False)
    with patch("src.gate.actions.review_comment.post_pr_comment", new=AsyncMock()) as mock_post:
        await ReviewCommentAction().execute(ctx)
    mock_post.assert_not_awaited()


# ─── ApproveAction ────────────────────────────────────────────────────────────

def test_approve_action_is_applicable_when_auto():
    """approve_mode='auto'이면 is_applicable이 True여야 한다."""
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    assert ApproveAction().is_applicable(_make_config(approve_mode="auto")) is True


def test_approve_action_is_applicable_when_semi_auto():
    """approve_mode='semi-auto'이면 is_applicable이 True여야 한다."""
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    assert ApproveAction().is_applicable(_make_config(approve_mode="semi-auto")) is True


def test_approve_action_is_not_applicable_when_disabled():
    """approve_mode='disabled'이면 is_applicable이 False여야 한다."""
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    assert ApproveAction().is_applicable(_make_config(approve_mode="disabled")) is False


@pytest.mark.asyncio
async def test_approve_action_auto_calls_post_github_review():
    """auto 모드에서 score >= approve_threshold이면 post_github_review를 호출해야 한다."""
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    ctx = _make_ctx(approve_mode="auto", score=80)  # 80 >= threshold(70)
    # Action이 직접 구현 보유 → actions.approve 네임스페이스로 패치
    with patch("src.gate.actions.approve.post_github_review", new=AsyncMock()) as mock_review, \
         patch("src.gate.actions.approve.gate_decision_repo"), \
         patch("src.gate.actions.approve.SessionLocal") as mock_sess:
        mock_sess.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_sess.return_value.__exit__ = MagicMock(return_value=False)
        await ApproveAction().execute(ctx)
    mock_review.assert_awaited_once()


@pytest.mark.asyncio
async def test_approve_action_auto_binds_commit_sha(monkeypatch):
    """🔴 auto approve 가 분석 SHA(ctx.commit_sha)를 commit_id 로 결속한다 (준비도 감사 #8).

    이동한 head 에 APPROVE 가 붙어 branch-protection auto-merge 가 미분석 커밋을 머지하는 것을 차단.
    """
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    ctx = _make_ctx(approve_mode="auto", score=80, commit_sha="analyzedsha123")
    ctx.result["pr_base_ref"] = "main"
    with patch("src.gate.actions.approve.post_github_review", new=AsyncMock()) as mock_review, \
         patch("src.gate.actions.approve.gate_decision_repo"), \
         patch("src.gate.actions.approve.SessionLocal") as mock_sess:
        mock_sess.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_sess.return_value.__exit__ = MagicMock(return_value=False)
        await ApproveAction().execute(ctx)
    assert mock_review.await_args.kwargs.get("commit_id") == "analyzedsha123", \
        "auto approve 가 분석 SHA 를 commit_id 로 결속하지 않음"
    assert mock_review.await_args.kwargs.get("base_ref") == "main", "분석한 대상 브랜치도 함께 묶는다"


@pytest.mark.asyncio
async def test_approve_action_auto_422_logged_as_info_not_error(caplog):
    """🔴 422 는 ERROR 로 승격하지 않되, **head 이동으로 단정하지도 않는다** (owed #1072 정정).

    이 테스트는 원래 "422 = head 이동 fail-closed" 를 단언했으나 그 전제가 실측으로 반증됐다 —
    GitHub 은 구 commit_id 를 **200 으로 수락**하므로 422 는 head 이동에서 오지 않는다(실제 사유는
    self-approval·존재하지 않는 commitOID 등). head 드리프트는 이제 `HeadMovedError` 가 POST
    **전에** 잡는다(`test_approve_head_binding.py`). 여기서는 (a) gate_decision 미기록 (b) 진짜
    실패를 은폐하지 않도록 ERROR 미승격 (c) 원인 날조 금지만 단언한다.
    """
    import logging as _logging  # pylint: disable=import-outside-toplevel
    import httpx  # pylint: disable=import-outside-toplevel
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    ctx = _make_ctx(approve_mode="auto", score=80, commit_sha="movedsha")
    resp = httpx.Response(422, request=httpx.Request("POST", "https://api.github.com/x"))
    err = httpx.HTTPStatusError("422", request=resp.request, response=resp)
    with patch("src.gate.actions.approve.post_github_review", new=AsyncMock(side_effect=err)), \
         patch("src.gate.actions.approve.gate_decision_repo") as mock_gd, \
         patch("src.gate.actions.approve.SessionLocal") as mock_sess:
        mock_sess.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_sess.return_value.__exit__ = MagicMock(return_value=False)
        with caplog.at_level(_logging.INFO, logger="src.gate.actions.approve"):
            await ApproveAction().execute(ctx)
    # gate_decision 은 upsert 미도달 (approve 미기록)
    mock_gd.upsert.assert_not_called()
    # 422 는 ERROR 로 승격하지 않는다 — 진짜 실패(500/네트워크)를 노이즈로 은폐하지 않기 위해
    assert not any(r.levelno >= _logging.ERROR for r in caplog.records), \
        "422 가 ERROR 로 로깅됨 (진짜 실패를 노이즈로 은폐)"
    # 🔴 원인 날조 금지 — 422 를 head 이동으로 단정하면 운영자가 엉뚱한 곳을 판다 (owed #1072)
    assert not any("head moved" in r.message for r in caplog.records), \
        "422 를 'head moved' 로 단정 — 실측상 422 는 head 이동에서 오지 않는다"
    assert any("422" in r.message for r in caplog.records), "422 사실 자체가 로깅되지 않음"


@pytest.mark.asyncio
async def test_approve_action_auto_non_422_error_still_logged_as_error(caplog):
    """🔴 422 가 아닌 실패(500/네트워크)는 여전히 ERROR — 진짜 실패는 강등하지 않음."""
    import logging as _logging  # pylint: disable=import-outside-toplevel
    import httpx  # pylint: disable=import-outside-toplevel
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    ctx = _make_ctx(approve_mode="auto", score=80, commit_sha="sha")
    err = httpx.ConnectError("network down")
    with patch("src.gate.actions.approve.post_github_review", new=AsyncMock(side_effect=err)), \
         patch("src.gate.actions.approve.gate_decision_repo"), \
         patch("src.gate.actions.approve.SessionLocal") as mock_sess:
        mock_sess.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_sess.return_value.__exit__ = MagicMock(return_value=False)
        with caplog.at_level(_logging.INFO, logger="src.gate.actions.approve"):
            await ApproveAction().execute(ctx)
    assert any(r.levelno >= _logging.ERROR for r in caplog.records), \
        "422 아닌 실패가 ERROR 로 로깅되지 않음"


@pytest.mark.asyncio
async def test_approve_action_semi_auto_calls_send_gate_request():
    """semi-auto 모드에서 execute()가 send_gate_request를 호출해야 한다."""
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    ctx = _make_ctx(approve_mode="semi-auto", score=75)
    with patch("src.gate.actions.approve.send_gate_request", new=AsyncMock()) as mock_gate, \
         patch("src.gate.actions.approve._score_from_result", return_value=MagicMock()):
        await ApproveAction().execute(ctx)
    mock_gate.assert_awaited_once()


@pytest.mark.asyncio
async def test_approve_action_semi_auto_skips_when_ai_review_failed():
    """🔴 C6: AI 리뷰 실제 실패(api_error/parse_error) 시 semi-auto 승인 요청 미발송.

    인플레 기본 점수를 사람에게 승인 버튼으로 노출하면 오해된 점수로 approve+merge 될 수
    있으므로 발송하지 않는다 (_run_auto 가드 대칭 — 이전엔 자동 경로에만 가드 존재).
    """
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    cfg = _make_config(approve_mode="semi-auto")
    cfg.notify_chat_id = "-100123"
    ctx = GateContext(
        repo_name="owner/repo", pr_number=42, analysis_id=1,
        result={"score": 89, "ai_review_status": "api_error"},  # 인플레 default, 실제 AI 실패
        github_token="ghp_test", config=cfg, score=89,
    )
    with patch("src.gate.actions.approve.send_gate_request", new=AsyncMock()) as mock_gate:
        await ApproveAction().execute(ctx)
    mock_gate.assert_not_awaited()


_PARTIAL = pytest.mark.parametrize("marker", ["static_analysis_incomplete", "ai_review_truncated"])


def _partial_ctx(mode, score, **result):
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    return GateContext(
        repo_name="owner/repo", pr_number=42, analysis_id=1, commit_sha="abc123",
        result={"score": score, "grade": "D", **result}, github_token="ghp_test",
        config=_make_config(approve_mode=mode), score=score)


async def _run_approve(ctx):
    """ApproveAction 을 돌리고 (리뷰 게시, Telegram 전송, 결정 기록) mock 을 돌려준다."""
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    with patch("src.gate.actions.approve.post_github_review", new=AsyncMock()) as review, \
         patch("src.gate.telegram_gate.telegram_post_message", new=AsyncMock()) as telegram, \
         patch("src.gate.actions.approve.gate_decision_repo") as decisions, \
         patch("src.gate.actions.approve.resolve_notification_language", return_value="ko"), \
         patch("src.gate.actions.approve.shared_origin", new=AsyncMock(return_value=True)), \
         patch("src.gate.actions.approve.settings") as settings, \
         patch("src.gate.actions.approve.SessionLocal"):
        settings.telegram_bot_token = "123:ABC"
        await ApproveAction().execute(ctx)
    return review, telegram, decisions


@pytest.mark.asyncio
@_PARTIAL
async def test_a_partial_result_below_the_reject_threshold_still_requests_changes(marker):
    """🔴 일부만 본 결과라도 반려 기준 아래면 «변경 요청» 을 낸다 — 못 본 부분이 있다는 말을 함께 적는다."""
    review, _, decisions = await _run_approve(_partial_ctx("auto", 30, **{marker: True}))
    review.assert_awaited_once()
    assert review.await_args.args[3] == "reject"
    assert "일부만 보고" in review.await_args.args[4]
    assert decisions.upsert.call_args.args[2] == "reject"


@pytest.mark.asyncio
@_PARTIAL
@pytest.mark.parametrize("score", [50, 69, 70, 100])
async def test_a_partial_result_is_never_approved_on_its_own(marker, score):
    """🔴 반려 기준(50) 이상이면 지금처럼 아무 결정도 하지 않는다 — 승인 기준(70)을 넘어도 승인하지 않는다."""
    review, _, decisions = await _run_approve(_partial_ctx("auto", score, **{marker: True}))
    review.assert_not_awaited()
    decisions.upsert.assert_not_called()


@pytest.mark.asyncio
async def test_a_failed_ai_review_does_not_request_changes_either():
    """AI 리뷰가 실패하면 점수의 큰 몫이 기본값이다 — 기준 아래여도, 일부만 본 표시가 함께 있어도 행동하지 않는다."""
    ctx = _partial_ctx("auto", 30, ai_review_status="api_error", static_analysis_incomplete=True)
    review, _, _ = await _run_approve(ctx)
    review.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_whole_result_does_not_claim_to_be_partial():
    """대조군 — 전부 본 결과의 «변경 요청» 과 Telegram 요청에는 «일부만» 이라는 말이 없다."""
    review, _, _ = await _run_approve(_partial_ctx("auto", 30))
    assert "일부만" not in review.await_args.args[4]
    _, telegram, _ = await _run_approve(_partial_ctx("semi-auto", 30))
    assert "일부만" not in telegram.await_args.args[2]["text"]


@pytest.mark.asyncio
@_PARTIAL
@pytest.mark.parametrize("score", [30, 90])
async def test_a_partial_result_is_sent_to_a_person_with_the_fact_stated(marker, score):
    """🔴 반자동 요청은 나간다 — 일부만 봤다는 것과, 승인해도 앱이 머지하지는 않는다는 것을 적어서."""
    _, telegram, _ = await _run_approve(_partial_ctx("semi-auto", score, **{marker: True}))
    telegram.assert_awaited_once()
    payload = telegram.await_args.args[2]
    assert "일부만 보고" in payload["text"]
    assert "머지하지는 않습니다" in payload["text"]
    assert len(payload["reply_markup"]["inline_keyboard"][0]) == 2


@pytest.mark.asyncio
async def test_approve_action_auto_skips_when_static_analysis_incomplete():
    """정적분석 불완전(타임아웃) 시 score 충족이어도 post_github_review 를 호출하지 않아야 한다.
    Must not call post_github_review even when score qualifies, if static analysis is incomplete.

    result["static_analysis_incomplete"]=True → 인플레 점수의 auto-approve 차단 (#779 approve 경로 확장).
    """
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    cfg = _make_config(approve_mode="auto")
    ctx = GateContext(
        repo_name="owner/repo", pr_number=42, analysis_id=1,
        result={"score": 90, "static_analysis_incomplete": True},  # 90 >= threshold(70) 이나 불완전
        github_token="ghp_test", config=cfg, score=90,
    )
    with patch("src.gate.actions.approve.post_github_review", new=AsyncMock()) as mock_review, \
         patch("src.gate.actions.approve.gate_decision_repo"), \
         patch("src.gate.actions.approve.SessionLocal") as mock_sess:
        mock_sess.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_sess.return_value.__exit__ = MagicMock(return_value=False)
        await ApproveAction().execute(ctx)
    mock_review.assert_not_awaited()


@pytest.mark.asyncio
async def test_approve_action_auto_skips_when_ai_review_truncated():
    """🔴 C22: AI 리뷰 diff 절단(truncated) 시 score 충족이어도 auto-approve 보류 (static 가드 대칭).
    절단된 부분 미검토로 점수가 인플레될 수 있어 결정을 내리지 않는다.
    """
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    cfg = _make_config(approve_mode="auto")
    ctx = GateContext(
        repo_name="owner/repo", pr_number=42, analysis_id=1,
        result={"score": 90, "ai_review_truncated": True},  # 90 >= threshold(70) 이나 diff 절단
        github_token="ghp_test", config=cfg, score=90,
    )
    with patch("src.gate.actions.approve.post_github_review", new=AsyncMock()) as mock_review, \
         patch("src.gate.actions.approve.gate_decision_repo"), \
         patch("src.gate.actions.approve.SessionLocal") as mock_sess:
        mock_sess.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_sess.return_value.__exit__ = MagicMock(return_value=False)
        await ApproveAction().execute(ctx)
    mock_review.assert_not_awaited()


@pytest.mark.asyncio
async def test_approve_action_auto_skips_when_ai_review_failed():
    """AI 리뷰 실제 실패(api_error/parse_error) 시 score 충족이어도 auto-approve 보류.
    Hold auto-approve when the AI review genuinely failed — neutral defaults inflate the score.

    result["ai_review_status"]="api_error" → 미수행 AI 점수의 auto-approve 차단 (#8 fail-closed).
    """
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    cfg = _make_config(approve_mode="auto")
    ctx = GateContext(
        repo_name="owner/repo", pr_number=42, analysis_id=1,
        # 90 >= threshold(70) 이나 AI 리뷰 실패 → 차단
        result={"score": 90, "ai_review_status": "api_error"},
        github_token="ghp_test", config=cfg, score=90,
    )
    with patch("src.gate.actions.approve.post_github_review", new=AsyncMock()) as mock_review, \
         patch("src.gate.actions.approve.gate_decision_repo"), \
         patch("src.gate.actions.approve.SessionLocal") as mock_sess:
        mock_sess.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_sess.return_value.__exit__ = MagicMock(return_value=False)
        await ApproveAction().execute(ctx)
    mock_review.assert_not_awaited()


@pytest.mark.asyncio
async def test_approve_action_auto_proceeds_when_ai_no_api_key():
    """AI 리뷰 의도적 미수행(no_api_key)은 실패가 아니므로 auto-approve 보존 (회귀 가드).
    Intentional AI skip (no_api_key) is not a failure — auto-approve must still proceed.
    """
    from src.gate.actions.approve import ApproveAction  # pylint: disable=import-outside-toplevel
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    cfg = _make_config(approve_mode="auto")
    ctx = GateContext(
        repo_name="owner/repo", pr_number=42, analysis_id=1,
        result={"score": 90, "ai_review_status": "no_api_key"},  # 의도적 미수행 — 차단 대상 아님
        github_token="ghp_test", config=cfg, score=90,
    )
    with patch("src.gate.actions.approve.post_github_review", new=AsyncMock()) as mock_review, \
         patch("src.gate.actions.approve.gate_decision_repo"), \
         patch("src.gate.actions.approve.resolve_notification_language", return_value="en"), \
         patch("src.gate.actions.approve.SessionLocal") as mock_sess:
        mock_sess.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_sess.return_value.__exit__ = MagicMock(return_value=False)
        await ApproveAction().execute(ctx)
    mock_review.assert_awaited_once()


# ─── AutoMergeAction ─────────────────────────────────────────────────────────

def test_auto_merge_action_is_applicable_when_enabled():
    """auto_merge=True이면 is_applicable이 True여야 한다."""
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel
    assert AutoMergeAction().is_applicable(_make_config(auto_merge=True)) is True


def test_auto_merge_action_is_not_applicable_when_disabled():
    """auto_merge=False이면 is_applicable이 False여야 한다."""
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel
    assert AutoMergeAction().is_applicable(_make_config(auto_merge=False)) is False


@pytest.mark.asyncio
async def test_auto_merge_action_execute_delegates_to_impl():
    """execute()가 score >= merge_threshold이면 engine._run_auto_merge에 위임해야 한다."""
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel
    ctx = _make_ctx(auto_merge=True, score=90)  # 90 >= threshold(80)
    # Action은 engine._run_auto_merge에 위임 → engine 네임스페이스로 패치
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as mock_impl:
        await AutoMergeAction().execute(ctx)
    mock_impl.assert_awaited_once()


@pytest.mark.asyncio
async def test_auto_merge_action_skips_when_static_analysis_incomplete():
    """정적분석 불완전(타임아웃) 시 score 충족이어도 _run_auto_merge 를 호출하지 않아야 한다.

    result["static_analysis_incomplete"]=True → 미분석 코드 자동 머지 차단 (auto-merge 안전성).
    """
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    cfg = _make_config(auto_merge=True)
    ctx = GateContext(
        repo_name="owner/repo", pr_number=42, analysis_id=1,
        result={"score": 90, "static_analysis_incomplete": True},  # 90 >= threshold 이나 불완전
        github_token="ghp_test", config=cfg, score=90,
    )
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as mock_impl:
        await AutoMergeAction().execute(ctx)
    mock_impl.assert_not_awaited()


@pytest.mark.asyncio
async def test_auto_merge_action_skips_when_ai_review_truncated():
    """🔴 C22: AI 리뷰 diff 절단(truncated) 시 score 충족이어도 _run_auto_merge 미호출 (static 가드 대칭).
    절단된 부분 미검토로 점수가 인플레될 수 있어 자동 머지하지 않는다.
    """
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    cfg = _make_config(auto_merge=True)
    ctx = GateContext(
        repo_name="owner/repo", pr_number=42, analysis_id=1,
        result={"score": 90, "ai_review_truncated": True},  # 90 >= threshold 이나 diff 절단
        github_token="ghp_test", config=cfg, score=90,
    )
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as mock_impl:
        await AutoMergeAction().execute(ctx)
    mock_impl.assert_not_awaited()


@pytest.mark.asyncio
async def test_auto_merge_action_skips_when_ai_review_failed():
    """AI 리뷰 실제 실패(api_error/parse_error) 시 score 충족이어도 _run_auto_merge 미호출.

    result["ai_review_status"]="parse_error" → 미수행 AI 점수의 자동 머지 차단 (#8 fail-closed).
    """
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    cfg = _make_config(auto_merge=True)
    ctx = GateContext(
        repo_name="owner/repo", pr_number=42, analysis_id=1,
        result={"score": 90, "ai_review_status": "parse_error"},  # 90 >= threshold 이나 AI 실패
        github_token="ghp_test", config=cfg, score=90,
    )
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as mock_impl:
        await AutoMergeAction().execute(ctx)
    mock_impl.assert_not_awaited()


@pytest.mark.asyncio
async def test_auto_merge_action_proceeds_when_ai_no_api_key():
    """AI 의도적 미수행(no_api_key)은 차단 대상 아님 — 자동 머지 보존 (회귀 가드)."""
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel
    from src.gate.actions import GateContext  # pylint: disable=import-outside-toplevel
    cfg = _make_config(auto_merge=True)
    ctx = GateContext(
        repo_name="owner/repo", pr_number=42, analysis_id=1,
        result={"score": 90, "ai_review_status": "no_api_key"},  # 의도적 미수행 — 차단 대상 아님
        github_token="ghp_test", config=cfg, score=90,
    )
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as mock_impl:
        await AutoMergeAction().execute(ctx)
    mock_impl.assert_awaited_once()


@pytest.mark.asyncio
async def test_auto_merge_action_delegates_to_the_engine():
    """🔴 `execute()` 는 **엔진에 위임**한다 — 점수 판정은 엔진이 한다 (감사 B6, #1519).

    이 테스트의 옛 판은 `_run_auto_merge_action_impl` 의 mock 에
    `assert_not_awaited()` 를 걸었다. 그런데 `execute()` 는 그 함수를 **부르지 않는다** —
    `engine._run_auto_merge` 를 직접 부른다. 그래서 단언이 **어떤 점수에서도 참**이었다
    (실측: 70·95·100·999 전부 통과). 그 스텁은 이 테스트의 patch 대상이 해소되게
    하려고만 살아 있었고, 소스 주석도 「더 이상 필요 없음」이라 적었다.

    이제 위임 자체를 고정한다. **임계값 동작은 엔진 쪽 테스트가 봉인한다**
    (`engine.py` 의 `score >= config.merge_threshold` 를 제거하면
    `test_engine_verifier_guard.py::test_below_threshold_skips_verifier_guard` 가 red).

    The old assertion targeted a function execute() never calls.
    """
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel

    # 🔴 commit_sha 를 **비-None** 으로 준다 — 기본값 None 이면 `analyzed_sha` 단언이
    # `None == None` 이라 kwarg 를 빼도 통과한다(공허). Grok 지적, session 01a03d89.
    ctx = _make_ctx(auto_merge=True, score=70, commit_sha="deadbeef")
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as mock_engine:
        await AutoMergeAction().execute(ctx)

    mock_engine.assert_awaited_once()
    args = mock_engine.await_args.args
    assert args[4] == 70, (
        f"엔진에 점수가 그대로 전달되지 않았다: {args[4]!r} — "
        "판정을 엔진이 하려면 원본 점수가 가야 한다"
    )
    kwargs = mock_engine.await_args.kwargs
    assert kwargs.get("analyzed_sha") == "deadbeef", (
        f"analyzed_sha 가 전달되지 않았다({kwargs.get('analyzed_sha')!r}) — "
        "엔진이 머지 직전 head 와 비교하지 못해 분석 중 push 된 커밋이 옛 점수로 머지된다"
    )


async def test_auto_merge_action_blocks_when_the_ai_review_could_not_be_parsed():
    """🔴 AI 리뷰 파싱 실패(`parse_error`)도 차단한다 — `api_error` 와 같은 축이다.

    Grok 이 새 4건이 `api_error` 만 덮는다고 짚었다(session 01a03d89).
    """
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel

    ctx = _make_ctx(auto_merge=True, score=95)
    ctx.result["ai_review_status"] = "parse_error"
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as mock_engine:
        await AutoMergeAction().execute(ctx)
    mock_engine.assert_not_awaited()


async def test_auto_merge_action_proceeds_on_an_intentional_ai_skip():
    """🔴 대조군 — 의도된 skip(`no_api_key` 등)은 **차단이 아니다.**

    실패와 skip 을 섞으면 AI 리뷰를 끈 리포에서 auto-merge 가 통째로 죽는다.
    """
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel

    ctx = _make_ctx(auto_merge=True, score=95, commit_sha="cafe")
    ctx.result["ai_review_status"] = "no_api_key"
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as mock_engine:
        await AutoMergeAction().execute(ctx)
    mock_engine.assert_awaited_once()


async def test_auto_merge_action_blocks_on_truncated_ai_review():
    """🔴 AI 리뷰 diff 가 잘렸으면 엔진을 부르지 않는다 — 안 본 부분이 점수를 인플레한다."""
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel

    ctx = _make_ctx(auto_merge=True, score=95)
    ctx.result["ai_review_truncated"] = True
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as mock_engine:
        await AutoMergeAction().execute(ctx)
    mock_engine.assert_not_awaited()


async def test_auto_merge_action_blocks_when_the_ai_review_failed():
    """🔴 AI 리뷰가 실패했으면 엔진을 부르지 않는다 — 중립-고점 기본값이 점수를 올린다."""
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel

    ctx = _make_ctx(auto_merge=True, score=95)
    ctx.result["ai_review_status"] = "api_error"
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as mock_engine:
        await AutoMergeAction().execute(ctx)
    mock_engine.assert_not_awaited()


async def test_auto_merge_action_blocks_when_static_analysis_is_incomplete():
    """🔴 정적분석 불완전이면 **엔진을 부르지 않는다** — `execute()` 자신의 유일한 판정이다.

    이것이 `execute()` 가 실제로 하는 결정이고, 옛 테스트는 이 축을 전혀 안 봤다.
    """
    from src.gate.actions.auto_merge import AutoMergeAction  # pylint: disable=import-outside-toplevel

    ctx = _make_ctx(auto_merge=True, score=95)
    ctx.result["static_analysis_incomplete"] = True
    with patch("src.gate.engine._run_auto_merge", new=AsyncMock()) as mock_engine:
        await AutoMergeAction().execute(ctx)

    mock_engine.assert_not_awaited()
