"""PostToolUse pytest 스모크 훅 정합 (회고 2026-07-18 P1 테마 C — Hook false-green 봉인).
PostToolUse pytest smoke hook (retro 2026-07-18 P1 theme C — seals the hook false-green).

기존 훅은 `pytest tests/`(전체 5566)를 60s 타임아웃에 돌려 완주 불가 → SIGTERM → `|| true` 로
삼켜져 false-green. 'Hook 신뢰' 필수 원칙의 토대가 붕괴. 이 스모크는 편집된 src 경로 → 대응
tests/unit 서브디렉토리만 빠르게 돌려(없으면 collection 스모크) 실제로 완주하는 신호를 준다.
The old hook ran the full 5566-test suite in a 60s timeout → SIGTERM → `|| true` swallow → false-green.
This smoke scopes to the affected tests/unit subdir (collection smoke fallback), so it actually finishes.

전체 게이트는 push-time(6-step ②)로 위임 — 이 훅은 best-effort 조기 실패 탐지(전체 게이트 대체 아님).
The full gate stays at push-time (6-step ②); this hook is best-effort early-failure detection.
"""
import io
import json
import subprocess
import sys
from pathlib import Path

# 훅 파일 직접 임포트 (src/ 외부) — 훅 디렉토리를 sys.path 에 더한다.
# Import the hook file directly (outside src/) by adding the hooks directory to sys.path.
sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent / ".claude" / "hooks"))

import pytest  # noqa: E402

from posttool_pytest_smoke import (  # noqa: E402
    derive_test_target, is_src_file, is_watched_file,
)

# 모듈 객체 — `_run` 을 갈아 끼워 main() 배선을 잰다. `import … as` 를 더하면 이중 import 가드에 걸린다.
# The module object, for patching `_run`; a second `import … as` would trip the dual-import guard.
smoke = sys.modules["posttool_pytest_smoke"]


# ── 순수 함수: is_src_file ───────────────────────────────────────────────
# Pure function: is_src_file

def test_is_src_file_true_for_src_paths():
    assert is_src_file("src/gate/engine.py") is True
    assert is_src_file("d:/Source/SCAManager/src/worker/pipeline.py") is True
    assert is_src_file("d:\\Source\\SCAManager\\src\\notifier\\telegram.py") is True


def test_is_src_file_false_for_non_src():
    assert is_src_file("tests/unit/gate/test_engine.py") is False
    assert is_src_file("README.md") is False
    assert is_src_file("docs/STATE.md") is False
    assert is_src_file("") is False


# ── 순수 함수: derive_test_target ────────────────────────────────────────
# Pure function: derive_test_target

def test_derive_test_target_maps_top_level_area():
    """src/<area>/... → tests/unit/<area> (영역 단위 스코프)."""
    assert derive_test_target("src/gate/engine.py") == "tests/unit/gate"
    assert derive_test_target("src/worker/pipeline.py") == "tests/unit/worker"
    assert derive_test_target("src/services/dashboard_service.py") == "tests/unit/services"


def test_derive_test_target_handles_absolute_and_backslash():
    """절대경로·백슬래시(Windows) 정규화."""
    assert derive_test_target("d:/Source/SCAManager/src/api/routes/foo.py") == "tests/unit/api"
    assert derive_test_target("d:\\Source\\SCAManager\\src\\notifier\\telegram.py") == "tests/unit/notifier"


def test_derive_test_target_none_only_when_no_matching_test_exists():
    """🔴 src 직속 파일은 **정확 대응 테스트가 없을 때만** None 이다.

    ## 이 테스트가 결함을 고정하고 있었다 (2026-07-19 회고 P2 D10)

    구 판은 `derive_test_target("src/main.py") is None` 을 단언했다 — 즉 훅이 정확한
    대응 테스트를 무시하고 0-단언 수집으로 강등하는 동작을 **정상으로 못박고** 있었다.
    실제로는 `src/` 직속 7파일 중 **6개가 `tests/unit/test_<stem>.py` 를 갖고 있다**.

    "기존 테스트가 왜 통과하는가" 를 물어야 하는 정확한 사례 — 테스트가 초록인 이유가
    구현이 옳아서가 아니라 **테스트가 결함을 기술하고 있어서**였다.
    (SMTP 587 과 같은 «기존 시험이 결함을 고정» 부류)
    """
    # 대응 테스트가 실재 → 그 파일로 매핑돼야 한다
    assert derive_test_target("src/main.py") == "tests/unit/test_main.py"
    # 대응 테스트가 없음 → None (collection 스모크 fallback)
    assert derive_test_target("src/constants.py") is None


