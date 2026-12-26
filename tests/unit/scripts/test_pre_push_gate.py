"""`scripts/pre_push_gate.py` — 로컬 게이트 러너가 **CI 와 같은 것을 부르는가**.

## 왜 이 파일이 있나 (2026-08-01)

두 가지가 겹쳐 CI 왕복이 반복됐다.

1. 🔴 `make` 이 이 머신에 없다 — CLAUDE.md 가 처방하는 `make gate` 는 **실행 불가**다.
2. 🔴 `make gate` 는 있었어도 부족하다 — 그 타깃은 pytest·pylint·bandit 뿐이라
   CI 의 repo-integrity 가드와 PR-diff 한정 가드를 **하나도** 돌리지 않는다.
   (2026-08-17 정정 — 여기 «7종 · 4종» 이라 적혀 있었으나 실측은 13 · 4 였다.
   개수는 `pre_push_gate` 의 `_INTEGRITY` · `_DIFF_SCOPED` 가 정본이고
   손유지 숫자는 목록이 늘 때마다 조용히 거짓이 된다.)

실제로 한 세션에서 `Block new dual-import` 에 **두 번** 걸렸고 두 번 다 로컬은 초록이었다.

## 🔴 이 파일이 강제하는 것

러너의 목록이 **CI 워크플로에서 유도된 실제 명령과 일치**하는지 본다. 목록을 손으로
적고 그것만 검사하면 CI 가 가드를 추가해도 러너는 영영 모른다 — 그게 이 저장소가
반복해 온 observer-lie 다. 그래서 기대값을 `.github/workflows/ci.yml` **실파일에서 파싱**한다.
Asserts the runner's guard list matches what CI actually runs, parsed from ci.yml itself.
"""
import re
import subprocess  # nosec B404 — 리포 자신의 스크립트만 실행
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import pre_push_gate as gate  # noqa: E402

_ROOT = Path(__file__).resolve().parents[3]
_CI = _ROOT / ".github" / "workflows" / "ci.yml"

# ci.yml 의 `run: python scripts/check_x.py ...` 에서 스크립트 파일명만 뽑는다.
# Extract script filenames from `run: python scripts/check_x.py` lines in ci.yml.
_CI_SCRIPT = re.compile(r"run:\s*python\s+scripts/(check_\w+\.py)")


def ci_guard_scripts() -> set[str]:
    return set(_CI_SCRIPT.findall(_CI.read_text(encoding="utf-8")))


# ── 목록 정합 — 손유지 목록이 CI 와 갈라지지 않게 ──────────────────────────


def test_ci_parsing_is_not_vacuous():
    """🔴 대조군 — 파서가 고장 나면 아래 단언이 전부 공허해진다."""
    found = ci_guard_scripts()
    assert len(found) >= 8, f"ci.yml 에서 가드 스크립트를 {len(found)}개만 찾았다 — 파서 확인"


def test_runner_covers_every_ci_guard_script():
    """🔴 CI 가 부르는 `scripts/check_*.py` 를 러너도 전부 부른다.

    CI 에 가드가 추가됐는데 러너가 모르면, 로컬 초록이 CI 초록을 의미하지 않게 된다 —
    이 러너 자체가 새 observer-lie 가 되는 경로다.
    """
    covered = set(gate._INTEGRITY) | set(gate._DIFF_SCOPED)
    missing = ci_guard_scripts() - covered
    assert not missing, (
        f"CI 는 부르는데 러너가 안 부르는 가드: {sorted(missing)}\n"
        "→ scripts/pre_push_gate.py 의 _INTEGRITY / _DIFF_SCOPED 에 추가할 것."
    )


def test_runner_does_not_list_scripts_that_do_not_exist():
    """목록에 죽은 경로가 있으면 그 항목은 영원히 FAIL 이거나 무의미하다."""
    listed = (*gate._INTEGRITY, *gate._DIFF_SCOPED)
    for name in listed:
        assert (_ROOT / "scripts" / name).exists(), f"러너 목록에 없는 파일: {name}"


# ── 실패 전파 — 통과가 공허하지 않은지 ─────────────────────────────────────


