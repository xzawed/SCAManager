"""문서 총량 가드 — 이 PR 이 문서 총 글자 수를 늘렸으면 본문에 그 결정을 적게 한다 (회고 원장 L18 P2-4 · P2-16 · 사용자 11-16 결정).

## 사고

CLAUDE.md «문서 총량은 늘리지 않는다» 를 재는 곳이 없어, 한 창에서 +815자(69,748 → 70,563)가 늘었다. 9 PR 이 순증이었고
그중 넷은 본문에 «뺀 것 없음» 이라고 스스로 적었다. 같은 규칙이 다른 데서는 함정 한 줄을 안 넣는 근거로 쓰였다.

## 이 파일이 잠그는 것

1. 범위 — 추적 `.md` 가운데 `docs/reports/` · `.claude/` · `tests/` · `e2e/` 밖(회고가 잰 묶음) · 루트 README 둘 제외.
2. 같거나 줄면 통과 · 늘면 본문 줄 맨 앞 `doc-growth: <16자 이상>` 이 있어야 통과(자리표시자 · 인용 · 문장 중간은 아님).
3. PR 맥락이 없으면 재기만 하고 0 — 로컬 게이트는 «안 잼» 으로 찍는다.
4. 배선 — CI repo-integrity(PR) · 본문 수정 워크플로 · 로컬 게이트의 «PR 맥락 필요» 목록.
5. `CLAUDE.md` 상한 — 총량 판정 · 사유 줄 · PR 맥락과 무관하게 먼저 잰다(사용자 12-06 결정 · `[WBS]` #2000).
"""
from __future__ import annotations

import os
import subprocess  # nosec B404 — 격리된 임시 리포와 이 리포의 가드만
import sys
from pathlib import Path

import pytest
import yaml

import scripts.check_doc_growth as mod
from tests.unit.scripts._wiring_shape import invokes

_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _ROOT / "scripts" / "check_doc_growth.py"
_REASON = "verify.md 에 절차 한 줄 — 낡은 문장 둘을 걷었다"


# ── 2. 본문 표지 ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("body, counts", [
    (f"## 요약\n\ndoc-growth: {_REASON}\n", True),
    (f"   doc-growth: {_REASON}\n", True),
    ("doc-growth: 짧다\n", False),
    ("doc-growth: <무엇을 뺐고 왜 늘었는가 — 16자 이상>\n", False),
    (f"`doc-growth: {_REASON}`\n", False),
    (f"설명 — doc-growth: {_REASON}\n", False),
])
def test_the_marker_needs_a_real_reason_at_line_start(body, counts):
    assert bool(mod.MARKER.search(body)) is counts, body


# ── 1 · 2 · 3. 임시 리포의 실제 diff ─────────────────────────────────────


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root,
                          check=True, capture_output=True, text=True).stdout.strip()


def _commit(root: Path, files: dict[str, str]) -> str:
    for rel, text in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        _git(root, "add", rel)
    _git(root, "commit", "-q", "--allow-empty", "-m", "c")
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture()
def repo(tmp_path: Path) -> tuple[Path, str]:
    _git(tmp_path, "init", "-q")
    base = _commit(tmp_path, {"CLAUDE.md": "짧은 본문\n", "README.md": "가나다라\n", "docs/workflow/verify.md": "절차\n",
                              "docs/reports/r.md": "보고서\n", ".claude/agents/a.md": "지시\n"})
    return tmp_path, base


