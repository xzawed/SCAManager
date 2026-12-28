"""CLI 훅 분석이 full 정적분석을 **가리지 못하게** 하는 봉인 (2026-07-30 감사 결정 ①).

CLI hook analyses must not shadow the webhook's full static analysis.

## 왜 필요한가 (실측 사고)

`src/api/hook.py` 는 `calculate_score([], ...)` 로 정적 45/45 를 **무검증 부여**한다(CLI 훅은
분석기를 한 번도 돌리지 않는다). 그 Analysis 행이 `_ensure_repo`/`_save_and_gate` 의
`find_by_sha` dedup 을 만족시키면:

  1. PR 이벤트가 와도 webhook 의 full 정적분석이 **영영 실행되지 않는다**
  2. 그 무검증 결과로 PR 이 gate 된다
  3. 즉 CLI 훅을 설치한 리포는 **PR 이 실제 정적분석 없이 확정**된다

`static_analysis_incomplete` 마커(#1243)가 무검증 머지는 막았지만, 그 부작용으로 semi-auto
승인 버튼까지 막혀 사람이 판단할 창구가 사라졌다. 근본 해결 = **CLI 결과를 게이트 입력으로
쓰지 않고 full 분석으로 교체**한다.

## 봉인 계약

- `_yields_to` 가 dedup 예외·supersede 의 **단일 출처** (갈라지면 full 분석이 매번 재계산됐다가 버려진다).
  PR 이벤트가 push 행을 교체하는 쪽은 `test_pipeline_pr_regate.py` 가 파이프라인 전체로 본다
- 교체는 **제자리(in-place)** — row id 유지로 analysis_feedback·gate_decisions FK 보존
- 교체 후 `source` 가 pr/push 가 되므로 다음 이벤트부터 통상 dedup 재개(무한 재분석 없음)
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GITHUB_WEBHOOK_SECRET", "test_secret")
os.environ.setdefault("GITHUB_TOKEN", "ghp_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123:ABC")
os.environ.setdefault("TELEGRAM_CHAT_ID", "-100123")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.database import Base
from src.models.analysis import Analysis
from src.models.repository import Repository
from src.models.user import User
from src.worker.pipeline import _ensure_repo, _is_cli_only, _yields_to


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _repo(db) -> Repository:
    owner = User(github_id="7", github_login="o", email="o@x.test", display_name="o", github_access_token="ghp_test")
    repo = Repository(full_name="owner/repo", owner=owner)
    db.add(repo)
    db.flush()
    return repo


def _add(db, repo, sha: str, source: str, pr_number=None) -> Analysis:
    a = Analysis(
        repo_id=repo.id, commit_sha=sha, pr_number=pr_number, score=89, grade="B",
        result={"score": 89, "grade": "B", "source": source, "ai_review_status": "success"},
    )
    db.add(a)
    db.commit()
    return a


# ── _is_cli_only ────────────────────────────────

def test_is_cli_only_true_for_cli_source(db_session):
    repo = _repo(db_session)
    assert _is_cli_only(_add(db_session, repo, "sha_cli", "cli")) is True


@pytest.mark.parametrize("source", ["pr", "push"])
def test_is_cli_only_false_for_webhook_sources(db_session, source):
    repo = _repo(db_session)
    assert _is_cli_only(_add(db_session, repo, f"sha_{source}", source)) is False


def test_is_cli_only_false_when_result_missing(db_session):
    """result=None(구 레코드)은 CLI 로 단정하지 않는다 — 오판 시 무한 재분석."""
    repo = _repo(db_session)
    a = Analysis(repo_id=repo.id, commit_sha="sha_none", result=None)
    db_session.add(a)
    db_session.commit()
    assert _is_cli_only(a) is False


# ── dedup 예외 — CLI 행은 full 분석을 막지 않는다 ──────────────────────────

def test_ensure_repo_does_not_dedup_on_cli_analysis(db_session):
    """🔴 핵심: CLI 행이 있어도 `_ensure_repo` 가 None 을 반환하지 않아야 full 분석이 진행된다."""
    repo = _repo(db_session)
    _add(db_session, repo, "sha_cli", "cli")
    assert _ensure_repo(db_session, "owner/repo", "sha_cli") is not None


def test_ensure_repo_still_dedups_on_webhook_analysis(db_session):
    """대조군 — 통상 dedup 은 그대로 (교체 로직이 멱등성을 깨지 않았는지)."""
    repo = _repo(db_session)
    _add(db_session, repo, "sha_pr", "pr")
    assert _ensure_repo(db_session, "owner/repo", "sha_pr") is None


# ── supersede 본경로 — Grok claim-review P0 (이전엔 미검증이었다) ──────────

def test_claim_and_supersede_replaces_row_in_place(db_session):
    """🔴 교체가 **제자리**로 일어나 row id 가 유지되는가 (FK 보존의 근거)."""
    from types import SimpleNamespace

    from src.worker.pipeline import _claim_and_supersede

    repo = _repo(db_session)
    cli = _add(db_session, repo, "sha_x", "cli")
    original_id = cli.id

    params = SimpleNamespace(
        commit_sha="sha_x", commit_message="full analysis", pr_number=7, base_changed=False,
        score_result=SimpleNamespace(total=42, grade="D"), author_login="dev",
        ai_review=SimpleNamespace(used_model="m", input_tokens=1, output_tokens=2),
    )
    full = {"score": 42, "grade": "D", "source": "pr", "ai_review_status": "success"}
    out = _claim_and_supersede(db_session, cli, params, full, False)

    assert out is not None, "claim 승자는 교체된 행을 반환해야 한다"
    out, already_notified = out
    assert already_notified is False, "CLI 훅은 알린 적이 없다 — 교체한 쪽이 알려야 한다"
    assert out.id == original_id, "row id 가 바뀌면 analysis_feedback·gate_decisions FK 가 깨진다"
    db_session.refresh(out)
    assert out.result["source"] == "pr", "source 가 전환돼야 다음 이벤트 dedup 이 재개된다"
    assert out.score == 42 and out.grade == "D"
    assert out.pr_number == 7
    assert not _yields_to(out, 7) and not _yields_to(out, None), "교체 후에도 자리를 내주면 매 이벤트 재분석 루프가 된다"


def test_claim_returns_none_when_row_already_superseded(db_session):
    """🔴 동시 webhook 2건 중 **패자**는 None 을 받아 이중 gate/notify 로 가지 않는다."""
    from types import SimpleNamespace

    from src.worker.pipeline import _claim_and_supersede

    repo = _repo(db_session)
    cli = _add(db_session, repo, "sha_y", "cli")
    # 승자가 이미 교체를 끝낸 상태를 재현 — source 가 더 이상 cli 가 아니고 점수도 승자 값이다
    cli.result = {"score": 42, "grade": "D", "source": "pr"}
    cli.score, cli.grade, cli.pr_number = 42, "D", 7
    db_session.commit()

    params = SimpleNamespace(
        commit_sha="sha_y", commit_message="m", pr_number=7, base_changed=False,
        score_result=SimpleNamespace(total=1, grade="F"), author_login=None,
        ai_review=SimpleNamespace(used_model=None, input_tokens=None, output_tokens=None),
    )
    out = _claim_and_supersede(db_session, cli, params, {"source": "pr"}, False)
    assert out is None, "패자가 None 을 못 받으면 gate·notify 가 두 번 실행된다"
    db_session.refresh(cli)
    assert cli.score == 42, "패자가 승자의 결과를 덮어쓰면 안 된다"


# ── 교차 세션 race (2026-07-31 회고 P0-A) ────────────────────────────────
# Cross-session race — the axis the same-session test above cannot reach.


def test_loser_gets_none_when_winner_committed_in_another_session(tmp_path):
    """🔴 **다른 세션**의 승자가 교체를 끝냈으면 패자는 None 을 받아야 한다.

    위 `test_claim_returns_none_when_row_already_superseded` 는 **같은 세션**에서 값을 바꾸고
    commit 한다. 그러면 identity map 에 이미 갱신값이 있어, 재조회가 stale 을 돌려주는 결함이
    있어도 통과한다 — 실제 사고 시나리오(두 webhook = 두 세션)를 전혀 건드리지 못한다.

    여기서는 패자가 **승자 commit 이전에** 행을 로드해 identity map 에 CLI 상태를 담은 뒤,
    다른 세션의 승자가 교체·commit 한 상황을 재현한다. `populate_existing()` 이 없으면
    SQLAlchemy 는 `with_for_update()` 재조회 결과를 **버리고 캐시된 인스턴스를 반환**하므로
    패자에게는 여전히 `source == "cli"` 로 보이고, 패자도 교체를 강행해
    **gate(auto-merge 시도) + notify 가 2회** 실행된다.

    🔴 이 테스트가 증명하는 것 = **stale read 봉인**. 행 잠금 자체는 아니다 —
    SQLAlchemy 의 SQLite 방언은 `FOR UPDATE` 를 조용히 버리므로 잠금 축은 PG 전용이다.
    Proves the stale-read fix, not the lock: SQLite silently drops FOR UPDATE.
    """
    from types import SimpleNamespace

    from src.worker.pipeline import _claim_and_supersede

    # 파일 기반 SQLite — `:memory:` 는 세션마다 별개 DB 라 교차 세션을 재현할 수 없다.
    # File-backed SQLite: `:memory:` gives each connection its own database.
    engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}")
    Base.metadata.create_all(engine)
    # 🔴 운영과 동일 설정 — `src/database.py:123` 은 `autoflush=False` 다. 기본값(True)으로
    #   테스트하면 두 설정이 갈라지는 축(미flush 더티 폐기)을 영영 관측하지 못한다.
    # Match production: src/database.py uses autoflush=False.
    make_session = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    setup = make_session()
    analysis_id = _add(setup, _repo(setup), "sha_race", "cli").id
    setup.close()

    # 패자가 **먼저** 로드 — identity map 에 CLI 상태가 들어간다(실제 파이프라인과 동일 순서).
    loser = make_session()
    loser_row = loser.get(Analysis, analysis_id)
    assert _is_cli_only(loser_row), "전제 붕괴 — 패자가 CLI 행을 보고 있어야 한다"

    # 승자가 **다른 세션**에서 교체하고 commit.
    winner = make_session()
    won = winner.get(Analysis, analysis_id)
    won.result = {"score": 42, "grade": "D", "source": "pr", "ai_review_status": "success"}
    won.score, won.grade, won.pr_number = 42, "D", 7
    winner.commit()
    winner.close()

    params = SimpleNamespace(
        commit_sha="sha_race", commit_message="m", pr_number=7, base_changed=False,
        score_result=SimpleNamespace(total=1, grade="F"), author_login=None,
        ai_review=SimpleNamespace(used_model=None, input_tokens=None, output_tokens=None),
    )
    out = _claim_and_supersede(loser, loser_row, params, {"source": "pr"}, False)
    loser.close()

    assert out is None, (
        "패자가 승자의 commit 을 보지 못했다 — identity map 의 stale 값을 읽고 있다.\n"
        "→ gate(auto-merge 시도)와 notify(Telegram/PR 코멘트)가 2회 실행된다."
    )

    verify = make_session()
    final = verify.get(Analysis, analysis_id)
    assert final.score == 42, "패자가 승자의 결과를 덮어썼다"
    verify.close()


def test_claim_uses_row_lock_and_fresh_read(monkeypatch):
    """🔴 재조회가 **행 잠금 + 캐시 무시**를 둘 다 요구하는가 — 호출 관측.

    봉인은 두 축으로 성립하는데 위 교차세션 테스트는 **stale-read 축만** 증명한다.
    잠금 축(`with_for_update()`)은 SQLite 가 `FOR UPDATE` 를 조용히 버려 통합 테스트로는
    관측할 수 없고, 실측 결과 **관측자가 0건**이었다 — `.with_for_update()` 한 줄을 지워도
    `tests/unit/worker` + `tests/unit/repositories` **323건이 전부 green** 이다.

    🔴 잠금은 장식이 아니라 P0 주장의 **나머지 절반**이다. PG READ COMMITTED 에서 잠금이 없으면
    두 트랜잭션이 **둘 다 supersede 이전 행**(`source == "cli"`)을 읽어 둘 다 `_yields_to` 를
    통과하고, `UPDATE ... WHERE id=?` 에는 술어 재검증이 없으므로 둘 다 commit 된다 →
    `populate_existing()` 이 있어도 이중 gate·이중 notify 가 그대로 재현된다.

    이 리포는 이미 같은 축을 SQLite 에서 관측하는 패턴을 갖고 있다
    (`tests/unit/repositories/test_merge_retry_repo.py:495`) — 그 관용구를 복제한다.
    Observes the *calls*: the lock axis had zero observers, yet it carries half the seal.
    """
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from src.worker import pipeline as mod

    chain = MagicMock()
    chain.populate_existing.return_value = chain
    chain.filter.return_value = chain
    chain.with_for_update.return_value = chain
    chain.one_or_none.return_value = None      # 패배 경로 — 부수효과 없이 끝난다

    db = MagicMock()
    db.query.return_value = chain

    params = SimpleNamespace(
        commit_sha="sha_lock", commit_message="m", pr_number=1, base_changed=False,
        score_result=SimpleNamespace(total=1, grade="F"), author_login=None,
        ai_review=SimpleNamespace(used_model=None, input_tokens=None, output_tokens=None),
    )
    out = mod._claim_and_supersede(db, SimpleNamespace(id=1), params, {}, False)

    assert out is None
    chain.with_for_update.assert_called_once_with()
    chain.populate_existing.assert_called_once_with()
