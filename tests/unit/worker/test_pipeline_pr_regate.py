"""PR 은 PR 전체를 본 분석으로만 게이트한다.

같은 head SHA 로 push 와 pull_request 가 함께 온다. push 분석은 head 커밋 하나만 보므로 그 결과로 PR 을 판정하면
나머지 커밋은 보지 않은 채 승인 · 머지된다. PR 이벤트는 그 행을 전체 분석으로 제자리 교체하고 한 번 게이트한다.
A PR is gated only on an analysis of the whole PR: a push row covers just the head commit, so the PR event
supersedes it in place, gates once, and does not notify again.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import create_engine, event as sa_event, text
from sqlalchemy.orm import sessionmaker

# DB Base 및 ORM 모델 import (conftest.py가 환경변수 주입 후 실행)
from src.database import Base
from src.models.repository import Repository
from src.models.user import User
from src.models.analysis import Analysis
from src.scorer.calculator import ScoreResult
from src.analyzer.io.ai_review import AiReviewResult
from src.github_client.diff import ChangedFile


# ---------------------------------------------------------------------------
# 공용 픽스처
# Shared fixtures.
# ---------------------------------------------------------------------------

@pytest.fixture
def sqlite_db():
    """SQLite in-memory DB 세션 — Repository·Analysis ORM 테이블 포함."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture
def base_repo(sqlite_db):
    """owner/testrepo Repository를 SQLite DB에 미리 등록해 반환한다."""
    owner = User(github_id="7", github_login="o", email="o@x.test", display_name="o", github_access_token="ghp_test")
    repo = Repository(full_name="owner/testrepo", telegram_chat_id="-100test", owner=owner)
    sqlite_db.add(repo)
    sqlite_db.commit()
    sqlite_db.refresh(repo)
    return repo


@pytest.fixture
def mock_score_result():
    return ScoreResult(
        total=78, grade="B",
        code_quality_score=22, security_score=18,
        breakdown={
            "code_quality": 22, "security": 18,
            "commit_message": 13, "ai_review": 18, "test_coverage": 7,
        },
    )


@pytest.fixture
def mock_ai_result():
    return AiReviewResult(
        commit_score=13, ai_score=18, test_score=7,
        summary="Looks reasonable", suggestions=[],
    )


@pytest.fixture
def mock_files():
    return [ChangedFile("app.py", "x = 1\n", "@@ +1 @@")]


# ---------------------------------------------------------------------------
# 공용 mock helper — run_analysis_pipeline의 외부 의존성 일괄 패치
# ---------------------------------------------------------------------------

def _make_mock_session_cls(sqlite_db):
    """SessionLocal()이 sqlite_db 세션을 반환하도록 context-manager mock을 구성한다."""
    mock_session_cls = MagicMock()
    mock_session_cls.return_value.__enter__ = MagicMock(return_value=sqlite_db)
    mock_session_cls.return_value.__exit__ = MagicMock(return_value=False)
    return mock_session_cls


# ---------------------------------------------------------------------------
# 시나리오 A: push 행이 있는 SHA 의 PR — 전체 분석으로 교체하고 그 결과로 게이트한다
# Scenario A: a push row exists for the PR's SHA — supersede it and gate on the full result.
# ---------------------------------------------------------------------------

def _push_row(db, repo, sha="abc123", **over):
    row = Analysis(**{
        "repo_id": repo.id, "commit_sha": sha, "commit_message": "feat: push commit", "pr_number": None,
        "score": 95, "grade": "A", "result": {"source": "push", "score": 95}, **over,
    })
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _event(sha="abc123", number=42):
    return {
        "repository": {"full_name": "owner/testrepo"},
        "number": number,
        "pull_request": {"head": {"sha": sha}, "title": "feat: my PR", "body": ""},
    }