def _run(root: Path, base: str, body: str | None, head: str | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("PR_BODY", "PR_BASE_SHA", "PR_HEAD_SHA")}
    if body is not None:
        env.update(PR_BODY=body, PR_BASE_SHA=base, PR_HEAD_SHA=head or _git(root, "rev-parse", "HEAD"))
    return subprocess.run([sys.executable, str(_SCRIPT)], cwd=str(root), env=env, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", check=False)


def test_growth_without_a_reason_is_red_and_names_the_file(repo):
    root, base = repo
    _commit(root, {"docs/workflow/verify.md": "절차\n한 줄 더\n"})
    proc = _run(root, base, "본문 — 사유 없음")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    grown = [line.split()[1] for line in proc.stdout.splitlines() if line.startswith("   + ")]
    assert grown == ["docs/workflow/verify.md"], proc.stdout


def test_growth_with_a_reason_passes(repo):
    root, base = repo
    _commit(root, {"docs/workflow/verify.md": "절차\n한 줄 더\n"})
    assert _run(root, base, f"doc-growth: {_REASON}\n").returncode == 0


def test_a_new_doc_file_counts_as_growth(repo):
    root, base = repo
    _commit(root, {"docs/runbooks/new.md": "새 문서\n"})
    assert _run(root, base, "본문 — 사유 없음").returncode == 1


def test_shrinking_or_trading_lines_passes(repo):
    root, base = repo
    _commit(root, {"CLAUDE.md": "짧은\n", "docs/workflow/verify.md": "절차 한\n"})
    assert _run(root, base, "본문 — 사유 없음").returncode == 0


def test_reports_and_agent_prompts_are_outside_the_total(repo):
    """회고가 잰 묶음 — 보고서 · 에이전트 지시가 늘어도 «문서 총량» 이 아니다."""
    root, base = repo
    _commit(root, {"docs/reports/r.md": "보고서\n" * 50, ".claude/agents/a.md": "지시\n" * 50})
    assert _run(root, base, "본문 — 사유 없음").returncode == 0


def test_an_empty_head_scope_is_a_collapse_not_a_shrink(repo, monkeypatch, capsys):
    """🔴 총량에 드는 문서가 HEAD 에 하나도 없으면 «줄었다» 가 아니라 범위 붕괴다 — 사유가 있어도 red.

    `CLAUDE.md` 가 있으면 범위가 빌 수 없고, 없으면 상한 판정이 먼저 red 다 — 그래서 범위를 고르는 `counts` 가
    고장 난 꼴(전부 «밖»)로 이 판정까지 닿게 한다. 지우는 꼴로 재면 상한 판정의 red 를 이 판정의 red 로 읽는다.
    """
    root, base = repo
    monkeypatch.chdir(root)
    monkeypatch.setattr(mod, "counts", lambda _path: False)
    monkeypatch.setenv("PR_BODY", f"doc-growth: {_REASON}\n")
    monkeypatch.setenv("PR_BASE_SHA", base)
    monkeypatch.setenv("PR_HEAD_SHA", base)
    assert mod.main() == 1
    assert "범위가 비었다" in capsys.readouterr().out


def test_without_a_pr_context_it_measures_and_passes(repo, capsys):
    """로컬 · push — 본문이 없어 사유를 못 잰다. 늘었다는 사실만 찍고 0(로컬 게이트가 «안 잼» 으로 찍는다)."""
    root, base = repo
    _commit(root, {"docs/workflow/verify.md": "절차\n한 줄 더\n"})
    proc = _run(root, base, None)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "안 잼" in proc.stdout, proc.stdout


def test_readme_growth_alone_needs_no_reason(repo):
    """루트 README 둘은 총량 밖 — 사용자 대상 안내라 비대화 관리 대상이 아니다(사용자 12-06 결정)."""
    root, base = repo
    _commit(root, {"README.md": "가나다라\n" * 50, "README.ko.md": "가나다라\n" * 50})
    proc = _run(root, base, "본문 — 사유 없음")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_shrinking_a_readme_does_not_pay_for_growth_elsewhere(repo):
    """README 는 줄 때도 총량 밖이다 — README 를 줄인 만큼 다른 문서가 늘면 그 증가는 사유를 요구한다(claim-review 반례 1)."""
    root, _ = repo
    base = _commit(root, {"README.md": "가나다라\n" * 100})
    _commit(root, {"README.md": "가\n", "docs/workflow/verify.md": "절차\n한 줄 더\n"})
    proc = _run(root, base, "본문 — 사유 없음")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    grown = [line.split()[1] for line in proc.stdout.splitlines() if line.startswith("   + ")]
    assert grown == ["docs/workflow/verify.md"], proc.stdout


# ── 5. CLAUDE.md 상한 ────────────────────────────────────────────────────


def test_claude_md_over_cap_is_red_even_when_the_total_shrinks(repo):
    """🔴 총량이 줄어도 · 사유 줄이 있어도 매 세션 읽히는 `CLAUDE.md` 가 상한을 넘으면 red."""
    root, _ = repo
    big = _commit(root, {"docs/workflow/big.md": "가" * (mod.CLAUDE_MD_CAP * 2)})
    _commit(root, {"CLAUDE.md": "가" * (mod.CLAUDE_MD_CAP + 1), "docs/workflow/big.md": ""})
    proc = _run(root, big, f"doc-growth: {_REASON}\n")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "CLAUDE.md" in proc.stdout and f"{mod.CLAUDE_MD_CAP + 1:,}" in proc.stdout, proc.stdout


def test_claude_md_at_cap_passes(repo):
    root, base = repo
    _commit(root, {"CLAUDE.md": "가" * mod.CLAUDE_MD_CAP})
    proc = _run(root, base, f"doc-growth: {_REASON}\n")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_claude_md_cap_holds_without_a_pr_context(repo):
    """로컬 · push 에서도 상한은 잰다 — 사유 줄과 달리 본문이 필요 없다."""
    root, base = repo
    _commit(root, {"CLAUDE.md": "가" * (mod.CLAUDE_MD_CAP + 1)})
    proc = _run(root, base, None)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "CLAUDE.md" in proc.stdout, proc.stdout


def test_the_cap_reads_the_checked_out_merge_result_not_the_branch_head(repo):
    """CI 는 PR 의 머지 결과를 체크아웃한다 — main 이 이미 줄인 `CLAUDE.md` 를 옛 갈래 head 의 판으로 재면
    손대지 않은 PR 이 red 가 된다. 상한은 체크아웃한 트리(`HEAD`)에서 잰다."""
    root, base = repo
    stale = _commit(root, {"CLAUDE.md": "가" * (mod.CLAUDE_MD_CAP + 1)})   # 갈래 head 의 옛 판 / the branch head
    _commit(root, {"CLAUDE.md": "가" * mod.CLAUDE_MD_CAP})                # 머지 결과 / the merge result
    proc = _run(root, base, f"doc-growth: {_REASON}\n", head=stale)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_a_merge_result_over_the_cap_is_red_even_if_the_branch_head_fits(repo):
    """두 PR 이 각각 상한 안이어도 합치면 넘는다 — 머지 결과가 넘으면 red."""
    root, base = repo
    fits = _commit(root, {"CLAUDE.md": "가" * mod.CLAUDE_MD_CAP})
    _commit(root, {"CLAUDE.md": "가" * (mod.CLAUDE_MD_CAP + 1)})
    proc = _run(root, base, f"doc-growth: {_REASON}\n", head=fits)
    assert proc.returncode == 1, proc.stdout + proc.stderr


def test_missing_claude_md_is_red(repo):
    """`CLAUDE.md` 가 없으면 «0자 · 상한 안» 이 아니라 못 잰 것이다 — 총량이 줄어도 red."""
    root, base = repo
    _git(root, "rm", "-q", "CLAUDE.md")
    _git(root, "commit", "-q", "-m", "rm")
    proc = _run(root, base, f"doc-growth: {_REASON}\n")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "CLAUDE.md" in proc.stdout and "못 잰다" in proc.stdout, proc.stdout


@pytest.mark.parametrize("shape", ["symlink", "directory"])
def test_a_claude_md_that_is_not_a_regular_file_is_red(repo, shape):
    """`CLAUDE.md` 가 symlink · 디렉토리면 `git show` 가 링크 대상 문자열 · 트리 목록을 내준다 — 그 길이는 상한과 무관하니
    일반 파일이 아니면 못 잰 것이다(claim-review 반례: `AGENTS.md` 6,000자를 가리키는 링크가 «9자 · 상한 안» 으로 통과)."""
    root, base = repo
    big = "가" * 6000 + "\n"
    _git(root, "rm", "-q", "CLAUDE.md")
    if shape == "symlink":
        _commit(root, {"AGENTS.md": big})
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=root, input="AGENTS.md",
                              check=True, capture_output=True, text=True).stdout.strip()
        _git(root, "update-index", "--add", "--cacheinfo", f"120000,{blob},CLAUDE.md")
        _git(root, "commit", "-q", "-m", "link")
    else:
        _commit(root, {"CLAUDE.md/big.md": big})
    proc = _run(root, base, f"doc-growth: {_REASON}\n")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "CLAUDE.md" in proc.stdout and "못 잰다" in proc.stdout, proc.stdout


