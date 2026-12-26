#!/usr/bin/env python3
"""push 전에 **CI 가 실제로 강제하는 가드**를 로컬에서 돌린다 — `make` 비의존 진입점.

## 왜 만드나 (2026-08-01 실측)

두 가지가 겹쳐 CI 왕복이 반복됐다.

1. 🔴 **`make` 이 이 머신에 없다**(`make: command not found`). CLAUDE.md 가 처방하는
   `make gate`·`make test`·`make lint` 는 **전부 실행 불가**다. 가드가 틀린 게 아니라
   **호출 명령이 존재하지 않는다**(backlog R29).
2. 🔴 **`make gate` 는 있었어도 부족하다.** 그 타깃은 `pytest` + `pylint` + `bandit` 뿐이라
   CI 의 **repo-integrity 가드와 PR-diff 한정 가드**를 하나도 돌리지 않는다(목록 정본은
   아래 `_INTEGRITY` · `_DIFF_SCOPED`). 실제로 이 세션은
   `Block new dual-import` 에 **두 번** 걸렸고, 두 번 다 로컬에서는 초록이었다.
   ⚠️ 2026-08-17 정정 — 이 자리에 «repo-integrity 7종 · PR-diff 한정 4종» 이라 적혀 있었다.
   :24 가 «개수를 여기 적지 않는다» 고 기록한 바로 그 docstring 이 두 문단 위에서 그것을
   어기고 있었고, 그 «7종» 은 실측 13 과 어긋난 채였다.
   The count was written here despite the rule three paragraphs below forbidding it.

즉 "가드가 수행되지 않는" 가장 단순한 형태 — 가드는 옳은데 **로컬에서 부를 방법이 없었다.**

## 이 스크립트가 덮는 것 / 덮지 못하는 것 (정직 기준)

덮는다 — CI 가 강제하고 로컬에서 네트워크 없이 재현 가능한 것:
  · repo-integrity stdlib 가드 (whole-repo 상태) — 목록 정본은 `_INTEGRITY`
  · PR-diff 한정 — 목록 정본은 `_DIFF_SCOPED` + flake8 F401/F841 + 바뀐 줄의 pylint
  · `--full` 시 pylint(임계는 README 배지에서 파생) + bandit + `pytest tests/unit`

  개수를 여기 적지 않는다 — 2026-08-16 실측에서 이 docstring 의 «7종» 이 실제 13 과
  어긋나 있었다. 목록이 늘면 손유지 숫자가 조용히 거짓이 된다(N지점 손유지).
  Counts are not duplicated here; the tuples above are the single source.

**덮지 못한다** — 여기서 초록이어도 CI 는 red 일 수 있다. 목록 정본은 `_NOT_COVERED`.
이 목록을 **출력 끝에 항상 인쇄한다** — "여기 초록 = CI 초록" 으로 읽히면 새 observer-lie 다.

## 사용법 / Usage

    py -3 scripts/pre_push_gate.py              # 빠른 가드만 (수 초)
    py -3 scripts/pre_push_gate.py --full       # + pylint · bandit · pytest tests/unit
    py -3 scripts/pre_push_gate.py --base origin/main

exit 0 = 덮는 범위 전건 통과 / exit 1 = 하나 이상 실패(어느 것인지 인쇄).
"""
import argparse
import json
import os
import re
import subprocess  # nosec B404 — 리포 자신의 가드 스크립트만 실행한다
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]

# PR 본문 env 이름은 유일한 리더가 갖는다 — 넣는 쪽도 그 상수를 쓴다(이름을 두 곳에 두지 않는다).
# standalone 실행이라 형제 스크립트를 경로로 가져온다(`check_witness_set_predicates.py` 와 같은 관용구).
# The body env name is owned by the sole reader; imported by path because this runs standalone.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_claim_review_trace import PR_BODY_ENV  # noqa: E402  # pylint: disable=wrong-import-position
from scan_publish import count_kinds  # noqa: E402  # pylint: disable=wrong-import-position

# CI 워크플로의 `python-version: "X.Y"` 지점 — 로컬↔CI 인터프리터 이원 관측용 (backlog R30).
# 🔴 기지 한계 (Grok `019fbe61` F2·F3 — 정직 명시): 원시 텍스트 정규식이라 **주석 안의 핀도
#    집합에 들어간다**(현 ci.yml 은 주석 핀 0). ci.yml 외 워크플로(body-edit 등)와 micro
#    버전(3.12.x)은 이 축의 범위 밖이다 — 이 축은 minor 이원(3.14↔3.12)의 관측면일 뿐이다.
# Known limits: a raw-text regex also collects commented pins (none today); other
# workflows and micro versions are out of scope — this axis observes the minor split only.
_CI_WORKFLOW = _ROOT / ".github" / "workflows" / "ci.yml"
_PY_VERSION_RE = re.compile(r"python-version:\s*[\"']?(3\.\d+)")

