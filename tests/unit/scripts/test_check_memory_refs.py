"""`check_memory_refs.py` 행동 가드 — 이 가드가 **조용히 죽지 않는가**.

## 왜 만드나 (2026-07-31 회고 P0-6 · P1 #55)

이 스크립트는 저장소의 check 가드 중 **유일하게 행동 테스트가 0건**이었다. 그 사이
`MEMORY_DIR` 이 구 PC 슬러그(`d--Source-SCAManager`)에 하드코딩된 채 PC 가 바뀌었고,
부재-skip 분기가 **항상** 타서 이 가드는 이 머신에서 **한 번도 검사한 적이 없다**.
초록이었지만 아무것도 보지 않았다 — 회고가 "관측자가 자기 범위를 관측하지 않는다" 로 명명한 클래스다.

🔴 그래서 이 파일의 본체는 **부정 통제**다. "정상일 때 통과" 보다 **"드리프트했을 때 red 인가"** 가
이 가드의 존재 이유다. 경로가 다시 어긋나면 여기가 빨개져야 한다.

Behaviour guard: the script had zero behavioural tests while its hardcoded memory path went stale,
so it silently passed forever. The negative controls below are the point of this file.
"""
import json
import subprocess
from pathlib import Path

import pytest

# 🔴 단일 import 형태 — `import X as mod` 와 `from X import ...` 공존은
#   CodeQL `py/import-and-import-from` 을 자초하고 CI `check_dual_import` 가 차단한다
#   (`docs/workflow/testing.md` — 모듈 패치 시 이중 import 회피).
# Single import form: the dual shape self-inflicts a CodeQL alert and is CI-blocked.
import scripts.check_memory_refs as mod


# ── 슬러그 유도 ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(("path", "expected"), [
    (r"f:\DEVELOPMENT\SOURCE\CLAUDE\SCAManager", "f--DEVELOPMENT-SOURCE-CLAUDE-SCAManager"),
    ("/home/dev/SCAManager", "-home-dev-SCAManager"),
    (r"D:\Source\SCAManager", "D--Source-SCAManager"),
])
def test_repo_slug_matches_claude_code_convention(path, expected):
    """🔴 드라이브 콜론과 경로 구분자가 각각 `-` 로 → `f:\\` 가 `f--` 가 된다."""
    from pathlib import PureWindowsPath, PurePosixPath
    p = PureWindowsPath(path) if ":" in path or "\\" in path else PurePosixPath(path)
    assert mod.repo_slug(p) == expected


# ── 🔴 부정 통제 — drift 는 조용히 통과하면 안 된다 (이 파일의 본체) ────


def test_main_fails_loudly_when_slug_drifts(tmp_path, monkeypatch, capsys):
    """🔴 프로젝트 루트는 있는데 대응 후보가 없으면 **exit 1** — 이게 2026-07-31 P0 그 자체다.

    이전 판은 이 상황을 '부재=정상' 으로 읽어 exit 0 을 냈고, 그래서 PC 이전 후 영구 무동작이 됐다.
    The old version returned 0 here, which is exactly how it went dead after the machine move.
    """
    projects = tmp_path / "projects"
    (projects / "some--other--project" / "memory").mkdir(parents=True)
    monkeypatch.setattr(mod, "PROJECTS_ROOT", projects)
    monkeypatch.delenv("CLAUDE_PROJECT_MEMORY_DIR", raising=False)

    assert mod.main() == 1, "슬러그 drift 를 조용히 통과시켰다 — 가드가 다시 죽었다"
    assert "슬러그" in capsys.readouterr().err or "slug drift" in capsys.readouterr().err


def test_main_skips_when_not_a_claude_machine(tmp_path, monkeypatch):
    """대조군 — 프로젝트 루트 **자체**가 없으면 skip(0). CI·타 개발자 환경은 정상이다.

    🔴 이 분기와 위 분기를 합치면 안 된다. 합쳤던 것이 P0 의 기전이었다.
    """
    monkeypatch.setattr(mod, "PROJECTS_ROOT", tmp_path / "nope")
    monkeypatch.delenv("CLAUDE_PROJECT_MEMORY_DIR", raising=False)
    assert mod.main() == 0


def test_resolve_prefers_env_override(tmp_path, monkeypatch):
    """`CLAUDE_PROJECT_MEMORY_DIR` 가 최우선 — 슬러그 규약이 바뀌어도 탈출구가 있다."""
    monkeypatch.setenv("CLAUDE_PROJECT_MEMORY_DIR", str(tmp_path))
    assert mod.resolve_memory_dir(tmp_path / "irrelevant") == tmp_path


def test_env_override_reaches_main_without_projects_root(tmp_path, monkeypatch, capsys):
    """🔴 env 는 **진입점에서도** 최우선 (Grok claim-review F1 — 실측 재현된 residual).

    초판은 `main()` 이 `PROJECTS_ROOT` 부재를 먼저 보고 skip(0) 해서, env 를 지정해도 검사가
    돌지 않았다. 문서가 광고한 탈출구가 진입점에서 막혀 있었던 것 — **탈출구가 진입점에서
    막혀 있으면 탈출구가 아니다**.
    The escape hatch was unreachable: main() skipped on a missing projects root before reading env.
    """
    memory = tmp_path / "mem"
    memory.mkdir()
    (memory / f"{_FIX_UNDER}.md").write_text("x", encoding="utf-8")
    root = tmp_path / "repo"
    root.mkdir()
    (root / "CLAUDE.md").write_text(f"메모리 `{_FIX_UNDER}.md` 참조\n", encoding="utf-8")

    monkeypatch.setattr(mod, "PROJECTS_ROOT", tmp_path / "no-such-root")
    monkeypatch.setenv("CLAUDE_PROJECT_MEMORY_DIR", str(memory))
    monkeypatch.setattr(mod, "DOC_FILES", ["CLAUDE.md"])

    rc = mod.main(project_root=root)
    out = capsys.readouterr().out
    assert "점검 skip" not in out, "env 를 지정했는데도 진입점에서 skip 됐다 — 탈출구가 막혀 있다"
    assert str(memory) in out, "env 로 지정한 디렉토리를 실제로 검사하지 않았다"
    assert rc == 0