def test_failed_guard_is_reported_and_propagates(monkeypatch, capsys):
    """🔴 가드 하나가 실패하면 exit 1 + 이름이 인쇄돼야 한다.

    러너가 실패를 삼키면 "로컬 게이트를 돌렸다" 는 말이 아무것도 보장하지 않는다.
    """
    calls = []

    # 🔴 `**_kw` 필수 — `_run` 이 kwarg(`show_always`)를 얻으면 좁은 더블이 TypeError 를 내고,
    #    그 증상이 "가드 실패" 로 위장된다(이 세션 `services.md` 에 등재한 함정과 동형).
    # The double must absorb kwargs, else a signature change surfaces as a fake guard failure.
    def _fake_run(label, argv, **_kw):
        calls.append(label)
        return label != gate._INTEGRITY[0]     # 첫 가드만 실패시킨다

    monkeypatch.setattr(gate, "_run", _fake_run)
    monkeypatch.setattr(gate, "_changed_test_files", lambda base: [])
    monkeypatch.setattr(gate, "_base_sha", lambda explicit: "deadbeefdeadbeef")
    monkeypatch.setattr(gate, "commit_text_failures", lambda base: [])
    monkeypatch.setattr(gate, "changed_pylint_failures", lambda py, base: [])
    monkeypatch.setattr(sys, "argv", ["pre_push_gate.py"])

    assert gate.main() == 1
    out = capsys.readouterr().out
    assert gate._INTEGRITY[0] in out, "실패한 가드 이름이 인쇄되지 않았다"
    assert "실패 1건" in out


def test_all_pass_returns_zero(monkeypatch, capsys):
    monkeypatch.setattr(gate, "_run", lambda label, argv, **_kw: True)
    monkeypatch.setattr(gate, "_changed_test_files", lambda base: [])
    monkeypatch.setattr(gate, "_base_sha", lambda explicit: "deadbeefdeadbeef")
    monkeypatch.setattr(gate, "commit_text_failures", lambda base: [])
    monkeypatch.setattr(gate, "changed_pylint_failures", lambda py, base: [])
    monkeypatch.setattr(sys, "argv", ["pre_push_gate.py"])
    assert gate.main() == 0


def test_blind_spots_are_always_printed(capsys):
    """🔴 "여기 초록 = CI 초록" 오독 차단이 이 러너의 안전장치다 — 조용해지면 안 된다."""
    gate.print_blind_spots(full=False)
    out = capsys.readouterr().out
    assert "보지 못하는" in out
    for needle in ("CodeQL", "TruffleHog", "lint-js", "PG-only", "E2E"):
        assert needle in out, f"미포함 축 고지에서 {needle} 가 빠졌다"


@pytest.mark.parametrize("full", [True, False])
def test_slow_axes_are_declared_when_not_run(full, capsys):
    """`--full` 없이 돌렸으면 pylint·bandit·pytest 가 **안 돌았다**고 말해야 한다."""
    gate.print_blind_spots(full=full)
    out = capsys.readouterr().out
    assert ("--full" in out and "pylint" in out) is not full


# ── 실행 스모크 — 스크립트가 실제로 돌아간다 ───────────────────────────────