# whole-repo 상태 가드 — CI `repo-integrity` job 과 같은 목록.
# Whole-repo state guards, mirroring the CI repo-integrity job.
_INTEGRITY = (
    # 커밋된 병합 충돌 마커 (2026-08-12 실사고 — README 2종이 `#1328` 이래 깨진 채 main 에 있었다).
    # 🔴 문서 가드들 **앞**에 둔다 — 마커를 먼저 잡지 않으면 충돌 블록 안의 줄을 읽은 가드가
    #    깨진 파일 위에서 "정합 ✅" 를 인쇄한다.
    # Runs first, so no doc guard prints agreement on top of a conflicted file.
    "check_conflict_markers.py",
    "check_docs_sync.py",
    "check_architecture_tree_sync.py",
    "check_guard_fail_open.py",
    "check_env_vars_sync.py",
    "check_config_5way_sync.py",
    # 문서 좌표 = 앵커 (2026-08-26). 줄번호는 위에 코드가 삽입되면 조용히 거짓이 된다 —
    # 실측: 머지 3건이 하루 만에 24건을 무효화했고 그때 red 는 0건이었다.
    # Doc coordinates must be anchors: line numbers go silently false on any insertion above.
    "check_doc_anchors.py",
    # 🔴 민감 경로 hold 의 drift (2026-08-27). 그 목록은 손유지인데 강제자가
    #   없었다 — 실측: 강한 보안 원시요소를 쓰는 14파일 중 **10개가 hold 밖**이었고
    #   거기에 웹훅 서명 검증 두 곳이 있었다. auto_merge 는 4개 리포 중 3개에서 켜져 있다.
    # The hold list had no enforcer; 10 of 14 strong-primitive files were outside it.
    "check_sensitive_path_drift.py",
    "check_claim_review_trace.py",
    # 문서 총량 — 늘었으면 본문 `doc-growth:` 사유. 본문이 없으면 «안 잼» / growth needs a body reason
    "check_doc_growth.py",
    # lint-js job — 가드 자체는 순수 파이썬(eslint 검사 **범위**가 비었는지만 본다).
    # The guard itself is pure Python: it only checks the eslint scope is non-empty.
    "check_lint_js_nonvacuous.py",
    # e2e job — 수집 건수 baseline (backlog R58). 검사 **범위 축소**가 조용히 통과하던 축.
    # E2E scope: a shrinking collection is a failure, not a pass.
    "check_e2e_scope.py",
    # P1 역-뮤테이션 — PR env(base/head SHA)가 없으면 즉시 exit 0 이라 이 러너는 `SKIP` 으로 찍는다.
    # `--pr-body` 를 주면 CI(`test-and-analyze` job)와 같은 env 로 실제로 돈다.
    # Without the PR env it exits 0 and this runner prints SKIP; with --pr-body it runs like CI.
    "check_reverse_mutation.py",
    # 본문 수치 줄 ↔ 실측 — 본문이 없으면 잴 것이 없어 `SKIP`. `--pr-body` 면 수집값과 대조한다
    # (로컬엔 junit 이 없어 「돌렸는가」가 아니라 「수가 신선한가」만 잰다).
    # The PR-body count claim; without a body there is nothing to compare (SKIP).
    "check_test_count_sync.py",
)

# PR-diff 한정 가드 — base sha 를 인자로 받는다.
# Diff-scoped guards; each takes the base sha.
_DIFF_SCOPED = (
    # 🔴 새 증거집합 술어에 외부 반례 코퍼스 강제 (2026-08-27 원인분석의 처방).
    #   실측: 조용한 결함 발견율 13% vs 시끄러운 결함 89% · 기전 인지 후 재발 62%.
    #   교훈을 적어 두는 채널은 62% 실패한다 — 결정 지점에 fail-closed 로 둔다.
    # Forces an external counterexample corpus for new finite-witness-set predicates.
    "check_witness_set_predicates.py",
    "check_dual_import.py",
    "check_noqa_sideeffect.py",
    "check_dead_code.py",
    # B8 래칫 — 이 PR 이 쓴 «원문 글자 포함» 단언만 막는다(회고 원장 L12 P2-52).
    # Ratchet on raw-text substring asserts this PR wrote.
    "check_raw_text_asserts.py",
)