async def _run(db, event, data, *, files, score, ai, during_review=None):
    """파이프라인을 돌리고 (게이트, 알림, PR 파일 수집) mock 을 돌려준다.

    `during_review` 는 AI 리뷰가 도는 사이에 끼어드는 일 — 두 이벤트의 경합을 만든다.
    """
    async def _review(*_args, **_kwargs):
        if during_review:
            during_review()
        return ai

    with (
        patch("src.worker.pipeline.SessionLocal", _make_mock_session_cls(db)),
        patch("src.worker.pipeline.get_pr_files", return_value=files) as pr_files,
        patch("src.worker.pipeline.get_push_files", return_value=files),
        patch("src.worker.pipeline.review_code", _review),
        patch("src.worker.pipeline.calculate_score", return_value=score),
        patch("src.worker.pipeline.run_gate_check", new_callable=AsyncMock) as gate,
        patch("src.worker.pipeline.build_notification_tasks", return_value=([], [])) as notify,
        patch("src.worker.pipeline.settings") as mock_settings,
        patch("src.worker.pipeline._run_static_analysis", new_callable=AsyncMock, return_value=[]),
    ):
        mock_settings.telegram_chat_id = "-100test"
        mock_settings.anthropic_api_key = "sk-test"
        from src.worker.pipeline import run_analysis_pipeline
        await run_analysis_pipeline(event, data)
    return gate, notify, pr_files


def _assert_gated_on_the_whole_pr(db, row_id, gate, notify):
    """행은 그대로 하나, 내용은 PR 전체 분석, 게이트는 그 결과로 한 번, 알림은 더 가지 않는다."""
    rows = db.query(Analysis).all()
    assert [r.id for r in rows] == [row_id], "행을 새로 만들면 피드백 · 결정이 가리키는 행이 갈린다"
    db.refresh(rows[0])
    assert (rows[0].pr_number, rows[0].score, rows[0].result["source"]) == (42, 78, "pr")
    gate.assert_awaited_once()
    seen = gate.await_args.kwargs
    assert (seen["pr_number"], seen["analysis_id"], seen["commit_sha"]) == (42, row_id, "abc123")
    assert (seen["result"]["source"], seen["result"]["score"]) == ("pr", 78), "커밋 하나만 본 결과로 PR 을 판정했다"
    notify.assert_not_called()


