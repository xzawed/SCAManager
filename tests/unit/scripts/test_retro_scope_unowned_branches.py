"""회고 범위가 «열린 PR 이 없는 원격 브랜치» 를 함께 낸다 — PR 목록에도 원장에도 없는 일이 묻히지 않게.

The retro scope also lists remote branches no open PR owns, so work outside every PR and ledger is seen.

- 못 재면 None(«안 쟀다») 이고 빈 목록과 다르다. 범위 축이 아니라 `unmeasured` 에는 싣지 않는다.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "retro_scope.py"


def _load():
    spec = importlib.util.spec_from_file_location("retro_scope_ub", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rs = _load()

_HEADS = [{"name": "main"}, {"name": "fix/left-behind"}, {"name": "feat/in-review"}]


def _pr(name, *, fork=False):
    return {"headRefName": name, "isCrossRepository": fork}


def _patch(monkeypatch, heads=_HEADS, prs=()):
    asked = []
    monkeypatch.setattr(rs, "_gh_json", lambda args: asked.append(args) or (heads if args[0] == "api" else prs))
    return asked


def test_only_the_branch_without_an_open_pr_is_listed(monkeypatch):
    """main 과 열린 PR 의 브랜치는 빼고, 이름의 `/` 는 그대로 남긴다."""
    asked = _patch(monkeypatch, prs=[_pr("feat/in-review")])
    assert rs.unowned_branches() == ["fix/left-behind"]
    assert [args[:4] for args in asked if args[0] == "pr"] == [["pr", "list", "--state", "open"]], asked


def test_a_fork_pr_with_the_same_branch_name_does_not_own_it(monkeypatch):
    """🔴 fork 의 같은 이름 브랜치는 이 저장소의 브랜치가 아니다 / a fork's branch is not ours."""
    _patch(monkeypatch, prs=[_pr("feat/in-review"), _pr("fix/left-behind", fork=True)])
    assert rs.unowned_branches() == ["fix/left-behind"]


def test_every_branch_owned_is_an_empty_list(monkeypatch):
    """대조군 — 재서 없는 것은 빈 목록이다. None 은 «안 쟀다» 에만 쓴다."""
    _patch(monkeypatch, prs=[_pr("feat/in-review"), _pr("fix/left-behind")])
    assert rs.unowned_branches() == []


@pytest.mark.parametrize(("heads", "prs"), [
    (None, []),
    ([], []),
    ([{"ref": "x"}], []),
    ([{"name": "main"}, {"name": None}], []),
    ([{"name": f"b{i}"} for i in range(99)] + [{"name": "main"}], []),
    (_HEADS, None),
    (_HEADS, [{"number": 1}]),
    (_HEADS, [_pr("fix/left-behind", fork=None)]),
    (_HEADS, [_pr("x")] * 500),
], ids=["branches-unreadable", "no-main", "malformed-branch", "branch-without-a-name", "branches-at-limit",
        "prs-unreadable", "malformed-pr", "pr-of-unknown-origin", "prs-at-limit"])
def test_an_unreadable_side_is_unmeasured(monkeypatch, heads, prs):
    """🔴 한쪽이라도 못 읽거나 잘렸으면 None — 원격에는 늘 main 이 있어, 없으면 «못 읽었다» 다."""
    _patch(monkeypatch, heads=heads, prs=prs)
    assert rs.unowned_branches() is None


def _window(monkeypatch):
    monkeypatch.setattr(rs, "boundary_commit", lambda _f: "a" * 40)
    monkeypatch.setattr(rs, "report_head", lambda _f: None)
    monkeypatch.setattr(rs, "merged_prs", lambda _b, _upper=None: [11])
    monkeypatch.setattr(rs, "prs_merged_before", lambda *_a: [])
    monkeypatch.setattr(rs, "commit_time", lambda _r: "2026-08-30T10:00:00+09:00")
    monkeypatch.setattr(rs, "_gh_json", lambda _a: [])


@pytest.mark.parametrize(("value", "needle"), [
    (["fix/left-behind"], "fix/left-behind"), ([], "0개"), (None, "안 쟀다"),
], ids=["some", "none-left", "unmeasured"])
def test_the_list_is_printed_and_never_joins_the_scope_axes(monkeypatch, capsys, value, needle):
    """사람이 읽는 출력의 그 줄이 셋을 가른다 · 못 재도 PR 목록의 축(`unmeasured`)은 그대로다."""
    _window(monkeypatch)
    monkeypatch.setattr(rs, "unowned_branches", lambda: value)
    out = rs.compute(fetched=True)
    assert out["unowned_branches"] == value
    assert not any("branch" in axis for axis in out["unmeasured"]), out["unmeasured"]
    monkeypatch.setattr(rs.sys, "argv", ["retro_scope.py", "--no-fetch"])
    assert rs.main() == 0
    line = [row for row in capsys.readouterr().out.splitlines() if "PR 없는 브랜치" in row]
    assert len(line) == 1 and needle in line[0], line


def test_the_session_start_signal_never_asks_the_network(monkeypatch):
    """세션 시작 신호(offline)는 원격을 부르지 않는다 / the offline signal must not touch the remote."""
    _window(monkeypatch)
    monkeypatch.setattr(rs, "unowned_branches", lambda: pytest.fail("offline 인데 원격을 물었다"))
    assert rs.compute(fetched=False, offline=True)["unowned_branches"] is None