def test_script_runs_standalone():
    """🔴 배선(불변식 3) — `py -3 scripts/pre_push_gate.py --help` 가 실제로 실행된다.

    import 가능함과 standalone 실행 가능함은 다르다(`scripts/` 는 패키지가 아니다).
    """
    proc = subprocess.run(  # nosec B603
        [sys.executable, "scripts/pre_push_gate.py", "--help"],
        cwd=str(_ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=60, check=False,
    )
    assert proc.returncode == 0, f"standalone 실행 실패: {proc.stderr[:300]}"
    assert "--full" in proc.stdout


# ── R30 — 인터프리터 이원 관측면 / interpreter drift observability ──────────
#
# 로컬 인터프리터(3.14)와 CI(3.12, 7지점 전부)가 갈라져 있다 — 6-step ② 의
# "push 전 전체 통과 실측" 이 **다른 런타임에서의 통과**라 버전 의존 회귀를 못 잡는데,
# 그 이원을 인쇄하는 관측면이 없었다. 아래는 그 관측면의 계약이다.
# Local (3.14) and CI (3.12) interpreters diverge; the local green never meant a CI green
# for version-dependent regressions, and nothing printed that split. These pin the contract.
#
# 🔴 신규 심볼은 모듈 attribute 로만 접근한다(top-level from-import 금지) —
#    구현 전에는 AttributeError 로 RED 가 되고 collection 은 깨지지 않는다.
# New symbols are reached as module attributes only, so pre-implementation runs
# fail RED at call time (AttributeError) without breaking collection.


def test_ci_python_versions_parsed_nonempty_and_wellformed():
    """🔴 `_ci_python_versions()` — ci.yml **실파일**에서 파싱, 비공허 + `3.N` 형태.

    {"3.12"} 하드코딩 단언 금지 — CI 가 버전을 범프하는 순간 이 가드가 drift 가 아니라
    **자기 자신** 때문에 red 가 되어(가드 자살) 사람이 가드를 끄게 된다. 그래서
    형태(`^3\\.\\d+$`)와 비공허성만 고정하고, 값은 ci.yml 이 말하게 둔다.
    No hardcoded {"3.12"}: pinning the value would make a legitimate CI bump kill the
    guard itself, so only shape and non-emptiness are asserted.
    """
    versions = gate._ci_python_versions()
    assert versions, "ci.yml 에서 python-version 을 하나도 못 찾았다 — 파서/워크플로 확인"
    for version in versions:
        assert re.fullmatch(r"3\.\d+", version), f"python-version 형식이 아니다: {version!r}"


def test_drift_line_warns_on_mismatch():
    """🔴 로컬 ∉ CI 집합 → 경고 마커 + **양쪽 버전 문자열**이 한 줄에 다 보여야 한다.
    A mismatch must carry the warning marker plus both version strings in one line."""
    line = gate.interpreter_drift_line("3.14", {"3.12"})
    assert "⚠️" in line, "버전 불일치인데 경고 마커가 없다"
    assert "3.14" in line, f"로컬 버전이 라인에 없다: {line!r}"
    assert "3.12" in line, f"CI 버전이 라인에 없다: {line!r}"


def test_drift_line_informational_when_matching():
    """로컬 ∈ CI 집합 → 경고 없이 정보만 — 항상 경고하면 아무도 안 읽는다(경고 피로).
    Matching interpreters yield an informational line; constant warnings breed fatigue."""
    line = gate.interpreter_drift_line("3.12", {"3.12"})
    assert "⚠️" not in line, f"일치하는데 경고가 붙었다: {line!r}"
    assert "3.12" in line, "정보 라인에도 버전은 보여야 한다"


def test_drift_line_fails_loud_on_empty_ci_set():
    """🔴 CI 집합이 비었다(파싱 실패) → "⚠️" + 파싱 실패 명시 — 조용한 생략 금지.

    "CI 버전을 못 읽었으니 이 축은 건너뛴다" 는 **가드가 있는데 안 보는** 가장 조용한
    fail-open 형태다 — 파싱이 깨진 날부터 drift 가 무관측으로 돌아간다. fail-closed.
    An empty CI set must warn loudly; silently dropping the axis is the quiet fail-open.
    """
    line = gate.interpreter_drift_line("3.14", set())
    assert "⚠️" in line, "파싱 실패가 조용히 지나갔다 — fail-closed 위반"
    # 🔴 "⚠️ 존재" 만 단언하면 이 분기를 죽여도 mismatch fallthrough 가 우연히 ⚠️ 를 내
    #    green 이 된다(뮤테이션 M2 실측 — 이 단언이 없던 초판에서 생존). 분기 고유 문구
    #    (파싱 실패 명시)를 고정해야 분기가 load-bearing 이 된다.
    # Asserting only the marker let the dead branch survive via the mismatch fallthrough
    # (mutation M2, measured). Pin the branch-specific wording to make it load-bearing.
    assert "파싱 실패" in line, f"파싱 실패가 원인으로 명시되지 않았다: {line!r}"


def test_blind_spots_always_prints_interpreter_axis(capsys):
    """🔴 배선(3-불변식 ③) — `print_blind_spots` 가 --full 무관하게 이 축을 항상 인쇄.

    순수 함수(`interpreter_drift_line`)가 옳아도 진입점에 배선되지 않으면 관측면은 0 이다.
    뮤테이션: 인쇄 호출을 제거하면 이 테스트만 red — R30 관측면의 **유일한 배선 단언**.
    Wiring assertion: correct pure functions reach nobody unless the entry point prints
    them; removing that print turns exactly this test red.
    """
    gate.print_blind_spots(False)
    out = capsys.readouterr().out
    local = f"{sys.version_info.major}.{sys.version_info.minor}"
    assert "CI" in out, "인터프리터 축에 CI 언급이 없다"
    assert local in out, f"로컬 인터프리터 {local} 가 blind-spot 출력에 없다"
    # 🔴 --full=True 축도 고정 (Grok `019fbe61` F1) — False 만 단언하면 인쇄를
    #    `if not full:` 블록 안으로 옮기는 리팩터가 초록인 채 --full 경로의 관측면을 지운다.
    # Pin the full=True path too: asserting only False lets a refactor nest the print
    # under `if not full:` and silently drop the axis on --full runs.
    gate.print_blind_spots(True)
    out_full = capsys.readouterr().out
    assert local in out_full, f"--full 경로에서 인터프리터 축이 사라졌다: {out_full!r}"


# ── 회고 원장 L13 — 잡 등재 · PR 맥락 가드의 «안 잼» ──────────────────────────────


def _ci_job_ids() -> set[str]:
    import yaml

    return set(yaml.safe_load(_CI.read_text(encoding="utf-8"))["jobs"])


def test_every_ci_job_is_accounted_for():
    """P2-24 — 새 required 잡(Dockerfile build)이 «보지 못하는 축» 에서 빠져 있었다. 잡은 «여기서 돈다» 와
    «안 돈다(이유)» 중 정확히 한쪽에 있어야 한다."""
    jobs = _ci_job_ids()
    assert len(jobs) >= 8, f"ci.yml 잡을 {len(jobs)}개밖에 못 읽었다 — 이 시험이 공허하다"
    not_covered = set(gate._NOT_COVERED_JOBS)
    assert not gate._COVERED_JOBS & not_covered, gate._COVERED_JOBS & not_covered
    assert jobs == gate._COVERED_JOBS | not_covered, (
        f"등재 안 된 잡 {sorted(jobs - gate._COVERED_JOBS - not_covered)} · "
        f"없는 잡 {sorted((gate._COVERED_JOBS | not_covered) - jobs)}")


# witness-corpus: P2-24 가 짚은 «보지 못하는 축» 누락 잡 — #1722 · #1724 가 required 로 더한 운영 이미지 잡과 그 형제
_JOBS_THE_GATE_CANNOT_RUN = ["docker-image", "pg-concurrency"]


@pytest.mark.parametrize("job", _JOBS_THE_GATE_CANNOT_RUN)
def test_jobs_the_gate_cannot_run_are_printed_as_blind_spots(job, capsys):
    assert job not in gate._COVERED_JOBS
    gate.print_blind_spots(full=True)
    printed = [line.strip().removeprefix("· ") for line in capsys.readouterr().out.splitlines()]
    assert gate._NOT_COVERED_JOBS[job] in printed


def test_unmeasured_exit_zero_prints_skip_but_a_failure_is_never_hidden(capsys):
    assert gate._run("probe", [sys.executable, "-c", "pass"], unmeasured=True) is True
    assert capsys.readouterr().out.split()[0] == "SKIP"
    assert gate._run("probe", [sys.executable, "-c", "raise SystemExit(1)"], unmeasured=True) is False
    assert capsys.readouterr().out.split()[0] == "FAIL"


def _record_runs(monkeypatch):
    seen = {}

    def fake_run(label, argv, **kwargs):
        seen[argv[1].removeprefix("scripts/")] = {"argv": argv, **kwargs}
        return True

    monkeypatch.setattr(gate, "_run", fake_run)
    return seen


def test_pr_context_guards_are_unmeasured_without_a_body(monkeypatch):
    seen = _record_runs(monkeypatch)
    gate.run_integrity(sys.executable, None)
    assert {name for name, call in seen.items() if call.get("unmeasured")} == set(gate._NEEDS_PR_CONTEXT)


def test_the_count_claim_guard_is_unmeasured_without_a_body(monkeypatch):
    """🔴 본문 수치 가드는 본문이 없으면 잴 것이 없다 — exit 0 을 «OK» 가 아니라 «SKIP» 으로 찍는다.

    테스트 수를 문서에 적던 때는 본문 없이도 STATE 를 실측과 대조했다. 그 축이 없어진 지금
    본문 없는 실행이 낸 초록은 아무것도 재지 않은 초록이다.
    """
    seen = _record_runs(monkeypatch)
    gate.run_integrity(sys.executable, None)
    call = seen["check_test_count_sync.py"]
    assert call.get("unmeasured") is True, call
    assert call["argv"][2:] == [], f"수치 가드에 남은 인자: {call['argv'][2:]}"


def test_a_body_makes_every_guard_measure_like_ci(monkeypatch):
    seen = _record_runs(monkeypatch)
    context = {"PR_BODY": "b", "PR_TITLE": "t", "PR_BASE_SHA": "a" * 40, "PR_HEAD_SHA": "b" * 40}
    monkeypatch.setattr(gate, "_changed_test_files", lambda _base: ["tests/unit/test_x.py"])
    gate.run_integrity(sys.executable, context)
    gate.run_diff_scoped(sys.executable, "a" * 40, context)
    assert "-m" in seen, "flake8 호출을 못 잡았다 — 이 단언이 공허하다"
    assert not any(call.get("unmeasured") for call in seen.values())
    assert all(call.get("env") == context for call in seen.values())


# witness-corpus: PR 본문을 읽지만 본문 없이도 제 축(변경 diff)을 재는 가드 — «안 잼» 으로 찍으면 안 된다
_BODY_READERS_THAT_STILL_MEASURE = ["check_witness_set_predicates.py"]


@pytest.mark.parametrize("guard", _BODY_READERS_THAT_STILL_MEASURE)
def test_body_readers_that_still_measure_are_not_marked_unmeasured(guard, monkeypatch):
    seen = _record_runs(monkeypatch)
    gate.run_integrity(sys.executable, None)
    gate.run_diff_scoped(sys.executable, "a" * 40, None)
    assert not seen[guard].get("unmeasured"), guard


def test_pr_context_has_the_ci_shape(tmp_path):
    body = tmp_path / "body.md"
    body.write_text("pytest tests/unit → 1 passed / 0 skipped\n", encoding="utf-8")
    context = gate.pr_env(str(body), "제목", "c" * 40)
    assert set(context) == {"PR_BODY", "PR_TITLE", "PR_BASE_SHA", "PR_HEAD_SHA"}
    assert context["PR_BODY"].startswith("pytest tests/unit") and context["PR_TITLE"] == "제목"
    assert context["PR_BASE_SHA"] == "c" * 40
    assert len(context["PR_HEAD_SHA"]) == 40 and all(ch in "0123456789abcdef" for ch in context["PR_HEAD_SHA"])
    assert gate.pr_env(None, "", "c" * 40) is None


def test_blind_spots_name_the_jobs_the_gate_covers(capsys):
    """여기 초록이 덮는 CI 잡을 그대로 찍는다 — 그 밖의 잡은 위 «보지 못하는 축» 이다."""
    gate.print_blind_spots(full=True)
    lines = [line.strip() for line in capsys.readouterr().out.splitlines()]
    covered = [line for line in lines if line.startswith("· 여기서 도는 ci.yml 잡: ")]
    assert len(covered) == 1, lines
    assert set(covered[0].split(": ", 1)[1].split(" · ")) == gate._COVERED_JOBS


# ── 커밋문의 대화 주소 (원장 #2053 P2-17) ──────────────────────────────────────────

_SESSION_URL = "https://claude" + ".ai/code/" + "session_" + "01Ab" * 6


@pytest.mark.parametrize(("message", "ok"), [
    ("fix: x\n\nCo-Authored-By: a <noreply@anthropic.com>", True),
    ("fix: x\n\nClaude-Session: " + _SESSION_URL, False),
    ("docs: claude.ai/code 화면을 설명한다", True),
])
def test_a_session_url_in_a_commit_message_stops_the_push(tmp_path, monkeypatch, capsys, message, ok):
    """🔴 커밋문은 게시 전 검사 훅을 거치지 않고 공개된다 — push 전에 잰다. 주소는 다시 찍지 않는다."""
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                               *args], cwd=tmp_path, check=True, capture_output=True, text=True, encoding="utf-8").stdout
    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "base")
    base = git("rev-parse", "HEAD").strip()
    git("commit", "-q", "--allow-empty", "-m", message)
    git("commit", "-q", "--allow-empty", "-m", "later")
    monkeypatch.setattr(gate, "_ROOT", tmp_path)
    assert (gate.commit_text_failures(base) == []) is ok
    assert _SESSION_URL not in capsys.readouterr().out


