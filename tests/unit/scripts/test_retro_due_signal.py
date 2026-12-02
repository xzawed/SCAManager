"""회고 착수 신호 — 직전 회고 뒤 머지가 임계를 넘으면 세션 시작 때 한 줄로 알린다 (회고 원장 L15 · 사용자 11-15 결정).

## 사고

«임계 15 PR» 은 09-07 회고 리포트에만 있었고 그것을 내는 표면은 하나도 없었다. 세 회고 연속 «신호 부재» 가
확정됐는데도 창은 45 → 55 → 109 PR 로 자랐다(P1-2 · P2-29 · P2-97).

## 이 파일이 잠그는 것

1. 창이 임계 이상이면 `--signal` 이 한 줄을 낸다 — 임계 미만이면 아무것도 내지 않는다(대조군 — 늘 내면 아무것도 안 알린다).
2. 신호는 네트워크를 쓰지 않는다(세션 시작을 막지 않게) — `gh` 를 부르면 red.
3. 범위를 못 재면 조용히 넘기지 않고 «못 쟀다» 한 줄을 낸다. 어느 경우든 종료 코드는 0(세션을 막지 않는다).
4. 원장을 인용한 수정 PR 은 신호의 셈에서 뺀다 — 원장 작업 중에는 새 일만 센다(결정 #1917-4 · 원장 #1963 P2-7 · P2-10).
   회고 범위(`pr_count` · `prs`)에서는 빼지 않는다.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "retro_scope.py"


def _load():
    spec = importlib.util.spec_from_file_location("retro_scope_sig", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rs = _load()


def _run(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout.strip()


def _repo_with_prs(tmp_path: Path, n: int, ledger: int = 0) -> Path:
    """main: 리포트(#100 · head 기록 없음) → #101 … #(100+n)  ← origin/main · HEAD.

    앞의 `ledger` 개는 제목에 원장을 인용한 수정 PR(`(원장 #50 P2-i)`)이다.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    _run(repo, "init", "-q", "-b", "main")
    _run(repo, "config", "user.email", "t@example.com")
    _run(repo, "config", "user.name", "t")
    _run(repo, "config", "commit.gpgsign", "false")
    report = repo / "docs" / "reports" / "2026-01-01-retrospective.md"
    report.parent.mkdir(parents=True)
    report.write_text("x\n", encoding="utf-8")
    _run(repo, "add", ".")
    _run(repo, "commit", "-q", "-m", "docs: 회고 리포트 (#100)")
    for i in range(1, n + 1):
        (repo / "f.txt").write_text(f"{i}\n", encoding="utf-8")
        _run(repo, "add", "f.txt")
        cite = f" (원장 #50 P2-{i})" if i <= ledger else ""
        _run(repo, "commit", "-q", "-m", f"fix: {i}{cite} (#{100 + i})")
    _run(repo, "update-ref", "refs/remotes/origin/main", "main")
    return repo


@pytest.fixture
def no_network(monkeypatch):
    def _forbidden(_args):
        raise AssertionError("신호 모드가 gh(네트워크)를 불렀다 — 세션 시작이 막힐 수 있다")
    monkeypatch.setattr(rs, "_gh_json", _forbidden)


def _signal(monkeypatch, capsys, repo: Path) -> tuple[int, str]:
    monkeypatch.setattr(rs, "_ROOT", repo)
    monkeypatch.setattr(rs, "_REPORTS", repo / "docs" / "reports")
    monkeypatch.setattr(sys, "argv", ["retro_scope.py", "--signal"])
    code = rs.main()
    return code, capsys.readouterr().out


def test_a_window_at_the_threshold_prints_the_signal(tmp_path, monkeypatch, capsys, no_network):
    """🔴 임계 이상이면 한 줄 — PR 수 · 임계 · 다음 행동이 들어 있다."""
    repo = _repo_with_prs(tmp_path, rs.RETRO_THRESHOLD)
    code, out = _signal(monkeypatch, capsys, repo)
    assert code == 0
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 1, f"신호는 한 줄이어야 한다: {out!r}"
    assert f"{rs.RETRO_THRESHOLD} PR" in lines[0] and "retro_scope.py" in lines[0], lines[0]


def test_a_window_below_the_threshold_prints_nothing(tmp_path, monkeypatch, capsys, no_network):
    """대조군 — 임계 미만이면 아무것도 내지 않는다."""
    repo = _repo_with_prs(tmp_path, rs.RETRO_THRESHOLD - 1)
    code, out = _signal(monkeypatch, capsys, repo)
    assert code == 0
    assert out.strip() == "", f"임계 미만인데 무언가를 냈다: {out!r}"


def test_an_unmeasurable_scope_says_so_and_still_exits_zero(tmp_path, monkeypatch, capsys, no_network):
    """범위를 못 재면(리포트 없음) «못 쟀다» 한 줄 — 조용한 0줄은 «창이 작다» 와 구별되지 않는다."""
    repo = _repo_with_prs(tmp_path, 3)
    (repo / "docs" / "reports" / "2026-01-01-retrospective.md").unlink()
    code, out = _signal(monkeypatch, capsys, repo)
    assert code == 0
    assert "못 쟀다" in out, out


# ── 4. 원장 수정 PR 은 신호의 셈에서 뺀다 (결정 #1917-4) ─────────────────────────────


@pytest.mark.parametrize("subject, ledger", [
    ("fix(ci): 앱 감사가 실패해도 semgrep 감사를 돌린다 (원장 #1963 P2-73) (#1975)", 1963),
    ("chore(ci): SonarCloud 단계와 설정을 뺀다 (원장 #1963 결정 15) (#1974)", 1963),
    ("docs(retro): 회고 2026-11-30 — #1938~#1962 22 PR · 확정 99건 · 원장 #1963 (#1964)", 1963),
    ("chore(deps-dev): bump pre-commit (#1933)", None),  # 끝의 `(#N)` 은 PR 번호다 — 원장이 아니다
    ("docs(retro): 회고 2026-11-30 — #1938~#1962 22 PR (#1964)", None),  # 원장이라 적지 않은 번호
    ("fix(semgrep): 자기 venv 감사 (회고 원장 L09 P2-54) (#1800)", None),  # 번호 없는 옛 원장 이름
])
def test_the_ledger_a_subject_cites(subject, ledger):
    """두 심음 — 실제 squash 제목의 «원장 #N» 만 원장 인용이고, PR 번호 · 다른 번호는 아니다."""
    assert rs.ledger_of_subject(subject) == ledger


def test_ledger_fix_prs_do_not_count_toward_the_signal(tmp_path, monkeypatch, capsys, no_network):
    """🔴 머지가 임계만큼이어도 그중 하나가 원장 수정이면 새 일은 임계 미만 — 신호를 내지 않는다.

    11-30 회고는 «21 ≥ 15» 로 떴는데 그 창의 대부분이 원장 #1940 수정 PR 이었다(원장 #1963 P2-10).
    """
    repo = _repo_with_prs(tmp_path, rs.RETRO_THRESHOLD, ledger=1)
    code, out = _signal(monkeypatch, capsys, repo)
    assert code == 0
    assert out.strip() == "", f"새 일이 임계 미만인데 신호를 냈다: {out!r}"


def test_new_work_at_the_threshold_signals_and_names_the_ledger_fixes_it_left_out(
        tmp_path, monkeypatch, capsys, no_network):
    """대조군 — 원장 수정 3을 빼고도 새 일이 임계면 신호를 내고, 뺀 수를 같이 적는다."""
    repo = _repo_with_prs(tmp_path, rs.RETRO_THRESHOLD + 3, ledger=3)
    code, out = _signal(monkeypatch, capsys, repo)
    assert code == 0
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 1, out
    assert f"{rs.RETRO_THRESHOLD} PR" in lines[0] and "원장 수정 3" in lines[0], lines[0]


def test_the_scope_still_counts_every_merged_pr(tmp_path, monkeypatch):
    """회고 범위는 원장 수정 PR 도 본다 — 빼는 것은 착수 신호의 셈뿐이다."""
    repo = _repo_with_prs(tmp_path, 5, ledger=2)
    monkeypatch.setattr(rs, "_ROOT", repo)
    monkeypatch.setattr(rs, "_REPORTS", repo / "docs" / "reports")
    r = rs.compute(offline=True)
    assert r["prs"] == [101, 102, 103, 104, 105] and r["pr_count"] == 5, r
    assert r["ledger_fix_prs"] == [101, 102] and r["signal_count"] == 3, r


def test_an_online_run_names_cited_ledgers_that_are_not_open(tmp_path, monkeypatch):
    """결정은 «열린» 원장이다 — 신호는 오프라인이라 제목만 보므로, 온라인 실행이 그 원장이 열린 `[WBS]` 인지 대조한다."""
    repo = _repo_with_prs(tmp_path, 4, ledger=2)
    monkeypatch.setattr(rs, "_ROOT", repo)
    monkeypatch.setattr(rs, "_REPORTS", repo / "docs" / "reports")

    def _gh(args):
        if args[:2] == ["issue", "list"]:
            return [{"number": 77}]  # 열린 원장은 #77 뿐 — 제목이 인용한 #50 은 열려 있지 않다
        return []
    monkeypatch.setattr(rs, "_gh_json", _gh)
    r = rs.compute()
    assert r["ledger_not_open"] == [50], r
    monkeypatch.setattr(rs, "_gh_json", lambda args: [{"number": 50}] if args[:2] == ["issue", "list"] else [])
    assert rs.compute()["ledger_not_open"] == [], "대조군 — 인용한 원장이 열려 있으면 비어야 한다"


def test_an_unmeasured_open_check_is_none_and_not_a_scope_axis(tmp_path, monkeypatch):
    """못 재면 None — 빈 목록(«모두 열림» · «뺀 것 없음»)과 구별한다. 범위 축이 아니라 `unmeasured` 에는 싣지 않는다."""
    repo = _repo_with_prs(tmp_path, 2, ledger=1)
    monkeypatch.setattr(rs, "_ROOT", repo)
    monkeypatch.setattr(rs, "_REPORTS", repo / "docs" / "reports")
    monkeypatch.setattr(rs, "_gh_json", lambda _a: None)
    r = rs.compute()
    assert r["ledger_not_open"] is None, r
    assert not any("ledger" in axis for axis in r["unmeasured"]), r["unmeasured"]
    (tmp_path / "b").mkdir()
    no_fix = _repo_with_prs(tmp_path / "b", 2)
    monkeypatch.setattr(rs, "_ROOT", no_fix)
    monkeypatch.setattr(rs, "_REPORTS", no_fix / "docs" / "reports")
    assert rs.compute(offline=True)["ledger_not_open"] == [], "뺀 원장 수정이 없으면 잴 것도 없다 — None 이 아니다"


def test_the_open_ledger_lookup_asks_for_open_wbs_issues_and_treats_the_cap_as_unmeasured(monkeypatch):
    """조회 인자가 결정의 «열린 [WBS] 원장» 이다 — 다른 상태를 물으면 닫힌 원장을 «열림» 으로 읽는다."""
    seen = {}

    def _gh(args):
        seen["args"] = args
        return [{"number": 7}]
    monkeypatch.setattr(rs, "_gh_json", _gh)
    assert rs.open_ledgers() == {7}
    args = seen["args"]
    assert args[args.index("--state") + 1] == "open", args
    assert args[args.index("--search") + 1] == "WBS in:title", args
    monkeypatch.setattr(rs, "_gh_json", lambda _a: [{"number": n} for n in range(rs._LEDGER_LIMIT)])
    assert rs.open_ledgers() is None, "상한에 닿은 목록은 잘렸을 수 있다"


def test_ledger_fixes_are_read_up_to_origin_main_not_up_to_head(tmp_path):
    """주 체크아웃이 origin/main 보다 뒤처져도 그 사이의 원장 수정 PR 을 센다 — 범위 상한과 같은 `upper` 를 쓴다."""
    repo = _repo_with_prs(tmp_path, 4, ledger=4)
    first = _run(repo, "rev-list", "--max-parents=0", "HEAD")
    _run(repo, "checkout", "-q", "HEAD~2")  # HEAD 가 origin/main 보다 둘 뒤
    loaded = _load()
    loaded._ROOT = repo
    assert sorted(loaded.ledger_fix_prs(first, "origin/main")) == [101, 102, 103, 104]
