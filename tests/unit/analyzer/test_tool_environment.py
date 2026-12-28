"""분석 도구에 넘기는 환경변수 — 아는 이름만 넘긴다 ([WBS] #2053 A-10).
Environment passed to analyzer tools: only known names get through.
"""
from __future__ import annotations

import ast
import os
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

from src.analyzer.io.tools import python as python_tools
from src.analyzer.io.tools._common import tool_env

_IO = Path("src/analyzer/io")
# 앱의 설정 이름과, 아직 없는 설정의 이름 — 값은 지어낸 것이다 / app settings plus one that does not exist yet
# witness-corpus: 도구에 넘기는 이름의 목록에 없는 앱 설정들 — 새 설정이 생겨도 넘어가지 않아야 한다
_APP_SETTINGS = ("DATABASE_URL", "ANTHROPIC_API_KEY", "SESSION_SECRET", "SOME_FUTURE_SETTING")


def _spawns() -> list[tuple[str, ast.Call]]:
    """`src/analyzer/io` 의 `subprocess.…(...)` 호출 전부 — 함수 이름은 가리지 않는다. / Every `subprocess.*` call."""
    return [
        (f"{path.as_posix()}:{node.lineno}", node)
        for path in sorted(_IO.rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr != "CompletedProcess"  # 결과를 담는 객체 — 아무것도 띄우지 않는다 / a result object
        and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
    ]


def _uses_tool_env(call: ast.Call) -> bool:
    """`env=tool_env(...)` 을 바로 넘기는가. / Is `env` a direct `tool_env(...)` call?"""
    return any(
        kw.arg == "env" and isinstance(kw.value, ast.Call)
        and isinstance(kw.value.func, ast.Name) and kw.value.func.id == "tool_env"
        for kw in call.keywords
    )


def test_every_tool_is_started_with_the_limited_environment():
    """도구를 띄우는 자리는 모두 `env=tool_env(...)` 을 넘긴다. / Every spawn passes `env=tool_env(...)`."""
    spawns = _spawns()
    adapters = {path.as_posix() for path in (_IO / "tools").glob("[!_]*.py")}
    assert adapters and adapters <= {where.rsplit(":", 1)[0] for where, _ in spawns}
    assert [where for where, call in spawns if not _uses_tool_env(call)] == []


def test_analyzer_modules_reach_subprocess_only_by_its_module_name():
    """다른 이름으로 들여오면 위 시험이 못 본다. / An alias would hide a spawn from the scan above."""
    aliased = [
        path.as_posix()
        for path in sorted(_IO.rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if (isinstance(node, ast.ImportFrom) and node.module == "subprocess")
        or (isinstance(node, ast.Import) and any(a.name == "subprocess" and a.asname for a in node.names))
    ]
    assert aliased == []


def test_a_child_process_sees_only_known_names(monkeypatch):
    """실제 자식 프로세스로 잰다 — 앱의 설정은 하나도 닿지 않는다. / Measured in a real child process."""
    for name in _APP_SETTINGS:
        monkeypatch.setenv(name, "made-up")
    monkeypatch.setenv("LANG", "C.UTF-8")
    # 자식은 물어본 이름 가운데 자기에게 있는 것의 이름만 낸다 / the child reports only which of the asked names it has
    probe = "import os, sys; print(' '.join(n for n in sys.argv[1:] if n in os.environ))"

    def names_seen(**kwargs) -> list[str]:
        return subprocess.run(  # nosec B603
            [sys.executable, "-c", probe, *_APP_SETTINGS, "PATH", "LANG", "PSSA_PATH"],
            capture_output=True, text=True, encoding="utf-8", timeout=30, check=True, **kwargs,
        ).stdout.split()

    assert names_seen() == [*_APP_SETTINGS, "PATH", "LANG"], "프로브가 물려받은 설정을 보지 못한다 — 공허"
    assert names_seen(env=tool_env(PSSA_PATH="a.ps1")) == ["PATH", "LANG", "PSSA_PATH"]


def test_the_limited_environment_is_a_copy(monkeypatch):
    """돌려준 사본을 고쳐도 앱의 환경은 그대로다. / Mutating the result never touches os.environ."""
    monkeypatch.setenv("HOME", "/home/app")
    limited = tool_env()
    assert limited["HOME"] == "/home/app"
    limited["HOME"] = "changed"
    assert os.environ["HOME"] == "/home/app"


def test_pylint_output_survives_a_kill_at_the_time_limit(monkeypatch, tmp_path):
    """제한 시간에 끊겨도 그때까지 낸 줄은 남는다 — pylint 묶음이 끝난 파일의 결과를 살리는 근거다.

    같은 환경을 받은 파이썬 자식이 한 줄을 내고 멈춘다. 출력을 모아 두는 자식이면 그 줄이 사라진다.
    Lines printed before the kill must survive; a stand-in child gets the very environment pylint would.
    """
    monkeypatch.delenv("PYTHONUNBUFFERED", raising=False)
    child = tmp_path / "prints_then_hangs.py"
    child.write_text("import time\nprint('finished one file')\ntime.sleep(60)\n", encoding="utf-8")
    real_run = subprocess.run

    def stand_in(argv, **kwargs):
        assert argv[0] == "pylint"
        return real_run([sys.executable, str(child)], **{**kwargs, "timeout": 5})

    monkeypatch.setattr(python_tools.subprocess, "run", stand_in)
    with pytest.raises(subprocess.TimeoutExpired) as caught:
        python_tools._run_pylint(["a.py"], "C0114")  # pylint: disable=protected-access
    out = caught.value.stdout or b""
    assert "finished one file" in (out.decode("utf-8") if isinstance(out, bytes) else out)