def test_unreadable_commit_messages_are_a_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "_ROOT", tmp_path)
    assert gate.commit_text_failures("0" * 40)


# ── 바뀐 줄의 pylint — CodeQL 이 push 뒤에야 말하던 것을 먼저 본다([WBS] #2053 «정할 것» 22) ──


def _pylint_repo(tmp_path, monkeypatch, before, after):
    """`before` 를 커밋하고 `after` 를 얹은 리포 — (기준 커밋) / a repo with `after` committed on top of `before`."""
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path,
                              capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()

    git("init", "-q")
    for files in (before, after):
        for name, text in files.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text, encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", "x")
    monkeypatch.setattr(gate, "_ROOT", tmp_path)
    return git("rev-parse", "HEAD~1")


_CLEAN = '"""doc"""\n\n\ndef first():\n    """doc"""\n    return 1\n'
# witness-corpus: CodeQL 이 push 뒤에 note 로 잡던 부류 — 안 쓰는 지역 변수 · 두 번째 import · 값 없는 문장 · 갈래마다 다른 반환
_CODEQL_NOTES = {
    "unused-variable": "\n\ndef two():\n    spare = 1\n",
    "reimported": "\n\ndef two():\n    import os\n    import os\n    return os\n",
    "pointless-statement": "\n\ndef two(a):\n    a == 1\n",
    "inconsistent-return-statements": "\n\ndef two(a):\n    if a:\n        return 1\n",
}