def test_derive_test_target_none_for_non_src():
    """감시 루트 밖 → None. 시험 파일 자신은 아래 P2-54 절이 잰다."""
    assert derive_test_target("README.md") is None
    assert derive_test_target("e2e/test_dashboard.py") is None


# ── 원장 #1963 N06 P2-54 — 고친 시험 파일은 그 파일 자신을 돌린다 ─────────────────────────────

_ROOT = Path(__file__).resolve().parents[3]
# 예전엔 `/scripts/` 부분문자열에 잡혀 `tests/unit/scripts/test_test_….py` 를 찾고 없어 단언 0건 수집으로 떨어졌다
# (창 대기 2.75 시간 중 2.07 시간이 무신호). 다른 영역의 시험 파일은 감시 밖이었다.
_TEST_FILES = [
    "tests/unit/scripts/test_check_main_red.py",
    "tests/unit/hooks/test_posttool_pytest_smoke.py",
    "tests/unit/gate/test_engine.py",
]


def _forms(rel):
    absolute = _ROOT / rel
    return [rel, absolute.as_posix(), str(absolute).replace("/", "\\")]


@pytest.mark.parametrize("rel", _TEST_FILES)
def test_an_edited_test_file_targets_itself(rel):
    """🔴 상대 · 절대 · 백슬래시 꼴 모두 — 그 시험 파일 자신(단언 실행)이다."""
    assert (_ROOT / rel).is_file(), f"전제 붕괴 — {rel} 이 없다"
    for path in _forms(rel):
        assert is_watched_file(path) is True, path
        assert derive_test_target(path, _ROOT) == rel, path


@pytest.mark.parametrize(("path", "watched", "target"), [
    # 도우미 · 패키지 표식은 오늘과 같다 — `scripts` 루트로 넘어가 대응 시험이 없어 수집 스모크
    ("tests/unit/scripts/_wiring_shape.py", True, None),
    ("tests/unit/scripts/__init__.py", True, None),
    # 그 밖의 시험 도우미 · conftest 는 오늘처럼 감시 밖
    ("tests/unit/conftest.py", False, None),
    ("tests/unit/ui/_css_structure.py", False, None),
    # 지운 시험 파일 — 자기 자신이 없으면 대상 없음(수집 스모크)
    ("tests/unit/scripts/test_no_such_file_scam.py", True, None),
])
def test_only_test_files_change_their_target(path, watched, target):
    """부정 통제 — 바뀌는 것은 `tests/unit/**/test_*.py` 뿐이다. 도우미까지 자기 자신으로 돌리면 시험이 0건 모인다."""
    assert is_watched_file(path) is watched, path
    assert derive_test_target(path, _ROOT) == target, path


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("def test_x():\n    pass\n", encoding="utf-8")
    return path


def test_a_tests_unit_folder_above_the_checkout_does_not_steal_the_path(tmp_path):
    """🔴 체크아웃 위 조상에 `tests/unit` 이 있어도 — 원본은 원래 루트로, 시험 파일은 바로 그 파일로(Grok 70c92947 EXOTIC)."""
    repo = tmp_path / "tests" / "unit" / "feature" / "repo"
    edited = _touch(repo / "tests" / "unit" / "gate" / "test_engine.py")
    assert derive_test_target(edited.as_posix(), repo) == "tests/unit/gate/test_engine.py"
    assert derive_test_target(str(edited), repo) == "tests/unit/gate/test_engine.py"
    source = (repo / "src" / "gate" / "engine.py").as_posix()
    assert is_watched_file(source) is True and derive_test_target(source, repo) == "tests/unit/gate"


def test_a_nested_tests_unit_never_runs_some_other_test_file(tmp_path):
    """🔴 거짓 초록 금지 — 고친 파일이 아닌 다른 시험 파일을 돌려 ✅ 를 찍지 않는다(Grok 0163a0ea EXOTIC).

    `tests/unit/FAKE/tests/unit/gate/test_engine.py` 를 마지막 마디에서 자르면 진짜 `tests/unit/gate/test_engine.py` 가
    돌았다. 대상은 고친 파일과 같은 파일일 때만이고, 아니면 None(정직한 수집 스모크)이다.
    """
    repo = tmp_path / "repo"
    other = _touch(repo / "tests" / "unit" / "gate" / "test_engine.py")
    nested = repo / "tests" / "unit" / "FAKE" / "tests" / "unit" / "gate" / "test_engine.py"
    assert derive_test_target(nested.as_posix(), repo) is None, "남의 시험 파일을 겨눴다"
    _touch(nested)
    assert derive_test_target(nested.as_posix(), repo) == "tests/unit/FAKE/tests/unit/gate/test_engine.py"
    assert derive_test_target(other.as_posix(), repo) == "tests/unit/gate/test_engine.py"


