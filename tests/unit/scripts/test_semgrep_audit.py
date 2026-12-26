"""semgrep 자기 venv 감사 — 그 파일을 바꾼 PR 만 막고, 나머지는 경고 · 주간 감사가 이슈로 알린다 (회고 원장 L09 P2-54 · 사용자 11-16 결정).

## 사고

semgrep 의 정확 전이 핀에 상류 권고가 뜨면 우리 쪽에서 고칠 길이 없는데, required 감사가 늘 막아
창 안에서 권고 3건이 무관한 PR 6건 · main 1회를 빨갛게 했고 예외 PR 이 3번 났다(P2-54).

## 이 파일이 잠그는 것

1. 막는 조건 — PR 이 `requirements-semgrep.txt` 를 바꿨거나 바꿨는지 못 쟀을 때 · 주간 실행(`--always-block`).
2. 막지 않을 때는 감사가 실패해도 exit 0 · `::warning::` · job summary.
3. 주간 실행의 알림은 **정확히 같은 제목**의 열린 이슈에 댓글, 없으면 새 이슈 — 비슷한 제목은 다른 이슈다.
4. 배선 — CI 감사 스텝이 PR base/head 를 넘기고 전체 이력을 받는다 · 앱 감사가 실패해도 돈다 ·
   주간 워크플로는 늘 초록으로 끝낸다.
5. 예외 목록(`--ignore-vuln`)은 스크립트 한 곳에만 있다.
"""
from __future__ import annotations

import json
import re
import shlex
import subprocess  # nosec B404 — 격리된 임시 리포와 가짜 gh 만
from pathlib import Path

import pytest
import yaml

import scripts.semgrep_audit as mod
from tests.unit.scripts._wiring_shape import invokes

_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = "scripts/semgrep_audit.py"
_WEEKLY = _ROOT / ".github" / "workflows" / "semgrep-audit-weekly.yml"


# ── 1. 막는 조건 ────────────────────────────────────────────────────────


@pytest.mark.parametrize(("in_pr", "changed", "always", "want"), [
    (True, True, False, True),      # 그 파일을 바꾼 PR — 권고를 들여오는 자리
    (True, False, False, False),    # 무관한 PR — 경고만
    (True, None, False, True),      # 바꿨는지 못 쟀다 — 못 재면 막는다
    (False, None, False, False),    # main push — 경고만
    (False, None, True, True),      # 주간 실행
    (True, False, True, True),
])
def test_must_block_matrix(in_pr, changed, always, want):
    assert mod.must_block(in_pr=in_pr, changed=changed, always=always) is want


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                          encoding="utf-8", check=True).stdout.strip()