# ci.yml 잡을 이 스크립트가 어떻게 다루나 — 잡이 늘면 `test_pre_push_gate.py` 가 둘 중 한쪽 등재를 요구한다
# (회고 원장 L13 P2-24 — 새 required 잡이 «보지 못하는 축» 에서 빠져 있었다).
# How this runner treats each ci.yml job; a new job must be listed on one side (the test enforces it).
_COVERED_JOBS = frozenset({"repo-integrity", "lint-changed-tests", "lint-src"})
_NOT_COVERED_JOBS = {
    "secret-scan": "TruffleHog — 서비스/네트워크 의존",
    "dependency-audit": "pip-audit — 서비스/네트워크 의존",
    "lint-js-nonvacuous": "lint-js — node + eslint 필요(여기선 검사 범위만)",
    "pg-concurrency": "PG-only job — PostgreSQL 서비스 필요",
    "test-and-analyze": "tests/integration · 커버리지 · skip 집합 대조(--strict-skips) · semgrep 스키마 덤프 — 이 스크립트는 --full 에서도 단위만 돈다",
    "docker-image": "Dockerfile build + analyzer contract — Docker 필요(운영 이미지 빌드 · 분석기 계약 · 출력 오라클)",
    # 🔴 required check 인데 여기선 수집 건수(check_e2e_scope)만 본다 — 템플릿 변경이 4테마
    #    AA 대비 e2e 를 깨뜨린 채 이 게이트가 전건 초록이었다.
    # A required CI check; only its collection count is compared here, never a run.
    "e2e-shard": "E2E 샤드 — 브라우저 필요, 여기선 수집 건수만 대조. "
           "로컬: `py -3 -m pytest e2e/ -p no:asyncio` (한 파일·`-k` 로 좁힐 수 있다)",
    "e2e": "E2E (Playwright) — 샤드 결과를 모으는 잡(CI 아티팩트가 있어야 잰다)",
}
# 여기서 초록이어도 CI 가 red 일 수 있는 축 — 항상 인쇄한다.
# Axes this runner cannot see; printed every run so green here is never read as green in CI.
_NOT_COVERED = ("CodeQL · Codecov(patch coverage) — 서비스 의존", *_NOT_COVERED_JOBS.values())

# PR 맥락(본문 · base/head)이 있어야 재는 가드 — 맥락 없이 낸 exit 0 은 «OK» 가 아니라 «안 잼» 이다
# (회고 원장 L13 P2-75 — 비봇 PR 빨강의 거의 절반이 바로 이 두 스텝이었다). `--pr-body` 를 주면 CI 처럼 잰다.
# Guards that need the PR context: their exit 0 without it is "not measured", not "OK".
_NEEDS_PR_CONTEXT = frozenset({"check_claim_review_trace.py", "check_reverse_mutation.py", "check_doc_growth.py",
                               "check_test_count_sync.py"})


def _make_stdout_safe():
    """Windows cp949 stdout 에서 이모지/한글 출력 크래시 방지 — UTF-8 재구성(errors=replace).
    Guard against the cp949 emoji/Korean print crash on Windows (UTF-8, replace on miss).

    🔴 standalone 실행이라 공유 헬퍼를 import 할 수 없다 — 검증된 관용구를 복제한다
    (정책 16 최소 추상화). 누락 방지 = `tests/unit/scripts/test_stdout_encoding_guard.py`.
    """
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass  # 재구성 불가한 스트림(파이프·구버전) — 출력 인코딩은 최선 노력 / best-effort only