# ── 1. 범위가 회고가 잰 묶음과 같다 ───────────────────────────────────────

# witness-corpus: 총량에 드는 추적 문서 — 빼는 목록이 알아보지 못해야 할 실제 경로(git ls-files 11-16)
_COUNTED = ["CLAUDE.md", "docs/workflow/verify.md", ".github/PULL_REQUEST_TEMPLATE.md",
            "src/scripts/README.md"]


@pytest.mark.parametrize("path", _COUNTED)
def test_real_docs_are_inside_the_total(path):
    assert mod.counts(path) is True, path


# witness-corpus: 루트 README 와 이름이 같지만 하위 폴더에 있어 총량에 드는 실제 경로(git ls-files 12-06)
_NESTED_READMES = ["docs/README.md", "src/scripts/README.md"]


@pytest.mark.parametrize("path", _NESTED_READMES)
def test_nested_readmes_still_count(path):
    """루트 README 둘만 뺀다 — 이름만 보고 빼면 하위 폴더 안내 문서가 총량에서 조용히 빠진다."""
    assert mod.counts(path) is True, path


# witness-corpus: 루트에 새로 생길 수 있는 README 판(번역 · 소문자) — 제외 목록이 정확 경로 둘뿐이라 알아보지 못한다
_OTHER_ROOT_READMES = ["README.ja.md", "readme.md"]