@pytest.mark.parametrize("rule", sorted(_CODEQL_NOTES))
@pytest.mark.parametrize("name", ["scripts/x.py", "tests/unit/test_x.py", "src/x.py"])
def test_what_codeql_would_note_stops_the_push(rule, name, tmp_path, monkeypatch, capsys):
    base = _pylint_repo(tmp_path, monkeypatch, {name: _CLEAN}, {name: _CLEAN + _CODEQL_NOTES[rule]})
    assert gate.changed_pylint_failures(sys.executable, base) != []
    assert rule in capsys.readouterr().out


def test_old_findings_in_a_touched_file_do_not_stop_the_push(tmp_path, monkeypatch):
    """대조군 — 이 PR 이 쓰지 않은 줄의 지적은 막지 않는다. 바뀐 줄이 깨끗하면 지나간다."""
    old = _CLEAN + _CODEQL_NOTES["unused-variable"]
    base = _pylint_repo(tmp_path, monkeypatch, {"src/x.py": old}, {"src/x.py": old + "\n\nTHIRD = 3\n"})
    assert gate.changed_pylint_failures(sys.executable, base) == []


def test_style_rules_apply_only_to_src(tmp_path, monkeypatch):
    """점수는 `src/` 만 잰다 — 시험 · 스크립트에는 CodeQL 과 겹치는 규칙만 본다."""
    bare = "def no_doc():\n    return 1\n"
    base = _pylint_repo(tmp_path, monkeypatch, {"README": "x"}, {"tests/unit/test_x.py": bare})
    assert gate.changed_pylint_failures(sys.executable, base) == []
    base = _pylint_repo(tmp_path / "b", monkeypatch, {"README": "x"}, {"src/x.py": bare}) if (tmp_path / "b").mkdir() is None else ""
    assert gate.changed_pylint_failures(sys.executable, base) != []


def test_no_python_change_runs_nothing(tmp_path, monkeypatch, capsys):
    base = _pylint_repo(tmp_path, monkeypatch, {"a.md": "x"}, {"a.md": "y"})
    assert gate.changed_pylint_failures("없는-파이썬", base) == []
    assert "변경된 Python 파일 없음" in capsys.readouterr().out


@pytest.mark.parametrize("py", ["없는-파이썬", None], ids=["못 띄움", "못 읽음"])
def test_an_unmeasured_pylint_is_a_failure(py, tmp_path, monkeypatch):
    """🔴 못 쟀으면 통과가 아니다 — pylint 이 없거나 출력이 JSON 이 아니다."""
    base = _pylint_repo(tmp_path, monkeypatch, {"a.md": "x"}, {"src/x.py": _CLEAN})
    if py is None:
        py = sys.executable
        monkeypatch.setattr(gate, "_PYLINT_CODEQL_RULES", "no-such-option --bad")
        (tmp_path / "pylint.py").write_text("print('boom')\n", encoding="utf-8")
    assert gate.changed_pylint_failures(py, base) != []