async def test_cli_row_is_superseded_gated_and_announced(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """대조군 — CLI 훅 행은 알린 적이 없으므로, 같은 교체라도 알림이 한 번 간다."""
    row = _push_row(sqlite_db, base_repo, result={"source": "cli", "score": 95})
    gate, notify, _ = await _run(
        sqlite_db, "pull_request", _event(), files=mock_files, score=mock_score_result, ai=mock_ai_result)
    sqlite_db.refresh(row)
    assert (row.pr_number, row.score, row.result["source"]) == (42, 78, "pr")
    gate.assert_awaited_once()
    notify.assert_called_once()


async def test_pr_after_push_is_gated_on_the_whole_pr(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """push 분석이 끝난 SHA 로 PR 이 열리면 PR 전체를 분석해 그 결과로 게이트한다."""
    row_id = _push_row(sqlite_db, base_repo).id
    gate, notify, pr_files = await _run(
        sqlite_db, "pull_request", _event(), files=mock_files, score=mock_score_result, ai=mock_ai_result)
    pr_files.assert_called_once()
    _assert_gated_on_the_whole_pr(sqlite_db, row_id, gate, notify)


async def test_the_replaced_analysis_counts_on_the_day_it_ran(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """🔴 push 날의 행을 PR 분석이 교체하면 저장 시각도 분석한 시각이다 — 옛 날의 점수로 집계되지 않는다."""
    from datetime import timedelta

    from src.shared.time_utils import now_naive_utc
    row = _push_row(sqlite_db, base_repo)
    row.created_at = now_naive_utc() - timedelta(days=40)
    sqlite_db.commit()
    row_id, before = row.id, now_naive_utc()
    await _run(sqlite_db, "pull_request", _event(), files=mock_files, score=mock_score_result,
               ai=mock_ai_result)
    sqlite_db.expire_all()
    (saved,) = sqlite_db.query(Analysis).all()
    assert saved.id == row_id and saved.result["source"] == "pr", "교체되지 않았다 — 이 시험이 재는 것이 없다"
    assert before <= saved.created_at <= now_naive_utc()


async def test_push_saved_during_the_pr_analysis_does_not_win(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """두 이벤트가 겹쳐 push 가 먼저 저장돼도 — 운영에서 늘 나는 순서 — PR 전체 결과를 버리지 않는다."""
    ids = []
    gate, notify, _ = await _run(
        sqlite_db, "pull_request", _event(), files=mock_files, score=mock_score_result, ai=mock_ai_result,
        during_review=lambda: ids.append(_push_row(sqlite_db, base_repo).id))
    _assert_gated_on_the_whole_pr(sqlite_db, ids[0], gate, notify)


async def test_push_never_replaces_a_pr_row(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """반대 순서 — PR 결과가 먼저 저장됐으면 늦게 끝난 push 가 그것을 덮지도, 다시 게이트하지도 않는다."""
    row = []
    gate, notify, _ = await _run(
        sqlite_db, "push",
        {"repository": {"full_name": "owner/testrepo"}, "after": "abc123",
         "head_commit": {"id": "abc123", "message": "m"}, "commits": [{"id": "abc123", "message": "m"}]},
        files=mock_files, score=mock_score_result, ai=mock_ai_result,
        during_review=lambda: row.append(_push_row(
            sqlite_db, base_repo, pr_number=42, score=60, result={"source": "pr", "score": 60})))
    assert row, "전제 붕괴 — push 분석이 리뷰까지 가지 않았다"
    sqlite_db.refresh(row[0])
    assert (row[0].score, row[0].result["source"], row[0].pr_number) == (60, "pr", 42)
    gate.assert_not_awaited()
    notify.assert_not_called()


@pytest.mark.parametrize("source", ["pr", "push"])
async def test_row_gated_for_another_pr_is_left_alone(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files, source, caplog
):
    """이미 다른 PR 이 쓴 행은 뺏지 않는다(first-writer-wins) — 옛 방식으로 push 결과에 PR 번호가 붙은 행도 같다."""
    row = _push_row(sqlite_db, base_repo, pr_number=10, result={"source": source, "score": 95})
    with caplog.at_level("WARNING", logger="src.worker.pipeline"):
        gate, notify, pr_files = await _run(
            sqlite_db, "pull_request", _event(number=11), files=mock_files, score=mock_score_result, ai=mock_ai_result)
    sqlite_db.refresh(row)
    assert (row.pr_number, row.score) == (10, 95)
    pr_files.assert_not_called()
    gate.assert_not_awaited()
    notify.assert_not_called()
    assert "already gated for PR #10" in caplog.text


async def test_another_pr_claiming_the_row_first_wins(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """분석하는 사이 같은 SHA 의 다른 PR 이 행을 가져갔으면 진 쪽은 덮지도 게이트하지도 않는다."""
    row = _push_row(sqlite_db, base_repo)

    def _other_pr_wins():
        row.pr_number, row.score, row.result = 10, 60, {"source": "pr", "score": 60}
        sqlite_db.commit()

    gate, notify, _ = await _run(
        sqlite_db, "pull_request", _event(), files=mock_files, score=mock_score_result, ai=mock_ai_result,
        during_review=_other_pr_wins)
    sqlite_db.refresh(row)
    assert (row.pr_number, row.score) == (10, 60)
    gate.assert_not_awaited()
    notify.assert_not_called()


# ---------------------------------------------------------------------------
# 시나리오 B: PR 이벤트가 신규 SHA로 직접 도착 — 기존 정상 경로 유지
# Scenario B: PR event arrives directly with a new SHA — existing happy path preserved.
# ---------------------------------------------------------------------------

async def test_scenario_b_new_sha_pr_event_creates_analysis_and_calls_gate(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """SHA=xyz999로 기존 Analysis가 없을 때 PR 이벤트가 도착하면
    새 Analysis(pr_number=43)를 생성하고 run_gate_check를 호출해야 한다."""

    # Given: SHA=xyz999 Analysis가 DB에 없음
    pr_data = {
        "repository": {"full_name": "owner/testrepo"},
        "number": 43,
        "pull_request": {
            "head": {"sha": "xyz999"},
            "title": "feat: brand new PR",
            "body": "",
        },
    }

    mock_session_cls = _make_mock_session_cls(sqlite_db)

    with (
        patch("src.worker.pipeline.SessionLocal", mock_session_cls),
        patch("src.worker.pipeline.get_pr_files", return_value=mock_files),
        patch("src.worker.pipeline.review_code", new_callable=AsyncMock, return_value=mock_ai_result),
        patch("src.worker.pipeline.calculate_score", return_value=mock_score_result),
        patch("src.worker.pipeline.run_gate_check", new_callable=AsyncMock) as mock_gate,
        patch("src.worker.pipeline.settings") as mock_settings,
        patch("src.worker.pipeline._run_static_analysis",
              new_callable=AsyncMock, return_value=[]),
    ):
        mock_settings.telegram_bot_token = "123:ABC"
        mock_settings.telegram_chat_id = "-100test"
        mock_settings.anthropic_api_key = "sk-test"

        from src.worker.pipeline import run_analysis_pipeline
        await run_analysis_pipeline("pull_request", pr_data)

    # Then: 새 Analysis가 pr_number=43으로 생성되어야 한다
    saved = (
        sqlite_db.query(Analysis)
        .filter_by(commit_sha="xyz999", repo_id=base_repo.id)
        .first()
    )
    assert saved is not None, "새 Analysis가 DB에 생성되지 않았습니다"
    assert saved.pr_number == 43

    # Then: run_gate_check가 호출되어야 한다
    mock_gate.assert_called_once()
    gate_kwargs = mock_gate.call_args.kwargs
    assert gate_kwargs["pr_number"] == 43
    assert gate_kwargs["repo_name"] == "owner/testrepo"


# ---------------------------------------------------------------------------
# 시나리오 C: 동일 SHA + 동일 pr_number 재수신 — gate 재실행 없이 skip
# ---------------------------------------------------------------------------

async def test_scenario_c_same_sha_same_pr_number_skips_gate(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """동일 SHA의 Analysis(pr_number=42)가 이미 존재할 때
    같은 pr_number=42 PR 이벤트를 다시 수신하면
    run_gate_check를 호출하지 않아야 한다 (이미 처리 완료)."""

    # Given: SHA=abc123의 Analysis(pr_number=42)가 이미 존재
    existing_analysis = Analysis(
        repo_id=base_repo.id,
        commit_sha="abc123",
        commit_message="feat: already gated",
        pr_number=42,
        score=78,
        grade="B",
        result={"source": "pr"},
    )
    sqlite_db.add(existing_analysis)
    sqlite_db.commit()

    pr_data = {
        "repository": {"full_name": "owner/testrepo"},
        "number": 42,
        "pull_request": {
            "head": {"sha": "abc123"},
            "title": "feat: already gated",
            "body": "",
        },
    }

    mock_session_cls = _make_mock_session_cls(sqlite_db)

    with (
        patch("src.worker.pipeline.SessionLocal", mock_session_cls),
        patch("src.worker.pipeline.get_pr_files", return_value=mock_files),
        patch("src.worker.pipeline.review_code", new_callable=AsyncMock, return_value=mock_ai_result),
        patch("src.worker.pipeline.calculate_score", return_value=mock_score_result),
        patch("src.worker.pipeline.run_gate_check", new_callable=AsyncMock) as mock_gate,
        patch("src.worker.pipeline.build_notification_tasks", return_value=([], [])),
        patch("src.worker.pipeline.settings") as mock_settings,
        patch("src.worker.pipeline._run_static_analysis",
              new_callable=AsyncMock, return_value=[]),
    ):
        mock_settings.telegram_bot_token = "123:ABC"
        mock_settings.telegram_chat_id = "-100test"
        mock_settings.anthropic_api_key = "sk-test"

        from src.worker.pipeline import run_analysis_pipeline
        await run_analysis_pipeline("pull_request", pr_data)

    # Then: run_gate_check는 호출되지 않아야 한다 (이미 동일 pr_number로 처리됨)
    mock_gate.assert_not_called()

    # Then: Analysis.pr_number는 그대로 42여야 한다
    sqlite_db.refresh(existing_analysis)
    assert existing_analysis.pr_number == 42


# ---------------------------------------------------------------------------
# 시나리오 D: PR 의 대상 브랜치가 바뀐다 — head 는 그대로라 같은 SHA 로 다시 온다
# Scenario D: the PR's base changes; the head SHA stays the same.
# ---------------------------------------------------------------------------


def _base_change(number=42):
    return {**_event(number=number), "action": "edited", "changes": {"base": {"ref": {"from": "main"}}}}


def _waiting_merge(db, analysis_id, pr_number=42):
    from src.models.merge_retry import MergeRetryQueue
    from src.repositories import merge_retry_repo
    merge_retry_repo.enqueue_or_bump(
        db, repo_full_name="owner/testrepo", pr_number=pr_number, commit_sha="abc123", analysis_id=analysis_id,
        score=95, threshold_at_enqueue=75, notify_chat_id=None)
    return db.query(MergeRetryQueue).filter_by(pr_number=pr_number).one()


async def test_a_new_base_reanalyzes_and_replaces_the_old_verdict(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """같은 PR 이 쓴 행이라도 새 대상 기준으로 다시 분석해 교체한다 — 예전 결정과 대기 중인 머지는 남지 않는다."""
    from src.models.gate_decision import GateDecision
    row = _push_row(sqlite_db, base_repo, pr_number=42, result={"source": "pr", "score": 95})
    sqlite_db.add(GateDecision(analysis_id=row.id, decision="approve", mode="manual", state="posted"))
    sqlite_db.commit()
    mine, other = _waiting_merge(sqlite_db, row.id), _waiting_merge(sqlite_db, row.id, pr_number=7)

    gate, notify, pr_files = await _run(
        sqlite_db, "pull_request", _base_change(), files=mock_files, score=mock_score_result, ai=mock_ai_result)

    pr_files.assert_called_once()
    for r in (row, mine, other):
        sqlite_db.refresh(r)
    assert (row.pr_number, row.score, row.result["source"]) == (42, 78, "pr")
    assert sqlite_db.query(GateDecision).count() == 0, "예전 대상에 내린 결정이 남으면 새 승인 단추가 «이미 결정됨» 으로 막힌다"
    assert (mine.status, other.status) == ("abandoned", "pending")
    gate.assert_awaited_once()
    assert gate.await_args.kwargs["result"]["score"] == 78
    notify.assert_called_once()


def _discard_logs(caplog):
    return [r.getMessage() for r in caplog.records if "Discarded the gate decision" in r.getMessage()]


async def test_the_discarded_decision_is_logged_with_who_and_when(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files, caplog
):
    """🔴 새 대상 때문에 지운 결정은 무엇을 · 누가 · 언제 정했는지 로그에 남는다(사용자 결정 2026-12-25)."""
    from datetime import datetime

    from src.models.gate_decision import GateDecision
    row = _push_row(sqlite_db, base_repo, pr_number=42, result={"source": "pr", "score": 95})
    sqlite_db.add(GateDecision(analysis_id=row.id, decision="approve", mode="manual", state="posted",
                               decided_by="alice\nFAKE", decided_at=datetime(2026, 12, 24, 3, 4, 5)))
    sqlite_db.commit()
    with caplog.at_level("INFO", logger="src.worker.pipeline"):
        await _run(sqlite_db, "pull_request", _base_change(), files=mock_files, score=mock_score_result,
                   ai=mock_ai_result)
    (line,) = _discard_logs(caplog)
    for part in ("approve", "manual", "alice", "2026-12-24T03:04:05", "#42", "owner/testrepo"):
        assert part in line, f"{part} 이 로그에 없다: {line}"
    assert "\n" not in line, "이름에 든 줄바꿈이 로그 줄을 가른다"
    assert sqlite_db.query(GateDecision).count() == 0


async def test_nothing_is_logged_when_there_was_no_decision(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files, caplog
):
    """대조군 — 지운 결정이 없으면 적지 않는다."""
    _push_row(sqlite_db, base_repo, pr_number=42, result={"source": "pr", "score": 95})
    with caplog.at_level("INFO", logger="src.worker.pipeline"):
        await _run(sqlite_db, "pull_request", _base_change(), files=mock_files, score=mock_score_result,
                   ai=mock_ai_result)
    assert not _discard_logs(caplog)


async def test_a_new_base_wins_over_an_analysis_still_running_for_the_old_one(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """옛 대상으로 돌던 분석이 먼저 저장하고 머지를 예약해도, 새 대상의 결과가 마지막에 남는다."""
    seen = []

    def _old_run_finishes():
        seen.append(_push_row(sqlite_db, base_repo, pr_number=42, result={"source": "pr", "score": 95}))
        seen.append(_waiting_merge(sqlite_db, seen[0].id))

    gate, _, _ = await _run(
        sqlite_db, "pull_request", _base_change(), files=mock_files, score=mock_score_result, ai=mock_ai_result,
        during_review=_old_run_finishes)
    row, waiting = seen
    sqlite_db.refresh(row)
    sqlite_db.refresh(waiting)
    assert (row.score, waiting.status) == (78, "abandoned")
    gate.assert_awaited_once()


async def test_a_new_base_does_not_take_another_prs_row(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """다른 PR 이 쓴 행은 대상이 바뀌어도 뺏지 않는다."""
    row = _push_row(sqlite_db, base_repo, pr_number=10, result={"source": "pr", "score": 95})
    gate, _, pr_files = await _run(
        sqlite_db, "pull_request", _base_change(number=11), files=mock_files, score=mock_score_result, ai=mock_ai_result)
    sqlite_db.refresh(row)
    assert (row.pr_number, row.score) == (10, 95)
    pr_files.assert_not_called()
    gate.assert_not_awaited()


@pytest.mark.parametrize("kind, base", [("pull_request", "release"), ("push", None)])
async def test_the_analysis_records_the_base_it_was_made_against(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files, kind, base
):
    """머지는 이 값과 지금 대상을 견준다 — 게이트가 받는 결과와 저장된 행에 같은 값이 있어야 한다."""
    data = _event()
    data["pull_request"]["base"] = {"ref": "release"}
    if kind == "push":
        data = {"repository": {"full_name": "owner/testrepo"}, "after": "abc123",
                "head_commit": {"id": "abc123", "message": "feat: x"}, "commits": []}
    gate, _, _ = await _run(
        sqlite_db, kind, data, files=mock_files, score=mock_score_result, ai=mock_ai_result)
    row = sqlite_db.query(Analysis).filter_by(commit_sha="abc123").one()
    assert row.result.get("pr_base_ref") == base
    if base:
        assert gate.await_args.kwargs["result"]["pr_base_ref"] == base


async def test_the_verdict_and_the_cancel_commit_together(
    sqlite_db, base_repo, mock_score_result, mock_ai_result, mock_files
):
    """교체된 분석이 보이는 순간 옛 머지 예약은 이미 취소돼 있어야 한다 — 따로 커밋하면 그 틈에 옛 점수로 머지된다."""
    row = _push_row(sqlite_db, base_repo, pr_number=42, result={"source": "pr", "score": 95})
    seen = []

    def _queued_again():
        seen.append(_waiting_merge(sqlite_db, row.id))
        sa_event.listen(sqlite_db, "before_commit", _snapshot)

    def _snapshot(session):
        session.flush()
        score, status = session.execute(text(
            "SELECT a.score, q.status FROM analyses a JOIN merge_retry_queue q ON q.analysis_id = a.id")).one()
        seen.append((score, status))

    try:
        await _run(sqlite_db, "pull_request", _base_change(), files=mock_files, score=mock_score_result,
                   ai=mock_ai_result, during_review=_queued_again)
    finally:
        sa_event.remove(sqlite_db, "before_commit", _snapshot)
    assert (78, "abandoned") in seen
    assert (78, "pending") not in seen
