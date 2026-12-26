"""스모크 훅은 뒤에서 돈다 — 편집을 기다리게 하지 않고, 실패만 에이전트를 깨운다([WBS] #2053 «정할 것» 23).
The smoke hook runs in the background: edits never wait, and only a failure wakes the agent."""
import io
import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_ROOT / ".claude" / "hooks"))

import posttool_pytest_smoke as hook  # noqa: E402


def _entry():
    settings = json.loads((_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    found = [h for group in settings["hooks"]["PostToolUse"] for h in group["hooks"]
             if "posttool_pytest_smoke.py" in h["command"]]
    assert len(found) == 1
    return found[0]


def _main(monkeypatch, path, run):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"file_path": path}})))
    monkeypatch.setattr(hook, "_run", run)
    return hook.main()


def _recorder(calls):
    """부른 명령을 적고 통과로 답하는 `_run` / a `_run` that records the command and passes."""
    def run(cmd, cwd):
        assert cwd
        calls.append(cmd)
        return 0, ""
    return run


def test_a_hook_without_a_same_name_test_still_runs_the_tests_that_mention_it(tmp_path, monkeypatch):
    """🔴 이름이 같은 시험이 없어도 그 훅을 적은 시험이 있으면 돌린다 — 단언 0건 수집으로 떨어지지 않는다."""
    for rel, text in ((".git", ""), (".claude/hooks/some_hook.py", ""), ("tests/unit/hooks/test_other.py", "import some_hook\n")):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    monkeypatch.setattr(hook, "checkout_of", lambda *_args: tmp_path)
    seen = []
    code = _main(monkeypatch, str(tmp_path / ".claude" / "hooks" / "some_hook.py"), _recorder(seen))
    assert code == 0 and "tests/unit/hooks/test_other.py" in seen[0] and "--co" not in seen[0]


def test_the_turn_files_live_in_the_users_own_folder():
    """누구나 쓰는 임시 폴더에 두지 않는다 — 다른 사용자가 먼저 만든 폴더 · 링크를 따라가지 않게."""
    state = runpy.run_path(str(_ROOT / ".claude" / "hooks" / "posttool_pytest_smoke.py"), run_name="probe")["_STATE_DIR"]
    assert state.is_relative_to(Path.home() / ".scamanager")


def test_the_hook_is_wired_to_run_in_the_background():
    """`asyncRewake` — 뒤에서 돌고 종료 코드 2 일 때만 깨운다. 시간 제한은 차례 기다림 + 시험보다 길어야 한다."""
    entry = _entry()
    assert entry.get("asyncRewake") is True
    assert entry["timeout"] > hook._WAIT_SECONDS + hook._RUN_TIMEOUT + 60
    # 앞의 실행이 제한까지 돌아도 다음 편집은 제 차례를 얻는다 / one full run ahead never starves the next edit
    assert hook._WAIT_SECONDS > hook._RUN_TIMEOUT


@pytest.mark.parametrize("name", ["_Turn", "checkout_of"])
def test_a_crash_wakes_the_agent_instead_of_passing_silently(name, monkeypatch, capsys):
    """🔴 뒤에서 도는 훅이 예외로 죽으면(종료 코드 1) 아무에게도 안 보인다 — 못 쟀다고 알린다."""
    def boom(*_args):
        raise ValueError("/secret/path")

    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"file_path": "scripts/check_main_red.py"}})))
    monkeypatch.setattr(hook, name, boom)
    assert hook.run() == 2
    err = capsys.readouterr().err
    assert err.startswith("⚠️") and "ValueError" in err and "/secret/path" not in err


def test_the_script_itself_reports_a_crash(monkeypatch, capsys):
    """배선 — 훅으로 불릴 때(`__main__`)도 예외가 종료 코드 2 로 나간다."""
    def boom(*_args, **_kwargs):
        raise RuntimeError("x")

    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"file_path": "scripts/check_main_red.py"}})))
    monkeypatch.setattr("uuid.uuid4", boom)
    with pytest.raises(SystemExit) as stop:
        runpy.run_path(str(_ROOT / ".claude" / "hooks" / "posttool_pytest_smoke.py"), run_name="__main__")
    assert stop.value.code == 2 and "RuntimeError" in capsys.readouterr().err


def test_an_unreadable_mark_does_not_drop_the_result(monkeypatch, capsys):
    """차례 표시가 깨져 있으면 밀려난 것으로 보지 않는다 — 실패를 버리지 않는다."""
    def run(_cmd, cwd):
        assert cwd
        for mark in hook._STATE_DIR.glob("*.latest"):
            mark.write_bytes(b"\xff\xfe\xff")
        return 1, "1 failed"

    assert _main(monkeypatch, "scripts/check_main_red.py", run) == 2
    assert capsys.readouterr().err.startswith("❌")