def test_main_fails_when_doc_files_is_empty(tmp_path, monkeypatch, capsys):
    """🔴 `DOC_FILES` 가 **빈 목록**이어도 실패 — '부재 0건' 이라 부재 검사를 통과하던 구멍.

    스코프를 비우면 통과하는 검사는 그 자체로 fail-open 이다(위 F3 테스트를 쓰다 발견).
    An empty list trivially satisfies an "any missing?" check; that is fail-open by construction.
    """
    memory = tmp_path / "mem"
    memory.mkdir()
    monkeypatch.setattr(mod, "PROJECTS_ROOT", tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_MEMORY_DIR", str(memory))
    monkeypatch.setattr(mod, "DOC_FILES", [])

    assert mod.main() == 1, "스코프를 비웠는데 성공을 보고했다 — 공허 통과"
    assert "DOC_FILES" in capsys.readouterr().err


def test_resolve_does_not_auto_bind_a_near_miss(tmp_path, monkeypatch):
    """🔴 접미사만 같은 후보를 **자동 채택하지 않는다** (Grok claim-review F2 — 실측 재현).

    드라이브 문자나 상위 경로가 바뀐 경우는 정확히 우리가 loud 로 잡아야 할 drift 인데,
    초판의 fallback 이 그것을 조용히 봉합해 **무관한 프로젝트의 메모리를 검사**할 수 있었다.
    A changed drive letter is the drift we must shout about; the old fallback silently bound it.
    """
    projects = tmp_path / "projects"
    (projects / "completely--unrelated-SCAManager" / "memory").mkdir(parents=True)
    monkeypatch.setattr(mod, "PROJECTS_ROOT", projects)
    monkeypatch.delenv("CLAUDE_PROJECT_MEMORY_DIR", raising=False)

    from pathlib import PureWindowsPath
    target = PureWindowsPath(r"Z:\elsewhere\SCAManager")
    assert mod.resolve_memory_dir(target) is None, "무관한 접미사 후보를 자동 채택했다"
    # 대신 힌트로는 노출해야 한다 — 사람이 판단할 정보는 주되 추측하지 않는다.
    assert mod.near_miss_slugs(target) == ["completely--unrelated-SCAManager"]


def test_main_fails_when_scanned_docs_are_absent(tmp_path, monkeypatch, capsys):
    """🔴 검사 대상 문서가 없으면 exit 1 (Grok claim-review F3 — 실측 재현).

    초판은 부재 문서를 조용히 건너뛰어 참조 0건 → "모든 참조 존재" → exit 0 이었다.
    입력이 비었는데 성공을 보고하는 것이 이 회고가 명명한 "관측자가 자기 범위를 관측하지 않는다".
    An empty scope reported success; that is the observer-blind-to-its-own-scope class.
    """
    memory = tmp_path / "mem"
    memory.mkdir()
    monkeypatch.setattr(mod, "PROJECTS_ROOT", tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_MEMORY_DIR", str(memory))
    monkeypatch.setattr(mod, "DOC_FILES", ["NOPE.md"])

    assert mod.main() == 1, "스코프가 비었는데 성공을 보고했다"
    assert "NOPE.md" in capsys.readouterr().err


def test_collect_stale_normalizes_separators(tmp_path, monkeypatch):
    """🔴 stale 탐지도 정규화한다 (Grok claim-review F5 — 실측 재현).

    초판은 여기만 exact `slug in actual` 이라, 문서가 하이픈·파일이 언더스코어면
    '(현재 미생성)' 잔존을 놓쳤다.
    """
    doc = tmp_path / "CLAUDE.md"
    doc.write_text(f"메모리 `{_FIX_HYPHEN}.md` (현재 미생성) 참조\n", encoding="utf-8")
    monkeypatch.setattr(mod, "DOC_FILES", ["CLAUDE.md"])

    actual = {f"{_FIX_UNDER}.md"}  # 같은 슬러그, 다른 표기 / same slug, other separator style
    assert mod.collect_stale(tmp_path, actual) == [("CLAUDE.md", f"{_FIX_HYPHEN}.md")]


def test_resolve_finds_exact_slug_case_insensitively(tmp_path, monkeypatch):
    """양성 통제 — 대소문자만 다른 실제 디렉토리를 찾아낸다(Windows 드라이브 문자 변형)."""
    projects = tmp_path / "projects"
    (projects / "f--DEV-SCAManager" / "memory").mkdir(parents=True)
    monkeypatch.setattr(mod, "PROJECTS_ROOT", projects)
    monkeypatch.delenv("CLAUDE_PROJECT_MEMORY_DIR", raising=False)

    from pathlib import PureWindowsPath
    assert mod.resolve_memory_dir(PureWindowsPath(r"F:\DEV\SCAManager")) == \
        projects / "f--DEV-SCAManager" / "memory"


def test_resolve_returns_none_when_ambiguous(tmp_path, monkeypatch):
    """🔴 리포 이름이 같은 후보가 2개면 **추측하지 않는다** — 틀린 디렉토리를 검사하면 전건 오탐."""
    projects = tmp_path / "projects"
    for name in ("a--SCAManager", "b--SCAManager"):
        (projects / name / "memory").mkdir(parents=True)
    monkeypatch.setattr(mod, "PROJECTS_ROOT", projects)
    monkeypatch.delenv("CLAUDE_PROJECT_MEMORY_DIR", raising=False)

    from pathlib import PureWindowsPath
    assert mod.resolve_memory_dir(PureWindowsPath(r"Z:\elsewhere\SCAManager")) is None


# ── 표기 정규화 ─────────────────────────────────────────────────────────


def test_normalize_absorbs_separator_style():
    """🔴 문서는 하이픈, 파일은 언더스코어 — 정규화 없으면 전건 오탐/전건 미탐이 갈린다."""
    assert mod.normalize("feedback-test-patterns.md") == mod.normalize("feedback_test_patterns.md")


def test_normalize_is_not_constant():
    """대조군 — 정규화가 서로 다른 슬러그까지 같게 만들면 안 된다(공허한 통과 차단)."""
    assert mod.normalize("feedback-a.md") != mod.normalize("feedback-b.md")


# ── 참조 수집 ───────────────────────────────────────────────────────────


# 🔴 픽스처 슬러그는 **조립해서** 만든다 — 소스에 완성된 리터럴이 남으면
#   리포 전역 dangling 스캐너(`test_lint_gate_wiring`)가 이 파일 자신을 위반으로 잡는다(실측).
#   테스트가 자기 검사 대상이 되는 것을 피하되, 스캐너를 약화시키지는 않는다.
# Build fixture slugs from parts so no complete literal remains for the repo-wide scanner to flag.
_FIX_HYPHEN = "feedback-" + "some-thing"
_FIX_UNDER = "feedback_" + "some_thing"


def test_collect_picks_up_wiki_links(tmp_path, monkeypatch):
    """🔴 이중 대괄호 wiki-link 는 현행 메모리 규약인데 이전 판은 통째로 무시했다."""
    doc = tmp_path / "CLAUDE.md"
    doc.write_text(f"본문 [[{_FIX_HYPHEN}]] 참조\n", encoding="utf-8")
    monkeypatch.setattr(mod, "DOC_FILES", ["CLAUDE.md"])
    assert f"{_FIX_HYPHEN}.md" in mod.collect_referenced(tmp_path)


def test_collect_picks_up_backtick_form(tmp_path, monkeypatch):
    """백틱 표기도 계속 인식 — 두 표기가 같은 키 공간에 들어간다."""
    doc = tmp_path / "CLAUDE.md"
    doc.write_text(f"메모리 `{_FIX_UNDER}.md` 참조\n", encoding="utf-8")
    monkeypatch.setattr(mod, "DOC_FILES", ["CLAUDE.md"])
    assert f"{_FIX_UNDER}.md" in mod.collect_referenced(tmp_path)


def test_collect_is_not_vacuous(tmp_path, monkeypatch):
    """🔴 대조군 — 참조가 없는 문서에서 빈 결과가 나오는가(항상-비어있음 탐지기 차단은 위 2건)."""
    doc = tmp_path / "CLAUDE.md"
    doc.write_text("메모리 언급이 전혀 없는 본문\n", encoding="utf-8")
    monkeypatch.setattr(mod, "DOC_FILES", ["CLAUDE.md"])
    assert mod.collect_referenced(tmp_path) == {}


# --- 스캔 범위 (2026-08-05 문서 감사 P2 — 3파일 → 처방적 표면 전체) ---


def test_scan_scope_covers_rules_and_runbooks():
    """🔴 `docs/workflow/**` 와 `docs/runbooks/**` 가 범위에 들어와야 한다.

    확대 전에는 3파일(전체 188 md 의 **1.6%**)만 봤다. 그 범위 밖에서 죽은 슬러그가
    생기면 가드가 **"✅ 전부 존재"** 를 인쇄한다 — 좁은 범위 위의 초록은 fail-open 이다.
    """
    files = set(mod.DOC_FILES)
    assert "CLAUDE.md" in files and "CLAUDE.md" in files
    assert any(f.startswith("docs/workflow/") for f in files), files
    assert any(f.startswith("docs/runbooks/") for f in files), files
    # 개수 하한을 두지 않는다 — 문서를 줄이면 red 가 되는 계약이라 축소를 막는다.
    assert files, "스캔 범위가 0개다 — 붕괴"


def test_scan_scope_excludes_point_in_time_records():
    """🔴 퇴역한 이력 트리는 스캔에 다시 넣지 않는다.

    그 트리는 디스크에 없다. 글롭에 되살리거나 리터럴로 넣으면 빈 분모를 채점한다.
    """
    for f in mod.DOC_FILES:
        assert "_archive" not in f, f"아카이브가 범위에 들어왔다: {f}"
        assert not f.endswith("cycle-history.md"), f"시점 기록이 범위에 들어왔다: {f}"


def test_scan_scope_is_derived_not_hardcoded(tmp_path):
    """범위가 **글롭 파생**임을 단언 — 새 workflow/runbook 이 자동 포함돼야 한다.

    하드코딩 목록이면 파일을 추가할 때마다 손으로 등재해야 하고, 빠뜨리면 조용히 무관측이다.
    """
    (tmp_path / "docs" / "workflow").mkdir(parents=True)
    (tmp_path / "docs" / "runbooks").mkdir(parents=True)
    (tmp_path / "docs" / "workflow" / "brandnew.md").write_text("x", encoding="utf-8")
    (tmp_path / "docs" / "runbooks" / "brandnew.md").write_text("x", encoding="utf-8")

    files = mod._doc_files(tmp_path)
    assert "docs/workflow/brandnew.md" in files, files
    assert "docs/runbooks/brandnew.md" in files, files


def test_doc_literals_do_not_include_retiring_ledgers():
    """원장 두 파일은 스캔 리터럴이 아니다 — 묶여 있으면 삭제가 범위를 조용히 줄인다."""
    assert "docs/backlog.md" not in mod._DOC_LITERALS
    assert "docs/cycle-history.md" not in mod._DOC_LITERALS


def test_doc_files_keeps_missing_literals(tmp_path):
    """부재 리터럴을 목록에서 빼면 스코프가 조용히 줄어든다.

    예전 판은 `(project_root / f).is_file()` 로 걸러 `docs/backlog.md` 가 없어도
    DOC_FILES 가 그 이름을 잊고, main() 의 부재 검사가 그 이름을 보지 못했다.
    """
    files = mod._doc_files(tmp_path)
    for lit in mod._DOC_LITERALS:
        assert lit in files, f"{lit} 이 부재인데 목록에서 빠졌다 — 조용한 범위 축소"


def test_main_fails_when_a_literal_doc_is_missing(tmp_path, monkeypatch, capsys):
    """리터럴 문서가 없으면 exit 1 — `.is_file()` 필터를 되돌려도 진입점에서 걸린다."""
    memory = tmp_path / "mem"
    memory.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_MEMORY_DIR", str(memory))
    monkeypatch.setattr(mod, "PROJECTS_ROOT", tmp_path)
    monkeypatch.setattr(mod, "DOC_FILES", list(mod._DOC_LITERALS))
    assert mod.main(project_root=tmp_path) == 1
    err = capsys.readouterr().err
    assert any(lit in err for lit in mod._DOC_LITERALS), err


# ─── 스캔 범위 — 「안 쟀음」은 초록이 아니다 ───────────────────────────────────
#
# 🔴 실측. 이 가드는 `CLAUDE.md` + `docs/workflow/*.md` + `docs/runbooks/*.md`
# **13파일**만 봤고, 그 범위에서 슬러그 인용이 0건이라 스스로
# 「이 축은 아무것도 검증하지 않았다」고 보고했다(정직하다).
#
# 그런데 **범위 밖에 진짜 인용이 4건 있었고, 그중 1건이 dangling** 이었다:
#
#     .github/dependabot.yml:9   feedback-log-first-debugging.md    -> 파일 없음 (이 PR 이 교체)
#     tests/unit/migrations/test_alembic_url_interpolation.py:108    -> 존재
#     tests/unit/scripts/test_generate_illustrations.py:5            -> 존재
#     tests/unit/scripts/test_plans_are_not_executable.py:99         -> 존재
#
# 이 파일 자신의 헤더가 「범위가 좁으면 …가드가 "✅ 전부 존재" 를 인쇄한다 —
# 빈/좁은 범위 위의 초록은 fail-open 이다」라고 적고 있었는데, 바로 그 상태였다.
# 감사 B7(#1519) — B3(stdout 가드 비재귀)와 같은 클래스다.


def _repo_root():
    from pathlib import Path  # noqa: PLC0415

    return Path(__file__).resolve().parents[3]


def test_scan_scope_covers_where_slugs_actually_appear():
    """🔴 슬러그 인용이 실제로 있는 파일이 스캔 범위 안인가.

    밖이면 그 인용이 dangling 이어도 가드가 초록을 인쇄한다.
    """
    import io  # noqa: PLC0415

    import scripts.check_memory_refs as M  # noqa: PLC0415

    root = _repo_root()
    scope = set(M._doc_files(root))  # noqa: SLF001

    cited = []
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix not in (".md", ".py", ".yml", ".yaml", ".json"):
            continue
        rel = path.relative_to(root).as_posix()
        if any(x in rel for x in (".git/", "node_modules", "__pycache__", "worktrees", "venv")):
            continue
        try:
            text = io.open(path, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        if M.SLUG_PATTERN.search(text) or M.WIKI_PATTERN.search(text):
            cited.append(rel)

    # 가드 자신은 정규식 정의를 담고 있어 제외한다(자기 참조).
    cited = [c for c in cited if c != "scripts/check_memory_refs.py"]
    outside = sorted(c for c in cited if c not in scope)
    assert not outside, (
        f"슬러그를 인용하는데 스캔 범위 밖인 파일: {outside} — "
        "그 인용이 dangling 이어도 가드가 초록을 인쇄한다. _DOC_GLOBS 를 넓혀라"
    )


def test_the_scope_is_not_empty_of_subjects():
    """🔴 스캔 범위에 슬러그 인용이 **하나라도** 있어야 한다.

    0건이면 이 가드는 아무것도 검증하지 않는다 — 초록이 아니라 '안 쟀음' 이다.
    가드 자신이 그렇게 보고하지만, 그 상태가 영원히 조용히 유지되는 것을 막는다.
    """
    import io  # noqa: PLC0415

    import scripts.check_memory_refs as M  # noqa: PLC0415

    root = _repo_root()
    total = 0
    for rel in M._doc_files(root):  # noqa: SLF001
        path = root / rel
        if not path.is_file():
            continue
        text = io.open(path, encoding="utf-8", errors="ignore").read()
        total += len(M.SLUG_PATTERN.findall(text)) + len(M.WIKI_PATTERN.findall(text))
    assert total > 0, (
        "스캔 범위 안에 슬러그 인용이 0건이다 — 이 가드는 아무것도 검증하지 않는다. "
        "참조를 되살리거나 범위를 넓히거나, 축을 폐기하라"
    )


def test_precommit_hook_fires_wherever_the_guard_scans():
    """🔴 pre-commit `files:` 패턴이 `_DOC_GLOBS` 를 덮는가 (감사 B7, #1519).

    갈라지면 그 범위의 파일만 고친 커밋에서 **훅이 발화하지 않는다** — 가드는
    넓어졌는데 실행되지 않아 dangling 슬러그가 그대로 랜딩한다.
    설정 파일 자신의 주석도 「스크립트의 _DOC_GLOBS 와 같아야 한다」고 적는다.

    Grok 이 이 갈라짐을 짚었다(session 01a03dac) — 넓힌 범위는 `.github`·`tests`·
    `scripts` 인데 훅은 `CLAUDE.md`·`docs/workflow`·`docs/runbooks` 만 보고 있었다.
    """
    import io  # noqa: PLC0415
    import re  # noqa: PLC0415

    import yaml  # noqa: PLC0415

    import scripts.check_memory_refs as M  # noqa: PLC0415

    root = _repo_root()
    config = yaml.safe_load(io.open(root / ".pre-commit-config.yaml", encoding="utf-8"))
    pattern = None
    for repo in config.get("repos", []):
        for hook in repo.get("hooks", []):
            if "check_memory_refs.py" in str(hook.get("entry", "")):
                pattern = hook.get("files")
    assert pattern, "check_memory_refs 훅을 pre-commit 설정에서 못 찾았다"

    compiled = re.compile(pattern)
    uncovered = []
    for glob in M._DOC_GLOBS:  # noqa: SLF001
        sample = next((p for p in root.glob(glob) if p.is_file()), None)
        if sample is None:
            continue
        rel = sample.relative_to(root).as_posix()
        if not compiled.search(rel):
            uncovered.append((glob, rel))
    assert not uncovered, (
        f"가드는 스캔하는데 pre-commit 훅이 발화하지 않는 범위: {uncovered} — "
        "그 파일만 고친 커밋에서 dangling 슬러그가 그대로 랜딩한다"
    )


# ── 역방향(메모리 → 리포) 축 ─────────────────────────────────────────────────
#
# 🔴 CI 에는 메모리 디렉토리가 없다(리포 밖). 그래서 «실물» 로는 못 재고 fixture 로 잰다 —
#    그것이 이 축의 정직한 천장이다. 메모리를 이 공개 리포에 복사하지 않는다.


def _mem(tmp_path, files: dict[str, str]):
    d = tmp_path / "memory"
    d.mkdir()
    for name, body in files.items():
        (d / name).write_text(body, encoding="utf-8")
    return d


def test_reverse_flags_a_dead_coordinate_on_the_index(tmp_path):
    """🔴 매 세션 로드되는 인덱스가 없는 자리를 가리키면 red — 다음 세션이 턴을 버린다.

    실측 사례: `MEMORY.md` 의 「다음 세션 시작점 = docs/backlog.md」가 #1397 로 퇴역한
    파일을 가리킨 채 남아 있었다. 정방향 가드(리포→슬러그)는 이 방향을 보지 않는다.
    """
    mem = _mem(tmp_path, {"MEMORY.md": "- 시작점 = `docs/gone.md`\n"})
    out = mod.reverse_dangling(mem, tmp_path / "repo")
    assert any("docs/gone.md" in line for line in out), out


def test_reverse_ignores_history_outside_prescriptive_surfaces(tmp_path):
    """🔴 옛 기록의 산문은 append-only 역사다 — 그 파일이 «없어야» 참인 문장도 있다.

    실측: 백틱 구체 경로 130건 중 60건이 부재인데 대다수가 이 부류다. 그것까지 red 로
    만들면 역사를 고쳐 쓰라는 요구가 되고 매 세션 60건이 울려 경고가 죽는다.
    """
    mem = _mem(tmp_path, {
        "MEMORY.md": "- 인덱스\n",
        "project_old.md": "#1397 이 `docs/backlog.md` 를 퇴역시켰다\n",
    })
    assert mod.reverse_dangling(mem, tmp_path / "repo") == []


def test_reverse_judges_a_start_point_line_even_in_an_old_note(tmp_path):
    """🔴 대조군 — 「시작점」 문장은 옛 파일에 있어도 처방이다.

    처방 판정을 인덱스 파일 하나로 좁히면, 옛 기록에 적힌 죽은 시작점이 그대로 남는다.
    """
    mem = _mem(tmp_path, {
        "MEMORY.md": "- 인덱스\n",
        "project_old.md": "▶️ 다음 시작점 = `docs/gone.md`\n",
    })
    out = mod.reverse_dangling(mem, tmp_path / "repo")
    assert any("docs/gone.md" in line for line in out), out


def test_wiki_links_resolve_by_frontmatter_name_not_only_filename(tmp_path):
    """🔴 위키링크는 frontmatter `name:` 으로도 해석된다 — 파일명만 보면 거짓 red 다.

    실측: 이 리포의 메모리 3건이 그렇게 살아 있다. 「고치려고」 파일명을 슬러그에 맞추면
    오히려 다른 링크가 깨진다.
    """
    mem = _mem(tmp_path, {
        "MEMORY.md": "- [[nice-slug]]\n",
        "project_ugly_filename.md": "---\nname: nice-slug\n---\n본문\n",
    })
    assert mod.reverse_dangling(mem, tmp_path / "repo") == []


def test_wiki_link_to_nothing_is_flagged(tmp_path):
    """대조군 — 어느 이름으로도 없는 위키링크는 잡아야 한다."""
    mem = _mem(tmp_path, {"MEMORY.md": "- [[missing-thing]]\n"})
    out = mod.reverse_dangling(mem, tmp_path / "repo")
    assert any("missing-thing" in line for line in out), out


@pytest.mark.parametrize("ref", ["docs/**/*.md", "src/i18n/{en,ko}.json", "tests/unit/<area>", "docs/a?.md"])
def test_non_path_tokens_are_not_asked_to_exist(ref):
    """🔴 glob · 플레이스홀더는 «경로가 아니다» — 존재를 물으면 안 된다.

    실측으로 이런 것을 경로로 세다가 부재 60건을 99건으로 부풀린 적이 있다 — 계기가 결론을 만든 것이다.
    """
    assert mod._coordinate(ref) is None


@pytest.mark.parametrize(("ref", "want"), [
    ("scripts/check_x.py::_SYMBOL", ("scripts/check_x.py", "_SYMBOL")),
    ("docs/a.md:42", ("docs/a.md", None)),
    ("docs/a.md:10-20", ("docs/a.md", None)),
    ("docs/STATE.md#종합-수치", ("docs/STATE.md", None)),
    ("docs/runbooks/", ("docs/runbooks/", None)),
])
def test_anchor_line_fragment_and_directory_refs_keep_their_path(ref, want):
    """🔴 앵커 · 줄 · 조각 · 디렉토리 좌표는 경로 부분으로 잰다 — 통째로 건너뛰면 파일이 사라져도 조용하다."""
    assert mod._coordinate(ref) == want


def test_advisory_mode_never_fails_the_session(tmp_path, monkeypatch, capsys):
    """🔴 SessionStart 는 조언이다 — 여기서 exit 1 을 내면 세션이 시끄러워진다.

    다만 «조용해지는» 것도 아니다: 보고는 그대로 인쇄한다.
    """
    mem = _mem(tmp_path, {"MEMORY.md": "- 시작점 = `docs/gone.md`\n"})
    monkeypatch.setenv("CLAUDE_PROJECT_MEMORY_DIR", str(mem))
    root = Path(__file__).resolve().parents[3]
    assert mod.main(project_root=root, advisory=True) == 0
    assert "docs/gone.md" in capsys.readouterr().out


def test_default_mode_still_fails(tmp_path, monkeypatch):
    """대조군 — 조언 모드가 «기본» 이 되면 집행이 사라진다."""
    mem = _mem(tmp_path, {"MEMORY.md": "- 시작점 = `docs/gone.md`\n"})
    monkeypatch.setenv("CLAUDE_PROJECT_MEMORY_DIR", str(mem))
    root = Path(__file__).resolve().parents[3]
    assert mod.main(project_root=root, advisory=False) == 1


def test_session_start_wires_the_advisory_flag():
    """정의 ≠ 배선 — SessionStart 에 `--advisory` 로 걸려 있어야 한다.

    플래그 없이 걸면 세션 시작이 exit 1 로 시끄러워지고, 안 걸면 이 축이 아무 데서도
    안 돌아 정의만 남는다.
    """
    cfg = json.loads((Path(__file__).resolve().parents[3] / ".claude" / "settings.json")
                     .read_text(encoding="utf-8"))
    cmds = [h.get("command", "") for e in cfg["hooks"]["SessionStart"] for h in e.get("hooks", [])]
    hit = [c for c in cmds if "check_memory_refs.py" in c]
    assert hit, "SessionStart 에 역방향 점검이 걸려 있지 않다"
    assert all("--advisory" in c for c in hit), f"`--advisory` 없이 걸려 있다: {hit}"


_SECTION_NOTE = "\n".join([
    "# 메모 제목",
    "- 머리 `docs/pre.md`",
    "## 🔖 다음 세션 진입점",
    "1. 다음 `docs/in-1.md`",
    "#1746 에 남긴 댓글 — 공백 없는 `#` 은 제목이 아니다",
    "### 세부",
    "2. 이어서 `docs/in-2.md`",
    "### 진입점 1 — 세부",
    "3. `docs/in-3.md`",
    "### 이어서 할 일",
    "4. `docs/in-4.md`",
    "~~~bash",
    "## 펜스 안의 줄은 제목이 아니다",
    "~~~",
    "```md",
    "## 이것도 펜스 안",
    "```",
    "5. `docs/in-5.md`",
    "# 옛 기록",
    "- 역사 `docs/hist-1.md`",
    "## 다음 세션 시작점",
    "6. `docs/in-6.md`",
    "## 관련",
    "- 역사 `docs/hist-2.md`",
    "# ▶️ 진입점 = 1수준 제목도 절을 연다",
    "7. `docs/in-7.md`",
]) + "\n"


def test_entry_point_sections_follow_heading_levels(tmp_path):
    """🔴 «진입점» · «시작점» 제목 아래 절 = 같은 수준 이상의 다음 제목까지 — 그 낱말이 없는 줄도 처방이다(P2-71).

    세션 메모리의 `## 🔖 다음 세션 진입점` 절은 번호 목록으로 할 일 · 좌표를 적고 줄마다 그 낱말을 쓰지 않는다.
    더 깊은 하위 제목은 절 안이다 — 하위 제목이 그 낱말을 또 써서 수준을 덮으면 다음 형제 하위 제목에서 바깥
    절이 일찍 끝났다(적대 패스 실측). 공백 없는 `#1746 …` 줄과 펜스(``` · ~~~) 안의 `#` 줄은 제목이 아니다.
    1수준 제목도 절을 연다. 계기 뒤집기 — 절 안 7곳은 red, 밖 3곳은 조용하다.
    """
    mem = _mem(tmp_path, {"MEMORY.md": "- 인덱스\n", "project_now.md": _SECTION_NOTE})
    out = " ".join(mod.reverse_dangling(mem, tmp_path / "repo"))
    missed = [n for n in range(1, 8) if f"docs/in-{n}.md" not in out]
    assert not missed, f"절 안인데 판정하지 않았다: {missed}\n{out}"
    judged = [n for n in ("pre", "hist-1", "hist-2") if f"docs/{n}.md" in out]
    assert not judged, f"절 밖(역사)까지 판정했다: {judged}\n{out}"


def test_reverse_judges_the_entry_point_word_like_the_start_point_word(tmp_path):
    """🔴 «진입점» 은 «시작점» 과 같은 처방이다 — 이 WBS 가 쓰는 낱말을 안 보면 축이 공허하다(P2-71)."""
    mem = _mem(tmp_path, {"MEMORY.md": "- 인덱스\n", "project_old.md": "▶️ 진입점 = `docs/gone.md`\n"})
    out = mod.reverse_dangling(mem, tmp_path / "repo")
    assert any("docs/gone.md" in line for line in out), out


def test_bare_names_are_judged_by_kind_and_must_sit_at_the_root(tmp_path):
    """🔴 처방 줄의 맨 파일 이름은 리포 루트나 메모리 디렉토리에 있어야 한다(P1-22 · P2-23).

    접두사 목록 밖이라 «삭제 금지» 라 적힌 죽은 루트 파일 위에서 초록이었다. 더 깊은 곳에 실재해도 줄인 이름은
    red — 다음 세션이 어디를 열지 모른다. 점 파일 · Makefile · 여러 확장자를 함께 심는다. 죽은 파일을 역사로
    말할 때는 백틱을 뺀다(백틱 = 살아 있는 좌표). 메모리 이름은 메모리 디렉토리에서 찾는다.
    """
    repo = tmp_path / "repo"
    (repo / "src" / "templates").mkdir(parents=True)
    (repo / "src" / "templates" / "dashboard.html").write_text("x", encoding="utf-8")
    (repo / "README.md").write_text("x", encoding="utf-8")
    # 이름을 조립한다 — 백틱 슬러그를 글자로 적으면 정방향 축이 이 파일을 «없는 메모리 참조» 로 읽는다.
    note = "feedback_" + "x.md"
    index = (f"- 시작점 = `AGENTS.md` · `dashboard.html` · `.missing-config.yaml` · `Makefile` · `ci.yml` · "
             f"`x.toml` · `README.md` · `{note}`\n- 역사: AGENTS.md 는 삭제됐다\n")
    out = mod.reverse_dangling(_mem(tmp_path, {"MEMORY.md": index, note: "본문\n"}), repo)
    text = " ".join(out)
    for name in ("AGENTS.md", "dashboard.html", ".missing-config.yaml", "Makefile", "ci.yml", "x.toml"):
        assert f"{name} — 처방인데" in text, (name, out)
    assert "README.md" not in text and note not in text, out
    assert sum("AGENTS.md" in line for line in out) == 1, f"백틱 없는 역사 언급까지 잡았다: {out}"


def test_new_value_kinds_apply_in_session_notes_too(tmp_path):
    """🔴 새 값 셋(맨 파일 이름 · 테스트 수 · 머지 커밋)은 인덱스 밖 세션 메모의 진입점 절 · 진입점 줄에서도 잰다.

    이 PR 을 부른 표면이 그쪽이다 — 양성 시험이 인덱스에만 있으면 «인덱스에서만 잰다» 로 줄여도 초록이었다.
    """
    root = Path(__file__).resolve().parents[3]
    note = "## 🔖 다음 세션 진입점\n1. `AGENTS.md` 를 연다 · E2E 531 · #1 `0123abcd`\n"
    mem = _mem(tmp_path, {"MEMORY.md": "- 인덱스\n", "project_now.md": note,
                          "project_old.md": "▶️ 진입점 = `Makefile.md` · 단위 8761\n"})
    text = " ".join(mod.reverse_dangling(mem, root))
    for needle in ("project_now.md:2  AGENTS.md", "«E2E 531»", "`0123abcd`", "project_old.md:1  Makefile.md",
                   "«단위 8761»"):
        assert needle in text, (needle, text)


def test_reverse_flags_test_counts_copied_onto_prescriptive_lines(tmp_path):
    """🔴 테스트 수는 원천(실행 결과 · `e2e/EXPECTED_COUNT`)이 말한다 — 처방 줄에 복사하면 썩는다.

    실측: 인덱스 진입점의 수치가 main 보다 6 PR 뒤처졌고(P2-3), 그 수치를 무효로 만든 커밋 5개에서
    훅은 매번 돌고도 초록이었다 — 두 수치를 잇는 규칙이 없었다(P2-73 · P2-75).
    계기 뒤집기 — 같은 글이 처방 줄에서는 red, 역사 줄에서는 조용하다.
    """
    mem = _mem(tmp_path, {
        "MEMORY.md": "- 진행 중 · E2E 531 · 단위 **8754** · 8961 수집\n",
        "project_old.md": "당시 E2E 531 · 단위 8754 · 8961 수집\n",
    })
    out = mod.reverse_dangling(mem, tmp_path / "repo")
    hits = [line for line in out if "테스트 수" in line]
    assert len(hits) == 3, out
    assert all(line.startswith("MEMORY.md:1") for line in hits), out


@pytest.mark.parametrize("text", [
    "E2E 531", "E2E: 532", "e2e 531", "e2e(441 passed/1 skipped)", "E2E **536**(531 + 2)",
    "단위 8754", "단위 **8754**", "단위 테스트 8761 통과", "단위는 8761",
    "8961 수집", "**8968** 수집", "8968개 수집", "8751 passed / 4 skipped",
])
def test_copied_test_counts_are_flagged_in_their_common_forms(text, tmp_path):
    """🔴 수치는 여러 꼴로 옮겨 적힌다 — 글자 인접 한 꼴만 보면 «단위 테스트 8761» · «e2e 531» 이 지나갔다(적대 패스)."""
    out = mod.reverse_dangling(_mem(tmp_path, {"MEMORY.md": "- 진입점 · " + text + "\n"}), tmp_path / "repo")
    assert any("테스트 수" in line for line in out), (text, out)


@pytest.mark.parametrize("text", [
    "E2E 잡 30→45분", "단위 +1", "#1746 나머지 61건", "배치 단위 500건씩", "E2E 2026-11-05 재실행", "E2E 3000ms 대기",
])
def test_numbers_that_are_not_test_counts_stay_quiet(text, tmp_path):
    """대조군 — 날짜 · 시간 · 다른 뜻의 «단위» 는 테스트 수가 아니다(적대 패스가 잡은 거짓 red)."""
    out = mod.reverse_dangling(_mem(tmp_path, {"MEMORY.md": "- 진입점 · " + text + "\n"}), tmp_path / "repo")
    assert not any("테스트 수" in line for line in out), (text, out)


def test_merge_record_shas_are_checked_in_every_merge_form(tmp_path):
    """🔴 머지 기록의 커밋은 리포에 있어야 한다 — 날조 · 오타 SHA 가 exit 0 이었다(P2-72).

    꼴 = «#번호 `sha`» · «(#번호) `sha`» · «#번호 머지 `sha`» · «#번호·`sha`», 길이 7~40. 다른 꼴의 hex(배포 ·
    세션 ID)는 글자로 커밋과 못 가르므로 보지 않는다. 역사 줄의 머지 기록은 재지 않는다(append-only 역사).
    계기 뒤집기 — 실재 커밋(HEAD)은 모든 꼴에서 통과, 없는 커밋은 모든 꼴에서 red.
    """
    root = Path(__file__).resolve().parents[3]

    def rev(*args):
        return subprocess.run(["git", "-C", str(root), "rev-parse", *args, "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()

    short, full = rev("--short=8"), rev()
    fakes = ("0123abc", "0123abcd" * 5, "0123abce", "0123abcf", "0123abd0")
    good = f"- ✅ #1 `{short}` · (#2) `{full}` · #3 머지 `{short}` · #4·`{short}`\n"
    bad = f"- ✅ #5 `{fakes[0]}` · #6 `{fakes[1]}` · #7 머지 `{fakes[2]}` · (#8) `{fakes[3]}` · #9·`{fakes[4]}`\n"
    mem = _mem(tmp_path, {"MEMORY.md": good + bad + "- 배포 `0badc0de`\n",
                          "project_old.md": "옛 기록 — #10 `0123abd1` 머지\n"})
    text = " ".join(mod.reverse_dangling(mem, root))
    for sha in fakes:
        assert f"`{sha}` — 머지 기록인데" in text, (sha, text)
    assert short not in text and full not in text, text
    assert "0badc0de" not in text, f"머지 기록 꼴이 아닌 hex 를 판정했다: {text}"
    assert "0123abd1" not in text, f"역사 줄의 머지 기록까지 쟀다: {text}"


def test_reverse_fails_closed_when_git_fails(tmp_path):
    """🔴 git 이 실패하면(리포가 아님) «없는 커밋» 도 «통과» 도 아니다 — 못 쟀다고 red 로 말한다."""
    mem = _mem(tmp_path, {"MEMORY.md": "- ✅ #1 `0123abcd`\n"})
    out = mod.reverse_dangling(mem, tmp_path / "not-a-repo")
    assert any("확인하지 못했다" in line for line in out), out


@pytest.mark.parametrize("exc", [FileNotFoundError("git"), subprocess.TimeoutExpired("git", 60)])
def test_reverse_fails_closed_when_git_cannot_run(exc, tmp_path, monkeypatch):
    """🔴 git 을 아예 못 부르거나(실행 파일 없음) 시간이 넘어도 red — 예외 길이 «통과» 로 새면 안 된다."""
    def boom(*_args, **_kwargs):
        raise exc

    monkeypatch.setattr(subprocess, "run", boom)
    out = mod.reverse_dangling(_mem(tmp_path, {"MEMORY.md": "- ✅ #1 `0123abcd`\n"}), tmp_path / "repo")
    assert any("확인하지 못했다" in line for line in out), out


def test_anchor_line_and_directory_coordinates_are_judged(tmp_path):
    """🔴 앵커 · 디렉토리 좌표는 경로 부분으로 잰다 — 예전엔 통째로 건너뛰어 파일이 사라져도 조용했다.

    앵커(`path::글자`)는 그 글자가 파일에 **정확히 한 번** 있어야 산 좌표다 — 문서 앵커 가드와 같은 술어다(원장 L10
    P2-94: 메모리 축만 «있기만 하면 통과» 였다). `path#조각` 은 경로만 본다 — 예전엔 조각까지 경로로 읽어 산 파일을
    red 로 만들었다. 계기 뒤집기 — 산 좌표 셋은 조용, 죽은 · 여러 곳 · 줄번호 좌표 다섯은 red.
    """
    root = Path(__file__).resolve().parents[3]
    line = ("- 진입점 · `scripts/check_memory_refs.py::def reverse_dangling(` · `scripts/check_memory_refs.py::_NO_ANCHOR_"
            "HERE_` · `scripts/check_memory_refs.py::reverse_dangling` · `src/gone_module.py::run` · "
            "`e2e/test_gone.py:42-43` · `docs/runbooks-gone/` · `docs/STATE.md#종합-수치` · `docs/workflow/`\n")
    text = " ".join(mod.reverse_dangling(_mem(tmp_path, {"MEMORY.md": line}), root))
    for dead in ("_NO_ANCHOR_HERE_", "«reverse_dangling» 가", "src/gone_module.py::run", "e2e/test_gone.py:42-43",
                 "docs/runbooks-gone/"):
        assert dead in text, (dead, text)
    for alive in ("::def reverse_dangling(", "docs/STATE.md#", "docs/workflow/ "):
        assert alive not in text, (alive, text)


def test_markdown_links_inside_code_are_not_coordinates(tmp_path):
    """대조군 — 백틱 코드 속 `handlers[i](event)` 는 마크다운 링크가 아니다(적대 패스가 잡은 거짓 red)."""
    out = mod.reverse_dangling(_mem(tmp_path, {"MEMORY.md": "- ▶️ 진입점: `handlers[i](event)` 로 부른다\n"}),
                               tmp_path / "repo")
    assert out == [], out


# 🔴 판정 범위 — 이 축이 처방 줄에서 보는 «값» 은 넷뿐이다: 백틱 좌표(접두사 경로 · 맨 파일 이름 · 유일한 앵커 ·
#    줄번호는 거절) · 테스트 수의 흔한 꼴(E2E N · 단위 N · N 수집 · N passed) · 진입점 표지 줄 · 절의 SHA(거절) ·
#    그 밖의 머지 기록 꼴(«#번호 (머지) `sha`»)의 커밋(실재). 다른 값은 보지 않는다 — 아래가 그 부류이고, 처방
#    줄에 있어도 조용하다(낱말 «진입점» 뒤에 표지(= · : · —)가 없는 줄은 SHA 금지 밖이다). CommonMark 의 setext
#    제목 · 들여 쓴 제목도 보지 않는다. 여기서 «잡힌다» 를 단언하면 다음 사람은 이 축이 값 전부를 본다고 읽는다(P2-76).
# witness-corpus: 역방향 축이 판정하지 않는 값의 부류 — 처방 줄에 있어도 조용하다
_VALUES_THE_SCAN_DOES_NOT_JUDGE = (
    "배포 `0badc0de`",          # 머지 기록 꼴이 아닌 hex — 배포 · 세션 ID 와 글자로 못 가른다
    "#1 `ABCDEF01`",            # 대문자 hex — git 이 쓰는 꼴이 아니다
    "#99999 OPEN",              # PR 번호 · 상태 — 네트워크 없이는 못 잰다
    "docs/gone.md 를 연다",     # 백틱 없는 경로 — 백틱 = 좌표라는 규약 밖
    "E2E 는 531 이다",          # 흔한 꼴 밖의 수치 표현 — 꼴을 넓히면 이 시험을 함께 고친다
)


@pytest.mark.parametrize("text", _VALUES_THE_SCAN_DOES_NOT_JUDGE)
def test_values_outside_the_three_kinds_are_not_judged(text, tmp_path):
    """🔴 판정하지 않는 부류를 숨기지 않고 고정한다 — 넓히면 이 시험과 위 주석을 함께 고친다."""
    mem = _mem(tmp_path, {"MEMORY.md": "- 진입점 " + text + "\n"})
    assert mod.reverse_dangling(mem, tmp_path / "repo") == [], (
        "이 부류가 잡히기 시작했다면 판정 범위가 넓어진 것이다 — 이 시험과 위 주석을 함께 갱신할 것")


# ─── 원장 L10 — 규칙 ↔ 집행자 · 워크트리 · 세션 시작 ───────────────────────────


def _head_short(root: Path) -> str:
    return subprocess.run(["git", "-C", str(root), "rev-parse", "--short=8", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()


# witness-corpus: 진입점 낱말을 표지(= · : · — · 줄 끝)로 쓴 줄과 다른 뜻으로 쓴 줄 — SHA 금지는 표지 줄에만
_ENTRY_LABEL_CORPUS = (
    ("- 🔖 다음 세션 진입점 — 원장 · #1 `{sha}` 머지", True),
    ("- ▶️ 진입점 = #1 `{sha}`", True),
    ("- ▶️ 진입점: `{sha}` 부터 본다", True),
    ("- 크롬 blur() 자리 = Tab 시작점 · #1 `{sha}`", False),
    ("- 시작점을 옮겼다 · #1 `{sha}`", False),
    ("- ✅ #1 `{sha}`", False),
)


@pytest.mark.parametrize(("line", "is_entry"), _ENTRY_LABEL_CORPUS)
def test_entry_point_lines_refuse_shas_even_when_the_commit_exists(line, is_entry, tmp_path):
    """🔴 CLAUDE.md «진입점은 Issue 를 가리키고 SHA 를 적지 않는다» — 이 가드가 그 규칙의 집행자다(원장 L10).

    예전엔 «리포에 있는가» 만 봐서, 규칙을 적은 다음 날 진입점 줄에 실재 SHA 10개가 쌓여도 초록이었다. 그래서
    실재 커밋(HEAD)을 심는다 — 존재만 보는 계기는 표지 줄에서도 조용하다. 낱말을 다른 뜻으로 쓴 줄(«Tab 시작점 ·») ·
    인덱스의 다른 줄은 SHA 금지 밖이다 — 존재만 본다(실재 커밋이라 조용하다).
    """
    root = Path(__file__).resolve().parents[3]
    sha = _head_short(root)
    out = mod.reverse_dangling(_mem(tmp_path, {"MEMORY.md": line.format(sha=sha) + "\n"}), root)
    refused = [o for o in out if "진입점에 SHA" in o]
    assert bool(refused) is is_entry, (line, out)
    if not is_entry:
        assert out == [], f"표지 아닌 줄의 실재 커밋을 잡았다: {out}"


def test_entry_point_sections_refuse_any_hex_but_history_stays_quiet(tmp_path):
    """🔴 진입점 제목 아래 절은 표지가 없어도 진입점이다 — 머지 꼴이 아닌 hex(배포 ID 꼴)도 거절한다.

    같은 hex 가 그 절 밖(역사)에서는 조용하다 — 옛 메모의 산문은 append-only 역사다.
    """
    note = "## 🔖 다음 세션 진입점\n1. 배포 `0badc0de` 를 확인한다\n## 역사\n- 그때 배포 `0badc0de`\n"
    out = mod.reverse_dangling(_mem(tmp_path, {"MEMORY.md": "- 인덱스\n", "project_now.md": note}),
                               tmp_path / "repo")
    assert [o.split("  ")[0] for o in out] == ["project_now.md:2"], out


def test_line_number_coordinates_are_refused_even_when_the_path_lives(tmp_path):
    """🔴 좌표는 줄번호가 아니라 앵커다(CLAUDE.md) — 예전엔 `path:줄` 을 경로만 봐서 줄이 썩어도 초록이었다(P2-90).

    맨 파일 이름의 `:줄` 꼬리도 같다 — 예전 정규식은 꼬리 붙은 맨 이름을 아예 못 읽어 판정 밖이었다(P2-92).
    계기 뒤집기 — 산 경로 · 산 맨 이름에 줄을 붙이면 red, 같은 파일의 (공백 든) 유일한 앵커는 조용, 역사 줄은 조용.
    """
    root = Path(__file__).resolve().parents[3]
    index = ("- 진입점 · `scripts/check_memory_refs.py:12` · `README.md:3` · "
             "`scripts/check_memory_refs.py::def reverse_dangling(`\n")
    note = "옛 기록 — `scripts/check_memory_refs.py:12` 를 고쳤다\n"
    out = mod.reverse_dangling(_mem(tmp_path, {"MEMORY.md": index, "project_old.md": note}), root)
    refused = [o for o in out if "줄번호 좌표" in o]
    assert len(refused) == 2 and all(o.startswith("MEMORY.md:1") for o in refused), out
    assert len(out) == 2, f"앵커 좌표 · 역사 줄까지 잡았다: {out}"


def test_anchors_with_spaces_are_read_and_must_be_unique(tmp_path):
    """🔴 공백 든 앵커(`path::def foo(`)도 읽는다 — 예전 정규식은 그 좌표를 통째로 못 읽어 죽어도 조용했다(P2-94).

    문서 앵커 가드와 같은 술어 — 없으면 red, 두 곳 이상이면 red, 한 곳이면 조용.
    """
    root = Path(__file__).resolve().parents[3]
    index = ("- 진입점 · `scripts/check_memory_refs.py::def no_such_function(` · "
             "`scripts/check_memory_refs.py::def reverse_dangling(` · `scripts/check_memory_refs.py::re.compile(`\n")
    out = mod.reverse_dangling(_mem(tmp_path, {"MEMORY.md": index}), root)
    text = " ".join(out)
    assert "«def no_such_function(» 가 없다" in text, out
    assert "«re.compile(» 가" in text and "곳이라" in text, out
    assert "«def reverse_dangling(»" not in text, out
    assert len(out) == 2, out


def test_a_worktree_resolves_the_memory_of_its_main_checkout(tmp_path, monkeypatch, capsys):
    """🔴 워크트리 경로로 슬러그를 만들면 메모리가 없다고 «경로 drift» 로 막았다 — 워크트리 커밋마다 거짓 red(P2-76).

    슬러그는 주 체크아웃(git 공통 디렉토리의 부모)에서 나온다. 대조군 — 워크트리 경로 그대로는 찾지 못한다.
    """
    main_repo = tmp_path / "Main"
    main_repo.mkdir()

    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=main_repo,
                              capture_output=True, text=True, check=True)

    git("init", "-q")
    (main_repo / "CLAUDE.md").write_text("x\n", encoding="utf-8")
    git("add", "CLAUDE.md")
    git("commit", "-q", "-m", "init")
    worktree = tmp_path / "Main-wt-x"
    git("worktree", "add", "-q", str(worktree))
    projects = tmp_path / "projects"
    memory = projects / mod.repo_slug(main_repo.resolve()) / "memory"
    memory.mkdir(parents=True)
    monkeypatch.setattr(mod, "PROJECTS_ROOT", projects)
    monkeypatch.delenv("CLAUDE_PROJECT_MEMORY_DIR", raising=False)
    monkeypatch.setattr(mod, "DOC_FILES", ["CLAUDE.md"])

    assert mod.resolve_memory_dir(worktree) is None, "대조군 — 워크트리 경로 슬러그로 찾았다면 시험이 공허하다"
    assert mod.resolve_memory_dir(mod.main_checkout(worktree)) == memory
    assert mod.main(project_root=worktree) == 0, capsys.readouterr()


def test_session_start_reports_unreferenced_memory_as_a_count_not_an_inventory(capsys):
    """🔴 메모리 파일은 리포 문서가 아니라 인덱스가 부른다 — «미참조» 는 정상이라 이름을 다 찍으면 잡음이다.

    세션 시작 주입 115줄 중 102줄이 할 일 없는 재고였다(P2-27). 개수 한 줄만 남는다.
    """
    names = {f"note-{i}.md" for i in range(3)}
    mod.print_report({"a.md": ["CLAUDE.md"]}, names | {"a.md"}, [])
    out = capsys.readouterr().out
    assert "메모리 3개" in out, out
    assert not any(n in out for n in names), f"재고 이름을 찍었다:\n{out}"


# ── 메모리 리포 색인 상한 훅 — PC 마다 설치해야 돈다 / the memory repo's index-cap hook is per clone ──


def _hooked_mem(tmp_path):
    """색인 상한 훅 파일이 든 메모리 리포(설치 전). / A memory repo carrying the hook file, not yet installed."""
    mem = _mem(tmp_path, {"MEMORY.md": "- [규칙](r.md) — 한 줄\n"})
    subprocess.run(["git", "init", "-q"], cwd=mem, check=True, capture_output=True)
    (mem / "tools" / "hooks").mkdir(parents=True)
    (mem / "tools" / "hooks" / "pre-commit").write_text("#!/bin/sh\n", encoding="utf-8")
    return mem


def test_an_uninstalled_memory_hook_prints_the_exact_install_command(tmp_path):
    """🔴 설치 안 된 PC 는 조용히 무보호다 — 세션 시작에 실제 경로로 된 설치 명령을 찍는다(자리표시자 없이)."""
    mem = _hooked_mem(tmp_path)
    warning = mod.memory_hook_warning(mem)
    assert warning is not None
    assert f'git -C "{mem.as_posix()}" config core.hooksPath tools/hooks' in warning
    assert "<" not in warning


def test_no_warning_once_the_memory_hook_is_installed(tmp_path):
    mem = _hooked_mem(tmp_path)
    subprocess.run(["git", "config", "core.hooksPath", "tools/hooks"], cwd=mem, check=True, capture_output=True)
    assert mod.memory_hook_warning(mem) is None


def test_no_warning_for_a_memory_dir_without_the_hook(tmp_path):
    """훅을 쓰지 않는 메모리 폴더(다른 PC 의 옛 구조 · 다른 프로젝트)는 대상이 아니다."""
    assert mod.memory_hook_warning(_mem(tmp_path, {"MEMORY.md": "- 한 줄\n"})) is None


def test_session_start_shows_the_hook_warning_without_failing(tmp_path, monkeypatch, capsys):
    """경고는 찍되 판정은 바꾸지 않는다 — 메모리 리포 설정이 이 리포의 커밋을 막지 않는다."""
    mem = _hooked_mem(tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_MEMORY_DIR", str(mem))
    root = Path(__file__).resolve().parents[3]
    before = mod.main(project_root=root, advisory=False)
    assert "core.hooksPath tools/hooks" in capsys.readouterr().out
    subprocess.run(["git", "config", "core.hooksPath", "tools/hooks"], cwd=mem, check=True, capture_output=True)
    after = mod.main(project_root=root, advisory=False)
    assert "core.hooksPath tools/hooks" not in capsys.readouterr().out
    assert before == after


def test_hook_warning_survives_a_git_answer_it_cannot_decode(tmp_path, monkeypatch):
    """git 답을 못 읽으면(디코드 실패 → `stdout` None) 넘어지지 않고 경고한다 — 경고가 세션 시작 · pre-commit 판정을 바꾸지 않는다."""
    mem = _hooked_mem(tmp_path)
    monkeypatch.setattr(mod.subprocess, "run",
                        lambda args, **kw: subprocess.CompletedProcess(args, 0, stdout=None, stderr=None))
    assert "core.hooksPath tools/hooks" in mod.memory_hook_warning(mem)


def test_a_non_ascii_hooks_path_is_read_without_breaking_the_check(tmp_path):
    """비ASCII `core.hooksPath`(한글 사용자 폴더의 전역 훅 경로 등)도 읽는다 — cp949 로케일 Windows 에서 디코드가 실패해
    넘어졌다(UTF-8 로케일에서는 고치기 전에도 초록이다)."""
    mem = _hooked_mem(tmp_path)
    subprocess.run(["git", "config", "core.hooksPath", "C:/Users/홍길동/.githooks"], cwd=mem, check=True,
                   capture_output=True)
    assert "core.hooksPath tools/hooks" in mod.memory_hook_warning(mem)