def test_a_test_file_of_another_checkout_is_not_borrowed(tmp_path):
    """대조군 — 다른 체크아웃의 같은 이름 시험 파일을 이 체크아웃의 것으로 바꿔 돌리지 않는다."""
    mine = tmp_path / "mine"
    _touch(mine / "tests" / "unit" / "gate" / "test_engine.py")
    theirs = _touch(tmp_path / "theirs" / "tests" / "unit" / "gate" / "test_engine.py")
    assert derive_test_target(theirs.as_posix(), mine) is None


def test_main_runs_the_edited_test_file_with_assertions(monkeypatch, capsys):
    """배선 — main() 이 그 시험 파일을 단언 실행으로 넘기고 수집(`--co`)으로 떨어지지 않는다."""
    rel = "tests/unit/scripts/test_check_main_red.py"
    seen = []
    monkeypatch.setattr(smoke, "_run", lambda cmd, cwd: seen.append(cmd) or (0, ""))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"file_path": (_ROOT / rel).as_posix()}})))
    assert smoke.main() == 0
    assert len(seen) == 1, seen
    cmd = seen[0]
    assert "--co" not in cmd and cmd.count(rel) == 1, cmd
    assert f"✅ 스모크 통과 [{rel}]" in capsys.readouterr().out


# ── `.claude/hooks` 감시 (#1441) ──────────────────────────────────────────────
#
# 🔴 훅 자신이 감시 밖이었다. `_WATCHED_ROOTS` 는 `src`·`alembic`·`scripts` 였고,
#    훅을 고쳐도 스모크가 **아예 안 돌았다**. 훅은 모든 편집에 개입하는 표면이라
#    여기서 깨지면 세션 전체가 영향을 받는데, 정작 그 파일만 조기탐지가 0이었다.
#    (같은 파일 :36-38 이 「결함이 가장 많은 곳에 조기탐지가 0이었다」며 alembic·scripts 를
#     넣은 것과 같은 논리다 — 훅만 빠져 있었다.)


class TestClaudeHooksAreWatched:
    """훅 편집이 대응 테스트를 실제로 겨냥하는가."""

    @pytest.mark.parametrize("path", [
        ".claude/hooks/check_edit_allowed.py",
        "f:/repo/.claude/hooks/check_edit_allowed.py",           # 절대경로
        r"f:\repo\.claude\hooks\check_edit_allowed.py",          # Windows 구분자 (raw 필수)
    ])
    def test_hook_file_is_watched(self, path):
        assert is_watched_file(path) is True, f"훅이 감시 밖이다: {path}"

    def test_hook_maps_to_its_exact_test_file(self):
        """정확 대응 파일이 있으면 그것을 겨냥한다 — 디렉토리로 강등하지 않는다."""
        assert derive_test_target(".claude/hooks/check_edit_allowed.py") == \
            "tests/unit/hooks/test_check_edit_allowed.py"

    def test_hook_without_a_test_is_not_reported_as_passing(self):
        """🔴 대응 테스트가 없으면 **None** — 디렉토리로 강등하면 거짓 초록이 된다.

        Grok claim-review `01a0121f` 적발: 초판은 `tests/unit/hooks` 를 겨냥했다. 그러면
        그 훅을 **검증하지 않는 남의 테스트 240여 개**가 돌고 배너가 `✅ 스모크 통과` 를
        찍는다 — 이 훅이 없애려고 만들어진 바로 그 false-green 이다(파일 머리 docstring).
        `None` 이면 수집 스모크 + 「단언 0건 — 대응 테스트 없음」 배너가 나간다.
        """
        assert derive_test_target(".claude/hooks/nonexistent_hook.py") is None

    def test_nested_hook_path_resolves_to_the_hook_root(self):
        """🔴 다중 세그먼트 루트가 짧은 루트에 먼저 잡히면 안 된다 (Grok `01a0121f`).

        선언 순서로 순회하면 `src/.claude/hooks/x.py` 가 루트 `src` 로 잡혀
        `tests/unit/.claude` 라는 존재하지 않는 대상이 나왔다. 긴 루트 먼저 본다.
        """
        assert derive_test_target("src/.claude/hooks/check_edit_allowed.py") == (
            "tests/unit/hooks/test_check_edit_allowed.py"
        )

    def test_non_python_hook_asset_is_not_watched(self):
        """오탐 축 — `.json`·`.md` 는 이 스모크의 대상이 아니다."""
        assert is_watched_file(".claude/settings.json") is False
        assert is_watched_file(".claude/skills/retrospective/SKILL.md") is False

    def test_every_hook_file_resolves_to_a_target(self):
        """🔴 공허화 차단 — 리포의 실제 훅 전부가 겨냥 대상을 갖는다.

        합성 경로만 단언하면 훅이 늘었을 때 이 축이 조용히 뒤처진다.
        """
        root = Path(__file__).resolve().parents[3]
        hooks = sorted((root / ".claude" / "hooks").glob("*.py"))
        assert hooks, ".claude/hooks 에 훅이 0개 — 이 테스트가 공허하다"
        for hook in hooks:
            rel = f".claude/hooks/{hook.name}"
            assert is_watched_file(rel) is True, f"{rel} 감시 밖"
            target = derive_test_target(rel)
            assert target == f"tests/unit/hooks/test_{hook.stem}.py", (
                f"{rel} → {target}. 훅은 **자기 것을 검증하는** 테스트를 겨냥해야 한다 — "
                "남의 스위트를 돌려 ✅ 를 찍으면 이 훅이 없애려던 false-green 이다."
            )