def test_a_newer_edit_silences_the_older_run(monkeypatch, capsys):
    """🔴 도는 사이 같은 대상을 또 고쳤으면 앞의 결과는 옛 코드의 것이다 — 실패해도 깨우지 않는다."""
    path = "scripts/check_main_red.py"
    inner = []

    def outer(_cmd, cwd):  # 도는 중에 같은 파일의 다음 편집이 온다 / the next edit arrives during this run
        assert cwd
        hook._Turn(f"{hook.checkout_of(path, _ROOT)}|tests/unit/scripts/test_check_main_red.py", hook.time.time_ns() + 10**9)
        inner.append(1)
        return 1, "1 failed"

    assert _main(monkeypatch, path, outer) == 0 and inner == [1]
    captured = capsys.readouterr()
    assert captured.err == "" and "❌" not in captured.out


def test_an_older_edit_that_scans_longer_does_not_silence_the_newer_one(monkeypatch, capsys):
    """🔴 먼저 온 편집이 시험을 고르느라 늦게 표시를 남겨도, 나중 편집의 실패는 살아 있다 — 끝난 순서가 아니라 온 순서로 가른다."""
    path = "scripts/check_main_red.py"
    key = f"{hook.checkout_of(path, _ROOT)}|tests/unit/scripts/test_check_main_red.py"
    before = hook.time.time_ns() - 10**9  # 시계 눈금(3.12 Windows 는 약 16ms)보다 넉넉히 앞 / well before one clock tick
    late = []

    def run(_cmd, cwd):
        assert cwd
        late.append(hook._Turn(key, before))  # 먼저 온 편집이 이제야 표시한다 / the earlier edit marks only now
        return 1, "1 failed"

    assert _main(monkeypatch, path, run) == 2
    assert capsys.readouterr().err.startswith("❌")
    assert late[0].superseded()


def test_an_edit_to_another_target_does_not_silence_a_failure(monkeypatch, capsys):
    """대조군 — 다른 대상의 편집은 이 실패를 지우지 않는다."""
    def run(_cmd, cwd):
        assert cwd
        hook._Turn("다른 대상", hook.time.time_ns())
        return 1, "1 failed"

    assert _main(monkeypatch, "scripts/check_main_red.py", run) == 2
    assert capsys.readouterr().err.startswith("❌")


def test_only_one_smoke_runs_at_a_time(monkeypatch, capsys):
    """🔴 뒤에서 돌면 편집마다 시험이 겹친다 — 다른 프로세스가 도는 동안은 기다리고, 끝내 못 돌면 ⚠️ 로 알린다."""
    monkeypatch.setattr(hook, "_WAIT_SECONDS", 0.3)
    holder = ("import sys, pathlib; sys.path.insert(0, sys.argv[1]); import posttool_pytest_smoke as h\n"
              "h._STATE_DIR = pathlib.Path(sys.argv[2])\n"
              "with h._Turn('x', 1).slot() as got:\n    print(got, flush=True); sys.stdin.read()\n")
    with subprocess.Popen([sys.executable, "-c", holder, str(_ROOT / ".claude" / "hooks"), str(hook._STATE_DIR)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as other:
        assert other.stdout.readline().strip() == "True"
        ran = []
        blocked = _main(monkeypatch, "scripts/check_main_red.py", _recorder(ran))
        assert blocked == 2 and ran == [] and capsys.readouterr().err.startswith("⚠️")
        other.stdin.close()
        other.wait(timeout=30)
    # 앞의 것이 끝나면(죽어도) 잠금이 풀린다 / the lock goes with the process
    code = _main(monkeypatch, "scripts/check_main_red.py", _recorder(ran))
    assert code == 0 and len(ran) == 1


def test_an_unusable_state_folder_does_not_stop_the_smoke(monkeypatch, tmp_path):
    """차례 표시를 못 쓰면 그냥 돌린다 — 조용히 건너뛰지 않는다."""
    blocked = tmp_path / "file"
    blocked.write_text("", encoding="utf-8")
    monkeypatch.setattr(hook, "_STATE_DIR", blocked)
    ran = []
    code = _main(monkeypatch, "scripts/check_main_red.py", _recorder(ran))
    assert code == 0 and len(ran) == 1


@pytest.mark.parametrize("name", ["block_credential_dump", "posttool_pytest_smoke"])
def test_editing_a_hook_runs_every_test_that_mentions_it(name, monkeypatch):
    """🔴 훅 하나를 여러 시험 파일이 잰다 — 이름이 같은 한 파일만 돌리고 ✅ 를 찍지 않는다."""
    seen = []
    code = _main(monkeypatch, str(_ROOT / ".claude" / "hooks" / f"{name}.py"), _recorder(seen))
    assert code == 0
    targets = {a for a in seen[0] if a.startswith("tests/unit/")}
    expected = {p.relative_to(_ROOT).as_posix() for p in (_ROOT / "tests" / "unit" / "hooks").glob("test_*.py")
                if f"import {name}" in p.read_text(encoding="utf-8")}
    assert len(expected) > 1 and expected <= targets, expected - targets