def _run(label: str, argv: list[str], env: dict | None = None, unmeasured: bool = False) -> bool:
    """한 가드를 돌리고 통과 여부를 반환한다.

    🔴 `unmeasured` — 재료(PR 맥락)가 없어 아무것도 못 잰 exit 0 은 «OK» 가 아니라 «SKIP» 으로 찍는다.
    An exit 0 that measured nothing (no PR context) prints SKIP, not OK.
    """
    proc = subprocess.run(  # nosec B603 — argv 는 이 파일의 상수 + base sha
        argv, cwd=str(_ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=False,
        env={**os.environ, **env} if env else None,
    )
    ok = proc.returncode == 0
    if ok and unmeasured:
        print(f"  SKIP {label} — PR 맥락(본문 · base/head)이 없어 안 쟀다 · `--pr-body <파일>` 을 주면 CI 처럼 잰다")
        return ok
    print(f"  {'OK  ' if ok else 'FAIL'} {label}")
    if not ok:
        body = (proc.stdout or "") + (proc.stderr or "")
        for line in body.strip().splitlines()[:12]:
            print(f"       {line}")
    return ok


def _base_sha(explicit: str | None) -> str:
    """diff 기준점 — 미지정 시 `origin/main` 과의 merge-base."""
    if explicit:
        return explicit
    proc = subprocess.run(  # nosec B603
        ["git", "merge-base", "origin/main", "HEAD"], cwd=str(_ROOT),
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    return proc.stdout.strip() or "origin/main"


def _changed_test_files(base: str) -> list[str]:
    proc = subprocess.run(  # nosec B603
        ["git", "diff", "--name-only", "--diff-filter=ACMR", base, "HEAD", "--", "tests/"],
        cwd=str(_ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=False,
    )
    return [p for p in proc.stdout.split() if p.endswith(".py")]


def pr_env(body_file: str | None, title: str, base: str) -> dict | None:
    """`--pr-body` 가 있으면 CI 가 PR 가드에 넘기는 env 를 같은 꼴로 만든다 — 없으면 None.
    The env CI hands the PR guards, built locally from a body file; None without one."""
    if not body_file:
        return None
    body = Path(body_file).read_text(encoding="utf-8")
    head = subprocess.run(  # nosec B603
        ["git", "rev-parse", "HEAD"], cwd=str(_ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=False,
    ).stdout.strip()
    if not head:
        raise SystemExit("❌ HEAD 를 읽지 못했다 — PR 맥락을 만들 수 없다")
    return {PR_BODY_ENV: body, "PR_TITLE": title, "PR_BASE_SHA": base, "PR_HEAD_SHA": head}


def run_integrity(py: str, env: dict | None = None) -> list[str]:
    """whole-repo 상태 가드 — 실패한 것들의 이름. / Names of failed whole-repo guards."""
    print("== repo-integrity (whole-repo 상태) ==")
    return [s for s in _INTEGRITY
            if not _run(s, [py, f"scripts/{s}"], env=env, unmeasured=env is None and s in _NEEDS_PR_CONTEXT)]


def run_diff_scoped(py: str, base: str, env: dict | None = None) -> list[str]:
    """PR-diff 한정 가드 — CI `lint-changed-tests` job 과 같은 목록(정본 = `_DIFF_SCOPED`).
    Diff-scoped guards mirroring the CI lint-changed-tests job."""
    print(f"\n== PR-diff 한정 (base {base[:12]}) ==")
    failures = []
    changed = _changed_test_files(base)
    if not changed:
        print("  --   flake8 F401/F841 (변경된 test 파일 없음)")
    elif not _run(f"flake8 F401/F841 ({len(changed)} 파일)",
                  [py, "-m", "flake8", "--isolated", "--select=F401,F841", *changed], env=env):
        failures.append("flake8-changed-tests")
    failures += [s for s in _DIFF_SCOPED if not _run(s, [py, f"scripts/{s}", base, "HEAD"], env=env)]
    return failures


def commit_text_failures(base: str) -> list[str]:
    """올릴 커밋문에 대화 주소가 있는가 — 커밋문은 게시 전 검사 훅을 거치지 않는다. 못 읽으면 실패다.
    Whether the commits to push link a Claude conversation; the publish hook never sees commit messages."""
    proc = subprocess.run(  # nosec B603
        ["git", "log", "--format=%B", f"{base}..HEAD"], cwd=str(_ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=False,
    )
    found = count_kinds(proc.stdout, only=("session-url",)) if proc.returncode == 0 else None
    print(f"  {'OK  ' if found == {} else 'FAIL'} 커밋문의 대화 주소"
          + ("" if found == {} else " — 커밋문을 못 읽었다" if found is None else " — 그 줄을 빼고 커밋을 고친다"))
    return [] if found == {} else ["커밋문의 대화 주소"]


# CodeQL 이 push 뒤에 note 로 잡던 것과 겹치는 pylint 규칙 — `src/` 밖의 파일은 이것만 본다(점수는 `src/` 만 잰다).
# Pylint rules overlapping the CodeQL notes that used to appear only after a push; the only rules applied outside src/.
_PYLINT_CODEQL_RULES = (
    "unused-import,unused-variable,reimported,pointless-statement,expression-not-assigned,unreachable,"
    "inconsistent-return-statements,function-redefined,comparison-with-itself,unnecessary-lambda,duplicate-except"
)
_HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")


def _added_lines(base: str) -> dict[str, set[int]]:
    """이 PR 이 쓴 Python 줄 — {경로: 줄번호들} / the Python lines this branch wrote, by path."""
    proc = subprocess.run(  # nosec B603
        ["git", "-c", "core.quotepath=off", "diff", "-U0", "--no-color", "--no-ext-diff", "--diff-filter=ACMR",
         "--dst-prefix=b/", base, "HEAD", "--", "*.py"],
        cwd=str(_ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    )
    added: dict[str, set[int]] = {}
    path = ""
    for line in proc.stdout.split("\n"):
        hunk = _HUNK.match(line)
        if line.startswith("+++ b/"):
            path = line.removeprefix("+++ b/").rstrip("\t")
            added[path] = set()
        elif hunk:
            start = int(hunk[1])
            added[path].update(range(start, start + int(hunk[2] or 1)))
    return {name: lines for name, lines in added.items() if lines}


def changed_pylint_failures(py: str, base: str) -> list[str]:
    """바뀐 줄에 pylint 지적이 있는가 — `src/` 는 CI 가 재는 규칙 전부, 나머지는 `_PYLINT_CODEQL_RULES` 만. 못 재면 실패다.
    Pylint findings on the lines this branch wrote: every rule for src/, the CodeQL-like ones elsewhere. Unmeasured fails."""
    label = "pylint (바뀐 줄)"
    try:
        added = _added_lines(base)
        found = []
        src = [name for name in added if name.startswith("src/")]
        rest = [name for name in added if not name.startswith("src/")]
        for files, rules in ((src, []), (rest, ["--disable=all", f"--enable={_PYLINT_CODEQL_RULES}"])):
            if files:
                proc = subprocess.run(  # nosec B603
                    [py, "-m", "pylint", "--output-format=json", *rules, *files], cwd=str(_ROOT), capture_output=True,
                    text=True, encoding="utf-8", errors="replace", check=False, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                )
                found += [m for m in json.loads(proc.stdout) if m["line"] in added.get(m["path"].replace("\\", "/"), ())]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        print(f"  FAIL {label} — 못 쟀다({type(exc).__name__}) · `pip install -r requirements-dev.txt` 뒤 다시 돌린다")
        return [label]
    if not added:
        print(f"  --   {label} (변경된 Python 파일 없음)")
        return []
    print(f"  {'FAIL' if found else 'OK  '} {label} ({len(added)} 파일)")
    for m in found[:12]:
        print(f"       {m['path']}:{m['line']} {m['symbol']} — {m['message'].splitlines()[0]}")
    return [label] if found else []


_PYLINT_BADGE = re.compile(r"badge/pylint-(\d+\.\d+)%2F10")
# 배지는 소수 2자리 반올림 표기 — 실점수가 그만큼 낮을 수 있다(ci.yml 과 동일 폭).
_BADGE_ROUNDING = 0.005


def pylint_floor(root: Path) -> str:
    """README pylint 배지에서 `--fail-under` 를 파생한다 (CI 와 같은 규칙).

    🔴 리터럴 9.90 을 쓰던 시절 이 로컬 게이트는 **CI 와 다른 것을 재고 있었다** — CI 는
    배지에서 파생하는데 여기만 9.90 이면, 배지를 부풀려도 로컬은 초록이다(Grok `019ff301`).
    Keep the local floor derived the same way as CI, or the two gates measure different things.
    """
    m = _PYLINT_BADGE.search((root / "README.md").read_text(encoding="utf-8"))
    if not m:  # fail-closed — 못 읽으면 옛 보수 floor 로 떨어지지 않는다.
        raise SystemExit("❌ README pylint 배지를 읽지 못했다 — 배지 형식 drift 의심")
    return f"{float(m.group(1)) - _BADGE_ROUNDING:.3f}"


def run_slow(py: str) -> list[str]:
    """`--full` 전용 — pylint · bandit · 단위 테스트. / Opt-in slow axes."""
    print("\n== --full (느린 축) ==")
    floor = pylint_floor(Path(__file__).resolve().parents[1])
    checks = (
        (f"pylint --fail-under={floor} src/ (README 배지 파생)",
         [py, "-m", "pylint", f"--fail-under={floor}", "src/"]),
        ("bandit -r src/ -q", [py, "-m", "bandit", "-r", "src/", "-q"]),
        ("pytest tests/unit", [py, "-m", "pytest", "tests/unit", "-q", "--no-header"]),
    )
    return [label for label, argv in checks if not _run(label, argv)]


def _ci_python_versions() -> set[str]:
    """CI 워크플로가 핀한 파이썬 버전 집합 (실측 파싱 — 손유지 상수는 drift 한다).
    The Python versions the CI workflow pins, parsed from the file (constants drift)."""
    try:
        return set(_PY_VERSION_RE.findall(_CI_WORKFLOW.read_text(encoding="utf-8")))
    except OSError:
        return set()


def interpreter_drift_line(local: str, ci: set[str]) -> str:
    """로컬↔CI 인터프리터 이원 한 줄 (backlog R30) — 항상 인쇄될 정보 축.

    🔴 로컬 전건 통과 ≠ CI 통과: 6-step ② 의 "push 전 전체 통과 실측" 이 로컬 3.14 에서의
    통과라면 CI 3.12 의 버전 의존 회귀(문법·표준 라이브러리 deprecation)를 원리적으로 못
    잡는다. 이 이원을 매 실행 인쇄하는 것이 이 축의 전부다 — 파싱 실패도 조용히 생략하지
    않는다(빈 집합 = ⚠️ 로 보고, fail-closed).
    Local green is not CI green when the interpreters differ; parse failure is reported
    loudly instead of silently omitted.
    """
    if not ci:
        return f"⚠️ CI python-version 파싱 실패 ({_CI_WORKFLOW.name}) — 로컬 {local} 과 대조 불가"
    joined = "/".join(sorted(ci))
    if local not in ci:
        return (f"⚠️ 로컬 인터프리터 {local} ↔ CI {joined} — 여기 전건 통과가 "
                "CI 통과를 보장하지 않는다 (backlog R30)")
    return f"· 로컬 인터프리터 {local} = CI {joined} (이원 없음)"


def print_blind_spots(full: bool) -> None:
    """🔴 항상 인쇄 — "여기 초록 = CI 초록" 으로 읽히면 새 observer-lie 다.
    Always printed so a green run is never mistaken for a green CI."""
    print("\n🔴 이 스크립트가 **보지 못하는** 축 (여기 초록 != CI 초록):")
    for item in _NOT_COVERED:
        print(f"  · {item}")
    if not full:
        print("  · `src/` 전체의 pylint 점수 · bandit · pytest — `--full` 을 붙여야 실행된다")
    # 여기 초록이 덮는 CI 잡은 이것뿐이다 / the only CI jobs a green run here covers
    print(f"  · 여기서 도는 ci.yml 잡: {' · '.join(sorted(_COVERED_JOBS))}")
    # 🔴 인터프리터 이원은 --full 여부와 무관하게 항상 보인다 (backlog R30).
    # The interpreter drift line is always visible, regardless of --full.
    local = f"{sys.version_info.major}.{sys.version_info.minor}"
    print(f"  {interpreter_drift_line(local, _ci_python_versions())}")


def main() -> int:
    _make_stdout_safe()
    parser = argparse.ArgumentParser(description="CI 가 강제하는 가드를 로컬에서 실행")
    parser.add_argument("--full", action="store_true",
                        help="pylint + bandit + pytest tests/unit 도 실행 (느림)")
    parser.add_argument("--base", default=None, help="diff 기준 sha (기본: origin/main merge-base)")
    parser.add_argument("--pr-body", default=None,
                        help="올릴 PR 본문 파일 — 주면 본문 · base/head 를 읽는 가드가 CI 처럼 잰다")
    parser.add_argument("--pr-title", default="", help="올릴 PR 제목(--pr-body 와 함께)")
    args = parser.parse_args()

    py = sys.executable
    base = _base_sha(args.base)
    env = pr_env(args.pr_body, args.pr_title, base)

    failures = run_integrity(py, env) + run_diff_scoped(py, base, env) + commit_text_failures(base)
    failures += changed_pylint_failures(py, base)
    if args.full:
        failures += run_slow(py)

    print_blind_spots(args.full)
    if failures:
        print(f"\n🔴 실패 {len(failures)}건: {', '.join(failures)}")
        return 1
    skipped = "" if env else f" · PR 맥락 가드 {len(_NEEDS_PR_CONTEXT)}개는 안 쟀다(--pr-body)"
    print(f"\n✅ 덮는 범위 전건 통과 (위 미포함 축은 CI 에서 확인{skipped})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