# ── 원장 L11 — 스크립트 폴백 · 워크트리 ──────────────────────────────────────────


def test_a_script_without_its_own_test_is_not_sent_to_the_whole_directory():
    """🔴 정확 대응 시험이 없으면 None — `tests/unit/scripts` 전체로 떨어져 남의 시험 수백 건이 75 초 벽에 걸렸다(P2-83).

    None 이면 수집 스모크 + «단언 0건» 배너다. 대조군 — 정확 대응 시험이 있으면 그것을 겨냥한다.
    """
    assert derive_test_target("scripts/no_such_script_scam.py") is None
    assert derive_test_target("scripts/check_memory_refs.py") == "tests/unit/scripts/test_check_memory_refs.py"


def _git_repo_with_worktree(tmp_path):
    main_repo = tmp_path / "Main"
    (main_repo / "scripts").mkdir(parents=True)
    (main_repo / "scripts" / "foo.py").write_text("x = 1\n", encoding="utf-8")

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=main_repo,
                       capture_output=True, text=True, check=True)

    git("init", "-q")
    git("add", "scripts/foo.py")
    git("commit", "-q", "-m", "init")
    worktree = tmp_path / "Main-wt-x"
    git("worktree", "add", "-q", str(worktree))
    return worktree


def test_the_smoke_runs_in_the_checkout_that_holds_the_edited_file(tmp_path, monkeypatch, capsys):
    """🔴 워크트리에서 고친 파일은 그 워크트리에서 잰다 — 예전엔 훅 파일이 든 주 체크아웃의 옛 코드를 재고 ✅ 였다(P1-30).

    배선까지 잰다(main() 이 그 체크아웃을 cwd 로 넘기는가). 대조군 — 상대 경로 · git 밖 경로는 예전처럼 fallback.
    """
    worktree = _git_repo_with_worktree(tmp_path)
    fallback = tmp_path / "fallback"
    assert smoke.checkout_of(str(worktree / "scripts" / "foo.py"), fallback).resolve() == worktree.resolve()
    assert smoke.checkout_of("scripts/foo.py", fallback) == fallback
    loose = tmp_path / "loose"
    loose.mkdir()
    assert smoke.checkout_of(str(loose / "x.py"), fallback) == fallback

    seen = []
    monkeypatch.setattr(smoke, "_run", lambda cmd, cwd: seen.append(cwd) or (0, ""))
    payload = json.dumps({"tool_input": {"file_path": str(worktree / "scripts" / "foo.py")}})
    monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
    assert smoke.main() == 0
    assert [Path(c).resolve() for c in seen] == [worktree.resolve()], (seen, capsys.readouterr().out)