@pytest.mark.parametrize("path", _OTHER_ROOT_READMES)
def test_only_the_two_existing_root_readmes_are_excluded(path):
    """제외는 지금 있는 두 파일의 정확한 경로뿐이다 — 새 README 판을 더하면 같은 PR 에서 `_EXCLUDED_FILES` 에 넣고
    이 시험을 고친다(사용자 결정 «README 는 비대화 관리 대상에서 뺀다»)."""
    assert mod.counts(path) is True, path


@pytest.mark.parametrize("path", ["docs/reports/2026-11-06-retrospective.md", ".claude/agents/doc-consistency-reviewer.md",
                                  "tests/fixtures/x.md", "e2e/notes.md", "src/x.py", "README.md", "README.ko.md"])
def test_history_prompts_fixtures_readmes_and_code_are_outside(path):
    assert mod.counts(path) is False, path


# ── 4. 배선 ───────────────────────────────────────────────────────────────


def _steps(workflow: str) -> list[dict]:
    doc = yaml.safe_load((_ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8"))
    return [step for job in doc["jobs"].values() for step in job.get("steps", [])]


@pytest.mark.parametrize("workflow", ["ci.yml", "claim-review-on-body-edit.yml"])
def test_both_workflows_run_it_with_the_body_and_the_range(workflow):
    hits = [s for s in _steps(workflow) if invokes(s.get("run", ""), "scripts/check_doc_growth.py")]
    assert len(hits) == 1, workflow
    passed = hits[0].get("env", {})
    for key in ("PR_BODY", "PR_BASE_SHA", "PR_HEAD_SHA"):
        assert key in passed, (workflow, key)


def test_the_local_gate_marks_it_unmeasured_without_a_body():
    sys.path.insert(0, str(_ROOT / "scripts"))
    import pre_push_gate  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    assert "check_doc_growth.py" in pre_push_gate._INTEGRITY  # pylint: disable=protected-access
    assert "check_doc_growth.py" in pre_push_gate._NEEDS_PR_CONTEXT  # pylint: disable=protected-access