@pytest.fixture()
def history(tmp_path: Path) -> dict[str, object]:
    """커밋 셋 — A(처음) · B(다른 파일만) · C(semgrep 요구 파일)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "t")
    (repo / mod.REQS).write_text("semgrep==1.0.0\n", encoding="utf-8")
    (repo / "other.txt").write_text("a\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "A")
    a = _git(repo, "rev-parse", "HEAD")
    (repo / "other.txt").write_text("b\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "B")
    b = _git(repo, "rev-parse", "HEAD")
    (repo / mod.REQS).write_text("semgrep==1.0.1\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "C")
    c = _git(repo, "rev-parse", "HEAD")
    return {"repo": repo, "a": a, "b": b, "c": c}


def test_reqs_changed_sees_both_sides(history):
    """계기 뒤집기 — 다른 파일만 바뀐 범위는 False, 그 파일이 바뀐 범위는 True."""
    repo = history["repo"]
    assert mod.reqs_changed(history["a"], history["b"], cwd=repo) is False
    assert mod.reqs_changed(history["b"], history["c"], cwd=repo) is True
    assert mod.reqs_changed(history["a"], history["c"], cwd=repo) is True


def test_a_base_that_moved_ahead_is_not_this_prs_change(history):
    """🔴 base 가 앞서 나가며 semgrep 파일을 바꿨어도(다른 PR), 그 파일을 안 건드린 이 PR 은 «안 바뀜» 이다.

    두 점(`base head`)으로 비교하면 이 경우가 «바뀜» 으로 나와 무관한 PR 을 막는다 — 세 점은 병합 기점에서 잰다.
    """
    repo = history["repo"]
    _git(repo, "checkout", "-q", "-b", "pr", history["a"])
    (repo / "pr.txt").write_text("pr\n", encoding="utf-8")
    _git(repo, "add", "pr.txt")
    _git(repo, "commit", "-q", "-m", "PR")
    pr_head = _git(repo, "rev-parse", "HEAD")
    assert mod.reqs_changed(history["c"], pr_head, cwd=repo) is False
    assert mod.reqs_changed(history["a"], history["c"], cwd=repo) is True     # 대조군 — 바꾼 범위는 그대로 True


def test_reqs_changed_is_unknown_when_git_cannot_find_the_range(history):
    """🔴 얕은 체크아웃처럼 base 가 없으면 «안 바뀜» 이 아니라 «모름» — 호출부가 막는다."""
    assert mod.reqs_changed("0" * 40, history["c"], cwd=history["repo"]) is None


# ── 2. main — 막을 때와 경고만 남길 때 ───────────────────────────────────


@pytest.fixture()
def audit(monkeypatch, tmp_path):
    """감사 · git 대조를 가짜로 — (감사 결과, 바뀜 여부)를 시험마다 정한다."""
    state = {"rc": 1, "changed": False, "summary": tmp_path / "summary.md"}
    monkeypatch.setattr(mod, "run_audit", lambda: (state["rc"], "Name Version ID\nmcp 1.29.0 CVE-2099-0001"))
    monkeypatch.setattr(mod, "reqs_changed", lambda base, head, cwd=None: state["changed"])
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(state["summary"]))
    for key in ("PR_BASE_SHA", "PR_HEAD_SHA"):
        monkeypatch.delenv(key, raising=False)
    return state


def _in_pr(monkeypatch):
    monkeypatch.setenv("PR_BASE_SHA", "a" * 40)
    monkeypatch.setenv("PR_HEAD_SHA", "b" * 40)


def test_a_pr_that_changes_the_semgrep_pin_is_blocked(audit, monkeypatch):
    _in_pr(monkeypatch)
    audit["changed"] = True
    assert mod.main([]) == 1


def test_an_unrelated_pr_only_warns(audit, monkeypatch, capsys):
    """🔴 무관한 PR — 감사가 실패해도 0. 대신 경고 줄과 job summary 에 남는다."""
    _in_pr(monkeypatch)
    audit["changed"] = False
    assert mod.main([]) == 0
    assert "::warning" in capsys.readouterr().out
    assert "semgrep" in audit["summary"].read_text(encoding="utf-8")


def test_a_pr_whose_change_cannot_be_measured_is_blocked(audit, monkeypatch):
    _in_pr(monkeypatch)
    audit["changed"] = None
    assert mod.main([]) == 1


def test_a_half_pr_context_is_treated_as_unmeasured(audit, monkeypatch):
    """SHA 하나만 오면 PR 인데 범위를 못 잰다 — push 로 읽어 경고만 내면 안 된다."""
    monkeypatch.setenv("PR_HEAD_SHA", "b" * 40)
    audit["changed"] = False      # 호출되면 안 된다 — 범위가 없으니 «모름» 이어야 한다
    assert mod.main([]) == 1


def test_main_push_only_warns(audit, capsys):
    assert mod.main([]) == 0
    assert "::warning" in capsys.readouterr().out


def test_the_weekly_run_blocks(audit):
    assert mod.main(["--always-block"]) == 1


def test_the_report_file_carries_the_audit_output(audit, tmp_path):
    """주간 실행의 알림 본문 — 감사 출력이 그대로 파일에 남는다."""
    report = tmp_path / "audit.txt"
    assert mod.main(["--always-block", "--report", str(report)]) == 1
    assert "CVE-2099-0001" in report.read_text(encoding="utf-8")


@pytest.mark.parametrize("out,want", [
    ("No known vulnerabilities found, 2 ignored", 2),
    ("Found 1 known vulnerability, ignored 2 in 1 package\nName Version", 2),
    ("Found 3 known vulnerabilities, ignored 1 in 2 packages", 1),
    ("No known vulnerabilities found", 0),
    ("Found 1 known vulnerability in 1 package", 0),
    ("ERROR: could not resolve", None),
    ("", None),
])
def test_ignored_count_reads_the_pip_audit_summary(out, want):
    """pip-audit 요약 줄의 두 꼴에서 무시한 건수를 읽는다 — 요약이 없으면 «모름» 이다."""
    assert mod.ignored_count(out) == want


@pytest.mark.parametrize("ignored,warned", [(1, True), (2, False)])
def test_an_exception_nothing_needs_is_reported(audit, monkeypatch, capsys, ignored, warned):
    """쓰이지 않는 예외 — 조건이 풀린 뒤에도 남으면 같은 권고가 다시 걸려도 조용히 덮는다. 알리되 막지 않는다.
    An exception that no longer matches anything would silently hide the advisory later; report it, do not block."""
    monkeypatch.setattr(mod, "IGNORED_VULNS", ("CVE-2099-0001", "CVE-2099-0002"))
    monkeypatch.setattr(mod, "run_audit", lambda: (0, f"No known vulnerabilities found, {ignored} ignored"))
    assert mod.main(["--always-block"]) == 0
    assert ("쓰이지 않는 예외 1건" in capsys.readouterr().out) is warned


def test_an_audit_without_a_summary_does_not_guess(audit, monkeypatch, capsys):
    monkeypatch.setattr(mod, "run_audit", lambda: (2, "pip-audit 를 돌리지 못했다"))
    assert mod.main(["--always-block"]) == 1
    assert "쓰이지 않는 예외" not in capsys.readouterr().out


def test_a_clean_audit_passes_everywhere(audit, monkeypatch):
    audit["rc"] = 0
    assert mod.main(["--always-block"]) == 0
    _in_pr(monkeypatch)
    audit["changed"] = True
    assert mod.main([]) == 0


# ── 3. 주간 알림 — 정확히 같은 제목의 열린 이슈 ─────────────────────────


@pytest.fixture()
def gh(monkeypatch):
    """가짜 gh — 호출을 적고, `issue list` 에는 시험이 정한 목록을 돌려준다."""
    state: dict[str, object] = {"issues": [], "calls": [], "list_rc": 0}

    def _fake(args: list[str]) -> subprocess.CompletedProcess:
        state["calls"].append(args)
        if args[:2] == ["issue", "list"]:
            return subprocess.CompletedProcess(args, state["list_rc"], json.dumps(state["issues"]), "")
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(mod, "_gh", _fake)
    return state


def _verbs(state) -> list[list[str]]:
    return [call[:2] for call in state["calls"]]


def test_notify_comments_on_the_open_issue_with_the_same_title(gh, tmp_path):
    gh["issues"] = [{"number": 7, "title": "다른 이슈"}, {"number": 42, "title": mod.ISSUE_TITLE}]
    report = tmp_path / "report.txt"
    report.write_text("mcp 1.29.0 CVE-2099-0001\n", encoding="utf-8")
    assert mod.notify(report) == 0
    assert ["issue", "comment"] in _verbs(gh) and ["issue", "create"] not in _verbs(gh)
    comment = next(call for call in gh["calls"] if call[:2] == ["issue", "comment"])
    assert comment[2] == "42", comment


def test_a_similar_title_is_another_issue(gh, tmp_path):
    """🔴 부분문자열은 같은 이슈가 아니다 — 제목이 정확히 같을 때만 댓글을 단다."""
    gh["issues"] = [{"number": 9, "title": mod.ISSUE_TITLE + " (닫을 것)"},
                    {"number": 10, "title": "옛 " + mod.ISSUE_TITLE}]
    report = tmp_path / "report.txt"
    report.write_text("x\n", encoding="utf-8")
    assert mod.notify(report) == 0
    assert ["issue", "create"] in _verbs(gh) and ["issue", "comment"] not in _verbs(gh)


def test_notify_does_not_post_a_body_with_a_secret_or_personal_shape(gh, tmp_path):
    """🔴 감사 이슈도 공개 쓰기다 — 게시 전 검사 훅은 CI 에서도 이 스크립트 안의 gh 도 보지 않는다. 꼴이 있으면 올리지 않고
    red(종류 · 개수만)로 끝난다(원장 #1940 M03 P2-16). / The audit issue body is scanned before posting."""
    gh["issues"] = [{"number": 42, "title": mod.ISSUE_TITLE}]
    report = tmp_path / "report.txt"
    report.write_text("audit owner " + "someone.private" + "@" + "mailhost.io\n", encoding="utf-8")
    assert mod.notify(report) == 1
    assert ["issue", "comment"] not in _verbs(gh) and ["issue", "create"] not in _verbs(gh)


def test_notify_fails_when_it_cannot_list_issues(gh, tmp_path):
    """🔴 열린 이슈를 못 읽으면 새로 만들지도 않고 red — 중복 이슈를 쌓거나 조용히 넘어가지 않는다."""
    gh["list_rc"] = 1
    assert mod.notify(tmp_path / "report.txt") == 1
    assert _verbs(gh) == [["issue", "list"]]


def test_notify_says_so_when_the_audit_left_no_report(gh, tmp_path, monkeypatch):
    """감사 스텝이 보고서를 못 남겼으면(중단) 그 사실이 본문에 실린다."""
    bodies: list[str] = []
    real = mod._gh

    def _keep(args):
        for i, tok in enumerate(args[:-1]):
            if tok == "--body-file":
                bodies.append(Path(args[i + 1]).read_text(encoding="utf-8"))
        return real(args)
    monkeypatch.setattr(mod, "_gh", _keep)
    assert mod.notify(tmp_path / "absent.txt") == 0
    assert bodies and "감사 출력이 없다" in bodies[0]


# ── 4 · 5. 배선 · 예외 목록 한 곳 ───────────────────────────────────────


def _workflow(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _steps(doc: dict) -> list[dict]:
    return [step for job in doc["jobs"].values() for step in job.get("steps", [])]


def _script_args(run: str) -> list[list[str]]:
    """`run` 안에서 이 스크립트를 실행하는 줄마다 그 뒤 인자 목록."""
    out = []
    for line in run.splitlines():
        if invokes(line, _SCRIPT):
            tokens = shlex.split(line)
            at = next(i for i, tok in enumerate(tokens) if tok.replace("\\", "/").endswith(_SCRIPT))
            out.append(tokens[at + 1:])
    return out


def _ignore_flags(run: str) -> list[str]:
    """명령 줄의 `--ignore-vuln` 토큰 — 주석 줄은 보지 않는다."""
    found = []
    for line in run.splitlines():
        if line.lstrip().startswith("#"):
            continue
        try:
            tokens = shlex.split(line)
        except ValueError:
            tokens = line.split()
        found += [tok for tok in tokens if tok == "--ignore-vuln" or tok.startswith("--ignore-vuln=")]
    return found


def test_the_ignore_flag_detector_sees_both_spellings():
    """두 심음 — 두 철자는 잡고, 주석 · 다른 플래그는 무시한다."""
    run = ("python -m pip_audit -r x.txt --ignore-vuln CVE-1 --ignore-vuln=CVE-2\n"
           "# --ignore-vuln CVE-3 은 주석\npython -m pip_audit --desc on\n")
    assert _ignore_flags(run) == ["--ignore-vuln", "--ignore-vuln=CVE-2"]


def test_ci_audit_step_passes_the_pr_range_and_fetches_history():
    """🔴 범위를 못 넘기거나 base 커밋이 없으면 «모름» = 늘 막는다 — 결정한 것과 반대가 된다."""
    job = _workflow(_ROOT / ".github" / "workflows" / "ci.yml")["jobs"]["dependency-audit"]
    steps = [s for s in job["steps"] if _script_args(s.get("run", ""))]
    assert len(steps) == 1, "dependency-audit 잡에 semgrep 감사 스텝이 하나여야 한다"
    step = steps[0]
    assert _script_args(step["run"]) == [[]], "PR 감사는 인자 없이 — `--always-block` 은 주간 실행만"
    passed = step.get("env", {})
    assert "pull_request.base.sha" in str(passed.get("PR_BASE_SHA")), passed
    assert "pull_request.head.sha" in str(passed.get("PR_HEAD_SHA")), passed
    checkout = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout"))
    assert checkout.get("with", {}).get("fetch-depth") == 0, "base 커밋이 없으면 «모름» 이 되어 늘 막는다"


# 앱 감사가 실패해도 semgrep 감사는 돈다 — 기본 조건(`success()`)이면 앞 스텝 실패에 같이 건너뛰어 그 결과가 가려진다.
# 판정은 닫힌 허용 꼴이다: 잡 · 세 스텝(설치 · 앱 감사 · semgrep 감사)이 아래 꼴과 다르면 이 시험이 뜻을 못 잰다고 보고
# red 다 — 셸 조작 · 조건 · continue-on-error 같은 «감사를 못 막게 하는» 꼴은 하나씩 나열하지 않는다(바꾸려면 시험도).
# A closed allow-list: anything other than these shapes is unmeasured here and fails.
_PAST_THE_APP_AUDIT = re.compile(r"!cancelled\(\) && steps\.([A-Za-z_][A-Za-z0-9_-]*)\.outcome == 'success'")
_INSTALL_RUN = re.compile(r"pip install --only-binary=:all: pip-audit==\d+(?:\.\d+)*")
_APP_RUN = re.compile(r"python -m pip_audit(?: -r [A-Za-z0-9_.-]+\.txt)+ --desc on")
_SEMGREP_RUN = re.compile(r"python scripts/semgrep_audit\.py")


def _condition(step: dict) -> str | None:
    """스텝 `if:` 를 `${{ }}` · 공백 차이 없이 — 없으면 None(기본 `success()`)."""
    raw = step.get("if")
    if raw is None:
        return None
    text = str(raw).strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2]
    return " ".join(text.split())


def _command_lines(run: str) -> list[list[str]]:
    return [shlex.split(line) for line in run.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def _runs_pip_audit(run: str) -> bool:
    """어느 줄이든 `-m pip_audit` 를 부르면 앱 감사 후보 — 그 꼴이 맞는지는 판정이 따로 본다."""
    return any(tokens[i:i + 2] == ["-m", "pip_audit"] for tokens in _command_lines(run) for i in range(len(tokens)))


def _plain(step: dict, run: re.Pattern, keys: set[str]) -> bool:
    """스텝이 허용한 키만 갖고, 실행이 셸 조작 없는 그 명령 한 줄인가."""
    return set(step) <= keys and bool(run.fullmatch(str(step.get("run", "")).strip()))


def _why_the_app_audit_hides_semgrep(job: dict) -> str | None:
    """잡 키 · 세 스텝(설치 · 앱 감사 · semgrep 감사)이 허용 꼴이 아니거나 semgrep 감사가 앱 감사 실패에 같이 건너뛰면
    그 사유 — 아니면 None. 다른 스텝 · 워크플로 수준 키 · env 값은 보지 않는다(그쪽의 방해는 이 꼴 검사로 못 닫는다).
    """
    if not set(job) <= {"name", "runs-on", "timeout-minutes", "steps"}:
        return f"잡 키 {sorted(job)} — 조건 · continue-on-error · needs 등은 감사 실패를 초록으로 만들 수 있다"
    steps = job.get("steps", [])
    semgrep = [i for i, step in enumerate(steps) if _script_args(step.get("run", ""))]
    app = [i for i, step in enumerate(steps) if _runs_pip_audit(step.get("run", "")) and i not in semgrep]
    if len(semgrep) != 1 or len(app) != 1:
        return f"semgrep 감사 {len(semgrep)} · 앱 감사 {len(app)} 스텝 — 하나씩이어야 잰다"
    at_semgrep, at_app = semgrep[0], app[0]
    if at_semgrep < at_app:
        return "semgrep 감사가 앱 감사보다 앞이다 — 이 시험이 아는 꼴이 아니다"
    if not _plain(steps[at_app], _APP_RUN, {"name", "id", "run"}):
        return f"앱 감사 스텝 {steps[at_app]!r} — 조건 없는 `python -m pip_audit -r … --desc on` 한 줄이 아니다"
    if not _plain(steps[at_semgrep], _SEMGREP_RUN, {"name", "if", "env", "run"}):
        return f"semgrep 감사 스텝 {steps[at_semgrep]!r} — `python scripts/semgrep_audit.py` 한 줄이 아니다"
    match = _PAST_THE_APP_AUDIT.fullmatch(_condition(steps[at_semgrep]) or "")
    if not match:
        return (f"semgrep 감사 조건 {steps[at_semgrep].get('if')!r} — 앱 감사가 실패하면 같이 건너뛰거나"
                " 이 시험이 뜻을 못 잰다")
    named = [i for i, step in enumerate(steps) if step.get("id") == match.group(1)]
    if len(named) != 1 or named[0] >= at_app:
        return f"조건이 가리키는 스텝 `{match.group(1)}` 이 앱 감사보다 앞의 단 하나가 아니다"
    if not _plain(steps[named[0]], _INSTALL_RUN, {"name", "id", "run"}):
        return f"조건이 가리키는 스텝 `{match.group(1)}` 이 조건 없는 pip-audit 설치 한 줄이 아니다"
    return None


_INSTALL = {"name": "Install pip-audit", "id": "install_pip_audit",
            "run": "pip install --only-binary=:all: pip-audit==2.10.1"}
_APP = {"name": "Audit app", "run": "python -m pip_audit -r requirements.txt -r requirements-dev.txt --desc on"}
_SEMGREP = {"name": "Audit semgrep", "run": "python scripts/semgrep_audit.py"}
_PASSES = "${{ !cancelled() && steps.install_pip_audit.outcome == 'success' }}"


def _job(install=_INSTALL, app=_APP, semgrep_if=_PASSES, **job_keys) -> dict:
    semgrep = {**_SEMGREP, "if": semgrep_if} if semgrep_if is not None else dict(_SEMGREP)
    return {"name": "audit", "runs-on": "ubuntu-latest", **job_keys,
            "steps": [{"uses": "actions/checkout@v7"}, install, app, semgrep]}


@pytest.mark.parametrize("job, hidden", [
    (_job(semgrep_if=None), True),  # 고치기 전 꼴 — 기본 success() 라 앱 감사가 실패하면 건너뛴다
    (_job(semgrep_if="${{ success() }}"), True),
    (_job(semgrep_if="${{ always() }}"), True),  # 뜻은 비슷해도 이 시험이 아는 꼴이 아니다 — 못 재면 red
    (_job(), False),
    (_job(semgrep_if="!cancelled()  &&  steps.install_pip_audit.outcome == 'success'"), False),  # `${{ }}` · 공백 차이
    (_job(app={**_APP, "id": "app"}, semgrep_if="${{ !cancelled() && steps.app.outcome == 'success' }}"), True),
    (_job(install={**_INSTALL, "run": "pip install pyyaml"}), True),  # 가리킨 스텝이 pip-audit 설치가 아니다
    (_job(app={**_APP, "continue-on-error": True}), True),
    (_job(app={**_APP, "if": "${{ !cancelled() }}"}), True),
])
def test_the_hiding_judge_sees_each_shape(job, hidden):
    """두 심음 — 고치기 전 꼴(조건 없음)은 잡고, 고친 꼴만 통과시킨다."""
    assert (_why_the_app_audit_hides_semgrep(job) is not None) is hidden, _why_the_app_audit_hides_semgrep(job)


# witness-corpus: 축소 패스 wf_fdb26a88-58c 가 첫 판정식을 초록으로 통과시킨 «감사가 잡을 못 막는» ci.yml 변형 — 판정식에서 뽑지 않았다
_NON_BLOCKING_SHAPES = [
    ("app", "run", "python -m pip_audit -r requirements.txt -r requirements-dev.txt --desc on || true"),
    ("app", "run", "echo python -m pip_audit -r requirements.txt -r requirements-dev.txt --desc on"),
    ("app", "run", "python -m pip_audit -r requirements.txt -r requirements-dev.txt --desc on; exit 0"),
    ("app", "run", "set +e\npython -m pip_audit -r requirements.txt -r requirements-dev.txt --desc on\nexit 0\n"),
    ("app", "shell", "bash {0}"),
    ("job", "continue-on-error", "true"),
    ("job", "if", "${{ false }}"),
    ("semgrep", "run", "set +e\npython scripts/semgrep_audit.py\nexit 0\n"),
]


@pytest.mark.parametrize("where, key, value", _NON_BLOCKING_SHAPES)
def test_shapes_that_stop_an_audit_from_failing_the_job_are_caught(where, key, value):
    """첫 판정식은 키 둘(`if` · continue-on-error)만 봐서 이 꼴들이 초록이었다 — 닫힌 허용 꼴은 모두 red 로 본다."""
    if where == "job":
        job = _job(**{key: value})
    elif where == "app":
        job = _job(app={**_APP, key: value})
    else:
        job = _job()
        job["steps"][-1] = {**job["steps"][-1], key: value}
    assert _why_the_app_audit_hides_semgrep(job) is not None


def test_the_semgrep_audit_runs_even_when_the_app_audit_fails():
    """🔴 앱 감사의 해석 실패(묶음 충돌 등)가 semgrep 감사를 가리면 그 PR 의 semgrep 권고가 안 보인다 (원장 #1963 P2-73)."""
    job = _workflow(_ROOT / ".github" / "workflows" / "ci.yml")["jobs"]["dependency-audit"]
    assert _why_the_app_audit_hides_semgrep(job) is None, _why_the_app_audit_hides_semgrep(job)


def test_the_weekly_workflow_audits_and_notifies_without_turning_red():
    doc = _workflow(_WEEKLY)
    on = doc.get(True, doc.get("on"))
    assert on.get("schedule") and on["schedule"][0].get("cron"), "예약이 없다"
    assert "workflow_dispatch" in on
    steps = _steps(doc)
    audit_steps = [s for s in steps
                   if any(args[:1] == ["--always-block"] for args in _script_args(s.get("run", "")))]
    assert len(audit_steps) == 1, "주간 감사 스텝은 `--always-block` 으로 한 번"
    audit_step = audit_steps[0]
    report_args = _script_args(audit_step["run"])[0]
    assert report_args[1:2] == ["--report"] and len(report_args) == 3, report_args
    assert doc["jobs"]["audit"]["outputs"]["semgrep_rc"] == "${{ steps.%s.outputs.rc }}" % audit_step["id"]
    job = doc["jobs"]["notify"]
    # 🔴 앞 잡이 실패해도 알린다 — 상태 함수가 없으면 needs 의 실패에 이 잡이 건너뛰어진다
    assert job["if"] == "${{ !cancelled() }}" and "audit" in job["needs"]
    notify = [s for s in job["steps"] if any(args[:1] == ["--notify"] for args in _script_args(s.get("run", "")))]
    assert len(notify) == 1, "알림 스텝이 하나여야 한다"
    want = "${{ !cancelled() && (needs.audit.result != 'success' || needs.audit.outputs.semgrep_rc != '0') }}"
    assert notify[0].get("if") == want, notify[0].get("if")
    assert "GH_TOKEN" in notify[0].get("env", {}), "gh 가 쓸 토큰이 없다"


def _venv(tmp_path, source):
    package = tmp_path / "lib" / "python3.12" / "site-packages" / "semgrep"
    package.mkdir(parents=True)
    if source is not None:
        (package / "a.py").write_text(source, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(("source", "code"), [
    ("from mcp.server.fastmcp import FastMCP\nimport mcp.types\n", 0),
    ("import mcp.client.auth\n", 1), ("from mcp.client.stdio import stdio_client\n", 1),
    ("from mcp import ClientSession\n", 1), ("from mcp import client\n", 1),
    ("def f():\n    from mcp import ClientSession, types\n", 1), (None, 1),
    ("from mcp import *\n", 1), ("from mcp import Client\n", 1),
    ("from mcp.client import *\n", 1), ("from mcp.client.stdio import *\n", 1), ("from mcp.server import *\n", 0),
    ("import mcp\nmcp.ClientSession\n", 1), ("import mcp as m\nm.stdio_client()\n", 1),
    ("import mcp.types\nmcp.client.stdio\n", 1), ("import importlib\nimportlib.import_module('mcp.client.stdio')\n", 1),
    ("import mcp\nmcp.types\nother.ClientSession\n'the mcp.client docs'\n", 0),
], ids=["서버만", "클라이언트 인증", "클라이언트 전송", "최상위 이름", "하위 모듈", "함수 안", "소스 없음", "별표", "Client",
        "하위 모듈 별표", "더 깊은 별표", "서버 별표",
        "속성", "별칭 속성", "하위 모듈 속성", "글자로 부르기", "무관한 속성"])
def test_the_client_premise_is_measured_on_the_installed_semgrep(tmp_path, source, code):
    """🔴 «semgrep 은 MCP 클라이언트를 안 쓴다» 는 예외 넷의 근거인데, 핀을 올려도 아무도 다시 재지 않았다."""
    assert mod.main(["--premises", str(_venv(tmp_path, source))]) == code


@pytest.mark.parametrize(("name", "code"), [("StdioServerParameters", 1), ("ServerSession", 0)])
def test_client_names_are_read_from_the_installed_mcp(tmp_path, name, code):
    """🔴 클라이언트처럼 보이지 않는 이름도 있다 — 깔린 `mcp` 가 `client` 에서 다시 내보내는 이름을 그대로 읽는다."""
    venv = _venv(tmp_path, f"from mcp import {name} as x\n")
    package = tmp_path / "lib" / "python3.12" / "site-packages" / "mcp"
    package.mkdir()
    (package / "__init__.py").write_text("from .client.stdio import StdioServerParameters, stdio_client\n"
                                         "from .server.session import ServerSession\n", encoding="utf-8")
    assert mod.main(["--premises", str(venv)]) == code


def test_every_installed_copy_is_measured(tmp_path):
    """파이썬 판이 둘이면 둘 다 잰다 / both copies are read when two Python versions left one."""
    _venv(tmp_path, "import mcp.types\n")
    second = tmp_path / "lib" / "python3.13" / "site-packages" / "semgrep"
    second.mkdir(parents=True)
    (second / "b.py").write_text("from mcp import ClientSession\n", encoding="utf-8")
    assert mod.main(["--premises", str(tmp_path)]) == 1


def test_ci_measures_the_premise_right_after_installing_semgrep():
    ci = _workflow(_ROOT / ".github" / "workflows" / "ci.yml")
    runs = [s.get("run", "") for s in _steps(ci) if "semgrep-venv/bin/pip" in s.get("run", "")]
    assert len(runs) == 1 and runs[0].index("semgrep-venv/bin/pip") < runs[0].index("semgrep_audit.py --premises")


# witness-corpus: 예외로 둔 권고의 다른 이름(GHSA 별칭) — 목록이 글자로는 알아보지 못하는 같은 권고(pip-audit JSON 실측 11-16)
_ALIASES_OF_THE_EXCEPTIONS = {
    "CVE-2026-59951": "GHSA-84m7-p3x7-pcfv",
    "CVE-2026-114603": "GHSA-xcq7-p3pf-p88h",
    "CVE-2026-126360": "GHSA-mf5v-w3w3-f6cg",
    "CVE-2026-116684": "GHSA-w4fh-qvv9-3v23",
    "CVE-2026-116685": "GHSA-5h93-6whr-6q8j",
    "CVE-2026-116686": "GHSA-rwrf-2pqf-9j8j",
    "CVE-2026-115563": "GHSA-qx49-fqc8-xw99",
    "CVE-2026-132276": "GHSA-53pm-wgxf-c6qf",
}


def test_each_exception_is_listed_once_by_the_reported_id():
    """🔴 같은 권고를 별칭으로 또 적으면, 제거 조건이 와서 CVE 를 지워도 별칭이 그 예외를 살려 둔다.

    pip-audit 의 `--ignore-vuln` 은 별칭으로도 대조한다(11-16 실측 — GHSA 하나만 넘겨도 그 CVE 가 무시됐다).
    그래서 예외는 pip-audit 가 보고하는 ID(지금은 CVE) 하나로만 적는다 — 같은 사실의 사본은 하나만 고쳐진다(P2-89).
    """
    listed = list(mod.IGNORED_VULNS)
    assert len(set(listed)) == len(listed), f"같은 ID 를 두 번 적었다: {listed}"
    doubled = [f"{cve} ↔ {alias}" for cve, alias in _ALIASES_OF_THE_EXCEPTIONS.items()
               if cve in listed and alias in listed]
    aliased = [alias for cve, alias in _ALIASES_OF_THE_EXCEPTIONS.items() if alias in listed and cve not in listed]
    assert doubled == [] and aliased == [], (doubled, aliased)


def test_the_alias_check_sees_both_shapes():
    """두 심음 — 같은 권고를 두 이름으로 적은 목록 · 별칭만 적은 목록은 잡히고, CVE 만 적은 목록은 조용하다."""
    cve, alias = next(iter(_ALIASES_OF_THE_EXCEPTIONS.items()))

    def _flags(listed):
        doubled = [c for c, a in _ALIASES_OF_THE_EXCEPTIONS.items() if c in listed and a in listed]
        aliased = [a for c, a in _ALIASES_OF_THE_EXCEPTIONS.items() if a in listed and c not in listed]
        return doubled, aliased
    assert _flags([cve, alias]) == ([cve], [])
    assert _flags([alias]) == ([], [alias])
    assert _flags([cve]) == ([], [])


def test_the_exception_list_lives_only_in_the_script():
    """🔴 예외 ID 가 여러 곳에 복사되면 하나만 고쳐진다(P2-89) — 워크플로 명령에는 `--ignore-vuln` 이 없다."""
    workflows = sorted((_ROOT / ".github" / "workflows").glob("*.yml"))
    assert workflows, "워크플로를 못 찾았다 — 이 판정이 공허하다"
    leaked = {path.name: flags for path in workflows
              for flags in [[f for step in _steps(_workflow(path)) for f in _ignore_flags(step.get("run", ""))]]
              if flags}
    assert leaked == {}, leaked
    argv = mod.audit_argv()
    assert argv[argv.index("-r") + 1] == mod.REQS
    pairs = [argv[i + 1] for i, tok in enumerate(argv) if tok == "--ignore-vuln"]
    assert pairs == list(mod.IGNORED_VULNS) and pairs, argv
